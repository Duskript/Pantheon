/**
 * ## Purpose
 * Command-line renderer for `openui-discord`. Two jobs: prove a program renders
 * without touching Discord (`--dry`), and post or edit a real card when asked.
 *
 * ## Usage
 * ```bash
 * node cli.mjs --file card.openui --channel 1499851385704022088 --dry
 * node cli.mjs --file card.openui --channel 1499851385704022088
 * node cli.mjs --file card.openui --channel 1499851385704022088 --message 1234...   # edit in place
 * node cli.mjs --prompt                                  # print the model prompt
 * ```
 *
 * `--dry` prints the Components V2 payload and the chart byte counts; it never
 * calls Discord and needs no bot token, which makes it the safe smoke test.
 */

import { readFile } from "node:fs/promises";
import { applyInteraction, rasterize, render, systemPrompt } from "./src/payload.mjs";
import { createMessage, editMessage } from "./src/discord.mjs";
import { save } from "./src/store.mjs";

function parseArgs(argv) {
  const args = { theme: "dark" };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--dry") args.dry = true;
    else if (arg === "--prompt") args.prompt = true;
    else if (arg === "--file") args.file = argv[++i];
    else if (arg === "--channel") args.channel = argv[++i];
    else if (arg === "--message") args.message = argv[++i];
    else if (arg === "--theme") args.theme = argv[++i];
    else if (arg === "--action") args.action = argv[++i];
    else if (arg === "--state") args.state = argv[++i];
  }
  return args;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));

  if (args.prompt) {
    process.stdout.write(systemPrompt());
    return;
  }
  if (!args.file) {
    console.error("usage: node cli.mjs --file <program.openui> [--channel <id>] [--dry]");
    process.exitCode = 2;
    return;
  }

  const source = await readFile(args.file, "utf8");
  const result = args.action
    ? await applyInteraction(source, JSON.parse(args.state ?? "{}"), { actionId: args.action })
    : await render(source);

  if (args.dry) {
    const charts = await rasterize(result.charts, args.theme);
    console.log(JSON.stringify({
      dry_run: true,
      payload: result.output,
      charts: charts.map((c) => ({ name: c.name, bytes: c.buffer.length })),
      actions: Object.keys(result.actionMap ?? {}),
      forms: Object.keys(result.forms ?? {}),
      state: result.state,
      text: result.text,
    }, null, 2));
    return;
  }

  if (!args.channel) {
    console.error("--channel is required unless --dry or --prompt is used");
    process.exitCode = 2;
    return;
  }

  const files = await rasterize(result.charts, args.theme);
  const message = args.message
    ? await editMessage(args.channel, args.message, result.output, files)
    : await createMessage(args.channel, result.output, files);

  await save({
    message_id: message.id,
    channel_id: args.channel,
    source,
    state: result.state,
  });

  console.log(JSON.stringify({
    ok: true,
    message_id: message.id,
    channel_id: message.channel_id,
    edited: Boolean(args.message),
    components: result.output.components?.[0]?.components?.length ?? 0,
    charts: files.length,
  }, null, 2));
}

main().catch((err) => {
  console.error("render failed:", err?.message ?? err);
  process.exitCode = 1;
});
