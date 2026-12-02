# Linux 环境配置教程（`lecture-scribe`）

[English](linux.md) | 中文版

支持桌面端与无头 GPU 服务器（Ubuntu/Debian、Fedora/RHEL、Arch Linux、WSL2）。

---

## 1. 安装系统依赖

### Ubuntu / Debian（含 WSL2）
```bash
sudo apt-get update
# 精简必需的 XeLaTeX + 中文 fandol 字体 + 学术宏包（无需安装 5 GB 完整版 TeX Live）
sudo apt-get install -y --no-install-recommends \
  texlive-xetex texlive-lang-chinese texlive-latex-extra \
  texlive-science texlive-pictures fonts-fandol

# 仅视频 / Whisper 课程需要：
sudo apt-get install -y ffmpeg
```

### Fedora / RHEL
```bash
sudo dnf install -y texlive-xetex texlive-ctex texlive-fandol \
  texlive-tcolorbox texlive-listings texlive-booktabs texlive-pgfplots

# 仅视频 / Whisper 课程需要（需启用 RPM Fusion）：
sudo dnf install -y ffmpeg
```

### Arch Linux
```bash
sudo pacman -S --needed texlive-xetex texlive-langchinese texlive-latexextra texlive-pictures

# 仅视频 / Whisper 课程需要：
sudo pacman -S --needed ffmpeg
```

---

## 2. 安装 Python 与 `lecture-scribe`

推荐使用 [`uv`](https://docs.astral.sh/uv/)（也可使用 `python3 -m venv` 或 Conda）：
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv venv .venv --python 3.12
source .venv/bin/activate
```

### 轻量核心版（无视频纯资料课程）
```bash
uv pip install -e .
```

### 完整媒体版（视频 + 本地 OpenAI-Whisper）
- **NVIDIA GPU 服务器 / 主机（以 CUDA 12.4 为例，自动解锁 `large-v3` / `large-v3-turbo`）**：
  ```bash
  uv pip install torch --index-url https://download.pytorch.org/whl/cu124
  uv pip install -e ".[media]"
  ```
- **纯 CPU 环境**：
  ```bash
  uv pip install -e ".[media]"
  ```

---

## 3. 验证安装

```bash
lscribe --version
xelatex --version
ffmpeg -version   # 仅视频课程需要
```
