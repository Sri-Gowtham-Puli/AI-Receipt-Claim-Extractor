from decimal import Decimal
import re
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.models import Claim, DuplicateCheck, Receipt, VerificationIssue
from app.utils.constants import DuplicateReviewStatus, IssueSeverity, VerificationStatus


def _norm(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[^a-z0-9]", "", val.lower())


def run_duplicate_detection(
    db: Session,
    claim: Claim,
    semantic_candidates: Optional[List[Tuple[int, float]]] = None,
) -> List[DuplicateCheck]:
    """
    Detect possible duplicate claims using:
    1. File hash comparison
    2. Receipt number comparison
    3. Merchant + date + amount comparison
    4. Optional semantic similarity (ChromaDB / FAISS)
    Flags duplicates for verification without auto-rejecting.
    """
    # Remove prior pending duplicate checks for this claim before re-evaluating
    db.query(DuplicateCheck).filter(
        DuplicateCheck.claim_id == claim.id,
        DuplicateCheck.review_status == DuplicateReviewStatus.PENDING.value,
    ).delete(synchronize_session=False)

    existing_resolved = {
        dc.possible_duplicate_id
        for dc in db.query(DuplicateCheck).filter(DuplicateCheck.claim_id == claim.id).all()
    }

    matches: Dict[int, Tuple[Decimal, List[str]]] = {}  # other_claim_id -> (score, reasons)

    def add_match(other_id: int, score: Decimal, reason: str) -> None:
        if other_id == claim.id or other_id in existing_resolved:
            return
        if other_id not in matches:
            matches[other_id] = (score, [reason])
        else:
            prev_score, reasons = matches[other_id]
            if reason not in reasons:
                reasons.append(reason)
            matches[other_id] = (max(prev_score, score), reasons)

    # 1. File hash comparison
    if claim.receipt and claim.receipt.file_hash:
        dup_receipts = (
            db.query(Receipt)
            .filter(
                Receipt.file_hash == claim.receipt.file_hash,
                Receipt.id != claim.receipt.id,
            )
            .all()
        )
        for rec in dup_receipts:
            if rec.claim:
                add_match(rec.claim.id, Decimal("1.0000"), "Exact file hash match")

    # Fetch other claims for attribute checks
    other_claims = db.query(Claim).filter(Claim.id != claim.id).all()
    norm_merchant = _norm(claim.merchant_name)
    norm_rec_num = _norm(claim.receipt_number)

    for other in other_claims:
        # 2. Receipt number comparison
        if norm_rec_num and _norm(other.receipt_number) == norm_rec_num:
            # Higher score if merchant also matches or is unknown
            other_merch = _norm(other.merchant_name)
            if not norm_merchant or not other_merch or norm_merchant == other_merch:
                add_match(other.id, Decimal("0.9600"), "Matching receipt number")

        # 3. Merchant + Date + Amount comparison
        if (
            norm_merchant
            and _norm(other.merchant_name) == norm_merchant
            and claim.receipt_date is not None
            and other.receipt_date == claim.receipt_date
            and claim.total_amount is not None
            and other.total_amount is not None
            and abs(claim.total_amount - other.total_amount) <= Decimal("0.01")
        ):
            add_match(other.id, Decimal("0.9400"), "Same merchant, date, and amount")

    # 4. Semantic similarity candidates
    if semantic_candidates:
        for other_id, sim in semantic_candidates:
            if sim >= 0.90 and other_id != claim.id:
                score = Decimal(str(round(min(max(sim, 0.0), 0.9999), 4)))
                add_match(other_id, score, f"High semantic similarity ({sim:.0%})")

    created_checks: List[DuplicateCheck] = []
    for other_id, (score, reasons) in matches.items():
        dc = DuplicateCheck(
            claim_id=claim.id,
            possible_duplicate_id=other_id,
            similarity_score=score,
            match_reason="; ".join(reasons),
            review_status=DuplicateReviewStatus.PENDING.value,
        )
        db.add(dc)
        created_checks.append(dc)

    if created_checks:
        # Add a verification issue flagging potential duplicate without auto-rejecting
        existing_dup_issue = (
            db.query(VerificationIssue)
            .filter(
                VerificationIssue.claim_id == claim.id,
                VerificationIssue.field_name == "duplicate_check",
                VerificationIssue.resolved == False,  # noqa: E712
            )
            .first()
        )
        if not existing_dup_issue:
            db.add(
                VerificationIssue(
                    claim_id=claim.id,
                    field_name="duplicate_check",
                    issue_description=f"Possible duplicate detected ({len(created_checks)} matching claim(s)). Please review before approval.",
                    severity=IssueSeverity.MEDIUM.value,
                    resolved=False,
                )
            )
        claim.verification_status = VerificationStatus.NEEDS_VERIFICATION.value

    db.flush()
    return created_checks
