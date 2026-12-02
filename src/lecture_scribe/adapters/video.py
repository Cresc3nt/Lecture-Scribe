"""Video platform adapter (YouTube / Bilibili / local) with strict manual-only frame capture."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import prepare_cover_image, sha256_file, to_posix, write_json


def detect_platform(url: str) -> str:
    low = url.lower()
    if "youtube.com" in low or "youtu.be" in low:
        return "youtube"
    if "bilibili.com" in low or "b23.tv" in low:
        return "bilibili"
    return "generic"


def _ytdlp_base_cmd(cookies_from_browser: str = "") -> list[str]:
    if not shutil.which("yt-dlp"):
        raise RuntimeError('yt-dlp not found. Install media extras: pip install "Lecture-Scribe[media]"')
    cmd = ["yt-dlp"]
    if cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    return cmd


def fetch_video_metadata(url: str, *, cookies_from_browser: str = "") -> dict[str, Any]:
    cmd = _ytdlp_base_cmd(cookies_from_browser) + ["--dump-json", "--no-download", url]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace")
    return json.loads(out.splitlines()[0])


def download_cover(url: str, unit_paths: UnitPaths, *, cookies_from_browser: str = "") -> Path | None:
    unit_paths.media_dir.mkdir(parents=True, exist_ok=True)
    cmd = _ytdlp_base_cmd(cookies_from_browser) + [
        "--write-thumbnail",
        "--skip-download",
        "-o",
        str(unit_paths.media_dir / "cover.%(ext)s"),
        url,
    ]
    subprocess.run(cmd, check=True)
    return prepare_cover_image(unit_paths.media_dir, unit_paths.cover_jpg)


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
        if spec.url:
            try:
                meta = fetch_video_metadata(spec.url, cookies_from_browser=cookies)
                write_json(unit_paths.media_dir / "metadata.json", meta)
            except Exception:
                pass
            try:
                download_cover(spec.url, unit_paths, cookies_from_browser=cookies)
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
