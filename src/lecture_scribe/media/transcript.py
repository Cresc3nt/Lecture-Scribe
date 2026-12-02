"""Convert an SRT subtitle file into a time-anchored bilingual-aware verbatim transcript.

Preserves spoken emphasis and repetitions by default. Suffix/prefix overlap trimming is
applied ONLY when `--rolling-captions` is explicitly enabled for confirmed rolling captions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lecture_scribe.media.srt import SrtCue, format_timestamp_anchor, parse_srt_file
from lecture_scribe.utils import write_text_utf8


SPACE_RE = re.compile(r"\s+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")


@dataclass(frozen=True)
class TranscriptStats:
    parsed_cues: int
    retained_cues: int
    duplicate_cues: int
    overlap_trimmed_cues: int
    malformed_blocks: int
    paragraphs: int
    word_count: int
    cjk_count: int
    effective_units: int
    first_cue: str
    last_cue_end: str


def count_effective_units(text: str) -> tuple[int, int, int]:
    """Return (english_words, cjk_chars, combined_effective_units) for EN/ZH/mixed text."""
    cjk = len(CJK_RE.findall(text))
    latin = len(LATIN_WORD_RE.findall(text))
    # Approximate cross-lingual information equivalence: ~1.6 CJK chars ≈ 1 English word
    effective = latin + round(cjk / 1.6)
    return latin, cjk, effective


def trim_rolling_overlap(previous: str, current: str) -> tuple[str, int]:
    """Remove exact suffix/prefix overlap from confirmed rolling captions (EN words or CJK chars)."""
    prev_has_cjk = bool(CJK_RE.search(previous))
    if prev_has_cjk and " " not in previous.strip():
        # Character-level overlap for unspaced Chinese rolling captions
        max_len = min(len(previous), len(current), 40)
        for size in range(max_len, 1, -1):
            if previous[-size:] == current[:size]:
                return current[size:].strip(), size
        return current, 0

    prev_words = previous.split()
    cur_words = current.split()
    max_overlap = min(len(prev_words), len(cur_words), 24)
    for size in range(max_overlap, 0, -1):
        if prev_words[-size:] == cur_words[:size]:
            return " ".join(cur_words[size:]), size
    return current, 0


def deduplicate_cues(
    cues: list[SrtCue],
    *,
    rolling_captions: bool = False,
) -> tuple[list[SrtCue], int, int]:
    """Remove exact timing+text duplicates; trim rolling overlaps only if explicitly enabled."""
    cleaned: list[SrtCue] = []
    duplicate_cues = 0
    overlap_trimmed = 0
    previous_text = ""
    seen: set[tuple[int, int, str]] = set()

    for cue in cues:
        sig = (cue.start_ms, cue.end_ms, cue.text)
        if sig in seen:
            duplicate_cues += 1
            continue
        seen.add(sig)
        text, trimmed = cue.text, 0
        if rolling_captions:
            text, trimmed = trim_rolling_overlap(previous_text, cue.text)
        if not text:
            duplicate_cues += 1
            continue
        if trimmed:
            overlap_trimmed += 1
        cleaned.append(SrtCue(cue.index, cue.start_ms, cue.end_ms, text))
        previous_text = cue.text

    return cleaned, duplicate_cues, overlap_trimmed


def merge_cues_to_paragraphs(
    cues: list[SrtCue],
    *,
    target_seconds: float = 45.0,
    pause_seconds: float = 8.0,
    source_lang: str = "en",
) -> list[tuple[int, int, str]]:
    """Merge cues into time-anchored paragraphs separated by natural pauses or target duration."""
    if not cues:
        return []
    target_ms = int(target_seconds * 1000)
    pause_ms = int(pause_seconds * 1000)
    paragraphs: list[tuple[int, int, str]] = []
    current: list[SrtCue] = []

    def _flush() -> None:
        if not current:
            return
        if source_lang == "zh":
            joined = "".join(
                (c.text if i == 0 else ("" if CJK_RE.search(c.text[:1]) else " ") + c.text)
                for i, c in enumerate(current)
            )
        else:
            joined = " ".join(c.text for c in current)
        paragraphs.append((current[0].start_ms, current[-1].end_ms, SPACE_RE.sub(" ", joined).strip()))
        current.clear()

    for cue in cues:
        if current and cue.start_ms - current[-1].end_ms >= pause_ms:
            _flush()
        current.append(cue)
        if current[-1].end_ms - current[0].start_ms >= target_ms:
            _flush()
    _flush()
    return paragraphs


def build_transcript_markdown(
    srt_path: Path,
    output_md: Path,
    *,
    title: str,
    source_lang: str = "en",
    source_url: str = "",
    materials_url: str = "",
    rolling_captions: bool = False,
    target_seconds: float = 45.0,
    pause_seconds: float = 8.0,
    editorial_status: str = "mechanically merged; terminology review is separate",
) -> TranscriptStats:
    """Convert SRT to a complete, audited Markdown transcript."""
    cues, malformed = parse_srt_file(srt_path)
    if not cues:
        raise ValueError(f"No valid cues found in {srt_path}")

    cleaned, dup_count, overlap_count = deduplicate_cues(cues, rolling_captions=rolling_captions)
    paragraphs = merge_cues_to_paragraphs(
        cleaned,
        target_seconds=target_seconds,
        pause_seconds=pause_seconds,
        source_lang=source_lang,
    )
    first_ms = cleaned[0].start_ms
    last_ms = cleaned[-1].end_ms
    all_text = "\n".join(text for _, _, text in paragraphs)
    latin_words, cjk_chars, effective_units = count_effective_units(all_text)
    raw_word_count = sum(len(text.split()) for _, _, text in paragraphs)

    lines = [
        f"# {title}",
        "",
        "## Transcript Metadata",
        "",
        f"- Source subtitles: `{srt_path.name}`",
        f"- Source language: `{source_lang}`",
    ]
    if source_url:
        lines.append(f"- Lecture video: {source_url}")
    if materials_url:
        lines.append(f"- Official materials: {materials_url}")
    else:
        lines.append("- Official materials: none specified")

    lines.extend(
        [
            f"- Extracted cues: {len(cleaned) + dup_count}",
            f"- Transcript cues: {len(cleaned)}",
            f"- Paragraphs: {len(paragraphs)}",
            f"- Transcript words: {raw_word_count}",
            f"- Transcript CJK chars: {cjk_chars}",
            f"- Effective units: {effective_units}",
            f"- Coverage: {format_timestamp_anchor(first_ms, include_ms=True)}--{format_timestamp_anchor(last_ms, include_ms=True)}",
            f"- Paragraph target: approximately {target_seconds:g} seconds",
            f"- Rolling-caption deduplication: {'enabled' if rolling_captions else 'disabled (spoken repetitions preserved)'}",
            f"- Editorial status: {editorial_status}",
            "",
            "> This is a verbatim transcript in the lecture's original spoken language, not a translated summary. "
            "Time anchors identify the start of each merged paragraph.",
            "",
            "## Transcript",
            "",
        ]
    )

    for start_ms, _, text in paragraphs:
        lines.extend([f"**[{format_timestamp_anchor(start_ms)}]** {text}", ""])

    lines.extend(
        [
            "## Conversion Audit",
            "",
            f"- Malformed SRT blocks ignored: {malformed}",
            f"- Exact duplicate cues removed: {dup_count}",
            f"- Cues with rolling-caption overlap trimmed: {overlap_count}",
            f"- First cue: {format_timestamp_anchor(first_ms, include_ms=True)}",
            f"- Last cue end: {format_timestamp_anchor(last_ms, include_ms=True)}",
            "- No timestamps beyond the paragraph anchors are part of the notes workflow.",
            "",
        ]
    )

    write_text_utf8(output_md, "\n".join(lines))
    return TranscriptStats(
        parsed_cues=len(cues),
        retained_cues=len(cleaned),
        duplicate_cues=dup_count,
        overlap_trimmed_cues=overlap_count,
        malformed_blocks=malformed,
        paragraphs=len(paragraphs),
        word_count=raw_word_count,
        cjk_count=cjk_chars,
        effective_units=effective_units,
        first_cue=format_timestamp_anchor(first_ms, include_ms=True),
        last_cue_end=format_timestamp_anchor(last_ms, include_ms=True),
    )
