from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    APP_NAME: str = "Receipt and Claim Extractor"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"

    # Security & JWT
    SECRET_KEY: str = "dev-insecure-secret-key-change-in-production-min-32-bytes"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    PASSWORD_RESET_EXPIRE_MINUTES: int = 20

    # Fixed Administrator Authentication (configured via backend environment variables)
    ADMIN_ACCOUNT_EMAIL: str = "admin@claimflow.com"
    ADMIN_PASSWORD_HASH: str = ""
    ADMIN_PASSWORD: str = ""

    # Database
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'receipts.db').as_posix()}"

    # Groq Cloud API
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    ENABLE_DEMO_AI_FALLBACK: bool = True

    # URLs & CORS
    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_URL: str = "http://localhost:8000"
    CORS_ORIGINS: str = ""

    # Embeddings & Vector DB
    EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    CHROMA_PERSIST_DIR: str = str(BASE_DIR / "chroma_db")
    FAISS_PERSIST_DIR: str = str(BASE_DIR / "faiss_index")
    VECTOR_BACKEND: str = "chromadb"  # chromadb | faiss

    # File Storage
    UPLOAD_DIR: str = str(BASE_DIR / "uploads")
    POLICY_UPLOAD_DIR: str = str(BASE_DIR / "uploads" / "policies")
    REPORTS_DIR: str = str(BASE_DIR / "generated_reports")
    MAX_UPLOAD_SIZE_MB: int = 10

    # Rate limiting
    RATE_LIMIT_DEFAULT: str = "120/minute"
    RATE_LIMIT_AI: str = "30/minute"

    # Gmail SMTP Email Notifications
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_EMAIL: str = ""
    SMTP_PASSWORD: str = ""
    ADMIN_EMAIL: str = ""
    SMTP_USE_TLS: bool = True
    SMTP_TIMEOUT_SECONDS: int = 15

    @property
    def allowed_origins(self) -> List[str]:
        origins = {"http://localhost:5173", "http://127.0.0.1:5173"}
        if self.FRONTEND_URL:
            for item in self.FRONTEND_URL.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.add(cleaned)
        if self.CORS_ORIGINS:
            for item in self.CORS_ORIGINS.split(","):
                cleaned = item.strip().rstrip("/")
                if cleaned:
                    origins.add(cleaned)
        return sorted(origins)

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    @property
    def normalized_admin_email(self) -> str:
        return (self.ADMIN_ACCOUNT_EMAIL or "admin@claimflow.com").strip().lower()

    def ensure_directories(self) -> None:
        Path(self.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        Path(self.POLICY_UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        Path(self.REPORTS_DIR).mkdir(parents=True, exist_ok=True)
        Path(self.CHROMA_PERSIST_DIR).mkdir(parents=True, exist_ok=True)
        Path(self.FAISS_PERSIST_DIR).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
