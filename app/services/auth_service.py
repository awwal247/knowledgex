# knowledgex/app/services/auth_service.py
"""Authentication helpers."""
from __future__ import annotations

import logging
import re
import smtplib
from email.message import EmailMessage

import requests
from flask import current_app, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from ..extensions import db
from ..models import AuditEvent, ConsentRecord, User

log = logging.getLogger(__name__)

RESET_TOKEN_MAX_AGE = 3600
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def audit(event_type: str, *, user_id=None, resource_type=None, resource_id=None, detail=None) -> None:
    """Record a security event. Never pass secrets or document content as detail."""
    db.session.add(
        AuditEvent(
            user_id=user_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            ip_address=(request.remote_addr or "")[:64] if request else None,
            detail=(detail or "")[:255] or None,
        )
    )


# ---- Turnstile ------------------------------------------------------------

def turnstile_required() -> bool:
    return bool(current_app.config.get("TURNSTILE_SECRET_KEY"))


def verify_turnstile(token: str | None) -> bool:
    """Verify a Turnstile token server-side. Fails closed when required but unavailable.

    When no secret is configured (local dev/testing) verification is skipped; production
    config validation guarantees the secret exists.
    """
    secret = current_app.config.get("TURNSTILE_SECRET_KEY")
    if not secret:
        return current_app.config.get("ENV_NAME") != "production"
    if not token:
        return False
    try:
        resp = requests.post(
            current_app.config["TURNSTILE_VERIFY_URL"],
            data={"secret": secret, "response": token, "remoteip": request.remote_addr},
            timeout=10,
        )
        return resp.status_code == 200 and bool(resp.json().get("success"))
    except (requests.RequestException, ValueError):
        log.warning("Turnstile verification unavailable")
        return False


# ---- Validation -----------------------------------------------------------

def validate_registration(username: str, email: str, password: str) -> list[str]:
    errors = []
    if not 2 <= len(username.strip()) <= 64:
        errors.append("Username must be 2 to 64 characters.")
    if not _EMAIL_RE.match(email) or len(email) > 255:
        errors.append("Enter a valid email address.")
    errors.extend(validate_password(password))
    return errors


def validate_password(password: str) -> list[str]:
    errors = []
    if len(password) < 10:
        errors.append("Password must be at least 10 characters.")
    if len(password) > 128:
        errors.append("Password must be 128 characters or fewer.")
    if password.lower() in {"password123", "1234567890", "qwertyuiop"}:
        errors.append("Choose a less common password.")
    return errors


def create_user(username: str, email: str, password: str) -> User:
    user = User(username=username.strip(), email=User.normalize_email(email))
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    record_consent(user)
    return user


def record_consent(user: User) -> ConsentRecord:
    record = ConsentRecord(
        user_id=user.id,
        privacy_version=current_app.config["PRIVACY_POLICY_VERSION"],
        terms_version=current_app.config["TERMS_VERSION"],
    )
    db.session.add(record)
    return record


def needs_new_consent(user: User) -> bool:
    latest = user.consents.order_by(ConsentRecord.accepted_at.desc()).first()
    if latest is None:
        return True
    return (
        latest.privacy_version != current_app.config["PRIVACY_POLICY_VERSION"]
        or latest.terms_version != current_app.config["TERMS_VERSION"]
    )


# ---- Password reset -------------------------------------------------------

def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="knowledgex-password-reset")


def make_reset_token(user: User) -> str:
    # The password hash fragment makes the token single-use: it stops working once the password changes.
    return _serializer().dumps({"uid": user.id, "pw": user.password_hash[-12:]})


def read_reset_token(token: str) -> User | None:
    try:
        data = _serializer().loads(token, max_age=RESET_TOKEN_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    user = db.session.get(User, data.get("uid"))
    if user is None or user.password_hash[-12:] != data.get("pw"):
        return None
    return user


def send_email(to: str, subject: str, body: str) -> bool:
    """Send via SMTP when configured (SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM).

    Returns False when no SMTP server is configured; nothing is simulated.
    """
    import os

    host = os.environ.get("SMTP_HOST")
    if not host:
        log.warning("SMTP is not configured; email was not sent")
        return False
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("PRIVACY_CONTACT_EMAIL", "no-reply@localhost"))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=15) as server:
            server.starttls()
            user = os.environ.get("SMTP_USER")
            if user:
                server.login(user, os.environ.get("SMTP_PASSWORD", ""))
            server.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException):
        log.exception("Failed to send email")
        return False
