"""Unit tests for multimodal source adapters (PDF overlay clustering, Py, Notebook, HTML, Code)."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from lecture_scribe.adapters import extract_unit_sources
from lecture_scribe.adapters.pdf_slide import detect_overlay_clusters
from lecture_scribe.pdf_backend import PdfPageInfo
from lecture_scribe.schema import SourceSpec, UnitPaths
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


if __name__ == "__main__":
    unittest.main()
