# Lecture-Scribe CLI Reference (`lscribe` / `lecture-scribe`)

## Typical Course Workflow

```bash
# 1. Initialize a course repository (any source_lang / target_lang ISO code)
lscribe init cs-course --title "Frontier ML Systems" --source-lang en --target-lang zh
cd cs-course

# 2. Add a lecture incrementally (video optional)
lscribe add-unit --id 01 --title "Attention and Memory Hierarchy" \
  --instructor "Ada Lovelace" --date 2026-09-15 --tags math_heavy \
  --pdf-slide https://example.edu/slides/lec01.pdf --paper 2205.14135

# 3. Extract official figures & index discovered papers
lscribe extract --unit 01

# 4. (Video courses only) Subtitles / local Whisper -> terminology fix -> transcript
lscribe transcribe --unit 01 --whisper-model auto
lscribe correct-subs --unit 01 --stage glossary
# Optional semantic LLM pass:
# lscribe correct-subs --unit 01 --stage llm --backend claude-cli --model sonnet
lscribe transcript --unit 01

# 5. After authoring notes/content.tex: assemble, compile, and verify
lscribe build --unit 01 --sync-pdfs
lscribe gate --unit 01 --verify-citations --render-review-pages
```

## Subcommands

| Command | Description |
| :--- | :--- |
| `lscribe init <dir>` | Create `course.yaml`, `glossary.json`, `.gitignore`, and `units/` (supports `--cover-policy auto\|video\|slide\|none`; `auto` uses YouTube/Bilibili thumbnails for video courses and omits covers by default for video-less courses) |
| `lscribe add-unit` | Add a new lecture unit with 4-layer isolation (`--date` prefers actual lecture date; `media/` created only when `--video` is set) |
| `lscribe extract` | Run multimodal source adapters (with collision-free prefixes for multi-deck PDF slides), fetch YouTube/Bilibili video covers & metadata, collapse overlays, compute SHA-256 manifests, discover papers |
| `lscribe rebuild` | Reproduce official figures from upstream sources (`rebuild_only` copyright mode) |
| `lscribe transcribe` | Fetch CC/auto subtitles or transcribe locally via hardware-adaptive OpenAI-Whisper |
| `lscribe correct-subs` | Run course glossary replacement (`--stage glossary`) and/or pluggable LLM correction (`--stage llm`) |
| `lscribe transcript` | Merge SRT into time-anchored `media/transcript.md` (`--rolling-captions` optional) |
| `lscribe capture-frame` | Capture a single manually reviewed video frame (fallback when no official slides exist) |
| `lscribe build` | Assemble `notes/notes.tex`, run isolated two-pass XeLaTeX into `audit/build/`, copy `notes.pdf` to unit root |
| `lscribe gate` | Run declarative quality gate, optional `--verify-citations`, and `--render-review-pages` for Critic audit |
| `lscribe sync-pdfs` | Collect all compiled unit `notes.pdf` files into course-root `pdfs/` |
