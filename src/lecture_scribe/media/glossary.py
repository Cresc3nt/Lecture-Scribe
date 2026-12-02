"""Automatic Whisper domain-prompt synthesis and deterministic EN/ZH glossary correction."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from lecture_scribe.media.srt import SrtCue, parse_srt_file, write_srt_file
from lecture_scribe.utils import read_json, write_text_utf8


# Matches technical acronyms, CamelCase terms, hyphenated tech terms, and model names
TECH_TERM_RE = re.compile(
    r"\b(?:[A-Z]{2,}[a-z0-9]*(?:-[A-Za-z0-9]+)*|[A-Z][a-z]+[A-Z][A-Za-z0-9-]*|[A-Za-z]+-\d+(?:\.\d+)?)\b"
)
COMMON_STOP_ACRONYMS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THAT", "THIS", "ARE", "NOT", "BUT",
    "YOU", "ALL", "CAN", "HER", "WAS", "ONE", "OUR", "OUT", "PDF", "HTTP", "HTTPS", "URL",
}


def build_whisper_prompt(
    *,
    course_title: str,
    unit_title: str = "",
    instructor: str = "",
    source_texts: list[str] | None = None,
    extra_terms: list[str] | None = None,
    max_terms: int = 55,
) -> str:
    """Synthesize a dense <= 224-token Whisper initial_prompt from official course sources."""
    counts: Counter[str] = Counter()
    for chunk in source_texts or []:
        for m in TECH_TERM_RE.finditer(chunk):
            term = m.group(0)
            if term.upper() in COMMON_STOP_ACRONYMS or len(term) > 36:
                continue
            counts[term] += 1

    ordered_terms: list[str] = []
    seen_lower: set[str] = set()
    for term in list(extra_terms or []) + [t for t, _ in counts.most_common(max_terms * 2)]:
        t = term.strip()
        if not t or t.lower() in seen_lower:
            continue
        seen_lower.add(t.lower())
        ordered_terms.append(t)
        if len(ordered_terms) >= max_terms:
            break

    header_parts = [course_title.strip()]
    if unit_title.strip():
        header_parts.append(unit_title.strip())
    if instructor.strip():
        header_parts.append(f"Instructor: {instructor.strip()}")

    prompt = ". ".join(header_parts) + "."
    if ordered_terms:
        prompt += " Key terms: " + ", ".join(ordered_terms) + "."
    return prompt


def save_whisper_prompt(path: Path, prompt: str) -> Path:
    return write_text_utf8(path, prompt.strip() + "\n")


def apply_glossary_text(text: str, glossary: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """Apply deterministic string/regex glossary rules to text and return (new_text, diffs)."""
    diffs: list[dict[str, str]] = []
    updated = text
    for key, val in glossary.items():
        if key.startswith("_"):
            continue
        if isinstance(val, dict) and val.get("regex"):
            flags = re.I if val.get("ignore_case", False) else 0
            replacement = str(val.get("replace", ""))

            def _repl(m: re.Match[str]) -> str:
                if m.group(0) != replacement:
                    diffs.append({"original": m.group(0), "corrected": replacement, "rule": key})
                return replacement

            updated = re.sub(key, _repl, updated, flags=flags)
        else:
            replacement = str(val)
            # For pure ASCII tokens, match whole-word boundaries; for CJK, match directly
            is_ascii = all(ord(ch) < 128 for ch in key)
            if is_ascii:
                pattern = re.compile(r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])")

                def _ascii_repl(m: re.Match[str]) -> str:
                    if m.group(0) != replacement:
                        diffs.append({"original": m.group(0), "corrected": replacement, "rule": key})
                    return replacement

                updated = pattern.sub(_ascii_repl, updated)
            elif key in updated:
                count = updated.count(key)
                updated = updated.replace(key, replacement)
                for _ in range(count):
                    diffs.append({"original": key, "corrected": replacement, "rule": key})
    return updated, diffs


def apply_glossary_to_srt(
    input_srt: Path,
    glossary_path: Path,
    output_srt: Path,
) -> tuple[list[SrtCue], list[dict[str, Any]]]:
    """Apply a course glossary JSON to an SRT file and return updated cues + edit audit log."""
    cues, _ = parse_srt_file(input_srt)
    glossary = read_json(glossary_path) if glossary_path.exists() else {}
    new_cues: list[SrtCue] = []
    audit_edits: list[dict[str, Any]] = []

    for cue in cues:
        fixed_text, diffs = apply_glossary_text(cue.text, glossary)
        if diffs:
            for d in diffs:
                audit_edits.append({"index": cue.index, "stage": "glossary", **d})
        new_cues.append(SrtCue(cue.index, cue.start_ms, cue.end_ms, fixed_text))

    write_srt_file(output_srt, new_cues)
    return new_cues, audit_edits
