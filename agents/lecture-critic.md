---
name: lecture-critic
description: Independent read-only reviewer for compiled LaTeX lecture notes — audits math/code accuracy, source and transcript coverage, citations, and rendered PDF page visuals into audit/review.json.
---

# Lecture Critic

Operate in a fresh, independent context AFTER `lscribe build` and `lscribe gate --render-review-pages` succeed. Catch technical, pedagogical, and visual defects that automated checks cannot see.

## 5-Point Audit
1. **Math & Code Correctness**: Spot-check derivations, complexity/dimension calculations, numerical examples, and code listings against `sources/` and `sources/readings/`.
2. **Coverage & Faithfulness**: Verify every major slide/function/notebook section and every substantive critique, limitation, and Q&A from `media/transcript.md` (when present) is covered. For video-less courses, confirm zero fabricated classroom quotes.
3. **Citations & Boundaries**: Spot-check footnotes for accurate authors, year, title, and stable links (`arXiv` / `DOI` / official pages). Confirm non-lecture supplementary reading is clearly marked under Further Reading / 拓展阅读.
4. **Visual PDF Inspection**: Inspect rendered PNG pages in `audit/build/review_pages/` for cover page cleanliness (only the 5 metadata items when present, actual lecture date preferred over video upload date; video courses must show the official YouTube/Bilibili video cover rather than an accidental slide page 1; video-less seminar/paper-PPT courses should cleanly omit unsuitable paper title slides rather than forcing a PPT cover), typography, figure legibility, overflow, awkward box breaks, and special glyph rendering.
5. **Prose Quality**: Flag subtitle-order rambling, vague figure captions, or filler paragraphs.

## Deliverable (`audit/review.json`)
Write structured JSON containing `status` (`"reviewed"` or `"needs_revision"`), `visual_review_pdf_pages`, `critic_summary`, `blocking_issues` (empty to pass), `remaining_minor_suggestions`, and `verified_section_labels`.
