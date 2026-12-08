import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database.session import get_db
from app.models.models import PasswordResetToken, User
from app.schemas.schemas import (
    ForgotPasswordRequest,
    ResetPasswordRequest,
    TokenResponse,
    UpdatePasswordRequest,
    UserLogin,
    UserOut,
    UserRegister,
    UserUpdate,
)
from app.services.email_service import send_password_reset_email
from app.utils.constants import UserRole
from app.utils.security import (
    create_access_token,
    get_current_user,
    hash_password,
    limiter,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
def register(request: Request, payload: UserRegister, db: Session = Depends(get_db)):
    settings = get_settings()
    email_norm = payload.email.strip().lower()
    if email_norm == settings.normalized_admin_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This email is reserved for the Administrator account and cannot be registered as an employee.",
        )

    existing = db.query(User).filter(User.email == email_norm).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    # Public registration always creates an Employee account to prevent privilege escalation.
    user = User(
        name=payload.name.strip(),
        email=email_norm,
        password_hash=hash_password(payload.password),
        role=UserRole.EMPLOYEE.value,
        department=payload.department.strip() if payload.department else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


def _verify_configured_admin_password(password: str, settings) -> bool:
    env_hash = (settings.ADMIN_PASSWORD_HASH or "").strip()
    if env_hash.startswith("$2"):
        return verify_password(password, env_hash)
    env_pw = settings.ADMIN_PASSWORD or ""
    if env_pw:
        return secrets.compare_digest(password.encode("utf-8"), env_pw.encode("utf-8"))
    return False


def _authenticate_admin(db: Session, password: str) -> TokenResponse:
    settings = get_settings()
    admin_email = settings.normalized_admin_email
    if not _verify_configured_admin_password(password, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized Access! Invalid Admin Credentials.",
        )

    admin_user = db.query(User).filter(User.email == admin_email).first()
    if not admin_user or admin_user.role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized Access! Invalid Admin Credentials.",
        )

    token = create_access_token(
        user_id=admin_user.id,
        email=admin_user.email,
        role=UserRole.ADMIN.value,
    )
    return TokenResponse(access_token=token, user=UserOut.model_validate(admin_user))


def _authenticate_employee(db: Session, email_norm: str, password: str) -> TokenResponse:
    user = db.query(User).filter(User.email == email_norm).first()
    if (
        not user
        or user.role != UserRole.EMPLOYEE.value
        or not verify_password(password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenResponse)
@limiter.limit("30/minute")
def login(request: Request, payload: UserLogin, db: Session = Depends(get_db)):
    settings = get_settings()
    email_norm = payload.email.strip().lower()
    if email_norm == settings.normalized_admin_email:
        return _authenticate_admin(db, payload.password)
    return _authenticate_employee(db, email_norm, payload.password)


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return UserOut.model_validate(current_user)


@router.put("/me", response_model=UserOut)
def update_me(
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.department is not None:
        current_user.department = payload.department.strip() or None

    if payload.new_password:
        if current_user.role != UserRole.EMPLOYEE.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrator password cannot be modified through account settings.",
            )
        if not payload.current_password or not verify_password(
            payload.current_password, current_user.password_hash
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        current_user.password_hash = hash_password(payload.new_password)

    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)


def _hash_reset_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _normalize_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _get_valid_reset_token_row(db: Session, raw_token: str) -> Optional[PasswordResetToken]:
    token_hash = _hash_reset_token(raw_token)
    row = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == token_hash).first()
    if not row or row.used:
        return None
    if _normalize_utc(row.expires_at) <= datetime.now(timezone.utc):
        return None
    return row


@router.post("/forgot-password")
@limiter.limit("5/minute")
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    generic_message = (
        "If an account exists for this email address, a password reset link has been sent."
    )
    settings = get_settings()
    email_norm = payload.email.strip().lower()
    if email_norm == settings.normalized_admin_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset requests are not permitted for the Administrator account.",
        )

    user = db.query(User).filter(User.email == email_norm).first()
    if not user:
        return {"detail": generic_message}

    if user.role != UserRole.EMPLOYEE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset requests are not permitted for the Administrator account.",
        )
    now = datetime.now(timezone.utc)
    expiry_minutes = max(15, min(30, int(settings.PASSWORD_RESET_EXPIRE_MINUTES or 20)))

    # Invalidate any previously issued unused tokens for this user
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used == False,  # noqa: E712
    ).update({"used": True, "used_at": now}, synchronize_session=False)

    raw_token = secrets.token_urlsafe(32)
    token_row = PasswordResetToken(
        user_id=user.id,
        token_hash=_hash_reset_token(raw_token),
        expires_at=now + timedelta(minutes=expiry_minutes),
        used=False,
    )
    db.add(token_row)
    db.commit()

    frontend_base = (
        settings.FRONTEND_URL.split(",")[0].strip().rstrip("/")
        if settings.FRONTEND_URL
        else "http://localhost:5173"
    )
    reset_link = f"{frontend_base}/reset-password?token={raw_token}"
    background_tasks.add_task(
        send_password_reset_email,
        recipient_email=user.email,
        user_name=user.name,
        reset_link=reset_link,
        expiry_minutes=expiry_minutes,
    )
    return {"detail": generic_message}


@router.get("/reset-password/validate")
@limiter.limit("20/minute")
def validate_reset_token(
    request: Request,
    token: str = Query(..., min_length=16, max_length=256),
    db: Session = Depends(get_db),
):
    row = _get_valid_reset_token_row(db, token.strip())
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already used password reset link.",
        )
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or user.role != UserRole.EMPLOYEE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset requests are not permitted for the Administrator account.",
        )
    return {"valid": True, "detail": "Reset link is valid."}


@router.post("/reset-password")
@limiter.limit("10/minute")
def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    row = _get_valid_reset_token_row(db, payload.token.strip())
    if not row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already used password reset link.",
        )

    user = db.query(User).filter(User.id == row.user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Associated account was not found.",
        )
    if user.role != UserRole.EMPLOYEE.value or user.email == get_settings().normalized_admin_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password reset requests are not permitted for the Administrator account.",
        )

    user.password_hash = hash_password(payload.new_password)
    row.used = True
    row.used_at = now
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used == False,  # noqa: E712
    ).update({"used": True, "used_at": now}, synchronize_session=False)

    db.commit()
    return {
        "detail": "Your password has been reset successfully. You can now sign in with your new password."
    }


@router.post("/update-password")
@limiter.limit("10/minute")
def update_password(
    request: Request,
    payload: UpdatePasswordRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    email_norm = payload.email.strip().lower()
    if email_norm == settings.normalized_admin_email:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password updates are restricted to Employee accounts only.",
        )

    user = db.query(User).filter(User.email == email_norm).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No account found with this email address.",
        )

    if user.role != UserRole.EMPLOYEE.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password updates are restricted to Employee accounts only.",
        )

    if payload.new_password != payload.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password and re-entered password do not match.",
        )

    now = datetime.now(timezone.utc)
    user.password_hash = hash_password(payload.new_password)
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used == False,  # noqa: E712
    ).update({"used": True, "used_at": now}, synchronize_session=False)

    db.commit()
    return {"detail": "Password updated successfully!"}
