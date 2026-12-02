"""Jupyter Notebook (.ipynb) adapter: extracts markdown, code, output plots, and linked images."""

from __future__ import annotations

import base64
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urljoin, urlparse

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter, discover_paper_refs
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import (
    convert_image_for_latex,
    download_file,
    read_text_utf8,
    sha256_file,
    slugify,
    to_posix,
)


MD_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HTML_IMG_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.I)


class NotebookAdapter(SourceAdapter):
    source_type = "notebook"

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
        filename = Path(parsed.path).name or "lecture.ipynb"
        dest = unit_paths.sources_dir / filename
        if not dest.exists():
            download_file(spec.url, dest)
        return dest

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        orig_parent = Path(spec.local_path).resolve().parent if spec.local_path else None
        nb_path = self.fetch(spec, unit_paths)
        nb = json.loads(read_text_utf8(nb_path))
        result = ExtractionResult()

        rel_source = to_posix(nb_path.relative_to(unit_paths.root)) if nb_path.is_relative_to(unit_paths.root) else to_posix(nb_path)
        result.source_entries.append(
            {
                "path": rel_source,
                "source_url": spec.url,
                "type": "notebook",
                "cells": len(nb.get("cells", [])),
                "license": spec.license,
                "sha256": sha256_file(nb_path),
            }
        )

        unit_paths.figures_dir.mkdir(parents=True, exist_ok=True)
        base_url = spec.url.rsplit("/", 1)[0] + "/" if spec.url else ""
        seen_urls: set[str] = set()

        for cell_idx, cell in enumerate(nb.get("cells", []), start=1):
            ctype = cell.get("cell_type", "")
            raw_src = cell.get("source", "")
            text = "".join(raw_src) if isinstance(raw_src, list) else str(raw_src)
            if text.strip():
                result.text_chunks.append(f"[Cell {cell_idx} ({ctype})]\n{text.strip()}")
                result.discovered_papers.extend(discover_paper_refs(text))

            if ctype == "markdown":
                # Extract markdown & HTML linked images
                img_refs = [m.group(2) for m in MD_IMG_RE.finditer(text)]
                img_refs.extend(m.group(1) for m in HTML_IMG_RE.finditer(text))
                for ref in img_refs:
                    if ref.startswith("data:") or ref in seen_urls:
                        continue
                    seen_urls.add(ref)
                    resolved = ref if ref.startswith(("http://", "https://")) else urljoin(base_url, ref)
                    suffix = Path(urlparse(ref).path).suffix.lower() or ".png"
                    stem = slugify(Path(urlparse(ref).path).stem, max_len=40)
                    raw_out = unit_paths.figures_dir / f"official_nb_c{cell_idx:02d}_{stem}{suffix}"
                    try:
                        local_candidates = [nb_path.parent / ref]
                        if orig_parent is not None:
                            local_candidates.append(orig_parent / ref)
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
                                "source_type": "notebook_markdown_image",
                                "source_file": rel_source,
                                "cell": cell_idx,
                                "source_url": resolved,
                                "note_section": "sec:overview",
                                "method": "extracted image referenced by Jupyter notebook markdown cell",
                                "sha256": sha256_file(out),
                            }
                        )
                        result.coverage.append({"cell": cell_idx, "status": "figure", "path": rel_fig})
                    except Exception as exc:
                        raw_out.unlink(missing_ok=True)
                        result.unresolved_downloads.append({"cell": cell_idx, "url": resolved, "error": str(exc)})

            elif ctype == "code":
                # Extract base64 PNG/JPEG output plots directly from cell outputs
                for out_idx, output in enumerate(cell.get("outputs", []) or [], start=1):
                    data = output.get("data", {}) if isinstance(output, dict) else {}
                    for mime, ext in (("image/png", ".png"), ("image/jpeg", ".jpg")):
                        if mime not in data:
                            continue
                        b64_payload = data[mime]
                        if isinstance(b64_payload, list):
                            b64_payload = "".join(b64_payload)
                        img_bytes = base64.b64decode(b64_payload)
                        out_path = unit_paths.figures_dir / f"official_nb_c{cell_idx:02d}_out{out_idx:02d}{ext}"
                        out_path.write_bytes(img_bytes)
                        rel_fig = to_posix(out_path.relative_to(unit_paths.notes_dir))
                        result.figures.append(
                            {
                                "path": rel_fig,
                                "source_type": "notebook_output_image",
                                "source_file": rel_source,
                                "cell": cell_idx,
                                "output_index": out_idx,
                                "note_section": "sec:overview",
                                "method": f"decoded embedded {mime} output from Jupyter notebook cell",
                                "sha256": sha256_file(out_path),
                            }
                        )
                        result.coverage.append({"cell": cell_idx, "output_index": out_idx, "status": "figure", "path": rel_fig})
                        break

        return result
