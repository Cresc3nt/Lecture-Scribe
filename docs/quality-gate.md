# Declarative Quality Gate (`lscribe gate`)

The quality gate validates structural provenance, anti-laziness prose depth, typography, and compilation cleanliness across both Chinese (`zh`) and English (`en`) targets, with or without lecture videos.

## Unified Effective Units
To work consistently across `zh`, `en`, and `mixed` courses:
- `effective_units = latin_words + round(cjk_chars / 1.6)`
- When `media/transcript.md` exists, `output_units / transcript_units` must exceed `min_transcript_ratio` (default `0.30`, corresponding to ~`0.48` CJK chars per English transcript word).
- For video-less units (M2), `min_output_units`, `min_units_per_figure` (for figure-rich units), and 100% `required_sections` + `figures/manifest.json` coverage ensure deep, non-superficial expansion.

## Customizing Thresholds
Override any `GatePolicy` field in `course.yaml` (`defaults.quality_overrides`) or `unit.yaml` (`quality_overrides`):
```yaml
quality_overrides:
  min_output_units: 3500
  min_boxes: 6
  min_footnotes: 5
  max_consecutive_figs: 2
```

## Profile Tags (`unit.yaml`)
- `code_heavy`: enforces `>= 3` `lstlisting` blocks, all with descriptive `caption`.
- `math_heavy`: enforces `>= 4` display math blocks.
- `guest_talk`: relaxes minimum footnote count to `3`.
