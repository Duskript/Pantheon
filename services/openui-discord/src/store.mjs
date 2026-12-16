/**
 * ## Purpose
 * Persist the `{ source, state }` pair the engine needs to re-render a card.
 *
 * ## Why this exists at all
 * `@openuidev/channels` is explicitly stateless — "the engine never stores
 * anything". Interactions are deterministic re-renders of the *same program*
 * against updated `$state`, so whoever renders the card owns that pair. Without
 * it a button click could not be handled without re-asking the model, which is
 * exactly what the library exists to avoid.
 *
 * ## Storage choice
 * One JSON file per message id under `STATE_DIR`, written atomically (temp file
 * then rename). The volume here is a few cards an hour from one agent, so a
 * file per message is more debuggable than SQLite and needs no migration.
 * Records are pruned after `RETENTION_DAYS` so the directory cannot grow
 * without bound.
 */

import { mkdir, readFile, readdir, rename, stat, unlink, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
export const STATE_DIR = process.env.STATE_DIR ?? join(HERE, "..", ".state");
const RETENTION_DAYS = Number(process.env.STATE_RETENTION_DAYS ?? 30);

function pathFor(messageId) {
  // Message ids are snowflakes; reject anything else so a crafted id cannot
  // escape the state directory.
  if (!/^\d{5,25}$/.test(String(messageId ?? ""))) {
    throw new Error(`invalid message id: ${messageId}`);
  }
  return join(STATE_DIR, `${messageId}.json`);
}

export async function save(record) {
  await mkdir(STATE_DIR, { recursive: true });
  const target = pathFor(record.message_id);
  const tmp = `${target}.tmp`;
  await writeFile(tmp, JSON.stringify({ ...record, updated_at: new Date().toISOString() }, null, 1));
  await rename(tmp, target);
  return record;
}

export async function load(messageId) {
  try {
    const raw = await readFile(pathFor(messageId), "utf8");
    return JSON.parse(raw);
  } catch (err) {
    if (err.code === "ENOENT") return null;
    throw err;
  }
}

export async function prune() {
  let removed = 0;
  let entries = [];
  try {
    entries = await readdir(STATE_DIR);
  } catch (err) {
    if (err.code === "ENOENT") return 0;
    throw err;
  }
  const cutoff = Date.now() - RETENTION_DAYS * 24 * 60 * 60 * 1000;
  for (const name of entries) {
    if (!name.endsWith(".json")) continue;
    const full = join(STATE_DIR, name);
    try {
      const info = await stat(full);
      if (info.mtimeMs < cutoff) {
        await unlink(full);
        removed += 1;
      }
    } catch {
      // A file that vanished between readdir and stat needs no handling.
    }
  }
  return removed;
}
