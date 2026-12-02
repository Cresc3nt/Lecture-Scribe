"""Multimodal source adapter registry and unit-level extraction orchestrator."""

from __future__ import annotations

from pathlib import Path

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.adapters.code_repo import CodeRepoAdapter
from lecture_scribe.adapters.executable_py import ExecutablePyAdapter
from lecture_scribe.adapters.notebook import NotebookAdapter
from lecture_scribe.adapters.paper import PaperAdapter
from lecture_scribe.adapters.pdf_slide import PdfSlideAdapter
from lecture_scribe.adapters.video import VideoAdapter
from lecture_scribe.adapters.web_doc import WebDocAdapter
from lecture_scribe.schema import CourseConfig, UnitConfig, UnitPaths
from lecture_scribe.utils import read_json, sha256_file, write_json, write_text_utf8


ADAPTERS: dict[str, SourceAdapter] = {
    "pdf_slide": PdfSlideAdapter(),
    "executable_py": ExecutablePyAdapter(),
    "notebook": NotebookAdapter(),
    "web_doc": WebDocAdapter(),
    "code_repo": CodeRepoAdapter(),
    "paper": PaperAdapter(),
    "video": VideoAdapter(),
}


def get_adapter(source_type: str) -> SourceAdapter:
    if source_type not in ADAPTERS:
        raise ValueError(f"Unknown source adapter: {source_type!r}")
    return ADAPTERS[source_type]


def extract_unit_sources(
    course_root: Path,
    unit_dir: Path,
    *,
    include_video: bool = False,
) -> ExtractionResult:
    """Run all configured source adapters for a unit and update manifests cleanly."""
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)
    paths.ensure_structure(include_media=unit_cfg.has_video)

    # Preserve existing display_width customizations from previous figures/manifest.json
    previous_widths: dict[str, str] = {}
    if paths.figures_manifest.exists():
        prev = read_json(paths.figures_manifest)
        previous_widths = {
            item["path"]: item["display_width"]
            for item in prev.get("figures", [])
            if "display_width" in item
        }

    combined = ExtractionResult()
    for spec in unit_cfg.sources:
        if spec.type == "video" and not include_video:
            continue
        adapter = get_adapter(spec.type)
        part = adapter.extract(spec, paths)
        combined.merge(part)

    # Include cover.jpg if already present and not yet added
    if paths.cover_jpg.exists() and not any(f.get("usage") == "title_page" for f in combined.figures):
        combined.figures.append(
            {
                "path": "figures/cover.jpg",
                "source_type": "title_cover",
                "usage": "title_page",
                "sha256": sha256_file(paths.cover_jpg),
            }
        )

    for fig in combined.figures:
        if fig["path"] in previous_widths and "display_width" not in fig:
            fig["display_width"] = previous_widths[fig["path"]]

    write_json(
        paths.sources_manifest,
        {
            "unit": unit_cfg.id,
            "course": course_cfg.title,
            "instructor": unit_cfg.instructor,
            "instructor_evidence": unit_cfg.instructor_evidence,
            "license_policy": course_cfg.license_policy,
            "official_materials_available": any(s.type != "video" for s in unit_cfg.sources),
            "materials": combined.source_entries,
            "discovered_papers": combined.discovered_papers,
        },
    )

    write_json(
        paths.figures_manifest,
        {
            "unit": unit_cfg.id,
            "course": course_cfg.title,
            "path_base": "notes_directory",
            "figures": combined.figures,
            "source_coverage": combined.coverage,
            "unresolved_downloads": combined.unresolved_downloads,
        },
    )

    if combined.text_chunks:
        write_text_utf8(paths.audit_dir / "extracted_sources.txt", "\n\n".join(combined.text_chunks) + "\n")

    if combined.discovered_papers:
        paths.readings_dir.mkdir(parents=True, exist_ok=True)
        write_json(paths.readings_dir / "discovered_papers.json", combined.discovered_papers)

    return combined
