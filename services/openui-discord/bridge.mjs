/**
 * ## Purpose
 * Bridge Discord component clicks (INTERACTION_CREATE) to the OpenUI sidecar.
 *
 * The sidecar can already re-render a card deterministically — `POST
 * /interaction` resolves the stored OpenUI program for a message id and edits
 * the message in place. What it cannot do is *hear* the click: Discord delivers
 * that to a gateway client, not to an HTTP service.
 *
 * This process is that ear. It holds one gateway connection (intents = 0 —
 * interactions need none), and for every component interaction it checks whether
 * the message belongs to the sidecar's state store. Ours → ACK with
 * DEFERRED_UPDATE_MESSAGE and forward the click. Not ours → stay silent so the
 * Hermes gateway (or any other bot) can answer it normally.
 *
 * ## Why ownership, not a custom_id prefix
 * The OpenUI engine names its components `el_0`, `el_1`, … — generic enough that
 * prefix matching would hijack another bot's buttons. `GET /state/<message_id>`
 * is an exact answer to "did we author this card", so it is the routing key.
 *
 * ## Contract with the sidecar
 * - `GET  /state/<message_id>`      → 200 = ours, 404 = not ours
 * - `POST /interaction`             → { message_id, channel_id, action_id, value }
 */

import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const WebSocket = require("ws");

const SIDECAR = process.env.OPENUI_SIDECAR ?? "http://127.0.0.1:8795";
const BEARER = (process.env.OPENUI_TOKEN ?? "").trim();
const BOT_TOKEN = (process.env.DISCORD_BOT_TOKEN ?? "").trim();
const API = "https://discord.com/api/v10";
const LOG_PREFIX = "[openui-bridge]";

/** Environment shared with run-bridge.sh: one bot token, one bearer. */
if (!BEARER) exit("OPENUI_TOKEN is missing — start via run-bridge.sh");
if (!BOT_TOKEN) exit("DISCORD_BOT_TOKEN is missing — start via run-bridge.sh");

function exit(msg) {
  console.error(`${LOG_PREFIX} ${msg}`);
  process.exit(1);
}

function log(msg) {
  console.log(`${LOG_PREFIX} ${new Date().toISOString()} ${msg}`);
}

function warn(msg) {
  console.error(`${LOG_PREFIX} ${new Date().toISOString()} ${msg}`);
}

/** Discord REST call with 429 retry. Returns {status, body}. */
async function discord(method, path, body) {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const res = await fetch(`${API}${path}`, {
      method,
      headers: {
        Authorization: `Bot ${BOT_TOKEN}`,
        "Content-Type": "application/json",
        "User-Agent": "DiscordBot (https://pantheon.local, 0.1.0)",
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (res.status === 429) {
      const info = await res.json().catch(() => ({}));
      const wait = Math.min(Number(info.retry_after ?? 1), 10) * 1000;
      warn(`rate limited on ${method} ${path}; waiting ${wait}ms`);
      await new Promise((r) => setTimeout(r, wait));
      continue;
    }
    const text = await res.text();
    let parsed = null;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      parsed = text;
    }
    return { status: res.status, body: parsed };
  }
  return { status: 429, body: { retry_exhausted: true } };
}

/** Sidecar call. `GET /state/x` returning 200 is the ownership test. */
async function sidecar(method, path, body) {
  const res = await fetch(`${SIDECAR}${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${BEARER}`,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  let parsed = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }
  return { status: res.status, body: parsed };
}

async function ownsMessage(messageId) {
  if (!messageId) return false;
  const { status } = await sidecar("GET", `/state/${messageId}`);
  return status === 200;
}

/**
 * Handle one component interaction end to end.
 *
 * Order matters: ACK *before* the sidecar render, because Discord expires an
 * unacknowledged interaction in 3 seconds and a chart rasterization can take
 * longer than that.
 */
async function handleComponent(d) {
  const messageId = d.message?.id;
  const customId = d.data?.custom_id;
  const value = Array.isArray(d.data?.values) ? d.data.values[0] : undefined;

  if (!(await ownsMessage(messageId))) {
    // Not a card we posted — some other listener may still want it.
    return { handled: false, reason: "not_our_message" };
  }

  const ack = await discord("POST", `/interactions/${d.id}/${d.token}/callback`, {
    type: 6, // DEFERRED_UPDATE_MESSAGE — keeps the card in place while we render
  });
  if (ack.status >= 400) {
    // 10062/40060 mean another client (or a replay) already took this click.
    warn(`ACK failed (${ack.status}): ${JSON.stringify(ack.body).slice(0, 180)}`);
    if (ack.status === 404) return { handled: false, reason: "expired" };
  }

  const result = await sidecar("POST", "/interaction", {
    message_id: messageId,
    channel_id: d.channel_id,
    action_id: customId,
    value,
    // Passed through so a side-effecting card can be idempotent (dedupe on the
    // interaction, not the click count) and record who approved the action.
    interaction_id: d.id,
    actor: d.member?.user?.id ?? d.user?.id ?? null,
  });

  if (result.status === 200 && result.body?.ok) {
    log(
      `click ${customId}${value ? `=${value}` : ""} on ${messageId} → ` +
        `${result.body.side_effect ? `action ${result.body.action}` : "re-rendered"} ` +
        `(charts=${result.body.charts ?? 0}, state=${JSON.stringify(result.body.state ?? {})}` +
        `${result.body.detail ? `, detail=${String(result.body.detail).slice(0, 80)}` : ""})`,
    );
    return { handled: true, reason: "rendered" };
  }

  const detail = JSON.stringify(result.body).slice(0, 300);
  warn(`sidecar /interaction failed (${result.status}): ${detail}`);
  await discord("POST", `/webhooks/${d.application_id}/${d.token}`, {
    content: `OpenUI could not apply that action: \`${detail}\``,
    flags: 64, // ephemeral — only the clicker sees it
  });
  return { handled: true, reason: "error" };
}

/** Gateway client: identify, heartbeat, dispatch, resume. */
async function runGateway() {
  const { status, body } = await discord("GET", "/gateway/bot");
  if (status !== 200) exit(`cannot read gateway URL (${status}): ${JSON.stringify(body)}`);
  const url = `${body.url}/?v=10&encoding=json`;
  const sessionStartLimit = body.session_start_limit;
  if (sessionStartLimit && sessionStartLimit.remaining <= 0) {
    exit(`gateway session start limit exhausted, resets at ${sessionStartLimit.reset_after}ms`);
  }

  let ws = null;
  let seq = null;
  let heartbeatTimer = null;
  let sessionId = null;
  let resumeUrl = null;
  let acked = true;
  let stopping = false;

  const stop = () => {
    stopping = true;
    clearInterval(heartbeatTimer);
    try {
      ws?.close(1000, "shutdown");
    } catch {
      /* already closed */
    }
    process.exit(0);
  };
  process.on("SIGTERM", stop);
  process.on("SIGINT", stop);

  const send = (payload) => {
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(payload));
  };

  const startHeartbeat = (intervalMs) => {
    clearInterval(heartbeatTimer);
    heartbeatTimer = setInterval(() => {
      if (!acked) {
        warn("heartbeat not acknowledged — reconnecting");
        try {
          ws?.close(4000, "zombied");
        } catch {
          /* ignore */
        }
        return;
      }
      acked = false;
      send({ op: 1, d: seq });
    }, intervalMs);
  };

  const identify = () => {
    send({
      op: 2,
      d: {
        token: BOT_TOKEN,
        // Interactions are delivered without any privileged or guild intent.
        intents: 0,
        properties: { os: "linux", browser: "pantheon-openui-bridge", device: "pantheon" },
      },
    });
  };

  const connect = (target = url) => {
    log(`connecting gateway${sessionId ? " (resume)" : ""}`);
    ws = new WebSocket(target);

    ws.on("message", async (raw) => {
      let payload;
      try {
        payload = JSON.parse(raw.toString());
      } catch {
        return;
      }
      if (payload.s !== null && payload.s !== undefined) seq = payload.s;

      switch (payload.op) {
        case 10: // HELLO
          startHeartbeat(payload.d.heartbeat_interval);
          if (sessionId && resumeUrl) {
            send({ op: 6, d: { token: BOT_TOKEN, session_id: sessionId, seq } });
          } else {
            identify();
          }
          break;
        case 11: // HEARTBEAT_ACK
          acked = true;
          break;
        case 7: // RECONNECT
          log("gateway asked to reconnect");
          ws.close(4000, "reconnect");
          break;
        case 9: // INVALID_SESSION
          warn(`invalid session (resumable=${payload.d}) — re-identifying`);
          sessionId = null;
          resumeUrl = null;
          setTimeout(identify, 1500);
          break;
        case 0: {
          if (payload.t === "READY") {
            sessionId = payload.d.session_id;
            resumeUrl = payload.d.resume_gateway_url;
            log(
              `ready as ${payload.d.user.username}#${payload.d.user.discriminator} ` +
                `(app ${payload.d.application.id}), session ${sessionId}`,
            );
          } else if (payload.t === "RESUMED") {
            log("session resumed");
          } else if (payload.t === "INTERACTION_CREATE") {
            const d = payload.d;
            // Log every arrival before filtering: "no click log line" and "event never
            // reached this connection" are different failures and look identical in a
            // bridge that only logs what it handles.
            log(
              `interaction type=${d.type} custom_id=${d.data?.custom_id ?? "-"} ` +
                `message=${d.message?.id ?? "-"}`,
            );
            // 3 = MESSAGE_COMPONENT. Modals (5) are a later step.
            if (d.type !== 3) return;
            const type = d.data?.component_type;
            if (![2, 3, 5, 6, 7, 8].includes(type)) return;
            try {
              const outcome = await handleComponent(d);
              if (!outcome.handled && outcome.reason === "not_our_message") {
                log(`ignored interaction on foreign message ${d.message?.id}`);
              }
            } catch (err) {
              warn(`handler threw: ${err?.stack ?? err}`);
            }
          }
          break;
        }
        default:
          break;
      }
    });

    ws.on("close", (code, reason) => {
      if (stopping) return;
      warn(`gateway closed (${code} ${reason?.toString() ?? ""}) — reconnecting in 2s`);
      clearInterval(heartbeatTimer);
      setTimeout(() => {
        const target = sessionId && resumeUrl ? `${resumeUrl}/?v=10&encoding=json` : url;
        connect(target);
      }, 2000);
    });

    ws.on("error", (err) => warn(`gateway error: ${err?.message ?? err}`));
  };

  connect();
}

/**
 * ## Self-test
 * `node bridge.mjs --self-test <message_id> <custom_id> [value]`
 *
 * Exercises the ownership check *and* the sidecar re-render without Discord,
 * so the forward path can be proven before a human click exists.
 */
async function selfTest(messageId, customId, value) {
  if (!messageId || !customId) exit("usage: bridge.mjs --self-test <message_id> <custom_id> [value]");
  const owned = await ownsMessage(messageId);
  console.log(`${LOG_PREFIX} owns ${messageId}: ${owned}`);
  if (!owned) process.exit(2);
  const result = await sidecar("POST", "/interaction", {
    message_id: messageId,
    action_id: customId,
    value,
  });
  console.log(`${LOG_PREFIX} /interaction → ${result.status} ${JSON.stringify(result.body).slice(0, 300)}`);
  process.exit(result.status === 200 ? 0 : 1);
}

const args = process.argv.slice(2);
if (args[0] === "--self-test") {
  await selfTest(args[1], args[2], args[3]);
} else {
  await runGateway();
}
