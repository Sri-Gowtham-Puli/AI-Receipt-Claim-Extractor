import json
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from groq import Groq
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.models import Claim, CompanyPolicy, PolicyAnalysis
from app.rag.policy_rules_validator import (
    build_claim_policy_query,
    detect_claim_company_hint,
    run_python_policy_checks,
)
from app.rag.vector_store import RetrievedPolicyChunk, retrieve_relevant_policy_chunks
from app.schemas.schemas import PolicyAnalysisOut, PolicyReferenceOut
from app.utils.constants import PolicyProcessingStatus, PolicyRecommendation

logger = logging.getLogger(__name__)

ALLOWED_RECOMMENDATIONS = {r.value for r in PolicyRecommendation}

POLICY_ANALYSIS_SYSTEM_PROMPT = """You are a meticulous Enterprise Expense Policy Compliance Auditor inside a Retrieval-Augmented Generation (RAG) system.
Evaluate an employee's expense claim STRICTLY against the RETRIEVED_POLICY_CHUNKS and PYTHON_BACKEND_VALIDATION provided.

Return ONLY valid JSON matching this schema:
{
  "recommendation": one of [
    "Recommended for Approval",
    "Recommended for Rejection",
    "Requires Clarification",
    "Requires Special Approval",
    "Insufficient Policy Information"
  ],
  "compliance_status": string (e.g. "Compliant", "Limit Exceeded", "Non-Compliant / Ineligible", "Clarification Needed", "Policy Conflict", "Insufficient Policy Information", "Out of Scope / Unrelated Policy"),
  "applicable_policy": string or null (Company name, document filename, and main section title),
  "allowed_limit": number or null,
  "excess_amount": number or null,
  "special_approval_required": boolean,
  "policy_conflict_detected": boolean,
  "explanation": string (clear plain-English explanation explicitly separating Source-Document Facts from any General Review Recommendations),
  "violations": [list of concise violation strings grounded strictly in the retrieved policy],
  "missing_information": [list of missing documents, unclear fields, or missing policy limits/deadlines needed before decision],
  "cited_chunk_indices": [list of 1-based integers referencing RETRIEVED_POLICY_CHUNKS supporting your findings]
}

CRITICAL AUDIT & SCOPE RULES:
1. Advisory ONLY: You are assisting an administrator. Never state that the claim has been approved or rejected.
2. NEVER invent company limits, receipt thresholds, deadlines, or approval rules not explicitly stated in RETRIEVED_POLICY_CHUNKS.
3. Preserve strict company & document scope:
   - Amazon's "Expense and Receipt Review" is review guidance only and explicitly instructs NOT to assume limits, thresholds, deadlines, or approval levels unless confirmed by a current approved policy.
   - Infosys's "Expense Claims" states prior manager authorization is required and personal expenses are not reimbursed, without specifying numeric limits.
   - Google's "Ensure Financial Integrity and Responsibility" covers responsible spending, documentation/attendees/reason, transaction recording, and controls, without fixed monetary limits.
   - Microsoft's "Microsoft Candidate Travel Policy" applies ONLY to interview candidates (within 30 days of interview date; meals $75/day, phone/internet $30/day) — DO NOT apply candidate travel rules to ordinary employees.
   - Wipro's "Nomination and Remuneration policy" governs Board/Director/KMP remuneration, NOT employee expense claims — never treat it as an expense reimbursement policy.
4. If the retrieved policy chunks do NOT contain enough information to verify limits or rules for this claim (for example, missing reimbursement caps or an out-of-scope document), return "Insufficient Policy Information" or "Requires Clarification" and clearly list what policy information is unavailable.
5. Respect PYTHON_BACKEND_VALIDATION for all numeric arithmetic (claimed amount, OCR amount, allowed limit, excess amount, deadline days).
6. If two retrieved excerpts from the SAME company conflict, set "policy_conflict_detected": true and request admin review. Do not treat different companies' policies as a conflict.
7. Cite ONLY chunk indices present in RETRIEVED_POLICY_CHUNKS, naming the company, PDF filename, and page number in your explanation.
"""


class _LLMPolicyVerdict(BaseModel):
    recommendation: str
    compliance_status: str
    applicable_policy: Optional[str] = None
    allowed_limit: Optional[float] = None
    excess_amount: Optional[float] = None
    special_approval_required: bool = False
    policy_conflict_detected: bool = False
    explanation: str
    violations: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    cited_chunk_indices: List[int] = Field(default_factory=list)


class PolicyAnalysisUnavailableError(RuntimeError):
    """Raised when the Groq LLM service is unconfigured, unreachable, or rate-limited."""


def _to_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def _build_references_from_chunks(
    chunks: List[RetrievedPolicyChunk],
    cited_indices: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    selected: List[RetrievedPolicyChunk] = []
    if cited_indices:
        for idx in cited_indices:
            if isinstance(idx, int) and 1 <= idx <= len(chunks):
                ch = chunks[idx - 1]
                if all(existing.chunk_id != ch.chunk_id for existing in selected):
                    selected.append(ch)
    if not selected:
        selected = chunks[:4]

    refs = []
    for ch in selected:
        excerpt = ch.excerpt.strip()
        if len(excerpt) > 480:
            excerpt = excerpt[:477].rstrip() + "..."
        refs.append(
            {
                "document_name": ch.document_name,
                "company_name": ch.company_name,
                "policy_title": ch.policy_title,
                "policy_category": ch.policy_category,
                "page_number": ch.page_number,
                "section": ch.section,
                "excerpt": excerpt,
                "relevance_score": ch.relevance_score,
            }
        )
    return refs


def _build_claim_context_payload(claim: Claim) -> Dict[str, Any]:
    items = []
    if claim.line_items_json:
        try:
            raw_items = json.loads(claim.line_items_json)
            if isinstance(raw_items, list):
                items = raw_items[:15]
        except Exception:
            items = []

    return {
        "claim_id": claim.id,
        "employee_name": claim.user.name if claim.user else None,
        "employee_department": claim.user.department if claim.user else None,
        "merchant_name": claim.merchant_name,
        "receipt_number": claim.receipt_number,
        "receipt_date": claim.receipt_date.isoformat() if claim.receipt_date else None,
        "claim_created_date": claim.created_at.date().isoformat() if claim.created_at else None,
        "employee_claimed_amount": float(claim.total_amount) if claim.total_amount is not None else None,
        "currency": claim.currency or "INR",
        "tax_amount": float(claim.tax_amount) if claim.tax_amount is not None else None,
        "expense_category": claim.expense_category,
        "expense_purpose": claim.expense_purpose,
        "payment_method": claim.payment_method,
        "line_items": items,
        "has_attached_receipt": claim.receipt_id is not None,
        "receipt_filename": claim.receipt.original_filename if claim.receipt else None,
        "ocr_text_excerpt": (claim.receipt.ocr_text or "")[:1200] if claim.receipt else None,
    }


def analyze_claim_against_policies(
    db: Session,
    claim: Claim,
    admin_user_id: Optional[int],
    target_company: Optional[str] = None,
) -> PolicyAnalysis:
    """
    Execute the company-aware RAG compliance verification pipeline:
    1. Resolve company scope (explicit admin choice or company hint from claim).
    2. Retrieve relevant policy chunks with company/page/section metadata.
    3. Guard against unrelated governance/remuneration documents and candidate-only scope misuse.
    4. Compute deterministic Python backend validations.
    5. Pass retrieved chunks + claim facts + Python checks to Groq LLM.
    6. Persist and return advisory PolicyAnalysis (never alters claim_status).
    """
    requested_company = target_company.strip() if target_company and target_company.strip() else None

    policy_query = db.query(CompanyPolicy).filter(
        CompanyPolicy.processing_status == PolicyProcessingStatus.INDEXED.value
    )
    if requested_company:
        policy_query = policy_query.filter(
            func.lower(CompanyPolicy.company_name) == requested_company.lower()
        )
    indexed_policies = policy_query.all()

    python_checks = run_python_policy_checks(claim, [], target_company=requested_company)
    actual_dec = _to_decimal(python_checks.get("actual_claimed_amount"))
    ocr_dec = _to_decimal(python_checks.get("ocr_extracted_amount"))

    # Gate 1: No uploaded/indexed policies exist (for workspace or requested company)
    if not indexed_policies:
        scope_msg = (
            f"No indexed policy documents were found for '{requested_company}'."
            if requested_company
            else "No indexed company policy documents were found in the system."
        )
        row = PolicyAnalysis(
            claim_id=claim.id,
            analyzed_by=admin_user_id,
            target_company=requested_company,
            recommendation=PolicyRecommendation.INSUFFICIENT_POLICY_INFORMATION.value,
            compliance_status="Insufficient Policy Information",
            applicable_policy=None,
            allowed_limit=None,
            actual_claimed_amount=actual_dec,
            ocr_extracted_amount=ocr_dec,
            excess_amount=None,
            currency=claim.currency or "INR",
            special_approval_required=False,
            policy_conflict_detected=False,
            explanation=(
                f"{scope_msg} Upload relevant company policy documents (PDF, DOCX, or TXT) in Company Policies before running policy analysis."
            ),
            policy_references=json.dumps([]),
            violations=json.dumps([]),
            missing_information=json.dumps(
                python_checks.get("missing_information", []) + [scope_msg]
            ),
            python_checks_json=json.dumps(python_checks),
            model_name="rag-retrieval-gate (no matching policies indexed)",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    effective_company = requested_company
    if not effective_company:
        hinted = detect_claim_company_hint(claim)
        if hinted and any((p.company_name or "").lower() == hinted.lower() for p in indexed_policies):
            effective_company = hinted

    query_text, focus_terms = build_claim_policy_query(claim, company_name=effective_company)
    exclude_cats = None if effective_company else {"Corporate Governance & Remuneration"}
    retrieved_chunks = retrieve_relevant_policy_chunks(
        query_text=query_text,
        focus_terms=focus_terms,
        company_name=effective_company,
        exclude_categories=exclude_cats,
        top_k=8,
        min_score=0.05,
    )

    # Gate 2: Vector store returned no relevant policy chunks
    if not retrieved_chunks:
        row = PolicyAnalysis(
            claim_id=claim.id,
            analyzed_by=admin_user_id,
            target_company=effective_company,
            recommendation=PolicyRecommendation.INSUFFICIENT_POLICY_INFORMATION.value,
            compliance_status="Insufficient Policy Information",
            applicable_policy=None,
            allowed_limit=None,
            actual_claimed_amount=actual_dec,
            ocr_extracted_amount=ocr_dec,
            excess_amount=None,
            currency=claim.currency or "INR",
            special_approval_required=False,
            policy_conflict_detected=False,
            explanation=(
                f"No relevant policy sections were retrieved for expense category '{claim.expense_category}'"
                + (f" under {effective_company}." if effective_company else ".")
                + " Uploaded documents do not provide sufficient policy rules for this claim."
            ),
            policy_references=json.dumps([]),
            violations=json.dumps([]),
            missing_information=json.dumps(
                python_checks.get("missing_information", [])
                + ["No applicable company expense reimbursement policy rule was retrieved."]
            ),
            python_checks_json=json.dumps(python_checks),
            model_name="rag-retrieval-gate (no matching excerpts)",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    python_checks = run_python_policy_checks(
        claim, retrieved_chunks, target_company=effective_company
    )

    # Gate 3: Unrelated governance / remuneration documents (e.g., Wipro Nomination & Remuneration)
    if all("remuneration" in ch.policy_category.lower() for ch in retrieved_chunks):
        refs = _build_references_from_chunks(retrieved_chunks[:2])
        first_ch = retrieved_chunks[0]
        row = PolicyAnalysis(
            claim_id=claim.id,
            analyzed_by=admin_user_id,
            target_company=effective_company,
            recommendation=PolicyRecommendation.INSUFFICIENT_POLICY_INFORMATION.value,
            compliance_status="Out of Scope / Unrelated Policy",
            applicable_policy=f"{first_ch.company_name} — {first_ch.document_name} ({first_ch.policy_title})",
            allowed_limit=None,
            actual_claimed_amount=actual_dec,
            ocr_extracted_amount=ocr_dec,
            excess_amount=None,
            currency=claim.currency or "INR",
            special_approval_required=False,
            policy_conflict_detected=False,
            explanation=(
                f"Source-Document Fact: '{first_ch.document_name}' ({first_ch.company_name}) is a Nomination and Remuneration Policy "
                "covering appointment and remuneration of Directors, KMP, and Senior Management Personnel. "
                "It is NOT an employee expense reimbursement policy and contains no rules for employee expense claims."
            ),
            policy_references=json.dumps(refs, ensure_ascii=False),
            violations=json.dumps([]),
            missing_information=json.dumps(
                python_checks.get("missing_information", [])
                + [
                    f"No employee expense reimbursement policy is available for {first_ch.company_name}; "
                    f"'{first_ch.document_name}' covers executive/director remuneration only."
                ]
            ),
            python_checks_json=json.dumps(python_checks, ensure_ascii=False),
            model_name="rag-scope-guard (unrelated remuneration policy)",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    # Step 3: Call Groq Cloud API with ONLY retrieved chunks + claim facts + Python validation
    settings = get_settings()
    if not settings.GROQ_API_KEY or not settings.GROQ_API_KEY.strip():
        raise PolicyAnalysisUnavailableError(
            "GROQ_API_KEY is not configured in backend/.env. "
            "Configure a valid Groq API key to generate RAG policy analysis."
        )

    formatted_chunks = [
        {
            "chunk_index": idx,
            "company_name": ch.company_name,
            "document_name": ch.document_name,
            "policy_title": ch.policy_title,
            "policy_category": ch.policy_category,
            "page_number": ch.page_number,
            "section": ch.section,
            "relevance_score": ch.relevance_score,
            "excerpt": ch.excerpt,
        }
        for idx, ch in enumerate(retrieved_chunks, start=1)
    ]

    user_payload = {
        "TARGET_COMPANY_SCOPE": effective_company or "All Indexed Expense/Review Policies (Auto)",
        "CLAIM_DETAILS": _build_claim_context_payload(claim),
        "PYTHON_BACKEND_VALIDATION": python_checks,
        "RETRIEVED_POLICY_CHUNKS": formatted_chunks,
    }

    client = Groq(api_key=settings.GROQ_API_KEY.strip())
    last_error: Optional[Exception] = None
    verdict: Optional[_LLMPolicyVerdict] = None
    active_model = settings.GROQ_MODEL
    tried_fallback_model = False

    for attempt in range(3):
        try:
            completion = client.chat.completions.create(
                model=active_model,
                temperature=0.0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": POLICY_ANALYSIS_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            "Analyze this expense claim strictly against RETRIEVED_POLICY_CHUNKS and "
                            "PYTHON_BACKEND_VALIDATION. Respect company and policy scope boundaries; "
                            "never invent limits or apply candidate-only / remuneration policies inappropriately.\n\n"
                            + json.dumps(user_payload, ensure_ascii=False, indent=2)
                        ),
                    },
                ],
            )
            raw_content = completion.choices[0].message.content or "{}"
            parsed_json = json.loads(raw_content)
            verdict = _LLMPolicyVerdict.model_validate(parsed_json)
            break
        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = exc
            logger.warning("Groq policy analysis JSON validation failed (attempt %d): %s", attempt + 1, exc)
        except Exception as exc:
            err_str = str(exc)
            logger.error("Groq policy analysis API failed on model %s: %s", active_model, err_str)
            if ("model_not_found" in err_str or "does not exist" in err_str.lower()) and not tried_fallback_model:
                tried_fallback_model = True
                try:
                    available = [m.id for m in client.models.list().data]
                    preferred = [
                        "llama-3.3-70b-versatile",
                        "openai/gpt-oss-120b",
                        "qwen/qwen3.8-27b",
                        "openai/gpt-oss-20b",
                    ]
                    candidate = next((m for m in preferred if m in available and m != active_model), None)
                    if candidate is None:
                        candidate = next(
                            (
                                m
                                for m in available
                                if m != active_model
                                and not any(x in m.lower() for x in ("whisper", "guard", "orpheus"))
                            ),
                            None,
                        )
                    if candidate:
                        logger.info("Switching RAG policy analysis model from %s to available Groq model %s", active_model, candidate)
                        active_model = candidate
                        continue
                except Exception as list_exc:
                    logger.warning("Failed listing fallback Groq models: %s", list_exc)
            if "429" in err_str or "rate" in err_str.lower():
                raise PolicyAnalysisUnavailableError(
                    "Groq API rate limit reached while analyzing claim. Please retry in a moment."
                ) from exc
            raise PolicyAnalysisUnavailableError(
                f"Groq AI policy verification failed ({err_str}). Please check API connectivity and retry."
            ) from exc

    if verdict is None:
        raise PolicyAnalysisUnavailableError(
            f"Groq AI returned an invalid policy analysis format ({last_error}). Please retry."
        )

    rec = (
        verdict.recommendation
        if verdict.recommendation in ALLOWED_RECOMMENDATIONS
        else PolicyRecommendation.REQUIRES_CLARIFICATION.value
    )
    conflict = bool(verdict.policy_conflict_detected or python_checks.get("policy_conflict_detected"))
    if conflict and rec == PolicyRecommendation.RECOMMENDED_FOR_APPROVAL.value:
        rec = PolicyRecommendation.REQUIRES_CLARIFICATION.value

    py_allowed = _to_decimal(python_checks.get("allowed_limit"))
    py_excess = _to_decimal(python_checks.get("excess_amount"))
    allowed_limit = py_allowed if py_allowed is not None else _to_decimal(verdict.allowed_limit)
    excess_amount = py_excess if py_excess is not None else _to_decimal(verdict.excess_amount)
    if excess_amount is None and allowed_limit is not None and actual_dec is not None:
        excess_amount = max(Decimal("0.00"), (actual_dec - allowed_limit).quantize(Decimal("0.01")))

    special_approval = bool(
        verdict.special_approval_required
        or (excess_amount is not None and excess_amount > Decimal("0.00"))
        or rec == PolicyRecommendation.REQUIRES_SPECIAL_APPROVAL.value
    )

    merged_missing: List[str] = []
    for item in list(python_checks.get("missing_information", [])) + list(verdict.missing_information or []):
        text_item = str(item).strip()
        if text_item and text_item not in merged_missing:
            merged_missing.append(text_item)

    merged_violations: List[str] = []
    for v in verdict.violations or []:
        v_str = str(v).strip()
        if v_str and v_str not in merged_violations:
            merged_violations.append(v_str)
    if python_checks.get("deadline_exceeded"):
        days_elapsed = python_checks.get("days_since_receipt")
        d_list = python_checks.get("policy_deadline_days_found") or []
        deadline_note = (
            f"Submitted {days_elapsed} days after receipt date, exceeding the {d_list[0]}-day policy deadline."
            if d_list
            else "Submitted outside policy deadline."
        )
        if not any("deadline" in v.lower() or "day" in v.lower() for v in merged_violations):
            merged_violations.append(deadline_note)

    references = _build_references_from_chunks(retrieved_chunks, verdict.cited_chunk_indices)

    row = PolicyAnalysis(
        claim_id=claim.id,
        analyzed_by=admin_user_id,
        target_company=effective_company,
        recommendation=rec,
        compliance_status=verdict.compliance_status[:80] or rec,
        applicable_policy=(
            verdict.applicable_policy
            or f"{references[0]['company_name']} — {references[0]['document_name']}"
        )[:255],
        allowed_limit=allowed_limit,
        actual_claimed_amount=actual_dec,
        ocr_extracted_amount=ocr_dec,
        excess_amount=excess_amount,
        currency=claim.currency or "INR",
        special_approval_required=special_approval,
        policy_conflict_detected=conflict,
        explanation=verdict.explanation.strip(),
        policy_references=json.dumps(references, ensure_ascii=False),
        violations=json.dumps(merged_violations, ensure_ascii=False),
        missing_information=json.dumps(merged_missing, ensure_ascii=False),
        python_checks_json=json.dumps(python_checks, ensure_ascii=False),
        model_name=active_model,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def serialize_policy_analysis(row: PolicyAnalysis) -> PolicyAnalysisOut:
    def _loads_list(raw: Optional[str]) -> List[Any]:
        if not raw:
            return []
        try:
            val = json.loads(raw)
            return val if isinstance(val, list) else []
        except Exception:
            return []

    def _loads_dict(raw: Optional[str]) -> Dict[str, Any]:
        if not raw:
            return {}
        try:
            val = json.loads(raw)
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}

    refs = [
        PolicyReferenceOut.model_validate(item)
        for item in _loads_list(row.policy_references)
        if isinstance(item, dict)
    ]

    return PolicyAnalysisOut(
        id=row.id,
        claim_id=row.claim_id,
        analyzed_by=row.analyzed_by,
        target_company=row.target_company,
        recommendation=row.recommendation,
        compliance_status=row.compliance_status,
        applicable_policy=row.applicable_policy,
        allowed_limit=row.allowed_limit,
        actual_claimed_amount=row.actual_claimed_amount,
        ocr_extracted_amount=row.ocr_extracted_amount,
        excess_amount=row.excess_amount,
        currency=row.currency,
        special_approval_required=row.special_approval_required,
        policy_conflict_detected=row.policy_conflict_detected,
        explanation=row.explanation,
        policy_references=refs,
        violations=[str(v) for v in _loads_list(row.violations)],
        missing_information=[str(m) for m in _loads_list(row.missing_information)],
        python_checks=_loads_dict(row.python_checks_json),
        model_name=row.model_name,
        analysis_date=row.analysis_date,
    )
