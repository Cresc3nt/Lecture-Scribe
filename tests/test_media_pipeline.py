"""Tests for hardware-adaptive Whisper selection, 3-layer SRT correction, and transcript building."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lecture_scribe.media.glossary import apply_glossary_to_srt, build_whisper_prompt
from lecture_scribe.media.llm_correct import group_cues_into_segments
from lecture_scribe.media.srt import SrtCue, clean_auto_subtitles, write_srt_file
from lecture_scribe.media.transcript import build_transcript_markdown, deduplicate_cues, merge_cues_to_paragraphs
from lecture_scribe.media.whisper_runner import HardwareProfile, select_whisper_plan
from lecture_scribe.utils import write_json


class MediaPipelineTests(unittest.TestCase):
    def test_whisper_hardware_tiering(self) -> None:
        gpu24 = HardwareProfile("Linux", "cuda", 24.0, 64.0, "RTX 4090")
        self.assertEqual(select_whisper_plan(gpu24, source_lang="en").model, "large-v3")

        gpu8 = HardwareProfile("Windows", "cuda", 8.0, 32.0, "RTX 4060")
        self.assertEqual(select_whisper_plan(gpu8, source_lang="zh").model, "large-v3-turbo")

        mac = HardwareProfile("Darwin", "mps", 0.0, 24.0, "Apple Silicon MPS")
        self.assertEqual(select_whisper_plan(mac, source_lang="en").model, "medium.en")
        self.assertEqual(select_whisper_plan(mac, source_lang="zh").model, "medium")

        low_cpu = HardwareProfile("Windows", "cpu", 0.0, 8.0)
        self.assertEqual(select_whisper_plan(low_cpu, source_lang="zh").model, "small")

    def test_auto_whisper_prompt_synthesis(self) -> None:
        prompt = build_whisper_prompt(
            course_title="CS336 Spring 2026",
            unit_title="Kernels and Triton",
            instructor="Percy Liang",
            source_texts=["FlashAttention uses SRAM tiling and HBM bandwidth optimization with Triton and PyTorch."],
        )
        self.assertIn("FlashAttention", prompt)
        self.assertIn("SRAM", prompt)
        self.assertIn("Percy Liang", prompt)

    def test_glossary_correction_en_and_zh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_srt = root / "raw.srt"
            out_srt = root / "corrected.srt"
            gloss = root / "glossary.json"

            write_srt_file(
                raw_srt,
                [
                    SrtCue(1, 0, 3000, "We use B P E and Tri ton for kernel fusion."),
                    SrtCue(2, 3000, 6000, "这一步我们通过算子融和减少显存读写。"),
                ],
            )
            write_json(gloss, {"B P E": "BPE", "Tri ton": "Triton", "算子融和": "算子融合"})

            cues, edits = apply_glossary_to_srt(raw_srt, gloss, out_srt)
            self.assertEqual(cues[0].text, "We use BPE and Triton for kernel fusion.")
            self.assertEqual(cues[1].text, "这一步我们通过算子融合减少显存读写。")
            self.assertEqual(len(edits), 3)

    def test_spoken_repetition_preserved_and_rolling_captions_optional(self) -> None:
        cues = [
            SrtCue(1, 1000, 3000, "learning, learning, learning,"),
            SrtCue(2, 3000, 5000, "learning, learning,"),
        ]
        kept, dup, trimmed = deduplicate_cues(cues, rolling_captions=False)
        self.assertEqual((len(kept), dup, trimmed), (2, 0, 0))
        paras = merge_cues_to_paragraphs(kept)
        self.assertEqual(paras[0][2].count("learning,"), 5)

        rolling = [
            SrtCue(1, 0, 2000, "this is a rolling caption"),
            SrtCue(2, 2000, 4000, "rolling caption with new words"),
        ]
        kept_r, _, trimmed_r = deduplicate_cues(rolling, rolling_captions=True)
        self.assertEqual(trimmed_r, 1)
        self.assertEqual(" ".join(c.text for c in kept_r), "this is a rolling caption with new words")

    def test_auto_sub_cleaning_and_segment_grouping(self) -> None:
        dirty = [
            SrtCue(1, 0, 1000, "Hello"),
            SrtCue(2, 500, 1500, "Hello world."),
            SrtCue(3, 1500, 2000, "Hello world."),
        ]
        cleaned, removed = clean_auto_subtitles(dirty)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned[0].text, "Hello world.")
        self.assertEqual(removed, 2)

        segs = group_cues_into_segments(
            [SrtCue(i, i * 5000, (i + 1) * 5000, f"Sentence {i}.") for i in range(1, 35)],
            segment_seconds=90.0,
        )
        self.assertGreaterEqual(len(segs), 2)
        self.assertEqual(sum(len(s) for s in segs), 34)

    def test_transcript_markdown_zh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            srt = root / "zh.srt"
            md = root / "transcript.md"
            write_srt_file(
                srt,
                [
                    SrtCue(1, 0, 4000, "今天我们讲解操作系统中的并发与锁机制。"),
                    SrtCue(2, 15000, 20000, "首先看原子指令如何实现自旋锁。"),
                ],
            )
            stats = build_transcript_markdown(srt, md, title="OS 课程", source_lang="zh")
            self.assertEqual(stats.paragraphs, 2)
            self.assertGreater(stats.cjk_count, 20)
            self.assertGreater(stats.effective_units, 10)


if __name__ == "__main__":
    unittest.main()
