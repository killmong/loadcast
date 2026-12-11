"""Admin area: approve or reject access requests, invite outside people, manage users."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.htmltools import EMAIL_RE
from ..db import get_db
from ..models import AuditEvent, Carrier, Invite, SendLog, User, now
from ..security import UserError, admin_user, audit
from ..services import access, mailbox, orgs, plans
from ..services.lists import iso

router = APIRouter(prefix="/api/admin")


def user_json(u: User, stats):
    carriers, sent, last = stats.get(u.id, (0, 0, None))
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "status": u.status, "how": u.how,
            "request_note": u.request_note, "created_at": iso(u.created_at), "last_login_at": iso(u.last_login_at),
            "has_password": bool(u.password_hash), "reset_requested_at": iso(u.reset_requested_at),
            "decided_by": u.decided_by, "decided_at": iso(u.decided_at), "gmail": mailbox.is_connected(u),
            "carriers": carriers, "sent": sent, "last_sent": iso(last),
            "fixed_admin": u.email in get_settings().admins,
            "team": u.org.name if u.org else "", "team_role": u.org_role or "", "plan": plans.current(u.org)}


@router.get("/users")
def users(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Carrier.user_id, func.count()).group_by(Carrier.user_id)).all())
    sent = {uid: (n, last) for uid, n, last in db.execute(
        select(SendLog.user_id, func.count(), func.max(SendLog.at)).where(SendLog.status == "sent")
        .group_by(SendLog.user_id))}
    stats = {uid: (counts.get(uid, 0), *sent.get(uid, (0, None))) for uid in set(counts) | set(sent)}
    rows = db.scalars(select(User).order_by(User.status != "pending", User.email)).all()
    invites = db.scalars(select(Invite).order_by(Invite.created_at.desc())).all()
    return {"users": [user_json(u, stats) for u in rows],
            "invites": [{"email": i.email, "invited_by": i.invited_by, "note": i.note, "created_at": iso(i.created_at),
                         "used_at": iso(i.used_at)} for i in invites],
            "domains": sorted(get_settings().domains), "me": admin.email,
            "reset_sender": (lambda u: u.email if u else "")(access.reset_sender(db))}


class UserAction(BaseModel):
    action: str  # approve | reject | disable | enable | make_admin | make_user


def _active_admins(db):
    return db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.status == "active"))


@router.post("/users/{user_id}")
def act(user_id: int, body: UserAction, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise UserError("That user no longer exists.")
    a = body.action
    if u.id == admin.id and a in ("disable", "reject", "make_user"):
        raise UserError("You cannot do that to your own account.")
    if u.email in get_settings().admins and a in ("disable", "reject", "make_user"):
        raise UserError("This address is set as an admin in the server settings (ADMIN_EMAILS).")
    if a in ("approve", "enable"):
        u.status = "active"
    elif a in ("reject", "disable"):
        if u.role == "admin" and _active_admins(db) <= 1:
            raise UserError("There must be at least one admin.")
        u.status = "rejected" if a == "reject" else "disabled"
    elif a == "make_admin":
        if u.status != "active":
            raise UserError("Approve the account first.")
        u.role = "admin"
    elif a == "make_user":
        if _active_admins(db) <= 1:
            raise UserError("There must be at least one admin.")
        u.role = "user"
    else:
        raise UserError("Unknown action.")
    if a in ("approve", "reject", "disable", "enable"):
        u.decided_by, u.decided_at = admin.email, now()
    audit(db, admin.email, a, u.email)
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/reset-link")
def make_reset_link(user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """A one-time link (24 hours) the admin sends to the person themselves."""
    u = db.get(User, user_id)
    if not u:
        raise UserError("That user no longer exists.")
    if not u.password_hash:
        raise UserError("This person signs in with Google, so there is no password to reset.")
    token = access.make_reset_token(u, access.RESET_BY_ADMIN)
    audit(db, admin.email, "password_reset_link", u.email)
    db.commit()
    return {"link": access.reset_link(token)}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise UserError("That user no longer exists.")
    if u.id == admin.id or u.email in get_settings().admins:
        raise UserError("This account cannot be deleted.")
    if u.role == "admin" and _active_admins(db) <= 1:
        raise UserError("There must be at least one admin.")
    audit(db, admin.email, "delete_user", u.email, "all of their data was deleted")
    orgs.leave(db, u)
    db.delete(u)
    db.commit()
    return {"ok": True}


class InviteIn(BaseModel):
    emails: str = Field(..., max_length=5000)
    note: str = Field("", max_length=300)


@router.post("/invites")
def invite(body: InviteIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    emails = sorted({e.lower() for e in EMAIL_RE.findall(body.emails)})
    if not emails:
        raise UserError("Type one or more email addresses.")
    added, activated = [], []
    for e in emails:
        if not db.scalar(select(Invite).where(Invite.email == e)):
            db.add(Invite(email=e, invited_by=admin.email, note=body.note.strip()))
            added.append(e)
        u = db.scalar(select(User).where(User.email == e))
        if u and u.status == "pending":  # they already asked: inviting them approves them
            u.status, u.decided_by, u.decided_at = "active", admin.email, now()
            activated.append(e)
        audit(db, admin.email, "invite", e, body.note.strip())
    db.commit()
    return {"added": added, "approved": activated}


class EmailIn(BaseModel):
    email: str


@router.post("/invites/remove")
def remove_invite(body: EmailIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    i = db.scalar(select(Invite).where(Invite.email == body.email.strip().lower()))
    if not i:
        raise UserError("No invitation for that address.")
    db.delete(i)
    audit(db, admin.email, "remove_invite", i.email, "existing account, if any, is unchanged")
    db.commit()
    return {"ok": True}


@router.get("/audit")
def audit_log(admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(300))
    return {"events": [{"at": iso(e.at), "actor": e.actor, "action": e.action, "target": e.target,
                        "detail": e.detail} for e in rows]}
