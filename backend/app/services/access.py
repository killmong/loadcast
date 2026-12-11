"""Who may use the site.

- Addresses at an allowed domain (sgrlogistics.us), confirmed by Google Workspace: in straight away.
- Addresses an admin invited: in straight away, signing in with that exact Google account.
- ADMIN_EMAILS: in straight away, as admins.
- Anyone else: may ask for access (if ALLOW_ACCESS_REQUESTS) and waits until an admin approves.
An admin's decision (disable, reject) always wins, even for domain addresses.

Public mode (SIGNUP_MODE=public): any verified Google account gets in straight away, with a new team
of its own on the Free plan, or joins the team whose owner invited it.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Invite, User, now
from ..security import audit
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
