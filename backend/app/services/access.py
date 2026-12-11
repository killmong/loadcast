"""Who may use the site.

- Addresses at an allowed domain (sgrlogistics.us), confirmed by Google Workspace: in straight away.
- Addresses an admin invited: in straight away, signing in with that exact Google account.
- ADMIN_EMAILS: in straight away, as admins.
- Anyone else: may ask for access (if ALLOW_ACCESS_REQUESTS) and waits until an admin approves.
An admin's decision (disable, reject) always wins, even for domain addresses.

Public mode (SIGNUP_MODE=public): any verified Google account gets in straight away, with a new team
of its own on the Free plan, or joins the team whose owner invited it.

Email and password (ALLOW_PASSWORD_LOGIN): anyone may sign up, in either mode, but the account always
waits for an admin, even for domain or admin addresses, because nobody has checked the address is theirs.
The admin can add the address to the Google app's test users before approving.
"""
import time
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Invite, User, now
from ..security import audit, check_password, hash_password
from . import orgs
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
            if not (invite and orgs.join_from_invite(db, user, invite)):
                orgs.new_team(db, user)
            tp.seed_templates(db, user)
            audit(db, email, "account_created", email, f"team={user.org.name}")
        elif user.status == "pending":
            user.status, user.decided_by, user.decided_at = "active", "automatic", now()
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
