#!/usr/bin/env bash
# Wrapper for extract-entities.py that configures the local OpenCode Go gateway.
#
# The extract-entities.py script tries MiniMax first (because MINIMAX_API_KEY
# is set in .env), but that key is exhausted. This wrapper:
# 1. Unsets MINIMAX_API_KEY so the script falls through to OPENCODE_GO_API_KEY
# 2. Points the script at the local gateway (port 20141)
# 3. Uses the correct model prefix that the gateway expects
#
# Requires: local Hermes gateway at http://127.0.0.1:20141/v1/chat/completions
#           (started with the rest of the Hermes stack)

export MINIMAX_API_KEY=""
export OPENCODE_GO_API_KEY="${OPENCODE_GO_API_KEY:-local-gateway-no-auth}"
export OPENCODE_GO_BASE_URL="http://127.0.0.1:20141/v1/chat/completions"
export ATHENAEUM_EXTRACT_MODEL="opencode-go/deepseek-v4-flash"
export ATHENAEUM_EXTRACT_MODEL_FALLBACK=""

cd "$(dirname "$0")"
exec python3 extract-entities.py "$@"
