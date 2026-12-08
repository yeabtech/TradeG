"""Create the one initial Manager after database migrations have been applied."""
import getpass
import sys
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from pydantic import EmailStr, TypeAdapter, ValidationError

from app.database import SessionLocal
from app.models import Role, User
from app.security import password_hasher


def main() -> int:
    db = SessionLocal()
    try:
        if db.scalar(select(User.id).where(User.role == Role.MANAGER)) is not None:
            print("An initial Manager already exists. No account was created.", file=sys.stderr)
            return 1
        email = input("Manager email: ").strip().lower()
        try:
            email = str(TypeAdapter(EmailStr).validate_python(email)).lower()
        except ValidationError:
            print("Enter a valid email address.", file=sys.stderr)
            return 2
        if len(email) > 320:
            print("Enter a valid email address.", file=sys.stderr)
            return 2
        password = getpass.getpass("Manager password (12+ characters): ")
        confirmation = getpass.getpass("Confirm password: ")
        if len(password) < 12 or len(password) > 256:
            print("Password must be between 12 and 256 characters.", file=sys.stderr)
            return 2
        if password != confirmation:
            print("Passwords did not match.", file=sys.stderr)
            return 2
        db.add(User(email=email, password_hash=password_hasher.hash(password), role=Role.MANAGER, created_at=datetime.now(timezone.utc)))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            print("A Manager already exists or the email is already registered.", file=sys.stderr)
            return 1
        print(f"Initial Manager created for {email}.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
