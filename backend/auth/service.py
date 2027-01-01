"""User registration, session lifecycle and token management."""
from __future__ import annotations

import re
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from fastapi import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.activity.service import log_auth_event
from backend.core.config import get_settings
from backend.core.security import hash_password, hash_token, new_token, verify_password
from backend.models import AuthIdentity, Session as AuthSession, User, VerificationToken, utcnow

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "auth_error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email(email: str) -> str:
    email = normalize_email(email)
    if len(email) > 320 or not EMAIL_RE.match(email):
        raise AuthError("Enter a valid email address.")
    return email


def validate_password(password: str) -> None:
    if len(password) < 10:
        raise AuthError("Password must contain at least 10 characters.")
    if len(password) > 256:
        raise AuthError("Password is too long.")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise AuthError("Password must contain at least one letter and one number.")
    if password.lower() in {"password12", "qwerty1234", "letmein123"}:
        raise AuthError("Choose a less common password.")


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(func.lower(User.email) == normalize_email(email)).first()


def create_user(db: Session, email: str, password: str | None, name: str, *, role: str = "user", verified: bool = False) -> User:
    email = validate_email(email)
    if find_user_by_email(db, email):
        raise AuthError("An account with this email already exists.", 409, "email_exists")
    if password is not None:
        validate_password(password)
    user = User(
        email=email,
        name=(name or email.split("@")[0])[:120],
        password_hash=hash_password(password) if password else None,
        role=role,
        email_verified=verified,
        preferences={"autonomy_level": 2, "memory_enabled": True, "theme": "dark"},
    )
    db.add(user)
    db.flush()
    if password is not None:
        db.add(AuthIdentity(user_id=user.id, provider="password", provider_subject=email, email=email))
    return user


def create_session(db: Session, user: User, method: str, *, ip: str | None = None, user_agent: str | None = None) -> tuple[str, AuthSession]:
    raw = new_token(32)
    ttl = timedelta(hours=get_settings().session_ttl_hours)
    session = AuthSession(
        user_id=user.id,
        token_hash=hash_token(raw),
        csrf_token=new_token(24),
        auth_method=method,
        expires_at=utcnow() + ttl,
        ip_address=ip,
        user_agent=(user_agent or "")[:255] or None,
    )
    db.add(session)
    db.flush()
    log_auth_event(db, "session_created", user_id=user.id, session_ref=session.id, method=method, user_agent=user_agent)
    return raw, session


def set_session_cookie(response: Response, raw_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=raw_token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=get_settings().cookie_name, path="/")


def authenticate_password(db: Session, email: str, password: str) -> User | None:
    user = find_user_by_email(db, email)
    if not user or not user.password_hash:
        # Perform a dummy verification to reduce timing differences.
        verify_password(password, "argon2id$v=19$m=65536,t=2,p=2$aaaaaaaaaaaaaaaaaaaaaa$aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def create_email_token(db: Session, user: User, purpose: str, ttl_minutes: int) -> str:
    raw = new_token(32)
    db.add(
        VerificationToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(raw),
            expires_at=utcnow() + timedelta(minutes=ttl_minutes),
        )
    )
    return raw


def consume_email_token(db: Session, raw: str, purpose: str) -> User | None:
    token = (
        db.query(VerificationToken)
        .filter(
            VerificationToken.token_hash == hash_token(raw),
            VerificationToken.purpose == purpose,
            VerificationToken.used_at.is_(None),
        )
        .first()
    )
    if not token or token.expires_at < utcnow():
        return None
    token.used_at = utcnow()
    return db.get(User, token.user_id)


def deliver_email_token(user: User, purpose: str, raw_token: str) -> dict:
    """Send email when SMTP is configured; return a dev token in non-production only."""
    settings = get_settings()
    link = f"{settings.frontend_url}/{'verify-email' if purpose == 'verify_email' else 'reset-password'}?token={raw_token}"
    sent = False
    if settings.smtp_host:
        msg = EmailMessage()
        msg["Subject"] = "Verify your email" if purpose == "verify_email" else "Reset your password"
        msg["From"] = settings.smtp_from
        msg["To"] = user.email
        msg.set_content(f"Open this link to continue: {link}\n\nThis link expires soon. Ignore it if you did not request it.")
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        sent = True
    result = {"email_sent": sent}
    if not sent and settings.env != "production":
        result["debug_token"] = raw_token
    return result


def get_or_create_google_user(db: Session, *, subject: str, email: str, name: str, email_verified: bool) -> User:
    if not email or not subject:
        raise AuthError("Google did not return a valid identity.", 400)
    email = normalize_email(email)
    identity = db.query(AuthIdentity).filter_by(provider="google", provider_subject=subject).first()
    if identity:
        user = db.get(User, identity.user_id)
        if not user:
            raise AuthError("Linked account is unavailable.", 400)
        return user
    user = find_user_by_email(db, email)
    if not user:
        user = User(email=email, name=(name or email.split("@")[0])[:120], role="user", email_verified=email_verified,
                    preferences={"autonomy_level": 2, "memory_enabled": True, "theme": "dark"})
        db.add(user)
        db.flush()
    elif db.query(AuthIdentity).filter_by(user_id=user.id, provider="password").first() and not user.email_verified:
        raise AuthError("Verify your existing account before linking Google.", 409, "link_requires_verified_email")
    db.add(AuthIdentity(user_id=user.id, provider="google", provider_subject=subject, email=email))
    if email_verified:
        user.email_verified = True
    db.flush()
    return user
