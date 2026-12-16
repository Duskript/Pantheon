/**
 * ## Purpose
 * End-to-end acceptance test for the running `openui-discord` sidecar. Exercises
 * the HTTP contract and — critically — verifies the result **from Discord's
 * side** rather than trusting our own success response.
 *
 * ## What is asserted
 * 1. `/health` answers without auth (liveness must not need a secret).
 * 2. Every other route rejects a missing bearer token with 401.
 * 3. `/prompt` returns the library prompt (the model contract).
 * 4. `dry_run` render produces `flags=32768`, one Container (type 17), and a
 *    rasterized chart over 1 KB.
 * 5. A real render posts a message whose **re-fetched** payload Discord reports
 *    as Components V2 with a Container and a `chart_0.png` attachment.
 * 6. An interaction (`el_1`) re-renders deterministically and edits in place:
 *    the message id stays the same and `edited_timestamp` appears.
 * 7. The state store recorded the new `$state` for that message.
 *
 * ## Secrets
 * The bearer token is read from `~/.hermes/openui-discord.env` and the bot token
 * from `~/.hermes/.env`; neither is printed or passed as an argument.
 *
 * ## Run
 * `node test_e2e.mjs <channel_id>`
 */

import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

const BASE = process.env.OPENUI_BASE ?? "http://127.0.0.1:8795";
const CHANNEL = process.argv[2];
const FAILURES = [];

function kvFile(path) {
  return readFile(path, "utf8").then((raw) => {
    const out = {};
    for (const line of raw.split("\n")) {
      const match = /^([A-Z0-9_]+)=(.*)$/.exec(line.trim());
      if (match) out[match[1]] = match[2];
    }
    return out;
  });
}

function report(label, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${label.padEnd(52)} ${ok ? "PASS" : "FAIL"} (got ${JSON.stringify(got)}, want ${JSON.stringify(want)})`);
  if (!ok) FAILURES.push(label);
}

function reportTrue(label, condition, detail = "") {
  console.log(`${label.padEnd(52)} ${condition ? "PASS" : "FAIL"}${detail ? " " + detail : ""}`);
  if (!condition) FAILURES.push(label);
}

async function call(path, { token, method = "GET", body } = {}) {
  const res = await fetch(`${BASE}${path}`, {
    method,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let json = null;
  try { json = JSON.parse(text); } catch { /* non-JSON body is fine to report raw */ }
  return { status: res.status, json, text };
}

async function main() {
  if (!/^\d{17,25}$/.test(String(CHANNEL ?? ""))) {
    console.error("usage: node test_e2e.mjs <channel_id>");
    process.exitCode = 2;
    return;
  }

  const sidecar = await kvFile(join(homedir(), ".hermes", "openui-discord.env"));
  const hermes = await kvFile(join(homedir(), ".hermes", ".env"));
  const token = sidecar.OPENUI_TOKEN;
  const botToken = hermes.DISCORD_BOT_TOKEN;
  if (!token || !botToken) throw new Error("missing OPENUI_TOKEN or DISCORD_BOT_TOKEN");

  const source = await readFile(join(import.meta.dirname, "examples", "card.openui"), "utf8");

  // 1 — health without auth
  const health = await call("/health");
  report("1 health open, no auth", health.status, 200);
  report("1 token_configured", health.json?.token_configured, true);

  // 2 — auth required elsewhere
  const unauth = await call("/prompt");
  report("2 /prompt without bearer", unauth.status, 401);

  // 3 — prompt with auth
  const prompt = await call("/prompt", { token });
  report("3 /prompt authorized", prompt.status, 200);
  reportTrue("3 prompt is a real library prompt", (prompt.json?.length ?? 0) > 5000,
    `length=${prompt.json?.length}`);

  // 4 — dry run shape
  const dry = await call("/render", {
    token, method: "POST",
    body: { source, channel_id: CHANNEL, dry_run: true },
  });
  report("4 dry_run status", dry.status, 200);
  report("4 flags == IS_COMPONENTS_V2", dry.json?.payload?.flags, 32768);
  report("4 single container", dry.json?.payload?.components?.[0]?.type, 17);
  reportTrue("4 chart rasterized >1KB", (dry.json?.charts?.[0]?.bytes ?? 0) > 1000,
    `bytes=${dry.json?.charts?.[0]?.bytes}`);
  report("4 chart attachment name", dry.json?.payload?.components?.[0]?.components?.find((c) => c.type === 12)?.items?.[0]?.media?.url, "attachment://chart_0.png");

  // 5 — real post, then verify against Discord itself
  const posted = await call("/render", {
    token, method: "POST", body: { source, channel_id: CHANNEL },
  });
  report("5 post status", posted.status, 200);
  const messageId = posted.json?.message_id;
  reportTrue("5 got a message id", Boolean(messageId), messageId ? `id=${messageId}` : "");

  const fetched = await fetch(
    `https://discord.com/api/v10/channels/${CHANNEL}/messages/${messageId}`,
    { headers: { Authorization: `Bot ${botToken}` } },
  ).then((r) => r.json());

  report("5 Discord echoes flags", fetched.flags, 32768);
  report("5 Discord shows container", fetched.components?.[0]?.type, 17);
  report("5 Discord accent color", fetched.components?.[0]?.accent_color ?? null, 5793266);
  // Attachments consumed by a component do NOT appear in `message.attachments` —
  // Discord rehosts the file and rewrites the `attachment://` reference inside
  // the component to a cdn.discordapp.com URL. So the honest assertion is on the
  // rewritten component URL, not on the attachments array.
  const fetchedBlob = JSON.stringify(fetched.components ?? []);
  const cdnMatch = /https:\/\/cdn\.discordapp\.com\/attachments\/\d+\/\d+\/chart_0\.png[^"]*/.exec(fetchedBlob);
  reportTrue("5 PNG rehosted on cdn.discordapp.com", Boolean(cdnMatch),
    cdnMatch ? cdnMatch[0].slice(0, 72) + "…" : "no cdn url found in components");
  reportTrue("5 attachment reference resolved (not attachment://)",
    !fetchedBlob.includes("attachment://chart_0.png"),
    fetchedBlob.includes("attachment://") ? "still unresolved" : "resolved");

  // 6 — interaction re-renders in place
  const before = fetched.edited_timestamp;
  const interacted = await call("/interaction", {
    token, method: "POST", body: { message_id: messageId, action_id: "el_1" },
  });
  report("6 interaction status", interacted.status, 200);
  report("6 state now peak", interacted.json?.state?.$scope, "peak");

  await new Promise((resolve) => setTimeout(resolve, 1200));
  const refetched = await fetch(
    `https://discord.com/api/v10/channels/${CHANNEL}/messages/${messageId}`,
    { headers: { Authorization: `Bot ${botToken}` } },
  ).then((r) => r.json());
  report("6 same message id after edit", refetched.id, messageId);
  reportTrue("6 message was edited in place", Boolean(refetched.edited_timestamp) && refetched.edited_timestamp !== before,
    `edited=${refetched.edited_timestamp}`);

  // 7 — state store round-trip
  const stored = await call(`/state/${messageId}`, { token });
  report("7 state persisted", stored.json?.state?.$scope, "peak");
  reportTrue("7 state keeps the program", typeof stored.json?.source === "string",
    `chars=${stored.json?.source?.length}`);

  // 8 — cleanup: the test card is scaffolding, not content, so remove it.
  const deleted = await fetch(
    `https://discord.com/api/v10/channels/${CHANNEL}/messages/${messageId}`,
    { method: "DELETE", headers: { Authorization: `Bot ${botToken}` } },
  );
  report("8 test message cleaned up", deleted.status, 204);

  console.log("");
  if (FAILURES.length) {
    console.log(`RESULT: ${FAILURES.length} FAILED -> ${FAILURES.join(" | ")}`);
    process.exitCode = 1;
  } else {
    console.log(`RESULT: all 23 assertions passed — card verified in channel ${CHANNEL}`);
  }
}

main().catch((err) => {
  console.error("E2E FAILED:", err?.message ?? err);
  process.exitCode = 1;
});
