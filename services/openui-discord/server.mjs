/**
 * ## Purpose
 * HTTP sidecar that turns OpenUI Lang into native Discord Components V2
 * messages. Hermes (Python) calls this over loopback; the TypeScript/npm
 * dependency stays isolated in this process.
 *
 * ## Endpoints
 * - `GET  /health`                      liveness + config summary
 * - `GET  /prompt`                      the system prompt the model must get
 * - `POST /render`                      program -> posted (or edited) card
 * - `POST /interaction`                 deterministic re-render after a click
 * - `GET  /state/:message_id`           the persisted `{ source, state }`
 *
 * ## Auth
 * Every route except `/health` requires `Authorization: Bearer <OPENUI_TOKEN>`.
 * The service refuses to start without that variable, so it can never come up
 * unauthenticated on a host that also holds the bot token.
 *
 * ## Why dry_run exists
 * The render path is testable without touching Discord: `dry_run: true` returns
 * the exact Components V2 payload plus chart byte counts. That is how the
 * integration was verified before the first real post.
 */

import { createServer } from "node:http";
import { load as loadState, prune as pruneState, save as saveState, STATE_DIR } from "./src/store.mjs";
import { applyInteraction, rasterize, render, systemPrompt } from "./src/payload.mjs";
import { createMessage, editMessage, DiscordError } from "./src/discord.mjs";

const PORT = Number(process.env.PORT ?? 8795);
const HOST = process.env.HOST ?? "127.0.0.1";
const BEARER = (process.env.OPENUI_TOKEN ?? "").trim();
const CHART_THEME = process.env.CHART_THEME === "light" ? "light" : "dark";
const MAX_BODY_BYTES = 1_000_000;
const STARTED_AT = Date.now();

if (!BEARER) {
  console.error("[openui-discord] OPENUI_TOKEN is not set — refusing to start");
  process.exit(1);
}
if (!(process.env.DISCORD_BOT_TOKEN ?? "").trim()) {
  console.error("[openui-discord] DISCORD_BOT_TOKEN is not set — posting will fail");
}

function send(res, status, body) {
  const text = JSON.stringify(body, null, 1);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(text),
  });
  res.end(text);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(new Error(`request body exceeds ${MAX_BODY_BYTES} bytes`));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      const raw = Buffer.concat(chunks).toString("utf8");
      if (!raw.trim()) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch (err) {
        reject(new Error(`invalid JSON body: ${err.message}`));
      }
    });
    req.on("error", reject);
  });
}

function authorised(req) {
  const header = req.headers.authorization ?? "";
  const [scheme, value] = header.split(" ");
  return scheme === "Bearer" && value === BEARER;
}

/** Shared post/edit path so /render and /interaction cannot drift apart. */
async function deliver({ channelId, messageId, output, charts, theme }) {
  const files = await rasterize(charts, theme ?? CHART_THEME);
  if (messageId) {
    try {
      const message = await editMessage(channelId, messageId, output, files);
      return { message, created: false };
    } catch (err) {
      // A card whose message was deleted in Discord should come back, not 500.
      if (err instanceof DiscordError && err.status === 404) {
        const message = await createMessage(channelId, output, files);
        return { message, created: true };
      }
      throw err;
    }
  }
  const message = await createMessage(channelId, output, files);
  return { message, created: true };
}

function summarise(result, files, message) {
  const container = result.output.components?.[0] ?? {};
  return {
    ok: true,
    message_id: message.id,
    channel_id: message.channel_id,
    created: files.created,
    guild_id: message.guild_id ?? null,
    components: Array.isArray(container.components) ? container.components.length : 0,
    accent_color: container.accent_color ?? null,
    charts: result.charts.length,
    chart_bytes: files.chartBytes,
    actions: Object.keys(result.actionMap ?? {}).length,
    forms: Object.keys(result.forms ?? {}).length,
    text_preview: String(result.text ?? "").slice(0, 300),
  };
}

async function handleRender(body) {
  const channelId = String(body.channel_id ?? "").trim();
  if (!/^\d{5,25}$/.test(channelId)) throw new Error("channel_id must be a Discord channel id");
  const messageId = body.message_id ? String(body.message_id).trim() : null;

  const result = await render(body.source);

  if (body.dry_run) {
    const charts = await rasterize(result.charts, body.theme);
    return {
      ok: true,
      dry_run: true,
      payload: result.output,
      charts: charts.map((c) => ({ name: c.name, bytes: c.buffer.length })),
      action_map: Object.keys(result.actionMap ?? {}),
      state: result.state,
      text: result.text,
    };
  }

  const target = await deliver({
    channelId,
    messageId,
    output: result.output,
    charts: result.charts,
    theme: body.theme,
  });
  const chartBytes = (await rasterize(result.charts, body.theme)).reduce(
    (total, file) => total + file.buffer.length, 0);

  await saveState({
    message_id: target.message.id,
    channel_id: channelId,
    source: body.source,
    state: result.state,
    // Optional per-card side-effect table: { action_id: { callback, token?, payload? } }.
    // Persisted with the card so a click can reach the service that owns the data.
    actions: body.actions ?? null,
  });

  return summarise(result, { created: target.created, chartBytes }, target.message);
}

/**
 * ## Side-effecting cards
 * A card may name a callback per action id. When one is registered, the click is
 * forwarded to the service that owns the data (the drafts plugin, for example)
 * and that service answers with the next program; the sidecar just renders it.
 * Without a callback the click stays purely declarative (`@Set` + re-render).
 */
async function forwardAction(record, body) {
  const actionId = String(body.action_id ?? "");
  const spec = record?.actions?.[actionId];
  if (!spec || !spec.callback) return null;

  const started = Date.now();
  const res = await fetch(spec.callback, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(spec.token ? { Authorization: `Bearer ${spec.token}` } : {}),
    },
    body: JSON.stringify({
      ...(spec.payload ?? {}),
      action_id: actionId,
      value: body.value ?? null,
      message_id: String(body.message_id ?? ""),
      channel_id: body.channel_id ?? record.channel_id ?? null,
      interaction_id: body.interaction_id ?? null,
      actor: body.actor ?? null,
    }),
  });
  const text = await res.text();
  let parsed = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = { ok: false, error: `callback returned non-JSON: ${text.slice(0, 200)}` };
  }
  if (res.status >= 400) {
    throw new Error(`action callback ${res.status}: ${JSON.stringify(parsed).slice(0, 300)}`);
  }
  return { ...parsed, elapsed_ms: Date.now() - started };
}

async function handleInteraction(body) {
  const messageId = String(body.message_id ?? "").trim();
  const record = await loadState(messageId);

  const sideEffect = await forwardAction(record, body);
  if (sideEffect) {
    const channelId = String(body.channel_id ?? record?.channel_id ?? "").trim();
    if (!/^\d{5,25}$/.test(channelId)) throw new Error("cannot resolve channel_id for this message");
    const source = sideEffect.source ?? record?.source;
    if (!source) throw new Error("action callback returned no source and the card has none stored");
    const state = sideEffect.state ?? record?.state ?? {};
    const result = await render(source);
    const target = await deliver({
      channelId,
      messageId,
      output: result.output,
      charts: result.charts,
      theme: body.theme,
    });
    await saveState({
      message_id: messageId,
      channel_id: channelId,
      source,
      state: result.state,
      actions: sideEffect.actions ?? record?.actions ?? null,
    });
    return {
      ok: true,
      message_id: messageId,
      created: target.created,
      side_effect: true,
      action: body.action_id,
      detail: sideEffect.detail ?? null,
      state: result.state,
      charts: result.charts.length,
      elapsed_ms: sideEffect.elapsed_ms,
    };
  }
  const source = body.source ?? record?.source;
  const state = body.state ?? record?.state;
  const channelId = String(body.channel_id ?? record?.channel_id ?? "").trim();

  if (!source) throw new Error("unknown message_id and no source supplied");
  if (!/^\d{5,25}$/.test(channelId)) throw new Error("cannot resolve channel_id for this message");

  const result = await applyInteraction(source, state, {
    actionId: body.action_id,
    value: body.value,
    patch: body.patch,
  });

  const target = await deliver({
    channelId,
    messageId,
    output: result.output,
    charts: result.charts,
    theme: body.theme,
  });

  await saveState({ message_id: messageId, channel_id: channelId, source, state: result.state });

  return {
    ok: true,
    message_id: messageId,
    created: target.created,
    state: result.state,
    charts: result.charts.length,
    text_preview: String(result.text ?? "").slice(0, 300),
  };
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);
  const route = `${req.method} ${url.pathname}`;

  try {
    if (route === "GET /health") {
      return send(res, 200, {
        ok: true,
        service: "openui-discord",
        node: process.version,
        uptime_s: Math.round((Date.now() - STARTED_AT) / 1000),
        token_configured: Boolean((process.env.DISCORD_BOT_TOKEN ?? "").trim()),
        state_dir: STATE_DIR,
        chart_theme: CHART_THEME,
      });
    }

    if (!authorised(req)) {
      return send(res, 401, { ok: false, error: "unauthorized" });
    }

    if (route === "GET /prompt") {
      const prompt = systemPrompt();
      return send(res, 200, { ok: true, length: prompt.length, prompt });
    }

    if (route === "GET /state" || url.pathname.startsWith("/state/")) {
      const messageId = url.pathname.replace(/^\/state\/?/, "");
      const record = messageId ? await loadState(messageId) : null;
      return send(res, record ? 200 : 404, record ?? { ok: false, error: "not found" });
    }

    if (route === "POST /render") {
      return send(res, 200, await handleRender(await readBody(req)));
    }

    if (route === "POST /interaction") {
      return send(res, 200, await handleInteraction(await readBody(req)));
    }

    return send(res, 404, { ok: false, error: `no route for ${route}` });
  } catch (err) {
    const message = err?.message ?? String(err);
    const status = err instanceof DiscordError ? 502 : 400;
    console.error(`[openui-discord] ${route} failed: ${message}`);
    return send(res, status, { ok: false, error: message });
  }
});

await pruneState();

server.listen(PORT, HOST, () => {
  console.log(`[openui-discord] listening on http://${HOST}:${PORT} (state: ${STATE_DIR})`);
});

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    console.log(`[openui-discord] ${signal} — shutting down`);
    server.close(() => process.exit(0));
  });
}
