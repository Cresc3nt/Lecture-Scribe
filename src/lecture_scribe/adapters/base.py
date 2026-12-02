"""Base abstractions for multimodal course source adapters."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lecture_scribe.schema import SourceSpec, UnitPaths


ARXIV_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arXiv:)\s*(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")


def discover_paper_refs(text: str, links: list[str] | None = None) -> list[dict[str, str]]:
    """Extract unique arXiv IDs and DOIs from text and hyperlinks."""
    haystack = text + "\n" + "\n".join(links or [])
    refs: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for match in ARXIV_RE.finditer(haystack):
        ident = match.group(1)
        key = ("arxiv", ident)
        if key not in seen:
            seen.add(key)
            refs.append({"kind": "arxiv", "id": ident, "url": f"https://arxiv.org/abs/{ident}"})
    for match in DOI_RE.finditer(haystack):
        doi = match.group(1).rstrip(".,;:)")
        key = ("doi", doi)
        if key not in seen:
            seen.add(key)
            refs.append({"kind": "doi", "id": doi, "url": f"https://doi.org/{doi}"})
    return refs


@dataclass
class ExtractionResult:
    source_entries: list[dict[str, Any]] = field(default_factory=list)
    figures: list[dict[str, Any]] = field(default_factory=list)
    coverage: list[dict[str, Any]] = field(default_factory=list)
    text_chunks: list[str] = field(default_factory=list)
    discovered_papers: list[dict[str, str]] = field(default_factory=list)
    unresolved_downloads: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def merge(self, other: ExtractionResult) -> None:
        self.source_entries.extend(other.source_entries)
        self.figures.extend(other.figures)
        self.coverage.extend(other.coverage)
        self.text_chunks.extend(other.text_chunks)
        seen_papers = {(p["kind"], p["id"]) for p in self.discovered_papers}
        for paper in other.discovered_papers:
            key = (paper["kind"], paper["id"])
            if key not in seen_papers:
                seen_papers.add(key)
                self.discovered_papers.append(paper)
        self.unresolved_downloads.extend(other.unresolved_downloads)
        self.notes.extend(other.notes)


class SourceAdapter:
    """Protocol implemented by every multimodal source adapter."""

    source_type: str = ""

    def fetch(self, spec: SourceSpec, unit_paths: UnitPaths) -> Path | None:
        """Download or resolve the primary source artifact into unit_paths.sources_dir."""
        raise NotImplementedError

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        """Extract text outlines, figures, paper links, and provenance metadata."""
        raise NotImplementedError
