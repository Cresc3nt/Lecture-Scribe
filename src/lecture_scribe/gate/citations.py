"""Balanced-brace LaTeX footnote extraction and optional online arXiv/DOI citation verification."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from lecture_scribe.adapters.paper import fetch_arxiv_metadata, fetch_doi_metadata
from lecture_scribe.utils import read_json, write_json


ARXIV_URL_RE = re.compile(r"https?://arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})")
DOI_URL_RE = re.compile(r"https?://(?:dx\.)?doi\.org/(10\.\d{4,9}/[^\s}]+)")
HREF_RE = re.compile(r"\\href\{([^}]+)\}")


def extract_footnotes(text: str) -> list[str]:
    """Extract all \\footnote{...} bodies safely handling nested braces and escaped braces."""
    entries: list[str] = []
    for match in re.finditer(r"\\footnote\{", text):
        start = pos = match.end()
        depth = 1
        while pos < len(text) and depth:
            ch = text[pos]
            if ch == "\\" and pos + 1 < len(text) and text[pos + 1] in "{}%":
                pos += 2
                continue
            depth += (ch == "{") - (ch == "}")
            pos += 1
        if depth != 0:
            entries.append("__UNCLOSED__")
        else:
            entries.append(text[start : pos - 1])
    return entries


def verify_footnotes(
    footnotes: list[str],
    *,
    online: bool = False,
    cache_path: Path | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Audit footnote link hygiene and optionally verify arXiv/DOI metadata online."""
    errors: list[str] = []
    records: list[dict[str, Any]] = []
    cache: dict[str, Any] = {}
    if cache_path and cache_path.exists():
        try:
            loaded = read_json(cache_path)
            if isinstance(loaded, dict):
                cache = loaded
        except Exception:
            cache = {}

    for idx, body in enumerate(footnotes, start=1):
        if body == "__UNCLOSED__":
            errors.append(f"Unclosed \\footnote #{idx}")
            continue
        urls = HREF_RE.findall(body)
        if not urls:
            errors.append(f"Footnote #{idx} missing \\href link: {body[:60]!r}")
        entry: dict[str, Any] = {"footnote": idx, "latex": body, "urls": urls}
        if online:
            verified: dict[str, Any] = {}
            for url in urls:
                am = ARXIV_URL_RE.search(url)
                dm = DOI_URL_RE.search(url)
                if am:
                    aid = am.group(1)
                    key = f"arxiv:{aid}"
                    if key not in cache:
                        try:
                            cache[key] = fetch_arxiv_metadata(aid)
                        except Exception as exc:
                            errors.append(f"Footnote #{idx} failed arXiv verification ({aid}): {exc}")
                            continue
                    verified[key] = cache[key]
                elif dm:
                    doi = dm.group(1)
                    key = f"doi:{doi}"
                    if key not in cache:
                        try:
                            cache[key] = fetch_doi_metadata(doi)
                        except Exception as exc:
                            errors.append(f"Footnote #{idx} failed DOI verification ({doi}): {exc}")
                            continue
                    verified[key] = cache[key]
            entry["verified_metadata"] = verified
        records.append(entry)

    if online and cache_path is not None:
        write_json(cache_path, cache)
    return records, errors
