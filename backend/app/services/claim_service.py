import json
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.models.models import (
    Claim,
    ClaimHistory,
    DuplicateCheck,
    User,
    VerificationIssue,
)
from app.schemas.schemas import (
    ClaimDetailOut,
    ClaimHistoryOut,
    ClaimOut,
    DuplicateCheckOut,
    LineItem,
    ReceiptOut,
    VerificationIssueOut,
)
from app.utils.constants import DuplicateReviewStatus


def _parse_line_items(raw_json: Optional[str]) -> List[LineItem]:
    if not raw_json:
        return []
    try:
        data = json.loads(raw_json)
        return [LineItem.model_validate(item) for item in data if isinstance(item, dict)]
    except Exception:
        return []


def _parse_confidence(raw_json: Optional[str]) -> Dict[str, float]:
    if not raw_json:
        return {}
    try:
        data = json.loads(raw_json)
        return {str(k): float(v) for k, v in data.items() if v is not None}
    except Exception:
        return {}


def serialize_receipt(receipt) -> Optional[ReceiptOut]:
    if receipt is None:
        return None
    return ReceiptOut(
        id=receipt.id,
        receipt_uid=receipt.receipt_uid,
        user_id=receipt.user_id,
        original_filename=receipt.original_filename,
        stored_filename=receipt.stored_filename,
        file_hash=receipt.file_hash,
        mime_type=receipt.mime_type,
        file_size=receipt.file_size,
        ocr_text=receipt.ocr_text,
        ocr_confidence=receipt.ocr_confidence,
        processing_status=receipt.processing_status,
        error_message=receipt.error_message,
        created_at=receipt.created_at,
        claim_id=receipt.claim.id if receipt.claim else None,
    )


def serialize_claim(claim: Claim) -> ClaimOut:
    unresolved_count = sum(1 for iss in claim.verification_issues if not iss.resolved)
    dup_count = sum(
        1 for dc in claim.duplicate_checks
        if dc.review_status == DuplicateReviewStatus.PENDING.value
    )
    return ClaimOut(
        id=claim.id,
        user_id=claim.user_id,
        receipt_id=claim.receipt_id,
        receipt_uid=claim.receipt.receipt_uid if claim.receipt else None,
        user_name=claim.user.name if claim.user else None,
        user_email=claim.user.email if claim.user else None,
        merchant_name=claim.merchant_name,
        receipt_number=claim.receipt_number,
        receipt_date=claim.receipt_date,
        total_amount=claim.total_amount,
        currency=claim.currency,
        tax_amount=claim.tax_amount,
        expense_purpose=claim.expense_purpose,
        expense_category=claim.expense_category,
        payment_method=claim.payment_method,
        items=_parse_line_items(claim.line_items_json),
        confidence=_parse_confidence(claim.confidence_json),
        purpose_inferred=claim.purpose_inferred,
        is_demo_extraction=claim.is_demo_extraction,
        claim_status=claim.claim_status,
        verification_status=claim.verification_status,
        unresolved_issues_count=unresolved_count,
        duplicate_flags_count=dup_count,
        created_at=claim.created_at,
        updated_at=claim.updated_at,
    )


def serialize_claim_detail(claim: Claim) -> ClaimDetailOut:
    base = serialize_claim(claim)
    issues = [VerificationIssueOut.model_validate(iss) for iss in claim.verification_issues]
    history = [
        ClaimHistoryOut(
            id=h.id,
            claim_id=h.claim_id,
            action=h.action,
            comments=h.comments,
            performed_by=h.performed_by,
            performer_name=h.performer.name if h.performer else "System",
            created_at=h.created_at,
        )
        for h in claim.history
    ]
    dups = [
        DuplicateCheckOut(
            id=dc.id,
            claim_id=dc.claim_id,
            possible_duplicate_id=dc.possible_duplicate_id,
            similarity_score=dc.similarity_score,
            match_reason=dc.match_reason,
            review_status=dc.review_status,
            created_at=dc.created_at,
            duplicate_merchant_name=dc.possible_duplicate.merchant_name if dc.possible_duplicate else None,
            duplicate_receipt_date=dc.possible_duplicate.receipt_date if dc.possible_duplicate else None,
            duplicate_total_amount=dc.possible_duplicate.total_amount if dc.possible_duplicate else None,
            duplicate_claim_status=dc.possible_duplicate.claim_status if dc.possible_duplicate else None,
        )
        for dc in claim.duplicate_checks
    ]
    return ClaimDetailOut(
        **base.model_dump(),
        receipt=serialize_receipt(claim.receipt),
        verification_issues=issues,
        history=history,
        duplicate_checks=dups,
    )


def record_claim_history(
    db: Session,
    claim_id: int,
    action: str,
    performed_by: Optional[int],
    comments: Optional[str] = None,
) -> ClaimHistory:
    entry = ClaimHistory(
        claim_id=claim_id,
        action=action,
        comments=comments,
        performed_by=performed_by,
    )
    db.add(entry)
    db.flush()
    return entry
