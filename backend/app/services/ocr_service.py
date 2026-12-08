import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import pymupdf as fitz
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

_easyocr_reader = None


@dataclass
class OCRResult:
    text: str
    confidence: float
    engine: str
    page_count: int = 1
    preprocessed_notes: Optional[str] = None
    page_details: List[Dict[str, Any]] = field(default_factory=list)
    quality_warnings: List[str] = field(default_factory=list)
    is_poor_quality: bool = False


def _get_easyocr_reader():
    global _easyocr_reader
    if _easyocr_reader is None:
        import easyocr
        logger.info("Initializing EasyOCR reader (en, cpu)...")
        _easyocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
    return _easyocr_reader


def _deskew_image(gray: np.ndarray, max_angle: float = 25.0) -> Tuple[np.ndarray, float]:
    """Estimate small skew angle and rotate image upright without cropping."""
    coords = np.column_stack(np.where(gray < 200))
    if len(coords) < 50:
        return gray, 0.0
    angle = cv2.minAreaRect(coords)[-1]
    if angle < -45:
        angle = -(90 + angle)
    else:
        angle = -angle

    # Only apply small skew corrections automatically; ignore extreme false angles
    if abs(angle) < 0.5 or abs(angle) > max_angle:
        return gray, 0.0

    (h, w) = gray.shape[:2]
    center = (w // 2, h // 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated = cv2.warpAffine(
        gray,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated, round(float(angle), 2)


def preprocess_image_for_ocr(image_bgr: np.ndarray) -> Tuple[np.ndarray, str]:
    """Apply contrast enhancement, upscaling, denoising, and deskewing for receipt images."""
    notes: List[str] = []
    h, w = image_bgr.shape[:2]

    # Upscale small/low-res receipt photos for sharper OCR
    if max(h, w) < 1200:
        scale = 1400.0 / max(h, w)
        image_bgr = cv2.resize(
            image_bgr,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_CUBIC,
        )
        notes.append(f"upscaled({scale:.2f}x)")

    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)

    # Mild sharpen for slightly blurry receipts
    laplacian_var = cv2.Laplacian(gray, cv2.CV_64F).var()
    if laplacian_var < 120:
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        gray = cv2.filter2D(gray, -1, kernel)
        notes.append("sharpened")

    # Denoise while preserving edges
    denoised = cv2.fastNlMeansDenoising(gray, None, h=8, templateWindowSize=7, searchWindowSize=21)

    # Contrast enhancement (CLAHE)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Deskew slight camera tilt
    deskewed, angle = _deskew_image(enhanced)
    if angle != 0.0:
        notes.append(f"deskewed({angle}deg)")

    return deskewed, ", ".join(notes) if notes else "standard_enhancement"


def _run_easyocr_on_array(
    img_array: np.ndarray,
    adaptive_line_grouping: bool = False,
) -> Tuple[str, float]:
    reader = _get_easyocr_reader()
    results = reader.readtext(img_array, detail=1, paragraph=False)
    if not results:
        return "", 0.0

    # Determine visual line tolerance dynamically for 300 DPI PDFs vs fixed for standard images
    line_tol = 18.0
    if adaptive_line_grouping:
        heights = [
            max(pt[1] for pt in item[0]) - min(pt[1] for pt in item[0])
            for item in results
            if item[0]
        ]
        if heights:
            median_h = float(np.median(heights))
            line_tol = max(12.0, min(48.0, median_h * 0.6))

    bucket_size = max(10.0, line_tol * 0.9)

    def sort_key(item):
        bbox = item[0]
        y_center = sum(pt[1] for pt in bbox) / 4.0
        x_left = min(pt[0] for pt in bbox)
        return (round(y_center / bucket_size), x_left)

    sorted_items = sorted(results, key=sort_key)
    lines: List[str] = []
    current_line: List[str] = []
    prev_y: Optional[float] = None
    confidences: List[float] = []

    for bbox, text, conf in sorted_items:
        cleaned = str(text).strip()
        if not cleaned:
            continue
        confidences.append(float(conf))
        y_center = sum(pt[1] for pt in bbox) / 4.0
        if prev_y is not None and abs(y_center - prev_y) > line_tol:
            if current_line:
                lines.append(" ".join(current_line))
            current_line = [cleaned]
        else:
            current_line.append(cleaned)
        prev_y = y_center

    if current_line:
        lines.append(" ".join(current_line))

    avg_conf = sum(confidences) / len(confidences) if confidences else 0.0
    return "\n".join(lines), round(avg_conf, 4)


def _extract_from_pil_image(pil_img: Image.Image) -> Tuple[str, float, str]:
    """Existing JPG/PNG image OCR pipeline (unchanged behavior)."""
    pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
    bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    preprocessed, notes = preprocess_image_for_ocr(bgr)

    text, conf = _run_easyocr_on_array(preprocessed)

    # If preprocessed image produced too little text, try original RGB too and pick better result
    if len(text.strip()) < 15:
        orig_text, orig_conf = _run_easyocr_on_array(np.array(pil_img))
        if len(orig_text.strip()) > len(text.strip()):
            return orig_text, orig_conf, f"{notes} -> fallback_rgb"

    return text, conf, notes


# ---------------- Scanned & Mixed PDF Helpers ---------------- #

def _preprocess_scanned_pdf_page(image_bgr: np.ndarray) -> Tuple[np.ndarray, str]:
    """
    OpenCV preprocessing tailored for 300 DPI rendered PDF pages.
    Preserves aspect ratio and avoids aggressive cropping/resizing that removes content.
    """
    notes: List[str] = []
    h, w = image_bgr.shape[:2]

    # Only upscale if a PDF page has tiny physical dimensions (< 1200px), preserving aspect ratio
    if max(h, w) < 1200:
        scale = 1400.0 / max(h, w)
        image_bgr = cv2.resize(
            image_bgr,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_CUBIC,
        )
        notes.append(f"aspect_upscaled({scale:.2f}x)")

    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)

    # Edge-preserving bilateral denoise keeps decimal points and thin numbers intact
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=35, sigmaSpace=35)

    # Gentle local contrast enhancement
    clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Subtle skew correction only (0.5..12 deg) so straight scans are untouched
    deskewed, angle = _deskew_image(enhanced, max_angle=12.0)
    if angle != 0.0:
        notes.append(f"deskewed({angle}deg)")

    return deskewed, ", ".join(notes) if notes else "pdf_300dpi_opencv"


def _score_ocr_readability(text: str, conf: float) -> float:
    """Heuristic readability score combining EasyOCR confidence and valid alphanumeric structure."""
    if not text:
        return 0.0
    alnum = re.findall(r"[A-Za-z0-9]", text)
    words = re.findall(r"[A-Za-z0-9]{2,}", text)
    return (len(alnum) * 0.4 + len(words) * 1.5) * max(conf, 0.05)


def _extract_scanned_pdf_page_with_rotation(pil_img: Image.Image) -> Tuple[str, float, str]:
    """
    Run EasyOCR on a 300 DPI rendered PDF page, checking 90/180/270-degree orientation
    if initial extraction yields poor confidence or sparse text.
    """
    rgb = np.array(pil_img.convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    preprocessed, notes = _preprocess_scanned_pdf_page(bgr)
    best_text, best_conf = _run_easyocr_on_array(preprocessed, adaptive_line_grouping=True)
    best_score = _score_ocr_readability(best_text, best_conf)
    best_notes = notes

    # Also check raw grayscale if preprocessing dropped faint text
    if len(re.findall(r"[A-Za-z0-9]", best_text)) < 25 or best_conf < 0.50:
        gray_raw = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        raw_text, raw_conf = _run_easyocr_on_array(gray_raw, adaptive_line_grouping=True)
        raw_score = _score_ocr_readability(raw_text, raw_conf)
        if raw_score > best_score:
            best_text, best_conf, best_score = raw_text, raw_conf, raw_score
            best_notes = "pdf_300dpi_raw_gray"

    # If text still appears sparse or low-confidence, test 90/180/270 rotations
    alnum_count = len(re.findall(r"[A-Za-z0-9]", best_text))
    if alnum_count < 30 or best_conf < 0.52:
        rotations = [
            ("rot90cw", cv2.ROTATE_90_CLOCKWISE),
            ("rot180", cv2.ROTATE_180),
            ("rot270cw", cv2.ROTATE_90_COUNTERCLOCKWISE),
        ]
        for rot_label, rot_flag in rotations:
            rotated_bgr = cv2.rotate(bgr, rot_flag)
            rot_prep, rot_notes = _preprocess_scanned_pdf_page(rotated_bgr)
            rot_text, rot_conf = _run_easyocr_on_array(rot_prep, adaptive_line_grouping=True)
            rot_score = _score_ocr_readability(rot_text, rot_conf)
            if rot_score > best_score * 1.15:
                best_text = rot_text
                best_conf = rot_conf
                best_score = rot_score
                best_notes = f"{rot_label}, {rot_notes}"

    return best_text.strip(), best_conf, best_notes


def _evaluate_digital_page_text(page: fitz.Page) -> Tuple[str, bool, bool]:
    """
    Extract digital text using PyMuPDF with sort=True to preserve reading order.
    Returns (cleaned_text, has_sufficient_digital_text, has_embedded_images).
    """
    raw_text = page.get_text("text", sort=True) or ""
    cleaned = raw_text.strip()
    has_images = len(page.get_images(full=True)) > 0

    if not cleaned:
        return "", False, has_images

    alnum_chars = len(re.findall(r"[A-Za-z0-9]", cleaned))
    words = re.findall(r"[A-Za-z0-9]{2,}", cleaned)
    bad_chars = cleaned.count("\ufffd")
    bad_ratio = bad_chars / max(len(cleaned), 1)

    if bad_ratio >= 0.10:
        return cleaned, False, has_images

    # If the page has embedded images and very little selectable text (e.g., header/watermark only),
    # treat as insufficient digital text so EasyOCR captures the receipt image content too.
    if has_images and alnum_chars < 80:
        return cleaned, False, has_images

    is_sufficient = alnum_chars >= 25 and len(words) >= 5
    return cleaned, is_sufficient, has_images


def assess_ocr_quality(ocr_res: OCRResult) -> Tuple[bool, List[str]]:
    """
    Inspect extracted text quality before passing to Groq AI.
    Returns (is_poor_quality, list_of_warnings).
    """
    warnings: List[str] = []
    text = (ocr_res.text or "").strip()
    alnum_count = len(re.findall(r"[A-Za-z0-9]", text))

    if alnum_count < 30:
        warnings.append(
            f"Very sparse text extracted ({alnum_count} alphanumeric characters). "
            "Receipt may be blurry, cut off, or low-resolution."
        )

    if ocr_res.confidence < 0.55:
        warnings.append(
            f"Low OCR confidence ({ocr_res.confidence:.0%}). "
            "Extracted prices and text may be uncertain and require manual verification."
        )

    non_space = len(re.sub(r"\s+", "", text))
    if non_space > 0 and (alnum_count / non_space) < 0.35:
        warnings.append(
            "Extracted text contains high symbol/noise ratio. Please verify numeric totals carefully."
        )

    failed_pages = [p["page"] for p in ocr_res.page_details if p.get("error")]
    if failed_pages:
        warnings.append(
            f"OCR failed or returned empty text on PDF page(s): {', '.join(map(str, failed_pages))}."
        )

    return len(warnings) > 0, warnings


def extract_text_from_file(file_path: Path, mime_type: str) -> OCRResult:
    """
    Extract text from JPG, JPEG, PNG, or PDF documents.
    Images use the standard OpenCV + EasyOCR pipeline.
    PDFs are processed page-by-page with PyMuPDF (digital sort=True) and EasyOCR (300 DPI scanned).
    """
    if not file_path.exists():
        raise FileNotFoundError("Receipt file not found on storage.")

    ext = file_path.suffix.lower()
    if ext == ".pdf" or mime_type == "application/pdf":
        return _extract_from_pdf(file_path)

    try:
        with Image.open(file_path) as img:
            text, conf, notes = _extract_from_pil_image(img)
    except Exception as exc:
        logger.exception("Image OCR failed for %s", file_path.name)
        raise RuntimeError(
            f"Unable to read or process the image for OCR ({exc}). "
            "Please upload a clearer, uncorrupted JPG, PNG, or PDF receipt."
        ) from exc

    if not text.strip():
        raise RuntimeError(
            "No readable text could be detected in this image. "
            "The receipt may be too blurry, dark, or blank. Please re-upload a clearer image or enter details manually."
        )

    result = OCRResult(
        text=text.strip(),
        confidence=conf,
        engine="easyocr+opencv",
        page_count=1,
        preprocessed_notes=notes,
    )
    is_poor, warnings = assess_ocr_quality(result)
    result.is_poor_quality = is_poor
    result.quality_warnings = warnings
    return result


def _extract_from_pdf(file_path: Path) -> OCRResult:
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        logger.error("Failed to open PDF '%s': %s", file_path.name, exc)
        raise RuntimeError(f"Could not open PDF document: {exc}") from exc

    total_pages = doc.page_count
    if total_pages == 0:
        doc.close()
        raise RuntimeError("The uploaded PDF contains no pages.")

    logger.info("Processing PDF '%s': %d page(s)", file_path.name, total_pages)

    page_blocks: List[str] = []
    page_details: List[Dict[str, Any]] = []
    digital_pages = 0
    scanned_pages = 0
    confs: List[float] = []
    notes_list: List[str] = []

    try:
        for idx in range(total_pages):
            page_num = idx + 1
            page = doc.load_page(idx)
            digital_text, is_digital_ok, has_images = _evaluate_digital_page_text(page)

            if is_digital_ok:
                digital_pages += 1
                method = "pymupdf_digital"
                char_count = len(digital_text)
                page_conf = 0.99
                confs.append(page_conf)
                notes_list.append(f"p{page_num}:digital(sort=True)")
                page_blocks.append(f"--- Page {page_num} ---\n{digital_text}")
                page_details.append({
                    "page": page_num,
                    "method": method,
                    "char_count": char_count,
                    "confidence": page_conf,
                    "error": None,
                })
                logger.info(
                    "PDF '%s' page %d/%d: method=%s, chars=%d, conf=%.2f",
                    file_path.name, page_num, total_pages, method, char_count, page_conf,
                )
                continue

            # Page is scanned or hybrid (insufficient digital text -> render at 300 DPI & run EasyOCR)
            scanned_pages += 1
            try:
                pix = page.get_pixmap(dpi=300, alpha=False)
                img_bytes = pix.tobytes("png")
                with Image.open(io.BytesIO(img_bytes)) as img:
                    ocr_text, ocr_conf, ocr_notes = _extract_scanned_pdf_page_with_rotation(img)

                combined_page_text = ocr_text
                method = "easyocr_scanned"
                # If the page had a small digital header/label in addition to scanned content, preserve both if distinct
                if digital_text and ocr_text and digital_text.lower() not in ocr_text.lower():
                    combined_page_text = f"{digital_text}\n{ocr_text}"
                    method = "pymupdf+easyocr_mixed"
                elif digital_text and not ocr_text:
                    combined_page_text = digital_text
                    method = "pymupdf_partial_fallback"
                    ocr_conf = 0.50

                if not combined_page_text.strip():
                    raise RuntimeError("No readable text detected by OCR on this page.")

                char_count = len(combined_page_text.strip())
                confs.append(ocr_conf)
                notes_list.append(f"p{page_num}:{ocr_notes}")
                page_blocks.append(f"--- Page {page_num} ---\n{combined_page_text.strip()}")
                page_details.append({
                    "page": page_num,
                    "method": method,
                    "char_count": char_count,
                    "confidence": ocr_conf,
                    "notes": ocr_notes,
                    "error": None,
                })
                logger.info(
                    "PDF '%s' page %d/%d: method=%s, chars=%d, conf=%.4f, notes=%s",
                    file_path.name, page_num, total_pages, method, char_count, ocr_conf, ocr_notes,
                )
            except Exception as exc:
                logger.warning(
                    "PDF '%s' page %d/%d OCR failed: %s",
                    file_path.name, page_num, total_pages, exc,
                )
                page_details.append({
                    "page": page_num,
                    "method": "easyocr_failed",
                    "char_count": 0,
                    "confidence": 0.0,
                    "error": str(exc),
                })
                notes_list.append(f"p{page_num}:ocr_failed")
    finally:
        doc.close()

    full_text = "\n\n".join(page_blocks).strip()
    if not full_text:
        logger.error("PDF '%s' extraction produced zero readable text across %d page(s).", file_path.name, total_pages)
        raise RuntimeError(
            "The PDF appears to be blank or unreadable by OCR. "
            "Please upload a clearer scan or enter the claim details manually."
        )

    if digital_pages > 0 and scanned_pages > 0:
        engine = "pymupdf+easyocr_mixed"
    elif digital_pages > 0:
        engine = "pymupdf_text"
    else:
        engine = "pymupdf+easyocr"

    avg_conf = round(sum(confs) / len(confs), 4) if confs else 0.0
    logger.info(
        "PDF '%s' completed: pages=%d (digital=%d, ocr=%d), engine=%s, total_chars=%d, avg_conf=%.4f",
        file_path.name, total_pages, digital_pages, scanned_pages, engine, len(full_text), avg_conf,
    )

    result = OCRResult(
        text=full_text,
        confidence=avg_conf,
        engine=engine,
        page_count=total_pages,
        preprocessed_notes="; ".join(notes_list),
        page_details=page_details,
    )
    is_poor, warnings = assess_ocr_quality(result)
    result.is_poor_quality = is_poor
    result.quality_warnings = warnings
    if is_poor:
        logger.warning("PDF '%s' OCR quality warnings: %s", file_path.name, "; ".join(warnings))
    return result
