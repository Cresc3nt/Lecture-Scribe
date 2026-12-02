---
name: lecture-scribe
description: Turn open frontier CS courses into structured, textbook-grade LaTeX/PDF scribe notes (with or without lecture videos, in any course/output language). Enforces evidence-first sourcing, 4-layer directory isolation, subtitle terminology correction, quality gates, and independent Critic visual review. Trigger words include Lecture-Scribe, lecture-scribe, scribe notes, course notes, 课程笔记, 课程讲义, 逐字稿.
---

# Lecture-Scribe Agent SOP

Turn any open frontier CS lecture (slides, notebooks, web notes, executable scripts, code repos, assigned papers, and optional videos) into a textbook-grade, compilable LaTeX/PDF scribe note set with full provenance and deterministic quality verification.

## Core Principles

### 1. Evidence Hierarchy (Video-Optional)
```text
Official course materials (slides, lecture notes, notebooks, executable scripts, code repos)
    > Course readings & papers directly cited in slides (Tier 1.5 — primary expansion source for video-less lectures)
    > Terminology-reviewed verbatim transcript in media/transcript.md (when video exists)
    > Manually selected & visually reviewed video frames (fallback ONLY when official slides do not exist)
```

Strict prohibitions:
- **NEVER** auto-sample video frames by FPS or create a `frames/` directory.
- **NEVER** put video timestamps, local file paths, or frame numbers in prose or footnotes.
- **NEVER** write notes in raw subtitle order; always reconstruct coherent teaching flow.
- **NEVER** invent citations or `[cite]` placeholders; every footnote must have a real, verifiable `\href`.
- **NEVER** fabricate spoken instructor quotes in video-less courses.

### 2. Four-Layer Unit Directory Isolation
Every lecture unit lives under `units/<id>_<slug>/` with strict separation:
- `notes.pdf` — final readable PDF synced right to the unit root
- `unit.yaml` — unit metadata, sources, tags, and instructor evidence
- `notes/` — pure authoring layer (`notes.tex`, `content.tex`, `figures/` + `manifest.json`)
- `sources/` — official slides, scripts, code snippets, `readings/` papers, and `manifest.json`
- `media/` — isolated video, audio, `subs.raw.srt`, `subs.corrected.srt`, `transcript.md` (**never created for video-less units**)
- `audit/` — `rebuild.json`, `transcript_review.json`, `coverage.json`, `references.json`, `review.json`, and `build/` (XeLaTeX `.aux/.log/.out/.toc` + Critic visual PNGs)

## End-to-End Workflow (Incremental / Rolling Semester Ready)

### Phase 0: Course & Unit Setup
1. Initialize a course repo (first time): `lscribe init <dir> --title "..." --source-lang en --target-lang zh`.
2. Add a newly released lecture incrementally:
   ```bash
   lscribe add-unit --id 01 --title "Overview and Tokenization" --instructor "Percy Liang" \
     --date 2026-04-14 --tags code_heavy,math_heavy --pdf-slide <url-or-path> --video <optional-url>
   ```

### Phase 1: Source Acquisition, Cover Image & Metadata
Run deterministic source extraction:
```bash
lscribe extract --unit 01
```
- **Cover page metadata (strictly 5 fields max)**: The PDF title-page info box ONLY renders **授课人 / Instructor**, **视频作者/频道 / Video Author / Channel**, **发布日期 / Publish Date**, **视频时长 / Video Duration**, and **视频链接 / Video Link**. Any unavailable field is omitted cleanly.
- **Publish date rule**: Always record the **actual lecture / teaching date** from the official course schedule or slides in `unit.yaml` (`publish_date` / `--date`). Only when the actual lecture date cannot be found should you fall back to the Bilibili or YouTube video publish date (which `lscribe extract` / `lscribe transcribe` auto-backfills when `publish_date` is blank).
- **Cover image policy (`--cover-policy auto|video|slide|none`, default `auto`)**:
  - **Video courses (YouTube / Bilibili)**: ALWAYS prioritize the official YouTube or Bilibili video cover thumbnail (`notes/figures/cover.jpg`), fetched automatically by `lscribe extract` / `lscribe transcribe` alongside `video_channel` / `duration` / fallback `publish_date`. Never silently substitute slide page 1 for a video lecture when a video thumbnail is expected.
  - **Video-less courses (slides / papers / notes only)**: Critically evaluate whether any image genuinely fits as the overall lecture cover. When a lecture consists of one or more paper presentation decks (e.g., paper-reading seminars like CS 8803-LLM), page 1 of the first paper PPT is **NOT** suitable as the whole lecture's cover — leave the cover page without an image (`auto` omits slide covers by default for video-less courses; use `--cover-policy none` to enforce cover-less title pages explicitly). Only opt into `--cover-policy slide` (or place a manually curated `notes/figures/cover.jpg`) when a unified official course title slide truly fits.
- PDF slides are automatically analyzed for progressive-reveal (Beamer/Keynote overlay) clusters so only final populated slides are recommended.
- Links and arXiv/DOI citations inside slides/notebooks/HTML are automatically indexed to `sources/readings/discovered_papers.json`.
- For **video-less frontier lectures (M2 mode)**: add key syllabus readings and slide-cited core papers to `unit.yaml` (`type: paper`) and re-run `lscribe extract --unit 01` so derivations and quantitative results are grounded directly in primary papers rather than model memory.

### Phase 2: Media, Adaptive Whisper & 3-Layer Subtitle Correction (Only If Video Exists)
Skip this phase completely for video-less courses.
1. Acquire subtitles or run hardware-adaptive local OpenAI-Whisper (`auto` chooses `large-v3` / `large-v3-turbo` / `medium` / `small` based on local GPU VRAM / MPS / CPU, using auto-generated `media/whisper_prompt.txt`):
   ```bash
   lscribe transcribe --unit 01 --whisper-model auto
   ```
2. Run deterministic course glossary correction and (when needed) pluggable LLM segment correction:
   ```bash
   lscribe correct-subs --unit 01 --stage glossary
   # Optional semantic correction using local CLI agent or OpenAI-compatible API:
   lscribe correct-subs --unit 01 --stage llm --backend claude-cli --model sonnet
   ```
3. Build the time-anchored verbatim transcript (use `--rolling-captions` ONLY for confirmed rolling captions):
   ```bash
   lscribe transcript --unit 01
   ```
4. Never modify `media/subs.raw.srt`. Update `Editorial status` in `media/transcript.md` after Curator review.

### Phase 3: Curation & Authoring (`notes/content.tex`)
Delegate to `lecture-curator` (`agents/lecture-curator.md`) for triage, then `lecture-writer` (`agents/lecture-writer.md`) for authoring:
- Verify the actual instructor name from official schedule/materials; attribute personal views by name (never "讲者"/"演讲者" or generic "the speaker").
- Place every distinct content-bearing figure once via `\lecturefig[width]{filename}{content-specific caption}`.
- Never put figures inside `importantbox`, `knowledgebox`, or `warningbox`; never dump 3+ consecutive figures without substantive prose.
- Follow display math immediately with a symbol-definition list; give every `lstlisting` a descriptive `caption`.
- Cite every lecture-mentioned or slide-cited paper at first appearance using `\footnote{Author et al., Year. \emph{Title}. Venue. \href{https://...}{arXiv:...}.}`. Clearly label non-lecture background works under `\subsection{拓展阅读}` / `\subsection{Further Reading}`.
- End every major `\section` with `\subsection{本章小结}` (zh) or `\subsection{Section Summary}` (en), and conclude with `\section{总结与延伸}` (zh) or `\section{Synthesis and Extensions}` (en).

### Phase 4: Build, Deterministic Quality Gate & Independent Critic Review
1. Assemble bilingual wrapper and run isolated two-pass XeLaTeX build (`notes.pdf` synced to unit root; build logs stay in `audit/build/`):
   ```bash
   lscribe build --unit 01
   ```
2. Run deterministic quality gate + online citation verification + render Critic visual review PNGs:
   ```bash
   lscribe gate --unit 01 --verify-citations --render-review-pages
   ```
3. Launch the independent **`lecture-critic`** subagent (`agents/lecture-critic.md`) in a fresh context to inspect `sources/`, `media/transcript.md` (if present), `notes/content.tex`, and the rendered PNG pages in `audit/build/review_pages/`, recording the verdict in `audit/review.json`. Fix any flagged defects and re-run `lscribe build` + `lscribe gate` until 100% green.
