"""A user's customer list: groups of customer contacts, with undo, uploads and export."""
import csv
import io
from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import customer_import as ci
from ..core.carrier_import import ListError
from ..core.htmltools import EMAIL_RE
from ..models import Customer, CustomerSnapshot, User
from ..security import UserError
from . import lists
from .carriers import _safe_cell, blocked_emails, norm

KEEP_SNAPSHOTS = 20
SERVICE = "Customer"  # what a customer is listed under in the sending history


def load_rows(db: Session, user: User):
    rows = db.execute(select(Customer.group, Customer.email, Customer.name, Customer.company, Customer.city)
                      .where(Customer.user_id == user.id).order_by(Customer.id)).all()
    return [{"group": g, "email": e, "name": n, "company": c, "city": t} for g, e, n, c, t in rows]


def summary(rows):
    by_group = defaultdict(set)
    for r in rows:
        by_group[r["group"]].add(r["email"])
    return {"rows": len(rows), "unique_emails": len({r["email"] for r in rows}), "groups": len(by_group)}


def group_counts(rows):
    by_group = defaultdict(set)
    for r in rows:
        by_group[r["group"]].add(r["email"])
    return [{"name": g, "count": len(e)} for g, e in sorted(by_group.items(), key=lambda x: x[0].casefold())]


def resolve_groups(wanted, available):
    chosen = []
    for w in (g for g in wanted or [] if g and g.strip()):
        match = [g for g in available if norm(g) == norm(w)]
        if not match:
            raise UserError(f'No customer group called "{w}".')
        chosen.append(match[0])
    if not chosen:
        raise UserError("Tick at least one customer group.")
    return list(dict.fromkeys(chosen))


def build_recipients(rows, groups):
    """One entry per unique address in the chosen groups, shaped like a carrier recipient (the group stands
    where the port is), with the contact details templates can use."""
    recips = {}
    for r in rows:
        if r["group"] not in groups:
            continue
        rec = recips.setdefault(r["email"], {"email": r["email"], "name": "", "first_name": "", "company": "",
                                             "city": "", "ports": [], "services": [SERVICE]})
        for k in ("name", "company", "city"):
            if r[k] and not rec[k]:
                rec[k] = r[k]
        rec["first_name"] = rec["first_name"] or ci.first_name(rec["name"])
        if r["group"] not in rec["ports"]:
            rec["ports"].append(r["group"])
    return list(recips.values())


# ------------------------------------------------------------------ changes
def _snapshot(db: Session, user: User, reason: str):
    db.add(CustomerSnapshot(user_id=user.id, reason=reason, rows=load_rows(db, user)))
    db.flush()
    old = db.scalars(select(CustomerSnapshot.id).where(CustomerSnapshot.user_id == user.id)
                     .order_by(CustomerSnapshot.id.desc()).offset(KEEP_SNAPSHOTS)).all()
    if old:
        db.execute(delete(CustomerSnapshot).where(CustomerSnapshot.id.in_(old)))


def _row(user, r):
    return Customer(user_id=user.id, group=r["group"][:60], email=r["email"].lower()[:254],
                    name=(r.get("name") or "")[:200], company=(r.get("company") or "")[:200],
                    city=(r.get("city") or "")[:60])


def write_rows(db: Session, user: User, records, reason="", snapshot=True):
    """Replace the whole list with records (already de-duplicated)."""
    if snapshot:
        _snapshot(db, user, reason)
    db.execute(delete(Customer).where(Customer.user_id == user.id))
    db.add_all([_row(user, r) for r in records])
    db.flush()


def undo(db: Session, user: User):
    snap = db.scalars(select(CustomerSnapshot).where(CustomerSnapshot.user_id == user.id)
                      .order_by(CustomerSnapshot.id.desc()).limit(1)).first()
    if not snap:
        raise UserError("There is no earlier version to go back to.")
    write_rows(db, user, snap.rows, snapshot=False)
    db.delete(snap)
    return snap


def can_undo(db: Session, user: User):
    return db.scalar(select(CustomerSnapshot.id).where(CustomerSnapshot.user_id == user.id).limit(1)) is not None


def read_upload(filename, raw):
    try:
        return ci.read_file(filename, raw)
    except ListError as e:
        raise UserError(str(e)) from None


def check_upload(db: Session, user: User, filename, raw):
    """What the screen shows about an uploaded file before anything is saved."""
    found = read_upload(filename, raw)
    current = load_rows(db, user)
    bad = blocked_emails(db, user)
    have = {g["name"].casefold() for g in group_counts(current)}
    out = ci.public(found)
    for s, full in zip(out["sheets"], found["sheets"]):
        s["excluded"] = sum(1 for r in full["records"] if r["email"] in bad)
        s["exists"] = s["group"].casefold() in have
    return {**out, "filename": filename, "current": summary(current)}


def apply_upload(db: Session, user: User, filename, raw, choices, mode, add_dnd=True):
    """choices: [{"sheet", "group", "on"}]. mode: add | replace. add_dnd: put rows marked DND on the
    do-not-email list. Addresses that failed or bounced before are left out."""
    found = read_upload(filename, raw)
    try:
        records, dnd = ci.records_from(found, choices)
    except ListError as e:
        raise UserError(str(e)) from None
    bad = blocked_emails(db, user)
    kept = [r for r in records if r["email"] not in bad]
    if not kept:
        raise UserError("Every address in the ticked sheets failed or bounced before.")
    was_empty = not load_rows(db, user)
    if mode == "replace":
        new = ci.merge([], kept)
        write_rows(db, user, new, reason="Replaced the customer list from a file")
    elif mode == "add":
        new = ci.merge(load_rows(db, user), kept)
        write_rows(db, user, new, reason="Added customers from a file")
    else:
        raise UserError("Choose add or replace.")
    added_dnd = lists.add_unsubscribes(db, user, "\n".join(sorted(dnd)), note="marked DND in customer file") \
        if add_dnd and dnd else []
    return {**summary(new), "excluded": len({r["email"] for r in records if r["email"] in bad}),
            "dnd": len(added_dnd), "first_time": was_empty}


def add_one(db: Session, user: User, email, group, name="", company="", city=""):
    email = (email or "").strip().strip("<>").lower()
    group = ci.one_line(group)[:60]
    if not EMAIL_RE.fullmatch(email):
        raise UserError("Type a valid email address.")
    if not group:
        raise UserError("Type or choose the group this customer belongs to.")
    if email in blocked_emails(db, user):
        raise UserError(f"{email} failed or bounced before. Put it back on the Bounced page first.")
    current = load_rows(db, user)
    groups = {r["group"].casefold(): r["group"] for r in current}
    group = groups.get(group.casefold(), group)  # "key accounts" joins "Key Accounts"
    if any((r["group"], r["email"]) == (group, email) for r in current):
        raise UserError(f"{email} is already in {group}.")
    _snapshot(db, user, f"Added {email}")
    db.add(_row(user, {"group": group, "email": email, "name": ci.one_line(name), "company": ci.one_line(company),
                       "city": ci.one_line(city)}))
    db.flush()
    return f"Added {email} to {group}."


def remove_one(db: Session, user: User, email, group=None):
    email = (email or "").strip().lower()
    q = delete(Customer).where(Customer.user_id == user.id, Customer.email == email)
    if group:
        q = q.where(Customer.group == group)
    _snapshot(db, user, f"Removed {email}")
    n = db.execute(q).rowcount
    if not n:
        raise UserError(f"{email} is not on your customer list.")
    return n


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ci.FIELDS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: _safe_cell(r.get(k, "")) if k != "email" else r["email"] for k in ci.FIELDS})
    return "﻿" + buf.getvalue()


EXAMPLE_CSV = ("﻿Company,Contact name,Email,City\r\n"
               "Acme Imports LLC,Jane Smith,jane.smith@acme-imports.example,\"Atlanta, GA\"\r\n"
               "Blue Harbor Trading,,orders@blueharbor.example,Savannah\r\n"
               "Delta Foods,Raj Patel,raj@deltafoods.example,DND\r\n")
