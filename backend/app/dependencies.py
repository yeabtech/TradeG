from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import LoginSession, Role, User
from app.security import token_digest

SESSION_COOKIE = "tradeguardian_session"
CSRF_COOKIE = "tradeguardian_csrf"


def unauthorized() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required", headers={"WWW-Authenticate": "Cookie"})


def get_current_session(request: Request, db: Session = Depends(get_db)) -> LoginSession:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise unauthorized()
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_digest(token)))
    now = datetime.now(timezone.utc)
    if session is None or _aware(session.expires_at) <= now:
        if session is not None:
            db.delete(session)
            db.commit()
        raise unauthorized()
    return session


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def get_current_user(session: LoginSession = Depends(get_current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, session.user_id)
    if user is None:
        raise unauthorized()
    return user


def require_manager(user: User = Depends(get_current_user)) -> User:
    if user.role is not Role.MANAGER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Manager role required")
    return user


def require_trader(user: User = Depends(get_current_user)) -> User:
    if user.role is not Role.TRADER:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Trader role required")
    return user


def require_csrf(request: Request, db: Session = Depends(get_db)) -> None:
    origin = request.headers.get("origin", "").rstrip("/")
    if origin != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("x-csrf-token")
    if not cookie or not header or not secrets_compare(cookie, header):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
    session_token = request.cookies.get(SESSION_COOKIE)
    if session_token:
        auth_session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_digest(session_token)))
        if auth_session is not None and not secrets_compare(auth_session.csrf_hash, token_digest(cookie)):
            raise HTTPException(status_code=403, detail="CSRF validation failed")


def secrets_compare(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left, right)
