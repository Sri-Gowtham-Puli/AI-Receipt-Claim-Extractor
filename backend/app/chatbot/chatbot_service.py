import json
import logging
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from groq import Groq
from sqlalchemy.orm import Session

from app.chatbot.chatbot_schemas import ChatResponse
from app.chatbot.database_queries import (
    format_money,
    get_admin_employee_expense_summary,
    get_admin_latest_claims,
    get_admin_overview,
    get_admin_top_employees,
    get_admin_waiting_review_claims,
    get_employee_awaiting_approval,
    get_employee_claims_filtered,
    get_employee_highest_expense,
    get_employee_latest_claim,
    get_employee_recent_claims,
    get_employee_summary,
)
from app.config import get_settings
from app.models.models import User
from app.utils.constants import ClaimStatus, UserRole

logger = logging.getLogger(__name__)

EMPLOYEE_SUGGESTED_QUESTIONS = [
    "How many claims have I submitted?",
    "What is my total claimed amount?",
    "What is the status of my latest claim?",
    "Which of my claims are still awaiting approval?",
    "Show my claims from this month.",
    "What was my highest expense?",
]

ADMIN_SUGGESTED_QUESTIONS = [
    "How many employees are registered?",
    "How many claims are pending?",
    "What is the total approved amount?",
    "Which employees have submitted the most claims?",
    "Which claims are waiting for admin review?",
    "Show a summary of employee expenses.",
]

MONTH_NAMES = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

INTENT_SYSTEM_PROMPT = """You are an intent classifier for an enterprise Expense Management Database Chatbot.
Given the user's question and their role ("employee" or "admin"), return ONLY valid JSON:
{
  "intent": string,
  "status": "Draft" | "Submitted" | "Pending Verification" | "Approved" | "Rejected" | null,
  "this_month": boolean,
  "month": integer 1-12 or null,
  "year": integer or null,
  "min_amount": number or null,
  "max_amount": number or null,
  "employee_name": string or null
}

Allowed intents for role "employee":
- "employee_summary" (counts, totals, approved/pending/rejected counts, total claimed/approved amount)
- "employee_latest_claim" (status of latest/most recent single claim)
- "employee_recent_claims" (list of recent claims)
- "employee_highest_expense" (highest/largest/max expense claim)
- "employee_awaiting_approval" (claims awaiting/pending approval or review)
- "employee_filtered_claims" (claims from this month, specific month, status, or amount filter)
- "unauthorized_scope" (employee asking about other employees, all employees, or organization-wide data)
- "out_of_scope" (unrelated to expenses, receipts, claims, or reimbursements)

Allowed intents for role "admin":
- "admin_overview" (registered employee count, total/pending/approved/rejected claim counts, total claimed/approved amounts, this month expense)
- "admin_top_employees" (employees with the most claims or highest totals)
- "admin_latest_claims" (latest submitted claims)
- "admin_waiting_review" (claims waiting for admin review)
- "admin_employee_summary" (summary of employee expenses, or claims for a specific employee/date/amount/status)
- "out_of_scope" (unrelated to expenses, receipts, claims, employees, or reimbursements)
"""

ANSWER_SYSTEM_PROMPT = """You are **AI Expense Assistant**, a helpful assistant for the Receipt and Claim Extractor system.
Answer the user's question clearly and concisely using ONLY the verified SQLite DATABASE_RESULTS provided below.

STRICT RULES:
1. NEVER invent, guess, or extrapolate any numbers, dates, employee names, merchants, or claim statuses not present in DATABASE_RESULTS.
2. Format monetary amounts consistently (e.g. INR 1,250.00).
3. Explain claim statuses clearly (Draft, Submitted, Pending Verification, Approved, Rejected).
4. If no matching records exist in DATABASE_RESULTS, clearly say so.
5. Never expose confidential information or other users' private records to unauthorized roles.
6. Stay strictly focused on expense claims, receipts, reimbursements, and authorized user statistics.
"""


def _is_employee_cross_user_attempt(question_lower: str) -> bool:
    patterns = [
        r"\bother\s+employee",
        r"\banother\s+employee",
        r"\bother\s+users?\b",
        r"\ball\s+employees?\b",
        r"\beveryone'?s?\s+claims?\b",
        r"\bcompany[-\s]*wide\b",
        r"\borganization\b",
        r"\bhow\s+many\s+employees\b",
        r"\bregistered\s+employees\b",
        r"\bwhich\s+employees\b",
        r"\btop\s+employees\b",
        r"\bemployee\s+expenses\b",
        r"\bclaims\s+(?:of|for|by|from)\s+(?!me\b|my\b|myself\b)[a-z]+\b",
        r"\b([a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})\b",
    ]
    for pat in patterns:
        if re.search(pat, question_lower):
            return True
    return False


def _is_expense_domain(question_lower: str) -> bool:
    keywords = [
        "claim", "claims", "claimed", "expense", "expenses", "receipt", "receipts",
        "reimbursement", "reimbursements", "approve", "approved", "approval",
        "reject", "rejected", "pending", "draft", "submitted", "verification",
        "verify", "highest", "latest", "recent", "total", "amount", "spend",
        "spent", "employee", "employees", "month", "summary", "status", "bill", "bills",
        "hello", "hi", "help", "what can you do",
    ]
    return any(kw in question_lower for kw in keywords)


def _extract_basic_filters(question: str) -> Dict[str, Any]:
    low = question.lower()
    out: Dict[str, Any] = {
        "status": None,
        "this_month": False,
        "month": None,
        "year": None,
        "min_amount": None,
        "max_amount": None,
        "employee_name": None,
    }

    if "approved" in low:
        out["status"] = ClaimStatus.APPROVED.value
    elif "rejected" in low:
        out["status"] = ClaimStatus.REJECTED.value
    elif "pending verification" in low:
        out["status"] = ClaimStatus.PENDING_VERIFICATION.value
    elif "draft" in low:
        out["status"] = ClaimStatus.DRAFT.value

    if "this month" in low or "current month" in low:
        today = datetime.now(timezone.utc).date()
        out["this_month"] = True
        out["month"] = today.month
        out["year"] = today.year
    else:
        for m_name, m_num in MONTH_NAMES.items():
            if re.search(rf"\b{m_name}\b", low):
                out["month"] = m_num
                break
        y_match = re.search(r"\b(20\d{2})\b", low)
        if y_match:
            out["year"] = int(y_match.group(1))

    above_match = re.search(
        r"(?:above|over|more\s+than|greater\s+than|>=?)\s*(?:₹|rs\.?|inr|\$)?\s*([\d,]+(?:\.\d{1,2})?)",
        low,
    )
    if above_match:
        out["min_amount"] = Decimal(above_match.group(1).replace(",", ""))

    below_match = re.search(
        r"(?:below|under|less\s+than|<=?)\s*(?:₹|rs\.?|inr|\$)?\s*([\d,]+(?:\.\d{1,2})?)",
        low,
    )
    if below_match:
        out["max_amount"] = Decimal(below_match.group(1).replace(",", ""))

    # Extract email or "employee <Name>" / "<Name>'s claims"
    email_match = re.search(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", question)
    if email_match:
        out["employee_name"] = email_match.group(1)
    else:
        poss = re.search(r"\bfor\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b", question)
        if poss and poss.group(1).lower() not in {"admin", "this", "last", "review"}:
            out["employee_name"] = poss.group(1)
        else:
            gen = re.search(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)'s\s+claim", question)
            if gen:
                out["employee_name"] = gen.group(1)

    return out


def _classify_intent_rules(question: str, role: str) -> Tuple[str, Dict[str, Any]]:
    low = question.lower().strip()
    filters = _extract_basic_filters(question)

    if not _is_expense_domain(low):
        return "out_of_scope", filters

    if role != UserRole.ADMIN.value:
        if _is_employee_cross_user_attempt(low):
            return "unauthorized_scope", filters

        if any(k in low for k in ["latest", "last claim", "most recent claim", "newest claim"]):
            return "employee_latest_claim", filters
        if any(k in low for k in ["highest", "largest", "biggest", "maximum", "max expense", "top expense"]):
            return "employee_highest_expense", filters
        if any(k in low for k in ["awaiting approval", "waiting for approval", "still awaiting", "waiting approval"]):
            return "employee_awaiting_approval", filters
        if any(k in low for k in ["recent claims", "show my claims", "list my claims", "my recent", "show claims"]):
            if filters["this_month"] or filters["month"] or filters["status"] or filters["min_amount"] or filters["max_amount"]:
                return "employee_filtered_claims", filters
            return "employee_recent_claims", filters
        if filters["this_month"] or filters["month"] or filters["min_amount"] or filters["max_amount"]:
            return "employee_filtered_claims", filters
        return "employee_summary", filters

    # Admin role
    if any(k in low for k in ["most claims", "top employee", "highest claims", "submitted the most"]):
        return "admin_top_employees", filters
    if any(k in low for k in ["waiting for admin", "waiting for review", "awaiting review", "need review", "needs review"]):
        return "admin_waiting_review", filters
    if any(k in low for k in ["latest submitted", "latest claims", "recent claims", "recently submitted"]):
        return "admin_latest_claims", filters
    if filters["employee_name"] or "summary of employee" in low or "employee expenses" in low or "employee summary" in low:
        return "admin_employee_summary", filters
    if filters["min_amount"] or filters["max_amount"] or (filters["month"] and not filters["this_month"]):
        return "admin_employee_summary", filters
    return "admin_overview", filters


def _classify_intent_with_llm(question: str, role: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    settings = get_settings()
    if not settings.GROQ_API_KEY or not settings.GROQ_API_KEY.strip():
        return None
    try:
        client = Groq(api_key=settings.GROQ_API_KEY)
        completion = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                {"role": "user", "content": f"role: {role}\nquestion: {question}"},
            ],
        )
        raw = completion.choices[0].message.content or "{}"
        parsed = json.loads(raw)
        intent = str(parsed.get("intent") or "").strip()
        if not intent:
            return None

        filters = _extract_basic_filters(question)
        if parsed.get("status"):
            filters["status"] = parsed["status"]
        if parsed.get("this_month"):
            today = datetime.now(timezone.utc).date()
            filters["this_month"] = True
            filters["month"] = today.month
            filters["year"] = today.year
        elif parsed.get("month"):
            filters["month"] = int(parsed["month"])
        if parsed.get("year"):
            filters["year"] = int(parsed["year"])
        if parsed.get("min_amount") is not None:
            filters["min_amount"] = Decimal(str(parsed["min_amount"]))
        if parsed.get("max_amount") is not None:
            filters["max_amount"] = Decimal(str(parsed["max_amount"]))
        if parsed.get("employee_name"):
            filters["employee_name"] = str(parsed["employee_name"]).strip()

        return intent, filters
    except Exception as exc:
        logger.warning("Chatbot LLM intent classification fallback (%s)", exc)
        return None


def _execute_safe_query(
    db: Session,
    user: User,
    intent: str,
    filters: Dict[str, Any],
) -> Tuple[str, Dict[str, Any]]:
    """Dispatch intent to strictly role-scoped, parameterized SQLAlchemy queries."""
    if intent == "out_of_scope":
        return intent, {}

    # Hard RBAC boundary: non-admins can NEVER invoke admin intents
    if user.role != UserRole.ADMIN.value:
        if intent == "unauthorized_scope" or intent.startswith("admin_"):
            return "unauthorized_scope", {}

        if intent == "employee_latest_claim":
            return intent, get_employee_latest_claim(db, user)
        if intent == "employee_recent_claims":
            return intent, get_employee_recent_claims(db, user, limit=5)
        if intent == "employee_highest_expense":
            return intent, get_employee_highest_expense(db, user)
        if intent == "employee_awaiting_approval":
            return intent, get_employee_awaiting_approval(db, user)
        if intent == "employee_filtered_claims":
            return intent, get_employee_claims_filtered(
                db,
                user,
                status=filters.get("status"),
                month=filters.get("month"),
                year=filters.get("year"),
                min_amount=filters.get("min_amount"),
                max_amount=filters.get("max_amount"),
            )
        return "employee_summary", get_employee_summary(db, user)

    # Admin role
    if intent == "admin_top_employees":
        return intent, get_admin_top_employees(db, user)
    if intent == "admin_latest_claims":
        return intent, get_admin_latest_claims(db, user, only_submitted=True)
    if intent == "admin_waiting_review":
        return intent, get_admin_waiting_review_claims(db, user)
    if intent == "admin_employee_summary":
        return intent, get_admin_employee_expense_summary(
            db,
            user,
            employee_query=filters.get("employee_name"),
            status=filters.get("status"),
            month=filters.get("month"),
            year=filters.get("year"),
            min_amount=filters.get("min_amount"),
            max_amount=filters.get("max_amount"),
        )
    return "admin_overview", get_admin_overview(db, user)


def _render_deterministic_answer(question: str, role: str, intent: str, data: Dict[str, Any]) -> str:
    """Grounded deterministic response builder using real SQLite query results."""
    if intent == "unauthorized_scope":
        return (
            "Access denied: You are signed in as an Employee, so I can only access your own "
            "expense claims and personal totals. I cannot view other employees' claims or "
            "organization-wide statistics."
        )

    if intent == "out_of_scope":
        return (
            "I am the AI Expense Assistant for Receipt and Claim Extractor. "
            "Please ask about your expense claims, reimbursement totals, claim statuses, "
            "or (for admins) employee claim summaries."
        )

    q_low = question.lower()

    if role != UserRole.ADMIN.value:
        if intent == "employee_summary":
            if data.get("total_claims", 0) == 0:
                return "You do not have any expense claims in the system yet."
            if "how many" in q_low and "submitted" in q_low:
                return (
                    f"You have submitted {data['submitted_claims_count']} claim(s) "
                    f"(plus {data['draft_count']} draft claim(s), {data['total_claims']} total)."
                )
            if "pending" in q_low or "awaiting" in q_low:
                return (
                    f"You currently have {data['awaiting_approval_count']} claim(s) pending review "
                    f"({data['submitted_count']} Submitted, {data['pending_verification_count']} Pending Verification)."
                )
            if "approved" in q_low and ("amount" in q_low or "reimbursement" in q_low or "total" in q_low):
                return (
                    f"Your total approved reimbursement amount is {data['formatted_total_approved']} "
                    f"across {data['approved_count']} approved claim(s)."
                )
            if "approved" in q_low:
                return f"You have {data['approved_count']} approved claim(s) totaling {data['formatted_total_approved']}."
            if "rejected" in q_low:
                return f"You have {data['rejected_count']} rejected claim(s)."
            if "total" in q_low and ("claimed" in q_low or "amount" in q_low):
                return (
                    f"Your total claimed amount across {data['total_claims']} claim(s) is "
                    f"{data['formatted_total_claimed']} ({data['formatted_total_approved']} approved)."
                )
            return (
                f"Here is your claim summary: {data['total_claims']} total claim(s) "
                f"({data['submitted_claims_count']} submitted, {data['awaiting_approval_count']} pending review, "
                f"{data['approved_count']} approved, {data['rejected_count']} rejected, {data['draft_count']} draft). "
                f"Total claimed: {data['formatted_total_claimed']}; Total approved: {data['formatted_total_approved']}."
            )

        if intent == "employee_latest_claim":
            c = data.get("latest_claim")
            if not c:
                return "You have no claims recorded yet."
            return (
                f"Your latest claim is Claim #{c['claim_id']} for {c['merchant_name']} "
                f"({c['formatted_amount'] or 'amount not set'}, dated {c['receipt_date'] or 'no date'}). "
                f"Current status: {c['claim_status']} (Verification: {c['verification_status']})."
            )

        if intent == "employee_highest_expense":
            c = data.get("highest_claim")
            if not c:
                return "You have no expense claims with a recorded amount yet."
            return (
                f"Your highest expense is Claim #{c['claim_id']} at {c['merchant_name']} "
                f"for {c['formatted_amount']} on {c['receipt_date'] or 'unknown date'} "
                f"(Status: {c['claim_status']})."
            )

        if intent in {"employee_recent_claims", "employee_awaiting_approval", "employee_filtered_claims"}:
            claims = data.get("claims") or []
            if not claims:
                return "No matching claims were found in your account."
            lines = [
                f"- Claim #{c['claim_id']}: {c['merchant_name']} | {c['formatted_amount'] or 'N/A'} | "
                f"{c['receipt_date'] or 'No date'} | Status: {c['claim_status']}"
                for c in claims[:8]
            ]
            header = f"Found {data.get('count', len(claims))} matching claim(s)"
            if data.get("formatted_total_amount"):
                header += f" totaling {data['formatted_total_amount']}"
            elif data.get("formatted_total_pending"):
                header += f" totaling {data['formatted_total_pending']}"
            return header + ":\n" + "\n".join(lines)

    # Admin deterministic rendering
    if intent == "admin_overview":
        if "how many employees" in q_low or "registered" in q_low:
            return (
                f"There are {data['registered_employees']} registered employee(s) "
                f"(and {data['registered_admins']} administrator(s), {data['total_users']} total users)."
            )
        if "this month" in q_low:
            return (
                f"For {data['this_month_label']}, there are {data['this_month_claim_count']} claim(s) "
                f"totaling {data['formatted_this_month_total']}."
            )
        if "approved" in q_low and ("amount" in q_low or "total" in q_low or "reimbursement" in q_low):
            return (
                f"The total approved reimbursement amount is {data['formatted_total_approved']} "
                f"across {data['approved_count']} approved claim(s)."
            )
        if "pending" in q_low:
            return (
                f"There are {data['waiting_admin_review_count']} claim(s) pending review "
                f"({data['submitted_count']} Submitted, {data['pending_verification_count']} Pending Verification)."
            )
        if "rejected" in q_low:
            return f"There are {data['rejected_count']} rejected claim(s)."
        if "how many" in q_low and "submitted" in q_low:
            return (
                f"{data['submitted_claims_count']} claim(s) have been submitted "
                f"({data['total_claims']} total including {data['draft_count']} draft(s))."
            )
        return (
            f"Organization Overview: {data['registered_employees']} registered employee(s), "
            f"{data['total_claims']} total claim(s) ({data['submitted_claims_count']} submitted, "
            f"{data['waiting_admin_review_count']} awaiting review, {data['approved_count']} approved, "
            f"{data['rejected_count']} rejected). Total claimed: {data['formatted_total_claimed']}; "
            f"Total approved: {data['formatted_total_approved']}."
        )

    if intent == "admin_top_employees":
        emps = data.get("employees") or []
        if not emps:
            return "No employee claims have been recorded yet."
        lines = [
            f"- {e['name']} ({e['email']}): {e['claim_count']} claim(s), total {e['formatted_total_amount']}"
            for e in emps[:5]
        ]
        return "Top employees by submitted claim count:\n" + "\n".join(lines)

    if intent in {"admin_latest_claims", "admin_waiting_review"}:
        claims = data.get("claims") or []
        if not claims:
            return "There are no matching claims in the queue."
        lines = [
            f"- Claim #{c['claim_id']} ({c.get('employee_name') or 'Employee'}): {c['merchant_name']} | "
            f"{c['formatted_amount'] or 'N/A'} | {c['receipt_date'] or 'No date'} | {c['claim_status']}"
            for c in claims[:8]
        ]
        return f"Found {data.get('count', len(claims))} claim(s):\n" + "\n".join(lines)

    if intent == "admin_employee_summary":
        if not data.get("employee_found", True):
            return f"No employee matching '{data.get('employee_query')}' was found in the database."
        summaries = data.get("employee_summaries") or []
        if not summaries:
            return "No matching employee expense records were found."
        lines = [
            f"- {s['name']} ({s['email']}): {s['claim_count']} claim(s), "
            f"total {s['formatted_total_amount']} (approved {s['formatted_approved_amount']})"
            for s in summaries[:10]
        ]
        return (
            f"Employee Expense Summary ({data['count']} matching claim(s), "
            f"total {data['formatted_total_amount']}):\n" + "\n".join(lines)
        )

    return "No matching expense data was found."


def _generate_answer_with_llm(
    question: str,
    role: str,
    intent: str,
    data: Dict[str, Any],
) -> Optional[str]:
    settings = get_settings()
    if not settings.GROQ_API_KEY or not settings.GROQ_API_KEY.strip():
        return None
    if intent in {"unauthorized_scope", "out_of_scope"}:
        return None

    try:
        client = Groq(api_key=settings.GROQ_API_KEY)
        completion = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            temperature=0.1,
            messages=[
                {"role": "system", "content": ANSWER_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"User Role: {role}\n"
                        f"Question: {question}\n"
                        f"Intent: {intent}\n"
                        f"DATABASE_RESULTS:\n{json.dumps(data, default=str)}"
                    ),
                },
            ],
        )
        content = (completion.choices[0].message.content or "").strip()
        return content or None
    except Exception as exc:
        logger.warning("Groq chatbot response generation failed (%s); using deterministic grounded answer.", exc)
        return None


def handle_chat_question(db: Session, user: User, question: str) -> ChatResponse:
    """
    End-to-end grounded chatbot pipeline:
    1. Identify authenticated user & role (from DB User object).
    2. Classify intent & filters (Groq Llama 3.3 70B when configured, else rules) + enforce RBAC scope.
    3. Execute safe, predefined, parameterized SQLAlchemy queries.
    4. Generate natural-language response via Llama 3.3 70B grounded strictly on SQLite data
       (with deterministic grounded fallback if Groq key is unset or API errors occur).
    """
    settings = get_settings()
    cleaned_q = question.strip()
    suggestions = (
        ADMIN_SUGGESTED_QUESTIONS if user.role == UserRole.ADMIN.value else EMPLOYEE_SUGGESTED_QUESTIONS
    )

    if not cleaned_q:
        return ChatResponse(
            question=question,
            answer="Please enter a question about your expense claims or receipts.",
            role=user.role,
            intent="out_of_scope",
            data={},
            suggested_questions=suggestions,
            used_llm=False,
            model_name=settings.GROQ_MODEL,
        )

    # Always run rule-based safety & baseline intent check first
    rule_intent, rule_filters = _classify_intent_rules(cleaned_q, user.role)
    if rule_intent in {"unauthorized_scope", "out_of_scope"}:
        answer = _render_deterministic_answer(cleaned_q, user.role, rule_intent, {})
        return ChatResponse(
            question=cleaned_q,
            answer=answer,
            role=user.role,
            intent=rule_intent,
            data={},
            suggested_questions=suggestions,
            used_llm=False,
            model_name=settings.GROQ_MODEL,
        )

    llm_classification = _classify_intent_with_llm(cleaned_q, user.role)
    if llm_classification:
        intent, filters = llm_classification
    else:
        intent, filters = rule_intent, rule_filters

    final_intent, data = _execute_safe_query(db, user, intent, filters)

    llm_answer = _generate_answer_with_llm(cleaned_q, user.role, final_intent, data)
    if llm_answer:
        return ChatResponse(
            question=cleaned_q,
            answer=llm_answer,
            role=user.role,
            intent=final_intent,
            data=data,
            suggested_questions=suggestions,
            used_llm=True,
            model_name=settings.GROQ_MODEL,
        )

    deterministic_answer = _render_deterministic_answer(cleaned_q, user.role, final_intent, data)
    return ChatResponse(
        question=cleaned_q,
        answer=deterministic_answer,
        role=user.role,
        intent=final_intent,
        data=data,
        suggested_questions=suggestions,
        used_llm=False,
        model_name=f"{settings.GROQ_MODEL} (grounded-fallback)" if not settings.GROQ_API_KEY else settings.GROQ_MODEL,
    )
