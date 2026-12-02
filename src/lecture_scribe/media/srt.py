"""Unified SRT parser, writer, and YouTube/Bilibili auto-subtitle cleaner."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

from lecture_scribe.utils import read_text_utf8, write_text_utf8


TIMESTAMP_RE = re.compile(
    r"(?P<hours>\d{2}):(?P<minutes>\d{2}):(?P<seconds>\d{2})[,.:](?P<milliseconds>\d{3})"
)
TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class SrtCue:
    index: int
    start_ms: int
    end_ms: int
    text: str


def parse_timestamp_ms(value: str) -> int:
    m = TIMESTAMP_RE.search(value)
    if not m:
        raise ValueError(f"Invalid SRT timestamp: {value!r}")
    h = int(m.group("hours"))
    mi = int(m.group("minutes"))
    s = int(m.group("seconds"))
    ms = int(m.group("milliseconds"))
    return ((h * 60 + mi) * 60 + s) * 1000 + ms


def format_timestamp_srt(milliseconds: int) -> str:
    seconds, ms = divmod(max(milliseconds, 0), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def format_timestamp_anchor(milliseconds: int, *, include_ms: bool = False) -> str:
    seconds, ms = divmod(max(milliseconds, 0), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    base = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{base}.{ms:03d}" if include_ms else base


def clean_cue_text(lines: list[str]) -> str:
    text = " ".join(line.strip() for line in lines if line.strip())
    text = html.unescape(TAG_RE.sub("", text))
    return SPACE_RE.sub(" ", text).strip()


def parse_srt_text(raw: str) -> tuple[list[SrtCue], int]:
    """Parse SRT content into (cues, malformed_block_count)."""
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized)
    cues: list[SrtCue] = []
    malformed = 0

    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        timing_idx = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing_idx is None:
            malformed += 1
            continue
        start_s, end_s = lines[timing_idx].split("-->", maxsplit=1)
        try:
            start_ms = parse_timestamp_ms(start_s.strip())
            end_ms = parse_timestamp_ms(end_s.strip())
        except ValueError:
            malformed += 1
            continue
        text = clean_cue_text(lines[timing_idx + 1 :])
        if not text or end_ms <= start_ms:
            continue
        cue_idx = len(cues) + 1
        if timing_idx > 0:
            try:
                cue_idx = int(lines[timing_idx - 1].strip())
            except ValueError:
                pass
        cues.append(SrtCue(index=cue_idx, start_ms=start_ms, end_ms=end_ms, text=text))
    return cues, malformed


def parse_srt_file(path: Path) -> tuple[list[SrtCue], int]:
    return parse_srt_text(read_text_utf8(path))


def dump_srt(cues: list[SrtCue], *, reindex: bool = False) -> str:
    blocks: list[str] = []
    for pos, cue in enumerate(cues, start=1):
        idx = pos if reindex else cue.index
        blocks.append(f"{idx}\n{format_timestamp_srt(cue.start_ms)} --> {format_timestamp_srt(cue.end_ms)}\n{cue.text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def write_srt_file(path: Path, cues: list[SrtCue], *, reindex: bool = False) -> Path:
    return write_text_utf8(path, dump_srt(cues, reindex=reindex))


def clean_auto_subtitles(cues: list[SrtCue]) -> tuple[list[SrtCue], int]:
    """Deduplicate consecutive/substring-repeated auto-generated subtitle cues."""
    clean: list[SrtCue] = []
    seen_exact: set[tuple[int, int, str]] = set()
    for cue in cues:
        key = (cue.start_ms, cue.end_ms, cue.text)
        if key in seen_exact:
            continue
        seen_exact.add(key)
        if clean:
            prev = clean[-1]
            # Auto-subtitles often repeat the exact previous phrase or grow it progressively
            if cue.text == prev.text and cue.start_ms - prev.end_ms < 2000:
                continue
            if cue.text in prev.text and cue.start_ms <= prev.end_ms + 500:
                continue
            if prev.text in cue.text and cue.start_ms <= prev.end_ms + 500:
                clean[-1] = SrtCue(prev.index, prev.start_ms, cue.end_ms, cue.text)
                continue
        clean.append(cue)
    removed = len(cues) - len(clean)
    return clean, removed
