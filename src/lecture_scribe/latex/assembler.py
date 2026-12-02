"""Assemble notes/notes.tex wrapper from bilingual templates with locked metadata."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from lecture_scribe.schema import CourseConfig, UnitConfig, UnitPaths
from lecture_scribe.utils import read_text_utf8, write_text_utf8


def _load_template(template_name: str, course_root: Path) -> str:
    # Allow a course repo to override templates locally in <course_root>/templates/
    local_override = course_root / "templates" / f"{template_name}.tex"
    if local_override.exists():
        return read_text_utf8(local_override)

    pkg_file = resources.files("lecture_scribe").joinpath("templates", "latex", f"{template_name}.tex")
    return pkg_file.read_text(encoding="utf-8")


def assemble_unit_wrapper(course_root: Path, unit_dir: Path, *, author: str = "Lecture-Scribe") -> Path:
    """Render notes/notes.tex for a unit using its target_lang template and locked metadata."""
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
    cover_rel = "figures/cover.jpg" if paths.cover_jpg.exists() else ""

    subtitle = course_cfg.subtitle or course_cfg.title
    if unit_cfg.id:
        subtitle = f"{subtitle} --- Unit {unit_cfg.id}"

    replacements = {
        "@@FONTSET@@": course_cfg.latex_fontset or "fandol",
        "@@NOTETITLE@@": unit_cfg.title,
        "@@NOTESUBTITLE@@": subtitle,
        "@@NOTEAUTHORS@@": author,
        "@@NOTEINSTRUCTOR@@": unit_cfg.instructor,
        "@@NOTEDATE@@": unit_cfg.publish_date,
        "@@COURSEURL@@": course_cfg.course_url,
        "@@VIDEOCHANNEL@@": course_cfg.video_channel if video_url else "",
        "@@VIDEOPUBLISHDATE@@": unit_cfg.publish_date if video_url else "",
        "@@VIDEODURATION@@": unit_cfg.duration if video_url else "",
        "@@VIDEOURL@@": video_url,
        "@@VIDEOLINKLABEL@@": f"{course_cfg.title} ({unit_cfg.id})",
        "@@VIDEOCOVERPATH@@": cover_rel,
    }

    rendered = template
    for placeholder, val in replacements.items():
        rendered = rendered.replace(placeholder, val)

    return write_text_utf8(paths.notes_tex, rendered)
