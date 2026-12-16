#!/usr/bin/env bash
# tallon-one-step.sh — run ON TALLON'S BOX with sudo.
#
# Gives Hermes (Konan) a working shell on this machine:
#   1. turns Tailscale SSH OFF so plain OpenSSH answers :22 on the tailnet
#      (with it on, tailscaled intercepts :22 and ignores authorized_keys —
#      a cross-tailnet caller gets "tailnet policy does not permit you to SSH")
#   2. installs ONE client-dedicated public key on the account that owns ~/.hermes
#   3. opens port 22 on the tailnet interface only (ufw, if active)
#   4. turns on sshd key-fingerprint logging so every session is attributable
#
#   sudo ./tallon-one-step.sh              # auto-detect the install owner
#   sudo ./tallon-one-step.sh tallon       # or name the account
#   sudo ./tallon-one-step.sh --revoke     # remove access again
#
# ROOT is overridable only so this can be tested against a fake /home.

set -euo pipefail

KEY='ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINU2AhD5I9itqFExjEaSooMlDUCKGJZSatRnb/J4GBqL hermes-ops@pantheon-laptop -> tallon node (client-dedicated, not operator key)'
MARKER='hermes-ops@pantheon-laptop'
OPTS='no-agent-forwarding,no-port-forwarding,no-X11-forwarding'
ROOT="${ROOT:-/home}"
DROPIN=/etc/ssh/sshd_config.d/10-ops-audit.conf

say() { printf '%s\n' "$*"; }

REVOKE=0
OWNER=''
for arg in "$@"; do
  case "$arg" in
    --revoke) REVOKE=1 ;;
    -*) say "unknown flag: $arg"; exit 2 ;;
    *) OWNER="$arg" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { say "run with sudo"; exit 1; }

if [ -z "$OWNER" ]; then
  # take the directory name that owns .hermes (field-splitting the path breaks
  # as soon as ROOT is not literally /home)
  OWNER=$(find "$ROOT" -maxdepth 2 -type d -name .hermes 2>/dev/null | head -1 | xargs -r dirname | xargs -r basename)
fi
[ -n "$OWNER" ] || { say "no ~/.hermes under $ROOT — re-run as: sudo $0 <account>"; exit 1; }
id -u "$OWNER" >/dev/null 2>&1 || { say "no such account: $OWNER"; exit 1; }

AUTH="$ROOT/$OWNER/.ssh/authorized_keys"
say "install owner : $OWNER"
say "authorized_keys: $AUTH"

if [ "$REVOKE" -eq 1 ]; then
  if [ -f "$AUTH" ] && grep -qF "$MARKER" "$AUTH"; then
    cp -a "$AUTH" "$AUTH.bak.$(date +%s)"
    TMP=$(mktemp "$AUTH.XXXXXX")
    grep -vF "$MARKER" "$AUTH" > "$TMP" || true   # grep -v exits 1 when it drops every line
    chown "$OWNER" "$TMP"; chmod 600 "$TMP"; mv "$TMP" "$AUTH"
    say "key removed (backup kept alongside)"
  else
    say "key not present — nothing to remove"
  fi
  say "note: Tailscale SSH stays off. Turn it back on with: sudo tailscale set --ssh=true"
  exit 0
fi

say ""
say "1/4  Tailscale SSH off (plain OpenSSH takes :22)"
tailscale set --ssh=false 2>/dev/null || say "     tailscale not installed — skipping"

say "2/4  sshd present and enabled"
systemctl enable --now ssh >/dev/null 2>&1 || systemctl enable --now sshd >/dev/null 2>&1 || say "     could not enable sshd — check 'systemctl status ssh'"

say "3/4  install the ops key"
install -d -m 700 -o "$OWNER" "$ROOT/$OWNER/.ssh"
touch "$AUTH"
chown "$OWNER" "$AUTH"
chmod 600 "$AUTH"
if grep -qF "$MARKER" "$AUTH"; then
  say "     already installed"
else
  cp -a "$AUTH" "$AUTH.bak.$(date +%s)"
  printf '%s %s\n' "$OPTS" "$KEY" >> "$AUTH"
  say "     installed (ssh + sftp only; no agent/port/X11 forwarding)"
fi

say "4/4  tailnet-only firewall + attributable logins"
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q 'Status: active'; then
  ufw allow in on tailscale0 to any port 22 proto tcp >/dev/null 2>&1 || true
  say "     ufw: port 22 open on tailscale0 only"
else
  say "     ufw not active — nothing to open"
fi
if [ -d /etc/ssh/sshd_config.d ]; then
  printf 'LogLevel VERBOSE\n' > "$DROPIN"
  if sshd -t 2>/dev/null; then
    systemctl reload ssh >/dev/null 2>&1 || systemctl reload sshd >/dev/null 2>&1 || true
    say "     sshd logs key fingerprints to /var/log/auth.log"
  else
    rm -f "$DROPIN"
    say "     sshd config test failed — drop-in removed, logging unchanged"
  fi
fi

say ""
say "done. tell Konan, and he will verify from his side:"
say "  ssh -i tallon_ops_ed25519 $OWNER@<this-node>.<his-tailnet>.ts.net 'hostname; whoami'"
say "revoke anytime:  sudo $0 --revoke"
