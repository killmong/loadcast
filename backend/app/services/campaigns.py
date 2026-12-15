"""Working out who gets which email (without sending), test emails and the sending history."""
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.templating import optional_fields, render_email, template_fields, template_problems, check_text
from ..models import BadEmail, SendLog, Upload, User, now
from ..security import UserError
from . import carriers as cr
from . import lists, plans
from . import unsubscribe as unsub_links
from . import templates as tp


def day_start_utc():
    """Midnight today, in the configured time zone, as naive UTC."""
    tz = ZoneInfo(get_settings().timezone)
    local_midnight = datetime.combine(datetime.now(tz).date(), dtime.min, tzinfo=tz)
    return local_midnight.astimezone(timezone.utc).replace(tzinfo=None)


def sent_today(db: Session, user: User):
    return db.scalar(select(func.count()).select_from(SendLog).where(
        SendLog.user_id == user.id, SendLog.status == "sent", SendLog.at >= day_start_utc())) or 0


def uploads(db: Session, user: User, ids):
    ids = [i for i in ids or [] if isinstance(i, str)]
    if not ids:
        return []
    rows = db.scalars(select(Upload).where(Upload.user_id == user.id, Upload.id.in_(ids))).all()
    if len(rows) != len(set(ids)):
        raise UserError("An attached file is no longer available. Attach it again.")
    return [(u.name, u.data) for u in rows]


def purge_old_uploads(db: Session):
    db.execute(delete(Upload).where(Upload.created_at < now() - timedelta(days=1)))


def plan_campaign(db: Session, user: User, port, service_names, template_name, campaign=None, limit=None,
                  values=None, include_signature=True, upload_ids=(), resend=False, subject=""):
    """resend: also email carriers already emailed in this campaign (the do-not-email list still applies).
    subject: typed on the Send page for this send only; empty = the template's subject. It may use the
    template's {fields} too. With an own subject, the shipment details in the body become optional: a line
    whose detail is left empty is left out of the email (details used in the subject itself are still needed)."""
    rows = cr.load_rows(db, user)
    if not rows:
        raise UserError("Your carrier list is empty. Add carriers on the Carrier list page first.")
    port = cr.resolve_port(port, sorted({r["port"] for r in rows}))
    services = cr.resolve_services(service_names, sorted({r["service"] for r in rows if r["port"] == port}))
    t = tp.get_template(db, user, template_name)
    subject_tpl = " ".join((subject or "").split()) or t.subject
    if len(subject_tpl) > 500:
        raise UserError("The subject is too long (500 characters at most).")
    fields = template_fields(t.body, subject_tpl)
    optional = optional_fields(t.body, subject_tpl)
    values = {k: " ".join(str(v).split())[:500] for k, v in (values or {}).items() if k in fields}
    body_tpl = t.body
    if (subject or "").strip():
        in_subject = set(template_fields(subject_tpl))
        skip = [f for f in fields if f not in in_subject and f not in optional and not values.get(f)]
        optional = set(optional) | {f for f in fields if f not in in_subject}
        for f in skip:  # {equipment} -> {equipment|}: its line is left out when empty
            body_tpl = body_tpl.replace("{" + f + "}", "{" + f + "|}")
    detail = " / ".join(values[f] for f in fields if values.get(f))
    campaign = ((campaign or "").strip() or " | ".join(x for x in (t.name, port, detail[:90]) if x))[:300]
    recips = cr.build_recipients(rows, [port], services)
    if not recips:
        raise UserError("No emails found for that port and service.")
    signature = user.signature if include_signature else ""
    files = [(f.name, f.data) for f in t.files] + uploads(db, user, upload_ids)

    unsub = lists.unsubscribes(db, user)
    bad = cr.blocked_emails(db, user)
    already = set(db.scalars(select(SendLog.email).where(SendLog.user_id == user.id, SendLog.campaign == campaign,
                                                         SendLog.status == "sent")))
    today = sent_today(db, user)
    cap = plans.effective_cap(user)
    room = max(cap - today, 0)
    try:
        limit = room if limit in (None, "") else min(room, max(int(limit), 0))
    except (TypeError, ValueError):
        raise UserError("'Most emails this time' must be a number.") from None

    status, todo = {}, []
    for rec in recips:
        if rec["email"] in unsub:
            status[rec["email"]] = "skip: on do-not-email list"
        elif rec["email"] in bad:
            status[rec["email"]] = "skip: failed or bounced before"
        elif rec["email"] in already and not resend:
            status[rec["email"]] = "skip: already sent in this campaign"
        else:
            todo.append(rec)
    for i, rec in enumerate(todo):
        again = " again" if rec["email"] in already else ""
        status[rec["email"]] = ("will send" + again if i < limit else
                                "later: daily limit reached" if i >= room else "later: beyond limit")
    batch = todo[:limit]
    sample = batch[0] if batch else recips[0]
    company, address = footer_identity(user)
    first = render_email(subject_tpl, body_tpl, sample, values, signature,
                         unsub_links.footer(company, address, unsub_links.link(user.id, sample["email"])))
    picture_bytes = sum(len(i["b64"]) * 3 // 4 for i in first["inline"])
    if sum(len(d) for _, d in files) + picture_bytes > tp.MAX_ATTACH_BYTES:
        raise UserError("Attachments and pictures must add up to 3 MB or less per email.")
    return {
        "campaign": campaign, "resend": bool(resend), "port": port, "services": services,
        "template": {"name": t.name, "subject": subject_tpl, "body": body_tpl},
        "fields": fields, "values": values, "signature": signature, "attachments": files,
        "recips": recips, "todo": todo, "batch": batch, "status": status,
        "n_unsub": sum(1 for r in recips if r["email"] in unsub),
        "n_bad": sum(1 for r in recips if r["email"] in bad and r["email"] not in unsub),
        "n_done": sum(1 for r in recips if r["email"] in already and r["email"] not in unsub | bad),
        "sent_today": today, "cap": cap, "delay": user.delay_seconds,
        "user_id": user.id, "company": company, "address": address,
        "sample_email": first, "sample_to": sample["email"],
        "problems": template_problems(first["subject"], check_text(first, signature),
                                      [f for f in fields if f not in optional], values)
        + sending_blocks(db, user, address),
    }


def footer_identity(user: User):
    """Name and postal address at the bottom of every email: the ones typed in Settings > Company details,
    or the server's (OPERATOR_NAME and COMPANY_ADDRESS / OPERATOR_ADDRESS) when none is typed."""
    org, s = user.org, get_settings()
    if org and (org.postal_address or "").strip():
        return org.name or s.footer_name, org.postal_address.strip()
    return s.footer_name, s.footer_address


def sending_blocks(db: Session, user: User, address):
    """Reasons this user may not send right now, whatever the campaign."""
    out = []
    if not (address or "").strip():
        out.append("Add your company's mailing address in Settings > Company details. "
                   "The law (CAN-SPAM) requires it at the bottom of every email.")
    since = now() - timedelta(days=7)
    sent = db.scalar(select(func.count()).select_from(SendLog).where(
        SendLog.user_id == user.id, SendLog.status == "sent", SendLog.at >= since)) or 0
    bad = db.scalar(select(func.count()).select_from(BadEmail).where(
        BadEmail.user_id == user.id, BadEmail.happened_at >= since)) or 0
    if sent >= 50 and bad / sent > get_settings().max_bad_rate:
        out.append(f"Sending is paused: {bad} of the {sent} addresses you emailed in the last 7 days failed or "
                   "bounced. Too many bad addresses gets Gmail accounts blocked. Clean up your carrier list, "
                   "then try again after the oldest of them are more than 7 days old, or contact support.")
    return out


def preview_json(plan):
    n = len(plan["batch"])
    return {
        "campaign": plan["campaign"], "port": plan["port"], "services": plan["services"],
        "template": plan["template"]["name"], "resend": plan["resend"],
        "total": len(plan["recips"]), "will_send": n, "later": len(plan["todo"]) - n,
        "n_unsub": plan["n_unsub"], "n_bad": plan["n_bad"], "n_done": plan["n_done"],
        "sent_today": plan["sent_today"], "cap": plan["cap"],
        "minutes": round(max(n - 1, 0) * plan["delay"] / 60, 1),
        "subject": plan["sample_email"]["subject"], "preview_html": plan["sample_email"]["preview"],
        "sample_to": plan["sample_to"], "attachments": [name for name, _ in plan["attachments"]],
        "problems": plan["problems"],
        "recipients": [{"email": r["email"], "name": r["name"], "ports": " / ".join(r["ports"]),
                        "services": ", ".join(r["services"]), "status": plan["status"][r["email"]]}
                       for r in plan["recips"]],
    }


def send_one(client, plan, rec, to=None, subject_prefix=""):
    t = plan["template"]
    to_addr = to or rec["email"]
    footer = unsub_links.footer(plan["company"], plan["address"], unsub_links.link(plan["user_id"], to_addr))
    e = render_email(t["subject"], t["body"], rec, plan["values"], plan["signature"], footer)
    client.send_mail(to_addr, subject_prefix + e["subject"], e["body"], to_name="" if to else rec["name"],
                     attachments=plan["attachments"], inline=e["inline"],
                     headers=unsub_links.headers(plan["user_id"], to_addr))


def send_test(client, plan, to):
    sample = next(r for r in plan["recips"] if r["email"] == plan["sample_to"])
    send_one(client, plan, sample, to=to, subject_prefix="[TEST] ")


def history(db: Session, user: User, limit=200):
    q = (select(SendLog.campaign,
                func.sum(case((SendLog.status == "sent", 1), else_=0)),
                func.sum(case((SendLog.status == "failed", 1), else_=0)),
                func.min(SendLog.at), func.max(SendLog.at))
         .where(SendLog.user_id == user.id).group_by(SendLog.campaign)
         .order_by(func.max(SendLog.at).desc()).limit(limit))
    return [{"campaign": c, "sent": int(s or 0), "failed": int(f or 0), "first": lists.iso(a), "last": lists.iso(b)}
            for c, s, f, a, b in db.execute(q)]


def campaign_rows(db: Session, user: User, campaign):
    rows = db.scalars(select(SendLog).where(SendLog.user_id == user.id, SendLog.campaign == campaign)
                      .order_by(SendLog.at))
    return [{"at": lists.iso(r.at), "email": r.email, "port": r.port, "services": r.services,
             "status": r.status, "detail": r.detail} for r in rows]

