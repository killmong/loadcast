"""Who may use the site.

- Addresses at an allowed domain (sgrlogistics.us), confirmed by Google Workspace: in straight away.
- Addresses an admin invited: in straight away, signing in with that exact Google account.
- ADMIN_EMAILS: in straight away, as admins.
- Anyone else: may ask for access (if ALLOW_ACCESS_REQUESTS) and waits until an admin approves.
An admin's decision (disable, reject) always wins, even for domain addresses.

Public mode (SIGNUP_MODE=public): any verified Google account gets in straight away, with a new team
of its own on the Free plan, or joins the team whose owner invited it. Accounts at an allowed domain
(sgrlogistics.us), confirmed by Google Workspace, and ADMIN_EMAILS (whatever their address) instead join
the company team on the Company plan: no billing and no plan limits.

Email and password (ALLOW_PASSWORD_LOGIN): anyone may sign up, in either mode, but the account always
waits for an admin, even for domain or admin addresses, because nobody has checked the address is theirs.
The admin can add the address to the Google app's test users before approving.
"""
import hashlib
import html
import logging
import secrets
import time
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from datetime import timedelta

from ..models import Invite, User, now
from ..security import audit, check_password, hash_password
from . import mailbox, orgs
from . import templates as tp


class AccessRefused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def domain_of(email):
    return email.rsplit("@", 1)[-1].lower()


def is_domain_user(email, hosted_domain):
    """Domain addresses count only when Google says the account belongs to that Workspace (hd claim),
    so a personal Google account that merely uses the address cannot get in."""
    d = domain_of(email)
    return d in get_settings().domains and (hosted_domain or "").lower() == d


def sign_in(db: Session, profile: dict) -> User:
    """profile: Google's userinfo (email, email_verified, name, picture, hd). Returns the user."""
    s = get_settings()
    email = (profile.get("email") or "").strip().lower()
    if not email or not profile.get("email_verified"):
        raise AccessRefused("not_verified")
    domain_ok = is_domain_user(email, profile.get("hd"))
    is_admin = email in s.admins
    invite = db.scalar(select(Invite).where(Invite.email == email))
    user = db.scalar(select(User).where(User.email == email))
    if user and user.status == "pending" and user.password_hash:
        # Google just proved this person owns the address. A password set before any approval
        # may have been set by somebody else, so it stops working.
        user.password_hash = ""
        audit(db, email, "password_cleared", email, "Google sign-in on an unapproved password account")

    if s.public:
        if user is None:
            user = User(email=email, status="active", how="invite" if invite and invite.org_id else "signup",
                        role="admin" if is_admin else "user", decided_by="automatic", decided_at=now(),
                        name=(profile.get("name") or "")[:200])
            db.add(user)
            db.flush()
            if domain_ok or is_admin:
                user.how = "admin" if is_admin else "domain"
                orgs.join_company(db, user)
            elif not (invite and orgs.join_from_invite(db, user, invite)):
                orgs.new_team(db, user)
            tp.seed_templates(db, user)
            audit(db, email, "account_created", email, f"team={user.org.name}")
        elif user.status == "pending":
            user.status, user.decided_by, user.decided_at = "active", "automatic", now()
        if (domain_ok or is_admin) and user.status == "active":
            orgs.join_company(db, user)   # e.g. an account made before company accounts had no limits
    elif user is None:
        if domain_ok or invite or is_admin:
            how = "admin" if is_admin else "domain" if domain_ok else "invite"
            user = User(email=email, status="active", how=how, role="admin" if is_admin else "user",
                        decided_by="automatic", decided_at=now())
        elif s.allow_access_requests:
            user = User(email=email, status="pending", how="request")
        else:
            audit(db, email, "sign_in_refused", email, "not invited")
            db.commit()
            raise AccessRefused("not_allowed")
        db.add(user)
        db.flush()
        tp.seed_templates(db, user)
        audit(db, email, "account_created", email, f"status={user.status} via {user.how}")
    elif user.status == "pending" and (domain_ok or invite or is_admin):
        user.status, user.decided_by, user.decided_at = "active", "automatic", now()
        user.how = "admin" if is_admin else "domain" if domain_ok else "invite"

    orgs.attach(db, user)
    if is_admin and user.role != "admin" and user.status == "active":
        user.role = "admin"
    if invite and not invite.used_at:
        invite.used_at = now()
    user.name = (profile.get("name") or user.name or "")[:200]
    user.picture = (profile.get("picture") or "")[:500]
    user.last_login_at = now()
    audit(db, email, "sign_in", email, user.status)
    db.commit()
    return user


# ------------------------------------------------------------------ email and password
MIN_PASSWORD = 8
_FAILS: dict[str, deque] = defaultdict(deque)
_FAIL_LIMIT, _FAIL_WINDOW = 8, 15 * 60


def _too_many_fails(email):
    q, cutoff = _FAILS[email], time.time() - _FAIL_WINDOW
    while q and q[0] < cutoff:
        q.popleft()
    return len(q) >= _FAIL_LIMIT


def register_password(db: Session, email: str, password: str, name: str = "", note: str = "") -> User:
    """A new account with a password. Always pending: an admin checks it first."""
    s = get_settings()
    if not s.allow_password_login:
        raise AccessRefused("password_off")
    if not s.public and not s.allow_access_requests:
        raise AccessRefused("not_allowed")
    email = email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise AccessRefused("exists")
    user = User(email=email, status="pending", how="password", name=name.strip()[:200],
                request_note=note.strip()[:1000], password_hash=hash_password(password), last_login_at=now())
    db.add(user)
    db.flush()
    orgs.attach(db, user)
    tp.seed_templates(db, user)
    audit(db, email, "account_created", email, "status=pending via password")
    db.commit()
    return user


def password_sign_in(db: Session, email: str, password: str) -> User:
    if not get_settings().allow_password_login:
        raise AccessRefused("password_off")
    email = email.strip().lower()
    if _too_many_fails(email):
        raise AccessRefused("too_many")
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.password_hash or not check_password(password, user.password_hash):
        _FAILS[email].append(time.time())
        audit(db, email, "sign_in_refused", email, "wrong email or password")
        db.commit()
        raise AccessRefused("bad_password")
    _FAILS.pop(email, None)
    user.last_login_at = now()
    audit(db, email, "sign_in", email, f"{user.status} (password)")
    db.commit()
    return user


# ------------------------------------------------------------------ forgotten passwords
log = logging.getLogger(__name__)
RESET_BY_EMAIL = timedelta(hours=1)
RESET_BY_ADMIN = timedelta(hours=24)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def reset_link(token):
    return get_settings().app_url.rstrip("/") + "/reset-password?token=" + token


def make_reset_token(user: User, valid_for: timedelta) -> str:
    """A new one-time token; any earlier one stops working."""
    token = secrets.token_urlsafe(32)
    user.reset_token_hash, user.reset_expires_at = _digest(token), now() + valid_for
    return token


def reset_sender(db: Session) -> User | None:
    s = get_settings()
    wanted = [s.password_reset_sender.strip().lower()] if s.password_reset_sender.strip() else sorted(s.admins)
    for email in wanted:
        u = db.scalar(select(User).where(User.email == email))
        if u and u.status == "active" and mailbox.is_connected(u):
            return u
    return None


def request_reset(db: Session, email: str):
    """'Forgot password'. Returns (user, token) to email, or None. Says nothing to the caller about
    whether the address exists. The request shows on the admin page either way."""
    email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.password_hash or user.status in ("rejected", "disabled"):
        audit(db, email, "password_reset_refused", email, "no password account")
        db.commit()
        return None
    if user.reset_requested_at and now() - user.reset_requested_at < timedelta(minutes=2):
        return None  # asked a moment ago: don't flood their inbox
    user.reset_requested_at = now()
    token = make_reset_token(user, RESET_BY_EMAIL)
    audit(db, email, "password_reset_requested", email)
    db.commit()
    return user, token


def send_reset_email(user_id: int, token: str):
    """Background task: emails the link from the reset sender's Gmail, if there is one."""
    from ..db import session_scope
    s = get_settings()
    with session_scope() as db:
        user, sender = db.get(User, user_id), reset_sender(db)
        if not user:
            return
        if not sender:
            audit(db, "system", "password_reset_not_emailed", user.email, "no admin with Gmail connected")
            return
        link = html.escape(reset_link(token))
        body = (f"<p>Hello{(' ' + html.escape(user.name)) if user.name else ''},</p>"
                f"<p>Someone asked to reset the password for your {html.escape(s.product_name)} account "
                f"({html.escape(user.email)}). To choose a new password, open this link within the next hour:</p>"
                f'<p><a href="{link}">{link}</a></p>'
                "<p>If you did not ask for this, ignore this email; your password stays the same.</p>")
        try:
            mailbox.make_client(sender).send_mail(user.email, f"Reset your {s.product_name} password", body,
                                                  to_name=user.name)
            audit(db, sender.email, "password_reset_emailed", user.email)
        except Exception as e:  # noqa: BLE001 - shown to admins in the audit log
            log.warning("password reset email failed: %s", e)
            audit(db, sender.email, "password_reset_not_emailed", user.email, str(e)[:300])


def reset_password(db: Session, token: str, password: str) -> User:
    user = db.scalar(select(User).where(User.reset_token_hash == _digest(token))) if token else None
    if not user or not user.reset_expires_at or user.reset_expires_at < now():
        raise AccessRefused("bad_token")
    if user.status in ("rejected", "disabled"):
        raise AccessRefused("bad_token")
    user.password_hash = hash_password(password)
    user.reset_token_hash, user.reset_expires_at, user.reset_requested_at = "", None, None
    user.last_login_at = now()
    _FAILS.pop(user.email, None)
    audit(db, user.email, "password_reset", user.email)
    db.commit()
    return user
