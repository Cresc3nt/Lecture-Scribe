# Windows 环境配置教程（`lecture-scribe`）

[English](windows.md) | 中文版

`lecture-scribe` 核心引擎为 100% 纯 Python 实现（底层采用 `PyMuPDF` 与 `Pillow` 预编译包），因此在 Windows 10/11 上**完全不需要**安装 Bash、Poppler、ImageMagick 或 `curl`。

制作纯资料课程笔记只需安装 **Python + XeLaTeX**；只有处理视频与本地 Whisper 转写时才额外需要 `ffmpeg`。

---

## 1. 安装系统依赖（Windows 10 / 11 PowerShell）

打开 **Windows Terminal / PowerShell**：

### 1.1 开启终端 UTF-8（建议）
```powershell
chcp 65001
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
```

### 1.2 安装 Python 3.10+（推荐 `uv`）
**方案 A：使用 `uv`（推荐，速度快且环境隔离干净）**
```powershell
winget install --id=astral-sh.uv -e
uv python install 3.12
```

**方案 B：官方 Python 安装包**
```powershell
winget install --id=Python.Python.3.12 -e
```

### 1.3 安装 XeLaTeX 排版环境
**方案 A：TeX Live Windows（推荐，内置 `fandol` 中文字体，三端 PDF 排版完全一致）**
```powershell
winget install --id=TeXLive.TeXLive -e
```
> 安装完成后请重新打开终端，确保 `xelatex` 已进入 `PATH`。

**方案 B：MiKTeX（轻量按需下载宏包）**
```powershell
winget install --id=MiKTeX.MiKTeX -e
```
安装后打开 **MiKTeX Console** → **Settings** → 将自动装包设为 **"Always install missing packages on-the-fly"**，首次编译时会自动拉取 `ctex`、`fandol`、`tcolorbox`、`listings` 等宏包。

### 1.4 安装 `ffmpeg`（仅视频 / Whisper 课程需要）
如果你只处理无视频的课件、Notebook、论文和代码，可直接跳过此步：
```powershell
winget install --id=Gyan.FFmpeg -e
```

---

## 2. 安装 `lecture-scribe`

### 轻量核心版（纯课件 / Notebook / 网页讲义 / 论文）
```powershell
uv venv .venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -e .
```

### 完整媒体版（含 `yt-dlp`、`openai-whisper`、PyTorch）
- **有 NVIDIA 显卡（CUDA 12.4 —— 自动解锁 Whisper `large-v3` / `large-v3-turbo`）**：
  ```powershell
  uv pip install torch --index-url https://download.pytorch.org/whl/cu124
  uv pip install -e ".[media]"
  ```
- **仅 CPU 环境**：
  ```powershell
  uv pip install -e ".[media]"
  ```

---

## 3. 验证安装

```powershell
lscribe --version
xelatex --version
ffmpeg -version   # 仅视频课程需要
```

### Windows 实用提示
- **中文路径与反斜杠**：`lecture-scribe` 已在底层统一输出 POSIX `/` 路径给 XeLaTeX，但仍建议将课程仓库放在无空格的纯英文路径下（例如 `D:\courses\cs336`）以获得最佳编译稳定性。
- **WSL2 用户**：若习惯在 WSL2 Ubuntu 中开发，请直接参考 [linux_zh.md](linux_zh.md)。
