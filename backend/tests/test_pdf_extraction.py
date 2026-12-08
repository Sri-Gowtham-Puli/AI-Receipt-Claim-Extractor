import io
import json
import logging
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import pymupdf as fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.ai.groq_extractor import extract_receipt_info_with_ai
from app.database.session import SessionLocal
from app.models.models import Claim, Receipt, User
from app.services.ocr_service import assess_ocr_quality, extract_text_from_file
from app.services.validation_service import detect_claim_issues


def _build_digital_multicolumn_pdf(path: Path) -> Path:
    """Create a multi-column digital PDF where blocks are inserted out of reading order to test sort=True."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)

    # Insert footer/totals FIRST in PDF stream, header & items in mixed order — sort=True must restore top-to-bottom order
    page.insert_text((380, 390), "Subtotal: INR 2400.00", fontsize=11, fontname="helv")
    page.insert_text((380, 410), "Discount: INR 200.00", fontsize=11, fontname="helv")
    page.insert_text((380, 430), "Tax (GST 18%): INR 396.00", fontsize=11, fontname="helv")
    page.insert_text((380, 455), "Final Total: INR 2596.00", fontsize=12, fontname="hebo")

    # Header
    page.insert_text((50, 60), "BLUEBIRD TECH SUPPLIES", fontsize=15, fontname="hebo")
    page.insert_text((50, 82), "Receipt No: BB-2026-441", fontsize=11, fontname="helv")
    page.insert_text((50, 100), "Date: 2026-12-03", fontsize=11, fontname="helv")
    page.insert_text((50, 118), "Purpose: Team Hardware & Stationery", fontsize=11, fontname="helv")

    # Multi-column table rows (Description | Qty | Unit Price | Line Total)
    page.insert_text((50, 170), "Wireless Keyboard", fontsize=11, fontname="helv")
    page.insert_text((260, 170), "2 x", fontsize=11, fontname="helv")
    page.insert_text((320, 170), "750.00", fontsize=11, fontname="helv")
    page.insert_text((440, 170), "1500.00", fontsize=11, fontname="helv")

    page.insert_text((50, 195), "USB-C Hub Adapter", fontsize=11, fontname="helv")
    page.insert_text((260, 195), "1 x", fontsize=11, fontname="helv")
    page.insert_text((320, 195), "900.00", fontsize=11, fontname="helv")
    page.insert_text((440, 195), "900.00", fontsize=11, fontname="helv")

    page.insert_text((50, 490), "Payment Method: Corporate Credit Card", fontsize=10, fontname="helv")
    doc.save(str(path))
    doc.close()
    return path


def _render_receipt_image(lines: list[str], rotate_deg: int = 0) -> bytes:
    """Render high-contrast crisp receipt PNG bytes (optionally rotated to simulate crooked/sideways scan)."""
    w, h = 760, 80 + len(lines) * 44
    img = Image.new("RGB", (w, h), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 22)
    except Exception:
        font = ImageFont.load_default()

    y = 40
    for line in lines:
        draw.text((40, y), line, fill=(10, 10, 10), font=font)
        y += 42

    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor=(255, 255, 255))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_scanned_pdf(path: Path, lines: list[str], rotate_deg: int = 0) -> Path:
    """Embed a raster receipt image into a PDF page with zero selectable text."""
    img_bytes = _render_receipt_image(lines, rotate_deg=rotate_deg)
    with Image.open(io.BytesIO(img_bytes)) as im:
        iw, ih = im.size
    doc = fitz.open()
    page = doc.new_page(width=iw * 0.5, height=ih * 0.5)
    page.insert_image(page.rect, stream=img_bytes)
    doc.save(str(path))
    doc.close()
    return path


def _build_mixed_pdf(path: Path, scan_lines: list[str]) -> Path:
    """Page 1 = digital text cover/summary; Page 2 = scanned receipt image."""
    doc = fitz.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((50, 70), "EXPENSE CLAIM COVER SHEET", fontsize=15, fontname="hebo")
    p1.insert_text((50, 100), "Purpose: Client Offsite Travel Meal", fontsize=12, fontname="helv")
    p1.insert_text((50, 125), "Submitted Department: Engineering", fontsize=12, fontname="helv")

    img_bytes = _render_receipt_image(scan_lines)
    with Image.open(io.BytesIO(img_bytes)) as im:
        iw, ih = im.size
    p2 = doc.new_page(width=iw * 0.5, height=ih * 0.5)
    p2.insert_image(p2.rect, stream=img_bytes)

    doc.save(str(path))
    doc.close()
    return path


def test_digital_pdf_direct_extraction_preserves_order_and_skips_ocr(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    pdf_path = _build_digital_multicolumn_pdf(tmp_path / "digital_invoice.pdf")

    with patch("app.services.ocr_service._run_easyocr_on_array") as mock_ocr:
        res = extract_text_from_file(pdf_path, "application/pdf")
        mock_ocr.assert_not_called()

    assert res.engine == "pymupdf_text"
    assert res.page_count == 1
    assert "--- Page 1 ---" in res.text
    assert res.page_details[0]["method"] == "pymupdf_digital"

    # Compare extracted text against all visible digital PDF fields
    for expected in [
        "BLUEBIRD TECH SUPPLIES",
        "BB-2026-441",
        "2026-12-03",
        "Wireless Keyboard",
        "2 x",
        "750.00",
        "1500.00",
        "USB-C Hub Adapter",
        "900.00",
        "Subtotal: INR 2400.00",
        "Discount: INR 200.00",
        "Tax (GST 18%): INR 396.00",
        "Final Total: INR 2596.00",
    ]:
        assert expected in res.text

    # Reading order preserved (header appears before line items, which appear before final total)
    assert res.text.index("BLUEBIRD TECH SUPPLIES") < res.text.index("Wireless Keyboard") < res.text.index("Final Total")

    # Logging assertions
    log_text = caplog.text
    assert "1 page(s)" in log_text
    assert "method=pymupdf_digital" in log_text
    assert "chars=" in log_text

    # Verify structured extraction preserves subtotal, discount, tax, total, and items
    ai_res = extract_receipt_info_with_ai(res.text, ocr_confidence=res.confidence, ocr_quality_warnings=res.quality_warnings)
    assert ai_res.payload.merchant_name == "BLUEBIRD TECH SUPPLIES"
    assert ai_res.payload.receipt_number == "BB-2026-441"
    assert ai_res.payload.receipt_date == "2026-12-03"
    assert ai_res.payload.subtotal == Decimal("2400.00")
    assert ai_res.payload.discount_amount == Decimal("200.00")
    assert ai_res.payload.tax_amount == Decimal("396.00")
    assert ai_res.payload.total_amount == Decimal("2596.00")
    assert len(ai_res.payload.items) == 2
    assert ai_res.payload.items[0].description == "Wireless Keyboard"
    assert ai_res.payload.items[0].quantity == 2.0
    assert ai_res.payload.items[0].unit_price == Decimal("750.00")


def test_scanned_pdf_300dpi_easyocr_and_field_accuracy(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    scan_lines = [
        "SUNRISE CAFE",
        "Receipt No: SUN-9042",
        "Date: 2026-12-04",
        "Filter Coffee        2 x 120.00   240.00",
        "Paneer Sandwich      1 x 260.00   260.00",
        "Subtotal: INR 500.00",
        "Discount: INR 50.00",
        "Tax: INR 25.00",
        "Total: INR 475.00",
        "Payment: UPI",
    ]
    pdf_path = _build_scanned_pdf(tmp_path / "scanned_receipt.pdf", scan_lines)

    res = extract_text_from_file(pdf_path, "application/pdf")
    assert res.engine == "pymupdf+easyocr"
    assert res.page_count == 1
    assert "--- Page 1 ---" in res.text
    assert res.page_details[0]["method"] == "easyocr_scanned"

    low = res.text.lower()
    assert "sunrise cafe" in low
    assert "9042" in low
    assert "2026-12-04" in low
    assert "coffee" in low
    assert "sandwich" in low
    assert "500" in low
    assert "475" in low
    assert "method=easyocr_scanned" in caplog.text


def test_rotated_scanned_pdf_correction(tmp_path):
    scan_lines = [
        "METRO TAXI SERVICES",
        "Receipt No: MTX-551",
        "Date: 2026-12-01",
        "Airport Ride    1 x 850.00   850.00",
        "Subtotal: INR 850.00",
        "Tax: INR 42.50",
        "Total: INR 892.50",
    ]
    # Rotate image 90 degrees so OCR must detect and correct page orientation
    pdf_path = _build_scanned_pdf(tmp_path / "rotated_scan.pdf", scan_lines, rotate_deg=90)
    res = extract_text_from_file(pdf_path, "application/pdf")

    low = res.text.lower()
    assert "metro" in low or "taxi" in low
    assert "892" in low or "850" in low


def test_mixed_pdf_processes_each_page_independently(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    scan_lines = [
        "HARBOR BISTRO",
        "Receipt No: HB-712",
        "Date: 2026-12-03",
        "Pasta Primavera   2 x 400.00   800.00",
        "Subtotal: INR 800.00",
        "Tax: INR 40.00",
        "Total: INR 840.00",
    ]
    pdf_path = _build_mixed_pdf(tmp_path / "mixed_claim.pdf", scan_lines)
    res = extract_text_from_file(pdf_path, "application/pdf")

    assert res.engine == "pymupdf+easyocr_mixed"
    assert res.page_count == 2
    assert res.page_details[0]["method"] == "pymupdf_digital"
    assert res.page_details[1]["method"] == "easyocr_scanned"
    assert "--- Page 1 ---" in res.text
    assert "--- Page 2 ---" in res.text
    assert res.text.index("--- Page 1 ---") < res.text.index("--- Page 2 ---")
    assert "EXPENSE CLAIM COVER SHEET" in res.text
    assert "harbor" in res.text.lower()
    assert "840" in res.text


def test_poor_ocr_warning_and_no_price_invention_guardrails(client, monkeypatch):
    # 1. Empty / unusable OCR text is blocked before contacting Groq
    with pytest.raises(RuntimeError, match="empty or too short"):
        extract_receipt_info_with_ai("...")

    # 2. Poor quality OCR injects OCR_QUALITY_WARNING into Groq prompt and flags uncertain fields
    from app.config import get_settings
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_mock_key")
    get_settings.cache_clear()

    mock_completion = MagicMock()
    mock_completion.choices = [
        MagicMock(
            message=MagicMock(
                content=json.dumps({
                    "merchant_name": "Unknown Cafe",
                    "receipt_number": None,
                    "receipt_date": "2026-12-03",
                    "subtotal": None,
                    "discount_amount": None,
                    "tax_amount": None,
                    "total_amount": None,
                    "currency": "INR",
                    "expense_purpose": "Business Meal",
                    "purpose_inferred": True,
                    "expense_category": "Food and Dining",
                    "payment_method": None,
                    "items": [{"description": "Coffee", "quantity": 1, "unit_price": None, "total_price": None}],
                    "missing_fields": ["total_amount"],
                    "uncertain_fields": ["total_amount", "unit_price"],
                    "confidence": {"merchant_name": 0.62, "receipt_date": 0.85, "total_amount": 0.0},
                })
            )
        )
    ]

    with patch("app.ai.groq_extractor.Groq") as mock_groq_cls:
        mock_client = mock_groq_cls.return_value
        mock_client.chat.completions.create.return_value = mock_completion

        outcome = extract_receipt_info_with_ai(
            "Unknown Cafe\n2026-12-03\nCoffee ???.??\nTotal ???",
            ocr_confidence=0.41,
            ocr_quality_warnings=["Low OCR confidence (41%)."],
        )

        # Verify OCR_QUALITY_WARNING was explicitly sent to Groq
        sent_messages = mock_client.chat.completions.create.call_args.kwargs["messages"]
        assert "OCR_QUALITY_WARNING" in sent_messages[1]["content"]
        assert outcome.payload.total_amount is None
        assert "total_amount" in outcome.payload.uncertain_fields
        assert "Low OCR confidence" in (outcome.warning_message or "")

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    get_settings.cache_clear()

    # 3. Validation service flags uncertain fields & low confidence for manual verification
    db = SessionLocal()
    try:
        user = db.query(User).first()
        claim = Claim(
            user_id=user.id,
            merchant_name="Unknown Cafe",
            receipt_date=None,
            total_amount=Decimal("475.00"),
            expense_purpose="Business Meal",
            purpose_inferred=False,
            expense_category="Food and Dining",
        )
        db.add(claim)
        db.flush()

        issues = detect_claim_issues(
            db,
            claim,
            uncertain_fields=["unit_price"],
            confidence={"total_amount": 0.58},
            ocr_warnings=["Low OCR confidence (41%)."],
        )
        fields = {i.field_name for i in issues}
        assert "unit_price" in fields
        assert "total_amount" in fields
        assert "ocr_text" in fields
        assert claim.verification_status == "NEEDS_VERIFICATION"
        db.rollback()
    finally:
        db.close()


def test_image_ocr_unchanged(tmp_path):
    img_bytes = _render_receipt_image([
        "CORNER BAKERY",
        "Date: 2026-12-04",
        "Total: INR 320.00",
    ])
    img_path = tmp_path / "bakery.png"
    img_path.write_bytes(img_bytes)

    res = extract_text_from_file(img_path, "image/png")
    assert res.engine == "easyocr+opencv"
    assert res.page_count == 1
    assert "320" in res.text
