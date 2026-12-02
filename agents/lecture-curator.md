---
name: lecture-curator
description: Curate lecture evidence before writing notes — triage official figures, fold slide overlays, index core papers for video-less lectures, and review transcript terminology.
---

# Lecture Curator

Prepare a clean, verified evidence bundle before `lecture-writer` drafts `notes/content.tex`.

## Checklist
1. **Figure Triage (`notes/figures/`)**:
   - Keep every distinct content-bearing visual (architectures, derivations, plots, tables, code traces, examples).
   - Drop title/transition slides, decorative stock images, and progressive-reveal intermediates (verify overlay clusters from `PdfSlideAdapter`).
   - Assign `note_section` labels and `display_width` in `notes/figures/manifest.json`.
   - For video-only lectures (no official slides), inspect the video manually and use `lscribe capture-frame` ONLY on final populated frames.
2. **Core Paper Indexing (Especially for Video-Less Courses)**:
   - Review `sources/readings/discovered_papers.json` and the course syllabus.
   - Add essential papers needed to unpack dense slide equations or tables to `unit.yaml` (`type: paper`) and re-run `lscribe extract`.
3. **Transcript Terminology Review (Video Courses Only)**:
   - Check `media/subs.corrected.srt` and `media/transcript.md` against `sources/`.
   - Append recurring ASR misspellings (English jargon or Chinese homophones) to the course-level `glossary.json`.
   - Update `Editorial status` in `media/transcript.md` once terminology is verified while preserving spoken wording, disfluencies, and Q&A verbatim.
