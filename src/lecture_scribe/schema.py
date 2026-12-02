"""Data schemas and YAML/JSON serialization for Lecture-Scribe courses and units."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from lecture_scribe.utils import read_text_utf8, write_text_utf8


import re

LANG_CODE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
SPECIAL_SOURCE_LANGS = {"auto", "mixed"}
VALID_LICENSE_POLICIES = {"self_contained", "rebuild_only"}
VALID_COVER_POLICIES = {"auto", "video", "slide", "none"}
VALID_SOURCE_TYPES = {
    "pdf_slide",
    "executable_py",
    "notebook",
    "web_doc",
    "code_repo",
    "paper",
    "video",
}


def _is_valid_lang(code: str, *, allow_special: bool = False) -> bool:
    c = code.strip()
    if allow_special and c in SPECIAL_SOURCE_LANGS:
        return True
    return bool(LANG_CODE_RE.match(c))


@dataclass
class SourceSpec:
    type: str
    url: str = ""
    local_path: str = ""
    license: str = ""
    title: str = ""
    options: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.type not in VALID_SOURCE_TYPES:
            raise ValueError(f"Unsupported source type: {self.type!r}. Valid: {sorted(VALID_SOURCE_TYPES)}")
        if not self.url and not self.local_path and not self.options.get("arxiv_id") and not self.options.get("doi"):
            raise ValueError(f"Source of type {self.type!r} must specify url, local_path, arxiv_id, or doi")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type}
        if self.title:
            out["title"] = self.title
        if self.url:
            out["url"] = self.url
        if self.local_path:
            out["local_path"] = self.local_path
        if self.license:
            out["license"] = self.license
        if self.options:
            out["options"] = self.options
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SourceSpec:
        spec = cls(
            type=str(data["type"]),
            url=str(data.get("url", "")),
            local_path=str(data.get("local_path", "")),
            license=str(data.get("license", "")),
            title=str(data.get("title", "")),
            options=dict(data.get("options", {}) or {}),
        )
        spec.validate()
        return spec


@dataclass
class CourseConfig:
    id: str
    title: str
    subtitle: str = ""
    course_url: str = ""
    video_channel: str = ""
    source_lang: str = "en"
    target_lang: str = "zh"
    license_policy: str = "self_contained"
    cover_policy: str = "auto"
    latex_template: str = ""
    latex_fontset: str = "fandol"
    instructors: list[str] = field(default_factory=list)
    quality_overrides: dict[str, Any] = field(default_factory=dict)
    units: list[dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.latex_template:
            self.latex_template = "academic-zh" if self.target_lang.startswith("zh") else "academic-en"

    def validate(self) -> None:
        if not _is_valid_lang(self.source_lang, allow_special=True):
            raise ValueError(f"Invalid source_lang: {self.source_lang!r} (use ISO code like en/zh/ja/de or auto/mixed)")
        if not _is_valid_lang(self.target_lang, allow_special=False):
            raise ValueError(f"Invalid target_lang: {self.target_lang!r} (use ISO code like zh/en/ja/de)")
        if self.license_policy not in VALID_LICENSE_POLICIES:
            raise ValueError(f"Invalid license_policy: {self.license_policy!r}")
        if self.cover_policy not in VALID_COVER_POLICIES:
            raise ValueError(f"Invalid cover_policy: {self.cover_policy!r}. Valid: {sorted(VALID_COVER_POLICIES)}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "course": {
                "id": self.id,
                "title": self.title,
                "subtitle": self.subtitle,
                "course_url": self.course_url,
                "video_channel": self.video_channel,
                "source_lang": self.source_lang,
                "target_lang": self.target_lang,
                "license_policy": self.license_policy,
                "instructors": self.instructors,
            },
            "defaults": {
                "cover_policy": self.cover_policy,
                "latex_template": self.latex_template,
                "latex_fontset": self.latex_fontset,
                "quality_overrides": self.quality_overrides,
            },
            "units": self.units,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CourseConfig:
        c = data.get("course", data)
        d = data.get("defaults", {})
        cfg = cls(
            id=str(c["id"]),
            title=str(c["title"]),
            subtitle=str(c.get("subtitle", "")),
            course_url=str(c.get("course_url", "")),
            video_channel=str(c.get("video_channel", "")),
            source_lang=str(c.get("source_lang", "en")),
            target_lang=str(c.get("target_lang", "zh")),
            license_policy=str(c.get("license_policy", "self_contained")),
            cover_policy=str(d.get("cover_policy", "auto") or "auto"),
            latex_template=str(d.get("latex_template", "")),
            latex_fontset=str(d.get("latex_fontset", "fandol")),
            instructors=list(c.get("instructors", []) or []),
            quality_overrides=dict(d.get("quality_overrides", {}) or {}),
            units=list(data.get("units", []) or []),
        )
        cfg.validate()
        return cfg

    def save(self, path: Path) -> Path:
        self.validate()
        text = yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True, width=100)
        return write_text_utf8(path, text)

    @classmethod
    def load(cls, path: Path) -> CourseConfig:
        data = yaml.safe_load(read_text_utf8(path)) or {}
        return cls.from_dict(data)


@dataclass
class UnitConfig:
    id: str
    slug: str
    title: str
    instructor: str = ""
    instructor_evidence: str = ""
    video_channel: str = ""
    publish_date: str = ""
    duration: str = ""
    cover_policy: str = ""
    source_lang: str = ""
    target_lang: str = ""
    tags: list[str] = field(default_factory=list)
    required_sections: list[str] = field(default_factory=list)
    sources: list[SourceSpec] = field(default_factory=list)
    quality_overrides: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.cover_policy and self.cover_policy not in VALID_COVER_POLICIES:
            raise ValueError(f"Invalid cover_policy: {self.cover_policy!r}. Valid: {sorted(VALID_COVER_POLICIES)}")

    @property
    def has_video(self) -> bool:
        return any(s.type == "video" for s in self.sources)

    @property
    def modalities(self) -> list[str]:
        return list(dict.fromkeys(s.type for s in self.sources))

    def video_source(self) -> SourceSpec | None:
        return next((s for s in self.sources if s.type == "video"), None)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema_version": 1,
            "id": self.id,
            "slug": self.slug,
            "title": self.title,
            "instructor": self.instructor,
            "instructor_evidence": self.instructor_evidence,
            "video_channel": self.video_channel,
            "publish_date": self.publish_date,
            "duration": self.duration,
            "source_lang": self.source_lang,
            "target_lang": self.target_lang,
            "tags": self.tags,
            "required_sections": self.required_sections,
            "sources": [s.to_dict() for s in self.sources],
            "quality_overrides": self.quality_overrides,
        }
        if self.cover_policy:
            out["cover_policy"] = self.cover_policy
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UnitConfig:
        sources = [SourceSpec.from_dict(item) for item in (data.get("sources", []) or [])]
        cfg = cls(
            id=str(data["id"]),
            slug=str(data["slug"]),
            title=str(data["title"]),
            instructor=str(data.get("instructor", "")),
            instructor_evidence=str(data.get("instructor_evidence", "")),
            video_channel=str(data.get("video_channel", "")),
            publish_date=str(data.get("publish_date", "")),
            duration=str(data.get("duration", "")),
            cover_policy=str(data.get("cover_policy", "")),
            source_lang=str(data.get("source_lang", "")),
            target_lang=str(data.get("target_lang", "")),
            tags=list(data.get("tags", []) or []),
            required_sections=list(data.get("required_sections", []) or []),
            sources=sources,
            quality_overrides=dict(data.get("quality_overrides", {}) or {}),
        )
        cfg.validate()
        return cfg

    def save(self, path: Path) -> Path:
        self.validate()
        text = yaml.safe_dump(self.to_dict(), sort_keys=False, allow_unicode=True, width=100)
        return write_text_utf8(path, text)

    @classmethod
    def load(cls, path: Path) -> UnitConfig:
        data = yaml.safe_load(read_text_utf8(path)) or {}
        return cls.from_dict(data)


@dataclass(frozen=True)
class UnitPaths:
    """Four-layer isolated unit layout with final notes.pdf at unit root."""

    root: Path

    @property
    def unit_yaml(self) -> Path:
        return self.root / "unit.yaml"

    @property
    def pdf(self) -> Path:
        """Final readable PDF placed right at unit root."""
        return self.root / "notes.pdf"

    # Layer 1: Pure notes authoring layer
    @property
    def notes_dir(self) -> Path:
        return self.root / "notes"

    @property
    def notes_tex(self) -> Path:
        return self.notes_dir / "notes.tex"

    @property
    def content_tex(self) -> Path:
        return self.notes_dir / "content.tex"

    @property
    def figures_dir(self) -> Path:
        return self.notes_dir / "figures"

    @property
    def figures_manifest(self) -> Path:
        return self.figures_dir / "manifest.json"

    @property
    def cover_jpg(self) -> Path:
        return self.figures_dir / "cover.jpg"

    # Layer 2: Official course sources & core readings
    @property
    def sources_dir(self) -> Path:
        return self.root / "sources"

    @property
    def readings_dir(self) -> Path:
        return self.sources_dir / "readings"

    @property
    def sources_manifest(self) -> Path:
        return self.sources_dir / "manifest.json"

    # Layer 3: Media & transcription layer (omitted for video-less units)
    @property
    def media_dir(self) -> Path:
        return self.root / "media"

    @property
    def video_mp4(self) -> Path:
        return self.media_dir / "video.mp4"

    @property
    def audio_wav(self) -> Path:
        return self.media_dir / "audio.wav"

    @property
    def raw_srt(self) -> Path:
        return self.media_dir / "subs.raw.srt"

    @property
    def corrected_srt(self) -> Path:
        return self.media_dir / "subs.corrected.srt"

    @property
    def transcript_md(self) -> Path:
        return self.media_dir / "transcript.md"

    @property
    def whisper_prompt_txt(self) -> Path:
        return self.media_dir / "whisper_prompt.txt"

    # Layer 4: Audit, reproducibility & isolated LaTeX build artifacts
    @property
    def audit_dir(self) -> Path:
        return self.root / "audit"

    @property
    def rebuild_json(self) -> Path:
        return self.audit_dir / "rebuild.json"

    @property
    def transcript_review_json(self) -> Path:
        return self.audit_dir / "transcript_review.json"

    @property
    def coverage_json(self) -> Path:
        return self.audit_dir / "coverage.json"

    @property
    def references_json(self) -> Path:
        return self.audit_dir / "references.json"

    @property
    def review_json(self) -> Path:
        return self.audit_dir / "review.json"

    @property
    def build_dir(self) -> Path:
        return self.audit_dir / "build"

    @property
    def build_log(self) -> Path:
        return self.build_dir / "notes.log"

    @property
    def review_pages_dir(self) -> Path:
        return self.build_dir / "review_pages"

    def ensure_structure(self, *, include_media: bool = False) -> None:
        """Create the 4-layer directory layout cleanly (skipping media/ if no video)."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        self.figures_dir.mkdir(parents=True, exist_ok=True)
        self.sources_dir.mkdir(parents=True, exist_ok=True)
        self.audit_dir.mkdir(parents=True, exist_ok=True)
        self.build_dir.mkdir(parents=True, exist_ok=True)
        if include_media:
            self.media_dir.mkdir(parents=True, exist_ok=True)
