"""Publish channels — Composio (LinkedIn + Facebook) and the phone lane.

## Purpose
Turn an approved draft into a live post. Two channels, in this order:

  1. **Composio** — `composio execute <slug>` against Konan's connected accounts.
     Facebook: `FACEBOOK_CREATE_PHOTO_POST` / `FACEBOOK_CREATE_POST` on a managed
     Page (TheoForge Solutions = page id 1109880445549057). LinkedIn:
     `LINKEDIN_CREATE_LINKED_IN_POST` as the authenticated member
     (`urn:li:person:<id>` from `LINKEDIN_GET_MY_INFO`) or an organization URN.
  2. **Phone lane** — the Android publisher (`phone_job_queue.enqueue_job`,
     drained by `pantheon-phone-queue-drainer.timer`). Only used when explicitly
     requested (`publish` with `via: "phone"`), because it is slow (minutes) and
     depends on a device being awake.

## Why the CLI and not the API key in composio-bridge/.env
The bridge project key (`ak_...` in `~/pantheon/composio-bridge/.env`) belongs to
a *different* Composio project: its Facebook token is dead (`OAuthException 190
subcode 460`) and it has no LinkedIn account at all. Konan's logged-in CLI
(`composio connections list`) holds the working ones — Facebook ACTIVE and
LinkedIn ACTIVE. So publishing shells out to the CLI.

## Surface → target map
  theoforge-facebook → page "TheoForge Solutions"
  konan-facebook     → page "Konan Rudolph"
  konan-linkedin     → urn:li:person:<member id>
  theoforge-linkedin → urn:li:organization:<org id> if the member administers
                       one, else the member URN with a warning

## Health
`health()` lists connected accounts through the CLI and reports per-toolkit
ACTIVE / EXPIRED / not connected so the dashboard shows whether a channel will
work *before* Konan presses Publish.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

COMPOSIO_BIN = shutil.which("composio") or "/home/konan/.local/bin/composio"
HEALTH_TTL = 300
_health_cache: dict = {"ts": 0.0, "data": None}

PAGE_NAMES = {
    "business facebook": "TheoForge Solutions",
    "theoforge-facebook": "TheoForge Solutions",
    "personal facebook": "Konan Rudolph",
    "konan-facebook": "Konan Rudolph",
}
TOOLKIT_FOR_PLATFORM = {
    "business facebook": "facebook",
    "theoforge-facebook": "facebook",
    "personal facebook": "facebook",
    "konan-facebook": "facebook",
    "business linkedin": "linkedin",
    "theoforge-linkedin": "linkedin",
    "personal linkedin": "linkedin",
    "konan-linkedin": "linkedin",
}


def run_cli(args: list[str], cwd: str | None = None, timeout: int = 180) -> str:
    """Run the Composio CLI and return stdout (raises RuntimeError on failure)."""
    try:
        proc = subprocess.run([COMPOSIO_BIN, *args], capture_output=True, text=True,
                              timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"composio {args[0]} timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "composio failed")[:400])
    return proc.stdout


def _relocate_uploads(data: dict) -> tuple[dict, str | None]:
    """Make upload paths relative to their own directory and return that cwd.

    The Composio CLI refuses a file "outside the allowed upload directories" unless
    the command runs from a directory that contains it, so we chdir to the image's
    parent and pass the basename (`photo` for Facebook, `images[]` for LinkedIn).
    """
    moved: dict = dict(data or {})
    cwd: str | None = None
    for field in ("photo", "media"):
        value = moved.get(field)
        if isinstance(value, str) and Path(value).is_absolute() and Path(value).is_file():
            cwd = str(Path(value).parent)
            moved[field] = Path(value).name
    images = moved.get("images")
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, str) and Path(first).is_absolute() and Path(first).is_file():
            cwd = str(Path(first).parent)
            moved["images"] = [Path(i).name if isinstance(i, str) else i for i in images]
    return moved, cwd


def _nested_string(obj, keys: tuple[str, ...], prefix: str = "") -> str:
    """Find the first matching string in nested Composio result dicts/lists."""
    if isinstance(obj, dict):
        for key in keys:
            value = obj.get(key)
            if isinstance(value, str) and value and (not prefix or value.startswith(prefix)):
                return value
        for value in obj.values():
            found = _nested_string(value, keys, prefix)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _nested_string(value, keys, prefix)
            if found:
                return found
    return ""


def _find_share_urn(obj) -> str:
    """Return any LinkedIn share/ugcPost URN nested anywhere in the result."""
    if isinstance(obj, str):
        text = obj.strip()
        if text.startswith(("urn:li:share:", "urn:li:ugcPost:")):
            return text
        if text.startswith("{") and "urn:li:" in text:
            try:
                return _find_share_urn(json.loads(text))
            except (ValueError, TypeError):
                return ""
        return ""
    if isinstance(obj, dict):
        for value in obj.values():
            found = _find_share_urn(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_share_urn(value)
            if found:
                return found
    return ""


def _choose_account(toolkit: str, *, business: bool = False) -> str | None:
    """Pick the connected account explicitly when Composio has several.

    The org-enabled LinkedIn connection is given alias `theoforge`; business
    surfaces prefer it, personal surfaces prefer the original member account.
    """
    raw = run_cli(["connections", "list"], timeout=60)
    parsed = json.loads(raw)
    active = [a for a in (parsed.get(toolkit) or [])
              if str(a.get("status")).upper() == "ACTIVE" and a.get("id")]
    if not active:
        return None
    preferred = [a for a in active if (a.get("alias") == "theoforge") == business]
    if preferred:
        return str(preferred[0]["id"])
    if len(active) == 1 and not business:
        return str(active[0]["id"])
    return str(active[0]["id"]) if len(active) == 1 else None


def execute(slug: str, data: dict | None = None, file_path: Path | None = None,
            timeout: int = 180, account: str | None = None) -> dict:
    """Run one Composio tool; returns {ok, data, error, url}."""
    payload, upload_cwd = _relocate_uploads(data or {})
    args = ["execute", slug, "-d", json.dumps(payload)]
    if account:
        args[2:2] = ["--account", account]
    cwd = upload_cwd
    if file_path is not None:
        path = Path(file_path)
        if not path.is_file():
            return {"ok": False, "error": f"file not found: {path}"}
        args += ["--file", path.name]
        cwd = str(path.parent)
    try:
        raw = run_cli(args, cwd=cwd, timeout=timeout)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {"ok": False, "error": f"unparseable composio output: {raw[:200]}"}
    if not parsed.get("successful", False):
        return {"ok": False, "error": str(parsed.get("error") or parsed.get("data") or parsed)[:400]}
    payload = parsed.get("data") or {}
    url = _nested_string(payload, ("url", "post_url", "permalink", "permalink_url"))
    return {"ok": True, "data": payload, "url": url}


def health(force: bool = False) -> dict:
    """Per-toolkit connection status from the CLI, cached for 5 minutes."""
    now = time.time()
    if not force and _health_cache["data"] and now - _health_cache["ts"] < HEALTH_TTL:
        return _health_cache["data"]
    out = {"facebook": {"state": "unknown", "accounts": []},
           "linkedin": {"state": "unknown", "accounts": []}, "error": ""}
    try:
        raw = run_cli(["connections", "list"], timeout=60)
        parsed = json.loads(raw)
    except (RuntimeError, ValueError) as exc:
        out["error"] = str(exc)[:200]
        _health_cache.update(ts=now, data=out)
        return out
    for toolkit in ("facebook", "linkedin"):
        accounts = parsed.get(toolkit) or []
        active = [a for a in accounts if str(a.get("status")).upper() == "ACTIVE"]
        out[toolkit] = {
            "state": "connected" if active else ("expired" if accounts else "missing"),
            "accounts": [{"id": a.get("id"), "alias": a.get("alias"), "status": a.get("status")}
                         for a in accounts[:3]],
            "active": len(active), "total": len(accounts),
        }
    _health_cache.update(ts=now, data=out)
    return out


def _facebook_page(platform: str, account: str | None = None) -> tuple[str, str]:
    """Return (page_id, page_name) for a facebook platform string."""
    wanted = PAGE_NAMES.get(platform, "TheoForge Solutions")
    res = execute("FACEBOOK_LIST_MANAGED_PAGES", {}, account=account)
    if not res["ok"]:
        raise RuntimeError(f"facebook pages lookup failed: {res.get('error')}")
    pages = (res.get("data") or {}).get("data") or []
    for page in pages:
        if str(page.get("name", "")).strip() == wanted:
            return str(page.get("id")), wanted
    names = ", ".join(str(p.get("name", "?")) for p in pages)
    raise RuntimeError(f"no managed facebook page named {wanted!r} (have: {names})")


def _linkedin_author(platform: str, account: str | None = None) -> str:
    """Return the LinkedIn author URN for the surface."""
    info = execute("LINKEDIN_GET_MY_INFO", {}, account=account)
    if not info["ok"]:
        raise RuntimeError(f"linkedin profile lookup failed: {info.get('error')}")
    member_id = str((info.get("data") or {}).get("id") or "")
    if not member_id:
        raise RuntimeError("linkedin profile id missing from LINKEDIN_GET_MY_INFO")
    if platform in ("business linkedin", "theoforge-linkedin"):
        # Never silently downgrade a company-page approval to Konan's personal
        # profile: the surface label is an explicit operator choice. Missing
        # organization permissions must stop the publish with a clear error.
        org = execute("LINKEDIN_GET_COMPANY_INFO", {}, account=account)
        if not org["ok"]:
            raise RuntimeError(
                "TheoForge LinkedIn company page unavailable: LinkedIn denied the organization "
                f"lookup ({org.get('error', 'missing permission')}). Reconnect LinkedIn in Composio "
                "with company-page access, or select Konan LinkedIn for a personal post. Nothing was published.")
        orgs = org.get("data") or []
        if isinstance(orgs, dict):
            orgs = orgs.get("data") or orgs.get("elements") or []
        for item in orgs if isinstance(orgs, list) else []:
            name = str(item.get("name") or item.get("localizedName") or "")
            if "theoforge" in name.lower():
                org_id = item.get("id") or item.get("organizationId")
                if org_id:
                    return f"urn:li:organization:{org_id}"
        raise RuntimeError("No TheoForge LinkedIn company page is accessible to this connection. "
                           "Reconnect LinkedIn with company-page access, or select Konan LinkedIn. Nothing was published.")
    return f"urn:li:person:{member_id}"


def publish(platform: str, text: str, image_path: Path | None = None) -> dict:
    """Publish one post through Composio. Returns {ok, url, error, channel}."""
    toolkit = TOOLKIT_FOR_PLATFORM.get(platform)
    if not toolkit:
        return {"ok": False, "error": f"unknown platform {platform!r}"}
    state = health(force=True)[toolkit]
    if state["state"] != "connected":
        return {"ok": False, "error": f"Composio {toolkit} is {state['state']} — reconnect it in Composio"}
    business = platform in ("business linkedin", "theoforge-linkedin")
    try:
        account = _choose_account(toolkit, business=business)
    except (RuntimeError, ValueError) as exc:
        return {"ok": False, "error": f"could not select {toolkit} account: {exc}"}
    if not account:
        return {"ok": False, "error": f"multiple active {toolkit} accounts and none matches the "
                                     f"{'organization' if business else 'personal'} destination"}
    try:
        if toolkit == "facebook":
            page_id, page_name = _facebook_page(platform, account)
            if image_path and Path(image_path).is_file():
                # file_uploadable fields take the absolute path inside -d (two upload
                # fields exist, so --file refuses to guess which one).
                res = execute("FACEBOOK_CREATE_PHOTO_POST",
                              {"page_id": page_id, "message": text,
                               "photo": str(Path(image_path).resolve())}, account=account)
            else:
                res = execute("FACEBOOK_CREATE_POST", {"page_id": page_id, "message": text}, account=account)
            if not res["ok"]:
                return {"ok": False, "error": res.get("error", "facebook post failed")}
            post_id = ""
            if isinstance(res.get("data"), dict):
                post_id = str(res["data"].get("id") or res["data"].get("post_id") or "")
            url = res.get("url") or (f"https://www.facebook.com/{post_id}" if post_id else
                                     f"https://www.facebook.com/{page_id}")
            return {"ok": True, "url": url, "channel": f"facebook page {page_name}", "post_id": post_id}
        author = _linkedin_author(platform, account)
        payload = {"author": author, "commentary": text, "visibility": "PUBLIC",
                   "lifecycleState": "PUBLISHED"}
        if image_path and Path(image_path).is_file():
            payload["images"] = [str(Path(image_path).resolve())]
        res = execute("LINKEDIN_CREATE_LINKED_IN_POST", payload, account=account)
        if not res["ok"]:
            return {"ok": False, "error": res.get("error", "linkedin post failed")}
        data = res.get("data") if isinstance(res.get("data"), dict) else {}
        post_urn = (_find_share_urn(data)
                    or _nested_string(data, ("id", "urn", "postId", "post_urn", "shareId", "share_urn"),
                                      prefix="urn:li:")
                    or _nested_string(data, ("id", "urn", "postId")))
        if not post_urn:
            return {"ok": False, "uncertain": True,
                    "error": "LinkedIn reported success but returned no post URN. Delivery cannot be verified; "
                             "check your LinkedIn profile before trying again."}
        if not post_urn.startswith("urn:li:"):
            post_urn = f"urn:li:share:{post_urn}"
        url = res.get("url") or f"https://www.linkedin.com/feed/update/{post_urn}/"
        return {"ok": True, "url": url, "channel": f"linkedin {author}", "post_id": post_urn}
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}
