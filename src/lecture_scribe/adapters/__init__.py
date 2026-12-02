"""Multimodal source adapter registry and unit-level extraction orchestrator."""

from __future__ import annotations

from pathlib import Path

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.adapters.code_repo import CodeRepoAdapter
from lecture_scribe.adapters.executable_py import ExecutablePyAdapter
from lecture_scribe.adapters.notebook import NotebookAdapter
from lecture_scribe.adapters.paper import PaperAdapter
from lecture_scribe.adapters.pdf_slide import PdfSlideAdapter
from lecture_scribe.adapters.video import VideoAdapter, ensure_video_metadata_and_cover
from lecture_scribe.adapters.web_doc import WebDocAdapter
from lecture_scribe.pdf_backend import render_page_png
from lecture_scribe.schema import CourseConfig, SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.utils import (
    convert_image_for_latex,
    read_json,
    sha256_file,
    slugify,
    to_posix,
    write_json,
    write_text_utf8,
)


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


def render_slide_first_page_cover(pdf_path: Path, unit_paths: UnitPaths, *, dpi: int = 200) -> Path | None:
    """Render page 1 of a PDF slide deck into notes/figures/cover.jpg as a fallback cover."""
    if not pdf_path.exists():
        return None
    tmp_png = unit_paths.audit_dir / "build" / "_slide_cover_p01.png"
    tmp_png.parent.mkdir(parents=True, exist_ok=True)
    try:
        render_page_png(pdf_path, 1, tmp_png, dpi=dpi)
        return convert_image_for_latex(tmp_png, unit_paths.cover_jpg, target_format="JPEG")
    except Exception:
        return None
    finally:
        tmp_png.unlink(missing_ok=True)


def extract_unit_sources(
    course_root: Path,
    unit_dir: Path,
    *,
    include_video: bool = False,
    cover_policy: str | None = None,
) -> ExtractionResult:
    """Run configured source adapters, sync video cover/metadata, and update manifests cleanly.

    Cover policy resolution (effective = CLI override -> unit.yaml -> course.yaml -> "auto"):
    - "auto": for video courses (YouTube / Bilibili), strictly prefer the official video cover
      thumbnail (never silently substitute slide page 1). For video-less courses, omit the cover
      image by default rather than blindly turning a paper/seminar PPT title slide into the
      lecture cover (only keep a manually placed cover.jpg if present).
    - "video": only use video cover thumbnail (never use slides).
    - "slide": explicitly opt in to rendering page 1 of official PDF slides as cover.jpg after
      evaluating that it genuinely fits as the lecture cover.
    - "none": do not generate or register a title-page cover image.
    """
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)
    paths.ensure_structure(include_media=unit_cfg.has_video)

    effective_cover_policy = cover_policy or unit_cfg.cover_policy or course_cfg.cover_policy or "auto"

    # Preserve existing display_width customizations and detect stale non-video covers
    previous_widths: dict[str, str] = {}
    previous_cover_type = ""
    if paths.figures_manifest.exists():
        prev = read_json(paths.figures_manifest)
        for item in prev.get("figures", []):
            if "display_width" in item:
                previous_widths[item["path"]] = item["display_width"]
            if item.get("usage") == "title_page" or item.get("path") == "figures/cover.jpg":
                previous_cover_type = str(item.get("source_type", ""))

    # Prevent filename collisions when a single unit attaches multiple PDF slide decks
    pdf_slide_specs = [s for s in unit_cfg.sources if s.type == "pdf_slide"]
    multi_pdf_slides = len(pdf_slide_specs) > 1
    used_prefixes: set[str] = set()

    combined = ExtractionResult()
    video_cover_fetched = False
    for spec in unit_cfg.sources:
        if spec.type == "video":
            cookies = str(spec.options.get("cookies_from_browser", ""))
            want_video_cover = effective_cover_policy in ("auto", "video")
            force_video_cover = want_video_cover and previous_cover_type == "slide_title_cover"
            if include_video:
                # Full video adapter (includes optional download_video / manual_frames)
                adapter = get_adapter("video")
                part = adapter.extract(spec, paths)
                combined.merge(part)
                # Ensure metadata synced into unit.yaml without overwriting actual lecture date
                _, cover_path = ensure_video_metadata_and_cover(
                    unit_cfg,
                    paths,
                    spec,
                    fetch_cover=want_video_cover,
                    force_cover=force_video_cover,
                    cookies_from_browser=cookies,
                )
                video_cover_fetched = bool(cover_path and cover_path.exists())
            else:
                # Lightweight default: ALWAYS fetch video metadata & thumbnail cover without downloading MP4
                _, cover_path = ensure_video_metadata_and_cover(
                    unit_cfg,
                    paths,
                    spec,
                    fetch_cover=want_video_cover,
                    force_cover=force_video_cover,
                    cookies_from_browser=cookies,
                )
                if want_video_cover and cover_path and cover_path.exists():
                    video_cover_fetched = True
                    combined.figures.append(
                        {
                            "path": "figures/cover.jpg",
                            "source_type": "video_thumbnail",
                            "source_url": spec.url,
                            "usage": "title_page",
                            "sha256": sha256_file(cover_path),
                        }
                    )
                elif want_video_cover and spec.url and not paths.cover_jpg.exists():
                    combined.unresolved_downloads.append(
                        {
                            "type": "video_thumbnail",
                            "url": spec.url,
                            "reason": "Video cover thumbnail could not be fetched; retry with network access instead of substituting slide page 1.",
                        }
                    )
            continue

        run_spec = spec
        if spec.type == "pdf_slide" and multi_pdf_slides and not spec.options.get("figure_prefix"):
            raw_name = Path(spec.local_path).stem if spec.local_path else (Path(spec.url).stem or spec.title or "deck")
            base_prefix = slugify(raw_name, max_len=20)
            prefix = base_prefix
            suffix = 2
            while prefix in used_prefixes:
                prefix = f"{base_prefix}_{suffix}"
                suffix += 1
            used_prefixes.add(prefix)
            run_spec = SourceSpec(
                type=spec.type,
                url=spec.url,
                local_path=spec.local_path,
                license=spec.license,
                title=spec.title,
                options={**spec.options, "figure_prefix": prefix},
            )

        adapter = get_adapter(run_spec.type)
        part = adapter.extract(run_spec, paths)
        combined.merge(part)

    # Cover resolution:
    # - "none": never register a title-page cover image.
    # - "slide": explicitly render slide page 1 as cover.jpg.
    # - "auto" / "video": video courses use video thumbnail only; video-less courses omit cover
    #   by default unless a curated cover.jpg was manually placed.
    if effective_cover_policy == "none":
        combined.figures = [f for f in combined.figures if f.get("usage") != "title_page"]
    else:
        if effective_cover_policy == "slide":
            slide_entry = next((s for s in combined.source_entries if s.get("type") == "pdf_slide"), None)
            if slide_entry:
                slide_rel = Path(slide_entry["path"])
                slide_pdf = slide_rel if slide_rel.is_absolute() else (paths.root / slide_rel)
                rendered = render_slide_first_page_cover(slide_pdf, paths)
                if rendered and rendered.exists():
                    combined.figures = [f for f in combined.figures if f.get("usage") != "title_page"]
                    combined.figures.append(
                        {
                            "path": "figures/cover.jpg",
                            "source_type": "slide_title_cover",
                            "source_pdf": to_posix(slide_rel),
                            "usage": "title_page",
                            "sha256": sha256_file(rendered),
                        }
                    )

        # Include manually placed cover.jpg (or video cover already on disk) if not yet registered
        if (
            paths.cover_jpg.exists()
            and not video_cover_fetched
            and not any(f.get("usage") == "title_page" for f in combined.figures)
        ):
            combined.figures.append(
                {
                    "path": "figures/cover.jpg",
                    "source_type": "video_thumbnail" if unit_cfg.has_video else "title_cover",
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
