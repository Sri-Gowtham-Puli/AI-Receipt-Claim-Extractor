from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.models.models import Claim, Receipt, User, VerificationIssue
from app.utils.constants import ClaimStatus, UserRole


def _to_float(val: Optional[Decimal]) -> float:
    if val is None:
        return 0.0
    return float(Decimal(str(val)).quantize(Decimal("0.01")))


def format_money(amount: Optional[Decimal | float], currency: str = "INR") -> str:
    val = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    return f"{currency} {val:,.2f}"


def _serialize_claim_brief(claim: Claim, include_employee: bool = False) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "claim_id": claim.id,
        "merchant_name": claim.merchant_name or "Unknown Merchant",
        "receipt_date": claim.receipt_date.isoformat() if claim.receipt_date else None,
        "total_amount": _to_float(claim.total_amount),
        "formatted_amount": format_money(claim.total_amount, claim.currency) if claim.total_amount is not None else None,
        "currency": claim.currency or "INR",
        "expense_category": claim.expense_category,
        "expense_purpose": claim.expense_purpose,
        "claim_status": claim.claim_status,
        "verification_status": claim.verification_status,
        "created_at": claim.created_at.strftime("%Y-%m-%d %H:%M") if claim.created_at else None,
    }
    if include_employee:
        item["employee_id"] = claim.user_id
        item["employee_name"] = claim.user.name if claim.user else None
        item["employee_email"] = claim.user.email if claim.user else None
    return item


def _month_bounds(year: Optional[int] = None, month: Optional[int] = None) -> tuple[date, date]:
    today = datetime.now(timezone.utc).date()
    y = year or today.year
    m = month or today.month
    start = date(y, m, 1)
    if m == 12:
        end = date(y + 1, 1, 1)
    else:
        end = date(y, m + 1, 1)
    return start, end


# ---------------- Employee Scoped Queries (strictly user_id == current_user.id) ---------------- #

def get_employee_summary(db: Session, user: User) -> Dict[str, Any]:
    claims = db.query(Claim).filter(Claim.user_id == user.id).all()
    receipts_count = db.query(Receipt).filter(Receipt.user_id == user.id).count()

    status_counts = {
        ClaimStatus.DRAFT.value: 0,
        ClaimStatus.SUBMITTED.value: 0,
        ClaimStatus.PENDING_VERIFICATION.value: 0,
        ClaimStatus.APPROVED.value: 0,
        ClaimStatus.REJECTED.value: 0,
    }
    total_claimed = Decimal("0.00")
    total_approved = Decimal("0.00")

    for c in claims:
        status_counts[c.claim_status] = status_counts.get(c.claim_status, 0) + 1
        amt = c.total_amount or Decimal("0.00")
        total_claimed += amt
        if c.claim_status == ClaimStatus.APPROVED.value:
            total_approved += amt

    submitted_total = len(claims) - status_counts[ClaimStatus.DRAFT.value]
    awaiting_approval = (
        status_counts[ClaimStatus.SUBMITTED.value]
        + status_counts[ClaimStatus.PENDING_VERIFICATION.value]
    )

    open_issues = (
        db.query(VerificationIssue)
        .join(Claim, VerificationIssue.claim_id == Claim.id)
        .filter(Claim.user_id == user.id, VerificationIssue.resolved == False)  # noqa: E712
        .count()
    )

    return {
        "employee_id": user.id,
        "employee_name": user.name,
        "total_claims": len(claims),
        "submitted_claims_count": submitted_total,
        "draft_count": status_counts[ClaimStatus.DRAFT.value],
        "submitted_count": status_counts[ClaimStatus.SUBMITTED.value],
        "pending_verification_count": status_counts[ClaimStatus.PENDING_VERIFICATION.value],
        "awaiting_approval_count": awaiting_approval,
        "approved_count": status_counts[ClaimStatus.APPROVED.value],
        "rejected_count": status_counts[ClaimStatus.REJECTED.value],
        "total_claimed_amount": float(total_claimed),
        "formatted_total_claimed": format_money(total_claimed),
        "total_approved_amount": float(total_approved),
        "formatted_total_approved": format_money(total_approved),
        "receipts_uploaded": receipts_count,
        "open_verification_issues": open_issues,
    }


def get_employee_latest_claim(db: Session, user: User) -> Dict[str, Any]:
    claim = (
        db.query(Claim)
        .filter(Claim.user_id == user.id)
        .order_by(Claim.created_at.desc(), Claim.id.desc())
        .first()
    )
    return {
        "employee_id": user.id,
        "latest_claim": _serialize_claim_brief(claim) if claim else None,
    }


def get_employee_recent_claims(db: Session, user: User, limit: int = 5) -> Dict[str, Any]:
    claims = (
        db.query(Claim)
        .filter(Claim.user_id == user.id)
        .order_by(Claim.created_at.desc(), Claim.id.desc())
        .limit(limit)
        .all()
    )
    return {
        "employee_id": user.id,
        "count": len(claims),
        "claims": [_serialize_claim_brief(c) for c in claims],
    }


def get_employee_highest_expense(db: Session, user: User) -> Dict[str, Any]:
    claim = (
        db.query(Claim)
        .filter(Claim.user_id == user.id, Claim.total_amount.isnot(None))
        .order_by(Claim.total_amount.desc(), Claim.created_at.desc())
        .first()
    )
    return {
        "employee_id": user.id,
        "highest_claim": _serialize_claim_brief(claim) if claim else None,
    }


def get_employee_awaiting_approval(db: Session, user: User) -> Dict[str, Any]:
    claims = (
        db.query(Claim)
        .filter(
            Claim.user_id == user.id,
            Claim.claim_status.in_([ClaimStatus.SUBMITTED.value, ClaimStatus.PENDING_VERIFICATION.value]),
        )
        .order_by(Claim.created_at.desc())
        .all()
    )
    total_pending = sum((c.total_amount or Decimal("0.00")) for c in claims)
    return {
        "employee_id": user.id,
        "count": len(claims),
        "formatted_total_pending": format_money(total_pending),
        "claims": [_serialize_claim_brief(c) for c in claims],
    }


def get_employee_claims_filtered(
    db: Session,
    user: User,
    status: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    min_amount: Optional[Decimal] = None,
    max_amount: Optional[Decimal] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    q = db.query(Claim).filter(Claim.user_id == user.id)
    if status:
        q = q.filter(Claim.claim_status == status)
    if min_amount is not None:
        q = q.filter(Claim.total_amount >= min_amount)
    if max_amount is not None:
        q = q.filter(Claim.total_amount <= max_amount)

    claims = q.order_by(Claim.created_at.desc()).all()

    if month is not None or year is not None:
        start_d, end_d = _month_bounds(year, month)
        filtered: List[Claim] = []
        for c in claims:
            ref = c.receipt_date or (c.created_at.date() if c.created_at else None)
            if ref and start_d <= ref < end_d:
                filtered.append(c)
        claims = filtered

    total_amt = sum((c.total_amount or Decimal("0.00")) for c in claims)
    return {
        "employee_id": user.id,
        "count": len(claims),
        "total_amount": float(total_amt),
        "formatted_total_amount": format_money(total_amt),
        "filters": {
            "status": status,
            "month": month,
            "year": year,
            "min_amount": float(min_amount) if min_amount is not None else None,
            "max_amount": float(max_amount) if max_amount is not None else None,
        },
        "claims": [_serialize_claim_brief(c) for c in claims[:limit]],
    }


# ---------------- Admin Scoped Queries (requires role == 'admin') ---------------- #

def _assert_admin(user: User) -> None:
    if user.role != UserRole.ADMIN.value:
        raise PermissionError("Administrator privileges required.")


def get_admin_overview(db: Session, admin_user: User) -> Dict[str, Any]:
    _assert_admin(admin_user)

    employee_count = db.query(User).filter(User.role == UserRole.EMPLOYEE.value).count()
    admin_count = db.query(User).filter(User.role == UserRole.ADMIN.value).count()
    claims = db.query(Claim).all()

    status_counts = {
        ClaimStatus.DRAFT.value: 0,
        ClaimStatus.SUBMITTED.value: 0,
        ClaimStatus.PENDING_VERIFICATION.value: 0,
        ClaimStatus.APPROVED.value: 0,
        ClaimStatus.REJECTED.value: 0,
    }
    total_claimed = Decimal("0.00")
    total_approved = Decimal("0.00")

    start_d, end_d = _month_bounds()
    this_month_total = Decimal("0.00")
    this_month_count = 0

    for c in claims:
        status_counts[c.claim_status] = status_counts.get(c.claim_status, 0) + 1
        amt = c.total_amount or Decimal("0.00")
        total_claimed += amt
        if c.claim_status == ClaimStatus.APPROVED.value:
            total_approved += amt
        ref = c.receipt_date or (c.created_at.date() if c.created_at else None)
        if ref and start_d <= ref < end_d:
            this_month_total += amt
            this_month_count += 1

    waiting_review = (
        status_counts[ClaimStatus.SUBMITTED.value]
        + status_counts[ClaimStatus.PENDING_VERIFICATION.value]
    )
    submitted_non_draft = len(claims) - status_counts[ClaimStatus.DRAFT.value]

    return {
        "registered_employees": employee_count,
        "registered_admins": admin_count,
        "total_users": employee_count + admin_count,
        "total_claims": len(claims),
        "submitted_claims_count": submitted_non_draft,
        "draft_count": status_counts[ClaimStatus.DRAFT.value],
        "submitted_count": status_counts[ClaimStatus.SUBMITTED.value],
        "pending_verification_count": status_counts[ClaimStatus.PENDING_VERIFICATION.value],
        "waiting_admin_review_count": waiting_review,
        "approved_count": status_counts[ClaimStatus.APPROVED.value],
        "rejected_count": status_counts[ClaimStatus.REJECTED.value],
        "total_claimed_amount": float(total_claimed),
        "formatted_total_claimed": format_money(total_claimed),
        "total_approved_amount": float(total_approved),
        "formatted_total_approved": format_money(total_approved),
        "this_month_label": start_d.strftime("%B %Y"),
        "this_month_claim_count": this_month_count,
        "this_month_total_amount": float(this_month_total),
        "formatted_this_month_total": format_money(this_month_total),
    }


def get_admin_top_employees(db: Session, admin_user: User, limit: int = 10) -> Dict[str, Any]:
    _assert_admin(admin_user)
    rows = (
        db.query(
            User.id,
            User.name,
            User.email,
            User.department,
            func.count(Claim.id).label("claim_count"),
            func.coalesce(func.sum(Claim.total_amount), 0).label("total_amount"),
        )
        .join(Claim, Claim.user_id == User.id)
        .group_by(User.id, User.name, User.email, User.department)
        .order_by(desc("claim_count"), desc("total_amount"))
        .limit(limit)
        .all()
    )
    employees = [
        {
            "employee_id": r.id,
            "name": r.name,
            "email": r.email,
            "department": r.department,
            "claim_count": int(r.claim_count),
            "total_amount": _to_float(r.total_amount),
            "formatted_total_amount": format_money(r.total_amount),
        }
        for r in rows
    ]
    return {"count": len(employees), "employees": employees}


def get_admin_latest_claims(
    db: Session,
    admin_user: User,
    only_submitted: bool = False,
    limit: int = 10,
) -> Dict[str, Any]:
    _assert_admin(admin_user)
    q = db.query(Claim)
    if only_submitted:
        q = q.filter(Claim.claim_status != ClaimStatus.DRAFT.value)
    claims = q.order_by(Claim.created_at.desc(), Claim.id.desc()).limit(limit).all()
    return {
        "count": len(claims),
        "claims": [_serialize_claim_brief(c, include_employee=True) for c in claims],
    }


def get_admin_waiting_review_claims(db: Session, admin_user: User, limit: int = 15) -> Dict[str, Any]:
    _assert_admin(admin_user)
    claims = (
        db.query(Claim)
        .filter(Claim.claim_status.in_([ClaimStatus.SUBMITTED.value, ClaimStatus.PENDING_VERIFICATION.value]))
        .order_by(Claim.created_at.desc(), Claim.id.desc())
        .limit(limit)
        .all()
    )
    total_amt = sum((c.total_amount or Decimal("0.00")) for c in claims)
    return {
        "count": len(claims),
        "formatted_total_amount": format_money(total_amt),
        "claims": [_serialize_claim_brief(c, include_employee=True) for c in claims],
    }


def get_admin_employee_expense_summary(
    db: Session,
    admin_user: User,
    employee_query: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    min_amount: Optional[Decimal] = None,
    max_amount: Optional[Decimal] = None,
    limit: int = 15,
) -> Dict[str, Any]:
    _assert_admin(admin_user)

    q = db.query(Claim).join(User, Claim.user_id == User.id)
    matched_employee: Optional[Dict[str, Any]] = None

    if employee_query and employee_query.strip():
        term = employee_query.strip()
        like = f"%{term}%"
        user_match = (
            db.query(User)
            .filter(or_(User.name.ilike(like), User.email.ilike(like)))
            .first()
        )
        if user_match:
            matched_employee = {
                "id": user_match.id,
                "name": user_match.name,
                "email": user_match.email,
                "department": user_match.department,
            }
            q = q.filter(Claim.user_id == user_match.id)
        else:
            return {
                "employee_found": False,
                "employee_query": term,
                "count": 0,
                "formatted_total_amount": format_money(0),
                "claims": [],
                "employee_summaries": [],
            }

    if status:
        q = q.filter(Claim.claim_status == status)
    if min_amount is not None:
        q = q.filter(Claim.total_amount >= min_amount)
    if max_amount is not None:
        q = q.filter(Claim.total_amount <= max_amount)

    claims = q.order_by(Claim.created_at.desc()).all()

    if month is not None or year is not None:
        start_d, end_d = _month_bounds(year, month)
        filtered = []
        for c in claims:
            ref = c.receipt_date or (c.created_at.date() if c.created_at else None)
            if ref and start_d <= ref < end_d:
                filtered.append(c)
        claims = filtered

    per_emp: Dict[int, Dict[str, Any]] = {}
    total_amt = Decimal("0.00")
    approved_amt = Decimal("0.00")

    for c in claims:
        amt = c.total_amount or Decimal("0.00")
        total_amt += amt
        if c.claim_status == ClaimStatus.APPROVED.value:
            approved_amt += amt
        if c.user_id not in per_emp:
            per_emp[c.user_id] = {
                "employee_id": c.user_id,
                "name": c.user.name if c.user else f"User #{c.user_id}",
                "email": c.user.email if c.user else None,
                "claim_count": 0,
                "total_amount": Decimal("0.00"),
                "approved_amount": Decimal("0.00"),
            }
        per_emp[c.user_id]["claim_count"] += 1
        per_emp[c.user_id]["total_amount"] += amt
        if c.claim_status == ClaimStatus.APPROVED.value:
            per_emp[c.user_id]["approved_amount"] += amt

    summaries = [
        {
            "employee_id": s["employee_id"],
            "name": s["name"],
            "email": s["email"],
            "claim_count": s["claim_count"],
            "total_amount": float(s["total_amount"]),
            "formatted_total_amount": format_money(s["total_amount"]),
            "approved_amount": float(s["approved_amount"]),
            "formatted_approved_amount": format_money(s["approved_amount"]),
        }
        for s in sorted(per_emp.values(), key=lambda x: x["total_amount"], reverse=True)
    ]

    return {
        "employee_found": True if not employee_query else bool(matched_employee),
        "matched_employee": matched_employee,
        "count": len(claims),
        "total_amount": float(total_amt),
        "formatted_total_amount": format_money(total_amt),
        "approved_amount": float(approved_amt),
        "formatted_approved_amount": format_money(approved_amt),
        "employee_summaries": summaries,
        "claims": [_serialize_claim_brief(c, include_employee=True) for c in claims[:limit]],
    }
