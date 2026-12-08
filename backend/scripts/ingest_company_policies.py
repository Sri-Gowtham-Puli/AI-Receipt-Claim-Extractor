import hashlib
import shutil
import sys
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.database.session import SessionLocal, init_db
from app.models.models import CompanyPolicy, User
from app.rag.vector_store import delete_policy_chunks, index_policy_document
from app.utils.constants import PolicyProcessingStatus, UserRole

POLICY_FILENAMES = [
    "Amazon_Policy.pdf",
    "Infosys_Expense_Claims_Policy.pdf",
    "Google_Financial_Integrity_and_Responsibility.pdf",
    "Microsoft_Travel_Policy.pdf",
    "wipro_limited_remuneration.pdf",
]


def main() -> None:
    settings = get_settings()
    settings.ensure_directories()
    init_db()

    policies_source_dir = BACKEND_DIR / "samples" / "policies"
    policy_store_dir = Path(settings.POLICY_UPLOAD_DIR)
    policy_store_dir.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.role == UserRole.ADMIN.value).first()
        admin_id = admin.id if admin else None

        # Backfill metadata on any existing policies missing company classification
        for existing in db.query(CompanyPolicy).all():
            if not existing.company_name or not existing.policy_category:
                fp = Path(existing.file_path)
                if fp.exists():
                    delete_policy_chunks(existing.id)
                    meta = index_policy_document(
                        policy_id=existing.id,
                        filename=existing.filename,
                        file_path=fp,
                        file_format=existing.file_format,
                    )
                    existing.page_count = int(meta["page_count"])
                    existing.chunk_count = int(meta["chunk_count"])
                    existing.company_name = meta.get("company_name")
                    existing.policy_title = meta.get("policy_title")
                    existing.policy_category = meta.get("policy_category")
                    existing.extraction_method = meta.get("extraction_method")
                    existing.scope_note = meta.get("scope_note")
                    existing.processing_status = PolicyProcessingStatus.INDEXED.value
                    db.commit()
                    print(f"[BACKFILLED] #{existing.id} {existing.filename} -> {existing.company_name} ({existing.chunk_count} chunks)")

        for fname in POLICY_FILENAMES:
            src_path = policies_source_dir / fname
            if not src_path.exists():
                raise FileNotFoundError(f"Missing policy PDF: {src_path}")

            content = src_path.read_bytes()
            file_hash = hashlib.sha256(content).hexdigest()

            duplicate = db.query(CompanyPolicy).filter(CompanyPolicy.file_hash == file_hash).first()
            if duplicate:
                print(
                    f"[SKIPPED DUPLICATE] {fname} (already indexed as #{duplicate.id} "
                    f"for {duplicate.company_name}, {duplicate.page_count} pages, {duplicate.chunk_count} chunks)"
                )
                continue

            stored_name = f"{uuid.uuid4().hex}.pdf"
            dest_path = policy_store_dir / stored_name
            shutil.copy2(src_path, dest_path)

            row = CompanyPolicy(
                filename=fname,
                stored_filename=stored_name,
                file_path=str(dest_path),
                file_format="pdf",
                file_size=len(content),
                file_hash=file_hash,
                page_count=1,
                chunk_count=0,
                processing_status=PolicyProcessingStatus.PROCESSING.value,
                uploaded_by=admin_id,
            )
            db.add(row)
            db.flush()

            meta = index_policy_document(
                policy_id=row.id,
                filename=row.filename,
                file_path=dest_path,
                file_format="pdf",
            )
            row.page_count = int(meta["page_count"])
            row.chunk_count = int(meta["chunk_count"])
            row.company_name = meta.get("company_name")
            row.policy_title = meta.get("policy_title")
            row.policy_category = meta.get("policy_category")
            row.extraction_method = meta.get("extraction_method")
            row.scope_note = meta.get("scope_note")
            row.processing_status = PolicyProcessingStatus.INDEXED.value
            db.commit()
            db.refresh(row)

            print(
                f"[INDEXED] #{row.id} {row.filename} | Company={row.company_name} | "
                f"Category={row.policy_category} | Method={row.extraction_method} | "
                f"Pages={row.page_count} | Chunks={row.chunk_count}"
            )
    finally:
        db.close()


if __name__ == "__main__":
    main()
