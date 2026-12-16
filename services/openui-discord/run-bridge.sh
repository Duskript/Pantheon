#!/usr/bin/env bash
# ## Purpose
# Start the OpenUI interaction bridge with the minimum environment it needs.
#
# The bridge listens on the Discord gateway for component clicks and forwards the
# ones that belong to a card the sidecar authored. It needs exactly two secrets:
# the bot token (to receive events and ACK) and the sidecar bearer (to call
# /state and /interaction). Same policy as run.sh: pull, don't source.
#
# ## Files
# - `~/.hermes/.env`               -> DISCORD_BOT_TOKEN (read, not sourced)
# - `~/.hermes/openui-discord.env` -> OPENUI_TOKEN, PORT, HOST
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
  echo "[run-bridge.sh] OPENUI_TOKEN missing — create $SIDECAR_ENV (chmod 600)" >&2
  exit 1
fi

export OPENUI_SIDECAR="${OPENUI_SIDECAR:-http://127.0.0.1:${PORT:-8795}}"

cd "$HERE"
# Forward args so `run-bridge.sh --self-test <id> <custom_id>` exercises the
# same env without starting a second gateway connection.
exec node bridge.mjs "$@"
