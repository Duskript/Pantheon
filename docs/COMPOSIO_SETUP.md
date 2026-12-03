# Connecting services (Composio)

Pantheon's onboarding wizard has a **Connect Integrations** step
(`/onboarding/integrations`) where services like Gmail, Google Calendar, Notion,
Slack and GitHub are connected over OAuth. One backend powers it: the
**Composio bridge** on `http://127.0.0.1:8789`, proxied by the WebUI under
`/api/composio/*`.

Everything here is about **one** credential: a Composio **project API key**.

---

## 0. Client installs: the Connect Accounts page is the onboarding step

A client never has a Composio account at install time, and a key typed into an
install prompt is a key nobody can rotate afterwards. So the install does not
end at `composio:false` with a docs pointer — it installs a small page the
client drives themselves:

```
client-kit/connect_accounts.py --install-service
```

That writes and enables `composio-connect.service` (a systemd **user** unit) and
prints one link:

```
LINK http://<tailnet-ip>:8790/?t=<token>
```

Prints again any time with `python3 client-kit/connect_accounts.py --print-link`.

### Whose Composio project is it?

**One project per client, owned by the client's install — never the operator's
shared project.** Composio's projects scope API keys, connected accounts, auth
configs and webhooks, so this is also Composio's own recommendation for client
isolation. Concretely:

- the operator holds an **organization** key (`x-org-api-key`, dashboard →
  Settings → Organization) and uses it only to create projects;
- each client gets a dedicated project (`travel-gem`, `acme-dental`, …) and one
  `ak_…` project key;
- **only that project key ever lands on the client box** (0600, in
  `composio-bridge/.env`). The org key never leaves operator infrastructure.

Provision the project from an operator machine:

```bash
export COMPOSIO_ORG_API_KEY=...            # operator box only
python3 client-kit/provision_composio_project.py --name travel-gem --dry-run
python3 client-kit/provision_composio_project.py --name travel-gem
#   → {"project_id": "proj_…", "name": "travel-gem", "api_key": "ak_…"}
```

Then hand the key to the install (`COMPOSIO_API_KEY=ak_… bash
install/install-pantheon.sh --client …`) or write it straight into the client's
bridge env with `--write-env <path>` and restart the bridge.

Two things this does **not** buy: the client still owns the Google consent (only
they can approve Gmail/Calendar), and the project still lives inside the
operator's organization — when a client wants full ownership, they create their
own Composio account and paste that project key on the same Connect Accounts
page. Nothing else changes.

### On the Connect Accounts page the client either

**A — has a key already** (operator provisioned it): the page opens straight on
the app list; they just click Connect per app and approve their own account.

**B — has no key**: they create their own free account at composio.dev, copy the
`ak_…` project key from Settings → API Keys and paste it. The page validates it
against Composio, writes only `composio-bridge/.env` (0600), restarts the bridge
and waits for `composio:true`.

What the page guarantees, and must keep:

| Guarantee | Why it matters |
| --- | --- |
| A `ck_` key is refused **with the reason** | The dashboard shows `ck_` on a different page; it is the #1 "connections never worked" cause |
| The key lands only in `composio-bridge/.env` (0600) | One place to rotate, never in a transcript, log or UI |
| The link token is persisted (0600) | The URL the installer printed still works tomorrow; `--rotate-token` revokes it |
| Binds loopback + tailnet only | Never `0.0.0.0`; the token gates every route |

**The account must belong to the client.** Do not install an operator's project
key, and do not reuse another client's key: the OAuth grants sit in whichever
Composio project holds the key, so a borrowed key means a borrowed identity the
client can never rotate or revoke.

---

## 1. What you need: a project API key (`ak_…`)

1. Sign in at https://dashboard.composio.dev (free tier is fine).
2. Create a project if you don't have one.
3. Open the project's **Settings → API Keys** page and create/copy the key there.
   It begins with **`ak_`**.

> **The `ck_` key will not work.** The key on the personal *Sessions & API Key*
> page starts with `ck_` and is a different credential. The bridge rejects it
> with an explicit message rather than a bare 401. This is the single most
> common reason connecting services "just never worked".

Copy the key once — the dashboard won't show it again in full.

### Least-privilege scoped key (optional)

A default project key works as-is. If you use a scoped key, grant:

- **Sessions:** read and write
- **Toolkits:** read
- **Connected accounts:** read and write

Connected-account *write* is required so **Disconnect** can revoke the provider
grant before deleting the connection.

---

## 2. Give the key to the bridge

The bridge reads `COMPOSIO_API_KEY` from `composio-bridge/.env` (gitignored,
mode 0600 — this file is authoritative for `COMPOSIO_*`):

```bash
cd ~/pantheon/composio-bridge
printf 'COMPOSIO_API_KEY=ak_your_project_key\n' > .env   # only once; keep it 0600
chmod 600 .env
```

Alternatively set `COMPOSIO_API_KEY` in the service environment, or run from the
installer prompt (`install/install-pantheon.sh`, Phase 4).

Then restart and check:

```bash
systemctl --user restart composio-bridge
curl -s http://localhost:8789/health | python3 -m json.tool
```

Expected when healthy:

```json
{
  "status": "ok",
  "composio": true,
  "configured": true,
  "key_valid": true,
  "connections": 0,
  "session_id": "trs_…"
}
```

`connections: 0` is normal before you connect anything.

---

## 3. Troubleshooting

Read `/health` (or `/config`) first — every failure is reported there, in words:

| `/health` says | Meaning | Fix |
| --- | --- | --- |
| `configured: false` | No key at all | Do §2 |
| `key_issue` mentions `ak_` / `ck_` | Wrong credential type | Copy the **project** key from **Settings → API Keys** |
| `Invalid API key: ak_…` | Key revoked or from another project | Issue a fresh project key |
| bridge unreachable | Service not running | `systemctl --user status composio-bridge` |

```bash
journalctl --user -u composio-bridge -n 40 --no-pager
curl -s http://localhost:8789/config | python3 -m json.tool   # never prints the key
```

The bridge **never exits** on a bad key: it serves `composio:false` with a reason
so the wizard can say *why*, instead of showing a dead integration panel.

---

## 4. How it works (and why it is reliable)

Adapted from [OpenMausBot](https://github.com/milind-soni/OpenMausBot)
(Apache-2.0 — see `composio-bridge/NOTICE`). Two ideas carry the reliability:

1. **A project key talks to the v3.1 REST API directly** with an `x-api-key`
   header — no SDK whose types trail the API.
2. **One reusable Tool Router Session** owns the connection state, the
   authorization links and the MCP endpoint. A stable Composio *user id* is kept
   in `~/.hermes/state/composio-bridge.json` (mode 0600); connections belong to
   that user, so a recreated Session keeps every existing grant.

Multi-account mode is on (up to 5 accounts per toolkit, explicit selection), so a
second Gmail or Slack account never silently replaces the first.

Pantheon never stores the raw Gmail/Slack/GitHub provider tokens — Composio owns
their lifecycle.

---

## 5. Day-to-day

```bash
curl -s http://localhost:8789/connectors/connected | python3 -m json.tool   # inventory
curl -s http://localhost:8789/providers | python3 -m json.tool               # connectable services
```

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | `composio`, `configured`, `key_valid`, `connections` |
| GET | `/config` | key prefix, user/session ids, state file (no secrets) |
| GET | `/providers` | the project's own auth configs |
| GET | `/connections` | connected accounts |
| POST | `/connections/connect` | `{provider, alias?}` → `{id, url}` to open |
| GET | `/connections/:id/status` | poll after authorizing |
| DELETE | `/connections/:id` | revoke upstream, then delete |
| GET | `/connectors/connected` | renderer-neutral inventory for any client |
| POST | `/execute` | `{tool, arguments}` via the Session MCP endpoint |

Apps with no Composio-managed sign-in (e.g. Xero, Buffer) need your own auth
config for that app, created in the Composio dashboard. The bridge discovers the
project's own configs automatically and enables Tool Router for them on first
use — so connecting one just works once the config exists.

---

## 6. Notes for the installer / Enterprise

- `install/install-pantheon.sh` Phase 4 prompts for the **project key** and
  writes it to `composio-bridge/.env`. `--enterprise`, `--skip-composio-prompt`
  and a blank answer all leave `project_key` empty.
- **When no key is present, Phase 4 also installs the Connect Accounts page**
  (`client-kit/connect_accounts.py --install-service` → `composio-connect.service`)
  and logs its link. That is the intended client path: the client supplies their
  own key on their own machine, and nothing ends at a docs pointer. Set
  `PANTHEON_CLIENT_LABEL="<Client Name>"` to brand the page.
- Re-print the link later with `python3 client-kit/connect_accounts.py --print-link`;
  revoke a leaked link with `--rotate-token` then
  `systemctl --user restart composio-connect`.
- The old `COMPOSIO_CONSUMER_KEY` (+ `COMPOSIO_AUTH_TOKEN`) pair is no longer
  used by this flow. `COMPOSIO_CONSUMER_KEY` is still read as a *fallback* name
  for the project key, but only when it holds an `ak_…` value.
