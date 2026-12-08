from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.models import Claim, User, VerificationIssue
from app.schemas.schemas import AdminDecisionRequest, ClaimDetailOut, PaginatedClaimsOut, UserOut
from app.services.claim_service import record_claim_history, serialize_claim, serialize_claim_detail
from app.services.email_service import (
    get_claim_submission_cycle,
    notify_claim_approved,
    notify_claim_correction,
    notify_claim_rejected,
)
from app.services.report_service import compute_analytics_summary
from app.utils.constants import ClaimStatus, IssueSeverity, UserRole, VerificationStatus
from app.utils.security import require_admin

router = APIRouter(prefix="/api/admin", tags=["Administration"])


class RoleUpdateRequest(BaseModel):
    role: UserRole


@router.get("/dashboard")
def admin_dashboard(
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    summary = compute_analytics_summary(db, user_id=None)
    total_users = db.query(User).count()
    summary["total_users"] = total_users
    return summary


@router.get("/claims", response_model=PaginatedClaimsOut)
def admin_list_claims(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    claim_status: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(Claim).outerjoin(User, Claim.user_id == User.id)
    if claim_status:
        q = q.filter(Claim.claim_status == claim_status)
    if verification_status:
        q = q.filter(Claim.verification_status == verification_status)
    if search and search.strip():
        term = search.strip()
        like = f"%{term}%"
        conditions = [
            User.name.ilike(like),
            User.email.ilike(like),
            Claim.merchant_name.ilike(like),
            Claim.receipt_number.ilike(like),
            Claim.expense_purpose.ilike(like),
            Claim.expense_category.ilike(like),
        ]
        id_candidate = term.lstrip("#")
        if id_candidate.isdigit():
            conditions.append(Claim.id == int(id_candidate))
        q = q.filter(or_(*conditions))

    total = q.count()
    items = (
        q.order_by(Claim.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedClaimsOut(
        items=[serialize_claim(c) for c in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.put("/claims/{claim_id}/approve", response_model=ClaimDetailOut)
def approve_claim(
    claim_id: int,
    background_tasks: BackgroundTasks,
    payload: AdminDecisionRequest = AdminDecisionRequest(),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    claim.claim_status = ClaimStatus.APPROVED.value
    db.query(VerificationIssue).filter(
        VerificationIssue.claim_id == claim.id,
        VerificationIssue.field_name == "admin_rejection",
        VerificationIssue.resolved == False,  # noqa: E712
    ).update({"resolved": True}, synchronize_session=False)
    record_claim_history(
        db,
        claim_id=claim.id,
        action="Claim Approved",
        performed_by=admin_user.id,
        comments=payload.comments or "Approved by administrator.",
    )
    db.commit()
    db.refresh(claim)

    sub_cycle = get_claim_submission_cycle(db, claim.id)
    owner = claim.user
    background_tasks.add_task(
        notify_claim_approved,
        employee_email=owner.email if owner else None,
        employee_name=owner.name if owner else "Employee",
        claim_id=claim.id,
        merchant_name=claim.merchant_name,
        approved_amount=claim.total_amount,
        currency=claim.currency,
        approval_date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        admin_note=payload.comments,
        submission_cycle=sub_cycle,
    )
    return serialize_claim_detail(claim)


@router.put("/claims/{claim_id}/reject", response_model=ClaimDetailOut)
def reject_claim(
    claim_id: int,
    background_tasks: BackgroundTasks,
    payload: AdminDecisionRequest = AdminDecisionRequest(),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    reason = (payload.comments or "").strip() or "Rejected by administrator. Please review and resubmit."
    claim.claim_status = ClaimStatus.REJECTED.value
    claim.verification_status = VerificationStatus.NEEDS_VERIFICATION.value

    db.add(
        VerificationIssue(
            claim_id=claim.id,
            field_name="admin_rejection",
            issue_description=reason,
            severity=IssueSeverity.HIGH.value,
            resolved=False,
        )
    )

    record_claim_history(
        db,
        claim_id=claim.id,
        action="Claim Rejected",
        performed_by=admin_user.id,
        comments=reason,
    )
    db.commit()
    db.refresh(claim)

    sub_cycle = get_claim_submission_cycle(db, claim.id)
    owner = claim.user
    background_tasks.add_task(
        notify_claim_rejected,
        employee_email=owner.email if owner else None,
        employee_name=owner.name if owner else "Employee",
        claim_id=claim.id,
        merchant_name=claim.merchant_name,
        claimed_amount=claim.total_amount,
        currency=claim.currency,
        rejection_reason=reason,
        rejection_date=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        submission_cycle=sub_cycle,
    )
    return serialize_claim_detail(claim)


@router.put("/claims/{claim_id}/request-correction", response_model=ClaimDetailOut)
def request_claim_correction(
    claim_id: int,
    background_tasks: BackgroundTasks,
    payload: AdminDecisionRequest = AdminDecisionRequest(),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    details = (payload.comments or "").strip() or "Administrator requested corrections on claim fields or receipt details."
    claim.claim_status = ClaimStatus.PENDING_VERIFICATION.value
    claim.verification_status = VerificationStatus.NEEDS_VERIFICATION.value

    db.add(
        VerificationIssue(
            claim_id=claim.id,
            field_name="admin_correction",
            issue_description=details,
            severity=IssueSeverity.MEDIUM.value,
            resolved=False,
        )
    )

    record_claim_history(
        db,
        claim_id=claim.id,
        action="Correction Requested",
        performed_by=admin_user.id,
        comments=details,
    )
    db.commit()
    db.refresh(claim)

    sub_cycle = get_claim_submission_cycle(db, claim.id)
    owner = claim.user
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


@router.get("/users", response_model=List[UserOut])
def admin_list_users(
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.desc()).all()
    return [UserOut.model_validate(u) for u in users]


@router.put("/users/{user_id}/role", response_model=UserOut)
def admin_update_user_role(
    user_id: int,
    payload: RoleUpdateRequest,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if user.id == admin_user.id and payload.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own admin role.",
        )
    user.role = payload.role.value
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)
