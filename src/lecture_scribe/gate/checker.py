"""Declarative, cross-language, video-optional quality gate engine for Lecture-Scribe."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lecture_scribe.gate.citations import extract_footnotes, verify_footnotes
from lecture_scribe.latex.compiler import parse_latex_log_issues
from lecture_scribe.media.transcript import count_effective_units
from lecture_scribe.pdf_backend import extract_full_text, get_page_count, render_page_png
from lecture_scribe.schema import CourseConfig, UnitConfig, UnitPaths
from lecture_scribe.utils import escape_latex_text, read_json, read_text_utf8, sha256_file, write_json


PROHIBITED_TOKENS_COMMON = (
    "\\framefig",
    "\\slidefig",
    "\\footnotemark",
    "\\footnotetext",
    "frames/",
    "[cite]",
)
PROHIBITED_TOKENS_ZH = (
    "视频画面时间区间",
    "人工审看视频截图",
    "本讲文献索引",
    "讲者",
    "演讲者",
)
PROHIBITED_TOKENS_EN = (
    "video time interval",
    "frame timestamp",
)


@dataclass
class GatePolicy:
    min_output_units: int = 3500          # ~5600 CJK chars (zh) or 3500 words (en)
    min_transcript_ratio: float = 0.30    # output_units / transcript_units (zh: ~0.48 CJK/en_word)
    min_units_per_figure: float = 90.0    # enforced when figures >= 10
    min_boxes: int = 6
    max_consecutive_figs: int = 2
    min_prose_between_figs: int = 20      # effective units (~32 CJK chars or 20 EN words)
    min_caption_avg_zh: float = 32.0      # chars
    min_caption_single_zh: int = 14       # chars
    min_caption_avg_en: float = 8.0       # words
    min_caption_single_en: int = 4        # words
    min_footnotes: int = 5
    min_code_blocks_if_tagged: int = 3
    min_display_math_if_tagged: int = 4
    require_section_summaries: bool = True
    require_final_synthesis: bool = True

    @classmethod
    def from_overrides(cls, *override_dicts: dict[str, Any]) -> GatePolicy:
        data: dict[str, Any] = {}
        for d in override_dicts:
            if d:
                data.update(d)
        valid = {k: v for k, v in data.items() if hasattr(cls, k)}
        return cls(**valid)


@dataclass
class GateResult:
    unit_id: str
    directory: str
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit_id": self.unit_id,
            "directory": self.directory,
            "passed": self.passed,
            "errors": self.errors,
            "warnings": self.warnings,
            "metrics": self.metrics,
        }


def strip_listings(tex: str) -> str:
    return re.sub(r"\\begin\{lstlisting\}.*?\\end\{lstlisting\}", "", tex, flags=re.S)


def extract_lecturefigs(text: str) -> list[tuple[str | None, str, str, int, int]]:
    """Parse \\lecturefig[width]{file}{caption} with nested brace support."""
    results: list[tuple[str | None, str, str, int, int]] = []
    pattern = re.compile(r"\\lecturefig(?:\[([^\]]*)\])?\{([^}]+)\}\{")
    for m in pattern.finditer(text):
        width = m.group(1)
        fname = m.group(2)
        start = pos = m.end()
        depth = 1
        while pos < len(text) and depth:
            ch = text[pos]
            if ch == "\\" and pos + 1 < len(text) and text[pos + 1] in "{}%":
                pos += 2
                continue
            depth += (ch == "{") - (ch == "}")
            pos += 1
        caption = text[start : pos - 1] if depth == 0 else ""
        results.append((width, fname, caption, m.start(), pos))
    return results


def find_markdown_backticks(text: str) -> list[str]:
    """Detect leaked Markdown `inline code` without flagging LaTeX ``quotes''."""
    cleaned = strip_listings(text)
    cleaned = re.sub(r"\\verb([^a-zA-Z\s]).*?\1", "", cleaned)
    cleaned = cleaned.replace("``", "")
    return re.findall(r"`[^`\n]{1,80}`", cleaned)


def check_boxes_no_figures(text: str) -> list[str]:
    errors: list[str] = []
    for box in ("importantbox", "knowledgebox", "warningbox"):
        for m in re.finditer(rf"\\begin\{{{box}\}}.*?\\end\{{{box}\}}", text, flags=re.S):
            block = m.group(0)
            if "\\includegraphics" in block or "\\lecturefig" in block:
                errors.append(f"Figure found inside {box}")
    return errors


def max_consecutive_figures(text: str, *, min_prose_units: int = 20) -> tuple[int, list[str]]:
    figs = extract_lecturefigs(text)
    if not figs:
        return 0, []
    max_run = 1
    current_run = [figs[0][1]]
    worst_runs: list[str] = []
    for idx in range(1, len(figs)):
        between = text[figs[idx - 1][4] : figs[idx][3]]
        _, _, units = count_effective_units(between)
        if units < min_prose_units:
            current_run.append(figs[idx][1])
        else:
            if len(current_run) >= 3:
                worst_runs.append(f"{len(current_run)} figs: {', '.join(current_run)}")
            max_run = max(max_run, len(current_run))
            current_run = [figs[idx][1]]
    if len(current_run) >= 3:
        worst_runs.append(f"{len(current_run)} figs: {', '.join(current_run)}")
    max_run = max(max_run, len(current_run))
    return max_run, worst_runs


def render_representative_review_pages(pdf_path: Path, output_dir: Path, *, max_pages: int = 6) -> list[Path]:
    """Render evenly spaced representative PDF pages to PNG for Critic visual review."""
    total = get_page_count(pdf_path)
    if total <= 0:
        return []
    if total <= max_pages:
        selected = list(range(1, total + 1))
    else:
        step = (total - 1) / (max_pages - 1)
        selected = sorted({1, total, *(int(round(1 + i * step)) for i in range(max_pages))})
    rendered: list[Path] = []
    for page_num in selected:
        out = output_dir / f"page_{page_num:03d}.png"
        render_page_png(pdf_path, page_num, out, dpi=150)
        rendered.append(out)
    return rendered


def check_unit(
    course_root: Path,
    unit_dir: Path,
    *,
    check_pdf: bool = True,
    verify_citations: bool = False,
    render_review_pages: bool = False,
) -> GateResult:
    """Run the declarative quality gate on a 4-layer Lecture-Scribe unit."""
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)

    target_lang = unit_cfg.target_lang or course_cfg.target_lang
    policy = GatePolicy.from_overrides(course_cfg.quality_overrides, unit_cfg.quality_overrides)
    if "guest_talk" in unit_cfg.tags:
        policy.min_footnotes = min(policy.min_footnotes, 3)

    errors: list[str] = []
    warnings: list[str] = []

    if not paths.notes_tex.exists() or not paths.content_tex.exists():
        return GateResult(
            unit_id=unit_cfg.id,
            directory=unit_dir.name,
            passed=False,
            errors=["Missing notes/notes.tex or notes/content.tex"],
        )

    wrapper = read_text_utf8(paths.notes_tex)
    body = read_text_utf8(paths.content_tex)
    if r"\input{content.tex}" not in wrapper:
        errors.append("notes/notes.tex does not \\input{content.tex}")

    if unit_cfg.instructor and unit_cfg.instructor not in wrapper and escape_latex_text(unit_cfg.instructor) not in wrapper:
        errors.append(f"Instructor {unit_cfg.instructor!r} from unit.yaml missing in notes/notes.tex")

    body_no_code = strip_listings(body)
    _, cjk_count, output_units = count_effective_units(body_no_code)
    latin_words = count_effective_units(body_no_code)[0]

    # 1. Optional video transcript metrics (video-optional!)
    transcript_units = 0
    has_transcript = paths.transcript_md.exists()
    if unit_cfg.has_video and not has_transcript:
        errors.append("Video source declared in unit.yaml but media/transcript.md is missing")
    elif has_transcript:
        tr_text = read_text_utf8(paths.transcript_md)
        m_eff = re.search(r"Effective units:\s*(\d+)", tr_text)
        m_w = re.search(r"Transcript words:\s*(\d+)", tr_text)
        if m_eff:
            transcript_units = int(m_eff.group(1))
        elif m_w:
            transcript_units = int(m_w.group(1))
        if transcript_units == 0:
            errors.append("media/transcript.md appears empty or missing metadata")
        if "- Editorial status: mechanically merged" in tr_text:
            warnings.append("media/transcript.md has not yet been updated after terminology review")

    # 2. Figures & manifest 1-to-1 integrity
    manifest = read_json(paths.figures_manifest) if paths.figures_manifest.exists() else {"figures": []}
    if manifest.get("unresolved_downloads"):
        errors.append(f"Unresolved downloads in figures/manifest.json: {len(manifest['unresolved_downloads'])}")

    instr_assets = [
        item for item in manifest.get("figures", [])
        if item.get("usage") != "title_page"
        and item.get("source_type") not in ("video_thumbnail", "title_cover", "slide_title_cover")
    ]
    lecturefigs = extract_lecturefigs(body)
    fig_names = [f[1] for f in lecturefigs]
    fig_widths = {f[1]: (f[0] or r"\textwidth") for f in lecturefigs}
    captions = [f[2] for f in lecturefigs]
    raw_incs = re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{figures/([^}]+)\}", body)
    all_used_figs = list(fig_names) + raw_incs

    expected_names = {Path(item["path"]).name for item in instr_assets}
    used_set = set(all_used_figs)
    if used_set != expected_names:
        missing = sorted(expected_names - used_set)
        extra = sorted(used_set - expected_names)
        if missing:
            errors.append(f"Manifest figures missing from notes ({len(missing)}): {missing[:5]}")
        if extra:
            errors.append(f"Extra figures in notes not in manifest ({len(extra)}): {extra[:5]}")

    dups = [k for k, v in Counter(all_used_figs).items() if v > 1]
    if dups:
        errors.append(f"Duplicate figure usage: {dups[:5]}")

    labels = set(re.findall(r"\\label\{([^}]+)\}", body))
    for item in manifest.get("figures", []):
        p = paths.notes_dir / item["path"]
        if not p.exists():
            errors.append(f"Missing figure file: notes/{item['path']}")
            continue
        if "sha256" in item and sha256_file(p) != item["sha256"]:
            errors.append(f"SHA-256 mismatch: notes/{item['path']}")
        if item.get("usage") != "title_page" and "note_section" in item:
            if item["note_section"] not in labels:
                errors.append(f"Manifest note_section label {item['note_section']!r} not found in notes/content.tex")
        if "display_width" in item and p.name in fig_widths and fig_widths[p.name] != item["display_width"]:
            errors.append(f"display_width mismatch for {p.name}: got {fig_widths[p.name]!r}, expected {item['display_width']!r}")

    for req_lbl in unit_cfg.required_sections:
        if req_lbl not in labels:
            errors.append(f"Required section label missing: {req_lbl}")

    # 3. Hygiene & prohibited tokens
    is_zh = target_lang.startswith("zh")
    prohibited = list(PROHIBITED_TOKENS_COMMON)
    prohibited.extend(PROHIBITED_TOKENS_ZH if is_zh else PROHIBITED_TOKENS_EN)
    for token in prohibited:
        if token in body_no_code:
            errors.append(f"Prohibited token found: {token}")
    if any(0x200B <= ord(c) <= 0x200F for c in body):
        errors.append("Zero-width Unicode characters found in notes/content.tex")

    backticks = find_markdown_backticks(body)
    if backticks:
        errors.append(f"Markdown backtick leakage ({len(backticks)}): {backticks[:3]}")
    errors.extend(check_boxes_no_figures(body))

    # 4. Cross-language & video-optional depth checks
    n_figs = len(instr_assets)
    units_per_fig = (output_units / n_figs) if n_figs else float(output_units)
    transcript_ratio = (output_units / transcript_units) if transcript_units else 0.0

    if output_units < policy.min_output_units:
        errors.append(f"Content too short: {output_units} effective units < {policy.min_output_units}")
    if transcript_units > 0 and transcript_ratio < policy.min_transcript_ratio:
        errors.append(f"Output/transcript ratio too low: {transcript_ratio:.2f} < {policy.min_transcript_ratio:.2f}")
    if n_figs >= 10 and units_per_fig < policy.min_units_per_figure:
        errors.append(f"Prose depth per figure too low: {units_per_fig:.1f} < {policy.min_units_per_figure:.1f}")

    # Boxes
    boxes_imp = len(re.findall(r"\\begin\{importantbox\}", body))
    boxes_kno = len(re.findall(r"\\begin\{knowledgebox\}", body))
    boxes_wrn = len(re.findall(r"\\begin\{warningbox\}", body))
    total_boxes = boxes_imp + boxes_kno + boxes_wrn
    if total_boxes < policy.min_boxes:
        errors.append(f"Too few teaching boxes: {total_boxes} < {policy.min_boxes}")

    # Consecutive figure dumps
    max_run, dump_details = max_consecutive_figures(body, min_prose_units=policy.min_prose_between_figs)
    if max_run > policy.max_consecutive_figs:
        errors.append(f"Consecutive figure dump detected (max={max_run} > {policy.max_consecutive_figs}): {dump_details[:2]}")
    elif max_run == 2:
        warnings.append("Contains 2 consecutive figures with limited prose between them")

    # Language-aware caption quality
    if captions:
        if is_zh:
            cap_lens = [len(c) for c in captions]
            cap_avg = sum(cap_lens) / len(cap_lens)
            short_caps = [c for c in captions if len(c) < policy.min_caption_single_zh]
            if cap_avg < policy.min_caption_avg_zh:
                errors.append(f"Average caption too short: {cap_avg:.1f} < {policy.min_caption_avg_zh:.1f} chars")
            if short_caps:
                errors.append(f"Captions shorter than {policy.min_caption_single_zh} chars ({len(short_caps)}): {short_caps[:3]}")
        else:
            cap_lens = [len(c.split()) for c in captions]
            cap_avg = sum(cap_lens) / len(cap_lens)
            short_caps = [c for c in captions if len(c.split()) < policy.min_caption_single_en]
            if cap_avg < policy.min_caption_avg_en:
                errors.append(f"Average caption too short: {cap_avg:.1f} < {policy.min_caption_avg_en:.1f} words")
            if short_caps:
                errors.append(f"Captions shorter than {policy.min_caption_single_en} words ({len(short_caps)}): {short_caps[:3]}")
    else:
        cap_avg = 0.0

    # Section structure
    sections = re.findall(r"\\section\{([^}]+)\}", body)
    subsections = re.findall(r"\\subsection\{([^}]+)\}", body)
    summary_titles = {"本章小结"} if is_zh else {"Section Summary", "Summary"}
    summary_count = sum(1 for s in subsections if s.strip() in summary_titles)
    if not sections:
        errors.append("No \\section found in notes/content.tex")
    else:
        if policy.require_final_synthesis:
            final_sec = sections[-1]
            if is_zh and "总结" not in final_sec:
                errors.append(f"Final section should summarize lecture ('总结与延伸'), got: {final_sec!r}")
            elif target_lang.startswith("en") and not any(k in final_sec.lower() for k in ("synthesis", "summary", "conclusion")):
                errors.append(f"Final section should synthesize lecture, got: {final_sec!r}")
        if policy.require_section_summaries and len(sections) > 1 and (is_zh or target_lang.startswith("en")):
            expected_sum = len(sections) - 1
            if summary_count < expected_sum:
                errors.append(f"Missing section summaries: found {summary_count}, expected >= {expected_sum}")

    # Conditional tag checks
    code_blocks = re.findall(r"\\begin\{lstlisting\}(\[[^\]]*\])?", body)
    if "code_heavy" in unit_cfg.tags and len(code_blocks) < policy.min_code_blocks_if_tagged:
        errors.append(f"Unit tagged code_heavy needs >= {policy.min_code_blocks_if_tagged} lstlisting blocks, found {len(code_blocks)}")
    for opt in code_blocks:
        if "caption" not in opt:
            errors.append("lstlisting block missing descriptive caption")
            break

    display_maths = len(re.findall(r"\\\[|\$\$|\\begin\{(?:equation|align|gather)\*?\}", body_no_code))
    if "math_heavy" in unit_cfg.tags and display_maths < policy.min_display_math_if_tagged:
        errors.append(f"Unit tagged math_heavy needs >= {policy.min_display_math_if_tagged} display equations, found {display_maths}")

    # Footnotes & optional online citation check
    fns = extract_footnotes(body_no_code)
    if len(fns) < policy.min_footnotes:
        errors.append(f"Too few footnotes/citations: {len(fns)} < {policy.min_footnotes}")
    fn_records, fn_errors = verify_footnotes(
        fns,
        online=verify_citations,
        cache_path=paths.references_json if verify_citations else None,
    )
    errors.extend(fn_errors)
    if verify_citations:
        write_json(paths.references_json, fn_records)

    # Critic review label integrity
    if paths.review_json.exists():
        rev = read_json(paths.review_json)
        for repair in rev.get("content_repairs", []):
            for lbl in repair.get("note_sections", []):
                if lbl not in labels:
                    errors.append(f"audit/review.json references nonexistent label: {lbl}")

    # 5. Isolated build log & top-level notes.pdf check
    pdf_pages = 0
    rendered_pages: list[str] = []
    if check_pdf:
        if not paths.build_log.exists() or not paths.pdf.exists():
            errors.append("Missing audit/build/notes.log or unit-root notes.pdf (run `lscribe build`)")
        else:
            log_issues = parse_latex_log_issues(paths.build_log)
            if log_issues:
                errors.append(f"LaTeX log issues ({len(log_issues)}): {log_issues[:3]}")
            pdf_pages = get_page_count(paths.pdf)
            pdf_text = extract_full_text(paths.pdf)
            if len(pdf_text.strip()) < 500:
                errors.append("Extracted PDF text suspiciously short")
            if unit_cfg.instructor and unit_cfg.instructor.split()[-1] not in pdf_text:
                errors.append(f"Instructor surname {unit_cfg.instructor.split()[-1]!r} missing in compiled notes.pdf")
            if target_lang == "zh" and re.search(r"视频画面时间区间|人工审看视频截图|讲者|演讲者", pdf_text):
                errors.append("Prohibited phrase found in compiled notes.pdf")
            if render_review_pages:
                pngs = render_representative_review_pages(paths.pdf, paths.review_pages_dir)
                rendered_pages = [str(p.relative_to(unit_dir).as_posix()) for p in pngs]

    metrics = {
        "target_lang": target_lang,
        "has_video": unit_cfg.has_video,
        "cjk": cjk_count,
        "latin_words": latin_words,
        "output_units": output_units,
        "transcript_units": transcript_units,
        "transcript_ratio": round(transcript_ratio, 2),
        "figures": n_figs,
        "units_per_fig": round(units_per_fig, 1),
        "max_consecutive_figs": max_run,
        "caption_avg": round(cap_avg, 1),
        "sections": len(sections),
        "subsections": len(subsections),
        "section_summaries": summary_count,
        "boxes": total_boxes,
        "code_blocks": len(code_blocks),
        "display_maths": display_maths,
        "footnotes": len(fns),
        "pdf_pages": pdf_pages,
        "rendered_review_pages": rendered_pages,
    }
    return GateResult(
        unit_id=unit_cfg.id,
        directory=unit_dir.name,
        passed=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        metrics=metrics,
    )
