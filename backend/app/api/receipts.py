import hashlib
import json
import uuid
from datetime import date
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.ai.groq_extractor import extract_receipt_info_with_ai
from app.config import get_settings
from app.database.session import get_db
from app.models.models import AIExtractionLog, Claim, Receipt, User
from app.schemas.schemas import ExtractionResponse, ReceiptDetailOut, ReceiptOut
from app.services.claim_service import record_claim_history, serialize_claim_detail, serialize_receipt
from app.services.duplicate_service import run_duplicate_detection
from app.services.email_service import notify_suspicious_claim
from app.services.ocr_service import extract_text_from_file
from app.services.validation_service import detect_claim_issues
from app.services.vector_service import index_claim_embedding, query_similar_claims
from app.utils.constants import (
    ALLOWED_MIME_TYPES,
    ALLOWED_UPLOAD_EXTENSIONS,
    ClaimStatus,
    DuplicateReviewStatus,
    ReceiptProcessingStatus,
    UserRole,
)
from app.utils.security import get_current_user, limiter

router = APIRouter(prefix="/api/receipts", tags=["Receipts & Extraction"])


def _validate_magic_bytes(content: bytes, ext: str) -> bool:
    if ext in {".jpg", ".jpeg"}:
        return content.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return content.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".pdf":
        return content.lstrip().startswith(b"%PDF-")
    return False


def _get_authorized_receipt(db: Session, receipt_id: int, user: User) -> Receipt:
    receipt = db.query(Receipt).filter(Receipt.id == receipt_id).first()
    if not receipt:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found.")
    if user.role != UserRole.ADMIN.value and receipt.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied for this receipt.")
    return receipt


@router.post("/upload", response_model=List[ReceiptOut], status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def upload_receipts(
    request: Request,
    files: List[UploadFile] = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No files provided.")

    settings = get_settings()
    settings.ensure_directories()
    upload_dir = Path(settings.UPLOAD_DIR)
    saved_receipts: List[Receipt] = []

    for upload in files:
        orig_name = Path(upload.filename or "receipt").name
        ext = Path(orig_name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format '{ext}' for '{orig_name}'. Allowed: JPG, JPEG, PNG, PDF.",
            )

        content = await upload.read()
        if not content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded file '{orig_name}' is empty.",
            )
        if len(content) > settings.max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{orig_name}' exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB size limit.",
            )
        if not _validate_magic_bytes(content, ext):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{orig_name}' does not match a valid {ext} file signature.",
            )

        mime_type = upload.content_type or (
            "application/pdf" if ext == ".pdf" else "image/png" if ext == ".png" else "image/jpeg"
        )
        if mime_type not in ALLOWED_MIME_TYPES:
            mime_type = "application/pdf" if ext == ".pdf" else "image/png" if ext == ".png" else "image/jpeg"

        file_hash = hashlib.sha256(content).hexdigest()
        stored_filename = f"{uuid.uuid4().hex}{ext}"
        receipt_uid = f"REC-{uuid.uuid4().hex[:10].upper()}"
        dest_path = upload_dir / stored_filename
        dest_path.write_bytes(content)

        receipt = Receipt(
            receipt_uid=receipt_uid,
            user_id=current_user.id,
            original_filename=orig_name[:255],
            stored_filename=stored_filename,
            file_hash=file_hash,
            mime_type=mime_type,
            file_size=len(content),
            processing_status=ReceiptProcessingStatus.UPLOADED.value,
        )
        db.add(receipt)
        saved_receipts.append(receipt)

    db.commit()
    for r in saved_receipts:
        db.refresh(r)

    return [serialize_receipt(r) for r in saved_receipts]


@router.get("", response_model=List[ReceiptOut])
def list_receipts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Receipt)
    if current_user.role != UserRole.ADMIN.value:
        q = q.filter(Receipt.user_id == current_user.id)
    receipts = q.order_by(Receipt.created_at.desc()).all()
    return [serialize_receipt(r) for r in receipts]


@router.get("/{receipt_id}", response_model=ReceiptDetailOut)
def get_receipt(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = _get_authorized_receipt(db, receipt_id, current_user)
    base = serialize_receipt(receipt)
    return ReceiptDetailOut(
        **base.model_dump(),
        extraction_logs=receipt.extraction_logs,
    )


@router.get("/{receipt_id}/file")
def download_receipt_file(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = _get_authorized_receipt(db, receipt_id, current_user)
    settings = get_settings()
    file_path = Path(settings.UPLOAD_DIR) / receipt.stored_filename
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt file not found on disk.")
    return FileResponse(
        path=str(file_path),
        media_type=receipt.mime_type,
        filename=receipt.original_filename,
    )


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_receipt(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = _get_authorized_receipt(db, receipt_id, current_user)
    settings = get_settings()
    file_path = Path(settings.UPLOAD_DIR) / receipt.stored_filename
    if file_path.exists():
        file_path.unlink(missing_ok=True)
    db.delete(receipt)
    db.commit()
    return None


@router.post("/{receipt_id}/extract", response_model=ExtractionResponse)
@limiter.limit("20/minute")
def extract_receipt(
    request: Request,
    receipt_id: int,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = _get_authorized_receipt(db, receipt_id, current_user)
    settings = get_settings()
    file_path = Path(settings.UPLOAD_DIR) / receipt.stored_filename

    receipt.processing_status = ReceiptProcessingStatus.PROCESSING.value
    receipt.error_message = None
    db.commit()

    # Step 1: OCR Text Extraction
    try:
        ocr_res = extract_text_from_file(file_path, receipt.mime_type)
        receipt.ocr_text = ocr_res.text
        receipt.ocr_confidence = ocr_res.confidence
        receipt.processing_status = ReceiptProcessingStatus.OCR_COMPLETED.value
        db.commit()
    except Exception as exc:
        receipt.processing_status = ReceiptProcessingStatus.FAILED.value
        receipt.error_message = str(exc)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"OCR extraction failed: {exc}",
        )

    # Step 2: AI Information Extraction via Groq
    try:
        ai_outcome = extract_receipt_info_with_ai(
            ocr_res.text,
            ocr_confidence=ocr_res.confidence,
            ocr_quality_warnings=ocr_res.quality_warnings,
        )
    except Exception as exc:
        receipt.processing_status = ReceiptProcessingStatus.FAILED.value
        receipt.error_message = str(exc)
        db.add(
            AIExtractionLog(
                receipt_id=receipt.id,
                model_name=settings.GROQ_MODEL,
                extraction_result=json.dumps({"error": str(exc)}),
                extraction_status="failed",
            )
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )

    db.add(
        AIExtractionLog(
            receipt_id=receipt.id,
            model_name=ai_outcome.model_name,
            extraction_result=ai_outcome.raw_response,
            extraction_status=ai_outcome.status,
        )
    )

    payload = ai_outcome.payload

    # Parse receipt_date safely
    parsed_date: Optional[date] = None
    raw_date_str = payload.receipt_date
    if raw_date_str:
        try:
            parsed_date = date.fromisoformat(raw_date_str)
        except ValueError:
            parsed_date = None

    # Create or update associated Claim
    claim = receipt.claim
    if claim is None:
        claim = Claim(
            user_id=receipt.user_id,
            receipt_id=receipt.id,
            claim_status=ClaimStatus.DRAFT.value,
        )
        db.add(claim)
        db.flush()

    claim.merchant_name = payload.merchant_name
    claim.receipt_number = payload.receipt_number
    claim.receipt_date = parsed_date
    claim.total_amount = payload.total_amount
    claim.currency = payload.currency or "INR"
    claim.tax_amount = payload.tax_amount
    claim.expense_purpose = payload.expense_purpose
    claim.expense_category = payload.expense_category
    claim.payment_method = payload.payment_method
    claim.line_items_json = json.dumps([item.model_dump(mode="json") for item in payload.items])
    claim.confidence_json = json.dumps(payload.confidence)
    claim.purpose_inferred = payload.purpose_inferred
    claim.is_demo_extraction = ai_outcome.is_demo_mode

    # Step 3: Missing & Invalid Information Detection
    detect_claim_issues(
        db,
        claim,
        receipt=receipt,
        raw_date_str=raw_date_str,
        uncertain_fields=payload.uncertain_fields,
        confidence=payload.confidence,
        ocr_warnings=ocr_res.quality_warnings,
    )

    # Step 4: Semantic indexing + Duplicate Detection
    index_claim_embedding(claim)
    semantic_hits = query_similar_claims(
        f"{claim.merchant_name or ''} {claim.expense_purpose or ''} {claim.total_amount or ''} {receipt.ocr_text[:400]}",
        top_k=5,
    )
    run_duplicate_detection(db, claim, semantic_candidates=semantic_hits)

    # Re-evaluate verification status after duplicate check
    detect_claim_issues(
        db,
        claim,
        receipt=receipt,
        raw_date_str=raw_date_str,
        uncertain_fields=payload.uncertain_fields,
        confidence=payload.confidence,
        ocr_warnings=ocr_res.quality_warnings,
    )

    record_claim_history(
        db,
        claim_id=claim.id,
        action="AI Extraction Completed",
        performed_by=current_user.id,
        comments=(
            f"Extracted via {ai_outcome.model_name}. "
            f"Verification status: {claim.verification_status}."
        ),
    )

    receipt.processing_status = ReceiptProcessingStatus.EXTRACTED.value
    db.commit()
    db.refresh(receipt)
    db.refresh(claim)

    pending_dups = [
        dc for dc in claim.duplicate_checks
        if dc.review_status == DuplicateReviewStatus.PENDING.value
    ]
    if pending_dups:
        owner = claim.user
        reasons = "; ".join(
            f"Matches Claim #{dc.possible_duplicate_id} ({dc.match_reason or 'duplicate check'})"
            for dc in pending_dups[:3]
        )
        background_tasks.add_task(
            notify_suspicious_claim,
            claim_id=claim.id,
            employee_name=owner.name if owner else "Employee",
            claimed_amount=claim.total_amount,
            currency=claim.currency,
            flag_reason=reasons,
        )

    return ExtractionResponse(
        receipt=serialize_receipt(receipt),
        claim=serialize_claim_detail(claim),
        extracted_data=payload,
        is_demo_mode=ai_outcome.is_demo_mode,
        warning_message=ai_outcome.warning_message,
    )


@router.get("/{receipt_id}/extraction")
def get_receipt_extraction(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    receipt = _get_authorized_receipt(db, receipt_id, current_user)
    return {
        "receipt": serialize_receipt(receipt),
        "claim": serialize_claim_detail(receipt.claim) if receipt.claim else None,
        "logs": [
            {
                "id": log.id,
                "model_name": log.model_name,
                "extraction_status": log.extraction_status,
                "extraction_result": log.extraction_result,
                "created_at": log.created_at,
            }
            for log in receipt.extraction_logs
        ],
    }
