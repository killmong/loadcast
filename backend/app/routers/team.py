"""Team & billing: the team's name and mailing address, teammates (public mode) and the paid plan."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.htmltools import EMAIL_RE
from ..db import get_db
from ..models import Invite, User
from ..security import UserError, active_user, audit
from ..services import billing, orgs, plans
from ..services.lists import iso

router = APIRouter(prefix="/api")


@router.get("/team")
def team(user: User = Depends(active_user), db: Session = Depends(get_db)):
    s, org = get_settings(), user.org
    manage = orgs.can_manage(user)
    lim = plans.limits(org)
    out = {"name": org.name, "postal_address": org.postal_address, "can_manage": manage, "public": s.public,
           "billing": s.billing_enabled, "plan": lim, "catalog": plans.catalog() if s.public and lim["plan"] != "internal" else [],
           "subscription": {"status": org.subscription_status, "renews": iso(org.current_period_end),
                            "has_customer": bool(org.stripe_customer_id)},
           "members": [], "invites": [], "seats_used": None}
    if s.public:  # in private mode the Users & access page lists everyone
        out["members"] = [{"id": m.id, "email": m.email, "name": m.name, "role": m.org_role,
                           "me": m.id == user.id} for m in orgs.members(db, org)]
        out["invites"] = [{"email": i.email, "created_at": iso(i.created_at)} for i in orgs.open_invites(db, org)]
        out["seats_used"] = orgs.seats_used(db, org)
    return out


class TeamIn(BaseModel):
    name: str = Field(..., max_length=200)
    postal_address: str = Field("", max_length=500)


@router.post("/team")
def save_team(body: TeamIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    orgs.require_manager(user)
    name = " ".join(body.name.split())
    if not name:
        raise UserError("Type your company name.")
    user.org.name = name
    user.org.postal_address = " ".join(body.postal_address.split())
    audit(db, user.email, "team_details", name)
    db.commit()
    return {"ok": True}


def _public_manager(user):
    if not get_settings().public:
        raise UserError("Add people on the Users & access page.")
    orgs.require_manager(user)


class InviteIn(BaseModel):
    emails: str = Field(..., max_length=5000)


@router.post("/team/invites")
def invite(body: InviteIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    _public_manager(user)
    org = user.org
    emails = sorted({e.lower() for e in EMAIL_RE.findall(body.emails)})
    if not emails:
        raise UserError("Type one or more email addresses.")
    taken = set(db.scalars(select(User.email).where(User.email.in_(emails))))
    if taken:
        raise UserError("Already using the site with their own account: " + ", ".join(sorted(taken))
                        + ". They can delete that account and then accept your invitation.")
    existing = {i.email: i for i in db.scalars(select(Invite).where(Invite.email.in_(emails)))}
    other_team = [e for e, i in existing.items() if i.org_id != org.id and not i.used_at]
    if other_team:
        raise UserError("Already invited to another team: " + ", ".join(other_team))
    new = [e for e in emails if e not in existing or existing[e].used_at]
    if not orgs.has_free_seat(db, org, len(new)):
        lim = plans.limits(org)
        raise UserError(f"Your {lim['name']} plan has {lim['seats']} seat(s) and they are all taken. "
                        + ("Upgrade to Pro to add teammates." if lim["plan"] == "free"
                           else "Add seats under Manage billing."))
    for e in new:
        if e in existing:
            db.delete(existing[e])
            db.flush()
        db.add(Invite(email=e, invited_by=user.email, org_id=org.id, note=f"teammate in {org.name}"))
        audit(db, user.email, "team_invite", e, org.name)
    db.commit()
    return {"added": new, "message": "Invited. Tell them to sign in with Google using that address."}


class EmailIn(BaseModel):
    email: str


@router.post("/team/invites/remove")
def remove_invite(body: EmailIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    _public_manager(user)
    i = db.scalar(select(Invite).where(Invite.email == body.email.strip().lower(), Invite.org_id == user.org_id))
    if not i:
        raise UserError("No invitation for that address.")
    db.delete(i)
    db.commit()
    return {"ok": True}


@router.delete("/team/members/{member_id}")
def remove_member(member_id: int, user: User = Depends(active_user), db: Session = Depends(get_db)):
    """The person keeps their account and data, in a new Free team of their own."""
    _public_manager(user)
    m = db.get(User, member_id)
    if not m or m.org_id != user.org_id:
        raise UserError("That person is not in your team.")
    if m.id == user.id:
        raise UserError("You cannot remove yourself. To leave, delete your account in Settings.")
    orgs.new_team(db, m)
    audit(db, user.email, "team_remove", m.email, user.org.name)
    db.commit()
    return {"ok": True}


class CheckoutIn(BaseModel):
    seats: int = 1


@router.post("/billing/checkout")
def checkout(body: CheckoutIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"url": billing.checkout_url(db, user, body.seats)}


@router.post("/billing/portal")
def portal(user: User = Depends(active_user)):
    return {"url": billing.portal_url(user)}
