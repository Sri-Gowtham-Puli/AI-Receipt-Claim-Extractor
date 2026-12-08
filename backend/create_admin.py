"""
Backend-only CLI utility to securely create or promote an Administrator account.

Usage:
    python create_admin.py --name "Admin User" --email "admin@company.com" --password "StrongPassword@123"
"""
import argparse
import getpass

from app.database.session import SessionLocal, init_db
from app.models.models import User
from app.utils.constants import UserRole
from app.utils.security import hash_password


def create_or_promote_admin(name: str, email: str, password: str, department: str = "Administration") -> None:
    init_db()
    db = SessionLocal()
    try:
        email_norm = email.strip().lower()
        existing = db.query(User).filter(User.email == email_norm).first()
        if existing:
            existing.role = UserRole.ADMIN.value
            if password:
                existing.password_hash = hash_password(password)
            if name:
                existing.name = name.strip()
            db.commit()
            print(f"Updated existing user '{email_norm}' with admin role.")
        else:
            admin = User(
                name=name.strip(),
                email=email_norm,
                password_hash=hash_password(password),
                role=UserRole.ADMIN.value,
                department=department,
            )
            db.add(admin)
            db.commit()
            print(f"Created new admin account: {email_norm}")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Securely create or promote an Admin user (backend only).")
    parser.add_argument("--name", required=True, help="Full name of the administrator")
    parser.add_argument("--email", required=True, help="Administrator email address")
    parser.add_argument("--password", default=None, help="Administrator password (prompted if omitted)")
    parser.add_argument("--department", default="Administration", help="Department name")
    args = parser.parse_args()

    pwd = args.password or getpass.getpass("Admin password: ")
    if len(pwd) < 6:
        raise SystemExit("Error: password must be at least 6 characters.")
    create_or_promote_admin(args.name, args.email, pwd, args.department)
