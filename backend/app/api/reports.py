from datetime import date, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import get_db
from app.models.models import User
from app.services.report_service import (
    compute_analytics_summary,
    generate_csv_report,
    generate_pdf_report,
    query_filtered_claims,
)
from app.utils.constants import UserRole
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/reports", tags=["Reports & Analytics"])


@router.get("/summary")
def reports_summary(
    claim_status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    scope: str = Query(default="auto"),  # "auto" | "mine" | "all"
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_filter: Optional[int] = current_user.id
    if current_user.role == UserRole.ADMIN.value and scope != "mine":
        user_filter = None

    return compute_analytics_summary(
        db,
        user_id=user_filter,
        status=claim_status,
        category=category,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/export/csv")
def export_csv(
    claim_status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    scope: str = Query(default="auto"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_filter: Optional[int] = current_user.id
    if current_user.role == UserRole.ADMIN.value and scope != "mine":
        user_filter = None

    claims = query_filtered_claims(
        db,
        user_id=user_filter,
        status=claim_status,
        category=category,
        verification_status=verification_status,
        start_date=start_date,
        end_date=end_date,
    )
    csv_bytes = generate_csv_report(claims)
    filename = f"expense_claims_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/pdf")
def export_pdf(
    claim_status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    scope: str = Query(default="auto"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_filter: Optional[int] = current_user.id
    if current_user.role == UserRole.ADMIN.value and scope != "mine":
        user_filter = None

    claims = query_filtered_claims(
        db,
        user_id=user_filter,
        status=claim_status,
        category=category,
        verification_status=verification_status,
        start_date=start_date,
        end_date=end_date,
    )
    pdf_bytes = generate_pdf_report(claims, title="Receipt & Claim Extractor - Expense Report")

    settings = get_settings()
    settings.ensure_directories()
    filename = f"expense_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
    (Path(settings.REPORTS_DIR) / filename).write_bytes(pdf_bytes)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
