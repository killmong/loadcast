"""Who is signed in, who may do what, CSRF protection and encryption of saved Gmail sign-ins."""
import base64
import hashlib
import hmac
import json
import secrets

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AuditEvent, User


class UserError(Exception):
    """A problem the person can fix; shown to them as is (HTTP 400)."""


# ------------------------------------------------------------------ token encryption
def _fernet():
    key = hashlib.sha256(("gmail-token:" + get_settings().secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_json(data):
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_json(text):
    if not text:
        return None
    try:
        return json.loads(_fernet().decrypt(text.encode()))
    except (InvalidToken, ValueError):
        return None  # SECRET_KEY changed: the user connects Gmail again


# ------------------------------------------------------------------ passwords
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(key).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        kind, salt, key = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **_SCRYPT)
        return hmac.compare_digest(got, base64.b64decode(key))
    except (ValueError, TypeError):
        return False


# ------------------------------------------------------------------ session helpers
def login_session(request: Request, user: User):
    request.session.clear()
    request.session["uid"] = user.id
    request.session["csrf"] = secrets.token_urlsafe(24)


def csrf_token(request: Request):
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(24)
    return tok


def _session_user(request: Request, db: Session):
    uid = request.session.get("uid")
    if not uid:
        return None
    return db.get(User, uid)


def check_csrf(request: Request):
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    sent = request.headers.get("x-csrf-token", "")
    if not sent or not hmac.compare_digest(sent, request.session.get("csrf", "")):
        raise HTTPException(403, "Your session expired. Reload the page.")


def any_user(request: Request, db: Session = Depends(get_db)):
    """Signed in, whatever the access status (used by the 'waiting for approval' screen)."""
    check_csrf(request)
    user = _session_user(request, db)
    if not user:
        raise HTTPException(401, "Please sign in.")
    return user


def active_user(user: User = Depends(any_user)):
    if user.status != "active":
        raise HTTPException(403, "Your account does not have access yet.")
    return user


def admin_user(user: User = Depends(active_user)):
    if not user.is_admin:
        raise HTTPException(403, "Only admins can do that.")
    return user


def audit(db: Session, actor: str, action: str, target: str = "", detail: str = ""):
    db.add(AuditEvent(actor=actor, action=action, target=target, detail=detail[:2000]))
