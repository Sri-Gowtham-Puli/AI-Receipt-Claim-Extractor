import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.api import admin, auth, claims, policies, receipts, reports, verification
from app.chatbot import chatbot_router
from app.config import get_settings
from app.database.session import SessionLocal, init_db
from app.models.models import User
from app.utils.constants import UserRole
from app.utils.security import hash_password, limiter, verify_password

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _resolve_configured_admin_hash(settings) -> str | None:
    env_hash = (settings.ADMIN_PASSWORD_HASH or "").strip()
    if env_hash.startswith("$2"):
        return env_hash
    env_pw = settings.ADMIN_PASSWORD or ""
    if env_pw:
        return hash_password(env_pw)
    return None


def _seed_default_accounts() -> None:
    """Sync the single configured Admin account from env settings and seed demo employee on fresh DB."""
    settings = get_settings()
    admin_email = settings.normalized_admin_email
    configured_admin_hash = _resolve_configured_admin_hash(settings)

    db = SessionLocal()
    try:
        for old_email, new_email in [
            ("admin@claimflow.local", admin_email),
            ("employee@claimflow.local", "employee@claimflow.com"),
        ]:
            legacy = db.query(User).filter(User.email == old_email).first()
            if legacy and not db.query(User).filter(User.email == new_email).first():
                legacy.email = new_email
        db.commit()

        admin_user = db.query(User).filter(User.email == admin_email).first()
        if admin_user:
            admin_user.role = UserRole.ADMIN.value
            if configured_admin_hash:
                if (settings.ADMIN_PASSWORD_HASH or "").strip().startswith("$2"):
                    if admin_user.password_hash != configured_admin_hash:
                        admin_user.password_hash = configured_admin_hash
                elif settings.ADMIN_PASSWORD and not verify_password(
                    settings.ADMIN_PASSWORD, admin_user.password_hash
                ):
                    admin_user.password_hash = configured_admin_hash
        elif configured_admin_hash:
            admin_user = User(
                name="System Admin",
                email=admin_email,
                password_hash=configured_admin_hash,
                role=UserRole.ADMIN.value,
                department="Finance & Operations",
            )
            db.add(admin_user)

        has_non_admin = db.query(User).filter(User.email != admin_email).count() > 0
        if not has_non_admin and not db.query(User).filter(User.email == "employee@claimflow.com").first():
            employee_user = User(
                name="Alex Rivera",
                email="employee@claimflow.com",
                password_hash=hash_password("Employee@123"),
                role=UserRole.EMPLOYEE.value,
                department="Engineering",
            )
            db.add(employee_user)
            logger.info("Seeded default demo employee account.")

        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    init_db()
    _seed_default_accounts()
    yield


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please wait a moment and try again."},
        )

    @app.get("/api/health", tags=["Health"])
    def health_check():
        return {
            "status": "ok",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "groq_configured": bool(settings.GROQ_API_KEY and settings.GROQ_API_KEY.strip()),
            "groq_model": settings.GROQ_MODEL,
            "vector_backend": settings.VECTOR_BACKEND,
        }

    app.include_router(auth.router)
    app.include_router(receipts.router)
    app.include_router(claims.router)
    app.include_router(verification.router)
    app.include_router(admin.router)
    app.include_router(policies.router)
    app.include_router(reports.router)
    app.include_router(chatbot_router.router)

    return app


app = create_app()
