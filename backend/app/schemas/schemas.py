from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.utils.constants import EXPENSE_CATEGORIES, UserRole


# ---------------- Auth & Users ---------------- #

class UserRegister(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=128)
    department: Optional[str] = Field(default=None, max_length=100)


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)


class UserUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    department: Optional[str] = Field(default=None, max_length=100)
    current_password: Optional[str] = None
    new_password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    role: str
    department: Optional[str] = None
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------- Line Items & Extraction ---------------- #

class LineItem(BaseModel):
    description: str
    quantity: Optional[float] = 1.0
    unit_price: Optional[Decimal] = None
    total_price: Optional[Decimal] = None


class AIExtractedPayload(BaseModel):
    merchant_name: Optional[str] = None
    receipt_number: Optional[str] = None
    receipt_date: Optional[str] = None
    subtotal: Optional[Decimal] = None
    discount_amount: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    currency: Optional[str] = "INR"
    tax_amount: Optional[Decimal] = None
    expense_purpose: Optional[str] = None
    purpose_inferred: bool = False
    expense_category: str = "Other"
    payment_method: Optional[str] = None
    items: List[LineItem] = Field(default_factory=list)
    missing_fields: List[str] = Field(default_factory=list)
    uncertain_fields: List[str] = Field(default_factory=list)
    confidence: Dict[str, float] = Field(default_factory=dict)

    @field_validator("expense_category", mode="before")
    @classmethod
    def normalize_category(cls, v: Any) -> str:
        if not v:
            return "Other"
        val = str(v).strip()
        if val in EXPENSE_CATEGORIES:
            return val
        from app.utils.constants import CATEGORY_ALIASES
        return CATEGORY_ALIASES.get(val.lower(), "Other")


# ---------------- Receipts ---------------- #

class ReceiptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_uid: str
    user_id: int
    original_filename: str
    stored_filename: str
    file_hash: str
    mime_type: str
    file_size: int
    ocr_text: Optional[str] = None
    ocr_confidence: Optional[Decimal] = None
    processing_status: str
    error_message: Optional[str] = None
    created_at: datetime
    claim_id: Optional[int] = None


class ExtractionLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_id: int
    model_name: str
    extraction_result: str
    extraction_status: str
    created_at: datetime


class ReceiptDetailOut(ReceiptOut):
    extraction_logs: List[ExtractionLogOut] = Field(default_factory=list)


# ---------------- Verification, History, Duplicates ---------------- #

class VerificationIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    field_name: str
    issue_description: str
    severity: str
    resolved: bool
    created_at: datetime


class VerificationIssueUpdate(BaseModel):
    resolved: bool


class ClaimHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    action: str
    comments: Optional[str] = None
    performed_by: Optional[int] = None
    performer_name: Optional[str] = None
    created_at: datetime


class DuplicateCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    possible_duplicate_id: int
    similarity_score: Decimal
    match_reason: Optional[str] = None
    review_status: str
    created_at: datetime
    duplicate_merchant_name: Optional[str] = None
    duplicate_receipt_date: Optional[date] = None
    duplicate_total_amount: Optional[Decimal] = None
    duplicate_claim_status: Optional[str] = None


class DuplicateReviewUpdate(BaseModel):
    review_status: str = Field(..., pattern="^(pending|confirmed_duplicate|dismissed)$")


# ---------------- Claims ---------------- #

class ClaimCreate(BaseModel):
    receipt_id: Optional[int] = None
    merchant_name: Optional[str] = Field(default=None, max_length=255)
    receipt_number: Optional[str] = Field(default=None, max_length=120)
    receipt_date: Optional[date] = None
    total_amount: Optional[Decimal] = None
    currency: str = Field(default="INR", max_length=10)
    tax_amount: Optional[Decimal] = None
    expense_purpose: Optional[str] = Field(default=None, max_length=500)
    expense_category: str = Field(default="Other", max_length=100)
    payment_method: Optional[str] = Field(default=None, max_length=80)
    items: List[LineItem] = Field(default_factory=list)


class ClaimUpdate(BaseModel):
    merchant_name: Optional[str] = Field(default=None, max_length=255)
    receipt_number: Optional[str] = Field(default=None, max_length=120)
    receipt_date: Optional[date] = None
    total_amount: Optional[Decimal] = None
    currency: Optional[str] = Field(default=None, max_length=10)
    tax_amount: Optional[Decimal] = None
    expense_purpose: Optional[str] = Field(default=None, max_length=500)
    expense_category: Optional[str] = Field(default=None, max_length=100)
    payment_method: Optional[str] = Field(default=None, max_length=80)
    items: Optional[List[LineItem]] = None
    purpose_inferred: Optional[bool] = None
    comments: Optional[str] = Field(default=None, max_length=1000)


class VerifyClaimRequest(BaseModel):
    comments: Optional[str] = Field(default=None, max_length=1000)
    mark_verified: bool = True
    resolve_all_issues: bool = True


class AdminDecisionRequest(BaseModel):
    comments: Optional[str] = Field(default=None, max_length=1000)


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    receipt_id: Optional[int] = None
    receipt_uid: Optional[str] = None
    user_name: Optional[str] = None
    user_email: Optional[str] = None
    merchant_name: Optional[str] = None
    receipt_number: Optional[str] = None
    receipt_date: Optional[date] = None
    total_amount: Optional[Decimal] = None
    currency: str
    tax_amount: Optional[Decimal] = None
    expense_purpose: Optional[str] = None
    expense_category: str
    payment_method: Optional[str] = None
    items: List[LineItem] = Field(default_factory=list)
    confidence: Dict[str, float] = Field(default_factory=dict)
    purpose_inferred: bool = False
    is_demo_extraction: bool = False
    claim_status: str
    verification_status: str
    unresolved_issues_count: int = 0
    duplicate_flags_count: int = 0
    created_at: datetime
    updated_at: datetime


class ClaimDetailOut(ClaimOut):
    receipt: Optional[ReceiptOut] = None
    verification_issues: List[VerificationIssueOut] = Field(default_factory=list)
    history: List[ClaimHistoryOut] = Field(default_factory=list)
    duplicate_checks: List[DuplicateCheckOut] = Field(default_factory=list)


class PaginatedClaimsOut(BaseModel):
    items: List[ClaimOut]
    total: int
    page: int
    page_size: int


class ExtractionResponse(BaseModel):
    receipt: ReceiptOut
    claim: ClaimDetailOut
    extracted_data: AIExtractedPayload
    is_demo_mode: bool = False
    warning_message: Optional[str] = None


# ---------------- Semantic Search & Reports ---------------- #

class SemanticSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    top_k: int = Field(default=15, ge=1, le=100)


class SemanticSearchResultItem(BaseModel):
    claim: ClaimOut
    similarity_score: Optional[float] = None
    match_type: str  # "semantic+sql", "sql", "semantic"


class SemanticSearchResponse(BaseModel):
    query: str
    parsed_filters: Dict[str, Any]
    vector_backend: str
    results: List[SemanticSearchResultItem]


# ---------------- Company Policies & RAG Policy Analysis ---------------- #

class CompanyPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    file_format: str
    file_size: int
    company_name: Optional[str] = None
    policy_title: Optional[str] = None
    policy_category: Optional[str] = None
    extraction_method: Optional[str] = None
    scope_note: Optional[str] = None
    page_count: int
    chunk_count: int
    upload_date: datetime
    processing_status: str
    error_message: Optional[str] = None
    uploaded_by: Optional[int] = None


class PolicyReferenceOut(BaseModel):
    document_name: str
    company_name: Optional[str] = None
    policy_title: Optional[str] = None
    policy_category: Optional[str] = None
    page_number: Optional[int] = None
    section: Optional[str] = None
    excerpt: str
    relevance_score: Optional[float] = None


class PolicyAnalysisRequest(BaseModel):
    company_name: Optional[str] = Field(default=None, max_length=120)


class PolicyAnalysisOut(BaseModel):
    id: int
    claim_id: int
    analyzed_by: Optional[int] = None
    target_company: Optional[str] = None
    recommendation: str
    compliance_status: str
    applicable_policy: Optional[str] = None
    allowed_limit: Optional[Decimal] = None
    actual_claimed_amount: Optional[Decimal] = None
    ocr_extracted_amount: Optional[Decimal] = None
    excess_amount: Optional[Decimal] = None
    currency: str = "INR"
    special_approval_required: bool = False
    policy_conflict_detected: bool = False
    explanation: str
    policy_references: List[PolicyReferenceOut] = Field(default_factory=list)
    violations: List[str] = Field(default_factory=list)
    missing_information: List[str] = Field(default_factory=list)
    python_checks: Dict[str, Any] = Field(default_factory=dict)
    model_name: Optional[str] = None
    analysis_date: datetime
    advisory_notice: str = (
        "AI Recommendation is advisory only and never automatically approves or rejects a claim. "
        "An authorized administrator must make the final decision."
    )


# ---------------- Forgot & Reset Password ---------------- #

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=6, max_length=128)


class UpdatePasswordRequest(BaseModel):
    email: EmailStr
    new_password: str = Field(..., min_length=6, max_length=128)
    confirm_password: str = Field(..., min_length=6, max_length=128)

    @model_validator(mode="after")
    def validate_passwords(self):
        if not self.new_password.strip():
            raise ValueError("Password cannot be blank.")
        if self.new_password != self.confirm_password:
            raise ValueError("New password and re-entered password do not match.")
        return self
