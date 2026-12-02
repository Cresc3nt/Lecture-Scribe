"""Assemble notes/notes.tex wrapper from bilingual templates with locked metadata."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

from lecture_scribe.adapters.video import extract_cover_metadata
from lecture_scribe.schema import CourseConfig, UnitConfig, UnitPaths
from lecture_scribe.utils import escape_latex_text, read_json, read_text_utf8, write_text_utf8


def _load_template(template_name: str, course_root: Path) -> str:
    # Allow a course repo to override templates locally in <course_root>/templates/
    local_override = course_root / "templates" / f"{template_name}.tex"
    if local_override.exists():
        return read_text_utf8(local_override)

    pkg_file = resources.files("lecture_scribe").joinpath("templates", "latex", f"{template_name}.tex")
    return pkg_file.read_text(encoding="utf-8")


def _load_video_meta_fallback(paths: UnitPaths) -> dict[str, str]:
    meta_path = paths.media_dir / "metadata.json"
    if not meta_path.exists():
        return {}
    try:
        raw: dict[str, Any] = read_json(meta_path)
        return extract_cover_metadata(raw)
    except Exception:
        return {}


def assemble_unit_wrapper(
    course_root: Path,
    unit_dir: Path,
    *,
    author: str = "Lecture-Scribe",
    cover_policy: str | None = None,
) -> Path:
    """Render notes/notes.tex for a unit using its target_lang template and locked metadata.

    Title page info box strictly includes at most five items (omitting any missing field):
    instructor, video author/channel, publish date (actual lecture date preferred, falling back
    to Bilibili/YouTube video publish date), video duration, and video link.
    """
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)

    target_lang = unit_cfg.target_lang or course_cfg.target_lang
    is_zh = target_lang.startswith("zh")
    template_name = course_cfg.latex_template or ("academic-zh" if is_zh else "academic-en")
    if not is_zh and template_name == "academic-zh":
        template_name = "academic-en"
    elif is_zh and template_name == "academic-en":
        template_name = "academic-zh"

    template = _load_template(template_name, course_root)
    video_src = unit_cfg.video_source()
    video_url = video_src.url if video_src else ""
    video_meta = _load_video_meta_fallback(paths)

    effective_cover_policy = cover_policy or unit_cfg.cover_policy or course_cfg.cover_policy or "auto"
    if effective_cover_policy == "none":
        cover_rel = ""
    else:
        cover_rel = "figures/cover.jpg" if paths.cover_jpg.exists() else ""

    # Publish date rule: actual lecture date (unit_cfg.publish_date) first,
    # falling back to Bilibili / YouTube video publish date if actual lecture date is absent.
    resolved_publish_date = unit_cfg.publish_date or video_meta.get("video_publish_date", "")

    # Video author/channel: unit-level override -> video metadata -> course-level channel (when video exists)
    resolved_channel = unit_cfg.video_channel or video_meta.get("video_channel", "")
    if not resolved_channel and video_url:
        resolved_channel = course_cfg.video_channel

    resolved_duration = unit_cfg.duration or video_meta.get("duration", "")

    subtitle = course_cfg.subtitle or course_cfg.title
    if unit_cfg.id:
        subtitle = f"{subtitle} --- Unit {unit_cfg.id}"

    has_any_cover_meta = any(
        [
            unit_cfg.instructor,
            resolved_channel,
            resolved_publish_date,
            resolved_duration,
            video_url,
        ]
    )

    replacements = {
        "@@FONTSET@@": course_cfg.latex_fontset or "fandol",
        "@@NOTETITLE@@": escape_latex_text(unit_cfg.title),
        "@@NOTESUBTITLE@@": escape_latex_text(subtitle),
        "@@NOTEAUTHORS@@": escape_latex_text(author),
        "@@NOTEINSTRUCTOR@@": escape_latex_text(unit_cfg.instructor),
        "@@NOTEDATE@@": escape_latex_text(resolved_publish_date),
        "@@VIDEOCHANNEL@@": escape_latex_text(resolved_channel),
        "@@VIDEOPUBLISHDATE@@": escape_latex_text(resolved_publish_date),
        "@@VIDEODURATION@@": escape_latex_text(resolved_duration),
        "@@VIDEOURL@@": video_url,
        "@@VIDEOLINKLABEL@@": escape_latex_text(f"{course_cfg.title} ({unit_cfg.id})"),
        "@@VIDEOCOVERPATH@@": cover_rel,
        "@@SHOWCOVERMETA@@": "1" if has_any_cover_meta else "",
    }

    rendered = template
    for placeholder, val in replacements.items():
        rendered = rendered.replace(placeholder, val)

    return write_text_utf8(paths.notes_tex, rendered)
