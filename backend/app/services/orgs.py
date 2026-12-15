"""Teams (organizations): who belongs to which, seats, and what happens when people leave."""
import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Invite, Organization, User
from ..security import UserError
from . import plans

log = logging.getLogger("sgrmailer.orgs")


def default_org(db: Session) -> Organization:
    """Private mode: the one company everybody belongs to."""
    s = get_settings()
    org = db.scalar(select(Organization).where(Organization.plan == "internal").order_by(Organization.id))
    if org is None:
        org = Organization(name=s.operator_name, postal_address=s.company_address, plan="internal", seats=0)
        db.add(org)
        db.flush()
    elif not org.postal_address and s.company_address:
        org.postal_address = s.company_address
    return org


def new_team(db: Session, user: User) -> Organization:
    org = Organization(name=(user.name or user.email.split("@")[0])[:150] + "'s team", plan="free", seats=1)
    db.add(org)
    db.flush()
    user.org_id, user.org_role = org.id, "owner"
    user.org = org
    return org


def join_company(db: Session, user: User):
    """Public mode: a verified company account (ALLOWED_DOMAINS, e.g. sgrlogistics.us) or a site admin
    (ADMIN_EMAILS) works in the
    one company team on the Company plan: no billing, no seat limit, the server's MAX_DAILY_CAP.
    A company account still on a Free team of its own moves over; its empty Free team is deleted.
    A paid (Pro) team is never left behind automatically."""
    org = user.org
    if org is not None and (org.plan == "internal" or plans.current(org) == "pro"):
        return
    company = default_org(db)
    old = org
    user.org_id, user.org_role, user.org = company.id, "member", company
    db.flush()
    if old is not None and not members(db, old) and not open_invites(db, old):
        db.delete(old)


def attach(db: Session, user: User):
    """Give a user without a team the right one."""
    if user.org_id:
        return
    if get_settings().public:
        new_team(db, user)
    else:
        org = default_org(db)
        user.org_id, user.org_role, user.org = org.id, "member", org


def ensure_all(db: Session):
    """At start-up: users from before teams existed (or from the other mode) get a team."""
    if not get_settings().public:
        default_org(db)
    for u in db.scalars(select(User).where(User.org_id.is_(None))).all():
        attach(db, u)
    db.commit()


def members(db: Session, org: Organization):
    return db.scalars(select(User).where(User.org_id == org.id).order_by(User.org_role != "owner", User.email)).all()


def open_invites(db: Session, org: Organization):
    return db.scalars(select(Invite).where(Invite.org_id == org.id, Invite.used_at.is_(None))
                      .order_by(Invite.created_at)).all()


def seats_used(db: Session, org: Organization):
    n = db.scalar(select(func.count()).select_from(User).where(User.org_id == org.id)) or 0
    return n + len(open_invites(db, org))


def has_free_seat(db: Session, org: Organization, extra=1):
    seats = plans.limits(org)["seats"]
    return seats is None or seats_used(db, org) + extra <= seats


def can_manage(user: User):
    """Team owners manage their team. Site admins manage the one company (private mode, and the
    Company team of verified company accounts in public mode)."""
    return user.org_role == "owner" or (user.is_admin and (
        not get_settings().public or (user.org is not None and user.org.plan == "internal")))


def require_manager(user: User):
    if not can_manage(user):
        raise UserError("Only the team owner can do that.")


def join_from_invite(db: Session, user: User, invite: Invite) -> bool:
    """Public mode: a new user who was invited to a team joins it (the invite holds their seat)."""
    org = db.get(Organization, invite.org_id) if invite and invite.org_id else None
    if not org:
        return False
    user.org_id, user.org_role, user.org = org.id, "member", org
    return True


def leave(db: Session, user: User):
    """Before a user is deleted or removed from a team: an empty paid team is cancelled and deleted;
    if the owner leaves, the longest-standing member becomes the owner."""
    from . import billing  # avoid an import loop
    org = user.org
    if org is None or org.plan == "internal":
        return
    others = [m for m in members(db, org) if m.id != user.id]
    if not others:
        if org.stripe_subscription_id and plans.current(org) == "pro":
            billing.cancel_subscription(org)
        user.org_id, user.org = None, None
        db.flush()
        db.delete(org)
    elif user.org_role == "owner":
        heir = min(others, key=lambda m: m.created_at)
        heir.org_role = "owner"
