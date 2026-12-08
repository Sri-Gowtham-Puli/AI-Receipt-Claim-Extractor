import io
import json
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.config import get_settings
from app.rag.vector_store import get_policy_vector_status, retrieve_relevant_policy_chunks


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _login_tokens(client):
    adm = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    emp = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    assert adm.status_code == 200
    assert emp.status_code == 200
    return adm.json()["access_token"], emp.json()["access_token"]


def _build_policy_pdf_bytes(pages_lines: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    for page_lines in pages_lines:
        y = 750
        for line in page_lines:
            c.drawString(50, y, line)
            y -= 18
        c.showPage()
    c.save()
    return buf.getvalue()


def _build_policy_docx_bytes(paragraphs: list[str]) -> bytes:
    body_xml = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{p}</w:t></w:r></w:p>' for p in paragraphs
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body_xml}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _create_extracted_claim(client, emp_token: str, suffix: str, updates: dict) -> dict:
    pdf_bytes = _build_policy_pdf_bytes(
        [
            [
                updates.get("merchant_name") or f"Receipt Merchant {suffix}",
                f"Receipt No: REC-{suffix}",
                f"Date: {updates.get('receipt_date', date.today().isoformat())}",
                f"Total: INR {updates.get('total_amount', 750.00):.2f}",
                updates.get("expense_purpose") or "Business Expense",
            ]
        ]
    )
    up = client.post(
        "/api/receipts/upload",
        headers=_auth(emp_token),
        files={"files": (f"receipt_{suffix}.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    rid = up.json()[0]["id"]
    ext = client.post(f"/api/receipts/{rid}/extract", headers=_auth(emp_token))
    assert ext.status_code == 200
    claim_id = ext.json()["claim"]["id"]
    upd = client.put(f"/api/claims/{claim_id}", headers=_auth(emp_token), json=updates)
    assert upd.status_code == 200, upd.text
    return upd.json()


def _mock_groq_json(verdict_dict: dict):
    reply = MagicMock()
    reply.choices = [MagicMock(message=MagicMock(content=json.dumps(verdict_dict)))]
    return reply


def test_policy_rbac_upload_validation_indexing_and_deletion(client):
    adm_token, emp_token = _login_tokens(client)

    # RBAC: employee & unauthenticated users cannot access policy endpoints
    assert client.get("/api/policies").status_code == 401
    assert client.get("/api/policies", headers=_auth(emp_token)).status_code == 403

    # Upload invalid formats & empty file
    bad_ext = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={"file": ("script.exe", b"MZdummy", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    bad_pdf = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")},
    )
    assert bad_pdf.status_code == 400

    empty_txt = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={"file": ("empty.txt", b"   ", "text/plain")},
    )
    assert empty_txt.status_code == 400

    # 1. Valid PDF upload
    pdf_bytes = _build_policy_pdf_bytes(
        [
            [
                "1. Purpose",
                "Employee reimbursement policy for eligible business expenses.",
                "4. Expense categories and reimbursement limits",
                "Food and Dining: INR 1,000 per claim. Original itemized receipt required.",
                "Accommodation (Hotel): INR 3,000 per night. Itemized hotel receipt required.",
                "Travel: INR 5,000 per trip. Ticket or itinerary required.",
            ],
            [
                "5. Claims exceeding a limit",
                "Claims exceeding category limits require special approval with business justification.",
                "8. Submission deadline",
                "Claims must be submitted within 30 calendar days from the expense date.",
                "9. Ineligible expenses",
                "Personal purchases, fines, and personal entertainment are ineligible and recommended for rejection.",
            ],
        ]
    )
    up_pdf = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={"file": ("company_expense_policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_pdf.status_code == 201, up_pdf.text
    pdf_policy = up_pdf.json()
    assert pdf_policy["processing_status"] == "indexed"
    assert pdf_policy["page_count"] == 2
    assert pdf_policy["chunk_count"] >= 2

    # 2. Valid DOCX upload
    docx_bytes = _build_policy_docx_bytes(
        [
            "4. Expense categories and reimbursement limits",
            "Office Supplies: INR 2,000 per claim for work stationery.",
            "7. Required supporting documents",
            "Original itemized receipt showing merchant, date, and amount.",
        ]
    )
    up_docx = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={
            "file": (
                "office_policy.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_docx.status_code == 201, up_docx.text
    docx_policy = up_docx.json()
    assert docx_policy["processing_status"] == "indexed"
    assert docx_policy["file_format"] == "docx"

    # Verify policy text is actually indexed & retrievable
    status_info = get_policy_vector_status()
    assert status_info["indexed_chunks"] >= 3
    hits = retrieve_relevant_policy_chunks("Food and Dining limit INR 1000 receipt")
    assert any("company_expense_policy.pdf" == h.document_name for h in hits)

    # List & Delete DOCX policy cleanly
    listed = client.get("/api/policies", headers=_auth(adm_token))
    assert listed.status_code == 200
    assert len(listed.json()) >= 2

    deleted = client.delete(f"/api/policies/{docx_policy['id']}", headers=_auth(adm_token))
    assert deleted.status_code == 200
    remaining_ids = [p["id"] for p in client.get("/api/policies", headers=_auth(adm_token)).json()]
    assert docx_policy["id"] not in remaining_ids

    # Clean up PDF policy for subsequent isolated scenario tests
    client.delete(f"/api/policies/{pdf_policy['id']}", headers=_auth(adm_token))


def test_rag_no_policies_insufficient_info_and_rbac(client):
    adm_token, emp_token = _login_tokens(client)

    # Ensure zero active policies exist
    for pol in client.get("/api/policies", headers=_auth(adm_token)).json():
        client.delete(f"/api/policies/{pol['id']}", headers=_auth(adm_token))

    # Create a claim as employee
    c_res = client.post(
        "/api/claims",
        headers=_auth(emp_token),
        json={
            "merchant_name": "City Medical Clinic",
            "receipt_date": date.today().isoformat(),
            "total_amount": 900.00,
            "currency": "INR",
            "expense_purpose": "Consultation",
            "expense_category": "Medical",
        },
    )
    assert c_res.status_code == 201
    claim_id = c_res.json()["id"]
    client.post(f"/api/claims/{claim_id}/submit", headers=_auth(emp_token))

    # Employee cannot trigger RAG analysis
    assert (
        client.post(f"/api/claims/{claim_id}/policy-analysis", headers=_auth(emp_token)).status_code
        == 403
    )

    # Admin running analysis when NO policies exist -> Insufficient Policy Information
    res = client.post(f"/api/claims/{claim_id}/policy-analysis", headers=_auth(adm_token))
    assert res.status_code == 200
    body = res.json()
    assert body["recommendation"] == "Insufficient Policy Information"
    assert body["policy_references"] == []


def test_rag_claim_verification_scenarios_and_advisory_guardrails(client, monkeypatch):
    adm_token, emp_token = _login_tokens(client)

    # Upload structured sample company policy PDF
    pdf_bytes = _build_policy_pdf_bytes(
        [
            [
                "4. Expense categories and reimbursement limits",
                "Food and Dining: INR 1,000 per claim. Must relate to business activity.",
                "Accommodation: INR 3,000 per night. Hotel invoice required.",
                "5. Claims exceeding a limit",
                "Claims above the category limit require special approval.",
            ],
            [
                "7. Required supporting documents",
                "Original itemized receipt showing merchant, date, and amount is required.",
                "8. Submission deadline",
                "Claims must be submitted within 30 calendar days from the expense date.",
                "9. Ineligible expenses",
                "Personal purchases, fines, and personal entertainment are ineligible.",
            ],
        ]
    )
    up = client.post(
        "/api/policies/upload",
        headers=_auth(adm_token),
        files={"file": ("ABC_Reimbursement_Policy.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    policy_id = up.json()["id"]

    # Create claims for scenarios 5, 6, 7, 8, 9 (with real uploaded receipts + manual missing-receipt claim)
    c_within = _create_extracted_claim(
        client,
        emp_token,
        "FOOD750",
        {
            "merchant_name": "Spice Kitchen",
            "receipt_date": date.today().isoformat(),
            "total_amount": 750.00,
            "currency": "INR",
            "expense_purpose": "Client Lunch",
            "expense_category": "Food and Dining",
        },
    )
    client.post(f"/api/claims/{c_within['id']}/submit", headers=_auth(emp_token))

    c_exceed = _create_extracted_claim(
        client,
        emp_token,
        "HOTEL5000",
        {
            "merchant_name": "Grand Stay Hotel",
            "receipt_date": date.today().isoformat(),
            "total_amount": 5000.00,
            "currency": "INR",
            "expense_purpose": "Business Conference Overnight",
            "expense_category": "Accommodation",
        },
    )
    client.post(f"/api/claims/{c_exceed['id']}/submit", headers=_auth(emp_token))

    # Missing supporting receipt + unapproved entertainment category + uncovered Medical category
    c_missing_doc = client.post(
        "/api/claims",
        headers=_auth(emp_token),
        json={
            "merchant_name": "Bistro Express",
            "receipt_date": date.today().isoformat(),
            "total_amount": 400.00,
            "currency": "INR",
            "expense_purpose": "Team snack",
            "expense_category": "Food and Dining",
        },
    ).json()
    client.post(f"/api/claims/{c_missing_doc['id']}/submit", headers=_auth(emp_token))

    c_ineligible = client.post(
        "/api/claims",
        headers=_auth(emp_token),
        json={
            "merchant_name": "PVR Personal Movie",
            "receipt_date": date.today().isoformat(),
            "total_amount": 950.00,
            "currency": "INR",
            "expense_purpose": "Personal entertainment movie ticket",
            "expense_category": "Entertainment",
        },
    ).json()
    client.post(f"/api/claims/{c_ineligible['id']}/submit", headers=_auth(emp_token))

    c_uncovered = _create_extracted_claim(
        client,
        emp_token,
        "MED1200",
        {
            "merchant_name": "Apollo Diagnostics",
            "receipt_date": date.today().isoformat(),
            "total_amount": 1200.00,
            "currency": "INR",
            "expense_purpose": "Annual Health Checkup",
            "expense_category": "Medical",
        },
    )
    client.post(f"/api/claims/{c_uncovered['id']}/submit", headers=_auth(emp_token))

    # When GROQ_API_KEY is missing, endpoint returns clean 503 (never fabricates mock AI output)
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()
    no_key_res = client.post(
        f"/api/claims/{c_within['id']}/policy-analysis",
        headers=_auth(adm_token),
    )
    assert no_key_res.status_code == 503

    # Configure Groq key & test real RAG + Groq Llama 3.3 70B workflow
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_rag_verification")
    get_settings.cache_clear()

    with patch("app.rag.policy_analyzer.Groq") as mock_groq:
        mock_client = mock_groq.return_value

        # Scenario 5: Within limit
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Recommended for Approval",
                "compliance_status": "Compliant",
                "applicable_policy": "ABC_Reimbursement_Policy.pdf - Section 4",
                "allowed_limit": 1000,
                "excess_amount": 0,
                "special_approval_required": False,
                "policy_conflict_detected": False,
                "explanation": "Food claim of INR 750.00 is within the INR 1,000.00 limit with receipt attached.",
                "violations": [],
                "missing_information": [],
                "cited_chunk_indices": [1],
            }
        )
        res_ok = client.post(f"/api/claims/{c_within['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_ok.status_code == 200
        d_ok = res_ok.json()
        assert d_ok["recommendation"] == "Recommended for Approval"
        assert float(d_ok["allowed_limit"]) == 1000.00
        assert float(d_ok["excess_amount"]) == 0.00
        assert len(d_ok["policy_references"]) >= 1
        assert d_ok["policy_references"][0]["document_name"] == "ABC_Reimbursement_Policy.pdf"

        # Scenario 11: AI never auto-approves or auto-rejects
        claim_after_ai = client.get(f"/api/claims/{c_within['id']}", headers=_auth(adm_token)).json()
        assert claim_after_ai["claim_status"] == "Submitted"

        # Scenario 6: Exceeding limit (Python backend computes 5000 - 3000 = 2000)
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Requires Special Approval",
                "compliance_status": "Limit Exceeded",
                "applicable_policy": "ABC_Reimbursement_Policy.pdf - Section 4 & 5",
                "allowed_limit": 3000,
                "excess_amount": 1234,  # Deliberately wrong LLM math; Python backend validation corrects to 2000.00!
                "special_approval_required": True,
                "policy_conflict_detected": False,
                "explanation": "Hotel claim of INR 5,000.00 exceeds the INR 3,000.00 limit by INR 2,000.00.",
                "violations": ["Claim exceeds hotel accommodation limit of INR 3,000 per night."],
                "missing_information": [],
                "cited_chunk_indices": [1],
            }
        )
        res_ex = client.post(f"/api/claims/{c_exceed['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_ex.status_code == 200
        d_ex = res_ex.json()
        assert d_ex["recommendation"] == "Requires Special Approval"
        assert d_ex["special_approval_required"] is True
        assert float(d_ex["allowed_limit"]) == 3000.00
        assert float(d_ex["actual_claimed_amount"]) == 5000.00
        assert float(d_ex["excess_amount"]) == 2000.00

        # Scenario 7: Ineligible / unapproved expense category
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Recommended for Rejection",
                "compliance_status": "Non-Compliant / Ineligible",
                "applicable_policy": "ABC_Reimbursement_Policy.pdf - Section 9",
                "allowed_limit": None,
                "excess_amount": None,
                "special_approval_required": False,
                "policy_conflict_detected": False,
                "explanation": "Personal entertainment expenses are explicitly listed as ineligible.",
                "violations": ["Personal entertainment is an ineligible expense category."],
                "missing_information": [],
                "cited_chunk_indices": [1],
            }
        )
        res_inj = client.post(f"/api/claims/{c_ineligible['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_inj.status_code == 200
        assert res_inj.json()["recommendation"] == "Recommended for Rejection"

        # Scenario 8: Missing supporting documents
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Requires Clarification",
                "compliance_status": "Clarification Needed",
                "applicable_policy": "ABC_Reimbursement_Policy.pdf - Section 7",
                "allowed_limit": 1000,
                "excess_amount": 0,
                "special_approval_required": False,
                "policy_conflict_detected": False,
                "explanation": "Supporting receipt is missing and required before reimbursement decision.",
                "violations": [],
                "missing_information": ["Original itemized receipt missing."],
                "cited_chunk_indices": [1],
            }
        )
        res_miss = client.post(f"/api/claims/{c_missing_doc['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_miss.status_code == 200
        d_miss = res_miss.json()
        assert d_miss["recommendation"] == "Requires Clarification"
        assert any("receipt" in item.lower() for item in d_miss["missing_information"])

        # Scenario 9: Uncovered category when no applicable category rule exists -> Insufficient Policy Information
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Insufficient Policy Information",
                "compliance_status": "Insufficient Policy Information",
                "applicable_policy": None,
                "allowed_limit": None,
                "excess_amount": None,
                "special_approval_required": False,
                "policy_conflict_detected": False,
                "explanation": "The uploaded policy does not state reimbursement rules or limits for Medical expenses.",
                "violations": [],
                "missing_information": ["No applicable Medical reimbursement policy rule found."],
                "cited_chunk_indices": [1],
            }
        )
        res_uncov = client.post(f"/api/claims/{c_uncovered['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_uncov.status_code == 200
        assert res_uncov.json()["recommendation"] == "Insufficient Policy Information"

        # Scenario 10: Conflicting policy sections uploaded
        conflict_txt = b"4. Expense categories and reimbursement limits\nFood and Dining limit is INR 2,500 per claim under executive addendum."
        up_conflict = client.post(
            "/api/policies/upload",
            headers=_auth(adm_token),
            files={"file": ("executive_addendum.txt", conflict_txt, "text/plain")},
        )
        assert up_conflict.status_code == 201
        conflict_id = up_conflict.json()["id"]

        # Even if LLM says Recommended for Approval, Python backend conflict guard downgrades to Requires Clarification!
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Recommended for Approval",
                "compliance_status": "Policy Conflict",
                "applicable_policy": "Conflicting Food Limits",
                "allowed_limit": 1000,
                "excess_amount": 0,
                "special_approval_required": False,
                "policy_conflict_detected": True,
                "explanation": "Two uploaded policy sections specify INR 1,000 vs INR 2,500 for Food and Dining.",
                "violations": [],
                "missing_information": [],
                "cited_chunk_indices": [1, 2],
            }
        )
        res_conf = client.post(f"/api/claims/{c_within['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_conf.status_code == 200
        d_conf = res_conf.json()
        assert d_conf["policy_conflict_detected"] is True
        assert d_conf["recommendation"] == "Requires Clarification"

        # Rate-limit / API failure handled cleanly without crashing
        mock_client.chat.completions.create.side_effect = RuntimeError("429 Too Many Requests rate limit")
        res_rl = client.post(f"/api/claims/{c_within['id']}/policy-analysis", headers=_auth(adm_token))
        assert res_rl.status_code == 503
        assert "rate limit" in res_rl.json()["detail"].lower()

        client.delete(f"/api/policies/{conflict_id}", headers=_auth(adm_token))

    # Scenario 12: Existing GET persisted analysis + Admin Approve / Reject continue working
    saved_get = client.get(f"/api/claims/{c_within['id']}/policy-analysis", headers=_auth(adm_token))
    assert saved_get.status_code == 200
    assert saved_get.json()["claim_id"] == c_within["id"]

    appr = client.put(
        f"/api/admin/claims/{c_within['id']}/approve",
        headers=_auth(adm_token),
        json={"comments": "Admin reviewed RAG analysis and approved."},
    )
    assert appr.status_code == 200
    assert appr.json()["claim_status"] == "Approved"

    rej = client.put(
        f"/api/admin/claims/{c_ineligible['id']}/reject",
        headers=_auth(adm_token),
        json={"comments": "Rejected per ineligible policy."},
    )
    assert rej.status_code == 200
    assert rej.json()["claim_status"] == "Rejected"

    client.delete(f"/api/policies/{policy_id}", headers=_auth(adm_token))
    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()


def test_five_company_policy_pdfs_ocr_classification_and_scoped_retrieval(client, monkeypatch):
    adm_token, emp_token = _login_tokens(client)

    policies_dir = Path(__file__).resolve().parent.parent / "samples" / "policies"
    expected_specs = [
        ("Amazon_Policy.pdf", "Amazon", "Expense & Receipt Review Guidance", 1, "pymupdf"),
        ("Infosys_Expense_Claims_Policy.pdf", "Infosys", "Business Expense Claims", 1, "easyocr"),
        (
            "Google_Financial_Integrity_and_Responsibility.pdf",
            "Google",
            "Financial Integrity & Spending Controls",
            2,
            "easyocr",
        ),
        ("Microsoft_Travel_Policy.pdf", "Microsoft", "Candidate Travel Reimbursement", 2, "pymupdf"),
        ("wipro_limited_remuneration.pdf", "Wipro", "Corporate Governance & Remuneration", 4, "pymupdf"),
    ]

    uploaded_ids = {}
    for fname, exp_company, exp_cat, exp_pages, exp_method in expected_specs:
        pdf_path = policies_dir / fname
        assert pdf_path.exists(), f"Missing sample policy PDF: {pdf_path}"
        with open(pdf_path, "rb") as f:
            res = client.post(
                "/api/policies/upload",
                headers=_auth(adm_token),
                files={"file": (fname, f, "application/pdf")},
            )
        assert res.status_code == 201, res.text
        data = res.json()
        uploaded_ids[exp_company] = data["id"]
        assert data["processing_status"] == "indexed"
        assert data["company_name"] == exp_company
        assert data["policy_category"] == exp_cat
        assert data["page_count"] == exp_pages
        assert data["chunk_count"] >= 1
        assert exp_method in (data.get("extraction_method") or "")

    # Duplicate upload prevention (exact same PDF rejected with 409)
    with open(policies_dir / "Amazon_Policy.pdf", "rb") as f:
        dup_res = client.post(
            "/api/policies/upload",
            headers=_auth(adm_token),
            files={"file": ("Amazon_Policy.pdf", f, "application/pdf")},
        )
    assert dup_res.status_code == 409

    # Company-filtered listing, view file, and reprocess
    ms_list = client.get("/api/policies", headers=_auth(adm_token), params={"company_name": "Microsoft"})
    assert ms_list.status_code == 200
    assert len(ms_list.json()) >= 1
    assert all(p["company_name"] == "Microsoft" for p in ms_list.json())

    amz_id = uploaded_ids["Amazon"]
    view_res = client.get(f"/api/policies/{amz_id}/file", headers=_auth(adm_token))
    assert view_res.status_code == 200
    assert view_res.content.lstrip().startswith(b"%PDF-")

    reproc_res = client.post(f"/api/policies/{amz_id}/reprocess", headers=_auth(adm_token))
    assert reproc_res.status_code == 200
    assert reproc_res.json()["processing_status"] == "indexed"

    # Company-wise retrieval & page citations
    inf_hits = retrieve_relevant_policy_chunks(
        "manager authorization personal expenses", company_name="Infosys"
    )
    assert inf_hits
    assert inf_hits[0].document_name == "Infosys_Expense_Claims_Policy.pdf"
    assert inf_hits[0].page_number == 1
    assert "manager" in inf_hits[0].excerpt.lower()

    ggl_hits = retrieve_relevant_policy_chunks(
        "recording transactions financial accounting irregularities retention", company_name="Google"
    )
    assert ggl_hits
    assert ggl_hits[0].document_name == "Google_Financial_Integrity_and_Responsibility.pdf"
    assert any(h.page_number in {1, 2} for h in ggl_hits)

    ms_nonreimb = retrieve_relevant_policy_chunks(
        "alcohol mini-bar hotel upgrades gambling non-reimbursable", company_name="Microsoft"
    )
    assert ms_nonreimb
    assert any(h.page_number == 2 for h in ms_nonreimb)

    global_no_wipro = retrieve_relevant_policy_chunks(
        "director remuneration stock options RSU PSU",
        exclude_categories={"Corporate Governance & Remuneration"},
    )
    assert all(h.company_name != "Wipro" for h in global_no_wipro)

    # Create a test meal claim for scope & math checks
    c_meal = _create_extracted_claim(
        client,
        emp_token,
        "CANDMEAL90",
        {
            "merchant_name": "Seattle Grill",
            "receipt_date": date.today().isoformat(),
            "total_amount": 90.00,
            "currency": "USD",
            "expense_purpose": "Microsoft interview candidate travel dinner",
            "expense_category": "Food and Dining",
        },
    )
    client.post(f"/api/claims/{c_meal['id']}/submit", headers=_auth(emp_token))

    # Wipro remuneration policy must trigger out-of-scope Insufficient Policy Information without inventing limits
    wipro_eval = client.post(
        f"/api/claims/{c_meal['id']}/policy-analysis",
        headers=_auth(adm_token),
        json={"company_name": "Wipro"},
    )
    assert wipro_eval.status_code == 200
    w_body = wipro_eval.json()
    assert w_body["recommendation"] == "Insufficient Policy Information"
    assert "remuneration" in w_body["explanation"].lower()
    assert w_body["policy_references"][0]["company_name"] == "Wipro"

    # Microsoft candidate travel check enforces $75 USD daily meal limit and flags $15 excess
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_rag_verification")
    get_settings.cache_clear()
    with patch("app.rag.policy_analyzer.Groq") as mock_groq:
        mock_client = mock_groq.return_value
        mock_client.chat.completions.create.return_value = _mock_groq_json(
            {
                "recommendation": "Requires Special Approval",
                "compliance_status": "Limit Exceeded",
                "applicable_policy": "Microsoft — Microsoft_Travel_Policy.pdf",
                "allowed_limit": 75,
                "excess_amount": 15,
                "special_approval_required": True,
                "policy_conflict_detected": False,
                "explanation": "Candidate daily meal limit is USD 75.00; USD 90.00 exceeds the daily cap by USD 15.00.",
                "violations": ["Meal expense exceeds candidate daily limit of USD 75.00."],
                "missing_information": [],
                "cited_chunk_indices": [1],
            }
        )
        ms_eval = client.post(
            f"/api/claims/{c_meal['id']}/policy-analysis",
            headers=_auth(adm_token),
            json={"company_name": "Microsoft"},
        )
        assert ms_eval.status_code == 200
        m_body = ms_eval.json()
        assert m_body["recommendation"] == "Requires Special Approval"
        assert float(m_body["allowed_limit"]) == 75.00
        assert float(m_body["excess_amount"]) == 15.00
        assert m_body["policy_references"][0]["company_name"] == "Microsoft"
        assert m_body["policy_references"][0]["page_number"] in {1, 2}

    monkeypatch.setenv("GROQ_API_KEY", "")
    get_settings.cache_clear()

    # Clean up test policies
    for pid in uploaded_ids.values():
        client.delete(f"/api/policies/{pid}", headers=_auth(adm_token))
