# Hermes ops access → Tallon's node (separate tailnet)

Goal: Konan/Hermes can open a shell on Tallon's box and adjust his Hermes/Pantheon
install, without either side joining the other's tailnet wholesale, and without any
operator credential living on his box.

Same problem as relay-7 (June) but the direction flipped: there we shared a node
*out* to his tailnet; now his node comes *in* to ours.

---

## Path A — Tallon shares his node into Konan's tailnet (recommended)

Tailscale's own model for exactly this. His console, two steps.

**1. Share the machine** (https://login.tailscale.com/admin/machines → his box →
`…` → *Share*):
- Use **Share using a link** (Konan signs in with GitHub → identity is `Duskript@github`,
  email invites are unreliable for GitHub-auth users).
- Tick **Allow SSH** only if he keeps Tailscale SSH on; with it off, the share alone is
  enough for plain `ssh`.

**2. One ACL grant on his side.** The tailnet that *owns* the node owns the policy —
our side cannot grant ourselves. Add to his policy file:

```jsonc
"grants": [
  { "src": ["duskript@github"], "dst": ["tag:hermes-ops", "pantheon-*"], "ip": ["22"] }
],
"tagOwners": { "tag:hermes-ops": ["autogroup:admin"] }
```

…and tag the node `tag:hermes-ops` (Machines → *Edit tags*). If he has no policy file yet,
the default `autogroup:member` → `autogroup:self` rules cover his own users; our identity
still needs the explicit `src` line.

**3. On his box, run the grant script** (as root):

```bash
sudo ./setup-ops-key.sh            # dry run, shows every change
sudo ./setup-ops-key.sh --apply
```

It installs one **client-dedicated** public key into the install owner's
`authorized_keys` with forwarding disabled, opens port 22 on `tailscale0` in ufw, and
turns on sshd `LogLevel VERBOSE` so every session we open is attributable in
`/var/log/auth.log`. `--revoke --apply` undoes all of it.

**4. From this laptop:**

```bash
ssh -i ~/pantheon/ops/tallon-access/tallon_ops_ed25519 <user>@<host>.<his-tailnet>.ts.net
```

MagicDNS for a shared node only works fully-qualified: `<host>.<tailnet>.ts.net`. The
short name will not resolve.

### What this does and does not expose

- Only the share recipient (`Duskript@github`) sees the node — it is invisible to any
  other user on our tailnet.
- The node is **quarantined** by default: it answers our inbound connections and cannot
  start connections toward us. One-way, by design.
- No public port, no funnel, no public IP change on his side.
- Revocation: he removes the share (one click) and runs `--revoke --apply`. Either action
  alone cuts us off.

### If he keeps Tailscale SSH enabled

`tailscale --ssh` intercepts port 22 on the tailnet and **ignores `authorized_keys`**, so
our key does nothing and authentication becomes identity-based: the node must be *tagged*
and his ACL must allow the recipient to SSH. Two valid worlds — pick one:

- Tailscale SSH off (`sudo tailscale set --ssh=false`) → plain OpenSSH + our key. Most
  predictable, matches what we already learned on relay-7.
- Tailscale SSH on → skip the key, tag the node, allow `duskript@github` in the `ssh`
  section with `users: ["autogroup:nonroot", "root"]`.

---

## Path B — reverse tunnel through relay-7 (no tailnet changes at all)

Works when he will not touch the ACL, or when his box sits behind something that blocks
inbound. relay-7 is already shared into his tailnet, so his box can dial it.

On relay-7 we create a `tallon-tunnel` account with `restrict` (no shell, forwarding only).
On his box, one systemd unit:

```ini
# /etc/systemd/system/tallon-ops-tunnel.service
[Unit]
Description=Ops reverse tunnel to relay-7
After=network-online.target tailscaled.service

[Service]
User=tallon
ExecStart=/usr/bin/ssh -NT -o BatchMode=yes -o ExitOnForwardFailure=yes \
  -o ServerAliveInterval=30 -i /etc/tallon-ops/tunnel_ed25519 \
  -R 127.0.0.1:2222:localhost:22 tallon-tunnel@100.100.46.52
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

We then reach his box as `ssh -p 2222 <user>@127.0.0.1` from relay-7. He can kill access
by `systemctl disable --now tallon-ops-tunnel`, and we can kill it by deleting the account.

Trade-off: relay-7 becomes a hop into a client box, the audit trail is split across two
hosts, and it needs a live long-running ssh. Cleaner to read, worse to maintain.

---

## Path C — no standing access

I hand him a script or a diff, he runs it and pastes the output. Zero trust change, but a
round-trip per change; fine for one-off fixes, painful for iterative work.

---

## House rules that apply on every path

- The key here is **dedicated to Tallon's box**. It is not Konan's `id_ed25519` and is
  never reused for another client.
- Nothing of Konan's goes into his install: no fleet `.env`, no operator API keys, no
  Pantheon MCP token, no `auth.json` from this laptop. His install keeps his own provider
  key and his own Discord app. Access ≠ credential custody.
- Nothing of his comes back here: no copy of his `.env`, his keys, or his `~/.hermes`
  into operator configs or another client's install.
- Read before write, and keep a change note on his box (`~/ops-changes.log`) so his own
  god/assistant can see what was touched and when.
- Snapshot/backup before anything structural (`hermes update`, repo pull, unit rewrites).

---

## Discovered 2026-12-06 (share accepted)

| Fact | Value |
|---|---|
| node (as it appears in our tailnet) | `pantheon` — short hostname collides with our laptop, always address by IP/FQDN |
| tailnet FQDN | `pantheon.tailde7cf9.ts.net` |
| tailscale IP | `100.111.117.59` |
| owner identity on his tailnet | `digitalon01@` |
| OS | linux |
| port 22 banner | `SSH-2.0-Tailscale` → Tailscale SSH is intercepting :22 |

**Blocker hit:** with Tailscale SSH on, both `ssh digitalon01@…` and `ssh root@…` (and
`tailscale ssh`) answer `tailnet policy does not permit you to SSH to this node`. Our
installed key is never consulted, because tailscaled owns :22 before sshd sees it. Docs
confirm the allowed shape is user → **shared *tagged*** device; an untagged shared node has
no usable identity path without an ACL rewrite on his side.

Resolution: flip it to plain OpenSSH (`sudo tailscale set --ssh=false`), install the ops key,
done. Clearing the share does not clear the key, so revoke both or neither.

---

## Access verified 2026-12-06

```
ssh tallon          # 100.111.117.59, user tallon, tallon_ops_ed25519
ssh tallon-fqdn     # pantheon.tailde7cf9.ts.net (MagicDNS resolves, pinned separately)
```

Root cause of the two failed rounds, in order:

1. Tailscale SSH was intercepting :22 → `tailnet policy does not permit you to SSH to this node`.
   Fixed by `tailscale set --ssh=false` on the box.
2. The short paste block appended the key as **root** and never chowned it. OpenSSH
   `StrictModes` (default) silently ignores a key file not owned by the login user, so sshd
   offered publickey, we offered the right key, and it was discarded with no hint. `chown` to
   the login user fixed it. `tallon-one-step.sh` always did this; the hand-pasted version did not.
3. The Linux account is `tallon`, not the tailnet identity `digitalon01@` — guessing from the
   identity was wasted effort.

Host key pinned: ed25519 `SHA256:2IsrVWVcySK1YV/h4maBnxoY2BJ37eUUJjyWef+n3uY`
(matches `/etc/ssh/ssh_host_ed25519_key.pub` on the box).

Durable runbook: skill `tallon-node-remote`.
