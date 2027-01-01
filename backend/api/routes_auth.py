"""Registration, email/password auth, Google OAuth, verification and session lifecycle."""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from backend.activity.service import log_activity, log_auth_event
from backend.api.schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from backend.auth.service import (
    AuthError,
    authenticate_password,
    clear_session_cookie,
    consume_email_token,
    create_email_token,
    create_session,
    create_user,
    deliver_email_token,
    find_user_by_email,
    get_or_create_google_user,
    normalize_email,
    set_session_cookie,
    validate_password,
)
from backend.core.config import get_settings
from backend.core.security import auth_limiter, hash_password, sign_state, verify_password, verify_state
from backend.db import get_db
from backend.deps import AuthContext, get_auth, verify_csrf
from backend.models import AuthIdentity, Session as AuthSession, User, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])

_google_failures: dict[str, deque[float]] = defaultdict(deque)


def user_out(user: User) -> dict:
    return {
        "id": user.id, "email": user.email, "name": user.name, "role": user.role, "status": user.status,
        "email_verified": user.email_verified, "created_at": user.created_at.isoformat() + "Z",
        "last_login_at": user.last_login_at.isoformat() + "Z" if user.last_login_at else None,
        "preferences": user.preferences or {},
        "deletion_requested_at": user.deletion_requested_at.isoformat() + "Z" if user.deletion_requested_at else None,
    }


def auth_payload(user: User, session: AuthSession, *, extra: dict | None = None) -> dict:
    data = {
        "user": user_out(user), "csrf_token": session.csrf_token, "session_id": session.id,
        "session_expires_at": session.expires_at.isoformat() + "Z",
        "google_enabled": get_settings().google_enabled,
    }
    if extra:
        data.update(extra)
    return data


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return (forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown"))[:64]


@router.get("/config")
def auth_config():
    settings = get_settings()
    return {"google_enabled": settings.google_enabled, "email_password_enabled": True, "app_name": settings.app_name, "app_version": settings.app_version}


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    ip = _client_ip(request)
    key = f"register:{ip}"
    allowed, retry = auth_limiter.check(key)
    if not allowed:
        raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Too many attempts. Try again later.", "retry_after": retry})
    try:
        user = create_user(db, body.email, body.password, body.name)
    except AuthError as exc:
        auth_limiter.fail(key)
        log_auth_event(db, "login_failed", method="password", success=False, identifier=body.email, user_agent=request.headers.get("user-agent"), details={"step": "register"})
        db.commit()
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message})
    token = create_email_token(db, user, "verify_email", 24 * 60)
    delivery = deliver_email_token(user, "verify_email", token)
    log_auth_event(db, "account_created", user_id=user.id, method="password", user_agent=request.headers.get("user-agent"))
    log_activity(db, user.id, "account_created", {"method": "password"})
    raw, session = create_session(db, user, "password", ip=ip, user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "login_success", user_id=user.id, session_ref=session.id, method="password", user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "password_login", user_id=user.id, session_ref=session.id, method="password", user_agent=request.headers.get("user-agent"))
    user.last_login_at = utcnow()
    db.commit()
    auth_limiter.clear(key)
    set_session_cookie(response, raw)
    return auth_payload(user, session, extra={"verification": delivery})


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = _client_ip(request)
    email = normalize_email(body.email)
    key = f"login:{ip}:{email}"
    allowed, retry = auth_limiter.check(key)
    if not allowed:
        log_auth_event(db, "login_failed", method="password", success=False, identifier=email, user_agent=request.headers.get("user-agent"), details={"reason": "rate_limited"})
        db.commit()
        raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Too many sign-in attempts. Try again later.", "retry_after": retry})
    user = authenticate_password(db, email, body.password)
    if not user:
        auth_limiter.fail(key)
        existing = find_user_by_email(db, email)
        log_auth_event(db, "login_failed", user_id=existing.id if existing else None, method="password", success=False, identifier=email, user_agent=request.headers.get("user-agent"))
        db.commit()
        raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "Invalid email or password."})
    if user.status == "suspended":
        log_auth_event(db, "login_failed", user_id=user.id, method="password", success=False, identifier=email, user_agent=request.headers.get("user-agent"), details={"reason": "suspended"})
        db.commit()
        raise HTTPException(status_code=403, detail={"code": "account_suspended", "message": "This account is suspended."})
    if user.status == "pending_deletion":
        log_auth_event(db, "login_failed", user_id=user.id, method="password", success=False, identifier=email, user_agent=request.headers.get("user-agent"), details={"reason": "pending_deletion"})
        db.commit()
        raise HTTPException(status_code=403, detail={"code": "account_pending_deletion", "message": "This account is waiting for deletion."})
    auth_limiter.clear(key)
    raw, session = create_session(db, user, "password", ip=ip, user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "login_success", user_id=user.id, session_ref=session.id, method="password", user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "password_login", user_id=user.id, session_ref=session.id, method="password", user_agent=request.headers.get("user-agent"))
    user.last_login_at = utcnow()
    log_activity(db, user.id, "login", {"method": "password"})
    db.commit()
    set_session_cookie(response, raw)
    return auth_payload(user, session)


@router.get("/me")
def me(auth: AuthContext = Depends(get_auth)):
    return auth_payload(auth.user, auth.session)


@router.post("/logout")
def logout(request: Request, response: Response, auth: AuthContext = Depends(get_auth), _csrf: None = Depends(verify_csrf), db: Session = Depends(get_db)):
    now = utcnow()
    session = auth.session
    duration = max(0, int((now - session.created_at).total_seconds()))
    if session.revoked_at is None:
        session.revoked_at = now
    log_auth_event(db, "session_revoked", user_id=auth.user.id, session_ref=session.id, method=session.auth_method, duration_seconds=duration, user_agent=request.headers.get("user-agent"), details={"reason": "logout"})
    log_auth_event(db, "logout", user_id=auth.user.id, session_ref=session.id, method=session.auth_method, duration_seconds=duration, user_agent=request.headers.get("user-agent"))
    log_activity(db, auth.user.id, "logout", {"method": session.auth_method})
    db.commit()
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/verify-email")
def verify_email(body: VerifyEmailRequest, db: Session = Depends(get_db)):
    user = consume_email_token(db, body.token, "verify_email")
    if not user:
        raise HTTPException(status_code=400, detail={"code": "invalid_token", "message": "This verification link is invalid or expired."})
    user.email_verified = True
    log_auth_event(db, "account_verified", user_id=user.id, method="email_token")
    log_activity(db, user.id, "email_verified")
    db.commit()
    return {"ok": True, "message": "Email verified."}


@router.post("/resend-verification")
def resend_verification(request: Request, auth: AuthContext = Depends(get_auth), _csrf: None = Depends(verify_csrf), db: Session = Depends(get_db)):
    if auth.user.email_verified:
        return {"ok": True, "message": "Email is already verified."}
    key = f"resend:{auth.user.id}"
    allowed, retry = auth_limiter.check(key)
    if not allowed:
        raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Too many resend attempts. Try again later.", "retry_after": retry})
    auth_limiter.fail(key)
    token = create_email_token(db, auth.user, "verify_email", 24 * 60)
    delivery = deliver_email_token(auth.user, "verify_email", token)
    db.commit()
    return {"ok": True, **delivery}


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    ip = _client_ip(request)
    key = f"forgot:{ip}:{normalize_email(body.email)}"
    allowed, retry = auth_limiter.check(key)
    if not allowed:
        raise HTTPException(status_code=429, detail={"code": "rate_limited", "message": "Too many requests. Try again later.", "retry_after": retry})
    auth_limiter.fail(key)
    user = find_user_by_email(db, body.email)
    debug_token = None
    if user and user.password_hash and user.status == "active":
        token = create_email_token(db, user, "reset_password", 30)
        delivery = deliver_email_token(user, "reset_password", token)
        debug_token = delivery.get("debug_token")
        db.commit()
    response = {"ok": True, "message": "If an account exists for that email, a password reset link has been prepared."}
    if settings.env != "production" and debug_token:
        response["debug_token"] = debug_token
    return response


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    try:
        validate_password(body.new_password)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})
    user = consume_email_token(db, body.token, "reset_password")
    if not user:
        raise HTTPException(status_code=400, detail={"code": "invalid_token", "message": "This reset link is invalid or expired."})
    user.password_hash = hash_password(body.new_password)
    now = utcnow()
    for session in db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)).all():
        session.revoked_at = now
        log_auth_event(db, "session_revoked", user_id=user.id, session_ref=session.id, method=session.auth_method, details={"reason": "password_reset"})
    log_auth_event(db, "password_reset", user_id=user.id, method="password", user_agent=request.headers.get("user-agent"))
    log_activity(db, user.id, "password_reset")
    db.commit()
    return {"ok": True, "message": "Password changed. Sign in with the new password."}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, request: Request, auth: AuthContext = Depends(get_auth), _csrf: None = Depends(verify_csrf), db: Session = Depends(get_db)):
    user = auth.user
    if not user.password_hash or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail={"code": "invalid_password", "message": "Current password is not correct."})
    try:
        validate_password(body.new_password)
    except AuthError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": exc.message})
    user.password_hash = hash_password(body.new_password)
    now = utcnow()
    for session in db.query(AuthSession).filter(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.id != auth.session.id).all():
        session.revoked_at = now
        log_auth_event(db, "session_revoked", user_id=user.id, session_ref=session.id, method=session.auth_method, details={"reason": "password_changed"})
    log_auth_event(db, "password_changed", user_id=user.id, session_ref=auth.session.id, method="password", user_agent=request.headers.get("user-agent"))
    log_activity(db, user.id, "password_changed")
    db.commit()
    return {"ok": True, "message": "Password changed. Other sessions were revoked."}


def _google_error_redirect(message: str) -> RedirectResponse:
    url = f"{get_settings().frontend_url}/login?{urlencode({'error': message})}"
    return RedirectResponse(url, status_code=302)


@router.get("/google/start")
def google_start(request: Request):
    settings = get_settings()
    if not settings.google_enabled:
        raise HTTPException(status_code=503, detail={"code": "google_not_configured", "message": "Google Sign-In is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."})
    state = sign_state({"nonce": __import__("secrets").token_urlsafe(16)})
    params = {
        "client_id": settings.google_client_id, "redirect_uri": settings.google_redirect_uri, "response_type": "code",
        "scope": "openid email profile", "state": state, "access_type": "online", "prompt": "select_account",
    }
    response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), status_code=302)
    response.set_cookie("se_oauth_state", state, max_age=600, httponly=True, secure=settings.cookie_secure, samesite="lax", path="/api/auth/google")
    return response


@router.get("/google/callback")
def google_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.google_enabled:
        raise HTTPException(status_code=503, detail={"code": "google_not_configured", "message": "Google Sign-In is not configured."})
    if error or not code or not state:
        log_auth_event(db, "login_failed", method="google", success=False, user_agent=request.headers.get("user-agent"), details={"reason": error or "missing_code"})
        db.commit()
        return _google_error_redirect("Google sign-in was cancelled or failed.")
    cookie_state = request.cookies.get("se_oauth_state", "")
    if not cookie_state or cookie_state != state or verify_state(state) is None:
        log_auth_event(db, "login_failed", method="google", success=False, user_agent=request.headers.get("user-agent"), details={"reason": "state_mismatch"})
        db.commit()
        return _google_error_redirect("Google sign-in state check failed.")
    try:
        token_resp = httpx.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
            "redirect_uri": settings.google_redirect_uri, "grant_type": "authorization_code",
        }, timeout=15)
        token_resp.raise_for_status()
        access_token = token_resp.json().get("access_token")
        if not access_token:
            raise ValueError("no access token")
        info_resp = httpx.get("https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
        info_resp.raise_for_status()
        info = info_resp.json()
        user = get_or_create_google_user(db, subject=str(info.get("sub", "")), email=str(info.get("email", "")), name=str(info.get("name", "")), email_verified=bool(info.get("email_verified")))
        if user.status != "active":
            raise AuthError("This account is not active.", 403)
    except AuthError as exc:
        db.rollback()
        log_auth_event(db, "login_failed", method="google", success=False, user_agent=request.headers.get("user-agent"), details={"reason": exc.code})
        db.commit()
        return _google_error_redirect(exc.message)
    except Exception:
        db.rollback()
        log_auth_event(db, "login_failed", method="google", success=False, user_agent=request.headers.get("user-agent"), details={"reason": "token_exchange_failed"})
        db.commit()
        return _google_error_redirect("Google sign-in could not be verified.")
    raw, session = create_session(db, user, "google", ip=_client_ip(request), user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "login_success", user_id=user.id, session_ref=session.id, method="google", user_agent=request.headers.get("user-agent"))
    log_auth_event(db, "google_login", user_id=user.id, session_ref=session.id, method="google", user_agent=request.headers.get("user-agent"))
    user.last_login_at = utcnow()
    log_activity(db, user.id, "login", {"method": "google"})
    db.commit()
    response = RedirectResponse(f"{settings.frontend_url}/auth/callback?status=ok", status_code=302)
    response.delete_cookie("se_oauth_state", path="/api/auth/google")
    set_session_cookie(response, raw)
    return response


@router.post("/cancel-deletion")
def cancel_deletion(body: LoginRequest, db: Session = Depends(get_db)):
    user = authenticate_password(db, body.email, body.password)
    if not user or user.status != "pending_deletion":
        raise HTTPException(status_code=400, detail={"code": "invalid_request", "message": "No pending deletion request matches these credentials."})
    user.status = "active"
    user.deletion_requested_at = None
    log_activity(db, user.id, "account_deletion_cancelled")
    db.commit()
    return {"ok": True, "message": "Account deletion request cancelled. You can sign in again."}
