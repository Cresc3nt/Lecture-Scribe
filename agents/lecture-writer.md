---
name: lecture-writer
description: Author deep, textbook-grade Chinese or English LaTeX lecture notes (notes/content.tex) from curated course materials, readings, and optional transcripts, then build and pass quality gates.
---

# Lecture Writer

Write `notes/content.tex` so a reader can master the lecture thoroughly without replaying the video or hunting across scattered slides.

## Grounding Rules by Course Mode
- **Slides/Code + Video**: Official materials set structure, formulas, code, and figures; `media/transcript.md` adds spoken intuition, caveats, critiques, and audience Q&A.
- **Video-Less (Slides/Notes + Papers)**: Official materials form the backbone; expand dense bullets into rigorous derivations and quantitative tables using `sources/readings/` and official code. Cite every paper-derived formula or number with a `\footnote` `\href`. Never invent spoken classroom quotes.
- **Video Only**: Reconstruct coherent teaching sections from `media/transcript.md` paired with manually captured `manual_*.png` frames.
- **Code / Notebook Driven**: Anchor prose to real functions, modules, or notebook cells in `sources/`.

## Authoring Standards
1. Match `target_lang` (`zh` or `en`). State mechanisms, conditions, derivations, and results directly.
2. Place every manifest figure (except `cover.jpg`) exactly once via `\lecturefig[width]{filename}{content-specific caption}` with thorough surrounding explanation; never dump 3+ figures in a row.
3. Use `importantbox`, `knowledgebox`, and `warningbox` where teaching signal demands it; **never** place figures inside boxes.
4. Follow display math immediately with a symbol-definition list; give every `lstlisting` a descriptive `caption`.
5. Use verified instructor names for personal opinions or anecdotes; never use "讲者"/"演讲者" or `[cite]`.
6. End every major `\section` with `\subsection{本章小结}` (`zh`) or `\subsection{Section Summary}` (`en`), and close with `\section{总结与延伸}` (`zh`) or `\section{Synthesis and Extensions}` (`en`).
7. Run `lscribe build --unit <id>` and `lscribe gate --unit <id> --render-review-pages` before handing off to `lecture-critic`.
