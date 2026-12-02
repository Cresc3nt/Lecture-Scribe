"""PDF slide deck adapter with overlay/progressive-reveal clustering and lossless vector extraction."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter, discover_paper_refs
from lecture_scribe.pdf_backend import (
    PdfPageInfo,
    extract_pages_info,
    extract_vector_page,
    get_page_count,
    render_page_png,
)
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import download_file, sha256_file, slugify, to_posix


TOKEN_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]")


def _page_tokens(text: str) -> set[str]:
    return {t.lower() for t in TOKEN_RE.findall(text) if len(t) > 1 or "\u4e00" <= t <= "\u9fff"}


def detect_overlay_clusters(
    pages: list[PdfPageInfo],
    *,
    containment_threshold: float = 0.78,
) -> list[list[int]]:
    """Cluster consecutive progressive-reveal (Beamer/Keynote overlay) slide pages.

    Returns a list of page-number clusters (each sorted ascending). For any cluster with
    len > 1, the last page represents the final populated state of the progressive reveal.
    """
    if not pages:
        return []
    clusters: list[list[int]] = [[pages[0].page_number]]
    prev_tokens = _page_tokens(pages[0].text)
    prev_first_line = (pages[0].text.strip().splitlines() or [""])[0].strip().lower()

    for info in pages[1:]:
        cur_tokens = _page_tokens(info.text)
        cur_first_line = (info.text.strip().splitlines() or [""])[0].strip().lower()
        is_overlay = False
        if prev_tokens and cur_tokens:
            overlap = len(prev_tokens & cur_tokens) / len(prev_tokens)
            same_header = bool(prev_first_line) and prev_first_line == cur_first_line
            if overlap >= containment_threshold and (len(cur_tokens) >= len(prev_tokens) or same_header):
                is_overlay = True
        if is_overlay:
            clusters[-1].append(info.page_number)
        else:
            clusters.append([info.page_number])
        prev_tokens = cur_tokens
        prev_first_line = cur_first_line
    return clusters


class PdfSlideAdapter(SourceAdapter):
    source_type = "pdf_slide"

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
        filename = Path(parsed.path).name or "slides.pdf"
        if not filename.lower().endswith(".pdf"):
            filename = slugify(filename) + ".pdf"
        dest = unit_paths.sources_dir / filename
        if not dest.exists():
            download_file(spec.url, dest)
        return dest

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        pdf_path = self.fetch(spec, unit_paths)
        result = ExtractionResult()
        page_count = get_page_count(pdf_path)
        pages_info = extract_pages_info(pdf_path)
        clusters = detect_overlay_clusters(pages_info)

        # Collect text and paper references across all slides (critical for video-less M2 mode)
        raw_prefix = str(spec.options.get("figure_prefix", "") or "").strip()
        prefix = slugify(raw_prefix, max_len=24) if raw_prefix else ""
        for info in pages_info:
            if info.text.strip():
                slide_hdr = f"[{prefix} | Slide {info.page_number}]" if prefix else f"[Slide {info.page_number}]"
                result.text_chunks.append(f"{slide_hdr}\n{info.text.strip()}")
            for ref in discover_paper_refs(info.text, info.links):
                if ref not in result.discovered_papers:
                    result.discovered_papers.append(ref)

        overlay_intermediates: dict[int, int] = {}
        recommended_pages: list[int] = []
        for cluster in clusters:
            final_page = cluster[-1]
            recommended_pages.append(final_page)
            for intermediate in cluster[:-1]:
                overlay_intermediates[intermediate] = final_page

        # Respect explicit page selection from options.pages (dict[str, str] or list[int]),
        # otherwise auto-select the final page of each non-overlay cluster (excluding page 1 title if > 1 pages)
        explicit_pages = spec.options.get("pages")
        omitted_reasons: dict[str, str] = dict(spec.options.get("omitted", {}) or {})
        render_mode = str(spec.options.get("render_mode", "vector"))  # "vector" or "png"
        dpi = int(spec.options.get("dpi", 220))
        crops: dict[str, list[int]] = dict(spec.options.get("crops", {}) or {})

        selected_map: dict[int, str] = {}
        if isinstance(explicit_pages, dict):
            selected_map = {int(k): str(v) for k, v in explicit_pages.items()}
        elif isinstance(explicit_pages, list):
            selected_map = {int(p): "sec:overview" for p in explicit_pages}
        else:
            for p in recommended_pages:
                if p == 1 and page_count > 1:
                    omitted_reasons.setdefault("1", "Title slide; covered on the notes cover page.")
                    continue
                selected_map[p] = "sec:overview"

        rel_source = to_posix(pdf_path.relative_to(unit_paths.root)) if pdf_path.is_relative_to(unit_paths.root) else to_posix(pdf_path)
        result.source_entries.append(
            {
                "path": rel_source,
                "source_url": spec.url,
                "type": "pdf_slide",
                "pages": page_count,
                "license": spec.license,
                "overlay_clusters": [c for c in clusters if len(c) > 1],
                "sha256": sha256_file(pdf_path),
            }
        )

        unit_paths.figures_dir.mkdir(parents=True, exist_ok=True)
        fname_stem = f"official_{prefix}_p" if prefix else "official_p"
        for page_num in range(1, page_count + 1):
            if page_num in selected_map:
                section = selected_map[page_num]
                crop_box = crops.get(str(page_num))
                if render_mode == "png" or crop_box:
                    fname = f"{fname_stem}{page_num:02d}.png"
                    out = unit_paths.figures_dir / fname
                    crop_tuple = tuple(crop_box) if crop_box else None
                    render_page_png(pdf_path, page_num, out, dpi=dpi, crop=crop_tuple)
                    method = f"rendered at {dpi} dpi" + (f"; cropped {crop_box}" if crop_box else "")
                    src_type = "official_pdf_render"
                else:
                    fname = f"{fname_stem}{page_num:02d}.pdf"
                    out = unit_paths.figures_dir / fname
                    extract_vector_page(pdf_path, page_num, out)
                    method = "lossless single-page vector PDF extraction"
                    src_type = "official_pdf_page"

                rel_fig = to_posix(out.relative_to(unit_paths.notes_dir))
                result.figures.append(
                    {
                        "path": rel_fig,
                        "source_type": src_type,
                        "page": page_num,
                        "source_file": rel_source,
                        "source_url": spec.url,
                        "note_section": section,
                        "method": method,
                        "sha256": sha256_file(out),
                    }
                )
                result.coverage.append({"page": page_num, "note_section": section, "status": "figure"})
            else:
                if page_num in overlay_intermediates:
                    reason = f"Progressive-reveal intermediate of slide {overlay_intermediates[page_num]}"
                    status = "overlay_intermediate"
                else:
                    reason = omitted_reasons.get(str(page_num), "prose or transition slide")
                    status = "prose_or_transition"
                result.coverage.append({"page": page_num, "status": status, "reason": reason})

        return result
