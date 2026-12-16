# openui-discord

OpenUI Lang → **native Discord Components V2** cards, as a local HTTP sidecar.

Built for Pantheon: Hermes is Python, `@openuidev/channels` is TypeScript. This
service is the single boundary between them — one npm dependency tree, one
loopback port, one bearer token.

**Live proof:** card `1581608130029289532` in `#general` — accent container,
field grid, a rasterized chart rehosted on `cdn.discordapp.com`, two buttons.

## Why a sidecar (and not a Discord library in the gateway)

- `@openuidev/channels` is a **payload layer** — it never owns webhooks or tokens.
- The gateway stays Python; the npm/TS surface is isolated here.
- If the package churns (it is `0.3.0`, pre-1.0), we swap it without touching Hermes.

## HTTP API

Loopback only (`127.0.0.1:8795`). Every route except `/health` needs
`Authorization: Bearer $OPENUI_TOKEN`.

| Route | What it does |
|---|---|
| `GET /health` | liveness, token presence, state dir |
| `GET /prompt` | the 9,879-char system prompt the model **must** be given |
| `POST /render` | program → posted (or edited) card |
| `POST /interaction` | deterministic re-render after a button/select click |
| `GET /state/{message_id}` | the persisted `{ source, state }` |

### Render

```bash
curl -s -X POST http://127.0.0.1:8795/render \
  -H "Authorization: Bearer $OPENUI_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"source": "root = Root([h])\nh = Header(\"Hello\")", "channel_id": "1499851385704022088"}'
```

Body fields: `source` (required), `channel_id` (required), `message_id` (edit in
place instead of posting), `theme` (`dark`/`light`), `dry_run`.

`dry_run: true` returns the exact Components V2 payload plus chart byte counts and
**never calls Discord** — that is the safe smoke test.

### Interaction

```bash
curl -s -X POST http://127.0.0.1:8795/interaction \
  -H "Authorization: Bearer $OPENUI_TOKEN" \
  -d '{"message_id":"1581608130029289532","action_id":"el_1"}'
```

Re-runs the *same program* against updated `$state` and PATCHes the message.
No model call. `source`/`state`/`channel_id` are read from the state store if not
supplied.

## Components available to the model

`Header`, `Text`, `Markdown`, `Context`, `Field`, `Fields`, `Divider`, `Quote`,
`Code`, `List`, `Table`, `Image`, `Section`, `Chart`, `Button`, `LinkButton`,
`Actions`, `Option`, `Select`, `TextInput`, `TextArea`, `NumberInput`, `Form`,
`Root`.

Discord has no in-message text inputs — `Form` renders as one button that opens a
**modal**.

## Gotchas learned the hard way

- **`message.attachments` is empty for component-hosted files.** When a media
  gallery or file component references `attachment://chart_0.png`, Discord
  rehosts the PNG and rewrites the reference **inside the component** to a
  `cdn.discordapp.com/.../chart_0.png` URL. `attachments` stays `[]`. Verify via
  the component URL, never via `attachments` — this cost an hour of chasing a
  "broken upload" that was never broken.
- **Multipart still needs the attachments list.** Uploads go as
  `multipart/form-data` with `payload_json` + `files[n]` parts, and the payload
  must list `attachments: [{ id, filename }]` or the file part is ignored.
- **`recharts` must be 2.x.** recharts 3 lays out in effects that never run during
  server-side rendering, so charts come out blank.
- **V2 forbids `content` and `embeds`.** All text lives in components. The library
  enforces Discord's caps (40 components / 4,000 chars) and truncates with a
  warning.
- **Mentions are neutered.** Every payload ships
  `allowed_mentions: { parse: [] }`, so a card can never ping a user, role or
  `@everyone`.

## Setup

```bash
npm install
mkdir -p ~/.hermes
printf 'OPENUI_TOKEN=%s\n' "$(openssl rand -hex 32)" > ~/.hermes/openui-discord.env
printf 'PORT=8795\nHOST=127.0.0.1\nCHART_THEME=dark\n' >> ~/.hermes/openui-discord.env
chmod 600 ~/.hermes/openui-discord.env
systemctl --user enable --now openui-discord.service
```

`run.sh` pulls exactly **one** secret out of `~/.hermes/.env`
(`DISCORD_BOT_TOKEN`) instead of sourcing the whole file, so the model and search
credentials never enter this process.

### Environment

| Var | Default | Meaning |
|---|---|---|
| `OPENUI_TOKEN` | — | required; bearer for the HTTP API |
| `DISCORD_BOT_TOKEN` | from `~/.hermes/.env` | required to post |
| `PORT` / `HOST` | `8795` / `127.0.0.1` | bind address |
| `CHART_THEME` | `dark` | chart palette |
| `STATE_DIR` | `./.state` | `{ source, state }` store |
| `STATE_RETENTION_DAYS` | `30` | prune horizon |

## Files

| Path | Role |
|---|---|
| `server.mjs` | HTTP API, auth, routing |
| `src/payload.mjs` | engine binding, render, chart rasterization |
| `src/discord.mjs` | REST transport (create/edit/fetch, multipart, 429 handling) |
| `src/store.mjs` | atomic per-message `{ source, state }` store |
| `cli.mjs` | render a file from the shell (`--dry`, `--message` to edit) |
| `probe.mjs` | one-shot engine probe, no Discord calls |
| `test_e2e.mjs` | 23 assertions incl. read-back from Discord |
| `bridge.mjs` | gateway client: component clicks -> `POST /interaction` |
| `run-bridge.sh` | entry point for `openui-discord-bridge.service` |

## Tests

```bash
node probe.mjs                  # engine shapes, no network
node cli.mjs --file examples/card.openui --dry
node test_e2e.mjs <channel_id>  # posts, verifies via Discord, deletes itself
```

## Interaction bridge (`bridge.mjs`)

Clicks arrive on a gateway connection, never an HTTP service, so a second
resident process closes the loop:

```
Discord --INTERACTION_CREATE--> bridge (intents = 0)
                                     |
                     GET /state/<message_id>     404 -> not ours, stay silent
                                     |  200
                     ACK type 6 (DEFERRED_UPDATE_MESSAGE)   < 3s or Discord expires the click
                                     |
                     POST /interaction {message_id, channel_id, action_id, value}
                                     |
                              sidecar edits the card in place
```

- **Ownership, not a `custom_id` prefix, decides routing.** The engine names
  components `el_0`, `el_1`, … and selects after their binding (`pick`) — generic
  enough that prefix matching would hijack another bot's buttons.
  `GET /state/<message_id>` answers "did we author this card" exactly.
- **ACK before render.** Chart rasterization can outlast Discord's 3-second
  interaction window; the deferred update holds the card in place while the
  sidecar works, then edits it.
- **Intents are 0.** Interactions need no privileged or guild intent, so this
  process cannot read messages or members even if it were asked to.
- **No race.** Hermes' Discord adapter registers no component/button listener, so
  nothing else competes for the same click.

Run as `openui-discord-bridge.service` (`run-bridge.sh` pulls the same two secrets
as `run.sh`). The forward path is provable without a human click:

```bash
./run-bridge.sh --self-test <message_id> <custom_id> [value]
# owns <message_id>: true
# /interaction -> 200 {"ok":true,"state":{...},"charts":N}
```

## Not done yet

- **Forms (modals).** `Form(...)` renders as a button that should open a modal
  (interaction response type 9) and then consume `MODAL_SUBMIT` (type 5), whose
  field values become the `patch`. The bridge ignores non-`MESSAGE_COMPONENT`
  interactions, so a Form button ACKs and then does nothing.
- **Streaming previews.** `createCardPreview` is available for debounced partial
  renders; not wired because Pantheon posts finished cards, not token streams.
