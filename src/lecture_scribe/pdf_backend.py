"""Cross-platform PDF backend: PyMuPDF-first with automatic Poppler CLI fallback.

On Windows, macOS, and Linux, installing PyMuPDF provides a pure-wheel, zero-binary-setup
PDF engine. If PyMuPDF is not installed in a minimal Linux/macOS environment that already
has Poppler (pdfseparate/pdftoppm/pdfinfo/pdftotext), operations fall back transparently.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from lecture_scribe.utils import convert_image_for_latex

try:
    import fitz  # type: ignore

    HAS_PYMUPDF = True
except ImportError:
    fitz = None
    HAS_PYMUPDF = False


@dataclass(frozen=True)
class PdfPageInfo:
    page_number: int  # 1-based
    text: str
    links: list[str]


def backend_name() -> str:
    if HAS_PYMUPDF:
        return "pymupdf"
    if shutil.which("pdfinfo") and shutil.which("pdftotext"):
        return "poppler"
    return "unavailable"


def get_page_count(pdf_path: Path) -> int:
    """Return total page count of a PDF."""
    if HAS_PYMUPDF:
        with fitz.open(str(pdf_path)) as doc:
            return len(doc)
    if shutil.which("pdfinfo"):
        out = subprocess.check_output(
            ["pdfinfo", str(pdf_path)], text=True, encoding="utf-8", errors="replace"
        )
        m = re.search(r"Pages:\s+(\d+)", out)
        if m:
            return int(m.group(1))
        raise RuntimeError(f"Could not parse page count from pdfinfo for {pdf_path}")
    raise RuntimeError("No PDF backend available. Install PyMuPDF (`pip install pymupdf`).")


def extract_full_text(pdf_path: Path) -> str:
    """Extract concatenated text from all pages of a PDF."""
    if HAS_PYMUPDF:
        with fitz.open(str(pdf_path)) as doc:
            return "\n".join(page.get_text("text") for page in doc)
    if shutil.which("pdftotext"):
        return subprocess.check_output(
            ["pdftotext", str(pdf_path), "-"], text=True, encoding="utf-8", errors="replace"
        )
    raise RuntimeError("No PDF backend available. Install PyMuPDF (`pip install pymupdf`).")


def extract_pages_info(pdf_path: Path) -> list[PdfPageInfo]:
    """Extract per-page text and embedded URI links (1-based page numbers)."""
    url_re = re.compile(r"https?://[^\s<>)\"']+")
    if HAS_PYMUPDF:
        pages: list[PdfPageInfo] = []
        with fitz.open(str(pdf_path)) as doc:
            for idx, page in enumerate(doc, start=1):
                text = page.get_text("text")
                links: list[str] = []
                for link in page.get_links():
                    uri = link.get("uri")
                    if uri and uri not in links:
                        links.append(uri)
                for found in url_re.findall(text):
                    cleaned = found.rstrip(".,;:")
                    if cleaned not in links:
                        links.append(cleaned)
                pages.append(PdfPageInfo(page_number=idx, text=text, links=links))
        return pages

    if shutil.which("pdftotext"):
        raw = subprocess.check_output(
            ["pdftotext", str(pdf_path), "-"], text=True, encoding="utf-8", errors="replace"
        )
        raw_pages = raw.split("\f")
        # pdftotext emits a trailing form-feed
        if raw_pages and not raw_pages[-1].strip():
            raw_pages = raw_pages[:-1]
        pages = []
        for idx, text in enumerate(raw_pages, start=1):
            links = list(dict.fromkeys(u.rstrip(".,;:") for u in url_re.findall(text)))
            pages.append(PdfPageInfo(page_number=idx, text=text, links=links))
        return pages

    raise RuntimeError("No PDF backend available. Install PyMuPDF (`pip install pymupdf`).")


def extract_vector_page(pdf_path: Path, page_number: int, output_pdf: Path) -> Path:
    """Extract a single 1-based page as a lossless standalone vector PDF."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    if HAS_PYMUPDF:
        with fitz.open(str(pdf_path)) as src:
            if page_number < 1 or page_number > len(src):
                raise ValueError(f"Page {page_number} out of range (1..{len(src)})")
            dst = fitz.open()
            dst.insert_pdf(src, from_page=page_number - 1, to_page=page_number - 1)
            dst.save(str(output_pdf))
            dst.close()
        return output_pdf

    if shutil.which("pdfseparate"):
        subprocess.run(
            ["pdfseparate", "-f", str(page_number), "-l", str(page_number),
             str(pdf_path), str(output_pdf)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        return output_pdf

    raise RuntimeError("No PDF page-splitting backend available. Install PyMuPDF (`pip install pymupdf`).")


def render_page_png(
    pdf_path: Path,
    page_number: int,
    output_png: Path,
    *,
    dpi: int = 200,
    crop: tuple[int, int, int, int] | None = None,
) -> Path:
    """Render a 1-based PDF page to PNG, optionally cropping (x, y, width, height) in pixels."""
    output_png.parent.mkdir(parents=True, exist_ok=True)
    if HAS_PYMUPDF:
        with fitz.open(str(pdf_path)) as src:
            if page_number < 1 or page_number > len(src):
                raise ValueError(f"Page {page_number} out of range (1..{len(src)})")
            page = src[page_number - 1]
            zoom = dpi / 72.0
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(str(output_png))
    elif shutil.which("pdftoppm"):
        stem = output_png.with_suffix("")
        subprocess.run(
            ["pdftoppm", "-f", str(page_number), "-l", str(page_number),
             "-r", str(dpi), "-png", "-singlefile", str(pdf_path), str(stem)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    else:
        raise RuntimeError("No PDF rendering backend available. Install PyMuPDF (`pip install pymupdf`).")

    if crop is not None:
        convert_image_for_latex(output_png, output_png, target_format="PNG", crop=crop)
    return output_png


def extract_embedded_images(pdf_path: Path, page_number: int, output_dir: Path) -> list[Path]:
    """Extract embedded raster images from a 1-based PDF page (requires PyMuPDF)."""
    if not HAS_PYMUPDF:
        return []
    output_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    with fitz.open(str(pdf_path)) as doc:
        page = doc[page_number - 1]
        for idx, img_info in enumerate(page.get_images(full=True), start=1):
            xref = img_info[0]
            base = doc.extract_image(xref)
            ext = base.get("ext", "png")
            out = output_dir / f"p{page_number:02d}_img{idx:02d}.{ext}"
            out.write_bytes(base["image"])
            extracted.append(out)
    return extracted
