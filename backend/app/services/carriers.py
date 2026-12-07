"""A user's carrier list: reading, changing (with undo), uploads and export."""
import csv
import difflib
import io
import re
from collections import Counter

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..core import carrier_import as ci
from ..core.htmltools import EMAIL_RE
from ..models import BadEmail, Carrier, CarrierSnapshot, User
from ..security import UserError

KEEP_SNAPSHOTS = 20
BLOCKED = ("removed",)


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip().casefold()


def load_rows(db: Session, user: User):
    rows = db.execute(select(Carrier.port, Carrier.service, Carrier.email, Carrier.name)
                      .where(Carrier.user_id == user.id).order_by(Carrier.id)).all()
    return [{"port": p, "service": s, "email": e, "name": n} for p, s, e, n in rows]


def blocked_emails(db: Session, user: User):
    """Addresses taken off the list because they failed or bounced."""
    return set(db.scalars(select(BadEmail.email).where(BadEmail.user_id == user.id,
                                                       BadEmail.status.in_(BLOCKED))))


def summary(rows):
    return {"rows": len(rows), "unique_emails": len({r["email"] for r in rows}),
            "ports": len({r["port"] for r in rows})}


def port_counts(rows):
    unique = Counter(port for port, _ in {(r["port"], r["email"]) for r in rows})
    return [{"name": p, "count": unique[p]} for p in sorted(unique, key=str.casefold)]


def service_counts(rows, port):
    mine = [r for r in rows if r["port"] == port]
    return [{"name": s, "count": n} for s, n in Counter(r["service"] for r in mine).most_common()]


def resolve_port(wanted, all_ports):
    exact = [p for p in all_ports if norm(p) == norm(wanted)]
    if exact:
        return exact[0]
    partial = [p for p in all_ports if norm(wanted) and norm(wanted) in norm(p)]
    if len(partial) == 1:
        return partial[0]
    if partial:
        raise UserError(f'"{wanted}" matches several ports: ' + "; ".join(partial) + ". Use the full name.")
    if not (wanted or "").strip():
        raise UserError("Choose a port.")
    close = difflib.get_close_matches(wanted, all_ports, n=5, cutoff=0.5)
    raise UserError(f'No port called "{wanted}".' + (" Did you mean: " + "; ".join(close) + "?" if close else ""))


def resolve_services(wanted, available):
    chosen = []
    for w in (s for s in wanted or [] if s and s.strip()):  # none = all services
        match = [s for s in available if norm(s) == norm(w)]
        if not match:
            raise UserError(f'No service "{w}" at the chosen port. Available: ' + ", ".join(available))
        chosen.append(match[0])
    return list(dict.fromkeys(chosen))


def build_recipients(rows, ports, services):
    """One entry per unique email address, with every port/service it was listed under."""
    recips = {}
    for r in rows:
        if r["port"] in ports and (not services or r["service"] in services):
            rec = recips.setdefault(r["email"], {"email": r["email"], "name": "", "ports": [], "services": []})
            if r["name"] and not rec["name"]:
                rec["name"] = r["name"]
            for key, val in (("ports", r["port"]), ("services", r["service"])):
                if val not in rec[key]:
                    rec[key].append(val)
    return list(recips.values())


# ------------------------------------------------------------------ changes
def _snapshot(db: Session, user: User, reason: str):
    db.add(CarrierSnapshot(user_id=user.id, reason=reason, rows=load_rows(db, user)))
    db.flush()
    old = db.scalars(select(CarrierSnapshot.id).where(CarrierSnapshot.user_id == user.id)
                     .order_by(CarrierSnapshot.id.desc()).offset(KEEP_SNAPSHOTS)).all()
    if old:
        db.execute(delete(CarrierSnapshot).where(CarrierSnapshot.id.in_(old)))


def write_rows(db: Session, user: User, records, reason="", snapshot=True):
    """Replace the whole list with records (already de-duplicated)."""
    if snapshot:
        _snapshot(db, user, reason)
    db.execute(delete(Carrier).where(Carrier.user_id == user.id))
    db.add_all([Carrier(user_id=user.id, port=r["port"][:200], service=(r["service"] or "General")[:200],
                        email=r["email"].lower()[:254], name=(r.get("name") or "")[:200]) for r in records])
    db.flush()


def undo(db: Session, user: User):
    snap = db.scalars(select(CarrierSnapshot).where(CarrierSnapshot.user_id == user.id)
                      .order_by(CarrierSnapshot.id.desc()).limit(1)).first()
    if not snap:
        raise UserError("There is no earlier version to go back to.")
    write_rows(db, user, snap.rows, snapshot=False)
    db.delete(snap)
    return snap


def can_undo(db: Session, user: User):
    return db.scalar(select(CarrierSnapshot.id).where(CarrierSnapshot.user_id == user.id).limit(1)) is not None


def check_upload(db: Session, user: User, filename, raw, port=""):
    """Read an uploaded file and compare it with the current list. Returns (records, summary)."""
    try:
        records, s = ci.read_file(filename, raw, port)
    except ci.ListError as e:
        raise UserError(str(e)) from None
    current = load_rows(db, user)
    have = {(r["port"].casefold(), r["service"].casefold(), r["email"]) for r in current}
    known_ports = {r["port"].casefold() for r in current}
    bad = blocked_emails(db, user)
    s.update({
        "filename": filename, "port": port,
        "new_rows": sum(1 for r in records if (r["port"].casefold(), r["service"].casefold(), r["email"]) not in have),
        "new_ports": [x["name"] for x in s["port_list"] if x["name"].casefold() not in known_ports],
        "current": summary(current),
        "excluded": len({r["email"] for r in records if r["email"] in bad}),
    })
    return records, s


def apply_upload(db: Session, user: User, records, mode):
    if not records:
        raise UserError("Type the port these carriers are for first.")
    kept, left_out = ci.drop_excluded(records, blocked_emails(db, user))
    if not kept:
        raise UserError("Every address in that file failed or bounced before.")
    if mode == "replace":
        new = ci.merge([], kept)
        write_rows(db, user, new, reason="Replaced the list from a file")
    elif mode == "add":
        new = ci.merge(load_rows(db, user), kept)
        write_rows(db, user, new, reason="Added carriers from a file")
    else:
        raise UserError("Choose add or replace.")
    return {**summary(new), "excluded": len({r["email"] for r in left_out})}


def add_one(db: Session, user: User, email, port, service="", name=""):
    email = (email or "").strip().strip("<>").lower()
    port = ci.clean_port(port or "")
    service = ci.clean_label(service or "") or ci.DEFAULT_SERVICE
    name = ci.clean_label(name or "")
    if not EMAIL_RE.fullmatch(email):
        raise UserError("Type a valid email address.")
    if not port:
        raise UserError("Type or choose the port this carrier serves.")
    if email in blocked_emails(db, user):
        raise UserError(f"{email} failed or bounced before. Put it back on the Bounced page first.")
    current = load_rows(db, user)
    # use the existing spelling of a port/service, so "savannah, ga" joins "Savannah, GA"
    ports = {r["port"].casefold(): r["port"] for r in current}
    services = {r["service"].casefold(): r["service"] for r in current}
    port, service = ports.get(port.casefold(), port), services.get(service.casefold(), service)
    if any((r["port"], r["service"], r["email"]) == (port, service, email) for r in current):
        raise UserError(f"{email} is already listed under {port} / {service}.")
    _snapshot(db, user, f"Added {email}")
    db.add(Carrier(user_id=user.id, port=port, service=service, email=email, name=name))
    db.flush()
    return f"Added {email} to {port} ({service})."


def remove_one(db: Session, user: User, email, port=None):
    email = (email or "").strip().lower()
    q = delete(Carrier).where(Carrier.user_id == user.id, Carrier.email == email)
    if port:
        q = q.where(Carrier.port == port)
    _snapshot(db, user, f"Removed {email}")
    n = db.execute(q).rowcount
    if not n:
        raise UserError(f"{email} is not on your list.")
    return n


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=ci.FIELDS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: _safe_cell(r.get(k, "")) for k in ci.FIELDS})
    return "﻿" + buf.getvalue()


def _safe_cell(text):
    """No spreadsheet formulas in exported cells."""
    text = str(text or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


EXAMPLE_CSV = ("﻿port,service,email,name\r\n"
               "\"Savannah, GA\",Hazmat,dispatch@example-carrier.com,ABC Trucking\r\n"
               "\"Savannah, GA\",Overweight,rates@example-carrier.com,ABC Trucking\r\n"
               "\"Charleston, SC\",General,ops@another-carrier.com,\r\n")
