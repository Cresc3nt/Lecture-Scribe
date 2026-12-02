"""End-to-end tests for bilingual XeLaTeX isolated compilation and declarative quality gates."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from lecture_scribe.gate.checker import check_unit
from lecture_scribe.latex.assembler import assemble_unit_wrapper
from lecture_scribe.latex.compiler import compile_unit_pdf
from lecture_scribe.pdf_backend import extract_full_text
from lecture_scribe.schema import SourceSpec
from lecture_scribe.utils import read_text_utf8, sha256_file, write_json, write_text_utf8
from lecture_scribe.workspace import add_unit, init_course_repo


def _make_sample_png(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (600, 320), (30, 90, 160)).save(path, format="PNG")
    return sha256_file(path)


@unittest.skipUnless(shutil.which("xelatex"), "xelatex not installed")
class LatexAndGateIntegrationTests(unittest.TestCase):
    def test_video_less_chinese_end_to_end_isolated_build_and_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_course_repo(
                Path(tmp) / "cs-zh",
                course_id="cs-zh",
                title="前沿系统课程",
                course_url="https://example.edu/cs-zh",
                source_lang="en",
                target_lang="zh",
                instructors=["Percy Liang"],
            )
            unit = add_unit(
                repo,
                unit_id="01",
                title="注意力机制与显存带宽分析",
                instructor="Percy Liang",
                publish_date="2026-09-01",
                tags=["math_heavy", "code_heavy"],
                sources=[SourceSpec(type="pdf_slide", url="https://example.edu/slides01.pdf")],
            )
            # No video -> media/ must not exist
            self.assertFalse(unit.media_dir.exists())

            fig_path = unit.figures_dir / "official_p02.png"
            digest = _make_sample_png(fig_path)
            write_json(
                unit.figures_manifest,
                {
                    "unit": "01",
                    "course": "前沿系统课程",
                    "path_base": "notes_directory",
                    "figures": [
                        {
                            "path": "figures/official_p02.png",
                            "source_type": "official_pdf_render",
                            "note_section": "sec:arch",
                            "sha256": digest,
                        }
                    ],
                    "unresolved_downloads": [],
                },
            )

            # Build rich Chinese content exceeding all default anti-laziness gates
            zh_para = (
                "在大语言模型训练与推理过程中，自注意力计算不仅受限于矩阵乘法的峰值浮点算力，"
                "更在长序列与小批量场景下频繁受到高带宽显存读写带宽的制约。"
                "将中间注意力分数矩阵分块驻留在片上静态随机存取存储器中完成在线归一化，"
                "可以避免将二次规模的注意力权重反复写回全局显存，从而在保持数值等价的前提下显著提升吞吐量。"
            )
            body = f"""
\\section{{硬件层级与注意力机制}}\\label{{sec:arch}}

{zh_para * 18}

\\lecturefig[0.85\\textwidth]{{official_p02.png}}{{片上静态缓存与高带宽显存之间的分块注意力数据流、在线归一化步骤与计算访存比分析示意图}}

{zh_para * 18}

$$
\\mathrm{{Attention}}(Q, K, V) = \\mathrm{{softmax}}\\left(\\frac{{QK^\\top}}{{\\sqrt{{d_k}}}}\\right) V
$$
其中 $Q, K, V \\in \\mathbb{{R}}^{{N \\times d_k}}$ 分别为查询、键和值矩阵，$d_k$ 为单头维度\\footnote{{Vaswani et al., 2017. \\emph{{Attention Is All You Need}}. NeurIPS 2017. \\href{{https://arxiv.org/abs/1706.03762}}{{arXiv:1706.03762}}.}}。

$$
\\mathrm{{OI}} = \\frac{{\\text{{FLOPs}}}}{{\\text{{Bytes Transferred}}}}
$$
$$
m^{{(j)}} = \\max\\left(m^{{(j-1)}}, \\tilde{{m}}^{{(j)}}\\right)
$$
$$
\\ell^{{(j)}} = e^{{m^{{(j-1)}} - m^{{(j)}}}}\\ell^{{(j-1)}} + e^{{\\tilde{{m}}^{{(j)}} - m^{{(j)}}}}\\tilde{{\\ell}}^{{(j)}}
$$

\\begin{{importantbox}}{{核心机制：在线 Softmax 与算子融合}}
分块计算通过维护块级最大值与归一化分母，无需物化完整的 $N \\times N$ 注意力矩阵\\footnote{{Dao et al., 2022. \\emph{{FlashAttention}}. NeurIPS 2022. \\href{{https://arxiv.org/abs/2205.14135}}{{arXiv:2205.14135}}.}}。
\\end{{importantbox}}

\\begin{{knowledgebox}}{{计算受限与访存受限的边界}}
算术强度低于硬件脊点时，优化重点应放在算子融合与减少显存往返而非单纯降低浮点运算次数\\footnote{{Williams et al., 2009. \\emph{{Roofline Model}}. CACM. \\href{{https://doi.org/10.1145/1498765.1498785}}{{DOI:10.1145/1498765.1498785}}.}}。
\\end{{knowledgebox}}

\\begin{{warningbox}}{{数值溢出与精度陷阱}}
在低精度浮点格式下直接计算指数项容易上溢，因此必须在每个分块内部先减去当前最大值再做累加\\footnote{{Milakov and Gimelshein, 2018. \\emph{{Online normalizer calculation for softmax}}. \\href{{https://arxiv.org/abs/1805.02867}}{{arXiv:1805.02867}}.}}。
\\end{{warningbox}}

\\begin{{lstlisting}}[language=Python,caption={{标准缩放点积注意力实现}}]
def attention(q, k, v):
    return q @ k.T
\\end{{lstlisting}}

\\begin{{lstlisting}}[language=Python,caption={{在线最大值更新步骤}}]
def update_max(m_prev, m_tile):
    return max(m_prev, m_tile)
\\end{{lstlisting}}

\\begin{{lstlisting}}[language=Python,caption={{分块访存估算函数}}]
def bytes_moved(seq_len, dim, dtype_bytes=2):
    return seq_len * dim * dtype_bytes
\\end{{lstlisting}}

\\begin{{importantbox}}{{代码清单验证要点}}
三段代码清单分别对应标准注意力、在线归约与访存核算\\footnote{{Dao, 2023. \\emph{{FlashAttention-2}}. \\href{{https://arxiv.org/abs/2307.08691}}{{arXiv:2307.08691}}.}}。
\\end{{importantbox}}

\\begin{{knowledgebox}}{{与课程论文的对应关系}}
上述推导严格对应指定阅读论文中的算法流程，未引入未核实的实验数据。
\\end{{knowledgebox}}

\\begin{{warningbox}}{{小序列下的优化收益误判}}
在极短序列下核函数启动开销会掩盖分块融合收益，必须结合目标序列长度做基准剖析。
\\end{{warningbox}}

\\subsection{{本章小结}}
本节完整推导了注意力机制的访存瓶颈与分块在线归一化策略。

\\section{{总结与延伸}}\\label{{sec:summary}}
{zh_para * 8}
"""
            write_text_utf8(unit.content_tex, body)

            assemble_unit_wrapper(repo, unit.root)
            comp = compile_unit_pdf(unit.root, passes=2)
            self.assertTrue(comp.success, comp.stderr_tail)
            self.assertTrue(unit.pdf.exists(), "Final notes.pdf must sit at unit root")

            # Verify ZERO LaTeX auxiliary files leaked into notes/ or unit root!
            for ext in (".aux", ".log", ".out", ".toc"):
                self.assertFalse((unit.notes_dir / f"notes{ext}").exists())
                self.assertFalse((unit.root / f"notes{ext}").exists())
            self.assertTrue(unit.build_log.exists(), "notes.log must live inside audit/build/")

            gate = check_unit(repo, unit.root, check_pdf=True, render_review_pages=True)
            self.assertTrue(gate.passed, f"Gate failed unexpectedly: {gate.errors}")
            self.assertGreater(gate.metrics["pdf_pages"], 1)
            self.assertTrue(len(gate.metrics["rendered_review_pages"]) >= 1)

    def test_gate_catches_anti_patterns_and_supports_english_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_course_repo(
                Path(tmp) / "cs-en",
                course_id="cs-en",
                title="Distributed Systems",
                source_lang="en",
                target_lang="en",
                instructors=["Robert Morris"],
            )
            unit = add_unit(repo, unit_id="01", title="Raft Consensus", instructor="Robert Morris")
            fig = unit.figures_dir / "fig1.png"
            digest = _make_sample_png(fig)
            write_json(
                unit.figures_manifest,
                {"figures": [{"path": "figures/fig1.png", "note_section": "sec:raft", "sha256": digest}]},
            )
            # Intentionally trigger multiple violations: figure inside box, backticks, [cite], short body
            bad_body = r"""
\section{Raft Overview}\label{sec:raft}
Here is `markdown_leak` and a placeholder [cite].
\begin{importantbox}{Broken Box}
\lecturefig{fig1.png}{Short}
\end{importantbox}
"""
            write_text_utf8(unit.content_tex, bad_body)
            assemble_unit_wrapper(repo, unit.root)
            gate = check_unit(repo, unit.root, check_pdf=False)
            self.assertFalse(gate.passed)
            joined = "\n".join(gate.errors)
            self.assertIn("Figure found inside importantbox", joined)
            self.assertIn("Markdown backtick leakage", joined)
            self.assertIn("Prohibited token found: [cite]", joined)
            self.assertIn("Content too short", joined)

    def test_english_target_end_to_end_isolated_build_and_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_course_repo(
                Path(tmp) / "mit-dist",
                course_id="mit-dist",
                title="Distributed Systems",
                course_url="https://example.edu/6.824",
                source_lang="en",
                target_lang="en",
                instructors=["Robert Morris"],
            )
            unit = add_unit(
                repo,
                unit_id="01",
                title="Raft Consensus Protocol",
                instructor="Robert Morris",
                publish_date="2026-09-10",
                sources=[SourceSpec(type="paper", options={"arxiv_id": "2004.05074"})],
            )
            fig = unit.figures_dir / "official_raft.png"
            digest = _make_sample_png(fig)
            write_json(
                unit.figures_manifest,
                {"figures": [{"path": "figures/official_raft.png", "note_section": "sec:raft", "sha256": digest}]},
            )
            en_para = (
                "Raft decomposes replicated state machine consensus into leader election, log replication, "
                "and strict safety invariants enforced through term monotonicity and majority quorums. "
                "Every candidate must hold an up-to-date log before winning votes from a strict majority "
                "of cluster servers, preventing stale leaders from overwriting committed state transitions. "
            )
            body = f"""
\\section{{Leader Election and Log Replication}}\\label{{sec:raft}}

{en_para * 55}

\\lecturefig[0.82\\textwidth]{{official_raft.png}}{{Raft state transition diagram illustrating follower, candidate, and leader roles with election timeouts}}

{en_para * 55}

\\begin{{importantbox}}{{Election Safety Invariant}}
At most one leader can be elected in a given term because each server casts at most one vote per term and two majorities always intersect\\footnote{{Ongaro and Ousterhout, 2014. \\emph{{In Search of an Understandable Consensus Algorithm}}. USENIX ATC 2014. \\href{{https://raft.github.io/raft.pdf}}{{Raft Paper}}.}}.
\\end{{importantbox}}

\\begin{{knowledgebox}}{{Log Matching Property}}
If two logs contain an entry with the same index and term, then all preceding entries are identical\\footnote{{Lamport, 1998. \\emph{{The Part-Time Parliament}}. ACM TOCS. \\href{{https://doi.org/10.1145/279227.279229}}{{DOI:10.1145/279227.279229}}.}}.
\\end{{knowledgebox}}

\\begin{{warningbox}}{{Figure 8 Commit Hazard}}
A leader must never commit log entries from previous terms purely by counting replicas; it must commit an entry from its current term first\\footnote{{Lamport, 2001. \\emph{{Paxos Made Simple}}. \\href{{https://lamport.azurewebsites.net/pubs/paxos-simple.pdf}}{{Microsoft Research}}.}}.
\\end{{warningbox}}

\\begin{{importantbox}}{{Quorum Intersection}}
Any read or write majority intersects every previous election quorum\\footnote{{Brewer, 2000. \\emph{{Towards Robust Distributed Systems}}. PODC. \\href{{https://doi.org/10.1145/343477.343502}}{{DOI:10.1145/343477.343502}}.}}.
\\end{{importantbox}}

\\begin{{knowledgebox}}{{Linearizability vs Eventual Consistency}}
Linearizable reads require verifying leadership via heartbeats or lease mechanisms\\footnote{{Herlihy and Wing, 1990. \\emph{{Linearizability}}. ACM TOPLAS. \\href{{https://doi.org/10.1145/78969.78972}}{{DOI:10.1145/78969.78972}}.}}.
\\end{{knowledgebox}}

\\begin{{warningbox}}{{Network Partition Split Brain}}
Without quorum checks, a partitioned former leader can serve stale reads indefinitely.
\\end{{warningbox}}

\\subsection{{Section Summary}}
Raft trades minimal theoretical freedom for a clear decomposition of consensus invariants.

\\section{{Synthesis and Extensions}}\\label{{sec:summary}}
{en_para * 15}
"""
            write_text_utf8(unit.content_tex, body)
            assemble_unit_wrapper(repo, unit.root)
            comp = compile_unit_pdf(unit.root, passes=2)
            self.assertTrue(comp.success, comp.stderr_tail)
            self.assertTrue(unit.pdf.exists())
            gate = check_unit(repo, unit.root, check_pdf=True)
            self.assertTrue(gate.passed, f"English gate failed: {gate.errors}")

    def test_cover_page_strict_five_fields_and_omission_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = init_course_repo(
                root / "zh-cover",
                course_id="zh-cover",
                title="大模型系统课程",
                course_url="https://example.edu/must-not-show-on-cover",
                source_lang="en",
                target_lang="zh",
            )
            # 1. Partial metadata (only instructor + actual lecture date, NO video)
            unit_partial = add_unit(
                repo,
                unit_id="01",
                title="无视频讲义测试",
                instructor="Percy Liang",
                publish_date="2026-04-14",
            )
            write_text_utf8(unit_partial.content_tex, "\\section{正文}\\label{sec:body}\n内容测试。\n")
            wrapper_path = assemble_unit_wrapper(repo, unit_partial.root)
            wrapper_tex = read_text_utf8(wrapper_path)
            self.assertNotIn("课程官网", wrapper_tex)
            self.assertNotIn("must-not-show-on-cover", wrapper_tex)
            self.assertIn(r"\textbf{授课人}", wrapper_tex)
            self.assertIn(r"\textbf{视频作者/频道}", wrapper_tex)
            self.assertIn(r"\textbf{发布日期}", wrapper_tex)
            self.assertIn(r"\textbf{视频时长}", wrapper_tex)
            self.assertIn(r"\textbf{视频链接}", wrapper_tex)
            self.assertIn(r"\newcommand{\videopublishdate}{2026-04-14}", wrapper_tex)
            comp = compile_unit_pdf(unit_partial.root, passes=1)
            self.assertTrue(comp.success, comp.stderr_tail)
            pdf_text = extract_full_text(unit_partial.pdf)
            self.assertIn("授课人", pdf_text)
            self.assertIn("Percy Liang", pdf_text)
            self.assertIn("发布日期", pdf_text)
            self.assertIn("2026-04-14", pdf_text)
            self.assertNotIn("视频作者/频道", pdf_text)
            self.assertNotIn("视频时长", pdf_text)
            self.assertNotIn("视频链接", pdf_text)
            self.assertNotIn("课程官网", pdf_text)

            # 2. Full video metadata with special LaTeX chars in channel + cover_policy=none override
            unit_video = add_unit(
                repo,
                unit_id="02",
                title="B站 & YouTube 封面测试",
                instructor="Tatsu Hashimoto",
                video_channel="AI_Lab & Research 100%",
                publish_date="2026-04-15",
                duration="01:19:22",
                sources=[SourceSpec(type="video", url="https://www.bilibili.com/video/BV1xx411c7mD/")],
            )
            Image.new("RGB", (320, 180), (40, 80, 140)).save(unit_video.cover_jpg, format="JPEG")
            write_text_utf8(unit_video.content_tex, "\\section{正文}\\label{sec:body}\n内容测试。\n")

            w_with_cover = read_text_utf8(assemble_unit_wrapper(repo, unit_video.root))
            self.assertIn(r"\newcommand{\videocoverpath}{figures/cover.jpg}", w_with_cover)
            self.assertIn(r"AI\_Lab \& Research 100\%", w_with_cover)
            comp_v = compile_unit_pdf(unit_video.root, passes=1)
            self.assertTrue(comp_v.success, comp_v.stderr_tail)
            pdf_v_text = extract_full_text(unit_video.pdf)
            for label in ("授课人", "视频作者/频道", "发布日期", "视频时长", "视频链接"):
                self.assertIn(label, pdf_v_text)

            w_no_cover = read_text_utf8(assemble_unit_wrapper(repo, unit_video.root, cover_policy="none"))
            self.assertIn(r"\newcommand{\videocoverpath}{}", w_no_cover)

            # 3. All five metadata fields absent -> omit metadata box entirely
            unit_empty = add_unit(repo, unit_id="03", title="无元信息讲义")
            write_text_utf8(unit_empty.content_tex, "\\section{正文}\\label{sec:body}\n内容测试。\n")
            w_empty = read_text_utf8(assemble_unit_wrapper(repo, unit_empty.root))
            self.assertIn(r"\newcommand{\showcovermeta}{}", w_empty)
            comp_e = compile_unit_pdf(unit_empty.root, passes=1)
            self.assertTrue(comp_e.success, comp_e.stderr_tail)


if __name__ == "__main__":
    unittest.main()
