# lecture-scribe

**English** | [中文文档](README_zh.md)

**Turn open frontier CS courses into structured, textbook-grade LaTeX / PDF scribe notes.**

`lecture-scribe` is an AI Agent plugin and lightweight CLI workflow that helps you follow open computer science courses — live or archived, with or without recordings, in any language — and build clean study notes you can actually revisit.

---

## What It Helps You Do

- **Keep every lecture organized** — Whether a course publishes videos or only course materials, each lecture is collected into one clean, reproducible folder.
- **Follow live semester courses effortlessly** — Add new lectures incrementally as they drop while keeping shared terminology and consistent formatting across the whole course.
- **Study in your preferred language** — Works across course languages and note languages, with local OpenAI-Whisper transcription and terminology correction when recordings lack clean subtitles.
- **Skip shallow summaries** — Rebuilds coherent teaching flow with verified derivations, diagrams, and citations, then runs automated checks plus an independent reviewer pass on the finished PDF.

---

## Recommended Usage (With an AI Agent)

The easiest way to use `lecture-scribe` is inside a coding agent such as **Antigravity**, **Claude Code**, **Codex**, or **Cursor**.

1. Install the Python package (below).
2. Load this repository as a **Plugin** (Antigravity / Claude Code) or copy `skills/lecture-scribe/` into your agent's skills directory (Codex / Cursor).
3. Send your agent a course or lecture link and tell it what you want:

> *"Use lecture-scribe to organize this lecture into Chinese LaTeX/PDF notes."*
>
> *"This frontier course doesn't post videos — use lecture-scribe to turn its slides and syllabus readings into complete English scribe notes."*
>
> *"Lecture 05 just came out. Add it to this course repo, build `notes.pdf`, and run the independent critic review."*

---

## Workflow at a Glance

```text
1. Collect    -> Gather official materials, references, and optional recordings/transcripts
2. Curate     -> Select content-bearing figures and verify technical terminology
3. Author     -> Write structured LaTeX notes and compile notes.pdf
4. Review     -> Pass deterministic quality checks and an independent Critic review
```

---

## Prerequisites & Installation

Install the following tools first (see platform guides for exact commands):

| Tool | Required? | Purpose |
| :--- | :---: | :--- |
| **Python 3.10+** | Required | Runs the `lscribe` CLI |
| **XeLaTeX** (TeX Live / MacTeX / MiKTeX) | Required | Compiles LaTeX notes into PDF |
| **ffmpeg** | Video courses only | Audio decoding for local Whisper |

Platform setup guides:
- **Windows**: [docs/setup/windows.md](docs/setup/windows.md)
- **macOS**: [docs/setup/macos.md](docs/setup/macos.md)
- **Linux**: [docs/setup/linux.md](docs/setup/linux.md)

Then install `lecture-scribe`:

```bash
git clone https://github.com/Cresc3nt/lecture-scribe.git
cd lecture-scribe

# Core install (works for all non-video courses)
pip install -e .

# Optional: add video download & local OpenAI-Whisper support
pip install -e ".[media]"
```

Prefer running commands manually instead of through an agent? See the [CLI Reference](docs/cli.md).

---

## Output Layout

Open any lecture folder and `notes.pdf` is right at the top — source notes, media files, and build artifacts stay cleanly separated:

```text
units/01_attention_memory/
├── unit.yaml        # Lecture metadata and sources
├── notes.pdf        # Final readable PDF
├── notes/           # LaTeX source and curated figures
├── sources/         # Official materials and core readings
├── media/           # Video, audio, subtitles, transcript (only created when a video exists)
└── audit/           # Quality records, rebuild metadata, and LaTeX build intermediates
```

---

## Further Reading

- Setup Guides: [Windows](docs/setup/windows.md) · [macOS](docs/setup/macos.md) · [Linux](docs/setup/linux.md)
- [CLI Reference](docs/cli.md)
- [Architecture & Course Modes](docs/architecture.md)
- [Quality Gate Rules](docs/quality-gate.md)
- [Copyright & Reproducible Rebuild Mode](docs/copyright-and-rebuild.md)

## License

MIT License — see [LICENSE](LICENSE).
