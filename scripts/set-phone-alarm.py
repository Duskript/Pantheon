#!/usr/bin/env python3
"""Set an alarm on the Android phone (Pixel 9) via ADB + Clock app UI.

Why the UI: `am start -a android.intent.action.SET_ALARM ... --ez SKIP_UI true`
is silently downgraded on Android 13+ because the adb shell UID lacks the
"Alarms & reminders" appop, so the Clock app opens its alarm-edit screen
instead of saving directly. This script finishes the job:

  1. fire SET_ALARM (prefills the time)
  2. optionally type a label
  3. optionally toggle repeat days
  4. tap Save
  5. re-read the alarm list and confirm the alarm is enabled at that time

Usage:
  set-phone-alarm.py --time 07:30 --label "Wake up"
  set-phone-alarm.py --time 06:15 --label "Gym" --days mon,wed,fri
  set-phone-alarm.py --time 09:00 --serial 192.168.1.6:5555
"""
import argparse
import re
import subprocess
import sys
import time

DEFAULT_SERIAL = "192.168.1.6:5555"
DAY_IDS = ["day_button_0", "day_button_1", "day_button_2", "day_button_3",
           "day_button_4", "day_button_5", "day_button_6"]
DAY_NAMES = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def adb(serial, *args, check=True):
    cmd = ["adb", "-s", serial] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if check and r.returncode != 0:
        raise RuntimeError(f"adb {' '.join(args)} failed: {r.stderr or r.stdout}")
    return r.stdout


def dump_ui(serial, tag="alarm"):
    adb(serial, "shell", "uiautomator", "dump", f"/sdcard/{tag}.xml", check=False)
    return adb(serial, "shell", "cat", f"/sdcard/{tag}.xml", check=False)


def nodes(xml):
    out = []
    for m in re.finditer(r"<node\b[^>]*>", xml):
        s = m.group(0)

        def g(key):
            mm = re.search(key + r'="([^"]*)"', s)
            return mm.group(1) if mm else ""

        out.append({
            "text": g("text"), "desc": g("content-desc"), "rid": g("resource-id"),
            "cls": g("class"), "bounds": g("bounds"), "clickable": g("clickable"),
        })
    return out


def center(bounds):
    m = BOUNDS_RE.match(bounds)
    if not m:
        raise ValueError(f"bad bounds {bounds!r}")
    x1, y1, x2, y2 = (int(v) for v in m.groups())
    return (x1 + x2) // 2, (y1 + y2) // 2


def inside(inner_bounds, outer_bounds):
    ix, iy = center(inner_bounds)
    m = BOUNDS_RE.match(outer_bounds)
    if not m:
        return False
    x1, y1, x2, y2 = (int(v) for v in m.groups())
    return x1 <= ix <= x2 and y1 <= iy <= y2


def find(ns, rid_suffix=None, text=None, desc=None):
    for n in ns:
        if rid_suffix and not n["rid"].endswith(rid_suffix):
            continue
        if text is not None and n["text"] != text:
            continue
        if desc is not None and n["desc"] != desc:
            continue
        return n
    return None


def tap(serial, node):
    xy = node if isinstance(node, tuple) else center(node["bounds"])
    adb(serial, "shell", "input", "tap", str(xy[0]), str(xy[1]))


def open_edit_screen(serial, hh, mm):
    adb(serial, "shell", "svc", "power", "stayon", "true", check=False)
    adb(serial, "shell", "am", "start", "-a", "android.intent.action.SET_ALARM",
        "--ei", "android.intent.extra.alarm.HOUR", str(hh),
        "--ei", "android.intent.extra.alarm.MINUTES", str(mm), check=False)
    time.sleep(4)
    ns = nodes(dump_ui(serial))
    if not find(ns, rid_suffix="save_button"):
        raise RuntimeError("Clock alarm-edit screen did not open (no Save button). "
                           "Unlock the phone and retry.")
    return ns


def set_alarm(serial, hh, mm, label=None, days=None):
    ns = open_edit_screen(serial, hh, mm)
    clock = find(ns, rid_suffix="digital_clock") or find(ns, rid_suffix="clock")
    shown = clock["text"] if clock else "?"

    if label:
        field = find(ns, rid_suffix="label_setting_title")
        if field is None:
            raise RuntimeError("label row not found on edit screen")
        tap(serial, field)
        time.sleep(1.5)
        adb(serial, "shell", "input", "text", label.replace(" ", "%s"))
        time.sleep(1.2)
        ok = None
        for n in nodes(dump_ui(serial)):
            if n["text"].strip().lower() in ("ok", "done", "set"):
                ok = n
                break
        if ok is None:
            raise RuntimeError("label dialog OK button not found")
        tap(serial, ok)
        time.sleep(1.5)

    if days:
        ns = nodes(dump_ui(serial))
        for day in days:
            idx = DAY_NAMES.index(day.strip().lower()[:3])
            button = find(ns, rid_suffix=DAY_IDS[idx])
            if button is None:
                raise RuntimeError(f"day button for {day} not found")
            if button["clickable"] == "true":
                tap(serial, button)
                time.sleep(0.5)

    save = find(nodes(dump_ui(serial)), rid_suffix="save_button")
    if save is None:
        raise RuntimeError("Save button vanished before commit")
    tap(serial, save)
    time.sleep(2.5)
    return shown


def verify(serial, hh, mm):
    ns = nodes(dump_ui(serial, "verify"))
    suffix = "AM" if hh < 12 else "PM"
    h12 = hh % 12 or 12
    target = f"{h12}:{mm:02d}\u200a{suffix}"
    for card in (n for n in ns if n["rid"].endswith("alarm_card")):
        if target not in card["desc"] and target not in card["text"]:
            continue
        label = ""
        for n in ns:
            if n["rid"].endswith("label") and n["desc"].startswith("Label "):
                if inside(n["bounds"], card["bounds"]):
                    label = n["desc"][len("Label "):]
        return {
            "time": target,
            "scheduled": "currently disabled" not in card["desc"],
            "label": label,
            "card": card["desc"].strip()[:120],
        }
    return {"time": target, "scheduled": False, "label": "",
            "card": "no matching alarm card in list"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--time", required=True, help="HH:MM, 24h, local device time")
    ap.add_argument("--label", default=None)
    ap.add_argument("--days", default=None, help="mon,tue,... (omit = one-shot)")
    ap.add_argument("--serial", default=DEFAULT_SERIAL)
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    hh, mm = (int(x) for x in args.time.split(":"))
    days = [d for d in args.days.split(",") if d.strip()] if args.days else None
    shown = set_alarm(args.serial, hh, mm, args.label, days)
    print(f"edit screen showed {shown}; committed")
    if not args.no_verify:
        print(verify(args.serial, hh, mm))


if __name__ == "__main__":
    sys.exit(main())
