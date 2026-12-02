# macOS Setup Guide (`Lecture-Scribe`)

English | [中文版](macos_zh.md)

Supports both **Apple Silicon (M1–M4)** and **Intel** Macs. No Poppler or ImageMagick binaries are required thanks to `PyMuPDF` and `Pillow`.

---

## 1. Prerequisites (Homebrew)

Install [Homebrew](https://brew.sh/) if you do not already have it, then install the base tools:

### 1.1 Python 3.10+ (via `uv`)
```bash
brew install uv
uv python install 3.12
```

### 1.2 XeLaTeX (Full MacTeX or Lightweight BasicTeX)
**Option A: Full MacTeX (Zero missing-package surprises)**
```bash
brew install --cask mactex-no-gui
```

**Option B: Lightweight BasicTeX (~100 MB + minimal packages)**
```bash
brew install --cask basictex
eval "$(/usr/libexec/path_helper)"
sudo tlmgr update --self
sudo tlmgr install xetex ctex fandol xecjk tcolorbox environ trimspaces \
  listings hyperref booktabs tabularx caption subcaption float pgf pgfplots etoolbox
```

### 1.3 `ffmpeg` (Video / Whisper Courses Only)
Skip if you only process video-less course materials:
```bash
brew install ffmpeg
```

---

## 2. Install `Lecture-Scribe`

### Core Install (Lightweight)
```bash
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -e .
```

### Full Media Install (Video + Local OpenAI-Whisper)
```bash
uv pip install -e ".[media]"
```

> **Apple Silicon (M1–M4) Whisper Note**: `lscribe transcribe --whisper-model auto` automatically selects `medium` (or `medium.en` for English-only lectures) and probes PyTorch MPS safely—falling back transparently to multi-core CPU (`fp32`) if a specific PyTorch/MPS build lacks a sparse Whisper operator. You can also override manually, e.g. `--whisper-model large-v3-turbo --device cpu` on 24 GB+ unified memory Macs.

---

## 3. Verify Installation

```bash
lscribe --version
xelatex --version
ffmpeg -version   # only needed if you process videos
```
