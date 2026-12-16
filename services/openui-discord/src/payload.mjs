/**
 * ## Purpose
 * The render layer: bind the OpenUI engine to the Discord component library and
 * turn a program of OpenUI Lang into (a) a Components V2 message payload and
 * (b) the chart PNGs it references.
 *
 * ## Contract
 * - `render(source)` returns the engine's full `RenderResult<DiscordMessage>`:
 *   `{ output, text, actionMap, charts, forms, state }`.
 * - `output` is already a complete message body: `flags` carries
 *   `IS_COMPONENTS_V2` (32768) and `allowed_mentions: { parse: [] }`, so it can
 *   never ping a user, role or @everyone.
 * - `charts[]` entries carry an `id`; the payload references each one as
 *   `attachment://<id>.png`, so `rasterize()` must name its files to match.
 *
 * ## Why the engine is created lazily and once
 * `createEngine` builds a parser from the library JSON schema on construction.
 * Doing that per request would be wasteful under a cron-driven agent that posts
 * repeatedly, so both engines are memoised. `quiet` exists only for streaming
 * previews of half-written programs and is not exposed here.
 *
 * ## Why charts are a lazy import
 * `@openuidev/channels/ui/charts` pulls `react`, `recharts` and the native
 * `@resvg/resvg-js` binary. Text-only cards must not pay that startup cost.
 */

import { createEngine } from "@openuidev/channels";
import { discordChannel, buildSystemPrompt } from "@openuidev/channels/discord";

const MAX_SOURCE_CHARS = 60_000;

let engine = null;

function getEngine() {
  if (!engine) engine = createEngine(discordChannel);
  return engine;
}

/** The system prompt the model must be given so it emits valid OpenUI Lang. */
export function systemPrompt() {
  return buildSystemPrompt();
}

/**
 * Render an OpenUI Lang program to a Discord message payload.
 * Throws on empty source or oversized programs so the HTTP layer can answer 400.
 */
export async function render(source) {
  if (typeof source !== "string" || !source.trim()) {
    throw new Error("source must be a non-empty OpenUI Lang program");
  }
  if (source.length > MAX_SOURCE_CHARS) {
    throw new Error(`source exceeds ${MAX_SOURCE_CHARS} characters`);
  }
  const result = await getEngine().renderState(source);
  return result;
}

/**
 * Apply one already-normalised interaction and re-render deterministically.
 * `interaction` is `{ actionId?, value?, patch? }` — no model call happens here.
 */
export async function applyInteraction(source, state, interaction) {
  if (typeof source !== "string" || !source.trim()) {
    throw new Error("source must be a non-empty OpenUI Lang program");
  }
  return getEngine().applyInteraction(source, state ?? {}, interaction ?? {});
}

/**
 * Rasterize every ChartSpec to a PNG named after its id, so the `chart_<n>.png`
 * attachment URLs baked into the payload resolve.
 *
 * recharts 2 is required by the package; recharts 3 lays out in effects that
 * never run during server rendering and produces empty charts.
 */
export async function rasterize(charts, theme = "dark") {
  if (!Array.isArray(charts) || charts.length === 0) return [];
  const { renderChartPng } = await import("@openuidev/channels/ui/charts");
  return charts.map((spec) => ({
    name: `${spec.id}.png`,
    contentType: "image/png",
    buffer: renderChartPng(spec, { theme }),
  }));
}
