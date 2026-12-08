import email as email_pkg
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.config import get_settings
from app.database.session import SessionLocal
from app.models.models import PasswordResetToken, User
from app.utils.security import hash_password


def _extract_token_from_msg(msg_str: str) -> str:
    msg = email_pkg.message_from_string(msg_str)
    decoded_parts = []
    for part in msg.walk():
        payload = part.get_payload(decode=True)
        if payload:
            decoded_parts.append(payload.decode("utf-8", errors="replace"))
    combined = "\n".join(decoded_parts) if decoded_parts else msg_str
    match = re.search(r"/reset-password\?token=([A-Za-z0-9_\-]+)", combined)
    assert match, "Reset link token missing from email body"
    return match.group(1)


def _run_full_recovery_flow(client, monkeypatch, caplog, email: str, old_pw: str, new_pw: str, expected_role: str):
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test-app-password")
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")
    get_settings.cache_clear()

    sent_emails = []

    with caplog.at_level(logging.INFO), patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        smtp_inst = mock_smtp.return_value.__enter__.return_value
        smtp_inst.sendmail.side_effect = lambda frm, to, msg: sent_emails.append((frm, list(to), msg))

        res = client.post("/api/auth/forgot-password", json={"email": email})
        assert res.status_code == 200
        assert "if an account exists" in res.json()["detail"].lower()

    assert len(sent_emails) == 1
    assert sent_emails[0][1] == [email]
    raw_token = _extract_token_from_msg(sent_emails[0][2])

    # Token must NOT appear in application logs or plaintext in database
    assert raw_token not in caplog.text
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        assert user is not None
        row = (
            db.query(PasswordResetToken)
            .filter(PasswordResetToken.token_hash == token_hash)
            .first()
        )
        assert row is not None
        assert row.user_id == user.id
        assert row.used is False
        assert db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == raw_token).first() is None
    finally:
        db.close()

    # Validate endpoint confirms token is valid
    val_res = client.get("/api/auth/reset-password/validate", params={"token": raw_token})
    assert val_res.status_code == 200
    assert val_res.json()["valid"] is True

    # Reset password
    reset_res = client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": new_pw},
    )
    assert reset_res.status_code == 200

    # Old password fails
    fail_login = client.post("/api/auth/login", json={"email": email, "password": old_pw})
    assert fail_login.status_code == 401

    # New password succeeds and preserves role
    ok_login = client.post("/api/auth/login", json={"email": email, "password": new_pw})
    assert ok_login.status_code == 200
    assert ok_login.json()["user"]["role"] == expected_role

    # Reused reset link must fail
    reused_val = client.get("/api/auth/reset-password/validate", params={"token": raw_token})
    assert reused_val.status_code == 400
    reused_reset = client.post(
        "/api/auth/reset-password",
        json={"token": raw_token, "new_password": "AnotherPassword@99"},
    )
    assert reused_reset.status_code == 400


def test_employee_and_admin_password_recovery_and_security_cases(client, monkeypatch, caplog):
    # 1. Non-existent email returns generic success message without sending email
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_EMAIL", "sender@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "test-app-password")
    get_settings.cache_clear()

    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        unknown_res = client.post(
            "/api/auth/forgot-password",
            json={"email": "nobody.unknown@example.com"},
        )
        assert unknown_res.status_code == 200
        assert "if an account exists" in unknown_res.json()["detail"].lower()
        mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()

    # 2. Invalid random token rejected
    assert (
        client.get(
            "/api/auth/reset-password/validate",
            params={"token": "invalid_random_token_1234567890"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/reset-password",
            json={"token": "invalid_random_token_1234567890", "new_password": "NewPassword@123"},
        ).status_code
        == 400
    )

    # 3. Valid Employee password recovery (and restore original password for session tests)
    _run_full_recovery_flow(
        client,
        monkeypatch,
        caplog,
        email="employee@claimflow.com",
        old_pw="Employee@123",
        new_pw="EmployeeNew@456",
        expected_role="employee",
    )
    db = SessionLocal()
    try:
        emp = db.query(User).filter(User.email == "employee@claimflow.com").first()
        emp.password_hash = hash_password("Employee@123")
        db.commit()
    finally:
        db.close()

    # 4. Admin password reset requests are blocked on the backend (403 Forbidden)
    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        adm_forgot = client.post(
            "/api/auth/forgot-password",
            json={"email": "admin@claimflow.com"},
        )
        assert adm_forgot.status_code == 403
        assert "not permitted" in adm_forgot.json()["detail"].lower()
        mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()

    # 5. Expired reset token must be rejected
    sent_exp = []
    with patch("app.services.email_service.smtplib.SMTP") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = (
            lambda frm, to, msg: sent_exp.append(msg)
        )
        assert (
            client.post("/api/auth/forgot-password", json={"email": "employee@claimflow.com"}).status_code
            == 200
        )

    exp_raw_token = _extract_token_from_msg(sent_exp[0])
    exp_hash = hashlib.sha256(exp_raw_token.encode("utf-8")).hexdigest()
    db = SessionLocal()
    try:
        row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == exp_hash).first()
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    finally:
        db.close()

    assert (
        client.get("/api/auth/reset-password/validate", params={"token": exp_raw_token}).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/reset-password",
            json={"token": exp_raw_token, "new_password": "ShouldNotWork@123"},
        ).status_code
        == 400
    )


def test_direct_update_password_employee_admin_and_validations(client):
    # 1. Invalid email format -> 422
    bad_email = client.post(
        "/api/auth/update-password",
        json={
            "email": "not-an-email",
            "new_password": "Password@123",
            "confirm_password": "Password@123",
        },
    )
    assert bad_email.status_code == 422

    # 2. Mismatched passwords -> 422
    mismatch = client.post(
        "/api/auth/update-password",
        json={
            "email": "employee@claimflow.com",
            "new_password": "Password@123",
            "confirm_password": "DifferentPassword@123",
        },
    )
    assert mismatch.status_code == 422

    # 3. Short password (< 6 chars) -> 422
    short_pw = client.post(
        "/api/auth/update-password",
        json={
            "email": "employee@claimflow.com",
            "new_password": "123",
            "confirm_password": "123",
        },
    )
    assert short_pw.status_code == 422

    # 4. Non-existent email -> 404
    unknown = client.post(
        "/api/auth/update-password",
        json={
            "email": "missing.user@example.com",
            "new_password": "ValidPassword@123",
            "confirm_password": "ValidPassword@123",
        },
    )
    assert unknown.status_code == 404
    assert "no account found" in unknown.json()["detail"].lower()

    # 5. Valid Employee password update -> hashed in DB, old fails, new logs in & preserves role
    emp_up = client.post(
        "/api/auth/update-password",
        json={
            "email": "employee@claimflow.com",
            "new_password": "EmployeeUpdated@789",
            "confirm_password": "EmployeeUpdated@789",
        },
    )
    assert emp_up.status_code == 200
    assert emp_up.json()["detail"] == "Password updated successfully!"

    db = SessionLocal()
    try:
        emp = db.query(User).filter(User.email == "employee@claimflow.com").first()
        assert emp.password_hash != "EmployeeUpdated@789"
        assert emp.password_hash.startswith("$2")
    finally:
        db.close()

    assert (
        client.post(
            "/api/auth/login",
            json={"email": "employee@claimflow.com", "password": "Employee@123"},
        ).status_code
        == 401
    )
    emp_login = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "EmployeeUpdated@789"},
    )
    assert emp_login.status_code == 200
    assert emp_login.json()["user"]["role"] == "employee"

    # Restore Employee password cleanly
    assert (
        client.post(
            "/api/auth/update-password",
            json={
                "email": "employee@claimflow.com",
                "new_password": "Employee@123",
                "confirm_password": "Employee@123",
            },
        ).status_code
        == 200
    )

    # 6. Admin account CANNOT update password through Employee update-password endpoint (403 Forbidden)
    adm_up = client.post(
        "/api/auth/update-password",
        json={
            "email": "admin@claimflow.com",
            "new_password": "AdminUpdated@789",
            "confirm_password": "AdminUpdated@789",
        },
    )
    assert adm_up.status_code == 403
    assert "employee accounts only" in adm_up.json()["detail"].lower()

    # Original admin password remains completely untouched
    adm_login = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    assert adm_login.status_code == 200
    assert adm_login.json()["user"]["role"] == "admin"


def test_single_login_restricted_admin_auth_and_security(client, monkeypatch):
    # 1. Wrong Admin password returns exact Unauthorized Access message
    bad_adm = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "WrongPassword"},
    )
    assert bad_adm.status_code == 401
    assert bad_adm.json()["detail"] == "Unauthorized Access! Invalid Admin Credentials."

    # 2. Employee password does not authenticate Admin account
    emp_pw_on_adm = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Employee@123"},
    )
    assert emp_pw_on_adm.status_code == 401
    assert emp_pw_on_adm.json()["detail"] == "Unauthorized Access! Invalid Admin Credentials."

    # 3. Valid Admin login succeeds via single /api/auth/login and can access Admin dashboard
    ok_adm = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    assert ok_adm.status_code == 200
    adm_data = ok_adm.json()
    assert adm_data["user"]["role"] == "admin"
    assert (
        client.get(
            "/api/admin/dashboard",
            headers={"Authorization": f"Bearer {adm_data['access_token']}"},
        ).status_code
        == 200
    )

    # 4. Admin password update via PUT /api/auth/me is blocked (403)
    adm_me_pw = client.put(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {adm_data['access_token']}"},
        json={"current_password": "Admin@123", "new_password": "ChangedAdmin@123"},
    )
    assert adm_me_pw.status_code == 403

    # 5. Valid Employee login succeeds, invalid fails, and Admin API is blocked for Employees
    bad_emp = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "WrongPassword"},
    )
    assert bad_emp.status_code == 401
    assert bad_emp.json()["detail"] == "Invalid email or password."

    ok_emp = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    assert ok_emp.status_code == 200
    emp_data = ok_emp.json()
    assert emp_data["user"]["role"] == "employee"
    assert (
        client.get(
            "/api/admin/dashboard",
            headers={"Authorization": f"Bearer {emp_data['access_token']}"},
        ).status_code
        == 403
    )

    # 6. Direct access to protected Admin URL without auth is blocked (401)
    assert client.get("/api/admin/dashboard").status_code == 401

    # 7. Admin email cannot be registered as an Employee account and no duplicate Admins exist
    reg_adm = client.post(
        "/api/auth/register",
        json={
            "name": "Fake Admin",
            "email": "admin@claimflow.com",
            "password": "SomePassword@123",
        },
    )
    assert reg_adm.status_code == 403
    db = SessionLocal()
    try:
        assert db.query(User).filter(User.role == "admin").count() == 1
    finally:
        db.close()

    # 8. Separate ADMIN_PASSWORD_HASH env verification enforces bcrypt hash exclusively
    custom_hash = hash_password("EnvHashedAdminPass!99")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", custom_hash)
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    get_settings.cache_clear()
    try:
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "admin@claimflow.com", "password": "Admin@123"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/login",
                json={"email": "admin@claimflow.com", "password": "EnvHashedAdminPass!99"},
            ).status_code
            == 200
        )
    finally:
        monkeypatch.setenv("ADMIN_PASSWORD_HASH", "")
        monkeypatch.setenv("ADMIN_PASSWORD", "Admin@123")
        get_settings.cache_clear()
