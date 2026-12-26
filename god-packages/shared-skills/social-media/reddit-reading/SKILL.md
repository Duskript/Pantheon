---
name: reddit-reading
description: "Read Reddit: subreddits, search, threads, users. No browser."
version: 1.0.0
author: Teknium (teknium1), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Reddit, Social Media, Research, Discussions, Community]
    related_skills: [rss-feeds, grounded-citations, blocked-page-recovery, xurl]
---

# Reddit Reading Skill

Reads Reddit content — subreddit listings, site or subreddit search, full threads with
comments, and user activity — from a server or headless machine where the normal routes
are dead. It does not post, vote, or log in as a user. Idea credit: the per-platform
backend routing in [Agent Reach](https://github.com/Panniantong/Agent-Reach).

## When to Use

- "What is r/LocalLLaMA saying about X", "find Reddit threads on Y", "summarise this
  Reddit thread", "what has u/someone posted lately".
- Any `reddit.com` URL the user shares. `web_extract`, `browser_navigate` and the
  `.json` endpoints all fail from server IPs (403 or a "Prove your humanity" wall);
  this skill is the working path.
- Not for posting, voting, messaging, or anything needing a user login.

## Prerequisites

**None.** No Reddit account, login, cookie, or API key is needed. With no credentials the
script tries Reddit's public Atom feeds (`.rss`) once, then falls back to the **Arctic
Shift** archive (`arctic-shift.photon-reddit.com/api`) — a zero-credential, read-only
archive of posts and comments that still answers from blocked IPs. The archive returns
real scores on older posts but snapshot values (often `1`) on very recent ones, and it has
no full-text index, so `search` filters only the fetched recent window.

> **Status 2026-12-06 — the anonymous `.rss` backend is dead from this host; the script
> now reads through the Arctic Shift archive instead.** Verified this run: `.rss` returns
> **429 with an empty body** (or 404/403 depending on the endpoint), while the archive
> answers 200 JSON. The script's `doctor` reports this as `anonymous_feed: HTTP 429` plus
> `archive_api: ok`, and every read command (`sub`, `search`, `thread`, `user`)
> transparently falls back to the archive — you do not pass a flag and you should not
> hand-roll `curl` any more. `sub`, `thread` and `user` were all exercised live against
> the archive on 2026-12-06. Egress here is residential (Cable One, Pocatello ID), so this
> is route policy, not an ASN ban — a VPN/proxy is not the fix. For full-text search or
> live scores, register the app credentials below; `oauth.reddit.com` is a different host
> and route class from the blocked one.

**Optional upgrade (app credentials, still no user login):** for sustained use or full
data, a free "script" type app gives ~100 QPM, real full-text search and live scores. Put
its two values in `~/.hermes/.env`:

> **App creation is closed as of 2026-12-06 — do not budget time for it.** Reddit gates
> `POST /api/updateapp` server-side. The form renders, reCAPTCHA passes, submit returns an
> inline `Max clients have been reached` next to the `create app` button. That is **not** a
> per-account slot cap and **not** a browser/bridge fault: an account with *zero* apps hits
> the same line, and deleting apps frees nothing. Reddit's Responsible Builder Policy now
> routes new access through an access request (personal/hobby use routinely denied); the
> r/redditdev phrasing is "You cannot create any more applications if you are a developer on
> 0 or more applications". **Only already-issued apps still work** — if `~/.hermes/.env`
> already holds `REDDIT_CLIENT_ID`/`SECRET`, the OAuth path is live and worth keeping. If it
> does not, stay on the archive; the fix is not tooling, cookies or captcha.

```
REDDIT_CLIENT_ID=...
REDDIT_CLIENT_SECRET=...
```

This is an application registration, not a login: the script uses the app-only
`client_credentials` grant, never a username, password, or browser cookie, and never
acts as the user. With both values set it switches to the OAuth API automatically
(~100 requests per minute, scores, nested comments, `num_comments`); if they are
missing or rejected it falls back to the anonymous feeds and says so on stderr.

| | Anonymous (Atom → archive fallback) | OAuth app credentials |
|---|---|---|
| Setup | nothing | 1-minute app registration, two `.env` values |
| Rate limit | Atom ~1/minute/IP; archive bursty, script retries 422/429 twice | ~100 requests / minute |
| Thread data | archive: post + comments with scores and parent-derived depth | nested comments, scores, comment counts |
| Search | archive: term filter over the fetched recent window only | real full-text search |
| Acts as a user | no | no |

## How to Run

Run every command through `terminal` with the skill-relative script path:

```bash
python3 scripts/reddit.py doctor                                  # which backend, current rate-limit window
python3 scripts/reddit.py sub LocalLLaMA --sort hot --limit 15
python3 scripts/reddit.py search "hermes agent" --sub LocalLLaMA --sort new
python3 scripts/reddit.py thread https://www.reddit.com/r/x/comments/abc123/slug/ --limit 40
python3 scripts/reddit.py user spez --limit 10
python3 scripts/reddit.py --json search "topic"                  # machine-readable
```

## Quick Reference

Every command works on every backend; the script chooses the backend, you never pass a flag.

| Need | Command | Anonymous (archive fallback) | OAuth |
|---|---|---|---|
| Subreddit front page | `sub NAME --sort hot\|new\|top\|rising [--time week]` | ✔ recency-ordered | ✔ |
| Search all of Reddit | `search "q" --sort relevance\|new\|top\|comments` | ~ recent-window term filter | ✔ |
| Search one subreddit | `search "q" --sub NAME` | ~ recent-window term filter | ✔ |
| Thread + comments | `thread URL --limit N` | ✔ comments + scores, creation order | ✔ nested, scores |
| User posts/comments | `user NAME` | ✔ | ✔ |
| Backend + reachability | `doctor` | ✔ (`anonymous_feed`, `archive_api`) | ✔ |

## Procedure

① `doctor` once per task if you have not called it this session — it prints
`active_backend`, `anonymous_feed` (Reddit's own route) and `archive_api` (the fallback).
`anonymous_feed: HTTP 429/404` with `archive_api: ok` is the normal state on this host,
and reads still work.

② Plan your calls before making them, but the throttle is no longer one request a
minute. The archive answers in ~1-3 s per call and tolerates several sequential requests;
under burst it returns 422/429 and the script retries twice with backoff. Ten reads in a
row is fine; a tight loop of dozens is not. Prefer one `search --sub` over several `sub`
listings, and read one thread rather than the whole listing.

③ For "what is the community saying" questions, read the thread bodies (`thread`) rather
than stopping at titles; the listing only carries the first ~300 characters of each post.

④ Cite the permalink (`url` field), not the listing page, when the result feeds a report.
`grounded-citations` registers these URLs like any other source.

⑤ If the user needs sustained Reddit access (monitoring, more than ~10 calls), stop and
ask them to register the app credentials (Prerequisites) rather than grinding through the
throttle. Tell them plainly: it is a free app registration, not logging Hermes into their
account. Never ask for a Reddit password or browser cookies.

⑥ **Share links and long post bodies.** Reddit's `/s/<id>` share links (from the mobile
app) are opaque redirects — `web_extract` rejects them as invalid URLs and `thread`
cannot use them directly. Resolve first:

```bash
curl -sS -o /dev/null -w '%{url_effective}\n' -L -A 'Mozilla/5.0' 'https://www.reddit.com/r/<sub>/s/<id>'
# -> https://www.reddit.com/r/<sub>/comments/<postid>/<slug>/?share_id=...
```

Then pass the resolved `/comments/<postid>/…` URL to `thread` (the script copes with the
query string). For the **full self-text** of a long post, fetch it by ID from the archive:

```bash
curl -sS -A 'hermes-agent/1.0 (reddit-reading skill)' \
  'https://arctic-shift.photon-reddit.com/api/posts/ids?ids=<postid>' | python3 -c "
import json,sys; d=json.load(sys.stdin); p=d['data'][0] if isinstance(d,dict) and 'data' in d else d[0]; print(p['title']); print(p['selftext'])"
```

Read the whole selftext before answering a "what do you think of this post" ask — links
to repos, roadmaps and caveats live at the very end, past where the `thread` printout
cuts off.

## Pitfalls

- `www.reddit.com/…/.json`, `api.reddit.com` and `old.reddit.com` return 403 or an
  empty "Welcome to Reddit" shell for datacentre IPs. Do not fall back to them; do not
  spoof a browser User-Agent (also 403).
- `r.jina.ai` and the `browser_navigate` tool hit the same block ("blocked by network
  security" / humanity check). `blocked-page-recovery`'s Wayback route can still recover
  an **old** thread that was archived; it cannot fetch fresh ones.
- `thread` prints a long self-text **truncated** (it cuts mid-sentence after a few
  thousand characters) — do not summarize or judge a post from that printout. Use the
  `posts/ids` archive call (Procedure ⑥) for the complete body.
- The archive's `search` is **not** a full-text index: it fetches the most recent N posts
  for the subreddit (or site-wide) and filters title/self-text by term. A thin result
  means "nothing recent matches", not "nothing on Reddit". Real search needs OAuth.
- Archive `score` values are ingest snapshots: older posts carry real scores, posts from
  the last few hours usually show `1`. Do not rank recency-sensitive answers by archive
  score; use `--sort new`.
- `thread` through the archive fetches at most `min(limit*4, 100)` comments and derives
  reply depth from `parent_id` chains — deep threads get truncated, not reordered.
- The archive answers **403 to the default `Python-urllib/x.y` User-Agent**. Always send
  a descriptive UA (the script does). A 403 with a valid UA instead means burst rate
  limiting — back off a few seconds, do not switch routes.
- Do not spoof a browser User-Agent against `www.reddit.com` itself; it is also 403, and
  `www.reddit.com/…/.json`, `api.reddit.com` and `old.reddit.com` stay blocked.
- **A 403 does not mean the browser session died.** When driving a real logged-in browser
  (`opencli browser <profile> eval`, `fetch` from inside the page), classify the block
  before touching cookies: `/api/v1/me` 200 + `/r/<sub>/` HTML 200 + `/r/popular.json` and
  `/r/<sub>/about.json` 200 mean the identity is fine and only the **listing/search** class
  is blocked at whatever host you hit. Re-login, `--site-session` variants and profile
  resets cannot change a route-shaped block. opencli surfaces it as
  `SyntaxError: Unexpected token '<'` because it `JSON.parse`s the block page — that is the
  symptom, not the cause.
- Never paste `REDDIT_CLIENT_SECRET` into a chat or log; the script reads it from the
  environment only.
- Do not "fix" a 429 by retrying in a loop or adding a proxy; the throttle is per IP and
  the script already waits out the window once. More than one 429 in a row means the
  task needs the app credentials.

## Verification

`python3 scripts/reddit.py doctor` must print `archive_api: ok`, and
`sub LocalLLaMA --sort new --limit 3` must print three `reddit.com/r/LocalLLaMA/comments/`
links in a couple of seconds. `anonymous_feed: HTTP 429` (or 404/403) alongside
`archive_api: ok` is expected and healthy — it means the script took the fallback. With
credentials set, `doctor` prints `active_backend: oauth` and `thread …` shows live scores.

If `archive_api` is not `ok`, check the route directly before blaming the caller:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -A 'hermes-agent/1.0 (reddit-reading skill)' \
  'https://arctic-shift.photon-reddit.com/api/posts/search?subreddit=LocalLLaMA&limit=1&sort=desc'
```

`200` means the route is fine and the script can read Reddit; `403` usually means the
request went out with a default urllib/curl UA or you are burst-limited; `422` with these
valid parameters means transient burst throttling — wait a few seconds and retry.
