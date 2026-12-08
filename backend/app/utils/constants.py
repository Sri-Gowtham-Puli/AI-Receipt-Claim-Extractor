from enum import Enum


class UserRole(str, Enum):
    ADMIN = "admin"
    EMPLOYEE = "employee"


class ReceiptProcessingStatus(str, Enum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    OCR_COMPLETED = "ocr_completed"
    EXTRACTED = "extracted"
    FAILED = "failed"


class ClaimStatus(str, Enum):
    DRAFT = "Draft"
    SUBMITTED = "Submitted"
    PENDING_VERIFICATION = "Pending Verification"
    APPROVED = "Approved"
    REJECTED = "Rejected"


class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"


class IssueSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DuplicateReviewStatus(str, Enum):
    PENDING = "pending"
    CONFIRMED_DUPLICATE = "confirmed_duplicate"
    DISMISSED = "dismissed"


EXPENSE_CATEGORIES = [
    "Food and Dining",
    "Transportation",
    "Accommodation",
    "Office Supplies",
    "Medical",
    "Travel",
    "Entertainment",
    "Other",
]

CATEGORY_ALIASES = {
    "food": "Food and Dining",
    "dining": "Food and Dining",
    "food and dining": "Food and Dining",
    "restaurant": "Food and Dining",
    "meals": "Food and Dining",
    "transport": "Transportation",
    "transportation": "Transportation",
    "taxi": "Transportation",
    "cab": "Transportation",
    "fuel": "Transportation",
    "accommodation": "Accommodation",
    "hotel": "Accommodation",
    "lodging": "Accommodation",
    "office supplies": "Office Supplies",
    "office": "Office Supplies",
    "stationery": "Office Supplies",
    "supplies": "Office Supplies",
    "medical": "Medical",
    "healthcare": "Medical",
    "pharmacy": "Medical",
    "travel": "Travel",
    "flight": "Travel",
    "train": "Travel",
    "airfare": "Travel",
    "entertainment": "Entertainment",
    "other": "Other",
}

ALLOWED_UPLOAD_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "application/pdf",
}

ALLOWED_POLICY_EXTENSIONS = {".pdf", ".docx", ".txt"}


class PolicyProcessingStatus(str, Enum):
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class PolicyRecommendation(str, Enum):
    RECOMMENDED_FOR_APPROVAL = "Recommended for Approval"
    RECOMMENDED_FOR_REJECTION = "Recommended for Rejection"
    REQUIRES_CLARIFICATION = "Requires Clarification"
    REQUIRES_SPECIAL_APPROVAL = "Requires Special Approval"
    INSUFFICIENT_POLICY_INFORMATION = "Insufficient Policy Information"
