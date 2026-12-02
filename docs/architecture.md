# Architecture & Four-Layer Isolation (`Lecture-Scribe`)

`Lecture-Scribe` splits note production into two decoupled layers:

1. **Deterministic Core Engine (`src/lecture_scribe/`)**: Pure Python, cross-platform CLI (`lscribe`) handling source acquisition, slide overlay detection, hardware-adaptive OpenAI-Whisper, 3-layer subtitle correction, bilingual LaTeX assembly, isolated XeLaTeX compilation, and declarative quality gates.
2. **Cross-Agent Protocol (`skills/`)**: Standard `SKILL.md` and Curator / Writer / Critic role contracts compatible with Claude Code, Antigravity, Codex, Cursor, or human authors.

## Four Evidence Modes
- **M1 (Materials + Video)**: Official slides/code establish structure and figures; `media/transcript.md` fills in spoken explanations, critiques, and Q&A.
- **M2 (Video-Less Materials + Papers)**: Official slides/notes establish structure; `sources/readings/` (syllabus papers and slide-cited papers) anchor rigorous derivations and quantitative tables without inventing spoken quotes.
- **M3 (Video Only)**: High-accuracy transcript + manually curated single frames (`lscribe capture-frame`).
- **M4 (Code / Notebook Driven)**: Real source slices pinned to git commit hash or Jupyter cell outputs.

## Four-Layer Unit Directory Standard
- Unit root: `unit.yaml` + final readable `notes.pdf`
- `notes/`: `notes.tex`, `content.tex`, `figures/` + `figures/manifest.json`
- `sources/`: raw slides/scripts/notebooks/code snippets + `readings/` + `sources/manifest.json`
- `media/`: `video.mp4`, `audio.wav`, `subs.raw.srt` (read-only), `subs.corrected.srt`, `transcript.md` (**omitted when no video source exists**)
- `audit/`: `rebuild.json`, `transcript_review.json`, `coverage.json`, `references.json`, `review.json`, and `build/` (XeLaTeX `.aux/.log/.out/.toc` + Critic visual review PNGs)
