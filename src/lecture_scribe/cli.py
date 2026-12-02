"""Unified cross-platform CLI entrypoint (`lscribe` / `lecture-scribe`) for Lecture-Scribe."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from lecture_scribe import __version__
from lecture_scribe.adapters import extract_unit_sources
from lecture_scribe.adapters.video import (
    capture_manual_frame,
    download_audio_for_whisper,
    download_subtitles,
    ensure_video_metadata_and_cover,
)
from lecture_scribe.gate.checker import check_unit
from lecture_scribe.latex.assembler import assemble_unit_wrapper
from lecture_scribe.latex.compiler import compile_unit_pdf
from lecture_scribe.media.glossary import (
    apply_glossary_to_srt,
    build_whisper_prompt,
    save_whisper_prompt,
)
from lecture_scribe.media.llm_correct import correct_srt_with_llm
from lecture_scribe.media.srt import clean_auto_subtitles, parse_srt_file, write_srt_file
from lecture_scribe.media.transcript import build_transcript_markdown
from lecture_scribe.media.whisper_runner import transcribe_audio_whisper
from lecture_scribe.schema import CourseConfig, SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.utils import read_json, read_text_utf8, sha256_file, to_posix, write_json
from lecture_scribe.workspace import (
    add_unit,
    find_course_root,
    init_course_repo,
    list_unit_dirs,
    resolve_unit_dir,
    sync_pdfs,
)


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory)
    instructors = [x.strip() for x in args.instructors.split(",") if x.strip()] if args.instructors else []
    root = init_course_repo(
        target,
        course_id=args.id or target.name,
        title=args.title,
        subtitle=args.subtitle,
        course_url=args.course_url,
        video_channel=args.channel,
        source_lang=args.source_lang,
        target_lang=args.target_lang,
        license_policy=args.license_policy,
        cover_policy=args.cover_policy,
        instructors=instructors,
    )
    print(f"Initialized Lecture-Scribe course repo at: {root}")
    return 0


def _cmd_add_unit(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    sources: list[SourceSpec] = []
    for url in args.pdf_slide or []:
        sources.append(SourceSpec(type="pdf_slide", url=url if url.startswith(("http://", "https://")) else "", local_path="" if url.startswith(("http://", "https://")) else url))
    for url in args.executable_py or []:
        sources.append(SourceSpec(type="executable_py", url=url if url.startswith(("http://", "https://")) else "", local_path="" if url.startswith(("http://", "https://")) else url))
    for url in args.notebook or []:
        sources.append(SourceSpec(type="notebook", url=url if url.startswith(("http://", "https://")) else "", local_path="" if url.startswith(("http://", "https://")) else url))
    for url in args.web_doc or []:
        sources.append(SourceSpec(type="web_doc", url=url if url.startswith(("http://", "https://")) else "", local_path="" if url.startswith(("http://", "https://")) else url))
    for url in args.paper or []:
        if url.startswith(("http://", "https://")):
            sources.append(SourceSpec(type="paper", url=url))
        elif url.startswith("10."):
            sources.append(SourceSpec(type="paper", options={"doi": url}))
        else:
            sources.append(SourceSpec(type="paper", options={"arxiv_id": url}))
    if args.video:
        sources.append(SourceSpec(type="video", url=args.video))

    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    paths = add_unit(
        course_root,
        unit_id=args.id,
        title=args.title,
        slug=args.slug or "",
        instructor=args.instructor or "",
        video_channel=args.channel or "",
        publish_date=args.date or "",
        duration=args.duration or "",
        cover_policy=args.cover_policy or "",
        tags=tags,
        sources=sources,
    )
    print(f"Created unit: {paths.root}")
    print(f"  notes/content.tex : {paths.content_tex}")
    print(f"  media/ created    : {paths.media_dir.exists()}")
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    unit_dir = resolve_unit_dir(course_root, args.unit)
    res = extract_unit_sources(
        course_root,
        unit_dir,
        include_video=args.include_video,
        cover_policy=args.cover_policy,
    )

    # Automatically synthesize Whisper initial_prompt when the unit has video
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    if unit_cfg.has_video and res.text_chunks:
        prompt = build_whisper_prompt(
            course_title=course_cfg.title,
            unit_title=unit_cfg.title,
            instructor=unit_cfg.instructor,
            source_texts=res.text_chunks,
        )
        save_whisper_prompt(paths.whisper_prompt_txt, prompt)

    print(
        f"Unit {unit_cfg.id}: extracted {len(res.source_entries)} source(s), "
        f"{len(res.figures)} figure(s), {len(res.discovered_papers)} discovered paper ref(s), "
        f"{len(res.unresolved_downloads)} unresolved download(s)"
    )
    return 1 if res.unresolved_downloads else 0


def _cmd_transcribe(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    unit_dir = resolve_unit_dir(course_root, args.unit)
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)
    paths.media_dir.mkdir(parents=True, exist_ok=True)

    video_src = unit_cfg.video_source()
    source_lang = unit_cfg.source_lang or course_cfg.source_lang
    cookies = args.cookies_from_browser or (str(video_src.options.get("cookies_from_browser", "")) if video_src else "")
    effective_cover_policy = unit_cfg.cover_policy or course_cfg.cover_policy or "auto"

    if video_src and video_src.url:
        ensure_video_metadata_and_cover(
            unit_cfg,
            paths,
            video_src,
            fetch_cover=(effective_cover_policy in ("auto", "video")),
            cookies_from_browser=cookies,
        )

    if not args.force_whisper and video_src and video_src.url:
        srt_path, mode = download_subtitles(
            video_src.url,
            paths,
            source_lang=source_lang,
            allow_auto_subs=not args.no_auto_subs,
            cookies_from_browser=cookies,
        )
        if srt_path:
            if mode == "auto_subs":
                cues, _ = parse_srt_file(srt_path)
                cleaned, removed = clean_auto_subtitles(cues)
                write_srt_file(srt_path, cleaned, reindex=True)
                print(f"Downloaded auto subtitles -> {srt_path} (cleaned {removed} duplicate cues)")
            else:
                print(f"Downloaded manual CC subtitles -> {srt_path}")
            return 0

    # Local OpenAI-Whisper transcription with hardware auto-tiering
    audio_path = Path(args.audio) if args.audio else paths.audio_wav
    if not audio_path.exists():
        if video_src and video_src.url:
            audio_path = download_audio_for_whisper(video_src.url, paths, cookies_from_browser=cookies)
        else:
            raise FileNotFoundError(f"No audio/video found for Whisper transcription at {audio_path}")

    # Generate Whisper prompt if official text digest exists
    if not paths.whisper_prompt_txt.exists():
        digest = paths.audit_dir / "extracted_sources.txt"
        texts = [read_text_utf8(digest)] if digest.exists() else []
        prompt = build_whisper_prompt(
            course_title=course_cfg.title,
            unit_title=unit_cfg.title,
            instructor=unit_cfg.instructor,
            source_texts=texts,
        )
        save_whisper_prompt(paths.whisper_prompt_txt, prompt)

    plan = transcribe_audio_whisper(
        audio_path,
        paths.raw_srt,
        source_lang=source_lang,
        model=args.whisper_model,
        device=args.device,
        prompt_path=paths.whisper_prompt_txt,
    )
    print(f"Whisper finished ({plan.model} on {plan.device}; {plan.reason}) -> {paths.raw_srt}")
    return 0


def _cmd_correct_subs(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    unit_dir = resolve_unit_dir(course_root, args.unit)
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)

    input_srt = Path(args.input) if args.input else (paths.corrected_srt if paths.corrected_srt.exists() and args.stage == "llm" else paths.raw_srt)
    output_srt = Path(args.output) if args.output else paths.corrected_srt
    if not input_srt.exists():
        raise FileNotFoundError(f"Subtitle file not found: {input_srt}")

    all_edits = []
    working_srt = input_srt
    if args.stage in ("glossary", "all"):
        glossary_path = Path(args.glossary) if args.glossary else (course_root / "glossary.json")
        _, edits = apply_glossary_to_srt(working_srt, glossary_path, output_srt)
        all_edits.extend(edits)
        working_srt = output_srt
        print(f"Stage glossary: {len(edits)} edit(s) -> {output_srt}")

    if args.stage in ("llm", "all"):
        context = f"{course_cfg.title} — {unit_cfg.title} (Instructor: {unit_cfg.instructor})"
        digest = paths.audit_dir / "extracted_sources.txt"
        _, edits = correct_srt_with_llm(
            working_srt,
            output_srt,
            context=context,
            backend=args.backend,
            model=args.model,
            source_digest_path=digest if digest.exists() else None,
            segment_seconds=args.segment_seconds,
            parallel=args.parallel,
        )
        all_edits.extend(edits)
        print(f"Stage llm ({args.backend}/{args.model}): {len(edits)} edited cue(s) -> {output_srt}")

    existing = read_json(paths.transcript_review_json) if paths.transcript_review_json.exists() else {}
    prev_edits = existing.get("corrections", [])
    write_json(
        paths.transcript_review_json,
        {
            "unit": unit_cfg.id,
            "raw_subtitles": paths.raw_srt.name,
            "raw_subtitles_modified": False,
            "corrected_subtitles": output_srt.name,
            "stages_applied": list(dict.fromkeys((existing.get("stages_applied") or []) + [args.stage])),
            "corrections": prev_edits + all_edits,
        },
    )
    return 0


def _cmd_transcript(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    course_cfg = CourseConfig.load(course_root / "course.yaml")
    unit_dir = resolve_unit_dir(course_root, args.unit)
    paths = UnitPaths(unit_dir)
    unit_cfg = UnitConfig.load(paths.unit_yaml)

    srt_path = Path(args.srt) if args.srt else (paths.corrected_srt if paths.corrected_srt.exists() else paths.raw_srt)
    if not srt_path.exists():
        raise FileNotFoundError(f"Subtitle file not found: {srt_path}")

    video_src = unit_cfg.video_source()
    non_video_urls = [s.url for s in unit_cfg.sources if s.type != "video" and s.url]
    stats = build_transcript_markdown(
        srt_path,
        paths.transcript_md,
        title=f"{course_cfg.title} — Unit {unit_cfg.id}: {unit_cfg.title}",
        source_lang=unit_cfg.source_lang or course_cfg.source_lang,
        source_url=video_src.url if video_src else "",
        materials_url=non_video_urls[0] if non_video_urls else "",
        rolling_captions=args.rolling_captions,
        target_seconds=args.target_seconds,
        pause_seconds=args.pause_seconds,
    )
    print(
        f"Wrote {paths.transcript_md}: {stats.paragraphs} paragraphs, "
        f"{stats.effective_units} effective units ({stats.word_count} words, {stats.cjk_count} CJK)"
    )
    return 0


def _cmd_capture_frame(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    unit_dir = resolve_unit_dir(course_root, args.unit)
    paths = UnitPaths(unit_dir)
    video_path = Path(args.video) if args.video else paths.video_mp4
    out = paths.figures_dir / f"manual_{args.name}.png"
    crop = tuple(int(x) for x in args.crop.split(",")) if args.crop else None
    capture_manual_frame(video_path, args.timestamp, out, crop=crop)

    manifest = read_json(paths.figures_manifest) if paths.figures_manifest.exists() else {"figures": []}
    rel = to_posix(out.relative_to(paths.notes_dir))
    manifest["figures"] = [f for f in manifest.get("figures", []) if f.get("path") != rel]
    manifest["figures"].append(
        {
            "path": rel,
            "source_type": "manual_video_screenshot",
            "note_section": args.section,
            "review_status": "manually selected and visually reviewed; no timestamp is used in the notes",
            "sha256": sha256_file(out),
        }
    )
    write_json(paths.figures_manifest, manifest)
    print(f"Captured manual frame -> {out} (indexed in {paths.figures_manifest})")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    targets = list_unit_dirs(course_root) if args.all else [resolve_unit_dir(course_root, args.unit)]
    ok_all = True
    for unit_dir in targets:
        if not args.no_assemble:
            assemble_unit_wrapper(
                course_root,
                unit_dir,
                author=args.author,
                cover_policy=args.cover_policy,
            )
        res = compile_unit_pdf(unit_dir, passes=args.passes)
        status = "OK" if res.success else "FAIL"
        print(f"[{status}] {unit_dir.name}: pdf={res.pdf_path} issues={len(res.log_issues)}")
        if not res.success:
            ok_all = False
            if res.stderr_tail:
                print(res.stderr_tail, file=sys.stderr)
    if args.sync_pdfs and ok_all:
        synced = sync_pdfs(course_root)
        print(f"Synced {len(synced)} PDF(s) to {course_root / 'pdfs'}")
    return 0 if ok_all else 1


def _cmd_gate(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    targets = list_unit_dirs(course_root) if args.all or not args.unit else [resolve_unit_dir(course_root, args.unit)]
    results = [
        check_unit(
            course_root,
            u,
            check_pdf=not args.no_pdf,
            verify_citations=args.verify_citations,
            render_review_pages=args.render_review_pages,
        )
        for u in targets
    ]

    if args.json:
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        passed = sum(1 for r in results if r.passed)
        for r in results:
            tag = "PASS" if r.passed else "FAIL"
            m = r.metrics
            print(
                f"[{tag}] {r.unit_id} ({r.directory}): units={m.get('output_units', 0)}, "
                f"figs={m.get('figures', 0)}, boxes={m.get('boxes', 0)}, "
                f"fn={m.get('footnotes', 0)}, pdf={m.get('pdf_pages', 0)}p"
            )
            for e in r.errors:
                print(f"    ERR:  {e}")
            for w in r.warnings:
                print(f"    WARN: {w}")
        print(f"\nSummary: {passed}/{len(results)} passed")

    return 0 if all(r.passed for r in results) else 1


def _cmd_sync_pdfs(args: argparse.Namespace) -> int:
    course_root = find_course_root(Path(args.course) if args.course else None)
    synced = sync_pdfs(course_root, Path(args.out) if args.out else None)
    print(f"Synced {len(synced)} PDF(s) into {args.out or (course_root / 'pdfs')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lscribe",
        description="Lecture-Scribe: Cross-platform, evidence-first LaTeX lecture notes engine.",
    )
    parser.add_argument("--version", action="version", version=f"Lecture-Scribe {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a new course notes repository")
    p_init.add_argument("directory", help="Target directory for the course repository")
    p_init.add_argument("--title", required=True, help="Course title")
    p_init.add_argument("--id", help="Short course ID (default: directory name)")
    p_init.add_argument("--subtitle", default="")
    p_init.add_argument("--course-url", default="")
    p_init.add_argument("--channel", default="")
    p_init.add_argument("--source-lang", default="auto", help="Course language ISO code (e.g. en, zh, ja, de) or auto/mixed")
    p_init.add_argument("--target-lang", default="zh", help="Target notes language ISO code (e.g. zh, en, ja, de)")
    p_init.add_argument("--license-policy", choices=["self_contained", "rebuild_only"], default="self_contained")
    p_init.add_argument(
        "--cover-policy",
        choices=["auto", "video", "slide", "none"],
        default="auto",
        help="Title page cover image policy: auto (video thumbnail for video courses; cover-less for video-less courses unless curated), video, slide, or none",
    )
    p_init.add_argument("--instructors", default="", help="Comma-separated instructor names")
    p_init.set_defaults(func=_cmd_init)

    # add-unit (rolling incremental semester workflow)
    p_add = sub.add_parser("add-unit", help="Add a new lecture unit (rolling semester workflow)")
    p_add.add_argument("--course", help="Course root directory (auto-detected if omitted)")
    p_add.add_argument("--id", required=True, help="Unit number or ID (e.g., 01)")
    p_add.add_argument("--title", required=True, help="Lecture title")
    p_add.add_argument("--slug", default="")
    p_add.add_argument("--instructor", default="")
    p_add.add_argument("--channel", default="", help="Video author/channel override for this lecture")
    p_add.add_argument(
        "--date",
        default="",
        help="Actual lecture date YYYY-MM-DD (preferred; falls back to Bilibili/YouTube publish date if omitted)",
    )
    p_add.add_argument("--duration", default="", help="Video duration (e.g. 01:19:22; auto-detected when video URL exists)")
    p_add.add_argument(
        "--cover-policy",
        choices=["auto", "video", "slide", "none"],
        default="",
        help="Override course cover policy for this unit",
    )
    p_add.add_argument("--tags", default="", help="Comma-separated profile tags (code_heavy,math_heavy)")
    p_add.add_argument("--pdf-slide", action="append", help="Official PDF slide URL or local path")
    p_add.add_argument("--executable-py", action="append", help="Executable Python lecture URL or local path")
    p_add.add_argument("--notebook", action="append", help="Jupyter .ipynb URL or local path")
    p_add.add_argument("--web-doc", action="append", help="Markdown/HTML course doc URL or local path")
    p_add.add_argument("--paper", action="append", help="Reading paper arXiv ID, DOI, or URL")
    p_add.add_argument("--video", help="Optional lecture video URL (YouTube / Bilibili)")
    p_add.set_defaults(func=_cmd_add_unit)

    # extract / rebuild
    for cmd_name, help_text in (
        ("extract", "Fetch sources, video cover/metadata, slide overlays, figures, and index papers"),
        ("rebuild", "Rebuild official figures from upstream sources (copyright-friendly mode)"),
    ):
        p_ext = sub.add_parser(cmd_name, help=help_text)
        p_ext.add_argument("--course")
        p_ext.add_argument("--unit", required=True, help="Unit ID or directory")
        p_ext.add_argument(
            "--include-video",
            action="store_true",
            help="Also run full video download / manual_frames capture (lightweight metadata & cover are fetched automatically)",
        )
        p_ext.add_argument(
            "--cover-policy",
            choices=["auto", "video", "slide", "none"],
            help="Override cover image policy (auto | video | slide | none)",
        )
        p_ext.set_defaults(func=_cmd_extract)

    # transcribe
    p_tr = sub.add_parser("transcribe", help="Download subtitles or run hardware-adaptive OpenAI-Whisper")
    p_tr.add_argument("--course")
    p_tr.add_argument("--unit", required=True)
    p_tr.add_argument("--audio", help="Explicit local audio/video path")
    p_tr.add_argument("--whisper-model", default="auto", help="auto | large-v3 | large-v3-turbo | medium | small")
    p_tr.add_argument("--device", default="auto", help="auto | cuda | mps | cpu")
    p_tr.add_argument("--force-whisper", action="store_true")
    p_tr.add_argument("--no-auto-subs", action="store_true")
    p_tr.add_argument("--cookies-from-browser", default="")
    p_tr.set_defaults(func=_cmd_transcribe)

    # correct-subs
    p_cor = sub.add_parser("correct-subs", help="Run glossary and/or pluggable LLM SRT terminology correction")
    p_cor.add_argument("--course")
    p_cor.add_argument("--unit", required=True)
    p_cor.add_argument("--stage", choices=["glossary", "llm", "all"], default="glossary")
    p_cor.add_argument("--input", help="Input SRT (default: media/subs.raw.srt)")
    p_cor.add_argument("--output", help="Output SRT (default: media/subs.corrected.srt)")
    p_cor.add_argument("--glossary", help="Glossary JSON path (default: <course>/glossary.json)")
    p_cor.add_argument("--backend", choices=["claude-cli", "codex-cli", "openai-api"], default="claude-cli")
    p_cor.add_argument("--model", default="sonnet")
    p_cor.add_argument("--segment-seconds", type=float, default=90.0)
    p_cor.add_argument("--parallel", type=int, default=1)
    p_cor.set_defaults(func=_cmd_correct_subs)

    # transcript
    p_ts = sub.add_parser("transcript", help="Merge SRT into a time-anchored verbatim media/transcript.md")
    p_ts.add_argument("--course")
    p_ts.add_argument("--unit", required=True)
    p_ts.add_argument("--srt", help="Input SRT (defaults to corrected then raw)")
    p_ts.add_argument("--rolling-captions", action="store_true")
    p_ts.add_argument("--target-seconds", type=float, default=45.0)
    p_ts.add_argument("--pause-seconds", type=float, default=8.0)
    p_ts.set_defaults(func=_cmd_transcript)

    # capture-frame (explicit single timestamp manual capture only)
    p_cf = sub.add_parser("capture-frame", help="Capture ONE manually reviewed video frame (no auto FPS)")
    p_cf.add_argument("--course")
    p_cf.add_argument("--unit", required=True)
    p_cf.add_argument("--timestamp", required=True, help="HH:MM:SS")
    p_cf.add_argument("--name", required=True, help="Descriptive filename stem")
    p_cf.add_argument("--section", default="sec:overview", help="Target LaTeX section label")
    p_cf.add_argument("--video", help="Explicit local video path")
    p_cf.add_argument("--crop", help="Optional crop box x,y,w,h in pixels")
    p_cf.set_defaults(func=_cmd_capture_frame)

    # build
    p_bld = sub.add_parser("build", help="Assemble wrapper and compile notes.pdf with isolated audit/build/")
    p_bld.add_argument("--course")
    p_bld.add_argument("--unit", help="Single unit ID or path")
    p_bld.add_argument("--all", action="store_true", help="Build all units in the course")
    p_bld.add_argument("--passes", type=int, default=2)
    p_bld.add_argument("--author", default="Lecture-Scribe")
    p_bld.add_argument(
        "--cover-policy",
        choices=["auto", "video", "slide", "none"],
        help="Override cover image policy when assembling notes.tex (auto | video | slide | none)",
    )
    p_bld.add_argument("--no-assemble", action="store_true")
    p_bld.add_argument("--sync-pdfs", action="store_true")
    p_bld.set_defaults(func=_cmd_build)

    # gate
    p_gt = sub.add_parser("gate", help="Run declarative quality gate & optional online citation check")
    p_gt.add_argument("--course")
    p_gt.add_argument("--unit")
    p_gt.add_argument("--all", action="store_true")
    p_gt.add_argument("--no-pdf", action="store_true")
    p_gt.add_argument("--verify-citations", action="store_true")
    p_gt.add_argument("--render-review-pages", action="store_true", help="Render PDF pages to PNG for Critic visual audit")
    p_gt.add_argument("--json", action="store_true")
    p_gt.set_defaults(func=_cmd_gate)

    # sync-pdfs
    p_sp = sub.add_parser("sync-pdfs", help="Collect compiled unit notes.pdf files into course-root pdfs/")
    p_sp.add_argument("--course")
    p_sp.add_argument("--out")
    p_sp.set_defaults(func=_cmd_sync_pdfs)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
