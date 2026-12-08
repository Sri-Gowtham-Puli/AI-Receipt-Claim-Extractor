import json
import logging
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from groq import Groq
from pydantic import ValidationError

from app.config import get_settings
from app.schemas.schemas import AIExtractedPayload
from app.utils.constants import CATEGORY_ALIASES, EXPENSE_CATEGORIES

logger = logging.getLogger(__name__)


EXTRACTION_SYSTEM_PROMPT = """You are an expert financial document parser for an enterprise Expense Claim Extractor.
Analyze the provided OCR/PDF text from a receipt or invoice and return ONLY valid JSON matching this exact schema:

{
  "merchant_name": string or null,
  "receipt_number": string or null,
  "receipt_date": "YYYY-MM-DD" or null,
  "subtotal": number or null,
  "discount_amount": number or null,
  "tax_amount": number or null,
  "total_amount": number or null,
  "currency": "INR" | "USD" | "EUR" | "GBP" | string or null,
  "expense_purpose": string or null,
  "purpose_inferred": boolean,
  "expense_category": one of ["Food and Dining", "Transportation", "Accommodation", "Office Supplies", "Medical", "Travel", "Entertainment", "Other"],
  "payment_method": string or null,
  "items": [
    {
      "description": string,
      "quantity": number or 1,
      "unit_price": number or null,
      "total_price": number or null
    }
  ],
  "missing_fields": [list of missing core field names among "merchant_name", "receipt_date", "total_amount", "expense_purpose"],
  "uncertain_fields": [list of field names whose OCR text was blurry, ambiguous, or unreadable — e.g. "total_amount", "unit_price", "subtotal", "tax_amount", "discount_amount", "receipt_date"],
  "confidence": {
    "merchant_name": float between 0 and 1,
    "receipt_date": float between 0 and 1,
    "total_amount": float between 0 and 1,
    "expense_category": float between 0 and 1
  }
}

CRITICAL ACCURACY RULES:
1. NEVER invent, guess, or fabricate missing or unreadable receipt values (merchant, date, receipt number, item prices, unit prices, subtotal, discount, tax, total amount, payment method). Use null if not clearly readable.
2. If OCR text for a price, quantity, subtotal, tax, discount, or total is garbled or ambiguous, DO NOT compute or invent a substitute price — set it to null (or keep only what is explicitly readable with low confidence < 0.65) and add the field name to "uncertain_fields".
3. Convert dates to ISO "YYYY-MM-DD" only if unambiguous; otherwise return null.
4. Return numeric values (no currency symbols) for subtotal, discount_amount, tax_amount, total_amount, and item prices.
5. Distinguish explicit vs inferred expense_purpose:
   - If the receipt explicitly states a purpose/memo/reason, set "expense_purpose" to it and "purpose_inferred": false.
   - If not explicitly stated, you may suggest a short probable purpose based on merchant/items (e.g. "Business Meal" or "Cab Ride") and MUST set "purpose_inferred": true. If there isn't enough context, set "expense_purpose": null and "purpose_inferred": false.
6. "expense_category" MUST be one of the 8 exact categories listed above.
"""


@dataclass
class AIExtractionOutcome:
    payload: AIExtractedPayload
    raw_response: str
    model_name: str
    status: str  # "success" | "demo_fallback"
    is_demo_mode: bool
    warning_message: Optional[str] = None


def _sanitize_ocr_for_llm(ocr_text: str) -> str:
    """Mask long sensitive card/account digit sequences before external LLM transmission."""
    masked = re.sub(r"\b(?:\d[ -]*?){13,19}\b", "[REDACTED_CARD]", ocr_text)
    masked = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED_EMAIL]", masked)
    return masked[:12000]


def _normalize_category(raw_cat: Optional[str], text_hint: str = "") -> str:
    if raw_cat:
        cleaned = raw_cat.strip()
        if cleaned in EXPENSE_CATEGORIES:
            return cleaned
        mapped = CATEGORY_ALIASES.get(cleaned.lower())
        if mapped:
            return mapped

    hint = text_hint.lower()
    keyword_map = [
        ("Food and Dining", ["restaurant", "cafe", "coffee", "bistro", "pizza", "lunch", "dinner", "bakery", "food", "dining", "starbucks", "swiggy", "zomato"]),
        ("Transportation", ["uber", "ola", "lyft", "taxi", "cab", "metro", "fuel", "petrol", "diesel", "parking", "toll"]),
        ("Accommodation", ["hotel", "inn", "resort", "marriott", "hilton", "airbnb", "stay", "lodging", "room"]),
        ("Office Supplies", ["stationery", "staples", "office", "paper", "printer", "toner", "notebook", "pen"]),
        ("Medical", ["pharmacy", "clinic", "hospital", "medical", "apollo", "medicine", "doctor", "dental", "diagnostic"]),
        ("Travel", ["airline", "airways", "flight", "indigo", "air india", "railway", "irctc", "train", "boarding", "baggage"]),
        ("Entertainment", ["cinema", "movie", "pvr", "inox", "theater", "concert", "event", "ticket"]),
    ]
    for category, keywords in keyword_map:
        if any(kw in hint for kw in keywords):
            return category
    return "Other"


def _parse_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        cleaned = re.sub(r"[^\d.\-]", "", str(val))
        if not cleaned or cleaned in {"-", "."}:
            return None
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _extract_items_heuristic(lines: List[str]) -> List[Dict[str, Any]]:
    """Extract structured line items when clearly formatted (qty x unit_price or qty unit_price total)."""
    items: List[Dict[str, Any]] = []
    skip_prefixes = (
        "subtotal", "sub total", "tax", "gst", "cgst", "sgst", "vat",
        "discount", "grand total", "total", "amount paid", "balance", "change",
    )
    for ln in lines:
        low = ln.lower().strip()
        if any(low.startswith(sp) for sp in skip_prefixes):
            continue
        # Pattern A: "<desc> <qty> x <unit_price> [= <total>]" or "1. <desc> 2 x 350.00 700.00"
        m_qty_x = re.match(
            r"^(?:\d+[.)]\s*)?(.+?)\s+(\d+(?:\.\d+)?)\s*[xX×]\s*(?:₹|Rs\.?|INR|\$)?\s*([\d,]+(?:\.\d{1,2})?)(?:\s+(?:₹|Rs\.?|INR|\$)?\s*([\d,]+(?:\.\d{1,2})?))?$",
            ln,
        )
        if m_qty_x:
            desc = m_qty_x.group(1).strip(" -:")
            qty = float(m_qty_x.group(2))
            unit_p = _parse_decimal(m_qty_x.group(3))
            tot_p = _parse_decimal(m_qty_x.group(4))
            if tot_p is None and unit_p is not None:
                tot_p = (unit_p * Decimal(str(qty))).quantize(Decimal("0.01"))
            if desc and len(desc) >= 2:
                items.append({
                    "description": desc[:200],
                    "quantity": qty,
                    "unit_price": unit_p,
                    "total_price": tot_p,
                })
                continue

        # Pattern B: "2x Masala Dosa   INR 220.00"
        m_lead_qty = re.match(
            r"^(\d+)\s*[xX×]\s+(.+?)\s+(?:₹|Rs\.?|INR|\$|USD|EUR|GBP)?\s*([\d,]+\.\d{2})$",
            ln,
        )
        if m_lead_qty:
            qty = float(m_lead_qty.group(1))
            desc = m_lead_qty.group(2).strip(" -:")
            tot_p = _parse_decimal(m_lead_qty.group(3))
            unit_p = (tot_p / Decimal(str(qty))).quantize(Decimal("0.01")) if (tot_p and qty > 0) else None
            items.append({
                "description": desc[:200],
                "quantity": qty,
                "unit_price": unit_p,
                "total_price": tot_p,
            })
    return items


def _heuristic_demo_extract(
    ocr_text: str,
    ocr_confidence: Optional[float] = None,
) -> AIExtractedPayload:
    """
    Deterministic OCR-text parser used ONLY when GROQ_API_KEY is unconfigured and demo fallback is enabled.
    Never fabricates fields absent from the OCR text.
    """
    lines = [ln.strip() for ln in ocr_text.splitlines() if ln.strip()]

    # Merchant: usually one of the first meaningful non-numeric lines (skipping page markers)
    merchant_name: Optional[str] = None
    skip_words = {"receipt", "tax invoice", "invoice", "bill", "welcome", "cash memo", "gstin"}
    for ln in lines[:10]:
        low = ln.lower()
        if ln.startswith("---") and "page" in low:
            continue
        if any(sw == low or low.startswith(sw + " ") for sw in skip_words):
            continue
        if len(ln) >= 3 and re.search(r"[A-Za-z]{2,}", ln):
            merchant_name = ln[:120]
            break

    # Receipt number
    receipt_number: Optional[str] = None
    rec_match = re.search(
        r"(?:receipt|invoice|bill|order|ref)\s*(?:no|num|number|#|:)?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-/]{2,24})",
        ocr_text,
        re.IGNORECASE,
    )
    if rec_match:
        receipt_number = rec_match.group(1).strip()

    # Date detection
    receipt_date: Optional[str] = None
    iso_match = re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", ocr_text)
    dmy_match = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](20\d{2})\b", ocr_text)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        if 1 <= m <= 12 and 1 <= d <= 31:
            receipt_date = f"{y:04d}-{m:02d}-{d:02d}"
    elif dmy_match:
        a, b, y = int(dmy_match.group(1)), int(dmy_match.group(2)), int(dmy_match.group(3))
        if 1 <= a <= 31 and 1 <= b <= 12:
            receipt_date = f"{y:04d}-{b:02d}-{a:02d}"
        elif 1 <= a <= 12 and 1 <= b <= 31:
            receipt_date = f"{y:04d}-{a:02d}-{b:02d}"

    # Currency detection
    currency = "INR"
    if "$" in ocr_text or re.search(r"\bUSD\b", ocr_text, re.I):
        currency = "USD"
    elif "€" in ocr_text or re.search(r"\bEUR\b", ocr_text, re.I):
        currency = "EUR"
    elif "£" in ocr_text or re.search(r"\bGBP\b", ocr_text, re.I):
        currency = "GBP"
    elif "₹" in ocr_text or re.search(r"\b(?:INR|RS\.?)\b", ocr_text, re.I):
        currency = "INR"

    # Subtotal
    subtotal: Optional[Decimal] = None
    sub_match = re.search(
        r"(?:sub\s*-?\s*total)\s*[:\-]?\s*(?:₹|Rs\.?|INR|\$|USD|EUR|GBP)?\s*([\d,]+(?:\.\d{1,2})?)",
        ocr_text,
        re.IGNORECASE,
    )
    if sub_match:
        subtotal = _parse_decimal(sub_match.group(1))

    # Discount
    discount_amount: Optional[Decimal] = None
    disc_match = re.search(
        r"(?:discount|promo|rebate)\s*(?:\([^)]*\))?\s*[:\-]?\s*-?\s*(?:₹|Rs\.?|INR|\$|USD|EUR|GBP)?\s*([\d,]+(?:\.\d{1,2})?)",
        ocr_text,
        re.IGNORECASE,
    )
    if disc_match:
        discount_amount = _parse_decimal(disc_match.group(1))

    # Total amount (avoid matching Subtotal as Total)
    total_amount: Optional[Decimal] = None
    total_patterns = [
        r"(?:grand\s+total|final\s+total|net\s+payable|net\s+amount|total\s+amount|amount\s+paid)\s*[:\-]?\s*(?:₹|Rs\.?|INR|\$|USD|EUR|GBP)?\s*([\d,]+(?:\.\d{1,2})?)",
        r"(?<!sub)(?<!sub-)(?<!sub )\btotal\b\s*[:\-]?\s*(?:₹|Rs\.?|INR|\$|USD|EUR|GBP)?\s*([\d,]+(?:\.\d{1,2})?)",
    ]
    for pat in total_patterns:
        matches = re.findall(pat, ocr_text, re.IGNORECASE)
        if matches:
            total_amount = _parse_decimal(matches[-1])
            if total_amount is not None:
                break

    # Tax amount
    tax_amount: Optional[Decimal] = None
    tax_match = re.search(
        r"(?:gst|cgst|sgst|vat|tax)\s*(?:\([^)]*\))?\s*[:\-]?\s*(?:₹|Rs\.?|INR|\$)?\s*([\d,]+(?:\.\d{1,2})?)",
        ocr_text,
        re.IGNORECASE,
    )
    if tax_match:
        tax_amount = _parse_decimal(tax_match.group(1))

    # Payment method
    payment_method: Optional[str] = None
    for pm, kw in [
        ("UPI", r"\bUPI\b|\bGPay\b|\bPhonePe\b|\bPaytm\b"),
        ("Credit Card", r"\bCredit\s*Card\b|\bVisa\b|\bMastercard\b|\bAmex\b"),
        ("Debit Card", r"\bDebit\s*Card\b"),
        ("Cash", r"\bCash\b"),
        ("Bank Transfer", r"\bNEFT\b|\bIMPS\b|\bRTGS\b|\bBank\s*Transfer\b"),
    ]:
        if re.search(kw, ocr_text, re.IGNORECASE):
            payment_method = pm
            break

    items = _extract_items_heuristic(lines)

    # Expense category & inferred purpose
    category = _normalize_category(None, ocr_text)
    purpose: Optional[str] = None
    purpose_inferred = False
    purpose_match = re.search(r"(?:purpose|memo|reason|note)\s*[:\-]\s*(.+)", ocr_text, re.IGNORECASE)
    if purpose_match:
        purpose = purpose_match.group(1).strip()[:160]
        purpose_inferred = False
    elif category != "Other" and merchant_name:
        purpose = f"{category} expense at {merchant_name}"
        purpose_inferred = True

    missing_fields: List[str] = []
    if not merchant_name:
        missing_fields.append("merchant_name")
    if not receipt_date:
        missing_fields.append("receipt_date")
    if total_amount is None:
        missing_fields.append("total_amount")
    if not purpose:
        missing_fields.append("expense_purpose")

    uncertain_fields: List[str] = []
    conf_scale = 1.0
    if ocr_confidence is not None and ocr_confidence < 0.55:
        conf_scale = 0.55
        if total_amount is not None:
            uncertain_fields.append("total_amount")
        if tax_amount is not None:
            uncertain_fields.append("tax_amount")
        if subtotal is not None:
            uncertain_fields.append("subtotal")

    return AIExtractedPayload(
        merchant_name=merchant_name,
        receipt_number=receipt_number,
        receipt_date=receipt_date,
        subtotal=subtotal,
        discount_amount=discount_amount,
        total_amount=total_amount,
        currency=currency,
        tax_amount=tax_amount,
        expense_purpose=purpose,
        purpose_inferred=purpose_inferred,
        expense_category=category,
        payment_method=payment_method,
        items=items,
        missing_fields=missing_fields,
        uncertain_fields=uncertain_fields,
        confidence={
            "merchant_name": round((0.78 if merchant_name else 0.0) * conf_scale, 2),
            "receipt_date": round((0.84 if receipt_date else 0.0) * conf_scale, 2),
            "total_amount": round((0.82 if total_amount is not None else 0.0) * conf_scale, 2),
            "expense_category": round((0.75 if category != "Other" else 0.40) * conf_scale, 2),
        },
    )


def _validate_and_coerce_ai_json(raw_json_str: str) -> AIExtractedPayload:
    data = json.loads(raw_json_str)
    if not isinstance(data, dict):
        raise ValueError("AI output must be a JSON object.")

    # Coerce monetary amounts safely via Decimal
    data["subtotal"] = _parse_decimal(data.get("subtotal"))
    data["discount_amount"] = _parse_decimal(data.get("discount_amount"))
    data["total_amount"] = _parse_decimal(data.get("total_amount"))
    data["tax_amount"] = _parse_decimal(data.get("tax_amount"))
    data["expense_category"] = _normalize_category(data.get("expense_category"))

    raw_items = data.get("items") or []
    cleaned_items: List[Dict[str, Any]] = []
    if isinstance(raw_items, list):
        for item in raw_items:
            if isinstance(item, dict) and item.get("description"):
                cleaned_items.append(
                    {
                        "description": str(item["description"]).strip()[:200],
                        "quantity": float(item.get("quantity") or 1.0),
                        "unit_price": _parse_decimal(item.get("unit_price")),
                        "total_price": _parse_decimal(item.get("total_price")),
                    }
                )
    data["items"] = cleaned_items

    raw_uncertain = data.get("uncertain_fields") or []
    data["uncertain_fields"] = [str(f).strip() for f in raw_uncertain if f] if isinstance(raw_uncertain, list) else []

    if not data.get("currency"):
        data["currency"] = "INR"

    return AIExtractedPayload.model_validate(data)


def extract_receipt_info_with_ai(
    ocr_text: str,
    ocr_confidence: Optional[float] = None,
    ocr_quality_warnings: Optional[List[str]] = None,
) -> AIExtractionOutcome:
    """
    Extract structured expense claim fields from OCR/PDF text using Groq Cloud API.
    Guards against sending empty or degraded OCR text without explicit warnings, and
    prevents inventing prices when OCR text is unclear.
    """
    alnum_count = len(re.findall(r"[A-Za-z0-9]", ocr_text or ""))
    if alnum_count < 12:
        raise RuntimeError(
            "Extracted text is empty or too short for reliable AI extraction. "
            "Please upload a clearer receipt or enter claim details manually."
        )

    settings = get_settings()
    sanitized_text = _sanitize_ocr_for_llm(ocr_text)
    quality_warnings = list(ocr_quality_warnings or [])
    if ocr_confidence is not None and ocr_confidence < 0.55 and not quality_warnings:
        quality_warnings.append(
            f"Low OCR confidence ({ocr_confidence:.0%}). Extracted amounts may be uncertain."
        )

    if not settings.GROQ_API_KEY or settings.GROQ_API_KEY.strip() == "":
        if not settings.ENABLE_DEMO_AI_FALLBACK:
            raise RuntimeError(
                "GROQ_API_KEY is not configured. Please add your Groq API key in backend/.env."
            )
        payload = _heuristic_demo_extract(ocr_text, ocr_confidence=ocr_confidence)
        warnings = [
            "Demo Extraction Mode active: GROQ_API_KEY is not configured. "
            "Parsed fields from OCR using local fallback heuristics; please verify carefully."
        ] + quality_warnings
        return AIExtractionOutcome(
            payload=payload,
            raw_response=payload.model_dump_json(),
            model_name="demo-heuristic-fallback (GROQ_API_KEY not set)",
            status="demo_fallback",
            is_demo_mode=True,
            warning_message=" | ".join(warnings),
        )

    quality_banner = ""
    if quality_warnings:
        quality_banner = (
            "OCR_QUALITY_WARNING: The extracted text below has low confidence or missing sections "
            f"({'; '.join(quality_warnings)}). Do NOT guess or invent unclear prices, quantities, "
            "subtotals, taxes, discounts, or totals. Return null for unclear values and list uncertain "
            "fields in 'uncertain_fields'.\n\n"
        )

    client = Groq(api_key=settings.GROQ_API_KEY)
    last_error: Optional[Exception] = None
    last_raw = ""

    for attempt in range(2):
        try:
            completion = client.chat.completions.create(
                model=settings.GROQ_MODEL,
                temperature=0.0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"{quality_banner}"
                            "Extract receipt details from the following OCR/PDF text. "
                            "Remember: return null for any field not clearly readable; never invent prices.\n\n"
                            f"OCR_TEXT:\n{sanitized_text}"
                        ),
                    },
                ],
            )
            last_raw = completion.choices[0].message.content or ""
            payload = _validate_and_coerce_ai_json(last_raw)
            return AIExtractionOutcome(
                payload=payload,
                raw_response=last_raw,
                model_name=settings.GROQ_MODEL,
                status="success",
                is_demo_mode=False,
                warning_message=" | ".join(quality_warnings) if quality_warnings else None,
            )
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = exc
            logger.warning("Groq JSON validation failed on attempt %d: %s", attempt + 1, exc)
        except Exception as exc:
            last_error = exc
            logger.error("Groq API call failed on attempt %d: %s", attempt + 1, exc)
            break

    raise RuntimeError(
        f"AI extraction failed ({last_error}). Please review the OCR text and enter claim fields manually."
    )
