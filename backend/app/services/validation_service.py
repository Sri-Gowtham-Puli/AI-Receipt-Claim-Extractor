import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.models import Claim, Receipt, VerificationIssue
from app.utils.constants import IssueSeverity, VerificationStatus


def detect_claim_issues(
    db: Session,
    claim: Claim,
    receipt: Optional[Receipt] = None,
    raw_date_str: Optional[str] = None,
    uncertain_fields: Optional[List[str]] = None,
    confidence: Optional[Dict[str, float]] = None,
    ocr_warnings: Optional[List[str]] = None,
) -> List[VerificationIssue]:
    """
    Evaluate a claim for missing, invalid, conflicting, or unconfirmed fields.
    Replaces unresolved auto-generated issues for this claim and updates verification_status.
    """
    # Clear previous unresolved issues so re-validation reflects current edits cleanly
    db.query(VerificationIssue).filter(
        VerificationIssue.claim_id == claim.id,
        VerificationIssue.resolved == False,  # noqa: E712
    ).delete(synchronize_session=False)

    issues_to_add: List[Tuple[str, str, str]] = []  # (field_name, description, severity)

    # 1. Merchant Name
    if not claim.merchant_name or not claim.merchant_name.strip():
        issues_to_add.append((
            "merchant_name",
            "Merchant name is missing.",
            IssueSeverity.HIGH.value,
        ))

    # 2. Receipt Date
    if claim.receipt_date is None:
        if raw_date_str:
            issues_to_add.append((
                "receipt_date",
                f"Invalid or ambiguous receipt date format ('{raw_date_str}'). Please enter YYYY-MM-DD.",
                IssueSeverity.HIGH.value,
            ))
        else:
            issues_to_add.append((
                "receipt_date",
                "Receipt date is missing.",
                IssueSeverity.HIGH.value,
            ))
    elif claim.receipt_date > date.today() + timedelta(days=2):
        issues_to_add.append((
            "receipt_date",
            f"Receipt date ({claim.receipt_date.isoformat()}) is in the future. Please verify.",
            IssueSeverity.MEDIUM.value,
        ))

    # 3. Total Amount
    if claim.total_amount is None:
        issues_to_add.append((
            "total_amount",
            "Total amount is missing.",
            IssueSeverity.HIGH.value,
        ))
    elif claim.total_amount <= Decimal("0.00"):
        issues_to_add.append((
            "total_amount",
            f"Total amount must be positive (found {claim.total_amount}).",
            IssueSeverity.HIGH.value,
        ))

    # 4. Tax vs Total conflict
    if claim.tax_amount is not None:
        if claim.tax_amount < Decimal("0.00"):
            issues_to_add.append((
                "tax_amount",
                f"Tax amount cannot be negative ({claim.tax_amount}).",
                IssueSeverity.HIGH.value,
            ))
        elif claim.total_amount is not None and claim.tax_amount > claim.total_amount:
            issues_to_add.append((
                "tax_amount",
                f"Conflicting amounts: tax amount ({claim.tax_amount}) exceeds total amount ({claim.total_amount}).",
                IssueSeverity.HIGH.value,
            ))

    # 5. Line items sum vs Total conflict
    if claim.line_items_json and claim.total_amount is not None and claim.total_amount > Decimal("0.00"):
        try:
            items = json.loads(claim.line_items_json)
            item_totals = [
                Decimal(str(it["total_price"]))
                for it in items
                if isinstance(it, dict) and it.get("total_price") is not None
            ]
            if item_totals:
                items_sum = sum(item_totals, Decimal("0.00"))
                tax = claim.tax_amount or Decimal("0.00")
                # Flag if total_amount is significantly lower than items_sum or differs beyond tax+rounding
                diff_without_tax = abs(claim.total_amount - items_sum)
                diff_with_tax = abs(claim.total_amount - (items_sum + tax))
                if min(diff_without_tax, diff_with_tax) > max(Decimal("5.00"), claim.total_amount * Decimal("0.15")):
                    issues_to_add.append((
                        "total_amount",
                        f"Conflicting amounts: line items sum to {items_sum} (+ tax {tax}), but total is {claim.total_amount}.",
                        IssueSeverity.MEDIUM.value,
                    ))
        except Exception:
            pass

    # 6. Expense Purpose (required & distinguish inferred)
    if not claim.expense_purpose or not claim.expense_purpose.strip():
        issues_to_add.append((
            "expense_purpose",
            "Expense purpose is missing.",
            IssueSeverity.HIGH.value,
        ))
    elif claim.purpose_inferred:
        issues_to_add.append((
            "expense_purpose",
            "Expense purpose was inferred by AI and requires manual confirmation.",
            IssueSeverity.MEDIUM.value,
        ))

    # 7. OCR Quality & Uncertain AI Fields check
    if receipt is not None:
        if not receipt.ocr_text or len(receipt.ocr_text.strip()) < 15:
            issues_to_add.append((
                "ocr_text",
                "Unreadable or sparse receipt text extracted. Please verify all fields manually.",
                IssueSeverity.HIGH.value,
            ))
        elif receipt.ocr_confidence is not None and Decimal(str(receipt.ocr_confidence)) < Decimal("0.55"):
            issues_to_add.append((
                "ocr_text",
                f"Low OCR confidence ({float(receipt.ocr_confidence):.0%}). Receipt image/PDF scan may be blurry or rotated.",
                IssueSeverity.MEDIUM.value,
            ))

    if ocr_warnings:
        for warn in ocr_warnings:
            if not any(f == "ocr_text" and warn in d for f, d, _ in issues_to_add):
                issues_to_add.append((
                    "ocr_text",
                    warn,
                    IssueSeverity.MEDIUM.value,
                ))

    flagged_uncertain = set(uncertain_fields or [])
    if confidence:
        for fname, score in confidence.items():
            if score is not None and 0.0 < float(score) < 0.70:
                flagged_uncertain.add(fname)

    for fname in sorted(flagged_uncertain):
        if not any(f == fname for f, _, _ in issues_to_add):
            issues_to_add.append((
                fname,
                f"Uncertain value for '{fname}' due to unclear OCR text — please verify manually.",
                IssueSeverity.MEDIUM.value,
            ))

    created: List[VerificationIssue] = []
    for field_name, desc, severity in issues_to_add:
        issue = VerificationIssue(
            claim_id=claim.id,
            field_name=field_name,
            issue_description=desc,
            severity=severity,
            resolved=False,
        )
        db.add(issue)
        created.append(issue)

    db.flush()

    # Check if any unresolved issues remain (including any manually kept ones)
    unresolved_count = (
        db.query(VerificationIssue)
        .filter(
            VerificationIssue.claim_id == claim.id,
            VerificationIssue.resolved == False,  # noqa: E712
        )
        .count()
    )

    claim.verification_status = (
        VerificationStatus.NEEDS_VERIFICATION.value
        if unresolved_count > 0
        else VerificationStatus.VERIFIED.value
    )
    db.flush()
    return created
