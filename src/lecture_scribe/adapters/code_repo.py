"""Code repository / assignment source adapter with commit pinning and symbol slicing."""

from __future__ import annotations

import ast
import shutil
import subprocess
from pathlib import Path

from lecture_scribe.adapters.base import ExtractionResult, SourceAdapter
from lecture_scribe.schema import SourceSpec, UnitPaths
from lecture_scribe.utils import read_text_utf8, sha256_file, slugify, to_posix, write_text_utf8


def _git_head_commit(repo_dir: Path) -> str:
    if not (repo_dir / ".git").exists():
        return ""
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            text=True,
            encoding="utf-8",
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return ""


def _slice_python_symbols(code: str, symbols: list[str]) -> list[tuple[str, int, int, str]]:
    """Extract top-level Python function or class definitions by name."""
    tree = ast.parse(code)
    lines = code.splitlines()
    wanted = set(symbols)
    slices: list[tuple[str, int, int, str]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not wanted or node.name in wanted:
                start = node.lineno
                end = getattr(node, "end_lineno", start)
                snippet = "\n".join(lines[start - 1 : end])
                slices.append((node.name, start, end, snippet))
    return slices


class CodeRepoAdapter(SourceAdapter):
    source_type = "code_repo"

    def fetch(self, spec: SourceSpec, unit_paths: UnitPaths) -> Path:
        unit_paths.sources_dir.mkdir(parents=True, exist_ok=True)
        if spec.local_path:
            p = Path(spec.local_path)
            if not p.is_absolute():
                p = (unit_paths.root / p).resolve()
            return p

        repo_name = slugify(Path(spec.url.rstrip("/")).stem or "repo")
        dest = unit_paths.sources_dir / repo_name
        if not dest.exists():
            cmd = ["git", "clone", "--depth", "1"]
            if spec.options.get("branch"):
                cmd.extend(["--branch", str(spec.options["branch"])])
            cmd.extend([spec.url, str(dest)])
            subprocess.run(cmd, check=True)
        return dest

    def extract(self, spec: SourceSpec, unit_paths: UnitPaths) -> ExtractionResult:
        repo_path = self.fetch(spec, unit_paths)
        result = ExtractionResult()
        commit = _git_head_commit(repo_path)

        files: list[str] = list(spec.options.get("files", []) or [])
        symbols: list[str] = list(spec.options.get("symbols", []) or [])
        if repo_path.is_file():
            targets = [repo_path]
        elif files:
            targets = [repo_path / f for f in files if (repo_path / f).exists()]
        else:
            targets = sorted(
                p for p in repo_path.rglob("*")
                if p.is_file() and p.suffix in (".py", ".c", ".cc", ".cpp", ".h", ".rs", ".go", ".cu")
                and ".git" not in p.parts
            )[:25]

        snippets_dir = unit_paths.sources_dir / "code_snippets"
        snippets_dir.mkdir(parents=True, exist_ok=True)

        for target in targets:
            content = read_text_utf8(target)
            rel_name = to_posix(target.relative_to(repo_path)) if repo_path.is_dir() and target.is_relative_to(repo_path) else target.name
            entry = {
                "path": rel_name,
                "source_url": spec.url,
                "type": "code_repo_file",
                "commit": commit,
                "license": spec.license,
                "sha256": sha256_file(target),
            }
            result.source_entries.append(entry)

            if target.suffix == ".py" and symbols:
                for sym_name, start, end, snippet in _slice_python_symbols(content, symbols):
                    out_file = snippets_dir / f"{slugify(target.stem)}_{sym_name}.py"
                    write_text_utf8(out_file, snippet + "\n")
                    result.text_chunks.append(f"[Code {rel_name}:{start}-{end} ({sym_name})]\n{snippet}")
                    result.coverage.append(
                        {"file": rel_name, "symbol": sym_name, "lines": [start, end], "status": "code_snippet"}
                    )
            else:
                copied = snippets_dir / target.name
                if target.resolve() != copied.resolve():
                    shutil.copy2(target, copied)
                result.text_chunks.append(f"[Code {rel_name}]\n{content[:4000]}")
                result.coverage.append({"file": rel_name, "status": "code_file"})

        return result
