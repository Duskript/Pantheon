#!/usr/bin/env python3
"""Push a Hermes alert to the Android phone.

Two delivery paths, both over the existing adb link:
  * broadcast  -> posts a notification on the priority's own channel (own sound)
  * am start   -> opens the full-screen, must-dismiss AlertActivity

Background activity starts from a broadcast receiver are blocked by Android, so the
full-screen path is a separate explicit `am start` — that is the only reliable way to
take over an *unlocked, in-use* phone.

Priority ladder (Hermes Notify app, channel per level):
  low        soft bell, notification only
  normal     two-tone chime, notification only
  high       triple ping + full-screen alert, dismiss or snooze
  critical   looping siren + full-screen alert, back press refused, must dismiss

Examples:
  phone-notify.py --priority high --title "Build failed" --body "conductor-ui job 41"
  phone-notify.py --priority low  --title "Brief ready" --body "Dawn patrol landed"
  phone-notify.py --priority critical --title "Card declined" --body "TheoForge SaaS" --tag billing
"""
import argparse
import shlex
import subprocess
import sys
import time

PKG = "com.theoforge.hermesnotify"
COMPONENT_RECEIVER = PKG + "/.NotifyReceiver"
COMPONENT_ALERT = PKG + "/.AlertActivity"
ACTION_NOTIFY = "com.theoforge.hermes.NOTIFY"
PRIORITIES = {"low": 0, "normal": 1, "high": 2, "critical": 3}


def adb(serial, *args, check=True, timeout=60):
    cmd = ["adb"] + (["-s", serial] if serial else []) + list(args)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and res.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)} -> {res.returncode}: "
                           f"{(res.stderr or res.stdout).strip()}")
    return res.stdout


def pick_serial(explicit):
    out = adb(None, "devices")
    devices = [ln.split("\t")[0] for ln in out.splitlines()[1:] if "\tdevice" in ln]
    if explicit:
        if explicit not in devices:
            raise RuntimeError(f"{explicit} is not an authorized adb device "
                               f"(connected: {devices or 'none'})")
        return explicit
    if not devices:
        raise RuntimeError("no adb device connected")
    if len(devices) > 1:
        # Two phones can be attached (Pixel 6 over USB, Pixel 9 over Wi-Fi); the
        # one actually running Hermes Notify is the delivery target.
        for candidate in devices:
            if installed(candidate):
                return candidate
        raise RuntimeError(f"Hermes Notify is not installed on any of {devices}; "
                           f"install ~/projects/hermes-notify/HermesNotify.apk")
    return devices[0]


def installed(serial):
    out = adb(serial, "shell", "pm", "list", "packages", PKG, check=False)
    return PKG in out


def notify_argv(serial, priority, title, body, tag, snooze, launch):
    # Values must be shell-quoted: adb joins its argv into one remote shell command, so
    # an unquoted "Build failed" would arrive as --es title Build + a stray 'failed'.
    return ["shell", "am", "broadcast", "-a", ACTION_NOTIFY, "-n", COMPONENT_RECEIVER,
            "--es", "title", shlex.quote(title), "--es", "body", shlex.quote(body),
            "--ei", "priority", str(priority), "--es", "tag", shlex.quote(tag),
            "--ez", "launch", "false", "--ez", "snooze", "true" if snooze else "false"]


def alert_argv(serial, priority, title, body, tag, snooze):
    return ["shell", "am", "start", "-n", COMPONENT_ALERT,
            "--es", "title", shlex.quote(title), "--es", "body", shlex.quote(body),
            "--ei", "priority", str(priority), "--es", "tag", shlex.quote(tag),
            "--ez", "snooze", "true" if snooze else "false"]


def verify(serial, tag, launched):
    problems = []
    shade = adb(serial, "shell", "dumpsys", "notification", "--noredact", check=False)
    if not any(tag in line and PKG in line for line in shade.splitlines()):
        problems.append(f"notification tag '{tag}' not found in the shade")
    if launched:
        acts = adb(serial, "shell", "dumpsys", "activity", "activities", check=False)
        if "hermesnotify/.AlertActivity" not in acts:
            problems.append("AlertActivity is not in the activity stack")
    return problems


def main():
    ap = argparse.ArgumentParser(description="Send a Hermes alert to the phone.")
    ap.add_argument("--priority", default="high", choices=sorted(PRIORITIES))
    ap.add_argument("--title", required=True)
    ap.add_argument("--body", default="")
    ap.add_argument("--tag", default="hermes", help="stable id; same tag replaces the card")
    ap.add_argument("--serial", default=None, help="adb serial (default: first device)")
    ap.add_argument("--no-launch", action="store_true",
                    help="notification only, never take over the screen")
    ap.add_argument("--no-snooze", action="store_true", help="hide the Snooze button")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    priority = PRIORITIES[args.priority]
    launch = (not args.no_launch) and priority >= PRIORITIES["high"]
    snooze = not args.no_snooze

    serial = pick_serial(args.serial)

    if args.dry_run:
        print("adb -s", serial, " ".join(notify_argv(serial, priority, args.title,
                                                     args.body, args.tag, snooze, launch)))
        if launch:
            print("adb -s", serial, " ".join(alert_argv(serial, priority, args.title,
                                                        args.body, args.tag, snooze)))
        print(f"(launch={launch}, snooze={snooze}, priority={args.priority})")
        return 0

    if not installed(serial):
        raise RuntimeError(f"{PKG} is not installed on {serial}; "
                           "build and install ~/projects/hermes-notify/HermesNotify.apk")

    adb(serial, *notify_argv(serial, priority, args.title, args.body, args.tag, snooze, launch))
    if launch:
        time.sleep(1)
        adb(serial, *alert_argv(serial, priority, args.title, args.body, args.tag, snooze))

    if args.no_verify:
        print(f"sent {args.priority} -> {serial} (unverified)")
        return 0

    time.sleep(2)
    problems = verify(serial, args.tag, launch)
    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        return 4
    print(f"sent {args.priority} -> {serial}: verified "
          f"({'notification + full-screen alert' if launch else 'notification'})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(3)
