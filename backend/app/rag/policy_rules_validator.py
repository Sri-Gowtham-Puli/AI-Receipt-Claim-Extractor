import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from app.models.models import Claim
from app.rag.vector_store import RetrievedPolicyChunk
from app.utils.constants import DuplicateReviewStatus

CATEGORY_QUERY_SYNONYMS: Dict[str, List[str]] = {
    "Food and Dining": ["food", "refreshments", "meals", "dining", "lunch", "dinner", "breakfast", "restaurant"],
    "Transportation": ["transportation", "transport", "ground transportation", "cab", "taxi", "uber", "lyft", "fuel", "mileage", "commute"],
    "Accommodation": ["hotel", "accommodation", "lodging", "stay", "night", "nightly"],
    "Office Supplies": ["office supplies", "stationery", "supplies", "equipment"],
    "Medical": ["medical", "healthcare", "pharmacy", "hospital", "clinic"],
    "Travel": ["travel", "air travel", "trip", "flight", "airfare", "train", "ticket", "itinerary"],
    "Entertainment": ["entertainment", "client entertainment", "event", "personal entertainment"],
    "Other": ["other", "miscellaneous", "telephone", "internet", "general"],
}


def detect_claim_company_hint(claim: Claim) -> Optional[str]:
    """Identify if claim text explicitly mentions one of the indexed companies."""
    haystack = " ".join(
        [
            claim.merchant_name or "",
            claim.expense_purpose or "",
            (claim.user.department if claim.user else "") or "",
            ((claim.receipt.ocr_text[:600] if claim.receipt and claim.receipt.ocr_text else "")),
        ]
    ).lower()
    for company in ("Amazon", "Infosys", "Google", "Microsoft", "Wipro", "ABC Technologies"):
        if re.search(rf"\b{re.escape(company.lower())}\b", haystack):
            return company
    return None


def build_claim_policy_query(claim: Claim, company_name: Optional[str] = None) -> Tuple[str, List[str]]:
    """Build a focused retrieval query and focus terms from claim & receipt metadata."""
    category = claim.expense_category or "Other"
    synonyms = CATEGORY_QUERY_SYNONYMS.get(category, [category.lower()])
    parts = [
        f"Company: {company_name or 'all'}",
        f"Expense category: {category} {' '.join(synonyms)}",
        f"Merchant: {claim.merchant_name or 'unknown'}",
        f"Purpose: {claim.expense_purpose or 'unspecified'}",
        f"Amount: {claim.total_amount if claim.total_amount is not None else 'missing'} {claim.currency or 'INR'}",
        "reimbursement maximum limit submission deadline calendar days required supporting documents",
        "receipt review authorization business purpose non-reimbursable ineligible duplicate",
    ]
    focus_terms = list(synonyms) + [
        "limit",
        "deadline",
        "days",
        "supporting",
        "receipt",
        "approval",
        "authorized",
        "manager",
        "purpose",
        "special",
        "ineligible",
        "non-reimbursable",
        "duplicate",
        "missing",
    ]
    if company_name:
        focus_terms.append(company_name.lower())
    if claim.tax_amount is not None:
        focus_terms.extend(["tax", "gst"])
    if claim.expense_purpose:
        focus_terms.extend(re.findall(r"[A-Za-z]{4,}", claim.expense_purpose)[:6])
    return " | ".join(parts), focus_terms


def _parse_decimal_safe(raw: str) -> Optional[Decimal]:
    try:
        cleaned = re.sub(r"[^\d.]", "", raw)
        if not cleaned or cleaned == ".":
            return None
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def extract_ocr_total_amount(ocr_text: Optional[str]) -> Optional[Decimal]:
    """Extract explicitly printed total amount from OCR text for backend comparison."""
    if not ocr_text:
        return None
    patterns = [
        r"(?:grand\s+total|total\s+amount|net\s+payable|amount\s+paid|total)\s*[:=\-]?\s*(?:₹|Rs\.?|INR|\$)?\s*([\d,]+(?:\.\d{1,2})?)",
    ]
    candidates: List[Decimal] = []
    for pat in patterns:
        for match in re.finditer(pat, ocr_text, re.IGNORECASE):
            val = _parse_decimal_safe(match.group(1))
            if val is not None and val > Decimal("0.00"):
                candidates.append(val)
    return candidates[-1] if candidates else None


def _detect_currency_from_match(token_str: str) -> str:
    low = token_str.lower()
    if "$" in low or "usd" in low:
        return "USD"
    if "eur" in low or "€" in low:
        return "EUR"
    if "gbp" in low or "£" in low:
        return "GBP"
    return "INR"


def _extract_category_limits_from_chunks(
    category: str,
    claim_currency: str,
    chunks: List[RetrievedPolicyChunk],
    claim_is_candidate_travel: bool,
) -> List[Dict[str, Any]]:
    """
    Parse explicit numeric category limits ONLY from applicable retrieved policy excerpts.
    Respects scope: excludes non-expense remuneration documents and candidate-only limits
    when evaluating regular employees, and scopes numeric limits by currency & company.
    """
    keywords = [kw.lower() for kw in CATEGORY_QUERY_SYNONYMS.get(category, [category.lower()])]
    if not keywords:
        return []

    other_keywords = [
        kw.lower()
        for cat, kws in CATEGORY_QUERY_SYNONYMS.items()
        if cat != category
        for kw in kws
    ]

    currency_num_re = re.compile(
        r"(?:₹|Rs\.?|INR|\$|USD|EUR|GBP|■)\s*([\d,]+(?:\.\d{1,2})?)(?:\s*(?:USD|INR|EUR|GBP))?(?:\s*(per\s+(?:claim|night|trip|month|day|person)))?",
        re.IGNORECASE,
    )
    findings: List[Dict[str, Any]] = []
    seen = set()

    for ch in chunks:
        # Never treat Wipro executive remuneration or non-expense governance docs as expense limits
        if "remuneration" in ch.policy_category.lower():
            continue
        # Respect Microsoft Candidate Travel Policy scope boundary
        if (
            "candidate travel" in ch.policy_category.lower()
            and not claim_is_candidate_travel
        ):
            continue

        lines = [ln.strip() for ln in ch.excerpt.splitlines() if ln.strip()]
        for i, line in enumerate(lines):
            low = line.lower()
            if re.match(r"^[•\-*]?\s*test\s+[a-z0-9]+\b", low):
                continue
            if not any(re.search(rf"\b{re.escape(kw)}\b", low) for kw in keywords):
                continue

            matches = list(currency_num_re.finditer(line))
            matched_text = line
            if not matches and i + 1 < len(lines):
                next_line = lines[i + 1]
                next_low = next_line.lower()
                if not any(re.search(rf"\b{re.escape(okw)}\b", next_low) for okw in other_keywords):
                    matches = list(currency_num_re.finditer(next_line))
                    matched_text = f"{line} {next_line}"

            for m in matches:
                amt = _parse_decimal_safe(m.group(1))
                if amt is None or amt <= Decimal("0.00"):
                    continue
                lim_currency = _detect_currency_from_match(m.group(0))
                if claim_currency and lim_currency != claim_currency.upper():
                    continue
                unit = (m.group(2) or "").strip()
                key = (ch.company_name, lim_currency, str(amt), unit.lower())
                if key not in seen:
                    seen.add(key)
                    findings.append(
                        {
                            "company_name": ch.company_name,
                            "currency": lim_currency,
                            "limit_amount": float(amt),
                            "unit": unit or None,
                            "document_name": ch.document_name,
                            "page_number": ch.page_number,
                            "section": ch.section,
                            "matched_line": matched_text[:220],
                        }
                    )
    return findings


def _extract_deadline_days_from_chunks(
    chunks: List[RetrievedPolicyChunk],
    claim_is_candidate_travel: bool,
) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    seen = set()
    pat = re.compile(r"(?:within|after|exceeding)\s+(\d{1,3})\s*(?:calendar\s+)?days", re.IGNORECASE)
    for ch in chunks:
        if "remuneration" in ch.policy_category.lower():
            continue
        if "candidate travel" in ch.policy_category.lower() and not claim_is_candidate_travel:
            continue
        for m in pat.finditer(ch.excerpt):
            val = int(m.group(1))
            if 1 <= val <= 365:
                key = (ch.company_name, val)
                if key not in seen:
                    seen.add(key)
                    found.append({"company_name": ch.company_name, "days": val})
    return found


def run_python_policy_checks(
    claim: Claim,
    retrieved_chunks: List[RetrievedPolicyChunk],
    target_company: Optional[str] = None,
) -> Dict[str, Any]:
    """Perform deterministic Python validations on claim fields, dates, amounts, and evidence."""
    actual_amount = Decimal(claim.total_amount).quantize(Decimal("0.01")) if claim.total_amount is not None else None
    claim_currency = (claim.currency or "INR").upper()
    ocr_text = claim.receipt.ocr_text if claim.receipt else None
    ocr_amount = extract_ocr_total_amount(ocr_text)

    purpose_low = (claim.expense_purpose or "").lower()
    claim_is_candidate_travel = (
        (target_company and target_company.strip().lower() == "microsoft")
        or "candidate" in purpose_low
        or "interview" in purpose_low
    )

    has_receipt = claim.receipt_id is not None
    ocr_readable = bool(ocr_text and len(re.findall(r"[A-Za-z0-9]", ocr_text)) >= 12)

    missing_items: List[str] = []
    if not has_receipt:
        missing_items.append("Supporting receipt or invoice file is not attached to this claim.")
    elif not ocr_readable:
        missing_items.append("Attached receipt has unreadable or insufficient extracted OCR text.")

    if actual_amount is None:
        missing_items.append("Employee-submitted total claim amount is missing.")
    if claim.receipt_date is None:
        missing_items.append("Receipt date is missing.")
    if not (claim.merchant_name and claim.merchant_name.strip()):
        missing_items.append("Merchant / vendor name is missing.")
    if not (claim.expense_purpose and claim.expense_purpose.strip()):
        missing_items.append("Business expense purpose is missing.")

    submission_ref_date: date = (
        claim.created_at.date() if isinstance(claim.created_at, datetime) else datetime.now(timezone.utc).date()
    )
    days_between_receipt_and_submission: Optional[int] = None
    if claim.receipt_date is not None:
        days_between_receipt_and_submission = (submission_ref_date - claim.receipt_date).days

    deadline_entries = _extract_deadline_days_from_chunks(
        retrieved_chunks, claim_is_candidate_travel=claim_is_candidate_travel
    )
    distinct_deadline_days = sorted({d["days"] for d in deadline_entries})
    deadline_days = distinct_deadline_days[0] if len(distinct_deadline_days) == 1 else None
    deadline_exceeded = (
        deadline_days is not None
        and days_between_receipt_and_submission is not None
        and days_between_receipt_and_submission > deadline_days
    )

    category_limits = _extract_category_limits_from_chunks(
        claim.expense_category or "Other",
        claim_currency=claim_currency,
        chunks=retrieved_chunks,
        claim_is_candidate_travel=claim_is_candidate_travel,
    )

    # Only detect numeric conflicts within the same company (and same currency)
    limits_by_company: Dict[str, set] = {}
    for item in category_limits:
        limits_by_company.setdefault(item["company_name"], set()).add(item["limit_amount"])
    same_company_conflict = any(len(vals) > 1 for vals in limits_by_company.values())

    distinct_amounts = sorted({item["limit_amount"] for item in category_limits})
    policy_conflict_detected = same_company_conflict or len(distinct_deadline_days) > 1

    allowed_limit: Optional[Decimal] = None
    excess_amount: Optional[Decimal] = None
    within_limit: Optional[bool] = None
    if len(distinct_amounts) == 1:
        allowed_limit = Decimal(str(distinct_amounts[0])).quantize(Decimal("0.01"))
        if actual_amount is not None:
            within_limit = actual_amount <= allowed_limit
            excess_amount = max(Decimal("0.00"), (actual_amount - allowed_limit).quantize(Decimal("0.01")))

    amount_mismatch_detected = False
    amount_difference: Optional[Decimal] = None
    if actual_amount is not None and ocr_amount is not None:
        amount_difference = (actual_amount - ocr_amount).quantize(Decimal("0.01"))
        if abs(amount_difference) > Decimal("1.00"):
            amount_mismatch_detected = True

    unresolved_issues = [
        f"{iss.field_name}: {iss.issue_description}"
        for iss in (claim.verification_issues or [])
        if not iss.resolved
    ]
    duplicate_flags = [
        f"Claim #{dc.possible_duplicate_id} ({dc.match_reason}, score {dc.similarity_score})"
        for dc in (claim.duplicate_checks or [])
        if dc.review_status in {DuplicateReviewStatus.PENDING.value, DuplicateReviewStatus.CONFIRMED_DUPLICATE.value}
    ]

    cat_keywords = [kw.lower() for kw in CATEGORY_QUERY_SYNONYMS.get(claim.expense_category or "Other", [])]
    category_matched_in_chunks = any(
        any(re.search(rf"\b{re.escape(kw)}\b", ch.excerpt.lower()) for kw in cat_keywords)
        for ch in retrieved_chunks
    )

    return {
        "actual_claimed_amount": float(actual_amount) if actual_amount is not None else None,
        "claim_currency": claim_currency,
        "ocr_extracted_amount": float(ocr_amount) if ocr_amount is not None else None,
        "amount_mismatch_detected": amount_mismatch_detected,
        "amount_difference": float(amount_difference) if amount_difference is not None else None,
        "has_receipt": has_receipt,
        "ocr_readable": ocr_readable,
        "claim_is_candidate_travel": claim_is_candidate_travel,
        "submission_reference_date": submission_ref_date.isoformat(),
        "receipt_date": claim.receipt_date.isoformat() if claim.receipt_date else None,
        "days_since_receipt": days_between_receipt_and_submission,
        "policy_deadline_days_found": distinct_deadline_days,
        "deadline_exceeded": deadline_exceeded,
        "category_matched_in_retrieved_policy": category_matched_in_chunks,
        "category_limits_found": category_limits,
        "allowed_limit": float(allowed_limit) if allowed_limit is not None else None,
        "excess_amount": float(excess_amount) if excess_amount is not None else None,
        "within_limit": within_limit,
        "policy_conflict_detected": policy_conflict_detected,
        "unresolved_verification_issues": unresolved_issues,
        "duplicate_flags": duplicate_flags,
        "missing_information": missing_items,
    }
