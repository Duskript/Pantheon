/**
 * ## Purpose
 * Probe the installed `@openuidev/channels` Discord build end-to-end before the
 * sidecar is written against it. This answers four questions with real output
 * instead of reading docs:
 *
 * 1. Does the `./ui/charts` subpath resolve and does `renderChartPng` return a
 *    PNG buffer for a spec produced by the engine?
 * 2. What is the exact shape of `renderState().output` for Discord?
 * 3. What does `charts[]` look like, and does `spec.id` match the
 *    `attachment://<id>.png` URL that appears in the components?
 * 4. Does `buildSystemPrompt()` produce the library prompt we hand the model?
 *
 * ## Run
 * `node probe.mjs` from the service root.
 */

import { createEngine } from "@openuidev/channels";
import { discordChannel, buildSystemPrompt } from "@openuidev/channels/discord";

const PROGRAM = `
root = Root([header, summary, stats, chart, actions], "#5865F2")
$filter = "open"
header = Header("Pantheon node status")
summary = Markdown("Travelgem node is *healthy* and serving.")
stats = Fields([Field("Kernel", "7.0.0-48-generic"), Field("Uptime", "3d 4h"), Field("Disk", "32%")])
chart = Chart("bar", ["Todo", "Doing", "Done"], [5, 3, 8], "Issues by state")
actions = Actions([Button("Open only", Action([@Set($filter, "open")])), Button("All", Action([@Set($filter, "all")]))])
`;

async function main() {
  const engine = createEngine(discordChannel);
  const result = await engine.renderState(PROGRAM);

  console.log("=== renderState keys ===");
  console.log(Object.keys(result).join(", "));

  console.log("\n=== output.flags ===", result.output.flags, "(IS_COMPONENTS_V2 =", 1 << 15, ")");
  console.log("=== output.allowed_mentions ===", JSON.stringify(result.output.allowed_mentions));
  console.log("=== output.components[0].type ===", result.output.components[0].type, "(17 = Container)");
  console.log("=== output.accent_color ===", result.output.components[0].accent_color);
  console.log("=== child component types ===");
  for (const c of result.output.components[0].components) {
    console.log("  type", c.type, c.type === 14 ? "→ " + String(c.content ?? "").slice(0, 60) : "");
  }

  console.log("\n=== charts ===");
  console.log("count:", result.charts.length);
  for (const spec of result.charts) console.log("  id:", spec.id, "| type:", spec.type, "| title:", spec.title);

  console.log("\n=== actionMap keys ===", Object.keys(result.actionMap).join(", "));
  console.log("=== state ===", JSON.stringify(result.state));

  const mediaUrls = JSON.stringify(result.output).match(/attachment:\/\/[^"]+/g) ?? [];
  console.log("=== attachment urls in payload ===", mediaUrls.join(", ") || "(none)");

  const { renderChartPng } = await import("@openuidev/channels/ui/charts");
  if (result.charts.length) {
    const buf = renderChartPng(result.charts[0], { theme: "dark" });
    console.log("=== renderChartPng ===", "bytes:", buf.length, "| png magic:",
      buf.slice(0, 4).toString("hex") === "89504e47");
  } else {
    console.log("=== renderChartPng === skipped (no charts)");
  }

  const prompt = buildSystemPrompt();
  console.log("\n=== system prompt ===", prompt.length, "chars");
  console.log("first line:", prompt.split("\n")[0]);
  console.log("mentions Chart:", prompt.includes("Chart"), "| mentions Button:", prompt.includes("Button"));
}

main().catch((err) => {
  console.error("PROBE FAILED:", err?.message || err);
  process.exitCode = 1;
});
