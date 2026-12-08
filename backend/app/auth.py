from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import CSRF_COOKIE, SESSION_COOKIE, get_current_user, require_csrf, require_manager
from app.models import LoginSession, Role, TraderInvitation, User
from app.schemas import InvitationCreateRequest, InvitationResponse, InvitationStatus, LoginRequest, TraderRegistrationRequest, UserResponse
from app.security import DUMMY_PASSWORD_HASH, new_token, password_hasher, token_digest

router = APIRouter(prefix="/auth", tags=["authentication"])


def _cookie_options() -> dict:
    return {"secure": settings.session_cookie_secure, "samesite": "strict", "path": "/"}


@router.get("/csrf")
def csrf_token(request: Request, response: Response, db: Session = Depends(get_db)) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    token = request.cookies.get(CSRF_COOKIE)
    if token is None:
        token = new_token()
        session_token = request.cookies.get(SESSION_COOKIE)
        if session_token:
            auth_session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_digest(session_token)))
            if auth_session is not None:
                auth_session.csrf_hash = token_digest(token)
                db.commit()
        response.set_cookie(CSRF_COOKIE, token, httponly=False, max_age=settings.session_ttl_hours * 3600, **_cookie_options())
    return {"csrf_token": token}


@router.post("/login", response_model=UserResponse)
def login(payload: LoginRequest, request: Request, response: Response, _csrf: None = Depends(require_csrf), db: Session = Depends(get_db)) -> User:
    normalized_email = str(payload.email).strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    password_hash = user.password_hash if user is not None else DUMMY_PASSWORD_HASH
    if not password_hasher.verify(payload.password, password_hash) or user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    csrf_cookie = request.cookies.get(CSRF_COOKIE)
    if csrf_cookie is None:  # require_csrf already checks this; retain an explicit guard here too.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")
    raw_session = new_token()
    now = datetime.now(timezone.utc)
    session = LoginSession(
        user_id=user.id,
        token_hash=token_digest(raw_session),
        csrf_hash=token_digest(csrf_cookie),
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.commit()
    response.set_cookie(SESSION_COOKIE, raw_session, httponly=True, max_age=settings.session_ttl_hours * 3600, **_cookie_options())
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, _csrf: None = Depends(require_csrf), db: Session = Depends(get_db)) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_digest(token)))
        if session is not None:
            db.delete(session)
            db.commit()
    response.delete_cookie(SESSION_COOKIE, **_cookie_options())
    response.delete_cookie(CSRF_COOKIE, **_cookie_options())
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.post("/invitations", response_model=InvitationResponse, status_code=status.HTTP_201_CREATED)
def create_invitation(
    payload: InvitationCreateRequest,
    manager: User = Depends(require_manager),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=min(payload.expires_in_hours, settings.invitation_ttl_hours))
    raw_token = new_token()
    db.add(TraderInvitation(token_hash=token_digest(raw_token), created_by_id=manager.id, created_at=now, expires_at=expires))
    db.commit()
    # This is the only response containing the raw invitation token.
    return InvitationResponse(invitation_token=raw_token, expires_at=expires)


@router.get("/invitations", response_model=list[InvitationStatus])
def list_invitations(manager: User = Depends(require_manager), db: Session = Depends(get_db)) -> list[InvitationStatus]:
    invitations = db.scalars(select(TraderInvitation).where(TraderInvitation.created_by_id == manager.id).order_by(TraderInvitation.created_at.desc())).all()
    now = datetime.now(timezone.utc)
    return [InvitationStatus(id=item.id, expires_at=item.expires_at, consumed=item.consumed_at is not None or _as_utc(item.expires_at) <= now) for item in invitations]


@router.post("/register-trader", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_trader(
    payload: TraderRegistrationRequest,
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> User:
    now = datetime.now(timezone.utc)
    invitation_hash = token_digest(payload.invitation_token)
    invitation = db.scalar(select(TraderInvitation).where(TraderInvitation.token_hash == invitation_hash))
    if invitation is None or invitation.consumed_at is not None or _as_utc(invitation.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invitation is invalid or expired")

    email = str(payload.email).strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Unable to register with these details")

    # Conditional update makes use one-time even if two requests race.
    consumed = db.execute(
        update(TraderInvitation)
        .where(TraderInvitation.id == invitation.id, TraderInvitation.consumed_at.is_(None), TraderInvitation.expires_at > now)
        .values(consumed_at=now)
        .execution_options(synchronize_session=False)
    )
    if consumed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invitation is invalid or expired")

    user = User(email=email, password_hash=password_hasher.hash(payload.password), role=Role.TRADER, created_at=now)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Unable to register with these details") from None
    db.refresh(user)
    return user


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value
