"""Markdown and HTML course documentation adapter (course notes, Sphinx/Quarto pages, wikis)."""

from __future__ import annotations

import re
import shutil
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter, discover_paper_refs
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import (
    convert_image_for_latex,
    download_file,
    fetch_text,
    read_text_utf8,
    sha256_file,
    slugify,
    to_posix,
    write_text_utf8,
)


MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
SKIP_HTML_TAGS = {"script", "style", "nav", "header", "footer", "noscript", "aside"}


class _CleanHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.text_parts: list[str] = []
        self.images: list[tuple[str, str]] = []  # (src, alt)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in SKIP_HTML_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "img" and attr_map.get("src"):
            self.images.append((attr_map["src"], attr_map.get("alt", "")))
        elif t == "a" and attr_map.get("href"):
            self.links.append(attr_map["href"])
        elif t in ("h1", "h2", "h3", "h4", "p", "li", "pre", "tr"):
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in SKIP_HTML_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self.text_parts.append(data.strip() + " ")


class WebDocAdapter(SourceAdapter):
    source_type = "web_doc"

    def fetch(self, spec: SourceSpec, unit_paths: UnitPaths) -> Path:
        unit_paths.sources_dir.mkdir(parents=True, exist_ok=True)
        if spec.local_path:
            src = Path(spec.local_path)
            if not src.is_absolute():
                src = (unit_paths.root / src).resolve()
            dest = unit_paths.sources_dir / src.name
            if src.exists() and src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            return dest if dest.exists() else src

        parsed = urlparse(spec.url)
        name = Path(parsed.path).name or "course_notes.html"
        if not Path(name).suffix:
            name = slugify(name) + ".html"
        dest = unit_paths.sources_dir / name
        if not dest.exists():
            status, body = fetch_text(spec.url)
            if status >= 400:
                raise RuntimeError(f"HTTP {status} fetching {spec.url}")
            write_text_utf8(dest, body)
        return dest

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        orig_parent = Path(spec.local_path).resolve().parent if spec.local_path else None
        doc_path = self.fetch(spec, unit_paths)
        raw = read_text_utf8(doc_path)
        result = ExtractionResult()

        rel_source = to_posix(doc_path.relative_to(unit_paths.root)) if doc_path.is_relative_to(unit_paths.root) else to_posix(doc_path)
        is_html = doc_path.suffix.lower() in (".html", ".htm") or "<html" in raw[:500].lower()

        image_refs: list[tuple[str, str]] = []
        links: list[str] = []
        if is_html:
            parser = _CleanHtmlParser()
            parser.feed(raw)
            clean_text = re.sub(r"\n{3,}", "\n\n", "".join(parser.text_parts)).strip()
            image_refs = parser.images
            links = parser.links
        else:
            clean_text = raw
            image_refs = [(m.group(2), m.group(1)) for m in MD_IMG_RE.finditer(raw)]

        result.source_entries.append(
            {
                "path": rel_source,
                "source_url": spec.url,
                "type": "web_doc_html" if is_html else "web_doc_markdown",
                "license": spec.license,
                "sha256": sha256_file(doc_path),
            }
        )
        if clean_text:
            result.text_chunks.append(clean_text)
        result.discovered_papers.extend(discover_paper_refs(clean_text, links))

        unit_paths.figures_dir.mkdir(parents=True, exist_ok=True)
        seen: set[str] = set()
        exclude = set(spec.options.get("exclude_images", []) or [])
        base_url = spec.url

        for idx, (src_ref, alt) in enumerate(image_refs, start=1):
            if not src_ref or src_ref.startswith("data:") or src_ref in seen or src_ref in exclude:
                continue
            seen.add(src_ref)
            resolved = src_ref if src_ref.startswith(("http://", "https://")) else (urljoin(base_url, src_ref) if base_url else src_ref)
            suffix = Path(urlparse(src_ref).path).suffix.lower()
            if suffix not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".avif"):
                continue
            stem = slugify(Path(urlparse(src_ref).path).stem, max_len=45)
            raw_out = unit_paths.figures_dir / f"official_doc_{idx:02d}_{stem}{suffix}"
            try:
                local_candidates = [doc_path.parent / src_ref]
                if orig_parent is not None:
                    local_candidates.append(orig_parent / src_ref)
                local_hit = next((c for c in local_candidates if c.exists() and c.is_file()), None)
                if local_hit is not None:
                    shutil.copy2(local_hit, raw_out)
                elif resolved.startswith(("http://", "https://")):
                    download_file(resolved, raw_out)
                else:
                    continue
                if suffix in (".webp", ".gif", ".avif"):
                    out = convert_image_for_latex(raw_out, raw_out.with_suffix(".png"), target_format="PNG")
                    raw_out.unlink(missing_ok=True)
                else:
                    out = raw_out
                rel_fig = to_posix(out.relative_to(unit_paths.notes_dir))
                result.figures.append(
                    {
                        "path": rel_fig,
                        "source_type": "web_doc_image",
                        "source_file": rel_source,
                        "source_url": resolved,
                        "alt": alt,
                        "note_section": "sec:overview",
                        "method": "extracted from course web/markdown document",
                        "sha256": sha256_file(out),
                    }
                )
                result.coverage.append({"source_asset": src_ref, "status": "figure", "path": rel_fig})
            except Exception as exc:
                raw_out.unlink(missing_ok=True)
                result.unresolved_downloads.append({"url": resolved, "error": str(exc)})

        return result
