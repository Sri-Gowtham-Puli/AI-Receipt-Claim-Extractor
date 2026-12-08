import io
import logging
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import List

import pymupdf as fitz
from PIL import Image

logger = logging.getLogger(__name__)


@dataclass
class ExtractedPage:
    page_number: int
    text: str
    extraction_method: str = "pymupdf_digital"
    ocr_used: bool = False


def validate_policy_file(content: bytes, ext: str, filename: str) -> None:
    """Validate non-empty file content and structural file signatures for PDF, DOCX, and TXT."""
    if not content:
        raise ValueError(f"Uploaded file '{filename}' is empty.")

    if ext == ".pdf":
        if not content.lstrip().startswith(b"%PDF-"):
            raise ValueError(f"File '{filename}' is not a valid PDF document.")
    elif ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise ValueError(f"File '{filename}' is not a valid DOCX archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise ValueError(f"File '{filename}' is missing DOCX document body.")
        except zipfile.BadZipFile as exc:
            raise ValueError(f"File '{filename}' is a corrupted DOCX file.") from exc
    elif ext == ".txt":
        if b"\x00" in content[:4096]:
            raise ValueError(f"File '{filename}' appears to contain binary data rather than plain text.")
    else:
        raise ValueError(f"Unsupported policy format '{ext}'. Allowed formats: PDF, DOCX, TXT.")


def _normalize_page_text(raw: str) -> str:
    # Fix soft-hyphen artifacts while keeping headings, bullets, and numbers intact
    text = (raw or "").replace("\u00ad", "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\ufffd", "-")
    lines = []
    for line in text.splitlines():
        cleaned = re.sub(r"[ \t]+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines).strip()


def _extract_pdf_pages(file_path: Path) -> List[ExtractedPage]:
    """
    Extract text from digital and scanned multi-page PDFs.
    Uses PyMuPDF digital text first per page and falls back to 300-DPI EasyOCR for scanned pages.
    """
    from app.services.ocr_service import (
        _evaluate_digital_page_text,
        _extract_scanned_pdf_page_with_rotation,
    )

    pages: List[ExtractedPage] = []
    try:
        with fitz.open(str(file_path)) as doc:
            if doc.page_count == 0:
                raise ValueError("PDF document has zero pages.")

            for idx in range(doc.page_count):
                page_num = idx + 1
                page = doc.load_page(idx)
                digital_text, is_digital_ok, _ = _evaluate_digital_page_text(page)

                if is_digital_ok:
                    cleaned = _normalize_page_text(digital_text)
                    if cleaned:
                        pages.append(
                            ExtractedPage(
                                page_number=page_num,
                                text=cleaned,
                                extraction_method="pymupdf_digital",
                                ocr_used=False,
                            )
                        )
                    continue

                # Scanned or image-heavy page -> render at 300 DPI and run EasyOCR
                try:
                    pix = page.get_pixmap(dpi=300, alpha=False)
                    img_bytes = pix.tobytes("png")
                    with Image.open(io.BytesIO(img_bytes)) as img:
                        ocr_text, _, _ = _extract_scanned_pdf_page_with_rotation(img)

                    combined = _normalize_page_text(ocr_text)
                    method = "easyocr_scanned"
                    clean_digital = _normalize_page_text(digital_text)
                    if clean_digital and combined and clean_digital.lower() not in combined.lower():
                        combined = _normalize_page_text(f"{clean_digital}\n{combined}")
                        method = "pymupdf+easyocr_mixed"
                    elif clean_digital and not combined:
                        combined = clean_digital
                        method = "pymupdf_partial_fallback"

                    if combined:
                        pages.append(
                            ExtractedPage(
                                page_number=page_num,
                                text=combined,
                                extraction_method=method,
                                ocr_used=("easyocr" in method),
                            )
                        )
                except Exception as ocr_exc:
                    logger.warning("OCR fallback failed on page %d of %s: %s", page_num, file_path.name, ocr_exc)
                    clean_digital = _normalize_page_text(digital_text)
                    if clean_digital:
                        pages.append(
                            ExtractedPage(
                                page_number=page_num,
                                text=clean_digital,
                                extraction_method="pymupdf_partial_fallback",
                                ocr_used=False,
                            )
                        )
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed to parse PDF document '{file_path.name}': {exc}") from exc

    if not pages:
        raise ValueError(
            f"PDF document '{file_path.name}' contains no extractable text or readable scanned content."
        )
    return pages


def _extract_docx_with_xml(file_path: Path) -> List[ExtractedPage]:
    """Read DOCX paragraphs and tables directly via OOXML when python-docx/lxml is unavailable."""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    try:
        with zipfile.ZipFile(str(file_path)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception as exc:
        raise ValueError(f"Failed to open DOCX archive '{file_path.name}': {exc}") from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError(f"Corrupted DOCX XML in '{file_path.name}': {exc}") from exc

    body = root.find(f"{ns}body")
    if body is None:
        raise ValueError(f"DOCX document '{file_path.name}' has no body content.")

    pages_lines: List[List[str]] = [[]]
    for child in body:
        tag = child.tag
        if tag == f"{ns}p":
            has_page_break = any(
                br.attrib.get(f"{ns}type") == "page" for br in child.findall(f".//{ns}br")
            )
            para_text = "".join(t.text or "" for t in child.findall(f".//{ns}t")).strip()
            if para_text:
                pages_lines[-1].append(para_text)
            if has_page_break:
                pages_lines.append([])
        elif tag == f"{ns}tbl":
            for row in child.findall(f"{ns}tr"):
                cells = []
                for cell in row.findall(f"{ns}tc"):
                    cell_text = " ".join(
                        "".join(t.text or "" for t in p.findall(f".//{ns}t")).strip()
                        for p in cell.findall(f".//{ns}p")
                    ).strip()
                    if cell_text:
                        cells.append(cell_text)
                if cells:
                    pages_lines[-1].append(" | ".join(cells))

    pages: List[ExtractedPage] = []
    for idx, lines in enumerate(pages_lines, start=1):
        joined = _normalize_page_text("\n".join(lines))
        if joined:
            pages.append(
                ExtractedPage(
                    page_number=idx,
                    text=joined,
                    extraction_method="docx_ooxml",
                    ocr_used=False,
                )
            )

    if not pages:
        raise ValueError(f"DOCX document '{file_path.name}' contains no extractable text.")
    return pages


def _extract_docx_pages(file_path: Path) -> List[ExtractedPage]:
    try:
        import docx  # type: ignore

        doc = docx.Document(str(file_path))
        lines: List[str] = []
        for para in doc.paragraphs:
            if para.text and para.text.strip():
                lines.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text and c.text.strip()]
                if cells:
                    lines.append(" | ".join(cells))
        text = _normalize_page_text("\n".join(lines))
        if not text:
            raise ValueError(f"DOCX document '{file_path.name}' contains no extractable text.")
        return [
            ExtractedPage(
                page_number=1,
                text=text,
                extraction_method="python_docx",
                ocr_used=False,
            )
        ]
    except ImportError:
        return _extract_docx_with_xml(file_path)
    except ValueError:
        raise
    except Exception as exc:
        logger.warning("python-docx failed (%s); falling back to OOXML parser.", exc)
        return _extract_docx_with_xml(file_path)


def _extract_txt_pages(file_path: Path) -> List[ExtractedPage]:
    raw_bytes = file_path.read_bytes()
    decoded = None
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        raise ValueError(f"Could not decode text file '{file_path.name}'.")

    normalized = _normalize_page_text(decoded)
    if len(re.findall(r"[A-Za-z0-9]", normalized)) < 15:
        raise ValueError(f"Text document '{file_path.name}' is empty or too short.")
    return [
        ExtractedPage(
            page_number=1,
            text=normalized,
            extraction_method="plain_text",
            ocr_used=False,
        )
    ]


def summarize_extraction_method(pages: List[ExtractedPage]) -> str:
    methods = {p.extraction_method for p in pages if p.extraction_method}
    if not methods:
        return "unknown"
    if len(methods) == 1:
        return next(iter(methods))
    if any(p.ocr_used for p in pages):
        return "mixed_digital_ocr"
    return "+".join(sorted(methods))


def extract_policy_pages(file_path: Path, file_format: str) -> List[ExtractedPage]:
    """Extract ordered page-level text from PDF (digital + OCR), DOCX, or TXT policy documents."""
    ext = file_format.lower().lstrip(".")
    if ext == "pdf":
        pages = _extract_pdf_pages(file_path)
    elif ext == "docx":
        pages = _extract_docx_pages(file_path)
    elif ext == "txt":
        pages = _extract_txt_pages(file_path)
    else:
        raise ValueError(f"Unsupported document format '{file_format}'.")

    total_alnum = sum(len(re.findall(r"[A-Za-z0-9]", p.text)) for p in pages)
    if total_alnum < 15:
        raise ValueError(f"Document '{file_path.name}' does not contain sufficient readable text.")
    return pages
