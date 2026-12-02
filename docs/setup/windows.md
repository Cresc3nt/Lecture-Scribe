# Windows Setup Guide (`Lecture-Scribe`)

English | [中文版](windows_zh.md)

`Lecture-Scribe` is 100% pure Python (using `PyMuPDF` and `Pillow` pre-built wheels), so you do **not** need Bash, Poppler, ImageMagick, or `curl` binaries on Windows 10/11.

Only two system tools are required for core LaTeX notes (and `ffmpeg` only if you transcribe lecture videos).

---

## 1. Prerequisites (Windows 10 / 11 PowerShell)

Open **PowerShell** (Windows Terminal recommended):

### 1.1 Enable UTF-8 & Long Paths (Recommended once)
```powershell
# Use UTF-8 in the current PowerShell session
chcp 65001
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
```

### 1.2 Install Python 3.10+ (via `uv` or Miniconda)
**Option A: `uv` (Recommended — fast & zero PATH headaches)**
```powershell
winget install --id=astral-sh.uv -e
uv python install 3.12
```

**Option B: Standard Python**
```powershell
winget install --id=Python.Python.3.12 -e
```

### 1.3 Install XeLaTeX (for PDF compilation)
**Option A: TeX Live for Windows (Recommended — identical `fandol` CJK fonts as Linux/macOS)**
```powershell
winget install --id=TeXLive.TeXLive -e
```
> Restart your terminal after TeX Live completes so `xelatex` is added to `PATH`.

**Option B: MiKTeX (Lightweight on-demand package installer)**
```powershell
winget install --id=MiKTeX.MiKTeX -e
```
Open **MiKTeX Console** → **Settings** → set *"Always install missing packages on-the-fly"* so `ctex`, `fandol`, `tcolorbox`, `listings`, and `pgfplots` download automatically on first build.

### 1.4 Install `ffmpeg` (Video / Whisper Courses Only)
Skip this step if you only build notes from slides, notebooks, code, or papers!
```powershell
winget install --id=Gyan.FFmpeg -e
```

---

## 2. Install `Lecture-Scribe`

### Core Install (Slides / Notebooks / Web Docs / Papers — Lightweight)
```powershell
uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -e .
# Or after PyPI release: uv pip install Lecture-Scribe
```

### Full Media Install (Adds `yt-dlp`, `openai-whisper`, and PyTorch)
- **With an NVIDIA GPU (CUDA 12.4 — enables Whisper `large-v3` / `large-v3-turbo`)**:
  ```powershell
  uv pip install torch --index-url https://download.pytorch.org/whl/cu124
  uv pip install -e ".[media]"
  ```
- **CPU-only Windows machine**:
  ```powershell
  uv pip install -e ".[media]"
  ```

---

## 3. Verify Installation

```powershell
lscribe --version
xelatex --version
ffmpeg -version   # only needed if you process videos
```

### Common Windows Tips
- **Antivirus / Windows Defender**: Exclude your course workspace `audit/build/` folder if `xelatex` compiles slowly.
- **WSL2 users**: If you prefer WSL2 Ubuntu, follow [linux.md](linux.md) directly.
