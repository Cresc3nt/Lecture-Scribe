"""Executable Python lecture script adapter (generalized from Stanford CS336 lecture_XX.py)."""

from __future__ import annotations

import ast
import shutil
from pathlib import Path
from urllib.parse import urlparse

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


SUPPORTED_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".avif"}


class ExecutablePyAdapter(SourceAdapter):
    source_type = "executable_py"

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
        filename = Path(parsed.path).name or "lecture.py"
        dest = unit_paths.sources_dir / filename
        if not dest.exists():
            download_file(spec.url, dest)
        return dest

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        orig_parent = Path(spec.local_path).resolve().parent if spec.local_path else None
        py_path = self.fetch(spec, unit_paths)
        code = read_text_utf8(py_path)
        tree = ast.parse(code)
        result = ExtractionResult()

        rel_source = to_posix(py_path.relative_to(unit_paths.root)) if py_path.is_relative_to(unit_paths.root) else to_posix(py_path)
        result.source_entries.append(
            {
                "path": rel_source,
                "source_url": spec.url,
                "type": "executable_py",
                "license": spec.license,
                "sha256": sha256_file(py_path),
            }
        )

        # Extract text & paper links from string literals across the lecture script
        string_literals = [
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value.strip()) > 3
        ]
        joined_text = "\n".join(string_literals)
        result.text_chunks.append(joined_text)
        result.discovered_papers.extend(discover_paper_refs(joined_text))

        image_calls = set(spec.options.get("image_call_names", ["image"]))
        function_sections: dict[str, str] = dict(spec.options.get("function_sections", {}) or {})
        exclude_images: dict[str, str] = dict(spec.options.get("exclude_images", {}) or {})
        asset_overrides: dict[str, str] = dict(spec.options.get("asset_overrides", {}) or {})
        asset_base_url: str = str(spec.options.get("asset_base_url", ""))
        if not asset_base_url and spec.url:
            asset_base_url = spec.url.rsplit("/", 1)[0] + "/"

        seen: set[str] = set()
        unit_paths.figures_dir.mkdir(parents=True, exist_ok=True)
        functions = [n for n in tree.body if isinstance(n, ast.FunctionDef)]

        for fn in functions:
            section = function_sections.get(fn.name, "sec:overview")
            for node in sorted(ast.walk(fn), key=lambda n: getattr(n, "lineno", 0)):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in image_calls
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    continue
                asset_val = node.args[0].value
                if asset_val in seen:
                    result.coverage.append(
                        {"line": node.lineno, "function": fn.name, "source_asset": asset_val,
                         "status": "duplicate", "note_section": section}
                    )
                    continue
                seen.add(asset_val)
                if asset_val in exclude_images:
                    result.coverage.append(
                        {"line": node.lineno, "function": fn.name, "source_asset": asset_val,
                         "status": "omitted", "reason": exclude_images[asset_val], "note_section": section}
                    )
                    continue

                resolved_url = asset_overrides.get(asset_val) or (
                    asset_val if asset_val.startswith(("http://", "https://")) else asset_base_url + asset_val
                )
                suffix = Path(urlparse(asset_val).path).suffix.lower()
                if suffix not in SUPPORTED_IMG_EXTS:
                    suffix = ".jpg"
                stem = slugify(Path(urlparse(asset_val).path).stem, max_len=50)
                if stem == "item":
                    stem = f"figure_{node.lineno}"
                raw_path = unit_paths.figures_dir / f"official_{stem}{suffix}"

                try:
                    # Support local relative image paths beside either fetched or original local lecture.py
                    local_candidates = [py_path.parent / asset_val]
                    if orig_parent is not None:
                        local_candidates.append(orig_parent / asset_val)
                    local_hit = next((c for c in local_candidates if c.exists() and c.is_file()), None)
                    if not raw_path.exists():
                        if local_hit is not None:
                            shutil.copy2(local_hit, raw_path)
                        else:
                            download_file(resolved_url, raw_path)

                    if suffix in (".webp", ".gif", ".avif"):
                        final_path = convert_image_for_latex(raw_path, raw_path.with_suffix(".png"), target_format="PNG")
                        raw_path.unlink(missing_ok=True)
                        method = "official lecture asset; lossless PNG conversion via Pillow"
                    else:
                        final_path = raw_path
                        method = "official lecture asset linked by executable Python source"

                    rel_fig = to_posix(final_path.relative_to(unit_paths.notes_dir))
                    result.figures.append(
                        {
                            "path": rel_fig,
                            "source_type": "official_lecture_asset",
                            "source_file": rel_source,
                            "line": node.lineno,
                            "function": fn.name,
                            "source_asset": asset_val,
                            "source_url": resolved_url,
                            "note_section": section,
                            "method": method,
                            "sha256": sha256_file(final_path),
                        }
                    )
                    result.coverage.append(
                        {"line": node.lineno, "function": fn.name, "source_asset": asset_val,
                         "status": "figure", "note_section": section, "path": rel_fig}
                    )
                except Exception as exc:
                    raw_path.unlink(missing_ok=True)
                    result.unresolved_downloads.append(
                        {"url": resolved_url, "line": node.lineno, "asset": asset_val, "error": str(exc)}
                    )

        return result
