"""Video platform adapter (YouTube / Bilibili / local) with resilient cover/metadata fetch."""

from __future__ import annotations

import html as html_lib
import json
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.schema import SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.utils import (
    DEFAULT_USER_AGENT,
    download_file,
    fetch_text,
    prepare_cover_image,
    read_json,
    sha256_file,
    to_posix,
    write_json,
)


_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_BVID_RE = re.compile(r"(BV[0-9A-Za-z]{10})")
_AVID_RE = re.compile(r"(?:/|^)av(\d+)", re.IGNORECASE)
_META_TAG_RE = re.compile(r"<meta\s+([^>]+?)/?>", re.IGNORECASE)
_META_ATTR_RE = re.compile(r'([a-zA-Z_:.-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')


def detect_platform(url: str) -> str:
    low = url.lower()
    if "youtube.com" in low or "youtu.be" in low:
        return "youtube"
    if "bilibili.com" in low or "b23.tv" in low:
        return "bilibili"
    return "generic"


def extract_youtube_id(url: str) -> str | None:
    """Extract 11-character YouTube video ID from standard watch/short/live/embed URLs."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    if "youtu.be" in host:
        candidate = parsed.path.strip("/").split("/")[0]
        return candidate if _YOUTUBE_ID_RE.match(candidate) else None
    if "youtube.com" in host:
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and _YOUTUBE_ID_RE.match(qs["v"][0]):
            return qs["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("embed", "shorts", "live", "v"):
            if _YOUTUBE_ID_RE.match(parts[1]):
                return parts[1]
    return None


def _resolve_redirect_url(url: str, *, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": DEFAULT_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return str(resp.geturl())


def extract_bilibili_id(url: str, *, resolve_shortlink: bool = True) -> tuple[str | None, str | None]:
    """Extract (bvid, aid) from a Bilibili video URL (resolving b23.tv shortlinks if enabled)."""
    target = url
    if resolve_shortlink and "b23.tv" in url.lower():
        try:
            target = _resolve_redirect_url(url)
        except Exception:
            target = url
    m_bv = _BVID_RE.search(target)
    if m_bv:
        return m_bv.group(1), None
    m_av = _AVID_RE.search(target)
    if m_av:
        return None, m_av.group(1)
    return None, None


def format_duration(seconds: int | float | None, fallback_str: str = "") -> str:
    """Format duration in seconds into HH:MM:SS (e.g. 01:19:22)."""
    if seconds is not None:
        try:
            total = int(round(float(seconds)))
            if total >= 0:
                h, rem = divmod(total, 3600)
                m, s = divmod(rem, 60)
                return f"{h:02d}:{m:02d}:{s:02d}"
        except (TypeError, ValueError):
            pass

    raw = fallback_str.strip()
    if not raw:
        return ""
    if re.match(r"^\d+:\d{2}$", raw):
        m, s = raw.split(":")
        return f"00:{int(m):02d}:{int(s):02d}"
    if re.match(r"^\d+:\d{2}:\d{2}$", raw):
        h, m, s = raw.split(":")
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d}"
    return raw


def parse_video_publish_date(meta: dict[str, Any]) -> str:
    """Parse video publish/upload date into YYYY-MM-DD from yt-dlp, YouTube, or Bilibili metadata."""
    for key in ("upload_date", "release_date", "publish_date"):
        val = str(meta.get(key, "") or "").strip()
        if not val:
            continue
        if re.match(r"^\d{8}$", val):
            return f"{val[:4]}-{val[4:6]}-{val[6:8]}"
        m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", val)
        if m_iso:
            return m_iso.group(1)

    platform = str(meta.get("_platform", "") or "").lower()
    webpage_url = str(meta.get("webpage_url", "") or "").lower()
    is_bilibili = platform == "bilibili" or "bilibili.com" in webpage_url
    tz = timezone(timedelta(hours=8)) if is_bilibili else timezone.utc

    for key in ("pubdate", "release_timestamp", "timestamp"):
        val = meta.get(key)
        if val is not None:
            try:
                ts = float(val)
                if ts > 0:
                    return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d")
            except (TypeError, ValueError, OSError):
                continue
    return ""


def _normalize_thumb_url(url: str) -> str:
    cleaned = html_lib.unescape(url.strip())
    if cleaned.startswith("//"):
        return "https:" + cleaned
    if cleaned.startswith("http://"):
        return "https://" + cleaned[len("http://") :]
    return cleaned


def extract_cover_metadata(meta: dict[str, Any]) -> dict[str, str]:
    """Normalize channel/author, video publish date, duration, and thumbnail URL from raw metadata."""
    owner = meta.get("owner") if isinstance(meta.get("owner"), dict) else {}
    channel = str(
        meta.get("channel")
        or meta.get("uploader")
        or meta.get("author_name")
        or owner.get("name")
        or meta.get("author")
        or ""
    ).strip()
    publish_date = parse_video_publish_date(meta)
    duration = format_duration(meta.get("duration"), str(meta.get("duration_string", "") or ""))
    raw_thumb = str(
        meta.get("thumbnail")
        or meta.get("thumbnail_url")
        or meta.get("pic")
        or ""
    ).strip()
    return {
        "video_channel": channel,
        "video_publish_date": publish_date,
        "duration": duration,
        "thumbnail": _normalize_thumb_url(raw_thumb) if raw_thumb else "",
    }


def _parse_html_meta_tags(page_html: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for match in _META_TAG_RE.finditer(page_html):
        attrs: dict[str, str] = {}
        for k, v1, v2 in _META_ATTR_RE.findall(match.group(1)):
            attrs[k.lower()] = html_lib.unescape(v1 if v1 != "" else v2)
        key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").lower()
        content = attrs.get("content", "").strip()
        if key and content and key not in tags:
            tags[key] = content
    return tags


def _fetch_bilibili_metadata_api(url: str) -> dict[str, Any]:
    bvid, aid = extract_bilibili_id(url)
    if not bvid and not aid:
        return {}
    query = urllib.parse.urlencode({"bvid": bvid} if bvid else {"aid": aid})
    api_url = f"https://api.bilibili.com/x/web-interface/view?{query}"
    status, text = fetch_text(api_url, headers={"Referer": "https://www.bilibili.com/"})
    if status != 200 or not text:
        return {}
    payload = json.loads(text)
    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        return {}
    data = payload["data"]
    owner = data.get("owner") if isinstance(data.get("owner"), dict) else {}
    return {
        "_platform": "bilibili",
        "webpage_url": url,
        "title": data.get("title", ""),
        "channel": owner.get("name", ""),
        "uploader": owner.get("name", ""),
        "pubdate": data.get("pubdate"),
        "duration": data.get("duration"),
        "thumbnail": _normalize_thumb_url(str(data.get("pic", "") or "")),
    }


def _fetch_youtube_metadata_fallback(url: str) -> dict[str, Any]:
    vid = extract_youtube_id(url)
    result: dict[str, Any] = {"_platform": "youtube", "webpage_url": url}
    if vid:
        result["id"] = vid
    try:
        oembed_url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode({"url": url, "format": "json"})
        status, text = fetch_text(oembed_url)
        if status == 200 and text:
            data = json.loads(text)
            if data.get("author_name"):
                result["channel"] = data["author_name"]
                result["uploader"] = data["author_name"]
            if data.get("title"):
                result["title"] = data["title"]
            if data.get("thumbnail_url"):
                result["thumbnail"] = _normalize_thumb_url(str(data["thumbnail_url"]))
    except Exception:
        pass

    try:
        status, page_html = fetch_text(url)
        if status == 200 and page_html:
            tags = _parse_html_meta_tags(page_html)
            if tags.get("uploaddate") or tags.get("datepublished"):
                result["upload_date"] = tags.get("uploaddate") or tags.get("datepublished")
            if not result.get("thumbnail") and (tags.get("og:image") or tags.get("twitter:image")):
                result["thumbnail"] = _normalize_thumb_url(tags.get("og:image") or tags.get("twitter:image") or "")
            m_len = re.search(r'"lengthSeconds"\s*:\s*"(\d+)"', page_html)
            if m_len:
                result["duration"] = int(m_len.group(1))
    except Exception:
        pass
    return result


def _fetch_generic_page_metadata(url: str) -> dict[str, Any]:
    status, page_html = fetch_text(url)
    if status != 200 or not page_html:
        return {}
    tags = _parse_html_meta_tags(page_html)
    thumb = tags.get("og:image") or tags.get("twitter:image") or ""
    out: dict[str, Any] = {"_platform": "generic", "webpage_url": url}
    if thumb:
        out["thumbnail"] = _normalize_thumb_url(urllib.parse.urljoin(url, thumb))
    if tags.get("author"):
        out["channel"] = tags["author"]
    if tags.get("uploaddate") or tags.get("article:published_time"):
        out["upload_date"] = tags.get("uploaddate") or tags.get("article:published_time")
    return out


def _ytdlp_base_cmd(cookies_from_browser: str = "") -> list[str]:
    if not shutil.which("yt-dlp"):
        raise RuntimeError('yt-dlp not found. Install media extras: pip install "Lecture-Scribe[media]"')
    cmd = ["yt-dlp"]
    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    return cmd


def fetch_video_metadata(url: str, *, cookies_from_browser: str = "") -> dict[str, Any]:
    """Fetch video metadata via yt-dlp when installed, with pure-Python Bilibili/YouTube/OG fallback."""
    if shutil.which("yt-dlp"):
        try:
            cmd = _ytdlp_base_cmd(cookies_from_browser) + ["--dump-json", "--no-download", url]
            out = subprocess.check_output(
                cmd, text=True, encoding="utf-8", errors="replace", stderr=subprocess.DEVNULL
            )
            lines = [ln for ln in out.splitlines() if ln.strip()]
            if lines:
                meta = json.loads(lines[0])
                meta.setdefault("_platform", detect_platform(url))
                meta.setdefault("webpage_url", url)
                return meta
        except Exception:
            pass

    platform = detect_platform(url)
    if platform == "bilibili":
        meta = _fetch_bilibili_metadata_api(url)
        if meta:
            return meta
    elif platform == "youtube":
        meta = _fetch_youtube_metadata_fallback(url)
        if len(meta) > 2:
            return meta

    return _fetch_generic_page_metadata(url)


def download_cover(
    url: str,
    unit_paths: UnitPaths,
    *,
    cookies_from_browser: str = "",
    metadata: dict[str, Any] | None = None,
) -> Path | None:
    """Fetch video cover thumbnail from yt-dlp or direct platform URLs and normalize to cover.jpg."""
    unit_paths.media_dir.mkdir(parents=True, exist_ok=True)

    # Tier 1: yt-dlp thumbnail download when available
    if shutil.which("yt-dlp"):
        try:
            cmd = _ytdlp_base_cmd(cookies_from_browser) + [
                "--write-thumbnail",
                "--skip-download",
                "-o",
                str(unit_paths.media_dir / "cover.%(ext)s"),
                url,
            ]
            subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            prepared = prepare_cover_image(unit_paths.media_dir, unit_paths.cover_jpg)
            if prepared:
                return prepared
        except Exception:
            pass

    # Tier 2: Direct download of metadata thumbnail URL & platform-native thumbnail URLs
    candidate_urls: list[str] = []
    if metadata:
        thumb = extract_cover_metadata(metadata).get("thumbnail", "")
        if thumb:
            candidate_urls.append(thumb)

    platform = detect_platform(url)
    if platform == "youtube":
        vid = extract_youtube_id(url)
        if vid:
            for variant in ("maxresdefault.jpg", "sddefault.jpg", "hqdefault.jpg"):
                cand = f"https://i.ytimg.com/vi/{vid}/{variant}"
                if cand not in candidate_urls:
                    candidate_urls.append(cand)
    elif not candidate_urls:
        try:
            fetched = fetch_video_metadata(url, cookies_from_browser=cookies_from_browser)
            thumb = extract_cover_metadata(fetched).get("thumbnail", "")
            if thumb:
                candidate_urls.append(thumb)
        except Exception:
            pass

    headers = {"Referer": "https://www.bilibili.com/"} if platform == "bilibili" else None
    for idx, thumb_url in enumerate(candidate_urls):
        parsed = urllib.parse.urlparse(thumb_url)
        ext = Path(parsed.path).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
            ext = ".jpg"
        raw_dest = unit_paths.media_dir / f"cover_dl_{idx}{ext}"
        try:
            download_file(thumb_url, raw_dest, headers=headers)
            prepared = prepare_cover_image(unit_paths.media_dir, unit_paths.cover_jpg)
            if prepared:
                return prepared
        except Exception:
            raw_dest.unlink(missing_ok=True)
            continue

    return None


def sync_unit_video_metadata(unit_cfg: UnitConfig, unit_paths: UnitPaths, meta: dict[str, Any]) -> bool:
    """Backfill empty video_channel, duration, and fallback publish_date into unit.yaml.

    Actual lecture date already present in unit_cfg.publish_date is NEVER overwritten.
    """
    info = extract_cover_metadata(meta)
    changed = False
    if not unit_cfg.video_channel and info["video_channel"]:
        unit_cfg.video_channel = info["video_channel"]
        changed = True
    if not unit_cfg.duration and info["duration"]:
        unit_cfg.duration = info["duration"]
        changed = True
    if not unit_cfg.publish_date and info["video_publish_date"]:
        unit_cfg.publish_date = info["video_publish_date"]
        changed = True
    if changed:
        unit_cfg.save(unit_paths.unit_yaml)
    return changed


def ensure_video_metadata_and_cover(
    unit_cfg: UnitConfig,
    unit_paths: UnitPaths,
    spec: SourceSpec,
    *,
    fetch_cover: bool = True,
    force_cover: bool = False,
    cookies_from_browser: str = "",
) -> tuple[dict[str, Any], Path | None]:
    """Fetch video metadata (channel, duration, fallback publish date) and optional cover thumbnail."""
    unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
    meta_path = unit_paths.media_dir / "metadata.json"
    meta: dict[str, Any] = {}
    if meta_path.exists():
        try:
            meta = read_json(meta_path)
        except Exception:
            meta = {}

    meta_incomplete = not meta or (
        not meta.get("duration") and not meta.get("channel") and not meta.get("uploader") and not meta.get("owner")
    )
    if meta_incomplete and spec.url:
        try:
            fetched = fetch_video_metadata(spec.url, cookies_from_browser=cookies_from_browser)
            if fetched:
                meta = fetched
                write_json(meta_path, meta)
        except Exception:
            pass

    if meta:
        sync_unit_video_metadata(unit_cfg, unit_paths, meta)

    cover_path: Path | None = unit_paths.cover_jpg if (unit_paths.cover_jpg.exists() and not force_cover) else None
    if fetch_cover and (cover_path is None or force_cover) and spec.url:
        try:
            cover_path = download_cover(
                spec.url,
                unit_paths,
                cookies_from_browser=cookies_from_browser,
                metadata=meta,
            )
        except Exception:
            cover_path = unit_paths.cover_jpg if (unit_paths.cover_jpg.exists() and not force_cover) else None

    return meta, cover_path


def download_subtitles(
    url: str,
    unit_paths: UnitPaths,
    *,
    source_lang: str = "en",
    allow_auto_subs: bool = True,
    cookies_from_browser: str = "",
) -> tuple[Path | None, str]:
    """Download CC subtitles first, then optionally fall back to auto-generated subtitles.

    Returns (path_to_raw_srt, acquisition_mode).
    """
    unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
    platform = detect_platform(url)
    if source_lang == "zh" or platform == "bilibili":
        sub_langs = "zh-Hans,zh-CN,zh,ai-zh,en.*"
    else:
        sub_langs = "en.*,en"

    # Priority 1: Manual CC subtitles
    for mode, flag in (("manual_cc", "--write-subs"), ("auto_subs", "--write-auto-subs")):
        if mode == "auto_subs" and not allow_auto_subs:
            continue
        cmd = _ytdlp_base_cmd(cookies_from_browser) + [
            flag,
            "--sub-langs",
            sub_langs,
            "--convert-subs",
            "srt",
            "--skip-download",
            "-o",
            str(unit_paths.media_dir / "downloaded_subs.%(ext)s"),
            url,
        ]
        subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        matches = sorted(unit_paths.media_dir.glob("downloaded_subs*.srt"))
        if matches:
            shutil.copy2(matches[0], unit_paths.raw_srt)
            for m in matches:
                m.unlink(missing_ok=True)
            return unit_paths.raw_srt, mode

    return None, "none"


def download_audio_for_whisper(
    url: str,
    unit_paths: UnitPaths,
    *,
    cookies_from_browser: str = "",
) -> Path:
    """Download audio track as WAV inside media/ for local OpenAI-Whisper transcription."""
    unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
    if unit_paths.audio_wav.exists():
        return unit_paths.audio_wav
    cmd = _ytdlp_base_cmd(cookies_from_browser) + [
        "-x",
        "--audio-format",
        "wav",
        "-o",
        str(unit_paths.media_dir / "audio.%(ext)s"),
        url,
    ]
    subprocess.run(cmd, check=True)
    return unit_paths.audio_wav


def capture_manual_frame(
    video_path: Path,
    timestamp: str,
    output_png: Path,
    *,
    crop: tuple[int, int, int, int] | None = None,
) -> Path:
    """Capture a SINGLE manually reviewed video frame (never automated FPS sampling).

    timestamp: HH:MM:SS or seconds string (e.g. '00:14:32').
    """
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH; required for manual frame capture.")
    output_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        timestamp,
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-q:v",
        "2",
        str(output_png),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if crop is not None:
        from lecture_scribe.utils import convert_image_for_latex

        convert_image_for_latex(output_png, output_png, target_format="PNG", crop=crop)
    return output_png


class VideoAdapter(SourceAdapter):
    source_type = "video"

    def fetch(self, spec: SourceSpec, unit_paths: UnitPaths) -> Path | None:
        unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
        if spec.local_path:
            p = Path(spec.local_path)
            if not p.is_absolute():
                p = (unit_paths.root / p).resolve()
            return p

        cookies = str(spec.options.get("cookies_from_browser", ""))
        download_video = bool(spec.options.get("download_video", False))
        fetch_cover = bool(spec.options.get("fetch_cover", True))
        if spec.url:
            meta: dict[str, Any] = {}
            try:
                meta = fetch_video_metadata(spec.url, cookies_from_browser=cookies)
                if meta:
                    write_json(unit_paths.media_dir / "metadata.json", meta)
            except Exception:
                meta = {}
            if fetch_cover and not unit_paths.cover_jpg.exists():
                try:
                    download_cover(spec.url, unit_paths, cookies_from_browser=cookies, metadata=meta)
                except Exception:
                    pass
            if download_video and not unit_paths.video_mp4.exists():
                cmd = _ytdlp_base_cmd(cookies) + [
                    "-f",
                    "bestvideo+bestaudio/best",
                    "--merge-output-format",
                    "mp4",
                    "-o",
                    str(unit_paths.video_mp4),
                    spec.url,
                ]
                subprocess.run(cmd, check=True)
        return unit_paths.video_mp4 if unit_paths.video_mp4.exists() else None

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        result = ExtractionResult()
        unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
        video_path = self.fetch(spec, unit_paths)

        # Support explicitly curated manual screenshots listed in spec.options.manual_frames
        # Format: [{"timestamp": "00:12:30", "name": "architecture", "section": "sec:arch", "crop": [x,y,w,h]}]
        manual_frames = spec.options.get("manual_frames", []) or []
        if manual_frames and video_path and video_path.exists():
            for idx, mf in enumerate(manual_frames, start=1):
                ts = str(mf["timestamp"])
                name = str(mf.get("name", f"manual_{idx:02d}"))
                section = str(mf.get("section", "sec:overview"))
                crop = tuple(mf["crop"]) if mf.get("crop") else None
                out = unit_paths.figures_dir / f"manual_{idx:02d}_{name}.png"
                capture_manual_frame(video_path, ts, out, crop=crop)
                rel = to_posix(out.relative_to(unit_paths.notes_dir))
                result.figures.append(
                    {
                        "path": rel,
                        "source_type": "manual_video_screenshot",
                        "source_video": spec.url or to_posix(video_path),
                        "note_section": section,
                        "review_status": "manually selected and visually reviewed; no timestamp is used in the notes",
                        "sha256": sha256_file(out),
                    }
                )
                result.coverage.append({"source_type": "manual_screenshot", "path": rel, "note_section": section})

        if unit_paths.cover_jpg.exists():
            result.figures.append(
                {
                    "path": "figures/cover.jpg",
                    "source_type": "video_thumbnail",
                    "source_url": spec.url,
                    "usage": "title_page",
                    "sha256": sha256_file(unit_paths.cover_jpg),
                }
            )
        return result
