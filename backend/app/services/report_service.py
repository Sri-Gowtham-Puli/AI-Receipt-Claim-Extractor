import csv
import io
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.orm import Session

from app.models.models import Claim, DuplicateCheck, Receipt, VerificationIssue
from app.utils.constants import ClaimStatus, DuplicateReviewStatus, VerificationStatus


def query_filtered_claims(
    db: Session,
    user_id: Optional[int] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    verification_status: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> List[Claim]:
    q = db.query(Claim)
    if user_id is not None:
        q = q.filter(Claim.user_id == user_id)
    if status:
        q = q.filter(Claim.claim_status == status)
    if category:
        q = q.filter(Claim.expense_category == category)
    if verification_status:
        q = q.filter(Claim.verification_status == verification_status)
    if start_date:
        q = q.filter(Claim.receipt_date >= start_date)
    if end_date:
        q = q.filter(Claim.receipt_date <= end_date)
    return q.order_by(Claim.created_at.desc()).all()


def compute_analytics_summary(
    db: Session,
    user_id: Optional[int] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> Dict[str, Any]:
    receipt_q = db.query(Receipt)
    if user_id is not None:
        receipt_q = receipt_q.filter(Receipt.user_id == user_id)
    total_receipts = receipt_q.count()

    claims = query_filtered_claims(
        db,
        user_id=user_id,
        status=status,
        category=category,
        start_date=start_date,
        end_date=end_date,
    )

    total_expense_amount = Decimal("0.00")
    total_claims_submitted = 0
    approved_claims = 0
    pending_verification = 0
    rejected_claims = 0
    draft_claims = 0

    monthly_amount_map: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    monthly_count_map: Dict[str, int] = defaultdict(int)
    category_map: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    category_count_map: Dict[str, int] = defaultdict(int)
    status_map: Dict[str, int] = defaultdict(int)

    claim_ids = [c.id for c in claims]

    for c in claims:
        amt = c.total_amount or Decimal("0.00")
        total_expense_amount += amt
        status_map[c.claim_status] += 1

        if c.claim_status != ClaimStatus.DRAFT.value:
            total_claims_submitted += 1
        else:
            draft_claims += 1

        if c.claim_status == ClaimStatus.APPROVED.value:
            approved_claims += 1
        elif c.claim_status in {ClaimStatus.PENDING_VERIFICATION.value, ClaimStatus.SUBMITTED.value}:
            if c.claim_status == ClaimStatus.PENDING_VERIFICATION.value or c.verification_status == VerificationStatus.NEEDS_VERIFICATION.value:
                pending_verification += 1
        elif c.claim_status == ClaimStatus.REJECTED.value:
            rejected_claims += 1

        cat = c.expense_category or "Other"
        category_map[cat] += amt
        category_count_map[cat] += 1

        ref_date = c.receipt_date or c.created_at.date()
        month_key = ref_date.strftime("%Y-%m")
        monthly_amount_map[month_key] += amt
        monthly_count_map[month_key] += 1

    missing_info_count = 0
    duplicate_count = 0
    if claim_ids:
        missing_info_count = (
            db.query(VerificationIssue)
            .filter(
                VerificationIssue.claim_id.in_(claim_ids),
                VerificationIssue.resolved == False,  # noqa: E712
            )
            .count()
        )
        duplicate_count = (
            db.query(DuplicateCheck)
            .filter(
                DuplicateCheck.claim_id.in_(claim_ids),
                DuplicateCheck.review_status == DuplicateReviewStatus.PENDING.value,
            )
            .count()
        )

    sorted_months = sorted(monthly_amount_map.keys())
    monthly_expenses = [
        {"month": m, "amount": float(monthly_amount_map[m])}
        for m in sorted_months
    ]
    monthly_claim_trends = [
        {"month": m, "count": monthly_count_map[m], "amount": float(monthly_amount_map[m])}
        for m in sorted_months
    ]
    category_distribution = [
        {"category": cat, "amount": float(amt), "count": category_count_map[cat]}
        for cat, amt in sorted(category_map.items(), key=lambda x: x[1], reverse=True)
    ]
    status_distribution = [
        {"status": st, "count": cnt}
        for st, cnt in status_map.items()
    ]

    return {
        "total_receipts": total_receipts,
        "total_claims": len(claims),
        "total_expense_amount": float(total_expense_amount),
        "total_claims_submitted": total_claims_submitted,
        "approved_claims": approved_claims,
        "pending_verification": pending_verification,
        "rejected_claims": rejected_claims,
        "draft_claims": draft_claims,
        "missing_information_count": missing_info_count,
        "duplicate_receipt_count": duplicate_count,
        "monthly_expenses": monthly_expenses,
        "category_distribution": category_distribution,
        "status_distribution": status_distribution,
        "monthly_claim_trends": monthly_claim_trends,
    }


def generate_csv_report(claims: List[Claim]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Claim ID",
        "Receipt UID",
        "Employee",
        "Merchant Name",
        "Receipt Number",
        "Receipt Date",
        "Total Amount",
        "Currency",
        "Tax Amount",
        "Expense Category",
        "Expense Purpose",
        "Payment Method",
        "Claim Status",
        "Verification Status",
        "Created At",
    ])
    for c in claims:
        writer.writerow([
            c.id,
            c.receipt.receipt_uid if c.receipt else "",
            c.user.name if c.user else c.user_id,
            c.merchant_name or "",
            c.receipt_number or "",
            c.receipt_date.isoformat() if c.receipt_date else "",
            f"{c.total_amount:.2f}" if c.total_amount is not None else "",
            c.currency,
            f"{c.tax_amount:.2f}" if c.tax_amount is not None else "",
            c.expense_category,
            c.expense_purpose or "",
            c.payment_method or "",
            c.claim_status,
            c.verification_status,
            c.created_at.isoformat() if c.created_at else "",
        ])
    return output.getvalue().encode("utf-8-sig")


def generate_pdf_report(claims: List[Claim], title: str = "Expense Claims Report") -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(letter),
        leftMargin=0.45 * inch,
        rightMargin=0.45 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"<b>{title}</b>", styles["Title"]))
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    total_sum = sum((c.total_amount or Decimal("0.00")) for c in claims)
    approved_cnt = sum(1 for c in claims if c.claim_status == ClaimStatus.APPROVED.value)
    elements.append(
        Paragraph(
            f"Generated: {generated_at} &nbsp;|&nbsp; Total Claims: {len(claims)} &nbsp;|&nbsp; "
            f"Approved: {approved_cnt} &nbsp;|&nbsp; Aggregate Amount: {total_sum:.2f}",
            styles["Normal"],
        )
    )
    elements.append(Spacer(1, 0.2 * inch))

    table_data = [[
        "ID",
        "Merchant",
        "Date",
        "Category",
        "Amount",
        "Tax",
        "Purpose",
        "Payment",
        "Status",
        "Verification",
    ]]

    for c in claims:
        amt_str = f"{c.currency} {c.total_amount:.2f}" if c.total_amount is not None else "-"
        tax_str = f"{c.tax_amount:.2f}" if c.tax_amount is not None else "-"
        purpose = (c.expense_purpose or "-")[:42]
        merchant = (c.merchant_name or "-")[:28]
        table_data.append([
            str(c.id),
            merchant,
            c.receipt_date.isoformat() if c.receipt_date else "-",
            c.expense_category,
            amt_str,
            tax_str,
            purpose,
            c.payment_method or "-",
            c.claim_status,
            c.verification_status,
        ])

    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f2942")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8.5),
            ("FONTSIZE", (0, 1), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ])
    )
    elements.append(table)
    doc.build(elements)
    return buffer.getvalue()
