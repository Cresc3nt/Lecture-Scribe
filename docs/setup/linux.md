# Linux Setup Guide (`Lecture-Scribe`)

English | [中文版](linux_zh.md)

Works on desktop and headless Linux servers (Ubuntu/Debian, Fedora/RHEL, Arch, WSL2).

---

## 1. System Dependencies

### Ubuntu / Debian (including WSL2)
```bash
sudo apt-get update
# Minimal XeLaTeX + Chinese fandol fonts + academic packages (no full 5 GB TeX Live needed!)
sudo apt-get install -y --no-install-recommends \
  texlive-xetex texlive-lang-chinese texlive-latex-extra \
  texlive-science texlive-pictures fonts-fandol

# Video / Whisper courses only:
sudo apt-get install -y ffmpeg
```

### Fedora / RHEL
```bash
sudo dnf install -y texlive-xetex texlive-ctex texlive-fandol \
  texlive-tcolorbox texlive-listings texlive-booktabs texlive-pgfplots

# Video / Whisper courses only (requires RPM Fusion for ffmpeg):
sudo dnf install -y ffmpeg
```

### Arch Linux
```bash
sudo pacman -S --needed texlive-xetex texlive-langchinese texlive-latexextra texlive-pictures

# Video / Whisper courses only:
sudo pacman -S --needed ffmpeg
```

---

## 2. Python & `Lecture-Scribe` Installation

Install [`uv`](https://docs.astral.sh/uv/) (or use `python3 -m venv` / Conda):
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv venv .venv --python 3.12
source .venv/bin/activate
```

### Core Install (Lightweight — Video-Less Courses)
```bash
uv pip install -e .
```

### Full Media Install (Video + Local OpenAI-Whisper)
- **With NVIDIA CUDA GPU (e.g. CUDA 12.4 — unlocks automatic `large-v3` / `large-v3-turbo`)**:
  ```bash
  uv pip install torch --index-url https://download.pytorch.org/whl/cu124
  uv pip install -e ".[media]"
  ```
- **CPU-only Linux server / laptop**:
  ```bash
  uv pip install -e ".[media]"
  ```

---

## 3. Verify Installation

```bash
lscribe --version
xelatex --version
ffmpeg -version   # only needed if you process videos
```
