"""Unit tests for multimodal source adapters (PDF overlay clustering, Py, Notebook, HTML, Code)."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from lecture_scribe.adapters import extract_unit_sources
from lecture_scribe.adapters.pdf_slide import detect_overlay_clusters
from lecture_scribe.adapters.video import (
    extract_bilibili_id,
    extract_youtube_id,
    format_duration,
    parse_video_publish_date,
)
from lecture_scribe.pdf_backend import PdfPageInfo
from lecture_scribe.schema import SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.workspace import add_unit, init_course_repo


def _make_image_bytes(fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 120, 200)).save(buf, format=fmt)
    return buf.getvalue()


class MultimodalAdapterTests(unittest.TestCase):
    def test_pdf_overlay_clustering(self) -> None:
        pages = [
            PdfPageInfo(1, "FlashAttention\nMotivation: HBM bandwidth", []),
            PdfPageInfo(2, "FlashAttention\nMotivation: HBM bandwidth\nTiling in SRAM", []),
            PdfPageInfo(3, "FlashAttention\nMotivation: HBM bandwidth\nTiling in SRAM\nOnline Softmax", []),
            PdfPageInfo(4, "Experiments\nSpeedup on A100 and H100 GPUs", []),
        ]
        clusters = detect_overlay_clusters(pages)
        self.assertEqual(clusters, [[1, 2, 3], [4]])

    def test_executable_py_adapter_with_webp_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "upstream"
            src_dir.mkdir()
            (src_dir / "diagram.webp").write_bytes(_make_image_bytes("WEBP"))
            (src_dir / "decor.png").write_bytes(_make_image_bytes("PNG"))
            py_file = src_dir / "lecture_01.py"
            py_file.write_text(
                'def intro():\n'
                '    image("diagram.webp")\n'
                '    image("diagram.webp")\n'
                '    image("decor.png")\n'
                '    text("See https://arxiv.org/abs/1706.03762 for Attention.")\n',
                encoding="utf-8",
            )

            repo = init_course_repo(root / "course", course_id="c1", title="Test Course")
            unit = add_unit(
                repo,
                unit_id="01",
                title="Intro",
                sources=[
                    SourceSpec(
                        type="executable_py",
                        local_path=str(py_file),
                        options={
                            "function_sections": {"intro": "sec:overview"},
                            "exclude_images": {"decor.png": "decorative"},
                        },
                    )
                ],
            )
            res = extract_unit_sources(repo, unit.root)
            self.assertEqual(len(res.figures), 1)
            self.assertTrue(res.figures[0]["path"].endswith(".png"))
            self.assertTrue((unit.notes_dir / res.figures[0]["path"]).exists())
            self.assertEqual(res.discovered_papers[0]["id"], "1706.03762")

    def test_notebook_webdoc_and_coderepo_adapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = root / "materials"
            upstream.mkdir()

            # 1. Notebook with embedded PNG plot
            png_b64 = base64.b64encode(_make_image_bytes("PNG")).decode("ascii")
            nb_path = upstream / "lec.ipynb"
            nb_path.write_text(
                json.dumps(
                    {
                        "cells": [
                            {"cell_type": "markdown", "source": ["# Scaling\nSee arXiv:2203.15556"]},
                            {
                                "cell_type": "code",
                                "source": ["plot_loss()"],
                                "outputs": [{"output_type": "display_data", "data": {"image/png": png_b64}}],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            # 2. HTML doc with boilerplate nav & valid local image
            (upstream / "arch.png").write_bytes(_make_image_bytes("PNG"))
            html_path = upstream / "notes.html"
            html_path.write_text(
                "<html><body><nav>Menu Junk</nav><main><h1>RoPE</h1>"
                '<img src="arch.png" alt="RoPE diagram"/>'
                "<p>DOI 10.1145/1234567.890</p></main><footer>Footer Junk</footer></body></html>",
                encoding="utf-8",
            )

            # 3. Code file with target function symbol
            code_file = upstream / "attention.py"
            code_file.write_text(
                "def helper():\n    return 1\n\ndef scaled_dot_product(q, k, v):\n    return q @ k.T\n",
                encoding="utf-8",
            )

            repo = init_course_repo(root / "course", course_id="c2", title="Multi-Modal Course")
            unit = add_unit(
                repo,
                unit_id="01",
                title="Multimodal",
                sources=[
                    SourceSpec(type="notebook", local_path=str(nb_path)),
                    SourceSpec(type="web_doc", local_path=str(html_path)),
                    SourceSpec(
                        type="code_repo",
                        local_path=str(code_file),
                        options={"symbols": ["scaled_dot_product"]},
                    ),
                ],
            )
            res = extract_unit_sources(repo, unit.root)
            self.assertEqual(len(res.figures), 2)
            paper_ids = {p["id"] for p in res.discovered_papers}
            self.assertIn("2203.15556", paper_ids)
            self.assertIn("10.1145/1234567.890", paper_ids)
            joined = "\n".join(res.text_chunks)
            self.assertNotIn("Menu Junk", joined)
            self.assertIn("scaled_dot_product", joined)
            self.assertTrue((unit.sources_dir / "code_snippets" / "attention_scaled_dot_product.py").exists())

    def test_video_id_duration_and_date_parsing(self) -> None:
        self.assertEqual(extract_youtube_id("https://www.youtube.com/watch?v=JuoVZkPBiKk"), "JuoVZkPBiKk")
        self.assertEqual(extract_youtube_id("https://youtu.be/JuoVZkPBiKk?t=42"), "JuoVZkPBiKk")
        self.assertEqual(extract_youtube_id("https://www.youtube.com/live/JuoVZkPBiKk"), "JuoVZkPBiKk")
        self.assertEqual(
            extract_bilibili_id("https://www.bilibili.com/video/BV1xx411c7mD/?p=1", resolve_shortlink=False),
            ("BV1xx411c7mD", None),
        )
        self.assertEqual(
            extract_bilibili_id("https://www.bilibili.com/video/av170001", resolve_shortlink=False),
            (None, "170001"),
        )
        self.assertEqual(format_duration(4762), "01:19:22")
        self.assertEqual(format_duration(95), "00:01:35")
        self.assertEqual(format_duration(None, "42:10"), "00:42:10")
        self.assertEqual(parse_video_publish_date({"upload_date": "20260414"}), "2026-04-14")
        # 2026-05-01 00:30:00 UTC+8 = 1777566600
        self.assertEqual(
            parse_video_publish_date({"_platform": "bilibili", "pubdate": 1777566600}),
            "2026-05-01",
        )

    def test_extract_fetches_video_cover_and_preserves_actual_lecture_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_course_repo(root / "course", course_id="cs336", title="Stanford CS336")

            # Case A: actual lecture date is provided -> must NOT be overwritten by later video upload date
            unit_a = add_unit(
                repo,
                unit_id="01",
                title="Overview",
                instructor="Percy Liang",
                publish_date="2026-04-14",
                sources=[SourceSpec(type="video", url="https://www.youtube.com/watch?v=JuoVZkPBiKk")],
            )

            # Case B: actual lecture date missing -> falls back to Bilibili video publish date
            unit_b = add_unit(
                repo,
                unit_id="02",
                title="Bilibili Lecture",
                sources=[SourceSpec(type="video", url="https://www.bilibili.com/video/BV1xx411c7mD/")],
            )

            def fake_meta(url: str, *, cookies_from_browser: str = "") -> dict:
                if "youtube" in url:
                    return {
                        "_platform": "youtube",
                        "channel": "Stanford Online",
                        "upload_date": "20260420",
                        "duration": 4762,
                        "thumbnail": "https://i.ytimg.com/vi/JuoVZkPBiKk/maxresdefault.jpg",
                    }
                return {
                    "_platform": "bilibili",
                    "owner": {"name": "某高校课程组"},
                    "pubdate": 1777566600,  # 2026-05-01 in UTC+8
                    "duration": 3605,
                    "pic": "https://i0.hdslb.com/bfs/archive/fake.jpg",
                }

            def fake_cover(url: str, unit_paths: UnitPaths, *, cookies_from_browser: str = "", metadata=None) -> Path:
                unit_paths.cover_jpg.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (320, 180), (15, 70, 120)).save(unit_paths.cover_jpg, format="JPEG")
                return unit_paths.cover_jpg

            with (
                mock.patch("lecture_scribe.adapters.video.fetch_video_metadata", side_effect=fake_meta),
                mock.patch("lecture_scribe.adapters.video.download_cover", side_effect=fake_cover),
            ):
                # Default include_video=False MUST STILL fetch cover & metadata!
                res_a = extract_unit_sources(repo, unit_a.root)
                res_b = extract_unit_sources(repo, unit_b.root)

            self.assertTrue(unit_a.cover_jpg.exists())
            self.assertTrue(any(f.get("source_type") == "video_thumbnail" for f in res_a.figures))
            cfg_a = UnitConfig.load(unit_a.unit_yaml)
            self.assertEqual(cfg_a.publish_date, "2026-04-14", "Actual lecture date must take priority over upload_date")
            self.assertEqual(cfg_a.video_channel, "Stanford Online")
            self.assertEqual(cfg_a.duration, "01:19:22")

            self.assertTrue(unit_b.cover_jpg.exists())
            self.assertTrue(any(f.get("source_type") == "video_thumbnail" for f in res_b.figures))
            cfg_b = UnitConfig.load(unit_b.unit_yaml)
            self.assertEqual(cfg_b.publish_date, "2026-05-01", "Missing lecture date must fall back to video publish date")
            self.assertEqual(cfg_b.video_channel, "某高校课程组")
            self.assertEqual(cfg_b.duration, "01:00:05")

    def test_cover_policy_video_priority_videoless_default_and_multideck_prefixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            slide_a = root / "chameleon_deck.pdf"
            slide_b = root / "parity_bpe_deck.pdf"
            p1 = Image.new("RGB", (320, 180), (20, 50, 90))
            p2 = Image.new("RGB", (320, 180), (200, 210, 220))
            p1.save(slide_a, format="PDF", save_all=True, append_images=[p2])
            p1.save(slide_b, format="PDF", save_all=True, append_images=[p2])

            repo = init_course_repo(root / "course", course_id="seminar", title="Paper Seminar")

            # 1. Video-less + auto -> MUST NOT blindly use paper PPT page 1 as cover,
            #    and multiple PDF slide decks MUST get distinct prefixed filenames without collisions.
            unit_auto = add_unit(
                repo,
                unit_id="01",
                title="Two-Paper Seminar",
                sources=[
                    SourceSpec(type="pdf_slide", local_path=str(slide_a)),
                    SourceSpec(type="pdf_slide", local_path=str(slide_b)),
                ],
            )
            res_auto = extract_unit_sources(repo, unit_auto.root)
            self.assertFalse(unit_auto.cover_jpg.exists())
            self.assertFalse(any(f.get("usage") == "title_page" for f in res_auto.figures))
            fig_paths = [f["path"] for f in res_auto.figures]
            self.assertEqual(len(fig_paths), 2)
            self.assertEqual(len(set(fig_paths)), 2, "Multi-deck slide extraction must avoid filename collisions")
            self.assertTrue(any("chameleon_deck" in p for p in fig_paths))
            self.assertTrue(any("parity_bpe_deck" in p for p in fig_paths))

            # 2. Explicit cover_policy="slide" opts in to rendering slide page 1 as cover
            unit_slide = add_unit(
                repo,
                unit_id="02",
                title="Explicit Slide Cover",
                cover_policy="slide",
                sources=[SourceSpec(type="pdf_slide", local_path=str(slide_a))],
            )
            res_slide = extract_unit_sources(repo, unit_slide.root)
            self.assertTrue(unit_slide.cover_jpg.exists())
            self.assertTrue(
                any(f.get("source_type") == "slide_title_cover" and f.get("usage") == "title_page" for f in res_slide.figures)
            )

            # 3. cover_policy="none" -> no cover generated or registered
            unit_none = add_unit(
                repo,
                unit_id="03",
                title="No Cover",
                cover_policy="none",
                sources=[SourceSpec(type="pdf_slide", local_path=str(slide_a))],
            )
            res_none = extract_unit_sources(repo, unit_none.root)
            self.assertFalse(unit_none.cover_jpg.exists())
            self.assertFalse(any(f.get("usage") == "title_page" for f in res_none.figures))

            # 4. Video course + failed thumbnail fetch -> MUST NOT fall back to slide page 1!
            unit_vid = add_unit(
                repo,
                unit_id="04",
                title="Video Course Offline",
                sources=[
                    SourceSpec(type="pdf_slide", local_path=str(slide_a)),
                    SourceSpec(type="video", url="https://www.youtube.com/watch?v=JuoVZkPBiKk"),
                ],
            )
            with (
                mock.patch("lecture_scribe.adapters.video.fetch_video_metadata", side_effect=RuntimeError("offline")),
                mock.patch("lecture_scribe.adapters.video.download_cover", side_effect=RuntimeError("offline")),
            ):
                res_vid = extract_unit_sources(repo, unit_vid.root)
            self.assertFalse(unit_vid.cover_jpg.exists())
            self.assertTrue(any(u.get("type") == "video_thumbnail" for u in res_vid.unresolved_downloads))


if __name__ == "__main__":
    unittest.main()
