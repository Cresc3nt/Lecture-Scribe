# macOS 环境配置教程（`lecture-scribe`）

[English](macos.md) | 中文版

完整支持 **Apple Silicon (M1–M4)** 与 **Intel** 芯片。底层基于 `PyMuPDF` 与 `Pillow`，无需单独安装 Poppler 或 ImageMagick。

---

## 1. 安装系统依赖（Homebrew）

### 1.1 安装 Python 3.10+（推荐 `uv`）
```bash
brew install uv
uv python install 3.12
```

### 1.2 安装 XeLaTeX
**方案 A：完整版 MacTeX（省心，无缺包烦恼）**
```bash
brew install --cask mactex-no-gui
```

**方案 B：轻量版 BasicTeX（约 100 MB + 按需安装核心宏包）**
```bash
brew install --cask basictex
eval "$(/usr/libexec/path_helper)"
sudo tlmgr update --self
sudo tlmgr install xetex ctex fandol xecjk tcolorbox environ trimspaces \
  listings hyperref booktabs tabularx caption subcaption float pgf pgfplots etoolbox
```

### 1.3 安装 `ffmpeg`（仅视频 / Whisper 课程需要）
纯资料无视频课程可跳过：
```bash
brew install ffmpeg
```

---

## 2. 安装 `lecture-scribe`

### 轻量核心版
```bash
uv venv .venv --python 3.12
source .venv/bin/activate
uv pip install -e .
```

### 完整媒体版（视频 + 本地 OpenAI-Whisper）
```bash
uv pip install -e ".[media]"
```

> **Apple Silicon (M1–M4) 运行 Whisper 说明**：`lscribe transcribe --whisper-model auto` 默认推荐 `medium`（纯英文课为 `medium.en`），并内置 MPS 兼容性安全回退机制（若当前 PyTorch 版本的 MPS 算子不支持某项操作，自动无缝回退至多核 CPU `fp32`，不崩溃）。24 GB 以上统一内存的 Mac 也可手动指定 `--whisper-model large-v3-turbo --device cpu` 获取更高精度。

---

## 3. 验证安装

```bash
lscribe --version
xelatex --version
ffmpeg -version   # 仅视频课程需要
```
