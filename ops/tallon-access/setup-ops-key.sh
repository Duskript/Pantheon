#!/usr/bin/env bash
# setup-ops-key.sh — grant Hermes read/write ops access to a client install.
#
# Runs ON THE CLIENT BOX. Dry run by default; nothing changes until --apply.
# Installs ONE client-dedicated public key into the install owner's
# authorized_keys with forwarding disabled, opens tailnet SSH in ufw, and
# turns on sshd key-fingerprint logging so every session we open is attributable.
#
#   ./setup-ops-key.sh                    # show what it would do
#   ./setup-ops-key.sh --apply            # do it
#   ./setup-ops-key.sh --revoke --apply   # remove our access again
#   ./setup-ops-key.sh --user alice --apply   # force the target account
#
# The owner account is auto-detected as the user with a ~/.hermes directory.
# The key is dedicated to this box: it is not Konan's personal key and is not
# shared with any other client.

set -euo pipefail

PUBKEY='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINU2AhD5I9itqFExjEaSooMlDUCKGJZSatRnb/J4GBqL hermes-ops@pantheon-laptop -> tallon node (client-dedicated, not operator key)'
MARKER='hermes-ops@pantheon-laptop'
KEYOPTS='no-agent-forwarding,no-port-forwarding,no-X11-forwarding'
SSHD_DROPIN='/etc/ssh/sshd_config.d/10-ops-audit.conf'

APPLY=0
REVOKE=0
TARGET_USER="${TARGET_USER:-}"

while [ $# -gt 0 ]; do
  case "$1" in
    --apply)  APPLY=1 ;;
    --revoke) REVOKE=1 ;;
    --user)   TARGET_USER="$2"; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown arg: $1" >&2; exit 2 ;;
  esac
  shift
done

say() { printf '%s\n' "$*"; }
run() { if [ "$APPLY" -eq 1 ]; then eval "$@"; else say "  [dry-run] $*"; fi; }

[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }

if [ -z "$TARGET_USER" ]; then
  CANDIDATES=$(find /home -maxdepth 2 -type d -name .hermes 2>/dev/null | sed 's#/home/##; s#/.hermes##')
  COUNT=$(printf '%s\n' "$CANDIDATES" | grep -c . || true)
  if [ "$COUNT" -ne 1 ]; then
    echo "could not pick one install owner (found: ${CANDIDATES:-none}); re-run with --user <name>" >&2
    exit 1
  fi
  TARGET_USER="$CANDIDATES"
fi

HOME_DIR="/home/$TARGET_USER"
# Fail early and legibly if the target account is wrong: a missing user turns
# into "install: invalid user" halfway through the grant otherwise.
id -u "$TARGET_USER" >/dev/null 2>&1 || { echo "no such local account: $TARGET_USER" >&2; exit 1; }
[ -d "$HOME_DIR" ] || { echo "no such home: $HOME_DIR" >&2; exit 1; }
AUTH="$HOME_DIR/.ssh/authorized_keys"

say "target account : $TARGET_USER"
say "authorized_keys: $AUTH"
say "mode           : $([ "$REVOKE" -eq 1 ] && echo revoke || echo grant)"
say ""

if [ "$REVOKE" -eq 1 ]; then
  say "== remove our key =="
  if grep -qF "$MARKER" "$AUTH" 2>/dev/null; then
    # grep -v exits 1 when it filters every line out, which is the normal case
    # here (ours was the only key). Build the replacement in a temp file and
    # rename, so a partial write never truncates authorized_keys.
    if [ "$APPLY" -eq 1 ]; then
      cp -a "$AUTH" "$AUTH.bak.$(date +%s)"
      TMP=$(mktemp "$AUTH.XXXXXX") || exit 1
      grep -vF "$MARKER" "$AUTH" > "$TMP" || true
      chown "$TARGET_USER" "$TMP"
      chmod 600 "$TMP"
      mv "$TMP" "$AUTH"
      say "  removed; $(grep -c . "$AUTH" || true) key(s) left, .bak kept"
    else
      say "  [dry-run] would remove our line and keep a timestamped .bak"
    fi
  else
    say "  key not present, nothing to remove"
  fi
else
  say "== 1. key =="
  run "install -d -m 700 -o '$TARGET_USER' '$HOME_DIR/.ssh'"
  run "touch '$AUTH' && chown '$TARGET_USER': '$AUTH' && chmod 600 '$AUTH'"
  if grep -qF "$MARKER" "$AUTH" 2>/dev/null; then
    say "  already installed"
  else
    run "cp -a '$AUTH' '$AUTH.bak.$(date +%s)'"
    run "printf '%s %s\n' '$KEYOPTS' '$PUBKEY' >> '$AUTH'"
    say "  appended with forwarding disabled (ssh + sftp only)"
  fi
fi

say ""
say "== 2. firewall (tailnet only) =="
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q 'Status: active'; then
  run "ufw allow in on tailscale0 to any port 22 proto tcp"
else
  say "  ufw not active — nothing to do"
fi

say ""
say "== 3. sshd: log key fingerprints (who logged in, with which key) =="
if [ -d "$(dirname "$SSHD_DROPIN")" ]; then
  if grep -qs 'LogLevel VERBOSE' "$SSHD_DROPIN"; then
    say "  already set"
  elif [ "$APPLY" -eq 1 ]; then
    printf 'LogLevel VERBOSE\n' > "$SSHD_DROPIN"
    # Validate before reloading: a bad drop-in turns into "can't ssh in at all".
    if sshd -t 2>/dev/null; then
      systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
      say "  new sessions land in /var/log/auth.log with the key fingerprint"
    else
      rm -f "$SSHD_DROPIN"
      say "  sshd config test failed — drop-in removed, nothing changed"
    fi
  else
    say "  [dry-run] would write $SSHD_DROPIN (LogLevel VERBOSE) and reload sshd"
  fi
else
  say "  no sshd_config.d on this host — skipping (add 'LogLevel VERBOSE' to sshd_config by hand if wanted)"
fi

say ""
say "== 4. current Tailscale SSH state =="
if command -v tailscale >/dev/null 2>&1; then
  TS_SSH=$(tailscale status --json 2>/dev/null | tr -d '\n' | sed -n 's/.*"TailscaleSSH":"\([^"]*\)".*/\1/p')
  say "  Self.TailscaleSSH = ${TS_SSH:-unknown}"
  if [ "$TS_SSH" = "RUNNING" ] || [ "$TS_SSH" = "running" ]; then
    say "  Tailscale SSH is ON: it will intercept port 22 on the tailnet and ignore"
    say "  authorized_keys. Either accept identity-based login (and grant the recipient"
    say "  in the ACL), or run:  sudo tailscale set --ssh=false"
  fi
else
  say "  tailscale not installed"
fi

say ""
if [ "$APPLY" -eq 1 ]; then
  say "done. verify from the other side:"
  say "  ssh -i tallon_ops_ed25519 $TARGET_USER@<node>.<tailnet>.ts.net 'hostname; whoami; uptime'"
else
  say "dry run complete. re-run with --apply to make these changes."
fi
