import json
from datetime import date
from unittest.mock import MagicMock, patch

from app.config import get_settings


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_chatbot_requires_authentication_and_valid_question(client):
    unauth_chat = client.post("/api/chatbot/chat", json={"question": "How many claims?"})
    assert unauth_chat.status_code == 401

    unauth_sugg = client.get("/api/chatbot/suggestions")
    assert unauth_sugg.status_code == 401

    emp_login = client.post(
        "/api/auth/login",
        json={"email": "employee@claimflow.com", "password": "Employee@123"},
    )
    assert emp_login.status_code == 200
    emp_token = emp_login.json()["access_token"]

    # Empty question rejected gracefully by Pydantic validation (422)
    empty_q = client.post("/api/chatbot/chat", headers=_auth(emp_token), json={"question": ""})
    assert empty_q.status_code == 422

    # Whitespace-only or off-topic question handled gracefully without crashing
    ws_q = client.post("/api/chatbot/chat", headers=_auth(emp_token), json={"question": "   "})
    assert ws_q.status_code == 200
    assert ws_q.json()["intent"] == "out_of_scope"

    off_topic = client.post(
        "/api/chatbot/chat",
        headers=_auth(emp_token),
        json={"question": "What is the capital of France?"},
    )
    assert off_topic.status_code == 200
    assert off_topic.json()["intent"] == "out_of_scope"
    assert "AI Expense Assistant" in off_topic.json()["answer"]


def test_chatbot_employee_empty_results_and_personal_queries_and_isolation(client):
    # Register two distinct employees for strict isolation testing
    r1 = client.post(
        "/api/auth/register",
        json={"name": "Maya Sharma", "email": "maya.chat@example.com", "password": "Password@123"},
    )
    assert r1.status_code == 201
    maya_token = r1.json()["access_token"]

    r2 = client.post(
        "/api/auth/register",
        json={"name": "Rohan Verma", "email": "rohan.chat@example.com", "password": "Password@123"},
    )
    assert r2.status_code == 201
    rohan_token = r2.json()["access_token"]

    # Empty database results for Maya before any claims exist
    empty_res = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "What is the status of my latest claim?"},
    )
    assert empty_res.status_code == 200
    assert "no claims" in empty_res.json()["answer"].lower()

    # Create claims for Maya (1 Submitted, 1 Approved) and a separate high-value claim for Rohan
    c_m1 = client.post(
        "/api/claims",
        headers=_auth(maya_token),
        json={
            "merchant_name": "Metro Bistro",
            "receipt_date": date.today().isoformat(),
            "total_amount": 600.00,
            "currency": "INR",
            "expense_purpose": "Client Coffee",
            "expense_category": "Food and Dining",
        },
    )
    assert c_m1.status_code == 201
    m1_id = c_m1.json()["id"]
    client.post(f"/api/claims/{m1_id}/submit", headers=_auth(maya_token))

    c_m2 = client.post(
        "/api/claims",
        headers=_auth(maya_token),
        json={
            "merchant_name": "Blue Cab",
            "receipt_date": date.today().isoformat(),
            "total_amount": 1400.00,
            "currency": "INR",
            "expense_purpose": "Airport Pickup",
            "expense_category": "Transportation",
        },
    )
    assert c_m2.status_code == 201
    m2_id = c_m2.json()["id"]
    client.post(f"/api/claims/{m2_id}/submit", headers=_auth(maya_token))

    adm_login = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    adm_token = adm_login.json()["access_token"]
    client.put(f"/api/admin/claims/{m2_id}/approve", headers=_auth(adm_token), json={"comments": "OK"})

    # Rohan's private claim (Maya must never see 8800.00)
    c_r1 = client.post(
        "/api/claims",
        headers=_auth(rohan_token),
        json={
            "merchant_name": "Grand Hotel",
            "receipt_date": date.today().isoformat(),
            "total_amount": 8800.00,
            "currency": "INR",
            "expense_purpose": "Conference Stay",
            "expense_category": "Accommodation",
        },
    )
    assert c_r1.status_code == 201

    # 1. Personal claim count
    q_count = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "How many claims have I submitted?"},
    )
    assert q_count.status_code == 200
    assert q_count.json()["data"]["submitted_claims_count"] == 2
    assert "2" in q_count.json()["answer"]

    # 2. Pending claim count
    q_pending = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "How many claims are pending?"},
    )
    assert q_pending.status_code == 200
    assert q_pending.json()["data"]["awaiting_approval_count"] == 1
    assert "1" in q_pending.json()["answer"]

    # 3. Total claimed amount (must reflect Maya's 2000.00, NOT Rohan's 8800.00)
    q_total = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "What is my total claimed amount?"},
    )
    assert q_total.status_code == 200
    assert "2,000.00" in q_total.json()["answer"]
    assert "8,800" not in q_total.json()["answer"]

    # 4. Latest claim status
    q_latest = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "What is the status of my latest claim?"},
    )
    assert q_latest.status_code == 200
    assert q_latest.json()["data"]["latest_claim"]["claim_id"] == m2_id
    assert "Approved" in q_latest.json()["answer"]

    # 5. Attempt to access another employee's claims -> denied
    q_cross = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "Show claims for Rohan Verma"},
    )
    assert q_cross.status_code == 200
    assert q_cross.json()["intent"] == "unauthorized_scope"
    assert "access denied" in q_cross.json()["answer"].lower()
    assert "8,800" not in q_cross.json()["answer"]

    q_org = client.post(
        "/api/chatbot/chat",
        headers=_auth(maya_token),
        json={"question": "How many employees are registered?"},
    )
    assert q_org.status_code == 200
    assert q_org.json()["intent"] == "unauthorized_scope"


def test_chatbot_admin_queries_and_groq_integration_resilience(client, monkeypatch):
    adm_login = client.post(
        "/api/auth/login",
        json={"email": "admin@claimflow.com", "password": "Admin@123"},
    )
    assert adm_login.status_code == 200
    adm_token = adm_login.json()["access_token"]

    # 1. Total employee count
    a1 = client.post(
        "/api/chatbot/chat",
        headers=_auth(adm_token),
        json={"question": "How many employees are registered?"},
    )
    assert a1.status_code == 200
    assert a1.json()["data"]["registered_employees"] >= 3

    # 2. Total claim count
    a2 = client.post(
        "/api/chatbot/chat",
        headers=_auth(adm_token),
        json={"question": "How many total claims have been submitted?"},
    )
    assert a2.status_code == 200
    assert a2.json()["data"]["total_claims"] >= 3

    # 3. Pending and approved claim counts
    a3 = client.post(
        "/api/chatbot/chat",
        headers=_auth(adm_token),
        json={"question": "How many claims are pending?"},
    )
    assert a3.status_code == 200
    assert a3.json()["data"]["waiting_admin_review_count"] >= 1
    assert a3.json()["data"]["approved_count"] >= 1

    # 4. Total approved reimbursement
    a4 = client.post(
        "/api/chatbot/chat",
        headers=_auth(adm_token),
        json={"question": "What is the total approved amount?"},
    )
    assert a4.status_code == 200
    assert a4.json()["data"]["total_approved_amount"] >= 1400.0

    # 5. Specific employee's claim summary
    a5 = client.post(
        "/api/chatbot/chat",
        headers=_auth(adm_token),
        json={"question": "Show expense summary for Maya Sharma"},
    )
    assert a5.status_code == 200
    assert a5.json()["intent"] == "admin_employee_summary"
    assert a5.json()["data"]["matched_employee"]["email"] == "maya.chat@example.com"
    assert "2,000.00" in a5.json()["answer"]

    # 6. Verify Llama 3.3 70B integration path & graceful handling when Groq API raises an error
    monkeypatch.setenv("GROQ_API_KEY", "gsk_mock_key_for_chatbot_test")
    get_settings.cache_clear()

    intent_reply = MagicMock()
    intent_reply.choices = [MagicMock(message=MagicMock(content=json.dumps({"intent": "admin_overview"})))]
    answer_reply = MagicMock()
    answer_reply.choices = [
        MagicMock(message=MagicMock(content="Verified Llama 3.3 70B answer from SQLite results."))
    ]

    with patch("app.chatbot.chatbot_service.Groq") as mock_groq:
        mock_client = mock_groq.return_value
        mock_client.chat.completions.create.side_effect = [intent_reply, answer_reply]

        llm_ok = client.post(
            "/api/chatbot/chat",
            headers=_auth(adm_token),
            json={"question": "How many total claims have been submitted?"},
        )
        assert llm_ok.status_code == 200
        assert llm_ok.json()["used_llm"] is True
        assert llm_ok.json()["model_name"] == "llama-3.3-70b-versatile"
        assert "Verified Llama 3.3 70B" in llm_ok.json()["answer"]

        # Groq API error must NOT crash the application; falls back cleanly to grounded DB response
        mock_client.chat.completions.create.side_effect = RuntimeError("Groq service unavailable")
        llm_err = client.post(
            "/api/chatbot/chat",
            headers=_auth(adm_token),
            json={"question": "How many employees are registered?"},
        )
        assert llm_err.status_code == 200
        assert llm_err.json()["used_llm"] is False
        assert "registered employee" in llm_err.json()["answer"].lower()

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    get_settings.cache_clear()
