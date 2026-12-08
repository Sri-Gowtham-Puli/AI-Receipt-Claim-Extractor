import smtplib
from datetime import date
from unittest.mock import patch

from app.config import get_settings
from app.database.session import SessionLocal
from app.models.models import Claim, EmailNotification, User
from app.utils.security import hash_password


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_email_notifications_submit_approve_reject_correction_and_dedup(client, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test-app-password")
    monkeypatch.setenv("ADMIN_EMAIL", "finance.admin@gmail.com")
    get_settings.cache_clear()

    emp_reg = client.post(
        "/api/auth/register",
        json={"name": "Neha Kapoor", "email": "neha.notify@example.com", "password": "Password@123"},
    )
    assert emp_reg.status_code == 201
    emp_tok = emp_reg.json()["access_token"]

    adm_tok = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    ).json()["access_token"]

    sent_log = []

    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        smtp_inst = mock_smtp.return_value.__enter__.return_value

        def capture_sendmail(from_addr, to_addrs, msg_str):
            sent_log.append((from_addr, list(to_addrs), msg_str))

        smtp_inst.sendmail.side_effect = capture_sendmail

        # 1. Create & submit claim -> employee confirmation + admin alert
        c1 = client.post(
            "/api/claims",
            headers=_auth(emp_tok),
            json={
                "merchant_name": "Summit Cafe",
                "receipt_date": date.today().isoformat(),
                "total_amount": 725.50,
                "currency": "INR",
                "expense_purpose": "Client Meeting",
                "expense_category": "Food and Dining",
            },
        ).json()
        c1_id = c1["id"]

        assert client.post(f"/api/claims/{c1_id}/submit", headers=_auth(emp_tok)).status_code == 200
        # Repeated submit API call must NOT send duplicate emails
        assert client.post(f"/api/claims/{c1_id}/submit", headers=_auth(emp_tok)).status_code == 200

        # 2. Admin approves claim -> employee receives approval email (repeated call deduplicated)
        assert client.put(
            f"/api/admin/claims/{c1_id}/approve",
            headers=_auth(adm_tok),
            json={"comments": "Approved for payout."},
        ).status_code == 200
        assert client.put(
            f"/api/admin/claims/{c1_id}/approve",
            headers=_auth(adm_tok),
            json={"comments": "Approved for payout."},
        ).status_code == 200

        # 3. Duplicate/suspicious claim flagged on creation -> submit triggers suspicious_claim admin alert
        c2 = client.post(
            "/api/claims",
            headers=_auth(emp_tok),
            json={
                "merchant_name": "Summit Cafe",
                "receipt_date": date.today().isoformat(),
                "total_amount": 725.50,
                "currency": "INR",
                "expense_purpose": "Client Meeting",
                "expense_category": "Food and Dining",
            },
        ).json()
        c2_id = c2["id"]
        assert len(c2["duplicate_checks"]) >= 1
        assert client.post(f"/api/claims/{c2_id}/submit", headers=_auth(emp_tok)).status_code == 200

        # 4. Admin requests correction -> employee receives correction email
        assert client.put(
            f"/api/admin/claims/{c2_id}/request-correction",
            headers=_auth(adm_tok),
            json={"comments": "Please clarify why this matches Claim #1."},
        ).status_code == 200

        # 5. Admin rejects claim -> employee receives rejection email with reason
        assert client.put(
            f"/api/admin/claims/{c2_id}/reject",
            headers=_auth(adm_tok),
            json={"comments": "Confirmed duplicate receipt."},
        ).status_code == 200
        # Repeated reject API call must NOT send duplicate email
        assert client.put(
            f"/api/admin/claims/{c2_id}/reject",
            headers=_auth(adm_tok),
            json={"comments": "Confirmed duplicate receipt."},
        ).status_code == 200

    # Verify exact SMTP calls:
    # c1: claim_submitted + new_claim_admin + claim_approved = 3
    # c2: claim_submitted + new_claim_admin + suspicious_claim + claim_correction + claim_rejected = 5
    assert len(sent_log) == 8

    db = SessionLocal()
    try:
        c1_notifs = db.query(EmailNotification).filter(EmailNotification.claim_id == c1_id).all()
        assert {n.notification_type for n in c1_notifs} == {
            "claim_submitted",
            "new_claim_admin",
            "claim_approved",
        }
        assert all(n.delivery_status == "sent" for n in c1_notifs)

        c2_notifs = db.query(EmailNotification).filter(EmailNotification.claim_id == c2_id).all()
        assert {n.notification_type for n in c2_notifs} == {
            "claim_submitted",
            "new_claim_admin",
            "suspicious_claim",
            "claim_correction",
            "claim_rejected",
        }
        rej_row = next(n for n in c2_notifs if n.notification_type == "claim_rejected")
        assert rej_row.recipient_email == "neha.notify@example.com"
    finally:
        db.close()

    for k in ["SMTP_HOST", "SMTP_PORT", "SMTP_EMAIL", "SMTP_PASSWORD", "ADMIN_EMAIL"]:
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()


def test_email_bad_smtp_credentials_and_missing_employee_email_do_not_break_claims(client, monkeypatch, caplog):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "wrong-app-password")
    monkeypatch.setenv("ADMIN_EMAIL", "finance.admin@gmail.com")
    get_settings.cache_clear()

    emp_reg = client.post(
        "/api/auth/register",
        json={"name": "Sonia Rao", "email": "sonia.smtp@example.com", "password": "Password@123"},
    )
    assert emp_reg.status_code == 201
    emp_tok = emp_reg.json()["access_token"]

    c_bad_smtp = client.post(
        "/api/claims",
        headers=_auth(emp_tok),
        json={
            "merchant_name": "Metro Fuel",
            "receipt_date": date.today().isoformat(),
            "total_amount": 950.00,
            "currency": "INR",
            "expense_purpose": "Field Visit",
            "expense_category": "Transportation",
        },
    ).json()

    # Incorrect SMTP credentials must NOT fail claim submission; error is logged & persisted
    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        smtp_inst = mock_smtp.return_value.__enter__.return_value
        smtp_inst.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")

        sub = client.post(f"/api/claims/{c_bad_smtp['id']}/submit", headers=_auth(emp_tok))
        assert sub.status_code == 200
        assert sub.json()["claim_status"] == "Submitted"

    db = SessionLocal()
    try:
        saved_claim = db.query(Claim).filter(Claim.id == c_bad_smtp["id"]).first()
        assert saved_claim is not None
        assert saved_claim.claim_status == "Submitted"

        notifs = db.query(EmailNotification).filter(EmailNotification.claim_id == c_bad_smtp["id"]).all()
        assert len(notifs) == 2
        assert all(n.delivery_status == "failed" for n in notifs)
        assert all("authentication failed" in (n.error_message or "").lower() for n in notifs)
    finally:
        db.close()

    # Missing/invalid employee email address on User record must NOT crash submission
    db = SessionLocal()
    try:
        no_email_user = User(
            name="No Email User",
            email="",  # Simulates missing email in legacy/corrupt row
            password_hash=hash_password("Password@123"),
            role="employee",
        )
        db.add(no_email_user)
        db.commit()
        db.refresh(no_email_user)
        no_email_uid = no_email_user.id
    finally:
        db.close()

    from app.utils.security import create_access_token
    no_email_tok = create_access_token(user_id=no_email_uid, email="", role="employee")

    c_no_email = client.post(
        "/api/claims",
        headers=_auth(no_email_tok),
        json={
            "merchant_name": "Corner Store",
            "receipt_date": date.today().isoformat(),
            "total_amount": 300.00,
            "currency": "INR",
            "expense_purpose": "Office Stationery",
            "expense_category": "Office Supplies",
        },
    ).json()

    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        sub2 = client.post(f"/api/claims/{c_no_email['id']}/submit", headers=_auth(no_email_tok))
        assert sub2.status_code == 200
        assert sub2.json()["claim_status"] == "Submitted"

    db = SessionLocal()
    try:
        emp_notif = (
            db.query(EmailNotification)
            .filter(
                EmailNotification.claim_id == c_no_email["id"],
                EmailNotification.notification_type == "claim_submitted",
            )
            .first()
        )
        assert emp_notif is not None
        assert emp_notif.delivery_status == "failed"
        assert "missing or invalid" in (emp_notif.error_message or "").lower()
    finally:
        db.close()

    for k in ["SMTP_HOST", "SMTP_PORT", "SMTP_EMAIL", "SMTP_PASSWORD", "ADMIN_EMAIL"]:
        monkeypatch.delenv(k, raising=False)
    get_settings.cache_clear()
