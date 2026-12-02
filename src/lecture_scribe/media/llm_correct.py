"""Pluggable LLM segment-level SRT terminology correction (Layer 3).

Supports three pluggable backends so users can reuse either local authenticated CLI agents
or standard API endpoints without hard-locking to one vendor:
  - claude-cli: `claude -p --output-format json --json-schema ...`
  - codex-cli:  `codex exec ...`
  - openai-api: OpenAI-compatible HTTP Chat Completions endpoint (OPENAI_API_KEY / OPENAI_BASE_URL)
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from lecture_scribe.media.srt import SrtCue, parse_srt_file, write_srt_file
from lecture_scribe.utils import read_json, read_text_utf8, write_json


SYSTEM_PROMPT = """You are a strict technical lecture subtitle proofreader (English, Chinese, or mixed EN/ZH).
Task: Correct ASR / Whisper recognition errors in technical terms, person names, acronyms, and model/paper titles.

Strict rules:
- Input has N SRT entries; output MUST contain ALL N entries with identical integer `index` values.
- If an entry is already correct, copy its exact text unchanged.
- Use official spelling for technical jargon (e.g., BPE, Transformer, RoPE, Triton, ZeRO, Raft, MVCC, RLVR, GRPO).
- Fix Chinese homophone errors according to course context while preserving spoken wording and disfluencies.
- NEVER paraphrase, translate, summarize, merge, or split entries.

Output ONLY a valid JSON object: {"corrections": [{"index": int, "text": str}, ...]}. No prose or code fences."""

CORRECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "corrections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "text": {"type": "string"},
                },
                "required": ["index", "text"],
            },
        }
    },
    "required": ["corrections"],
}


def group_cues_into_segments(
    cues: list[SrtCue],
    *,
    segment_seconds: float = 90.0,
    max_entries: int = 25,
) -> list[list[SrtCue]]:
    """Split cues into ~90s sentence-aligned chunks with an entry cap to prevent truncation."""
    groups: list[list[SrtCue]] = []
    current: list[SrtCue] = []
    start_ms: int | None = None
    target_ms = int(segment_seconds * 1000)

    for cue in cues:
        if start_ms is None:
            start_ms = cue.start_ms
        current.append(cue)
        elapsed_ms = cue.end_ms - start_ms
        ends_sentence = cue.text.rstrip().endswith((".", "?", "!", "。", "？", "！"))
        if (elapsed_ms >= target_ms and ends_sentence) or len(current) >= max_entries or elapsed_ms >= int(target_ms * 1.6):
            groups.append(current)
            current = []
            start_ms = None
    if current:
        groups.append(current)
    return groups


def _build_user_prompt(segment: list[SrtCue], context: str, source_digest: str = "") -> str:
    lines = [
        f"Course context: {context}",
        "",
        f"Correct the following {len(segment)} SRT entries (output array length MUST equal {len(segment)}):",
    ]
    for cue in segment:
        lines.append(f"[{cue.index}] {cue.text}")
    if source_digest.strip():
        lines.extend(["", "Authoritative terms / excerpts from official course materials:", source_digest[:3000]])
    lines.extend(["", f"Return JSON with exact {len(segment)} items in `corrections`."])
    return "\n".join(lines)


def _extract_corrections_map(obj: Any) -> dict[int, str]:
    if not isinstance(obj, dict):
        return {}
    items = obj.get("corrections")
    if not isinstance(items, list):
        return {}
    result: dict[int, str] = {}
    for item in items:
        if isinstance(item, dict) and "index" in item and "text" in item:
            result[int(item["index"])] = str(item["text"])
    return result


def _call_claude_cli(prompt: str, model: str, timeout: int = 240) -> dict[int, str]:
    cmd = [
        "claude", "-p",
        "--model", model,
        "--output-format", "json",
        "--json-schema", json.dumps(CORRECTION_SCHEMA),
        "--no-session-persistence",
        "--append-system-prompt", SYSTEM_PROMPT,
        prompt,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI failed (rc={proc.returncode}): {proc.stderr[:300]}")
    events = json.loads(proc.stdout)
    if isinstance(events, list):
        for ev in events:
            if isinstance(ev, dict) and ev.get("type") == "result":
                inner = ev.get("structured_output")
                if inner is None and isinstance(ev.get("result"), str):
                    inner = json.loads(ev["result"])
                return _extract_corrections_map(inner)
    return _extract_corrections_map(events)


def _call_openai_compat_api(prompt: str, model: str, timeout: int = 180) -> dict[int, str]:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY environment variable is required for backend='openai-api'")
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    payload = {
        "model": model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"]
    return _extract_corrections_map(json.loads(content))


def _call_codex_cli(prompt: str, model: str, timeout: int = 240) -> dict[int, str]:
    full_prompt = SYSTEM_PROMPT + "\n\n" + prompt
    cmd = ["codex", "exec"]
    if model and model != "default":
        cmd.extend(["-m", model])
    cmd.append(full_prompt)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"codex CLI failed (rc={proc.returncode}): {proc.stderr[:300]}")
    raw = proc.stdout.strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1:
        return {}
    return _extract_corrections_map(json.loads(raw[start : end + 1]))


def correct_srt_with_llm(
    input_srt: Path,
    output_srt: Path,
    *,
    context: str,
    backend: str = "claude-cli",
    model: str = "sonnet",
    source_digest_path: Path | None = None,
    cache_dir: Path | None = None,
    segment_seconds: float = 90.0,
    parallel: int = 1,
) -> tuple[list[SrtCue], list[dict[str, Any]]]:
    """Run cached segment-level LLM terminology correction on an SRT file."""
    cues, _ = parse_srt_file(input_srt)
    segments = group_cues_into_segments(cues, segment_seconds=segment_seconds)
    cache_root = cache_dir or input_srt.with_suffix(".llm_cache")
    cache_root.mkdir(parents=True, exist_ok=True)
    digest = read_text_utf8(source_digest_path) if source_digest_path and source_digest_path.exists() else ""

    callers = {
        "claude-cli": _call_claude_cli,
        "codex-cli": _call_codex_cli,
        "openai-api": _call_openai_compat_api,
    }
    if backend not in callers:
        raise ValueError(f"Unsupported LLM backend: {backend!r}. Choose from {sorted(callers)}")
    caller = callers[backend]

    def _run_segment(seg: list[SrtCue]) -> dict[int, str]:
        key_file = cache_root / f"seg_{seg[0].index:05d}_{seg[-1].index:05d}.json"
        if key_file.exists():
            cached = read_json(key_file)
            return {int(k): str(v) for k, v in cached.get("corrections", {}).items()}
        prompt = _build_user_prompt(seg, context, digest)
        for attempt in range(3):
            try:
                parsed = caller(prompt, model)
                if len(parsed) >= max(1, len(seg) // 2):
                    write_json(key_file, {"corrections": parsed, "backend": backend, "model": model})
                    return parsed
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2 * (attempt + 1))
        return {}

    merged: dict[int, str] = {c.index: c.text for c in cues}
    if parallel <= 1:
        for seg in segments:
            merged.update(_run_segment(seg))
    else:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futures = [pool.submit(_run_segment, seg) for seg in segments]
            for fut in as_completed(futures):
                merged.update(fut.result())

    updated_cues: list[SrtCue] = []
    edits: list[dict[str, Any]] = []
    for cue in cues:
        new_text = merged.get(cue.index, cue.text)
        if new_text != cue.text:
            edits.append(
                {"index": cue.index, "stage": f"llm:{backend}", "original": cue.text, "corrected": new_text}
            )
        updated_cues.append(SrtCue(cue.index, cue.start_ms, cue.end_ms, new_text))

    write_srt_file(output_srt, updated_cues)
    return updated_cues, edits
