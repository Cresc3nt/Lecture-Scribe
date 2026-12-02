"""Cross-platform utilities for UTF-8 I/O, hashing, HTTP downloads, and image conversion."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image


DEFAULT_USER_AGENT = "Lecture-Scribe/0.1 (+https://github.com/Cresc3nt/Lecture-Scribe)"


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text_utf8(path: Path) -> str:
    """Read UTF-8 text (stripping optional BOM for Windows compatibility)."""
    return path.read_text(encoding="utf-8-sig")


def write_text_utf8(path: Path, content: str) -> Path:
    """Write UTF-8 text with normalized LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    path.write_text(normalized, encoding="utf-8", newline="\n")
    return path


def read_json(path: Path) -> Any:
    """Read JSON using UTF-8."""
    return json.loads(read_text_utf8(path))


def write_json(path: Path, payload: Any) -> Path:
    """Write pretty-printed UTF-8 JSON with trailing newline."""
    return write_text_utf8(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def to_posix(path: Path | str) -> str:
    """Convert any local path into forward-slash POSIX notation (required by XeLaTeX on Windows)."""
    return Path(path).as_posix()


def slugify(text: str, max_len: int = 60) -> str:
    """Produce a portable ASCII filename stem safe on Windows, macOS, and Linux."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", text.strip().lower()).strip("_-")
    if not cleaned:
        return "item"
    return cleaned[:max_len].rstrip("_-") or "item"


def download_file(
    url: str,
    dest: Path,
    *,
    timeout: int = 30,
    retries: int = 2,
    headers: dict[str, str] | None = None,
) -> Path:
    """Download a URL to dest using Python stdlib (no external curl required)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return dest
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to download {url}: {last_exc}") from last_exc


def fetch_text(
    url: str,
    *,
    timeout: int = 25,
    retries: int = 2,
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Fetch UTF-8 text from a URL, returning (status_code, text)."""
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "utf-8"
                return status, raw.decode(charset, errors="replace")
        except urllib.error.HTTPError as exc:
            return exc.code, ""
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to fetch {url}: {last_exc}") from last_exc


def convert_image_for_latex(
    src: Path,
    dest: Path | None = None,
    *,
    target_format: str = "PNG",
    crop: tuple[int, int, int, int] | None = None,
) -> Path:
    """Convert webp/gif/avif/bmp/png images for XeLaTeX using Pillow (no ImageMagick needed).

    crop: optional (x, y, width, height) in pixels.
    """
    ext = ".jpg" if target_format.upper() in ("JPG", "JPEG") else ".png"
    out = dest if dest is not None else src.with_suffix(ext)
    out.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as img:
        # Decode first frame for animated GIF/WEBP
        if getattr(img, "is_animated", False):
            img.seek(0)
        work = img.copy()

    if crop is not None:
        x, y, w, h = crop
        work = work.crop((x, y, x + w, y + h))

    if target_format.upper() in ("JPG", "JPEG"):
        if work.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", work.size, (255, 255, 255))
            if work.mode == "P":
                work = work.convert("RGBA")
            alpha = work.split()[-1] if work.mode in ("RGBA", "LA") else None
            bg.paste(work, mask=alpha)
            work = bg
        elif work.mode != "RGB":
            work = work.convert("RGB")
        work.save(out, format="JPEG", quality=92)
    else:
        if work.mode == "P":
            work = work.convert("RGBA")
        work.save(out, format="PNG")
    return out


def escape_latex_text(text: str) -> str:
    """Escape unescaped LaTeX special characters (&, %, #, _) in plain metadata strings."""
    if not text:
        return ""
    return re.sub(r"(?<!\\)([&%#_])", r"\\\1", text)


def prepare_cover_image(search_dir: Path, output_path: Path) -> Path | None:
    """Locate cover*.{jpg,jpeg,png,webp,avif} in search_dir and normalize to JPEG for XeLaTeX."""
    exts = ("jpg", "jpeg", "png", "webp", "avif")
    candidates: list[Path] = []
    for ext in exts:
        exact = search_dir / f"cover.{ext}"
        if exact.exists():
            candidates.append(exact)
    for ext in exts:
        for match in sorted(search_dir.glob(f"cover*.{ext}")):
            if match not in candidates:
                candidates.append(match)

    for candidate in candidates:
        ext = candidate.suffix.lower().lstrip(".")
        try:
            if candidate.resolve() == output_path.resolve() and ext in ("jpg", "jpeg"):
                with Image.open(candidate) as img:
                    img.verify()
                return output_path
            if ext in ("jpg", "jpeg"):
                with Image.open(candidate) as img:
                    img.verify()
                output_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, output_path)
                return output_path
            return convert_image_for_latex(candidate, output_path, target_format="JPEG")
        except Exception:
            continue
    return None
