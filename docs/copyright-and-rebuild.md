# Copyright Compliance & Reproducible Rebuild Mode

`lecture-scribe` cleanly separates **open-source tooling** (MIT) from **course content licensing**:

1. **`self_contained`** (for CC-BY, MIT, or openly licensed course assets):
   - Extracted official figures in `units/*/notes/figures/` and compiled `notes.pdf` can be committed directly to the course repository.
   - `units/*/media/*.mp4`, `*.wav`, and `units/*/audit/build/` remain excluded via `.gitignore`.

2. **`rebuild_only`** (for courses whose raw slides/images are licensed for personal study only):
   - Configure `license_policy: rebuild_only` in `course.yaml` (or pass `--license-policy rebuild_only` to `lscribe init`).
   - `.gitignore` automatically excludes raw third-party PDFs and `notes/figures/official_*`.
   - The repository publishes ONLY original authored `notes/content.tex`, `unit.yaml`, and reproducible manifests (`audit/rebuild.json` / `notes/figures/manifest.json` with SHA-256 digests).
   - Anyone cloning the repository reproduces the full figure set and identical PDF locally with:
     ```bash
     lscribe rebuild --unit 01
     lscribe build --unit 01
     ```
