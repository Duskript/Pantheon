#!/usr/bin/env python3
"""Social graphic generator: Codex first, Cloudflare FLUX as an explicit fallback.

PRIMARY — Codex image generation
  Follows Iris's installed `codex-image-generation` skill: one `codex exec`
  session per image in a private temp directory. Codex writes the file and this
  wrapper validates and moves it to --out.

FALLBACK — Cloudflare Workers AI FLUX.1 [schnell]
  Used only when Codex fails, is unavailable, or returns no valid image. Uses
  CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN (or CF_API_TOKEN) from the
  environment or ~/.hermes/.env. The free Workers AI allowance is 10,000
  neurons/day; a 1024-square four-step image used 172.8 neurons in testing.

The provider is recorded in the JSON result so the social pipeline can show
which engine made each option. Credentials never enter stdout, stderr or logs.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path.home() / ".hermes" / ".env"
CLOUDFLARE_MODEL = "@cf/black-forest-labs/flux-1-schnell"
PROVIDER_CODEX = "codex-image-generation"
PROVIDER_CLOUDFLARE = "cloudflare-flux-1-schnell"


def setting(name: str) -> str:
    value = os.environ.get(name)
    if value is not None and value.strip():
        return value.strip()
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def validate_image(path: Path) -> tuple[int, int, str]:
    """Decode the complete image; a truncated file is not a success."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
            return image.size[0], image.size[1], str(image.format or "")
    except Exception as exc:
        raise RuntimeError(f"invalid image: {type(exc).__name__}") from None


def save_normalized(source: Path, out: Path) -> tuple[int, int, str]:
    width, height, fmt = validate_image(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    suffix = out.suffix.lower()
    tmp = out.with_name(out.name + ".tmp")
    with Image.open(source) as image:
        if suffix in (".jpg", ".jpeg"):
            if fmt == "JPEG":
                shutil.copyfile(source, tmp)
            else:
                image.convert("RGB").save(tmp, "JPEG", quality=95)
        elif suffix == ".webp":
            image.save(tmp, "WEBP", quality=92, method=6)
        elif fmt == "PNG":
            shutil.copyfile(source, tmp)
        else:
            image.save(tmp, "PNG")
    tmp.replace(out)
    return width, height, fmt


def conform_aspect(path: Path, aspect: str) -> tuple[int, int]:
    """Center-crop to the requested aspect (e.g. 4:5) when the engine returns square."""
    try:
        rw, rh = (int(part) for part in aspect.split(":", 1))
        if rw <= 0 or rh <= 0:
            raise ValueError
    except Exception:
        return validate_image(path)[:2]
    from PIL import Image
    with Image.open(path) as image:
        image.load()
        width, height = image.size
        current = width / height
        target = rw / rh
        if abs(current - target) < 0.025:
            return width, height
        if current > target:
            new_w = round(height * target)
            left = (width - new_w) // 2
            cropped = image.crop((left, 0, left + new_w, height))
        else:
            new_h = round(width / target)
            top = (height - new_h) // 2
            cropped = image.crop((0, top, width, top + new_h))
        fmt = "JPEG" if path.suffix.lower() in (".jpg", ".jpeg") else "WEBP" if path.suffix.lower() == ".webp" else "PNG"
        tmp = path.with_name(path.name + ".aspect.tmp")
        if fmt == "JPEG":
            cropped.convert("RGB").save(tmp, fmt, quality=95)
        elif fmt == "WEBP":
            cropped.save(tmp, fmt, quality=92, method=6)
        else:
            cropped.save(tmp, fmt)
        tmp.replace(path)
        return cropped.size


def generate_codex(prompt: str, out: Path, aspect: str, timeout: int) -> tuple[int, int, str]:
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("codex CLI not on PATH")
    with tempfile.TemporaryDirectory(prefix="social-codex-") as work:
        work_path = Path(work)
        instruction = (
            "Use your image generation tool to create ONE social media graphic with exactly this prompt:\n"
            f"{prompt}\nDesired aspect ratio: {aspect}.\n"
            "When the image tool returns, save the generated file as ./image.png inside the current "
            "directory. Verify it exists and decodes as a PNG or JPEG. Then reply DONE ./image.png"
        )
        command = [codex, "exec", "--ephemeral", "--skip-git-repo-check",
                   "--dangerously-bypass-approvals-and-sandbox", instruction]
        proc = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"codex image generation exited {proc.returncode}")
        candidates = [p for p in work_path.rglob("*")
                      if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
        if not candidates:
            raise RuntimeError("codex returned no image file")
        # Prefer the exact requested name, then the newest valid image.
        candidates.sort(key=lambda p: (p.name != "image.png", -p.stat().st_mtime))
        for candidate in candidates:
            try:
                return save_normalized(candidate, out)
            except Exception:
                continue
        raise RuntimeError("codex image files were invalid or truncated")


def generate_cloudflare(prompt: str, out: Path, aspect: str, timeout: int) -> tuple[int, int, str]:
    account = setting("CLOUDFLARE_ACCOUNT_ID")
    token = setting("CLOUDFLARE_API_TOKEN") or setting("CF_API_TOKEN")
    if not account or not token:
        raise RuntimeError("Cloudflare account ID or API token missing")
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{CLOUDFLARE_MODEL}"
    body = json.dumps({
        "prompt": f"{prompt}\nComposition aspect ratio: {aspect}. No watermark.",
        "steps": 4,
    }).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Cloudflare Workers AI HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise RuntimeError("Cloudflare Workers AI request failed") from None
    result = payload.get("result") or {}
    if not payload.get("success") or not result.get("image"):
        raise RuntimeError("Cloudflare Workers AI returned no image")
    usage = result.get("usage") or {}
    if usage.get("neurons") is not None:
        print(f"[social-image] Cloudflare neurons used: {usage['neurons']}", file=sys.stderr)
    with tempfile.TemporaryDirectory(prefix="social-cf-") as work:
        raw = Path(work) / "response.jpg"
        raw.write_bytes(base64.b64decode(result["image"]))
        return save_normalized(raw, out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--aspect", default="1:1")
    parser.add_argument("--provider", choices=("auto", "cloudflare", PROVIDER_CODEX, PROVIDER_CLOUDFLARE), default="auto")
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    if args.provider == "cloudflare":
        args.provider = PROVIDER_CLOUDFLARE
    out = Path(args.out).expanduser().resolve()
    attempts: list[str] = []
    if args.provider in ("auto", PROVIDER_CODEX):
        try:
            width, height, fmt = generate_codex(args.prompt, out, args.aspect, args.timeout)
            width, height = conform_aspect(out, args.aspect)
            print(json.dumps({"ok": True, "provider": PROVIDER_CODEX, "fallback_used": False,
                              "output": str(out), "width": width, "height": height, "format": fmt,
                              "bytes": out.stat().st_size}))
            return 0
        except Exception as exc:
            attempts.append(f"codex: {exc}")
            print(f"[social-image] primary unavailable ({exc}); trying Cloudflare fallback", file=sys.stderr)
            if args.provider == PROVIDER_CODEX:
                print(json.dumps({"ok": False, "attempts": attempts}))
                return 1
    try:
        width, height, fmt = generate_cloudflare(args.prompt, out, args.aspect, args.timeout)
        width, height = conform_aspect(out, args.aspect)
        print(json.dumps({"ok": True, "provider": PROVIDER_CLOUDFLARE,
                          "fallback_used": True,
                          "output": str(out), "width": width, "height": height,
                          "format": fmt, "bytes": out.stat().st_size,
                          "primary_attempt": attempts[0] if attempts else ""}))
        return 0
    except Exception as exc:
        attempts.append(f"cloudflare: {exc}")
        print(json.dumps({"ok": False, "attempts": attempts}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
