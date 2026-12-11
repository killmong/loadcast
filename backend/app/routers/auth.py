"""Sign in with Google, connect Gmail for sending, sign out. Plus a local-only test sign-in."""
import html
import secrets
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import google
from ..core.htmltools import EMAIL_RE
from ..db import get_db
from ..models import User
from ..security import UserError, active_user, any_user, audit, check_csrf, login_session
from ..services import access, mailbox

router = APIRouter()


def _to(path, **params):
    return RedirectResponse(path + ("?" + urlencode(params) if params else ""), status_code=303)


def _start(request: Request, purpose, scopes, login_hint="", offline=False):
    s = get_settings()
    state = secrets.token_urlsafe(24)
    verifier, challenge = google.pkce_pair()
    request.session["oauth"] = {"state": state, "verifier": verifier, "purpose": purpose}
    return RedirectResponse(google.auth_url(s.google_client_id, s.redirect_uri, scopes, state, challenge,
                                            login_hint=login_hint, offline=offline), status_code=303)


@router.get("/auth/login")
def login(request: Request):
    if get_settings().dev_login:
        return _to("/auth/dev")
    return _start(request, "login", google.LOGIN_SCOPES)


@router.get("/auth/connect-gmail")
def connect_gmail(request: Request, bounces: int = 0, user=Depends(active_user)):
    bounces = bounces and get_settings().allow_bounce_checking
    scopes = google.LOGIN_SCOPES + " " + google.SEND_SCOPE + (" " + google.READ_SCOPE if bounces else "")
    return _start(request, "connect", scopes, login_hint=user.email, offline=True)


@router.get("/auth/google/callback")
def callback(request: Request, db: Session = Depends(get_db), code: str = "", state: str = "", error: str = ""):
    s = get_settings()
    pending = request.session.pop("oauth", None)
    purpose = (pending or {}).get("purpose", "login")
    back = "/settings" if purpose == "connect" else "/signin"
    if error:
        return _to(back, error="denied")
    if not pending or not code or not secrets.compare_digest(state, pending["state"]):
        return _to(back, error="state")
    try:
        tok = google.exchange_code(s.google_client_id, s.google_client_secret, code, s.redirect_uri,
                                   pending["verifier"])
        profile = google.userinfo(tok["access_token"])
    except google.AuthError:
        return _to(back, error="failed")

    if purpose == "login":
        try:
            user = access.sign_in(db, profile)
        except access.AccessRefused as e:
            return _to("/signin", error=e.code)
        login_session(request, user)
        return _to("/")

    # purpose == "connect": the signed-in user allows sending from their Gmail
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if not user or user.status != "active":
        return _to("/signin")
    if (profile.get("email") or "").lower() != user.email:
        google.revoke(tok.get("refresh_token") or tok["access_token"])
        return _to("/settings", error="wrong_account")
    if google.SEND_SCOPE not in tok.get("scope", "").split():
        return _to("/settings", error="no_send_scope")
    if not tok.get("refresh_token"):
        return _to("/settings", error="no_refresh")
    mailbox.save_connection(user, tok)
    audit(db, user.email, "gmail_connected", user.email, tok.get("scope", ""))
    db.commit()
    return _to("/settings", connected="1")


@router.post("/auth/logout")
def logout(request: Request, user=Depends(any_user)):
    request.session.clear()
    return {"ok": True}


# ------------------------------------------------------------------ email and password
_PASSWORD_ERRORS = {
    "password_off": "Email and password sign-in is switched off. Sign in with Google instead.",
    "not_allowed": "This site is for invited people only. Ask an admin to invite your email address.",
    "exists": "There is already an account for this email address. Sign in instead.",
    "bad_password": "Wrong email or password.",
    "too_many": "Too many wrong tries. Wait 15 minutes and try again.",
    "bad_token": "This reset link has expired or was already used. Ask for a new one.",
}


class PasswordSignUp(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)
    name: str = Field("", max_length=200)
    note: str = Field("", max_length=1000)


class PasswordSignIn(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)


@router.post("/auth/password/signup")
def password_signup(body: PasswordSignUp, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    if not EMAIL_RE.fullmatch(body.email.strip()):
        raise UserError("Type a valid email address.")
    if len(body.password) < access.MIN_PASSWORD:
        raise UserError(f"Use a password of at least {access.MIN_PASSWORD} characters.")
    try:
        user = access.register_password(db, body.email, body.password, body.name, body.note)
    except access.AccessRefused as e:
        raise UserError(_PASSWORD_ERRORS.get(e.code, "Sign-up failed.")) from None
    login_session(request, user)
    return {"ok": True}


@router.post("/auth/password/login")
def password_login(body: PasswordSignIn, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    try:
        user = access.password_sign_in(db, body.email, body.password)
    except access.AccessRefused as e:
        raise UserError(_PASSWORD_ERRORS.get(e.code, "Sign-in failed.")) from None
    login_session(request, user)
    return {"ok": True}


class ForgotIn(BaseModel):
    email: str = Field(..., max_length=254)


class ResetIn(BaseModel):
    token: str = Field(..., max_length=200)
    password: str = Field(..., max_length=200)


@router.post("/auth/password/forgot")
def password_forgot(body: ForgotIn, request: Request, tasks: BackgroundTasks, db: Session = Depends(get_db)):
    check_csrf(request)
    if not get_settings().allow_password_login:
        raise UserError(_PASSWORD_ERRORS["password_off"])
    if not EMAIL_RE.fullmatch(body.email.strip()):
        raise UserError("Type a valid email address.")
    found = access.request_reset(db, body.email)
    if found:
        user, token = found
        tasks.add_task(access.send_reset_email, user.id, token)
    return {"ok": True}


@router.post("/auth/password/reset")
def password_reset(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    check_csrf(request)
    if len(body.password) < access.MIN_PASSWORD:
        raise UserError(f"Use a password of at least {access.MIN_PASSWORD} characters.")
    try:
        user = access.reset_password(db, body.token, body.password)
    except access.AccessRefused as e:
        raise UserError(_PASSWORD_ERRORS.get(e.code, "Reset failed.")) from None
    login_session(request, user)
    return {"ok": True}


# ------------------------------------------------------------------ local testing only
_DEV_PAGE = """<!doctype html><meta charset="utf-8"><title>Test sign-in</title>
<style>body{{font-family:system-ui;max-width:440px;margin:60px auto}}input,button{{font-size:16px;padding:8px;width:100%;margin:6px 0}}</style>
<h2>Test sign-in (local only)</h2><p>DEV_LOGIN is on. Type any address to sign in as it, without Google.
Domain addresses ({domains}) act as Google Workspace accounts.</p>
<form method="post"><input name="email" placeholder="someone@example.com" autofocus>
<input name="name" placeholder="Name (optional)"><button>Sign in</button></form>"""


def _dev_only():
    s = get_settings()
    if not (s.dev_login and s.is_local):
        raise HTTPException(404)


@router.get("/auth/dev", response_class=HTMLResponse)
def dev_page():
    _dev_only()
    return _DEV_PAGE.format(domains=html.escape(", ".join(sorted(get_settings().domains))))


@router.post("/auth/dev")
def dev_sign_in(request: Request, email: str = Form(...), name: str = Form(""), db: Session = Depends(get_db)):
    _dev_only()
    email = email.strip().lower()
    hd = access.domain_of(email) if access.domain_of(email) in get_settings().domains else None
    try:
        user = access.sign_in(db, {"email": email, "email_verified": "@" in email, "name": name, "hd": hd})
    except access.AccessRefused as e:
        return _to("/signin", error=e.code)
    login_session(request, user)
    return _to("/")
