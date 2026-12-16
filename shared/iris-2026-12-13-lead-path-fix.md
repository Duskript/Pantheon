# Iris — contact-form lead path was silently dead; fixed 2026-12-13

**Scope change:** Marvin and Hephaestus retired 2026-12-13. Iris owns the entire website
surface now — design, Caddy routes, deploys, forms/endpoints, DNS, backups. The
"Iris does not wire backends" boundary is void.

**What was broken.** With the `theoforge-bridge` (100.68.106.59:4323, Marvin's) dead:

- `theoforge` contact form → `webhooks.theoforgesolutions.com/theoforge-contact`
  → `form-handler.py` on relay-7 → **wrote JSONL, then failed the bridge forward**
  (`Connection refused`) → returned `200 {"status":"saved_locally"}`.
- `modal.js` treats any 200 as success and shows "Got it, we'll be in touch."
- **Net effect: leads were captured to a single unbaked-up JSONL on relay-7's disk and
  nobody was notified.** Same silent-lead-loss shape as the 2026-06-20 incident, via a
  different route. Confirmed all three steps by live probe, not inference.

**Fix shipped and verified (relay-7).**

- `/usr/local/bin/form-handler.py` → **v3**. Backup:
  `form-handler.py.bak-20261213-174152-pre-iris-v3`.
- New order: JSONL write → **Resend notification** → best-effort legacy bridge (no-op).
- Key in `/home/konan/.hermes/leads.env` (0600, konan-owned; unit runs `User=konan`).
- From `TheoForge Leads <leads@theoforgesolutions.com>`, to `konan.rudolph@proton.me`,
  `reply_to` = the lead's own address.
- New audit log `/home/konan/.hermes/form-delivery.jsonl` — per-lead `notify_ok`, Resend
  id, error, bridge state. This is what proves the notify layer, not the HTTP 200.
- E2E proof: `POST https://webhooks.theoforgesolutions.com/theoforge-contact` →
  `{"status":"sent","via":"resend","id":"01a2707f-5795-7bbb-b7fc-32f54340bb83"}`, and a
  matching delivery-log row with `notify_ok: true`.
- `modal.js` unchanged — all four copies already point at the same URL.
- JSONL snapshotted to `/home/konan/backups/lead-capture/` (it had no backup before).

**Watch item.** `theoforgesolutions.com` reports `partially_failed` in Resend `/domains`,
though sends are accepted and deliver. Worth a DNS/Resend records pass.

**Not mine / not touched.** relay-7 has 3 failed systemd units (`nats-server`,
`nvidia-persistenced`, `systemd-networkd-wait-online`) — none website-related.

**Skill updated:** `theoforge-lead-capture` restored from archive to
`skills/pantheon/`, with a STATUS banner at the top pointing at the v3 wire.
