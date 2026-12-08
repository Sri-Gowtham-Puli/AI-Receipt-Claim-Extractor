import json
from datetime import date, datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import get_db
from app.models.models import Claim, Receipt, User
from app.schemas.schemas import (
    ClaimCreate,
    ClaimDetailOut,
    ClaimOut,
    ClaimUpdate,
    PaginatedClaimsOut,
    SemanticSearchRequest,
    SemanticSearchResponse,
    SemanticSearchResultItem,
)
from app.services.claim_service import record_claim_history, serialize_claim, serialize_claim_detail
from app.services.duplicate_service import run_duplicate_detection
from app.services.email_service import (
    get_claim_submission_cycle,
    notify_claim_submitted,
    notify_suspicious_claim,
)
from app.services.validation_service import detect_claim_issues
from app.services.vector_service import (
    delete_claim_embedding,
    index_claim_embedding,
    parse_natural_language_query,
    query_similar_claims,
)
from app.utils.constants import (
    CATEGORY_ALIASES,
    EXPENSE_CATEGORIES,
    ClaimStatus,
    DuplicateReviewStatus,
    UserRole,
    VerificationStatus,
)
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/claims", tags=["Claims"])


def _get_authorized_claim(db: Session, claim_id: int, user: User) -> Claim:
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")
    if user.role != UserRole.ADMIN.value and claim.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied for this claim.")
    return claim


def _normalize_cat(cat: str) -> str:
    if cat in EXPENSE_CATEGORIES:
        return cat
    return CATEGORY_ALIASES.get(cat.strip().lower(), "Other")


@router.get("", response_model=PaginatedClaimsOut)
def list_claims(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    claim_status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Claim)
    if current_user.role != UserRole.ADMIN.value:
        q = q.filter(Claim.user_id == current_user.id)

    if claim_status:
        q = q.filter(Claim.claim_status == claim_status)
    if category:
        q = q.filter(Claim.expense_category == category)
    if verification_status:
        q = q.filter(Claim.verification_status == verification_status)
    if start_date:
        q = q.filter(Claim.receipt_date >= start_date)
    if end_date:
        q = q.filter(Claim.receipt_date <= end_date)
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Claim.merchant_name.ilike(like),
                Claim.expense_purpose.ilike(like),
                Claim.receipt_number.ilike(like),
                Claim.expense_category.ilike(like),
            )
        )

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


@router.post("", response_model=ClaimDetailOut, status_code=status.HTTP_201_CREATED)
def create_claim(
    payload: ClaimCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt: Optional[Receipt] = None
    if payload.receipt_id is not None:
        receipt = db.query(Receipt).filter(Receipt.id == payload.receipt_id).first()
        if not receipt:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked receipt not found.")
        if current_user.role != UserRole.ADMIN.value and receipt.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot link another user's receipt.")
        if receipt.claim is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A claim already exists for this receipt.")

    claim = Claim(
        user_id=current_user.id,
        receipt_id=payload.receipt_id,
        merchant_name=payload.merchant_name.strip() if payload.merchant_name else None,
        receipt_number=payload.receipt_number.strip() if payload.receipt_number else None,
        receipt_date=payload.receipt_date,
        total_amount=payload.total_amount,
        currency=(payload.currency or "INR").upper(),
        tax_amount=payload.tax_amount,
        expense_purpose=payload.expense_purpose.strip() if payload.expense_purpose else None,
        expense_category=_normalize_cat(payload.expense_category),
        payment_method=payload.payment_method.strip() if payload.payment_method else None,
        line_items_json=json.dumps([it.model_dump(mode="json") for it in payload.items]),
        purpose_inferred=False,
        claim_status=ClaimStatus.DRAFT.value,
    )
    db.add(claim)
    db.flush()

    detect_claim_issues(db, claim, receipt=receipt)
    index_claim_embedding(claim)
    run_duplicate_detection(db, claim)
    record_claim_history(db, claim.id, "Claim Created", current_user.id, "Created manually.")

    db.commit()
    db.refresh(claim)
    return serialize_claim_detail(claim)


@router.post("/search", response_model=SemanticSearchResponse)
def semantic_search_claims(
    payload: SemanticSearchRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    filters = parse_natural_language_query(payload.query)
    user_scope = None if current_user.role == UserRole.ADMIN.value else current_user.id

    # Step 1: Vector similarity search via ChromaDB / FAISS
    sim_hits = query_similar_claims(payload.query, top_k=max(payload.top_k * 2, 25), user_id=user_scope)
    sim_map = {cid: score for cid, score in sim_hits}

    # Step 2: SQL exact filters (amount, category, month/year, merchant hint)
    q = db.query(Claim)
    if user_scope is not None:
        q = q.filter(Claim.user_id == user_scope)

    has_sql_filter = False
    if "min_amount" in filters:
        q = q.filter(Claim.total_amount >= filters["min_amount"])
        has_sql_filter = True
    if "max_amount" in filters:
        q = q.filter(Claim.total_amount <= filters["max_amount"])
        has_sql_filter = True
    if "category" in filters:
        q = q.filter(Claim.expense_category == filters["category"])
        has_sql_filter = True
    if "merchant_hint" in filters:
        q = q.filter(Claim.merchant_name.ilike(f"%{filters['merchant_hint']}%"))
        has_sql_filter = True

    sql_claims = q.order_by(Claim.created_at.desc()).all()

    # Apply month/year filtering in Python for SQLite portability
    if "month" in filters or "year" in filters:
        has_sql_filter = True
        filtered = []
        for c in sql_claims:
            d = c.receipt_date or c.created_at.date()
            if "month" in filters and d.month != filters["month"]:
                continue
            if "year" in filters and d.year != filters["year"]:
                continue
            filtered.append(c)
        sql_claims = filtered

    results: List[SemanticSearchResultItem] = []
    if has_sql_filter:
        # Rank SQL-matching claims by semantic similarity when available
        sql_claims.sort(key=lambda c: sim_map.get(c.id, 0.0), reverse=True)
        for c in sql_claims[: payload.top_k]:
            score = sim_map.get(c.id)
            results.append(
                SemanticSearchResultItem(
                    claim=serialize_claim(c),
                    similarity_score=score,
                    match_type="semantic+sql" if score is not None else "sql",
                )
            )
    else:
        # Pure semantic retrieval with keyword fallback if vector store empty/offline
        by_id = {c.id: c for c in sql_claims}
        if sim_hits:
            for cid, score in sim_hits:
                if cid in by_id and score >= 0.15:
                    results.append(
                        SemanticSearchResultItem(
                            claim=serialize_claim(by_id[cid]),
                            similarity_score=score,
                            match_type="semantic",
                        )
                    )
                    if len(results) >= payload.top_k:
                        break
        if not results:
            like_terms = [t for t in payload.query.lower().split() if len(t) > 2]
            for c in sql_claims:
                haystack = " ".join([
                    c.merchant_name or "",
                    c.expense_purpose or "",
                    c.expense_category or "",
                    c.receipt_number or "",
                ]).lower()
                if any(t in haystack for t in like_terms):
                    results.append(
                        SemanticSearchResultItem(
                            claim=serialize_claim(c),
                            similarity_score=None,
                            match_type="sql",
                        )
                    )
                    if len(results) >= payload.top_k:
                        break

    serializable_filters = {
        k: (str(v) if not isinstance(v, (int, str)) else v)
        for k, v in filters.items()
    }
    return SemanticSearchResponse(
        query=payload.query,
        parsed_filters=serializable_filters,
        vector_backend=settings.VECTOR_BACKEND,
        results=results,
    )


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def get_claim(
    claim_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = _get_authorized_claim(db, claim_id, current_user)
    return serialize_claim_detail(claim)


@router.put("/{claim_id}", response_model=ClaimDetailOut)
def update_claim(
    claim_id: int,
    payload: ClaimUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = _get_authorized_claim(db, claim_id, current_user)
    if (
        current_user.role != UserRole.ADMIN.value
        and claim.claim_status == ClaimStatus.APPROVED.value
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Approved claims cannot be modified by an employee.",
        )

    fields_set = payload.model_fields_set
    if "merchant_name" in fields_set:
        claim.merchant_name = payload.merchant_name.strip() if payload.merchant_name else None
    if "receipt_number" in fields_set:
        claim.receipt_number = payload.receipt_number.strip() if payload.receipt_number else None
    if "receipt_date" in fields_set:
        claim.receipt_date = payload.receipt_date
    if "total_amount" in fields_set:
        claim.total_amount = payload.total_amount
    if "currency" in fields_set and payload.currency:
        claim.currency = payload.currency.strip().upper()
    if "tax_amount" in fields_set:
        claim.tax_amount = payload.tax_amount
    if "expense_purpose" in fields_set:
        claim.expense_purpose = payload.expense_purpose.strip() if payload.expense_purpose else None
        # Manual edit confirms purpose unless caller explicitly marks it inferred
        claim.purpose_inferred = bool(payload.purpose_inferred) if "purpose_inferred" in fields_set else False
    elif "purpose_inferred" in fields_set and payload.purpose_inferred is not None:
        claim.purpose_inferred = payload.purpose_inferred
    if "expense_category" in fields_set and payload.expense_category:
        claim.expense_category = _normalize_cat(payload.expense_category)
    if "payment_method" in fields_set:
        claim.payment_method = payload.payment_method.strip() if payload.payment_method else None
    if "items" in fields_set and payload.items is not None:
        claim.line_items_json = json.dumps([it.model_dump(mode="json") for it in payload.items])

    detect_claim_issues(db, claim, receipt=claim.receipt)
    index_claim_embedding(claim)
    run_duplicate_detection(db, claim)
    detect_claim_issues(db, claim, receipt=claim.receipt)

    record_claim_history(
        db,
        claim_id=claim.id,
        action="Claim Updated",
        performed_by=current_user.id,
        comments=payload.comments or "Updated claim details and re-ran validation.",
    )

    db.commit()
    db.refresh(claim)
    return serialize_claim_detail(claim)


@router.delete("/{claim_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_claim(
    claim_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = _get_authorized_claim(db, claim_id, current_user)
    if (
        current_user.role != UserRole.ADMIN.value
        and claim.claim_status == ClaimStatus.APPROVED.value
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Approved claims cannot be deleted.",
        )
    delete_claim_embedding(claim.id)
    db.delete(claim)
    db.commit()
    return None


@router.post("/{claim_id}/submit", response_model=ClaimDetailOut)
def submit_claim(
    claim_id: int,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    claim = _get_authorized_claim(db, claim_id, current_user)
    if claim.claim_status == ClaimStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Claim is already approved.",
        )

    prev_status = claim.claim_status
    detect_claim_issues(db, claim, receipt=claim.receipt)
    if claim.verification_status == VerificationStatus.NEEDS_VERIFICATION.value:
        claim.claim_status = ClaimStatus.PENDING_VERIFICATION.value
        note = "Claim submitted with open verification issues (Pending Verification)."
    else:
        claim.claim_status = ClaimStatus.SUBMITTED.value
        note = "Claim submitted for administrator review."

    already_submitted = prev_status in {
        ClaimStatus.SUBMITTED.value,
        ClaimStatus.PENDING_VERIFICATION.value,
    }
    if not already_submitted:
        record_claim_history(
            db,
            claim_id=claim.id,
            action="Claim Submitted",
            performed_by=current_user.id,
            comments=note,
        )
    db.commit()
    db.refresh(claim)

    sub_cycle = get_claim_submission_cycle(db, claim.id)
    owner = claim.user
    submitted_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    background_tasks.add_task(
        notify_claim_submitted,
        employee_email=owner.email if owner else None,
        employee_name=owner.name if owner else "Employee",
        claim_id=claim.id,
        merchant_name=claim.merchant_name,
        total_amount=claim.total_amount,
        currency=claim.currency,
        submission_date=submitted_date,
        claim_status=claim.claim_status,
        submission_cycle=sub_cycle,
    )

    pending_dups = [
        dc for dc in claim.duplicate_checks
        if dc.review_status == DuplicateReviewStatus.PENDING.value
    ]
    if pending_dups:
        reasons = "; ".join(
            f"Matches Claim #{dc.possible_duplicate_id} ({dc.match_reason or 'duplicate check'})"
            for dc in pending_dups[:3]
        )
        background_tasks.add_task(
            notify_suspicious_claim,
            claim_id=claim.id,
            employee_name=owner.name if owner else "Employee",
            claimed_amount=claim.total_amount,
            currency=claim.currency,
            flag_reason=reasons,
        )

    return serialize_claim_detail(claim)
