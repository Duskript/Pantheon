/**
 * ## Purpose
 * Minimal Discord REST transport for Components V2 messages: create, edit, and
 * read back a message in a channel using the bot token.
 *
 * ## Why hand-rolled instead of discord.js
 * The sidecar only needs three endpoints (`POST /channels/{id}/messages`,
 * `PATCH .../messages/{id}`, `GET .../messages/{id}`). discord.js would add a
 * gateway connection, a cache and ~40 MB of dependency surface for no gain.
 * `@openuidev/channels` is explicitly a payload layer that "never owns webhooks
 * or tokens", so the transport is deliberately ours.
 *
 * ## Multipart vs JSON
 * `POST`/`PATCH` take plain JSON when a card has no charts. When charts exist,
 * the request becomes `multipart/form-data` with `payload_json` plus one
 * `files[n]` part per PNG. On edit the existing attachments are cleared
 * (`attachments: []`) because the only attachments we ever send are charts.
 *
 * ## Rate limits
 * Discord answers 429 with `retry_after` in seconds. We honour it and retry up
 * to `MAX_ATTEMPTS`, which is enough for card traffic without a token bucket.
 */

const API_BASE = "https://discord.com/api/v10";
const MAX_ATTEMPTS = 3;

export class DiscordError extends Error {
  constructor(message, status, body) {
    super(message);
    this.name = "DiscordError";
    this.status = status;
    this.body = body;
  }
}

function authToken() {
  const token = (process.env.DISCORD_BOT_TOKEN ?? "").trim();
  if (!token) {
    throw new Error("DISCORD_BOT_TOKEN is not set — refusing to call Discord");
  }
  return token;
}

async function request(method, path, { payload, files } = {}) {
  const url = `${API_BASE}${path}`;
  const headers = { Authorization: `Bot ${authToken()}` };
  let body;

  if (files && files.length > 0) {
    const form = new FormData();
    // Discord only registers uploaded parts listed in `attachments`, and passing
    // an empty array here actively tells it "no files" — the chart PNG then gets
    // discarded while the media gallery still points at attachment://<id>.png.
    // Listing them also prunes stale chart attachments on edit, since anything
    // omitted from this array is removed.
    const json = {
      ...payload,
      attachments: files.map((file, index) => ({ id: index, filename: file.name })),
    };
    form.append("payload_json", JSON.stringify(json));
    files.forEach((file, index) => {
      form.append(
        `files[${index}]`,
        new Blob([file.buffer], { type: file.contentType ?? "image/png" }),
        file.name,
      );
    });
    body = form;
  } else if (files) {
    // No files but an explicit list: clear previously uploaded charts on edit.
    headers["Content-Type"] = "application/json";
    body = JSON.stringify({ ...payload, attachments: [] });
  } else if (payload !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(payload);
  }

  let lastError = null;
  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt += 1) {
    const res = await fetch(url, { method, headers, body });
    if (res.status === 429) {
      const info = await res.json().catch(() => ({}));
      const waitMs = Math.ceil((info.retry_after ?? 1) * 1000) + 50;
      lastError = new DiscordError("rate limited", 429, info);
      await new Promise((resolve) => setTimeout(resolve, waitMs));
      continue;
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new DiscordError(`${method} ${path} -> ${res.status}: ${text.slice(0, 400)}`,
        res.status, text);
    }
    if (res.status === 204) return {};
    return res.json();
  }
  throw lastError ?? new DiscordError("request failed", 0, "");
}

export function createMessage(channelId, payload, files) {
  return request("POST", `/channels/${channelId}/messages`, { payload, files });
}

export function editMessage(channelId, messageId, payload, files) {
  return request("PATCH", `/channels/${channelId}/messages/${messageId}`, { payload, files });
}

export function fetchMessage(channelId, messageId) {
  return request("GET", `/channels/${channelId}/messages/${messageId}`);
}

export function messageUrl(guildId, channelId, messageId) {
  return guildId
    ? `https://discord.com/channels/${guildId}/${channelId}/${messageId}`
    : `https://discord.com/channels/@me/${channelId}/${messageId}`;
}
