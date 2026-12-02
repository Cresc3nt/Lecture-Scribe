"""Academic paper adapter (arXiv / DOI / PDF) for Paper-Grounded Expansion in video-less courses."""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path
from typing import Any

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.pdf_backend import extract_full_text, get_page_count
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import download_file, fetch_text, sha256_file, slugify, to_posix, write_json


def fetch_arxiv_metadata(arxiv_id: str) -> dict[str, Any]:
    """Fetch authoritative citation metadata from arXiv abstract page."""
    clean_id = re.sub(r"v\d+$", "", arxiv_id.strip())
    url = f"https://arxiv.org/abs/{clean_id}"
    status, body = fetch_text(url)
    if status != 200 or not body:
        raise RuntimeError(f"arXiv returned HTTP {status} for {clean_id}")
    meta = {
        key: html.unescape(val)
        for key, val in re.findall(r'name="(citation_title|citation_date)"\s+content="([^"]+)"', body)
    }
    authors = [
        html.unescape(a)
        for a in re.findall(r'name="citation_author"\s+content="([^"]+)"', body)
    ]
    abs_match = re.search(r'<blockquote class="abstract[^"]*">(.*?)</blockquote>', body, re.S)
    abstract = ""
    if abs_match:
        abstract = re.sub(r"<[^>]+>", "", abs_match.group(1))
        abstract = re.sub(r"^\s*Abstract:\s*", "", abstract).strip()
        abstract = re.sub(r"\s+", " ", html.unescape(abstract))
    return {
        "kind": "arxiv",
        "id": clean_id,
        "url": url,
        "pdf_url": f"https://arxiv.org/pdf/{clean_id}.pdf",
        "title": meta.get("citation_title", ""),
        "date": meta.get("citation_date", ""),
        "authors": authors,
        "abstract": abstract,
    }


def fetch_doi_metadata(doi: str) -> dict[str, Any]:
    """Fetch authoritative bibliographic metadata via Crossref public API."""
    clean_doi = doi.strip()
    url = f"https://api.crossref.org/works/{clean_doi}"
    status, body = fetch_text(url)
    if status != 200 or not body:
        raise RuntimeError(f"Crossref returned HTTP {status} for DOI {clean_doi}")
    msg = json.loads(body).get("message", {})
    titles = msg.get("title") or [""]
    authors = [
        f"{a.get('given', '')} {a.get('family', '')}".strip()
        for a in (msg.get("author") or [])
    ]
    issued = msg.get("issued", {}).get("date-parts", [[None]])[0]
    year = str(issued[0]) if issued and issued[0] else ""
    venue = (msg.get("container-title") or [""])[0]
    return {
        "kind": "doi",
        "id": clean_doi,
        "url": f"https://doi.org/{clean_doi}",
        "title": titles[0],
        "date": year,
        "venue": venue,
        "authors": authors,
    }


class PaperAdapter(SourceAdapter):
    source_type = "paper"

    def fetch(self, spec: SourceSpec, unit_paths: UnitPaths) -> Path | None:
        unit_paths.readings_dir.mkdir(parents=True, exist_ok=True)
        if spec.local_path:
            src = Path(spec.local_path)
            if not src.is_absolute():
                src = (unit_paths.root / src).resolve()
            dest = unit_paths.readings_dir / src.name
            if src.exists() and src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            return dest if dest.exists() else src

        arxiv_id = str(spec.options.get("arxiv_id", "")).strip()
        if not arxiv_id and "arxiv.org/" in spec.url:
            m = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", spec.url)
            if m:
                arxiv_id = m.group(1)

        download_pdf = bool(spec.options.get("download_pdf", True))
        if arxiv_id and download_pdf:
            dest = unit_paths.readings_dir / f"arxiv_{arxiv_id}.pdf"
            if not dest.exists():
                download_file(f"https://arxiv.org/pdf/{arxiv_id}.pdf", dest)
            return dest

        if spec.url.lower().endswith(".pdf") and download_pdf:
            dest = unit_paths.readings_dir / (slugify(spec.title or Path(spec.url).stem) + ".pdf")
            if not dest.exists():
                download_file(spec.url, dest)
            return dest

        return None

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        unit_paths.readings_dir.mkdir(parents=True, exist_ok=True)
        result = ExtractionResult()

        arxiv_id = str(spec.options.get("arxiv_id", "")).strip()
        doi = str(spec.options.get("doi", "")).strip()
        if not arxiv_id and "arxiv.org/" in spec.url:
            m = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})", spec.url)
            if m:
                arxiv_id = m.group(1)

        meta: dict[str, Any] = {"title": spec.title, "url": spec.url}
        if arxiv_id:
            try:
                meta = fetch_arxiv_metadata(arxiv_id)
                write_json(unit_paths.readings_dir / f"arxiv_{arxiv_id}.meta.json", meta)
                if meta.get("abstract"):
                    result.text_chunks.append(f"[Paper arXiv:{arxiv_id}] {meta.get('title')}\n{meta['abstract']}")
            except Exception as exc:
                result.notes.append(f"Metadata fetch failed for arXiv:{arxiv_id}: {exc}")
        elif doi:
            try:
                meta = fetch_doi_metadata(doi)
                write_json(unit_paths.readings_dir / f"doi_{slugify(doi)}.meta.json", meta)
                result.text_chunks.append(f"[Paper DOI:{doi}] {meta.get('title')}")
            except Exception as exc:
                result.notes.append(f"Metadata fetch failed for DOI:{doi}: {exc}")

        pdf_path = self.fetch(spec, unit_paths)
        entry: dict[str, Any] = {
            "type": "reading_paper",
            "title": meta.get("title") or spec.title,
            "source_url": meta.get("url") or spec.url,
            "authors": meta.get("authors", []),
            "date": meta.get("date", ""),
            "role": str(spec.options.get("role", "course_reading")),  # course_reading or cited_in_slides
        }
        if pdf_path and pdf_path.exists():
            rel = to_posix(pdf_path.relative_to(unit_paths.root)) if pdf_path.is_relative_to(unit_paths.root) else to_posix(pdf_path)
            entry["path"] = rel
            entry["sha256"] = sha256_file(pdf_path)
            try:
                entry["pages"] = get_page_count(pdf_path)
                text = extract_full_text(pdf_path)
                if text.strip():
                    result.text_chunks.append(f"[Reading PDF {pdf_path.name}]\n{text[:12000]}")
            except Exception as exc:
                result.notes.append(f"Could not extract text from reading PDF {pdf_path.name}: {exc}")

        result.source_entries.append(entry)
        result.coverage.append({"paper": entry["title"], "url": entry["source_url"], "status": "reading_indexed"})
        return result
