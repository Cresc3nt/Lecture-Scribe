# Lecture-Scribe

[English](README.md) | **中文文档**

**把公开前沿课变成可精读的讲义，把跟课过程沉淀成自己的知识体系。**

`Lecture-Scribe` 是一个面向开源计算机前沿课程的 AI Agent 插件与轻量工具链。无论课程有没有录像、使用什么语言、是否仍在随学期实时更新，它都能帮你把每节课整理成结构清晰、图文完整、可反复翻阅的 **LaTeX / PDF** 讲义。

---

## 它能帮你做什么

- **散落资料一处收拢**：不管课程有没有视频、资料分散在官网还是仓库，都能自动归档成统一清爽的单讲结构。
- **适合边跟课边增量更新**：专为随学期实时放出的前沿课设计，新课发布后随时追加，整门课保持一致的术语与排版。
- **多语言自由适配**：不限制课程语言与输出语言，配合本地 OpenAI-Whisper 转写与术语校对，轻松跨语种精读好课。
- **拒绝敷衍总结与幻觉**：按教学逻辑重组内容、补全关键推导与文献出处，并在交付前由独立审稿角色复核正文与最终 PDF 排版。

---

## 推荐使用方式（配合 AI Agent）

最顺手的用法是直接装进你常用的 Coding Agent（**Antigravity**、**Claude Code**、**Codex**、**Cursor** 等）：

1. 按下方步骤安装 Python 工具包与基础环境；
2. 将本仓库作为 **Plugin** 加载（Antigravity / Claude Code），或把 `skills/lecture-scribe/` 放到 Agent 的 skills 目录（Codex / Cursor）；
3. 直接把课程链接或本地资料发给 Agent，用自然语言提需求即可：

> *「用 Lecture-Scribe 把这节课整理成中文 LaTeX/PDF 讲义。」*
>
> *「这门前沿课没有公开视频，用 Lecture-Scribe 结合它的课件和阅读清单整理一份完整讲义。」*
>
> *「第 5 讲刚更新，增量加进当前课程仓库，编译 `notes.pdf` 并做一轮独立审稿。」*

---

## 整体流程

```text
1. 收集资料  -> 拉取课程公开资料、关联文献与可选的录像/字幕
2. 策展校对  -> 筛选有教学价值的图表，校正专业术语
3. 撰写编译  -> 按教学脉络撰写 LaTeX 正文并编译出 notes.pdf
4. 质量把关  -> 自动门禁检查 + 独立审稿人复核内容与 PDF 视觉效果
```

---

## 环境准备与安装

使用前请在本地安装以下工具（具体命令见三端配置教程）：

| 工具 | 是否必需 | 说明 |
| :--- | :---: | :--- |
| **Python 3.10+** | 必需 | 运行 `lscribe` 命令行工具 |
| **XeLaTeX**（TeX Live / MacTeX / MiKTeX） | 必需 | 编译 LaTeX 讲义为 PDF |
| **ffmpeg** | 仅视频课程需要 | 本地 Whisper 转写与音视频解码 |

三端环境配置教程：
- **Windows**：[docs/setup/windows_zh.md](docs/setup/windows_zh.md)
- **macOS**：[docs/setup/macos_zh.md](docs/setup/macos_zh.md)
- **Linux**：[docs/setup/linux_zh.md](docs/setup/linux_zh.md)

安装 `Lecture-Scribe`：

```bash
git clone https://github.com/Cresc3nt/Lecture-Scribe.git
cd Lecture-Scribe

# 基础安装（适合所有无视频课程）
pip install -e .

# 可选：如需下载视频或使用本地 OpenAI-Whisper 转写
pip install -e ".[media]"
```

如果想脱离 Agent 手动分步执行或接入 CI，请查看 [命令行手册](docs/cli.md)。

---

## 单讲产出长什么样

笔记源码、媒体文件与编译中间产物严格隔离，点开单讲目录一眼就是最终可读的 `notes.pdf`：

```text
units/01_attention_memory/
├── unit.yaml        # 本讲元信息与资料来源
├── notes.pdf        # 最终成品 PDF，打开即读
├── notes/           # LaTeX 正文源码与精选配图
├── sources/         # 官方课程资料与核心文献
├── media/           # 视频、音频、字幕与逐字稿（无视频课程不创建）
└── audit/           # 质量审计记录、复现清单与 LaTeX 编译中间文件
```

---

## 延伸文档

- 三端安装教程：[Windows](docs/setup/windows_zh.md) · [macOS](docs/setup/macos_zh.md) · [Linux](docs/setup/linux_zh.md)
- [命令行手册（CLI Reference）](docs/cli.md)
- [架构设计与课程模式](docs/architecture.md)
- [质量门禁说明](docs/quality-gate.md)
- [版权合规与本地重建模式](docs/copyright-and-rebuild.md)

## 开源协议

MIT License — 详见 [LICENSE](LICENSE)。
