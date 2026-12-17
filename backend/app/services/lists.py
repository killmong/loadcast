"""A user's do-not-email list and their failed-and-bounced list.

Every address that failed to send because of the address itself, or came back "Undeliverable",
is recorded and taken off the carrier list, so it is never emailed again. A bounce that may be
temporary (a full mailbox) is only taken off after a second one on another day.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import bounces as bn
from ..core.google import READ_SCOPE
from ..core.htmltools import EMAIL_RE
from ..models import (BadEmail, Carrier, Customer, RemovedCarrier, RemovedCustomer, SendLog, Unsubscribe, User,
                      now)
from ..security import UserError


# ------------------------------------------------------------------ do-not-email
def unsubscribes(db: Session, user: User):
    return set(db.scalars(select(Unsubscribe.email).where(Unsubscribe.user_id == user.id)))


def unsubscribe_rows(db: Session, user: User):
    rows = db.scalars(select(Unsubscribe).where(Unsubscribe.user_id == user.id).order_by(Unsubscribe.email))
    return [{"email": u.email, "note": u.note, "added": iso(u.created_at)} for u in rows]


def add_unsubscribes(db: Session, user: User, text, note=""):
    found = {e.lower() for e in EMAIL_RE.findall(text or "")}
    if not found:
        raise UserError("No email addresses found in what you typed.")
    new = sorted(found - unsubscribes(db, user))
    db.add_all([Unsubscribe(user_id=user.id, email=e[:254], note=(note or "")[:200]) for e in new])
    db.flush()
    return new


def remove_unsubscribe(db: Session, user: User, email):
    u = db.scalar(select(Unsubscribe).where(Unsubscribe.user_id == user.id, Unsubscribe.email == (email or "").lower()))
    if not u:
        raise UserError("That address is not on the do-not-email list.")
    db.delete(u)


# ------------------------------------------------------------------ failed and bounced
def iso(dt):
    return dt.isoformat() + "Z" if dt else None


def _local_day(dt):
    return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(get_settings().timezone)).date()


def bad_rows(db: Session, user: User):
    rows = db.scalars(select(BadEmail).where(BadEmail.user_id == user.id).order_by(BadEmail.happened_at.desc()))
    return [{"id": r.id, "date": iso(r.happened_at), "email": r.email, "what": r.what, "reason": r.reason,
             "ports": r.ports, "campaign": r.campaign, "status": r.status, "status_date": iso(r.status_at)}
            for r in rows]


def _merge(rows, entry):
    """Add one failure or bounce unless it is already known. Returns the new row or None."""
    soft = entry.pop("soft", False)
    mine = [r for r in rows if r.email == entry["email"]]
    if any(r.happened_at == entry["happened_at"] for r in mine) or any(r.status == "removed" for r in mine):
        return None  # recorded before, or already off the list
    put_back = max((r.status_at for r in mine if r.status == "put back"), default=datetime.min)
    if entry["happened_at"] <= put_back:
        return None  # happened before the address was put back
    kept = [r for r in mine if r.status == "not removed" and r.happened_at > put_back]
    status = "removed"
    if soft:
        if not kept:
            status = "not removed"
        elif all(_local_day(r.happened_at) == _local_day(entry["happened_at"]) for r in kept):
            return None  # the same temporary problem again on the same day
        else:
            entry["what"] = "Bounced twice, may be temporary"
    row = BadEmail(**entry, status=status, status_at=now())
    if status == "removed":
        for r in kept:
            r.status, r.status_at = "removed", row.status_at
    rows.append(row)
    return row


def _take_off_list(db: Session, user: User, emails):
    """Remove these addresses from the carrier and customer lists, keeping the rows so they can be put back."""
    if not emails:
        return 0
    gone = db.scalars(select(Carrier).where(Carrier.user_id == user.id, Carrier.email.in_(emails))).all()
    for c in gone:
        db.add(RemovedCarrier(user_id=user.id, port=c.port, service=c.service, email=c.email, name=c.name))
        db.delete(c)
    gone_customers = db.scalars(select(Customer).where(Customer.user_id == user.id, Customer.email.in_(emails))).all()
    for c in gone_customers:
        db.add(RemovedCustomer(user_id=user.id, group=c.group, email=c.email, name=c.name, company=c.company,
                               city=c.city))
        db.delete(c)
    return len({c.email for c in gone} | {c.email for c in gone_customers})


def _failure_entries(db: Session, user: User):
    """Sends that Google refused because of the address itself (not sign-in or limit problems)."""
    since = now() - timedelta(days=60)
    for r in db.scalars(select(SendLog).where(SendLog.user_id == user.id, SendLog.status == "failed",
                                              SendLog.at >= since)):
        if bn.BAD_ADDRESS_RE.search(r.detail or ""):
            yield {"happened_at": r.at.replace(microsecond=0), "email": r.email.lower(), "what": "Failed to send",
                   "reason": r.detail[:300], "ports": r.port[:500], "campaign": r.campaign[:300]}


def can_check_bounces(user: User):
    return get_settings().allow_bounce_checking and READ_SCOPE in (user.gmail_scopes or "").split()


def can_read_replies(user: User):
    """Follow-ups can skip people who replied: needs the same inbox permission as bounce checking
    (always on with MAIL_BACKEND=fake, for testing)."""
    return get_settings().mail_backend == "fake" or can_check_bounces(user)


def find_bounces(db: Session, user: User, client, after=None):
    """Read bounce notices and match them to carriers that were emailed in the last 30 days.
    Only messages matching a bounce-notice search are opened; other mail is not read."""
    cutoff = now() - timedelta(days=30)
    sent_rows = db.execute(select(SendLog.email, SendLog.port, SendLog.campaign, SendLog.at)
                           .where(SendLog.user_id == user.id, SendLog.status == "sent", SendLog.at >= cutoff)
                           .order_by(SendLog.at)).all()
    sent, last_campaign = {}, {}
    for email, port, campaign, _ in sent_rows:
        e = email.lower()
        sent.setdefault(e, set()).update(p for p in port.split(" / ") if p)
        last_campaign[e] = campaign
    result = {"checked": 0, "unmatched": 0, "entries": []}
    if not sent_rows:
        return result  # nothing sent recently: nothing to look for
    since = sent_rows[0][3] - timedelta(hours=1)
    if after and after > since:
        since = after
    found = {}
    epoch = since.replace(tzinfo=timezone.utc).timestamp()
    for msg in client.iter_bounce_notices(bn.GMAIL_QUERY, epoch):
        if not bn.is_bounce_notice(msg["subject"], msg["from"]):
            continue
        result["checked"] += 1
        emails = {e.lower() for e in EMAIL_RE.findall(msg["subject"] + "\n" + msg["text"])} & sent.keys()
        if not emails:
            result["unmatched"] += 1
            continue
        reason = bn.bounce_reason(msg["text"], msg["subject"])
        when = datetime.fromtimestamp(msg["date_ms"] / 1000, timezone.utc).replace(tzinfo=None, microsecond=0)
        soft = bn.is_soft(reason)
        for e in emails:
            if e not in found or when > found[e]["happened_at"]:
                found[e] = {"happened_at": when, "email": e, "what": "Bounced, may be temporary" if soft else "Bounced",
                            "reason": reason[:300], "ports": " / ".join(sorted(sent[e]))[:500],
                            "campaign": last_campaign[e][:300], "soft": soft}
    result["entries"] = list(found.values())
    return result


def check_bad_emails(db: Session, user: User, client=None, full=False):
    """Record failed sends (and, with a client allowed to read mail, bounces) and take those
    addresses off the carrier list. full: look again at every notice of the last 30 days."""
    rows = list(db.scalars(select(BadEmail).where(BadEmail.user_id == user.id)))
    before = {r.email for r in rows if r.status == "removed"}
    new = [row for e in _failure_entries(db, user) if (row := _merge(rows, e))]
    bounce = None
    if client is not None and can_check_bounces(user):
        started = now()
        after = None if full or not user.bounce_checked_at else user.bounce_checked_at - timedelta(hours=1)
        bounce = find_bounces(db, user, client, after=after)
        new += [row for e in bounce.pop("entries") if (row := _merge(rows, e))]
        user.bounce_checked_at = started
    for row in new:
        row.user_id = user.id
        db.add(row)
    now_removed = {r.email for r in rows if r.status == "removed"} - before
    removed = _take_off_list(db, user, now_removed)
    db.flush()
    return {"new": len(new), "removed": removed, "bounce": bounce}


def remove_now(db: Session, user: User, email):
    """Take an address that bounced in a way that may be temporary off the carrier list anyway."""
    email = (email or "").strip().lower()
    mine = db.scalars(select(BadEmail).where(BadEmail.user_id == user.id, BadEmail.email == email,
                                             BadEmail.status == "not removed")).all()
    if not mine:
        raise UserError("That address is not waiting for a decision.")
    for r in mine:
        r.status, r.status_at = "removed", now()
    return _take_off_list(db, user, {email})


def put_back(db: Session, user: User, email):
    """Put a removed address back on the carrier list (under the ports and services it had) and on the
    customer list (in the groups it was in)."""
    email = (email or "").strip().lower()
    mine = db.scalars(select(BadEmail).where(BadEmail.user_id == user.id, BadEmail.email == email,
                                             BadEmail.status == "removed")).all()
    if not mine:
        raise UserError("That address is not removed.")
    saved = db.scalars(select(RemovedCarrier).where(RemovedCarrier.user_id == user.id,
                                                    RemovedCarrier.email == email)).all()
    have = set(db.execute(select(Carrier.port, Carrier.service).where(Carrier.user_id == user.id,
                                                                      Carrier.email == email)).all())
    ports = set()
    for s in saved:
        if (s.port, s.service) not in have:
            have.add((s.port, s.service))
            db.add(Carrier(user_id=user.id, port=s.port, service=s.service, email=email, name=s.name))
            ports.add(s.port)
        db.delete(s)
    saved_c = db.scalars(select(RemovedCustomer).where(RemovedCustomer.user_id == user.id,
                                                       RemovedCustomer.email == email)).all()
    groups = set(db.scalars(select(Customer.group).where(Customer.user_id == user.id, Customer.email == email)))
    for s in saved_c:
        if s.group not in groups:
            groups.add(s.group)
            db.add(Customer(user_id=user.id, group=s.group, email=email, name=s.name, company=s.company, city=s.city))
            ports.add(s.group)
        db.delete(s)
    stamp = now()
    for r in mine:
        r.status, r.status_at = "put back", stamp
    db.flush()
    return sorted(ports)
