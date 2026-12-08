from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.models import Claim, DuplicateCheck, User, VerificationIssue
from app.schemas.schemas import (
    ClaimDetailOut,
    DuplicateCheckOut,
    DuplicateReviewUpdate,
    VerificationIssueOut,
    VerificationIssueUpdate,
    VerifyClaimRequest,
)
from app.services.claim_service import record_claim_history, serialize_claim_detail
from app.services.email_service import get_claim_submission_cycle, notify_claim_correction
from app.utils.constants import (
    ClaimStatus,
    DuplicateReviewStatus,
    UserRole,
    VerificationStatus,
)
from app.utils.security import get_current_user

router = APIRouter(prefix="/api", tags=["Verification"])


@router.get("/verification/issues", response_model=List[VerificationIssueOut])
def list_verification_issues(
    resolved: Optional[bool] = Query(default=None),
    claim_id: Optional[int] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(VerificationIssue).join(Claim, VerificationIssue.claim_id == Claim.id)
    if current_user.role != UserRole.ADMIN.value:
        q = q.filter(Claim.user_id == current_user.id)
    if resolved is not None:
        q = q.filter(VerificationIssue.resolved == resolved)
    if claim_id is not None:
        q = q.filter(VerificationIssue.claim_id == claim_id)
    return q.order_by(VerificationIssue.created_at.desc()).all()


@router.put("/verification/issues/{issue_id}", response_model=VerificationIssueOut)
def update_verification_issue(
    issue_id: int,
    payload: VerificationIssueUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = db.query(VerificationIssue).filter(VerificationIssue.id == issue_id).first()
    if not issue:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification issue not found.")
    claim = issue.claim
    if current_user.role != UserRole.ADMIN.value and claim.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    issue.resolved = payload.resolved
    db.flush()

    unresolved_cnt = (
        db.query(VerificationIssue)
        .filter(VerificationIssue.claim_id == claim.id, VerificationIssue.resolved == False)  # noqa: E712
        .count()
    )
    claim.verification_status = (
        VerificationStatus.NEEDS_VERIFICATION.value
        if unresolved_cnt > 0
        else VerificationStatus.VERIFIED.value
    )
    record_claim_history(
        db,
        claim_id=claim.id,
        action="Issue Resolved" if payload.resolved else "Issue Reopened",
        performed_by=current_user.id,
        comments=f"{issue.field_name}: {issue.issue_description}",
    )
    db.commit()
    db.refresh(issue)
    return issue


@router.put("/verification/duplicates/{dup_id}", response_model=DuplicateCheckOut)
def review_duplicate_flag(
    dup_id: int,
    payload: DuplicateReviewUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    dc = db.query(DuplicateCheck).filter(DuplicateCheck.id == dup_id).first()
    if not dc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Duplicate check record not found.")
    claim = dc.claim
    if current_user.role != UserRole.ADMIN.value and claim.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    dc.review_status = payload.review_status
    if payload.review_status == DuplicateReviewStatus.DISMISSED.value:
        # Resolve duplicate verification issue if no pending duplicate checks remain
        pending_dups = (
            db.query(DuplicateCheck)
            .filter(
                DuplicateCheck.claim_id == claim.id,
                DuplicateCheck.id != dc.id,
                DuplicateCheck.review_status == DuplicateReviewStatus.PENDING.value,
            )
            .count()
        )
        if pending_dups == 0:
            db.query(VerificationIssue).filter(
                VerificationIssue.claim_id == claim.id,
                VerificationIssue.field_name == "duplicate_check",
            ).update({"resolved": True}, synchronize_session=False)

            unresolved_cnt = (
                db.query(VerificationIssue)
                .filter(VerificationIssue.claim_id == claim.id, VerificationIssue.resolved == False)  # noqa: E712
                .count()
            )
            if unresolved_cnt == 0:
                claim.verification_status = VerificationStatus.VERIFIED.value

    record_claim_history(
        db,
        claim_id=claim.id,
        action=f"Duplicate Flag {payload.review_status}",
        performed_by=current_user.id,
        comments=f"Related Claim #{dc.possible_duplicate_id} ({dc.match_reason})",
    )
    db.commit()
    db.refresh(dc)
    return DuplicateCheckOut(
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


@router.post("/claims/{claim_id}/verify", response_model=ClaimDetailOut)
def verify_claim(
    claim_id: int,
    payload: VerifyClaimRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")
    if current_user.role != UserRole.ADMIN.value and claim.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    # Ensure core required fields are populated before marking verified
    if payload.mark_verified:
        missing = []
        if not claim.merchant_name:
            missing.append("merchant_name")
        if claim.receipt_date is None:
            missing.append("receipt_date")
        if claim.total_amount is None or claim.total_amount <= 0:
            missing.append("total_amount")
        if not claim.expense_purpose:
            missing.append("expense_purpose")
        if missing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot verify claim while required fields are missing/invalid: {', '.join(missing)}.",
            )

        claim.purpose_inferred = False
        if payload.resolve_all_issues:
            db.query(VerificationIssue).filter(
                VerificationIssue.claim_id == claim.id
            ).update({"resolved": True}, synchronize_session=False)
        claim.verification_status = VerificationStatus.VERIFIED.value
        if claim.claim_status == ClaimStatus.PENDING_VERIFICATION.value:
            claim.claim_status = ClaimStatus.SUBMITTED.value
    else:
        claim.verification_status = VerificationStatus.NEEDS_VERIFICATION.value

    record_claim_history(
        db,
        claim_id=claim.id,
        action="Manual Verification" if payload.mark_verified else "Flagged for Verification",
        performed_by=current_user.id,
        comments=payload.comments or "Verified manually.",
    )
    db.commit()
    db.refresh(claim)

    if not payload.mark_verified and current_user.role == UserRole.ADMIN.value:
        owner = claim.user
        open_issues = [iss.issue_description for iss in claim.verification_issues if not iss.resolved]
        details = payload.comments or ("; ".join(open_issues[:4]) if open_issues else "Please review and correct your claim details.")
        sub_cycle = get_claim_submission_cycle(db, claim.id)
        background_tasks.add_task(
            notify_claim_correction,
            employee_email=owner.email if owner else None,
            employee_name=owner.name if owner else "Employee",
            claim_id=claim.id,
            merchant_name=claim.merchant_name,
            claimed_amount=claim.total_amount,
            currency=claim.currency,
            correction_details=details,
            submission_cycle=sub_cycle,
        )

    return serialize_claim_detail(claim)
