#!/usr/bin/env bash
# ## Purpose
# Start the OpenUI -> Discord sidecar with the minimum environment it needs.
#
# ## Why not `EnvironmentFile=~/.hermes/.env` directly
# That file carries every provider key the fleet uses. Loading it wholesale into
# this process would hand a chat-rendering service the model and search
# credentials it has no use for. This wrapper pulls exactly one secret out of it
# (the bot token) and then loads the sidecar's own bearer token from a separate
# 0600 file.
#
# ## Files
# - `~/.hermes/.env`                  -> DISCORD_BOT_TOKEN (read, not sourced)
# - `~/.hermes/openui-discord.env`    -> OPENUI_TOKEN and optional tuning knobs
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HERMES_ENV="${HERMES_ENV_FILE:-$HOME/.hermes/.env}"
SIDECAR_ENV="${OPENUI_ENV_FILE:-$HOME/.hermes/openui-discord.env}"

if [[ -r "$HERMES_ENV" ]]; then
  token_line="$(grep -m1 '^DISCORD_BOT_TOKEN=' "$HERMES_ENV" || true)"
  if [[ -n "$token_line" ]]; then
    export DISCORD_BOT_TOKEN="${token_line#DISCORD_BOT_TOKEN=}"
  fi
fi

if [[ -r "$SIDECAR_ENV" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$SIDECAR_ENV"
  set +a
fi

if [[ -z "${OPENUI_TOKEN:-}" ]]; then
  echo "[run.sh] OPENUI_TOKEN missing — create $SIDECAR_ENV (chmod 600)" >&2
  exit 1
fi

cd "$HERE"
exec node server.mjs
