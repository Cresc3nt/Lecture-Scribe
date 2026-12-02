"""Tests for schemas, course initialization, rolling add-unit, and 4-layer directory isolation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lecture_scribe.schema import CourseConfig, SourceSpec, UnitConfig, UnitPaths
from lecture_scribe.workspace import add_unit, init_course_repo, list_unit_dirs, resolve_unit_dir, sync_pdfs


class WorkspaceAndSchemaTests(unittest.TestCase):
    def test_video_less_and_video_units_four_layer_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_course_repo(
                Path(tmp) / "frontier-ml",
                course_id="frontier-ml",
                title="Frontier ML Systems",
                source_lang="en",
                target_lang="zh",
                license_policy="rebuild_only",
                instructors=["Ada Lovelace"],
            )
            self.assertTrue((repo / "course.yaml").exists())
            self.assertTrue((repo / "glossary.json").exists())
            gitignore = (repo / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("units/*/media/*.mp4", gitignore)
            self.assertIn("units/*/audit/build/", gitignore)
            self.assertIn("units/*/notes/figures/official_*", gitignore)

            # Unit 01: video-less (media/ MUST NOT exist)
            u1 = add_unit(
                repo,
                unit_id="1",
                title="Attention Mechanics",
                tags=["math_heavy"],
                sources=[SourceSpec(type="pdf_slide", url="https://example.edu/lec01.pdf")],
            )
            self.assertTrue(u1.unit_yaml.exists())
            self.assertTrue(u1.notes_dir.exists())
            self.assertTrue(u1.sources_dir.exists())
            self.assertTrue(u1.audit_dir.exists())
            self.assertTrue(u1.build_dir.exists())
            self.assertFalse(u1.media_dir.exists(), "Video-less unit should not create media/")

            # Unit 02: rolling semester addition WITH video (media/ MUST exist)
            u2 = add_unit(
                repo,
                unit_id="2",
                title="GPU Kernels",
                tags=["code_heavy"],
                sources=[SourceSpec(type="video", url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")],
            )
            self.assertTrue(u2.media_dir.exists())

            cfg = CourseConfig.load(repo / "course.yaml")
            self.assertEqual(len(cfg.units), 2)
            self.assertEqual([u["id"] for u in cfg.units], ["01", "02"])
            self.assertEqual(resolve_unit_dir(repo, "1"), u1.root.resolve())
            self.assertEqual(len(list_unit_dirs(repo)), 2)

            # sync_pdfs collects top-level unit notes.pdf files
            u1.pdf.write_bytes(b"%PDF-1.4 dummy")
            synced = sync_pdfs(repo)
            self.assertEqual(len(synced), 1)
            self.assertEqual(synced[0].name, f"{u1.root.name}.pdf")

    def test_unit_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "unit.yaml"
            orig = UnitConfig(
                id="03",
                slug="scaling",
                title="Scaling Laws",
                instructor="Tatsu Hashimoto",
                tags=["math_heavy"],
                sources=[SourceSpec(type="paper", options={"arxiv_id": "2203.15556"})],
            )
            orig.save(p)
            loaded = UnitConfig.load(p)
            self.assertEqual(loaded.instructor, "Tatsu Hashimoto")
            self.assertFalse(loaded.has_video)
            self.assertEqual(loaded.modalities, ["paper"])

    def test_multilingual_course_codes_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_course_repo(
                Path(tmp) / "eth-course",
                course_id="eth-ml",
                title="ETH Machine Learning",
                source_lang="de",
                target_lang="ja",
            )
            cfg = CourseConfig.load(repo / "course.yaml")
            self.assertEqual(cfg.source_lang, "de")
            self.assertEqual(cfg.target_lang, "ja")
            self.assertEqual(cfg.latex_template, "academic-en")

            auto_cfg = CourseConfig(id="auto-c", title="Auto", source_lang="auto", target_lang="fr")
            auto_cfg.validate()


if __name__ == "__main__":
    unittest.main()
