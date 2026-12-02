"""Course repository initialization, rolling incremental unit creation, and PDF syncing."""

from __future__ import annotations

import shutil
from pathlib import Path

from lecture_scribe.schema import CourseConfig, SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.utils import slugify, write_json, write_text_utf8


COURSE_GITIGNORE_BASE = """# Media binaries & Whisper caches (always excluded from Git)
units/*/media/*.mp4
units/*/media/*.mkv
units/*/media/*.webm
units/*/media/*.wav
units/*/media/*.mp3
units/*/media/*.m4a
units/*/media/*.llm_cache/
units/*/media/cover.*

# Isolated LaTeX build intermediates & Critic review renders
units/*/audit/build/

# Python & OS clutter
__pycache__/
*.py[cod]
.DS_Store
Thumbs.db
"""

COURSE_GITIGNORE_REBUILD_ONLY = """
# rebuild_only copyright policy: keep original third-party slides/assets out of Git
# Readers reproduce official figures locally with: lscribe rebuild && lscribe build
units/*/sources/*.pdf
units/*/sources/*.pptx
units/*/sources/readings/*.pdf
units/*/notes/figures/official_*
"""

STARTER_CONTENT_ZH = r"""% ============================================================
\section{核心主题与背景}\label{sec:overview}
% ============================================================

在此撰写本讲正文。遵循《Lecture-Scribe》写作规范：直接陈述核心机制、推导与实验条件，将公式符号解释紧跟独立公式之后，避免框内插图与连续堆图。

\subsection{本章小结}

概括本章的核心结论与工程启示。

% ============================================================
\section{总结与延伸}\label{sec:summary}
% ============================================================

汇总本讲核心论点、局限性、开放问题及与课程前后内容的联系。
"""

STARTER_CONTENT_EN = r"""% ============================================================
\section{Core Concepts and Motivation}\label{sec:overview}
% ============================================================

Write the lecture body here following the Lecture-Scribe guidelines: develop mechanisms,
assumptions, derivations, and empirical results directly, define symbols immediately after
display equations, and avoid figures inside boxes or consecutive figure dumps.

\subsection{Section Summary}

Summarize the key mechanisms and takeaways of this section.

% ============================================================
\section{Synthesis and Extensions}\label{sec:summary}
% ============================================================

Distill core claims, limitations, open questions, and connections to the broader course.
"""


def find_course_root(start: Path | None = None) -> Path:
    """Walk upward from start (or cwd) to locate course.yaml."""
    cur = (start or Path.cwd()).resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / "course.yaml").exists():
            return candidate
    raise FileNotFoundError(f"No course.yaml found in {cur} or its parent directories")


def init_course_repo(
    target_dir: Path,
    *,
    course_id: str,
    title: str,
    subtitle: str = "",
    course_url: str = "",
    video_channel: str = "",
    source_lang: str = "en",
    target_lang: str = "zh",
    license_policy: str = "self_contained",
    cover_policy: str = "auto",
    instructors: list[str] | None = None,
) -> Path:
    """Initialize a clean Lecture-Scribe course repository."""
    root = target_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / "units").mkdir(exist_ok=True)

    cfg = CourseConfig(
        id=slugify(course_id),
        title=title,
        subtitle=subtitle,
        course_url=course_url,
        video_channel=video_channel,
        source_lang=source_lang,
        target_lang=target_lang,
        license_policy=license_policy,
        cover_policy=cover_policy,
        instructors=instructors or [],
    )
    cfg.save(root / "course.yaml")

    glossary_path = root / "glossary.json"
    if not glossary_path.exists():
        write_json(
            glossary_path,
            {
                "_comment": "Course-wide terminology correction glossary (wrong -> right). Add observed ASR mistakes as lectures progress.",
            },
        )

    gitignore_content = COURSE_GITIGNORE_BASE
    if license_policy == "rebuild_only":
        gitignore_content += COURSE_GITIGNORE_REBUILD_ONLY
    write_text_utf8(root / ".gitignore", gitignore_content)

    readme_path = root / "README.md"
    if not readme_path.exists():
        readme = (
            f"# {title}\n\n"
            f"Lecture scribe notes powered by `Lecture-Scribe` (`lscribe`).\n\n"
            f"- Source language: `{source_lang}`\n"
            f"- Target note language: `{target_lang}`\n"
            f"- License policy: `{license_policy}`\n"
        )
        if course_url:
            readme += f"- Official course website: {course_url}\n"
        write_text_utf8(readme_path, readme)

    return root


def add_unit(
    course_root: Path,
    *,
    unit_id: str,
    title: str,
    slug: str = "",
    instructor: str = "",
    video_channel: str = "",
    publish_date: str = "",
    duration: str = "",
    cover_policy: str = "",
    tags: list[str] | None = None,
    sources: list[SourceSpec] | None = None,
) -> UnitPaths:
    """Incrementally add a new lecture unit to an ongoing course repository."""
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    norm_id = unit_id.zfill(2) if unit_id.isdigit() else unit_id
    norm_slug = slugify(slug or title, max_len=40)
    folder_name = f"{norm_id}_{norm_slug}"
    unit_root = course_root / "units" / folder_name

    resolved_instructor = instructor or (course_cfg.instructors[0] if course_cfg.instructors else "")
    unit_cfg = UnitConfig(
        id=norm_id,
        slug=norm_slug,
        title=title,
        instructor=resolved_instructor,
        video_channel=video_channel,
        publish_date=publish_date,
        duration=duration,
        cover_policy=cover_policy,
        source_lang=course_cfg.source_lang,
        target_lang=course_cfg.target_lang,
        tags=tags or [],
        sources=sources or [],
    )

    paths = UnitPaths(unit_root)
    paths.ensure_structure(include_media=unit_cfg.has_video)
    unit_cfg.save(paths.unit_yaml)

    if not paths.content_tex.exists():
        starter = STARTER_CONTENT_ZH if course_cfg.target_lang == "zh" else STARTER_CONTENT_EN
        write_text_utf8(paths.content_tex, starter)

    if not paths.figures_manifest.exists():
        write_json(
            paths.figures_manifest,
            {
                "unit": norm_id,
                "course": course_cfg.title,
                "path_base": "notes_directory",
                "figures": [],
                "source_coverage": [],
                "unresolved_downloads": [],
            },
        )

    if not paths.sources_manifest.exists():
        write_json(
            paths.sources_manifest,
            {
                "unit": norm_id,
                "course": course_cfg.title,
                "instructor": resolved_instructor,
                "official_materials_available": any(s.type != "video" for s in unit_cfg.sources),
                "materials": [],
            },
        )

    # Register in course.yaml without disturbing existing entries
    existing = {u.get("id"): u for u in course_cfg.units}
    entry = {"id": norm_id, "directory": f"units/{folder_name}", "title": title}
    if norm_id in existing:
        existing[norm_id].update(entry)
    else:
        course_cfg.units.append(entry)
    course_cfg.save(course_root / "course.yaml")
    return paths


def resolve_unit_dir(course_root: Path, unit_ref: str) -> Path:
    """Resolve a unit reference by ID ('1' / '01'), directory name, or explicit path."""
    direct = Path(unit_ref)
    if direct.exists() and (direct / "unit.yaml").exists():
        return direct.resolve()

    rel = course_root / unit_ref
    if rel.exists() and (rel / "unit.yaml").exists():
        return rel.resolve()

    units_root = course_root / "units"
    norm = unit_ref.zfill(2) if unit_ref.isdigit() else unit_ref
    if units_root.exists():
        for child in sorted(units_root.iterdir()):
            if not child.is_dir() or not (child / "unit.yaml").exists():
                continue
            if child.name == unit_ref or child.name.startswith(f"{norm}_") or child.name == norm:
                return child.resolve()

    raise FileNotFoundError(f"Could not find unit {unit_ref!r} under {course_root}")


def list_unit_dirs(course_root: Path) -> list[Path]:
    """Return all unit directories under course_root/units sorted by name."""
    units_root = course_root / "units"
    if not units_root.exists():
        return []
    return sorted(p.resolve() for p in units_root.iterdir() if p.is_dir() and (p / "unit.yaml").exists())


def sync_pdfs(course_root: Path, output_dir: Path | None = None) -> list[Path]:
    """Collect compiled unit notes.pdf files into a rolling course-root pdfs/ folder."""
    dest_dir = (output_dir or (course_root / "pdfs")).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    synced: list[Path] = []
    for unit_dir in list_unit_dirs(course_root):
        paths = UnitPaths(unit_dir)
        if paths.pdf.exists():
            target = dest_dir / f"{unit_dir.name}.pdf"
            shutil.copy2(paths.pdf, target)
            synced.append(target)
    return synced
