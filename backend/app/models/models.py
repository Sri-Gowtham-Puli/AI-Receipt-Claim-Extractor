from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database.session import Base
from app.utils.constants import (
    ClaimStatus,
    DuplicateReviewStatus,
    IssueSeverity,
    ReceiptProcessingStatus,
    UserRole,
    VerificationStatus,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default=UserRole.EMPLOYEE.value)
    department = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    receipts = relationship("Receipt", back_populates="user", cascade="all, delete-orphan")
    claims = relationship("Claim", back_populates="user", cascade="all, delete-orphan")
    history_actions = relationship("ClaimHistory", back_populates="performer")

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'employee')", name="ck_users_role"),
    )


class Receipt(Base):
    __tablename__ = "receipts"

    id = Column(Integer, primary_key=True, index=True)
    receipt_uid = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), unique=True, nullable=False)
    file_hash = Column(String(64), index=True, nullable=False)
    mime_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    ocr_text = Column(Text, nullable=True)
    ocr_confidence = Column(Numeric(5, 4), nullable=True)
    processing_status = Column(
        String(40),
        nullable=False,
        default=ReceiptProcessingStatus.UPLOADED.value,
        index=True,
    )
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="receipts")
    claim = relationship("Claim", back_populates="receipt", uselist=False)
    extraction_logs = relationship(
        "AIExtractionLog",
        back_populates="receipt",
        cascade="all, delete-orphan",
        order_by="AIExtractionLog.created_at.desc()",
    )


class Claim(Base):
    __tablename__ = "claims"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id", ondelete="SET NULL"), nullable=True, unique=True, index=True)
    merchant_name = Column(String(255), nullable=True, index=True)
    receipt_number = Column(String(120), nullable=True, index=True)
    receipt_date = Column(Date, nullable=True, index=True)
    total_amount = Column(Numeric(12, 2), nullable=True)
    currency = Column(String(10), nullable=False, default="INR")
    tax_amount = Column(Numeric(12, 2), nullable=True)
    expense_purpose = Column(String(500), nullable=True)
    expense_category = Column(String(100), nullable=False, default="Other", index=True)
    payment_method = Column(String(80), nullable=True)
    line_items_json = Column(Text, nullable=True)
    confidence_json = Column(Text, nullable=True)
    purpose_inferred = Column(Boolean, nullable=False, default=False)
    is_demo_extraction = Column(Boolean, nullable=False, default=False)
    claim_status = Column(
        String(40),
        nullable=False,
        default=ClaimStatus.DRAFT.value,
        index=True,
    )
    verification_status = Column(
        String(40),
        nullable=False,
        default=VerificationStatus.NEEDS_VERIFICATION.value,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    user = relationship("User", back_populates="claims")
    receipt = relationship("Receipt", back_populates="claim")
    verification_issues = relationship(
        "VerificationIssue",
        back_populates="claim",
        cascade="all, delete-orphan",
        order_by="VerificationIssue.created_at.desc()",
    )
    history = relationship(
        "ClaimHistory",
        back_populates="claim",
        cascade="all, delete-orphan",
        order_by="ClaimHistory.created_at.desc()",
    )
    duplicate_checks = relationship(
        "DuplicateCheck",
        foreign_keys="DuplicateCheck.claim_id",
        back_populates="claim",
        cascade="all, delete-orphan",
    )
    policy_analyses = relationship(
        "PolicyAnalysis",
        back_populates="claim",
        cascade="all, delete-orphan",
        order_by="PolicyAnalysis.analysis_date.desc()",
    )

    __table_args__ = (
        Index("ix_claims_user_status", "user_id", "claim_status"),
        Index("ix_claims_merchant_date_amount", "merchant_name", "receipt_date", "total_amount"),
    )


class VerificationIssue(Base):
    __tablename__ = "verification_issues"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    field_name = Column(String(80), nullable=False)
    issue_description = Column(Text, nullable=False)
    severity = Column(String(20), nullable=False, default=IssueSeverity.MEDIUM.value)
    resolved = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="verification_issues")


class ClaimHistory(Base):
    __tablename__ = "claim_history"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    action = Column(String(80), nullable=False)
    comments = Column(Text, nullable=True)
    performed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="history")
    performer = relationship("User", back_populates="history_actions")


class DuplicateCheck(Base):
    __tablename__ = "duplicate_checks"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    possible_duplicate_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    similarity_score = Column(Numeric(5, 4), nullable=False)
    match_reason = Column(String(120), nullable=True)
    review_status = Column(
        String(30),
        nullable=False,
        default=DuplicateReviewStatus.PENDING.value,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", foreign_keys=[claim_id], back_populates="duplicate_checks")
    possible_duplicate = relationship("Claim", foreign_keys=[possible_duplicate_id])


class AIExtractionLog(Base):
    __tablename__ = "ai_extraction_logs"

    id = Column(Integer, primary_key=True, index=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id", ondelete="CASCADE"), nullable=False, index=True)
    model_name = Column(String(120), nullable=False)
    extraction_result = Column(Text, nullable=False)
    extraction_status = Column(String(40), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    receipt = relationship("Receipt", back_populates="extraction_logs")


class EmailNotification(Base):
    __tablename__ = "email_notifications"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    recipient_email = Column(String(255), nullable=False)
    notification_type = Column(String(60), nullable=False, index=True)
    event_key = Column(String(180), unique=True, nullable=False, index=True)
    subject = Column(String(255), nullable=False)
    delivery_status = Column(String(30), nullable=False, default="pending", index=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=True)


class CompanyPolicy(Base):
    __tablename__ = "company_policies"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), unique=True, nullable=False)
    file_path = Column(String(500), nullable=False)
    file_format = Column(String(20), nullable=False)
    file_size = Column(Integer, nullable=False)
    file_hash = Column(String(64), index=True, nullable=False)
    company_name = Column(String(120), nullable=True, index=True, default="General Organization")
    policy_title = Column(String(255), nullable=True)
    policy_category = Column(String(120), nullable=True, index=True)
    extraction_method = Column(String(60), nullable=True)
    scope_note = Column(Text, nullable=True)
    page_count = Column(Integer, nullable=False, default=1)
    chunk_count = Column(Integer, nullable=False, default=0)
    upload_date = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    processing_status = Column(String(40), nullable=False, default="processing", index=True)
    error_message = Column(Text, nullable=True)
    uploaded_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class PolicyAnalysis(Base):
    __tablename__ = "policy_analysis"

    id = Column(Integer, primary_key=True, index=True)
    claim_id = Column(Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True)
    analyzed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    target_company = Column(String(120), nullable=True)
    recommendation = Column(String(80), nullable=False)
    compliance_status = Column(String(80), nullable=False)
    applicable_policy = Column(String(255), nullable=True)
    allowed_limit = Column(Numeric(12, 2), nullable=True)
    actual_claimed_amount = Column(Numeric(12, 2), nullable=True)
    ocr_extracted_amount = Column(Numeric(12, 2), nullable=True)
    excess_amount = Column(Numeric(12, 2), nullable=True)
    currency = Column(String(10), nullable=False, default="INR")
    special_approval_required = Column(Boolean, nullable=False, default=False)
    policy_conflict_detected = Column(Boolean, nullable=False, default=False)
    explanation = Column(Text, nullable=False)
    policy_references = Column(Text, nullable=False, default="[]")
    violations = Column(Text, nullable=False, default="[]")
    missing_information = Column(Text, nullable=False, default="[]")
    python_checks_json = Column(Text, nullable=True)
    model_name = Column(String(120), nullable=True)
    analysis_date = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    claim = relationship("Claim", back_populates="policy_analyses")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    used = Column(Boolean, nullable=False, default=False, index=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
