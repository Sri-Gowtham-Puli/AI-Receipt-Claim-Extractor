import io
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from app.ai.groq_extractor import _validate_and_coerce_ai_json, extract_receipt_info_with_ai
from app.database.session import SessionLocal
from app.models.models import Claim, User
from app.services.duplicate_service import run_duplicate_detection
from app.services.ocr_service import extract_text_from_file
from app.services.validation_service import detect_claim_issues
from app.services.vector_service import parse_natural_language_query
from samples.generate_samples import (
    create_sample_invoice_pdf,
    create_sample_restaurant_png,
    create_sample_transport_jpg,
)


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_health_endpoint(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"


def test_authentication_and_authorization(client):
    # Register new employee
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Priya Nair",
            "email": "priya@example.com",
            "password": "Password@123",
            "department": "Finance",
            "role": "admin",  # Should still be forced to employee on public signup
        },
    )
    assert reg.status_code == 201
    data = reg.json()
    assert data["user"]["role"] == "employee"
    emp_token = data["access_token"]

    # Duplicate email returns 409
    dup_reg = client.post(
        "/api/auth/register",
        json={"name": "Priya 2", "email": "priya@example.com", "password": "Password@123"},
    )
    assert dup_reg.status_code == 409

    # Protected route rejects unauthenticated access
    unauth = client.get("/api/auth/me")
    assert unauth.status_code == 401

    # Employee cannot access admin endpoints
    forbidden = client.get("/api/admin/dashboard", headers=_auth_header(emp_token))
    assert forbidden.status_code == 403

    # Seeded admin can log in and access admin dashboard
    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]
    ok_admin = client.get("/api/admin/dashboard", headers=_auth_header(admin_token))
    assert ok_admin.status_code == 200


def test_upload_validation_and_ocr_extraction(client, tmp_path):
    login = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    emp_token = login.json()["access_token"]

    # 1. Invalid extension rejected
    bad_ext = client.post(
        "/api/receipts/upload",
        headers=_auth_header(emp_token),
        files={"files": ("malware.exe", b"MZdummy", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # 2. Spoofed JPG magic bytes rejected
    bad_magic = client.post(
        "/api/receipts/upload",
        headers=_auth_header(emp_token),
        files={"files": ("fake.jpg", b"not-a-real-jpeg", "image/jpeg")},
    )
    assert bad_magic.status_code == 400

    # 3. Valid PDF & PNG samples upload and extract via OCR + AI
    pdf_path = create_sample_invoice_pdf(tmp_path / "sample_office_invoice.pdf")
    png_path = create_sample_restaurant_png(tmp_path / "sample_restaurant.png")

    # Verify PDF OCR directly
    pdf_ocr = extract_text_from_file(pdf_path, "application/pdf")
    assert "APEX OFFICE SUPPLIES" in pdf_ocr.text
    assert "2950.00" in pdf_ocr.text

    # Verify Image OCR directly (EasyOCR)
    img_ocr = extract_text_from_file(png_path, "image/png")
    assert len(img_ocr.text) > 20

    # Upload PDF via API and run /extract
    with open(pdf_path, "rb") as f:
        up = client.post(
            "/api/receipts/upload",
            headers=_auth_header(emp_token),
            files={"files": ("invoice.pdf", f, "application/pdf")},
        )
    assert up.status_code == 201
    rec = up.json()[0]
    assert rec["receipt_uid"].startswith("REC-")

    ext = client.post(
        f"/api/receipts/{rec['id']}/extract",
        headers=_auth_header(emp_token),
    )
    assert ext.status_code == 200
    ext_body = ext.json()
    assert ext_body["is_demo_mode"] is True
    assert ext_body["claim"]["merchant_name"] == "APEX OFFICE SUPPLIES PVT LTD"
    assert Decimal(str(ext_body["claim"]["total_amount"])) == Decimal("2950.00")
    assert ext_body["claim"]["expense_category"] == "Office Supplies"

    # Cross-user access blocked for another employee
    other = client.post(
        "/api/auth/register",
        json={"name": "Other User", "email": "other@example.com", "password": "Password@123"},
    )
    other_token = other.json()["access_token"]
    blocked = client.get(f"/api/receipts/{rec['id']}", headers=_auth_header(other_token))
    assert blocked.status_code == 403


def test_ai_json_validation_and_strict_nulls():
    raw = json.dumps({
        "merchant_name": "ABC Restaurant",
        "receipt_number": "RCP1025",
        "receipt_date": "2026-12-04",
        "total_amount": 500,
        "currency": "INR",
        "tax_amount": 50,
        "expense_purpose": "Business Lunch",
        "purpose_inferred": False,
        "expense_category": "Food",
        "payment_method": "UPI",
        "missing_fields": [],
        "confidence": {"merchant_name": 0.95, "receipt_date": 0.98, "total_amount": 0.97},
    })
    parsed = _validate_and_coerce_ai_json(raw)
    assert parsed.merchant_name == "ABC Restaurant"
    assert parsed.expense_category == "Food and Dining"
    assert parsed.total_amount == Decimal("500.00")
    assert parsed.tax_amount == Decimal("50.00")

    # Missing fields remain None, never invented
    demo = extract_receipt_info_with_ai("UNKNOWN VENDOR\nTHANK YOU")
    assert demo.is_demo_mode is True
    assert demo.payload.total_amount is None
    assert "total_amount" in demo.payload.missing_fields


def test_missing_field_detection_and_conflicts():
    db = SessionLocal()
    try:
        user = db.query(User).first()
        claim = Claim(
            user_id=user.id,
            merchant_name=None,
            receipt_date=None,
            total_amount=Decimal("-50.00"),
            tax_amount=Decimal("100.00"),
            expense_purpose="Business Lunch",
            purpose_inferred=True,
            expense_category="Food and Dining",
        )
        db.add(claim)
        db.flush()

        issues = detect_claim_issues(db, claim, raw_date_str="31-99-2026")
        fields = {i.field_name for i in issues}
        assert "merchant_name" in fields
        assert "receipt_date" in fields
        assert "total_amount" in fields
        assert "tax_amount" in fields
        assert "expense_purpose" in fields
        assert claim.verification_status == "NEEDS_VERIFICATION"
        db.rollback()
    finally:
        db.close()


def test_duplicate_detection_and_claim_lifecycle(client, tmp_path):
    login = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    emp_token = login.json()["access_token"]

    admin_login = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    admin_token = admin_login.json()["access_token"]

    # Create two identical claims -> duplicate flag must be created, never auto-rejected
    c1 = client.post(
        "/api/claims",
        headers=_auth_header(emp_token),
        json={
            "merchant_name": "City Cab Services",
            "receipt_number": "CAB-9901",
            "receipt_date": "2026-12-02",
            "total_amount": 1210.00,
            "currency": "INR",
            "expense_purpose": "Airport transfer",
            "expense_category": "Transportation",
            "payment_method": "Credit Card",
        },
    )
    assert c1.status_code == 201
    c1_id = c1.json()["id"]

    c2 = client.post(
        "/api/claims",
        headers=_auth_header(emp_token),
        json={
            "merchant_name": "City Cab Services",
            "receipt_number": "CAB-9901",
            "receipt_date": "2026-12-02",
            "total_amount": 1210.00,
            "currency": "INR",
            "expense_purpose": "Airport transfer",
            "expense_category": "Transportation",
            "payment_method": "Credit Card",
        },
    )
    assert c2.status_code == 201
    c2_body = c2.json()
    assert c2_body["claim_status"] == "Draft"  # Never auto-rejected
    assert len(c2_body["duplicate_checks"]) >= 1

    # Submit c1 -> Admin approves c1 -> Export CSV & PDF
    sub = client.post(f"/api/claims/{c1_id}/submit", headers=_auth_header(emp_token))
    assert sub.status_code == 200
    assert sub.json()["claim_status"] == "Submitted"

    app_res = client.put(
        f"/api/admin/claims/{c1_id}/approve",
        headers=_auth_header(admin_token),
        json={"comments": "Verified receipt and approved."},
    )
    assert app_res.status_code == 200
    assert app_res.json()["claim_status"] == "Approved"

    # Submit c2 -> Admin rejects c2 -> Appears in employee verification issues & rejected claims filter
    sub2 = client.post(f"/api/claims/{c2_body['id']}/submit", headers=_auth_header(emp_token))
    assert sub2.status_code == 200
    rej_res = client.put(
        f"/api/admin/claims/{c2_body['id']}/reject",
        headers=_auth_header(admin_token),
        json={"comments": "Duplicate cab receipt needs clarification."},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["claim_status"] == "Rejected"

    emp_issues = client.get(
        f"/api/verification/issues?claim_id={c2_body['id']}&resolved=false",
        headers=_auth_header(emp_token),
    )
    assert emp_issues.status_code == 200
    assert any(i["field_name"] == "admin_rejection" for i in emp_issues.json())

    emp_rejected = client.get(
        "/api/claims?claim_status=Rejected",
        headers=_auth_header(emp_token),
    )
    assert emp_rejected.status_code == 200
    assert any(c["id"] == c2_body["id"] for c in emp_rejected.json()["items"])

    # Admin search by employee email, merchant, and #claim_id
    admin_search_email = client.get(
        "/api/admin/claims?search=employee@claimflow.com",
        headers=_auth_header(admin_token),
    )
    assert admin_search_email.status_code == 200
    assert any(c["id"] == c1_id for c in admin_search_email.json()["items"])

    admin_search_id = client.get(
        f"/api/admin/claims?search=%23{c2_body['id']}",
        headers=_auth_header(admin_token),
    )
    assert admin_search_id.status_code == 200
    assert [c["id"] for c in admin_search_id.json()["items"]] == [c2_body["id"]]

    # CSV & PDF Export
    csv_res = client.get("/api/reports/export/csv", headers=_auth_header(emp_token))
    assert csv_res.status_code == 200
    assert "City Cab Services" in csv_res.text

    pdf_res = client.get("/api/reports/export/pdf", headers=_auth_header(emp_token))
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")


def test_natural_language_search_query_parsing(client):
    f1 = parse_natural_language_query("Find receipts above ₹1,000")
    assert f1["min_amount"] == Decimal("1000")

    f2 = parse_natural_language_query("Find transportation expenses from December")
    assert f2["category"] == "Transportation"
    assert f2["month"] == 12

    f3 = parse_natural_language_query("Show claims from ABC Restaurant")
    assert f3["merchant_hint"] == "ABC Restaurant"

    login = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    emp_token = login.json()["access_token"]
    search_res = client.post(
        "/api/claims/search",
        headers=_auth_header(emp_token),
        json={"query": "Find transportation expenses from December", "top_k": 10},
    )
    assert search_res.status_code == 200
    body = search_res.json()
    assert body["parsed_filters"]["category"] == "Transportation"
    assert len(body["results"]) >= 1
