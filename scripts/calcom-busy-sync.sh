#!/usr/bin/env bash
# Google Calendar (Composio) -> Cal.com availability block sync.
# Cron wrapper: writes date overrides for days with Google busy blocks inside
# working hours. Silent when there is nothing to report (watchdog pattern).
set -euo pipefail
cd /home/konan/pantheon/services/twenty-bridge
exec python3 calcom_ooo_sync.py --apply --quiet
