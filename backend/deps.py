"""FastAPI dependencies for cookie sessions, CSRF checks and role enforcement."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from backend.activity.service import log_auth_event
from backend.core.config import get_settings
from backend.core.security import hash_token
from backend.db import get_db
from backend.models import Session as AuthSession, User, utcnow


@dataclass
class AuthContext:
    user: User
    session: AuthSession


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    raw = request.cookies.get(get_settings().cookie_name)
    if not raw:
        raise HTTPException(status_code=401, detail={"code": "not_authenticated", "message": "Sign in to continue."})
    session = db.query(AuthSession).filter(AuthSession.token_hash == hash_token(raw)).first()
    if not session:
        raise HTTPException(status_code=401, detail={"code": "invalid_session", "message": "Session is not valid."})
    now = utcnow()
    if session.revoked_at is not None:
        raise HTTPException(status_code=401, detail={"code": "session_revoked", "message": "Session was ended."})
    if session.expires_at <= now:
        session.revoked_at = now
        log_auth_event(
            db, "session_expired", user_id=session.user_id, session_ref=session.id, method=session.auth_method,
            duration_seconds=max(0, int((now - session.created_at).total_seconds())),
        )
        db.commit()
        raise HTTPException(status_code=401, detail={"code": "session_expired", "message": "Session expired. Sign in again."})
    user = db.get(User, session.user_id)
    if not user:
        raise HTTPException(status_code=401, detail={"code": "no_user", "message": "Account not found."})
    if user.status == "suspended":
        raise HTTPException(status_code=403, detail={"code": "account_suspended", "message": "This account is suspended."})
    if user.status == "pending_deletion":
        raise HTTPException(status_code=403, detail={"code": "account_pending_deletion", "message": "This account is waiting for deletion."})
    session.last_seen_at = now
    db.commit()
    return AuthContext(user=user, session=session)


def verify_csrf(request: Request, auth: AuthContext = Depends(get_auth)) -> None:
    if request.method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return
    supplied = request.headers.get("x-csrf-token", "")
    if not supplied or supplied != auth.session.csrf_token:
        raise HTTPException(status_code=403, detail={"code": "csrf_failed", "message": "Missing or invalid CSRF token."})


def require_admin(auth: AuthContext = Depends(get_auth)) -> AuthContext:
    if auth.user.role != "admin":
        raise HTTPException(status_code=403, detail={"code": "admin_required", "message": "Administrator access is required."})
    return auth


def require_operator(auth: AuthContext = Depends(get_auth)) -> AuthContext:
    if auth.user.role not in {"admin", "operator"}:
        raise HTTPException(status_code=403, detail={"code": "operator_required", "message": "Operator access is required."})
    return auth
