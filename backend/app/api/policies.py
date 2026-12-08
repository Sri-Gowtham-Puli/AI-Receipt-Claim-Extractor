import hashlib
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import get_db
from app.models.models import Claim, CompanyPolicy, PolicyAnalysis, User
from app.rag import (
    PolicyAnalysisUnavailableError,
    analyze_claim_against_policies,
    delete_policy_chunks,
    index_policy_document,
    serialize_policy_analysis,
)
from app.rag.document_parser import validate_policy_file
from app.schemas.schemas import CompanyPolicyOut, PolicyAnalysisOut, PolicyAnalysisRequest
from app.utils.constants import ALLOWED_POLICY_EXTENSIONS, PolicyProcessingStatus
from app.utils.security import limiter, require_admin

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Company Policies & RAG Verification"])

POLICY_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain; charset=utf-8",
}


def _save_and_index_policy(
    *,
    db: Session,
    orig_name: str,
    ext: str,
    content: bytes,
    admin_user_id: Optional[int],
    company_name: Optional[str] = None,
    existing_policy: Optional[CompanyPolicy] = None,
) -> CompanyPolicy:
    settings = get_settings()
    settings.ensure_directories()
    policy_dir = Path(settings.POLICY_UPLOAD_DIR)
    policy_dir.mkdir(parents=True, exist_ok=True)

    file_hash = hashlib.sha256(content).hexdigest()
    file_format = ext.lstrip(".")

    if existing_policy is None:
        duplicate = (
            db.query(CompanyPolicy)
            .filter(CompanyPolicy.file_hash == file_hash)
            .first()
        )
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Duplicate policy document: '{duplicate.filename}' with identical content "
                    f"is already indexed for {duplicate.company_name or 'General Organization'}."
                ),
            )

    stored_filename = f"{uuid.uuid4().hex}{ext}"
    dest_path = policy_dir / stored_filename
    dest_path.write_bytes(content)

    if existing_policy is None:
        policy = CompanyPolicy(
            filename=orig_name[:255],
            stored_filename=stored_filename,
            file_path=str(dest_path),
            file_format=file_format,
            file_size=len(content),
            file_hash=file_hash,
            company_name=(company_name or "General Organization")[:120],
            page_count=1,
            chunk_count=0,
            processing_status=PolicyProcessingStatus.PROCESSING.value,
            uploaded_by=admin_user_id,
        )
        db.add(policy)
        db.flush()
    else:
        old_path = Path(existing_policy.file_path)
        delete_policy_chunks(existing_policy.id)
        if old_path.exists():
            old_path.unlink(missing_ok=True)
        policy = existing_policy
        policy.filename = orig_name[:255]
        policy.stored_filename = stored_filename
        policy.file_path = str(dest_path)
        policy.file_format = file_format
        policy.file_size = len(content)
        policy.file_hash = file_hash
        policy.upload_date = datetime.now(timezone.utc)
        policy.processing_status = PolicyProcessingStatus.PROCESSING.value
        policy.error_message = None
        policy.uploaded_by = admin_user_id
        db.flush()

    try:
        index_meta = index_policy_document(
            policy_id=policy.id,
            filename=policy.filename,
            file_path=dest_path,
            file_format=file_format,
            company_name=company_name,
        )
        policy.page_count = int(index_meta["page_count"])
        policy.chunk_count = int(index_meta["chunk_count"])
        policy.company_name = index_meta.get("company_name") or policy.company_name
        policy.policy_title = index_meta.get("policy_title")
        policy.policy_category = index_meta.get("policy_category")
        policy.extraction_method = index_meta.get("extraction_method")
        policy.scope_note = index_meta.get("scope_note")
        policy.processing_status = PolicyProcessingStatus.INDEXED.value
        policy.error_message = None
        db.commit()
        db.refresh(policy)
        return policy
    except ValueError as exc:
        dest_path.unlink(missing_ok=True)
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Policy indexing failed for %s", orig_name)
        policy.processing_status = PolicyProcessingStatus.FAILED.value
        policy.error_message = str(exc)
        db.commit()
        db.refresh(policy)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to index policy document '{orig_name}': {exc}",
        ) from exc


async def _validate_upload_payload(upload: UploadFile) -> tuple[str, str, bytes]:
    settings = get_settings()
    orig_name = Path(upload.filename or "policy").name
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_POLICY_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported policy format '{ext}' for '{orig_name}'. Allowed formats: PDF, DOCX, TXT.",
        )

    content = await upload.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Policy file '{orig_name}' is empty.",
        )
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Policy file '{orig_name}' exceeds the {settings.MAX_UPLOAD_SIZE_MB} MB limit.",
        )

    try:
        validate_policy_file(content, ext, orig_name)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return orig_name, ext, content


@router.post(
    "/api/policies/upload",
    response_model=CompanyPolicyOut,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("30/minute")
async def upload_company_policy(
    request: Request,
    file: UploadFile = File(...),
    company_name: Optional[str] = Form(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    orig_name, ext, content = await _validate_upload_payload(file)
    return _save_and_index_policy(
        db=db,
        orig_name=orig_name,
        ext=ext,
        content=content,
        admin_user_id=admin_user.id,
        company_name=company_name,
    )


@router.get("/api/policies", response_model=List[CompanyPolicyOut])
def list_company_policies(
    company_name: Optional[str] = Query(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(CompanyPolicy)
    if company_name and company_name.strip():
        q = q.filter(func.lower(CompanyPolicy.company_name) == company_name.strip().lower())
    return q.order_by(CompanyPolicy.company_name.asc(), CompanyPolicy.upload_date.desc(), CompanyPolicy.id.desc()).all()


@router.get("/api/policies/{policy_id}/file")
def download_or_view_company_policy(
    policy_id: int,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    policy = db.query(CompanyPolicy).filter(CompanyPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy document not found.")
    file_path = Path(policy.file_path)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored policy file was not found.")
    media_type = POLICY_MEDIA_TYPES.get(policy.file_format.lower(), "application/octet-stream")
    return FileResponse(
        path=str(file_path),
        media_type=media_type,
        headers={"Content-Disposition": f'inline; filename="{policy.filename}"'},
    )


@router.post("/api/policies/{policy_id}/reprocess", response_model=CompanyPolicyOut)
@limiter.limit("20/minute")
def reprocess_company_policy(
    request: Request,
    policy_id: int,
    company_name: Optional[str] = Query(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    policy = db.query(CompanyPolicy).filter(CompanyPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy document not found.")

    file_path = Path(policy.file_path)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored policy file was not found.")

    delete_policy_chunks(policy.id)
    policy.processing_status = PolicyProcessingStatus.PROCESSING.value
    policy.error_message = None
    db.flush()

    try:
        index_meta = index_policy_document(
            policy_id=policy.id,
            filename=policy.filename,
            file_path=file_path,
            file_format=policy.file_format,
            company_name=company_name or policy.company_name,
        )
        policy.page_count = int(index_meta["page_count"])
        policy.chunk_count = int(index_meta["chunk_count"])
        policy.company_name = index_meta.get("company_name") or policy.company_name
        policy.policy_title = index_meta.get("policy_title")
        policy.policy_category = index_meta.get("policy_category")
        policy.extraction_method = index_meta.get("extraction_method")
        policy.scope_note = index_meta.get("scope_note")
        policy.processing_status = PolicyProcessingStatus.INDEXED.value
        policy.error_message = None
        db.commit()
        db.refresh(policy)
        return policy
    except Exception as exc:
        logger.exception("Reprocessing failed for policy %s", policy_id)
        policy.processing_status = PolicyProcessingStatus.FAILED.value
        policy.error_message = str(exc)
        db.commit()
        db.refresh(policy)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to reprocess policy document '{policy.filename}': {exc}",
        ) from exc


@router.post("/api/policies/{policy_id}/replace", response_model=CompanyPolicyOut)
@limiter.limit("30/minute")
async def replace_company_policy(
    request: Request,
    policy_id: int,
    file: UploadFile = File(...),
    company_name: Optional[str] = Form(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    existing = db.query(CompanyPolicy).filter(CompanyPolicy.id == policy_id).first()
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy document not found.")

    orig_name, ext, content = await _validate_upload_payload(file)
    return _save_and_index_policy(
        db=db,
        orig_name=orig_name,
        ext=ext,
        content=content,
        admin_user_id=admin_user.id,
        company_name=company_name,
        existing_policy=existing,
    )


@router.delete("/api/policies/{policy_id}")
def delete_company_policy(
    policy_id: int,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    policy = db.query(CompanyPolicy).filter(CompanyPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Policy document not found.")

    delete_policy_chunks(policy.id)
    file_path = Path(policy.file_path)
    if file_path.exists():
        file_path.unlink(missing_ok=True)

    filename = policy.filename
    db.delete(policy)
    db.commit()
    return {"detail": f"Policy document '{filename}' deleted.", "deleted_id": policy_id}


@router.post("/api/claims/{claim_id}/policy-analysis", response_model=PolicyAnalysisOut)
@limiter.limit("30/minute")
def analyze_claim_policy(
    request: Request,
    claim_id: int,
    company_name: Optional[str] = Query(default=None),
    payload: Optional[PolicyAnalysisRequest] = Body(default=None),
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    chosen_company = (payload.company_name if payload else None) or company_name
    try:
        analysis = analyze_claim_against_policies(
            db=db,
            claim=claim,
            admin_user_id=admin_user.id,
            target_company=chosen_company,
        )
        return serialize_policy_analysis(analysis)
    except PolicyAnalysisUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected RAG policy analysis error for claim %s", claim_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to analyze claim against company policies: {exc}",
        ) from exc


@router.get("/api/claims/{claim_id}/policy-analysis", response_model=Optional[PolicyAnalysisOut])
def get_claim_policy_analysis(
    claim_id: int,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Claim not found.")

    latest = (
        db.query(PolicyAnalysis)
        .filter(PolicyAnalysis.claim_id == claim_id)
        .order_by(PolicyAnalysis.analysis_date.desc(), PolicyAnalysis.id.desc())
        .first()
    )
    if not latest:
        return None
    return serialize_policy_analysis(latest)
