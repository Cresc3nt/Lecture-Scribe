"""Isolated two-pass XeLaTeX compilation placing all build junk into audit/build/ and syncing notes.pdf to unit root."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from lecture_scribe.schema import UnitPaths
from lecture_scribe.utils import read_text_utf8, to_posix


LOG_ISSUE_RE = re.compile(
    r"^!.*|.*(?:Overfull|Undefined control sequence|Reference `.*' on page .* undefined|"
    r"Citation `.*' on page .* undefined|Missing character|Label\(s\) may have changed).*",
    re.M,
)


@dataclass
class CompileResult:
    success: bool
    pdf_path: Path | None
    log_path: Path
    log_issues: list[str] = field(default_factory=list)
    stderr_tail: str = ""


def parse_latex_log_issues(log_path: Path) -> list[str]:
    if not log_path.exists():
        return ["Missing LaTeX build log"]
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    return [line.strip() for line in LOG_ISSUE_RE.findall(text) if line.strip()]


def compile_unit_pdf(unit_dir: Path, *, passes: int = 2, timeout: int = 180) -> CompileResult:
    """Compile notes/notes.tex with -output-directory=../audit/build and copy notes.pdf to unit root."""
    if not shutil.which("xelatex"):
        raise RuntimeError("xelatex not found on PATH. Install TeX Live / MacTeX / MiKTeX (see docs/setup/).")

    paths = UnitPaths(unit_dir)
    if not paths.notes_tex.exists():
        raise FileNotFoundError(f"Missing {paths.notes_tex}; run assemble/build first.")

    paths.build_dir.mkdir(parents=True, exist_ok=True)
    # Use POSIX forward slashes so XeLaTeX on Windows handles paths cleanly
    out_dir_arg = to_posix(paths.build_dir.resolve())
    cmd = [
        "xelatex",
        "-interaction=nonstopmode",
        "-halt-on-error",
        f"-output-directory={out_dir_arg}",
        "notes.tex",
    ]

    last_proc: subprocess.CompletedProcess[str] | None = None
    for _ in range(max(1, passes)):
        last_proc = subprocess.run(
            cmd,
            cwd=str(paths.notes_dir.resolve()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        if last_proc.returncode != 0:
            tail = "\n".join((last_proc.stdout or last_proc.stderr or "").splitlines()[-20:])
            return CompileResult(
                success=False,
                pdf_path=None,
                log_path=paths.build_log,
                log_issues=parse_latex_log_issues(paths.build_log),
                stderr_tail=tail,
            )

    built_pdf = paths.build_dir / "notes.pdf"
    if not built_pdf.exists():
        return CompileResult(
            success=False,
            pdf_path=None,
            log_path=paths.build_log,
            log_issues=["XeLaTeX exited 0 but notes.pdf was not produced"],
        )

    # Sync final readable PDF right to unit root (zero build clutter in notes/ or root)
    shutil.copy2(built_pdf, paths.pdf)
    issues = parse_latex_log_issues(paths.build_log)
    return CompileResult(
        success=True,
        pdf_path=paths.pdf,
        log_path=paths.build_log,
        log_issues=issues,
    )
