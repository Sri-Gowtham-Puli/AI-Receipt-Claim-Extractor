import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure backend/ is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Configure isolated test environment BEFORE importing app.database.session / app.main
_TEST_TMP_DIR = Path(tempfile.mkdtemp(prefix="rce_pytest_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_TMP_DIR / 'test_receipts.db').as_posix()}"
os.environ["UPLOAD_DIR"] = str(_TEST_TMP_DIR / "uploads")
os.environ["REPORTS_DIR"] = str(_TEST_TMP_DIR / "reports")
os.environ["CHROMA_PERSIST_DIR"] = str(_TEST_TMP_DIR / "chroma_db")
os.environ["FAISS_PERSIST_DIR"] = str(_TEST_TMP_DIR / "faiss_index")
os.environ["SECRET_KEY"] = "pytest-secret-key-for-tests-minimum-32-bytes-long"
os.environ["GROQ_API_KEY"] = ""
os.environ["GROQ_MODEL"] = "llama-3.3-70b-versatile"
os.environ["ENABLE_DEMO_AI_FALLBACK"] = "true"
os.environ["SMTP_EMAIL"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["ADMIN_EMAIL"] = ""
os.environ["ADMIN_ACCOUNT_EMAIL"] = "admin@claimflow.com"
os.environ["ADMIN_PASSWORD_HASH"] = ""
os.environ["ADMIN_PASSWORD"] = "Admin@123"


@pytest.fixture(scope="session")
def client():
    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as tc:
        yield tc
