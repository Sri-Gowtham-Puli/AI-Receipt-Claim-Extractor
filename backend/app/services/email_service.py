import hashlib
import html
import logging
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import parseaddr
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database.session import SessionLocal
from app.models.models import ClaimHistory, EmailNotification

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "email_templates"

_EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


@dataclass
class EmailSendResult:
    delivery_status: str  # "sent" | "failed" | "skipped"
    error_message: Optional[str] = None
    sent_at: Optional[datetime] = None


def is_valid_email(email: Optional[str]) -> bool:
    if not email or not isinstance(email, str):
        return False
    if "\r" in email or "\n" in email:
        return False
    _, parsed = parseaddr(email.strip())
    if not parsed or parsed != email.strip():
        return False
    return bool(_EMAIL_REGEX.match(parsed))


def format_amount(amount: Optional[Decimal | float], currency: str = "INR") -> str:
    if amount is None:
        return "Not specified"
    val = Decimal(str(amount)).quantize(Decimal("0.01"))
    return f"{currency or 'INR'} {val:,.2f}"


def render_email_template(template_name: str, context: Dict[str, Any]) -> str:
    template_path = TEMPLATES_DIR / template_name
    if not template_path.exists():
        raise FileNotFoundError(f"Email template '{template_name}' not found.")
    raw_html = template_path.read_text(encoding="utf-8")
    escaped_context = {
        k: html.escape(str(v if v is not None else "—"), quote=True)
        for k, v in context.items()
    }
    return raw_html.format(**escaped_context)


def send_smtp_email(
    recipient_email: Optional[str],
    subject: str,
    html_body: str,
    text_body: Optional[str] = None,
) -> EmailSendResult:
    """
    Send an HTML email via Gmail SMTP with TLS.
    Handles invalid emails, missing config, auth errors, and network failures gracefully
    without raising exceptions into the main claim workflow.
    """
    if not is_valid_email(recipient_email):
        msg = "Recipient email address is missing or invalid."
        logger.warning("Email skipped: %s (recipient=%r)", msg, recipient_email)
        return EmailSendResult(delivery_status="failed", error_message=msg)

    settings = get_settings()
    smtp_email = (settings.SMTP_EMAIL or "").strip()
    smtp_password = (settings.SMTP_PASSWORD or "").strip()
    smtp_host = (settings.SMTP_HOST or "").strip()
    smtp_port = int(settings.SMTP_PORT or 587)

    if not smtp_host or not is_valid_email(smtp_email) or not smtp_password:
        msg = "SMTP email credentials are not configured on the backend."
        logger.info("Email delivery skipped (%s) for subject '%s'.", msg, subject)
        return EmailSendResult(delivery_status="skipped", error_message=msg)

    clean_recipient = recipient_email.strip()
    clean_subject = subject.replace("\r", " ").replace("\n", " ").strip()

    message = MIMEMultipart("alternative")
    message["Subject"] = clean_subject
    message["From"] = f"Receipt and Claim Extractor <{smtp_email}>"
    message["To"] = clean_recipient

    plain = text_body or re.sub(r"<[^>]+>", " ", html_body)
    message.attach(MIMEText(plain, "plain", "utf-8"))
    message.attach(MIMEText(html_body, "html", "utf-8"))

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP(smtp_host, smtp_port, timeout=settings.SMTP_TIMEOUT_SECONDS) as server:
            server.ehlo()
            if settings.SMTP_USE_TLS:
                server.starttls(context=context)
                server.ehlo()
            server.login(smtp_email, smtp_password)
            server.sendmail(smtp_email, [clean_recipient], message.as_string())

        sent_time = datetime.now(timezone.utc)
        logger.info("Email sent successfully to %s | Subject: %s", clean_recipient, clean_subject)
        return EmailSendResult(delivery_status="sent", sent_at=sent_time)

    except smtplib.SMTPAuthenticationError:
        err = "SMTP authentication failed. Verify SMTP_EMAIL and Gmail App Password."
        logger.error("SMTP auth error while sending '%s' to %s.", clean_subject, clean_recipient)
        return EmailSendResult(delivery_status="failed", error_message=err)
    except (smtplib.SMTPException, OSError, TimeoutError) as exc:
        err = f"SMTP delivery failed: {type(exc).__name__}"
        logger.error("SMTP failure sending '%s' to %s: %s", clean_subject, clean_recipient, exc)
        return EmailSendResult(delivery_status="failed", error_message=err)
    except Exception as exc:
        err = f"Unexpected email error: {type(exc).__name__}"
        logger.exception("Unexpected error sending email '%s' to %s", clean_subject, clean_recipient)
        return EmailSendResult(delivery_status="failed", error_message=err)


# ---------------- Template Builders ---------------- #

def build_claim_submitted_email(
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    total_amount: Optional[Decimal | float],
    currency: str,
    submission_date: str,
    claim_status: str,
) -> Tuple[str, str, str]:
    amt_str = format_amount(total_amount, currency)
    subject = f"Claim #{claim_id} Submitted - Receipt and Claim Extractor"
    html_body = render_email_template(
        "claim_submitted.html",
        {
            "employee_name": employee_name or "Employee",
            "claim_id": claim_id,
            "merchant_name": merchant_name or "Not specified",
            "claimed_amount": amt_str,
            "submission_date": submission_date,
            "claim_status": claim_status,
        },
    )
    text_body = (
        f"Hello {employee_name or 'Employee'},\n\n"
        f"Your expense claim #{claim_id} ({merchant_name or 'Not specified'}, {amt_str}) "
        f"was submitted on {submission_date}. Current status: {claim_status}.\n"
    )
    return subject, html_body, text_body


def build_new_claim_admin_email(
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    total_amount: Optional[Decimal | float],
    currency: str,
    submission_date: str,
    claim_status: str,
) -> Tuple[str, str, str]:
    amt_str = format_amount(total_amount, currency)
    subject = f"New Claim #{claim_id} Awaiting Review - {employee_name}"
    html_body = render_email_template(
        "new_claim_admin.html",
        {
            "employee_name": employee_name or "Employee",
            "claim_id": claim_id,
            "merchant_name": merchant_name or "Not specified",
            "claimed_amount": amt_str,
            "submission_date": submission_date,
            "claim_status": claim_status,
        },
    )
    text_body = (
        f"New claim #{claim_id} submitted by {employee_name or 'Employee'} on {submission_date} "
        f"for {amt_str} ({merchant_name or 'Not specified'}). Status: {claim_status} (awaiting review).\n"
    )
    return subject, html_body, text_body


def build_claim_approved_email(
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    approved_amount: Optional[Decimal | float],
    currency: str,
    approval_date: str,
    admin_note: Optional[str] = None,
) -> Tuple[str, str, str]:
    amt_str = format_amount(approved_amount, currency)
    note = admin_note or "Your reimbursement has been approved by the administrator."
    subject = f"Claim #{claim_id} Approved - Receipt and Claim Extractor"
    html_body = render_email_template(
        "claim_approved.html",
        {
            "employee_name": employee_name or "Employee",
            "claim_id": claim_id,
            "merchant_name": merchant_name or "Not specified",
            "approved_amount": amt_str,
            "approval_date": approval_date,
            "admin_note": note,
        },
    )
    text_body = (
        f"Hello {employee_name or 'Employee'},\n\n"
        f"Your expense claim #{claim_id} for {amt_str} was approved on {approval_date}.\n{note}\n"
    )
    return subject, html_body, text_body


def build_claim_rejected_email(
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    claimed_amount: Optional[Decimal | float],
    currency: str,
    rejection_reason: str,
    rejection_date: str,
) -> Tuple[str, str, str]:
    amt_str = format_amount(claimed_amount, currency)
    subject = f"Claim #{claim_id} Rejected - Receipt and Claim Extractor"
    html_body = render_email_template(
        "claim_rejected.html",
        {
            "employee_name": employee_name or "Employee",
            "claim_id": claim_id,
            "merchant_name": merchant_name or "Not specified",
            "claimed_amount": amt_str,
            "rejection_reason": rejection_reason or "Rejected by administrator.",
            "rejection_date": rejection_date,
        },
    )
    text_body = (
        f"Hello {employee_name or 'Employee'},\n\n"
        f"Your expense claim #{claim_id} ({amt_str}) was rejected on {rejection_date}.\n"
        f"Reason: {rejection_reason}\n"
    )
    return subject, html_body, text_body


def build_claim_correction_email(
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    claimed_amount: Optional[Decimal | float],
    currency: str,
    correction_details: str,
) -> Tuple[str, str, str]:
    amt_str = format_amount(claimed_amount, currency)
    subject = f"Correction Requested for Claim #{claim_id} - Receipt and Claim Extractor"
    html_body = render_email_template(
        "claim_correction.html",
        {
            "employee_name": employee_name or "Employee",
            "claim_id": claim_id,
            "merchant_name": merchant_name or "Not specified",
            "claimed_amount": amt_str,
            "correction_details": correction_details or "Please review and update missing or unclear fields.",
        },
    )
    text_body = (
        f"Hello {employee_name or 'Employee'},\n\n"
        f"Corrections were requested for Claim #{claim_id} ({amt_str}).\n"
        f"Details: {correction_details}\n"
    )
    return subject, html_body, text_body


def build_suspicious_claim_email(
    claim_id: int,
    employee_name: str,
    claimed_amount: Optional[Decimal | float],
    currency: str,
    flag_reason: str,
) -> Tuple[str, str, str]:
    amt_str = format_amount(claimed_amount, currency)
    subject = f"Suspicious / Duplicate Claim Alert (#{claim_id}) - Receipt and Claim Extractor"
    html_body = render_email_template(
        "suspicious_claim.html",
        {
            "claim_id": claim_id,
            "employee_name": employee_name or "Employee",
            "claimed_amount": amt_str,
            "flag_reason": flag_reason,
        },
    )
    text_body = (
        f"Alert: Claim #{claim_id} by {employee_name or 'Employee'} ({amt_str}) was flagged for review.\n"
        f"Reason: {flag_reason}\n"
    )
    return subject, html_body, text_body


# ---------------- Background Workflow Dispatchers & Deduplicated History ---------------- #

def _get_admin_recipient() -> Optional[str]:
    settings = get_settings()
    admin_email = (settings.ADMIN_EMAIL or "").strip()
    if not admin_email:
        logger.info("Admin notification skipped: ADMIN_EMAIL is not configured.")
        return None
    return admin_email


def get_claim_submission_cycle(db, claim_id: int) -> int:
    """Count how many times this claim has transitioned into Submitted/Pending Verification."""
    cnt = (
        db.query(ClaimHistory)
        .filter(ClaimHistory.claim_id == claim_id, ClaimHistory.action == "Claim Submitted")
        .count()
    )
    return max(cnt, 0)


def _send_and_log_email(
    claim_id: int,
    recipient_email: Optional[str],
    notification_type: str,
    event_key: str,
    subject: str,
    html_body: str,
    text_body: str,
) -> Optional[EmailSendResult]:
    """
    Persist an EmailNotification record and send only if this event_key has not been processed.
    Prevents duplicate emails for repeated API requests and logs delivery status safely.
    """
    db = SessionLocal()
    record_id: Optional[int] = None
    try:
        existing = (
            db.query(EmailNotification)
            .filter(EmailNotification.event_key == event_key)
            .first()
        )
        if existing is not None:
            logger.info(
                "Duplicate notification prevented for event_key=%s (status=%s).",
                event_key,
                existing.delivery_status,
            )
            return None

        record = EmailNotification(
            claim_id=claim_id,
            recipient_email=(recipient_email or "").strip()[:255] or "missing",
            notification_type=notification_type,
            event_key=event_key,
            subject=subject[:255],
            delivery_status="pending",
        )
        db.add(record)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            logger.info("Concurrent duplicate notification prevented for event_key=%s.", event_key)
            return None
        db.refresh(record)
        record_id = record.id
    finally:
        db.close()

    result = send_smtp_email(recipient_email, subject, html_body, text_body)

    if record_id is not None:
        db_upd = SessionLocal()
        try:
            row = db_upd.query(EmailNotification).filter(EmailNotification.id == record_id).first()
            if row:
                row.delivery_status = result.delivery_status
                row.error_message = result.error_message
                row.sent_at = result.sent_at
                db_upd.commit()
        except Exception:
            db_upd.rollback()
            logger.exception("Failed updating EmailNotification #%s status.", record_id)
        finally:
            db_upd.close()

    return result


def notify_claim_submitted(
    employee_email: Optional[str],
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    total_amount: Optional[Decimal | float],
    currency: str,
    submission_date: str,
    claim_status: str,
    submission_cycle: int = 1,
) -> None:
    try:
        emp_sub, emp_html, emp_txt = build_claim_submitted_email(
            employee_name=employee_name,
            claim_id=claim_id,
            merchant_name=merchant_name,
            total_amount=total_amount,
            currency=currency,
            submission_date=submission_date,
            claim_status=claim_status,
        )
        _send_and_log_email(
            claim_id=claim_id,
            recipient_email=employee_email,
            notification_type="claim_submitted",
            event_key=f"claim:{claim_id}:claim_submitted:s{submission_cycle}",
            subject=emp_sub,
            html_body=emp_html,
            text_body=emp_txt,
        )

        admin_email = _get_admin_recipient()
        if admin_email:
            adm_sub, adm_html, adm_txt = build_new_claim_admin_email(
                employee_name=employee_name,
                claim_id=claim_id,
                merchant_name=merchant_name,
                total_amount=total_amount,
                currency=currency,
                submission_date=submission_date,
                claim_status=claim_status,
            )
            _send_and_log_email(
                claim_id=claim_id,
                recipient_email=admin_email,
                notification_type="new_claim_admin",
                event_key=f"claim:{claim_id}:new_claim_admin:s{submission_cycle}",
                subject=adm_sub,
                html_body=adm_html,
                text_body=adm_txt,
            )
    except Exception:
        logger.exception("Failed in background notify_claim_submitted for claim #%s", claim_id)


def notify_claim_approved(
    employee_email: Optional[str],
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    approved_amount: Optional[Decimal | float],
    currency: str,
    approval_date: str,
    admin_note: Optional[str] = None,
    submission_cycle: int = 0,
) -> None:
    try:
        sub, html_body, txt_body = build_claim_approved_email(
            employee_name=employee_name,
            claim_id=claim_id,
            merchant_name=merchant_name,
            approved_amount=approved_amount,
            currency=currency,
            approval_date=approval_date,
            admin_note=admin_note,
        )
        _send_and_log_email(
            claim_id=claim_id,
            recipient_email=employee_email,
            notification_type="claim_approved",
            event_key=f"claim:{claim_id}:claim_approved:s{submission_cycle}",
            subject=sub,
            html_body=html_body,
            text_body=txt_body,
        )
    except Exception:
        logger.exception("Failed in background notify_claim_approved for claim #%s", claim_id)


def notify_claim_rejected(
    employee_email: Optional[str],
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    claimed_amount: Optional[Decimal | float],
    currency: str,
    rejection_reason: str,
    rejection_date: str,
    submission_cycle: int = 0,
) -> None:
    try:
        sub, html_body, txt_body = build_claim_rejected_email(
            employee_name=employee_name,
            claim_id=claim_id,
            merchant_name=merchant_name,
            claimed_amount=claimed_amount,
            currency=currency,
            rejection_reason=rejection_reason,
            rejection_date=rejection_date,
        )
        _send_and_log_email(
            claim_id=claim_id,
            recipient_email=employee_email,
            notification_type="claim_rejected",
            event_key=f"claim:{claim_id}:claim_rejected:s{submission_cycle}",
            subject=sub,
            html_body=html_body,
            text_body=txt_body,
        )
    except Exception:
        logger.exception("Failed in background notify_claim_rejected for claim #%s", claim_id)


def notify_claim_correction(
    employee_email: Optional[str],
    employee_name: str,
    claim_id: int,
    merchant_name: Optional[str],
    claimed_amount: Optional[Decimal | float],
    currency: str,
    correction_details: str,
    submission_cycle: int = 0,
) -> None:
    try:
        sub, html_body, txt_body = build_claim_correction_email(
            employee_name=employee_name,
            claim_id=claim_id,
            merchant_name=merchant_name,
            claimed_amount=claimed_amount,
            currency=currency,
            correction_details=correction_details,
        )
        digest = hashlib.sha256((correction_details or "").strip().encode("utf-8")).hexdigest()[:12]
        _send_and_log_email(
            claim_id=claim_id,
            recipient_email=employee_email,
            notification_type="claim_correction",
            event_key=f"claim:{claim_id}:claim_correction:s{submission_cycle}:{digest}",
            subject=sub,
            html_body=html_body,
            text_body=txt_body,
        )
    except Exception:
        logger.exception("Failed in background notify_claim_correction for claim #%s", claim_id)


def notify_suspicious_claim(
    claim_id: int,
    employee_name: str,
    claimed_amount: Optional[Decimal | float],
    currency: str,
    flag_reason: str,
) -> None:
    try:
        admin_email = _get_admin_recipient()
        if not admin_email:
            return
        sub, html_body, txt_body = build_suspicious_claim_email(
            claim_id=claim_id,
            employee_name=employee_name,
            claimed_amount=claimed_amount,
            currency=currency,
            flag_reason=flag_reason,
        )
        digest = hashlib.sha256((flag_reason or "").strip().encode("utf-8")).hexdigest()[:12]
        _send_and_log_email(
            claim_id=claim_id,
            recipient_email=admin_email,
            notification_type="suspicious_claim",
            event_key=f"claim:{claim_id}:suspicious_claim:{digest}",
            subject=sub,
            html_body=html_body,
            text_body=txt_body,
        )
    except Exception:
        logger.exception("Failed in background notify_suspicious_claim for claim #%s", claim_id)


def build_password_reset_email(
    user_name: str,
    reset_link: str,
    expiry_minutes: int,
) -> Tuple[str, str, str]:
    subject = "Password Reset Request — Receipt and Claim Extractor"
    html_body = render_email_template(
        "password_reset.html",
        {
            "user_name": user_name or "User",
            "reset_link": reset_link,
            "expiry_minutes": expiry_minutes,
        },
    )
    text_body = (
        f"Hello {user_name or 'User'},\n\n"
        f"We received a request to reset your Receipt and Claim Extractor password.\n"
        f"Open the following link within {expiry_minutes} minutes to set a new password:\n"
        f"{reset_link}\n\n"
        f"If you did not request a password reset, you can safely ignore this email."
    )
    return subject, html_body, text_body


def send_password_reset_email(
    recipient_email: str,
    user_name: str,
    reset_link: str,
    expiry_minutes: int,
) -> EmailSendResult:
    """Send password reset link over SMTP without logging token or reset link."""
    try:
        subject, html_body, text_body = build_password_reset_email(
            user_name=user_name,
            reset_link=reset_link,
            expiry_minutes=expiry_minutes,
        )
        return send_smtp_email(
            recipient_email=recipient_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )
    except Exception as exc:
        logger.error("Failed sending password reset email (%s).", type(exc).__name__)
        return EmailSendResult(delivery_status="failed", error_message=type(exc).__name__)
