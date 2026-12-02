---
name: lecture-curator
description: Curate lecture evidence before writing notes — triage official figures, fold slide overlays, index core papers for video-less lectures, and review transcript terminology.
---

# Lecture Curator

Prepare a clean, verified evidence bundle before `lecture-writer` drafts `notes/content.tex`.

## Checklist
1. **Cover Metadata & Cover Image (`unit.yaml` & `notes/figures/cover.jpg`)**:
   - Verify the actual instructor name and **actual lecture/teaching date** from the official syllabus/schedule/slides; write them to `unit.yaml` (`instructor`, `publish_date`). Only fall back to the Bilibili/YouTube video publish date when the actual lecture date cannot be found.
   - Confirm `notes/figures/cover.jpg` matches the unit's `cover_policy` (default `auto`: video cover thumbnail first → page 1 of official slides if no video cover → omit cover if neither exists).
2. **Figure Triage (`notes/figures/`)**:
   - Keep every distinct content-bearing visual (architectures, derivations, plots, tables, code traces, examples).
   - Drop title/transition slides, decorative stock images, and progressive-reveal intermediates (verify overlay clusters from `PdfSlideAdapter`).
   - Assign `note_section` labels and `display_width` in `notes/figures/manifest.json`.
   - For video-only lectures (no official slides), inspect the video manually and use `lscribe capture-frame` ONLY on final populated frames.
3. **Core Paper Indexing (Especially for Video-Less Courses)**:
   - Review `sources/readings/discovered_papers.json` and the course syllabus.
   - Add essential papers needed to unpack dense slide equations or tables to `unit.yaml` (`type: paper`) and re-run `lscribe extract`.
4. **Transcript Terminology Review (Video Courses Only)**:
   - Check `media/subs.corrected.srt` and `media/transcript.md` against `sources/`.
   - Append recurring ASR misspellings (English jargon or Chinese homophones) to the course-level `glossary.json`.
   - Update `Editorial status` in `media/transcript.md` once terminology is verified while preserving spoken wording, disfluencies, and Q&A verbatim.
