# Doc Discipline — Drift Report

**Generated:** 2026-12-22 03:01:28 MST
**Severity counts:** 0 drift, 0 warn, 3 info

**Skill:** `doc-discipline` (`~/pantheon/god-packages/shared-skills/doc-discipline/`)
**Script:** `~/pantheon/scripts/doc-discipline-verify.py`
**Schedule:** 0 3 * * * (system cron, no god binding)

---

## 🔵 INFO

### pantheon-unpushed
- **Claim:** Pantheon is in sync with origin/main (or uncommitted work is acceptable)
- **Actual:** 4 unpushed commit(s) in ~/pantheon/
- **Where:** `/home/konan/pantheon`
- **Fix:** Run `cd ~/pantheon && git log --oneline origin/main..HEAD` to review; push if ready

### olympus-uncommitted
- **Claim:** Olympus-UI working tree clean
- **Actual:** 313 uncommitted change(s) in ~/Olympus-UI/
- **Where:** `/home/konan/Olympus-UI`
- **Fix:** Commit or stash before next session; consider applying doc-discipline skill first

### bundles-stale
- **Claim:** Compiled bundles in webui/static/assets/ are recent (within 48h)
- **Actual:** newest bundle is 3274.3h old
- **Where:** `/home/konan/pantheon/webui/static/assets`
- **Fix:** If Olympus-UI source has uncommitted changes, build and deploy via deploy-olympus.sh

---

## What to do

1. **drift findings (🔴):** These are real problems. Fix before the next commit. If the doc-discipline skill is being followed, these should be 0.
2. **warn findings (🟡):** Soft signals. Doc is stale, or a build claim is drifting. Decide if it's worth a session or if the next natural change will address it.
3. **info findings (🔵):** Informational. Unpushed commits, uncommitted WIP, stale bundles. Decide if these are intentional.

If you disagree with a finding, edit this report or update the canonical doc — do not silence the script.
