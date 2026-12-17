"""The JSON API used by the web pages. Every route works on the signed-in user's own data only."""
import json
import secrets
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core import google
from ..core.templating import field_info
from ..db import get_db
from ..models import SendJob, Upload, User
from ..security import UserError, active_user, any_user, audit, csrf_token
from ..services import campaigns, carriers as cr, customers as cu, lists, mailbox, orgs, plans, sender, templates as tp

router = APIRouter(prefix="/api")
MAX_UPLOAD = 10 * 1024 * 1024


async def read_upload(f: UploadFile, limit=MAX_UPLOAD):
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise UserError(f"That file is too big (over {limit // (1024 * 1024)} MB).")
    return data


# ------------------------------------------------------------------ me
def me_json(db: Session, user: User):
    s = get_settings()
    out = {"email": user.email, "name": user.name, "picture": user.picture, "role": user.role,
           "status": user.status, "request_note": user.request_note}
    if user.status != "active":
        return out
    lim = plans.limits(user.org)
    rows = cr.load_rows(db, user)
    customer_rows = cu.load_rows(db, user)
    job = sender.running_job(db, user)
    out.update({
        "gmail": {"connected": mailbox.is_connected(user), "bounces": lists.can_check_bounces(user),
                  "fake": s.mail_backend == "fake", "bounce_allowed": s.allow_bounce_checking, "connected_at": lists.iso(user.gmail_connected_at)},
        "daily_cap": plans.effective_cap(user), "delay_seconds": user.delay_seconds,
        "max_daily_cap": lim["daily_cap"],
        "org": {"name": user.org.name if user.org else "", "plan": lim["plan"], "plan_name": lim["name"],
                "can_manage": orgs.can_manage(user), "has_address": bool(user.org and user.org.postal_address),
                "postal_address": user.org.postal_address if user.org else "",
                "footer": dict(zip(("name", "address"), campaigns.footer_identity(user)))},
        "sent_today": campaigns.sent_today(db, user),
        "has_signature": bool(user.signature),
        "list": cr.summary(rows), "ports": cr.port_counts(rows), "can_undo": cr.can_undo(db, user),
        "customers": cu.summary(customer_rows), "groups": cu.group_counts(customer_rows),
        "customers_can_undo": cu.can_undo(db, user), "can_read_replies": lists.can_read_replies(user),
        "templates": tp.list_templates(db, user),
        "running_job": sender.job_json(job),
    })
    return out


@router.get("/me")
def get_me(request: Request, user: User = Depends(any_user), db: Session = Depends(get_db)):
    return {"user": me_json(db, user), "csrf": csrf_token(request)}


@router.get("/session")
def get_session(request: Request, db: Session = Depends(get_db)):
    """Whether someone is signed in; never fails, so the page can show the sign-in screen."""
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    s = get_settings()
    return {"user": me_json(db, user) if user else None, "csrf": csrf_token(request),
            "domains": sorted(s.domains), "allow_requests": s.allow_access_requests, "dev_login": s.dev_login,
            "password_login": s.allow_password_login,
            "public": s.public, "billing": s.billing_enabled, "product_name": s.product_name,
            "support_email": s.support_email, "plans": plans.catalog() if s.public else []}


class RequestNote(BaseModel):
    note: str = Field("", max_length=1000)


@router.post("/me/request-note")
def request_note(body: RequestNote, user: User = Depends(any_user), db: Session = Depends(get_db)):
    if user.status != "pending":
        raise UserError("Your access was already decided.")
    user.request_note = body.note.strip()
    db.commit()
    return {"ok": True}


class CompanyIn(BaseModel):
    name: str = Field(..., max_length=200)
    postal_address: str = Field("", max_length=500)


@router.post("/me/company")
def save_company(body: CompanyIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    """The company name and mailing address at the bottom of every email (and on the unsubscribe page)."""
    if not orgs.can_manage(user):
        raise UserError("Only a site admin can change the company details.")
    name = " ".join(body.name.split())
    if not name:
        raise UserError("Type your company name.")
    user.org.name = name
    user.org.postal_address = " ".join(body.postal_address.split())
    audit(db, user.email, "company_details", name)
    db.commit()
    return {"ok": True}


class SettingsIn(BaseModel):
    daily_cap: int
    delay_seconds: float


@router.post("/me/settings")
def save_settings(body: SettingsIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    cap = plans.limits(user.org)["daily_cap"]
    if not 1 <= body.daily_cap <= cap:
        raise UserError(f"Daily limit must be between 1 and {cap:,}.")
    if not 1 <= body.delay_seconds <= 120:
        raise UserError("Pause between emails must be between 1 and 120 seconds.")
    user.daily_cap, user.delay_seconds = body.daily_cap, body.delay_seconds
    db.commit()
    return {"ok": True}


@router.post("/me/gmail/disconnect")
def gmail_disconnect(user: User = Depends(active_user), db: Session = Depends(get_db)):
    if sender.running_job(db, user):
        raise UserError("Stop the send that is running first.")
    tok = mailbox.clear_connection(user)
    if tok:
        google.revoke(tok.get("refresh_token") or tok.get("access_token"))
    audit(db, user.email, "gmail_disconnected", user.email)
    db.commit()
    return {"ok": True}


class SignatureIn(BaseModel):
    body: str = ""


@router.get("/signature")
def get_signature(user: User = Depends(active_user)):
    return {"body": user.signature}


@router.post("/signature")
def save_signature(body: SignatureIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    out = tp.save_signature(user, body.body)
    db.commit()
    return {"body": out}


# ------------------------------------------------------------------ carrier list
@router.get("/carriers/services")
def services(port: str, user: User = Depends(active_user), db: Session = Depends(get_db)):
    rows = cr.load_rows(db, user)
    port = cr.resolve_port(port, sorted({r["port"] for r in rows}))
    return {"port": port, "services": cr.service_counts(rows, port),
            "unique": len({r["email"] for r in rows if r["port"] == port})}


@router.get("/carriers")
def list_carriers(q: str = "", port: str = "", offset: int = 0, limit: int = 100,
                  user: User = Depends(active_user), db: Session = Depends(get_db)):
    rows = cr.load_rows(db, user)
    if port:
        rows = [r for r in rows if r["port"] == port]
    if q.strip():
        n = q.strip().casefold()
        rows = [r for r in rows if any(n in (r[k] or "").casefold() for k in ("email", "name", "port", "service"))]
    limit = max(1, min(limit, 500))
    return {"total": len(rows), "rows": rows[offset:offset + limit],
            "services": sorted({r["service"] for r in cr.load_rows(db, user)}, key=str.casefold)}


@router.get("/carriers/download")
def download(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return Response(cr.to_csv(cr.load_rows(db, user)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="carrier_list.csv"'})


@router.get("/carriers/example")
def example(user: User = Depends(active_user)):
    return Response(cr.EXAMPLE_CSV, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="carrier_list_example.csv"'})


@router.post("/carriers/upload")
async def upload_list(file: UploadFile = File(...), port: str = Form(""),
                      user: User = Depends(active_user), db: Session = Depends(get_db)):
    raw = await read_upload(file)
    name = (file.filename or "list.csv")[-120:]
    _, summary = cr.check_upload(db, user, name, raw, port)
    up = Upload(id=secrets.token_hex(16), user_id=user.id, name=name, data=raw)
    db.add(up)
    campaigns.purge_old_uploads(db)
    db.commit()
    return {"upload_id": up.id, **summary}


class ListCheck(BaseModel):
    upload_id: str
    port: str = ""
    mode: str = ""


def _pending_upload(db, user, upload_id):
    up = db.scalar(select(Upload).where(Upload.id == upload_id, Upload.user_id == user.id))
    if not up:
        raise UserError("That file is no longer available. Choose it again.")
    return up


@router.post("/carriers/check")
def check_list(body: ListCheck, user: User = Depends(active_user), db: Session = Depends(get_db)):
    up = _pending_upload(db, user, body.upload_id)
    _, summary = cr.check_upload(db, user, up.name, up.data, body.port.strip())
    return {"upload_id": up.id, **summary}


@router.post("/carriers/apply")
def apply_list(body: ListCheck, user: User = Depends(active_user), db: Session = Depends(get_db)):
    up = _pending_upload(db, user, body.upload_id)
    records, summary = cr.check_upload(db, user, up.name, up.data, body.port.strip())
    if summary["needs_port"]:
        raise UserError("Type the port these carriers are for first.")
    out = cr.apply_upload(db, user, records, body.mode)
    db.delete(up)
    db.commit()
    return out


class OneCarrier(BaseModel):
    email: str
    port: str
    service: str = ""
    name: str = ""


@router.post("/carriers/add-one")
def add_one(body: OneCarrier, user: User = Depends(active_user), db: Session = Depends(get_db)):
    msg = cr.add_one(db, user, body.email, body.port, body.service, body.name)
    db.commit()
    return {"message": msg}


class RemoveCarrier(BaseModel):
    email: str
    port: str | None = None


@router.post("/carriers/remove")
def remove_one(body: RemoveCarrier, user: User = Depends(active_user), db: Session = Depends(get_db)):
    n = cr.remove_one(db, user, body.email, body.port)
    db.commit()
    return {"removed": n}


@router.post("/carriers/undo")
def undo(user: User = Depends(active_user), db: Session = Depends(get_db)):
    snap = cr.undo(db, user)
    db.commit()
    return {"message": f"Went back to the list as it was before: {snap.reason or 'the last change'}."}


# ------------------------------------------------------------------ customer list
@router.get("/customers")
def list_customers(q: str = "", group: str = "", offset: int = 0, limit: int = 100,
                   user: User = Depends(active_user), db: Session = Depends(get_db)):
    rows = cu.load_rows(db, user)
    if group:
        rows = [r for r in rows if r["group"] == group]
    if q.strip():
        n = q.strip().casefold()
        rows = [r for r in rows if any(n in (r[k] or "").casefold() for k in ("email", "name", "company", "city", "group"))]
    limit = max(1, min(limit, 500))
    return {"total": len(rows), "rows": rows[offset:offset + limit]}


@router.get("/customers/download")
def download_customers(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return Response(cu.to_csv(cu.load_rows(db, user)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="customer_list.csv"'})


@router.get("/customers/example")
def customers_example(user: User = Depends(active_user)):
    return Response(cu.EXAMPLE_CSV, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="customer_list_example.csv"'})


@router.post("/customers/upload")
async def upload_customers(file: UploadFile = File(...), user: User = Depends(active_user),
                           db: Session = Depends(get_db)):
    raw = await read_upload(file)
    name = (file.filename or "customers.csv")[-120:]
    summary = cu.check_upload(db, user, name, raw)
    up = Upload(id=secrets.token_hex(16), user_id=user.id, name=name, data=raw)
    db.add(up)
    campaigns.purge_old_uploads(db)
    db.commit()
    return {"upload_id": up.id, **summary}


class SheetChoice(BaseModel):
    sheet: str
    group: str = ""
    on: bool = False


class CustomersApply(BaseModel):
    upload_id: str
    mode: str
    sheets: list[SheetChoice]
    add_dnd: bool = True


@router.post("/customers/apply")
def apply_customers(body: CustomersApply, user: User = Depends(active_user), db: Session = Depends(get_db)):
    up = _pending_upload(db, user, body.upload_id)
    out = cu.apply_upload(db, user, up.name, up.data, [c.model_dump() for c in body.sheets], body.mode, body.add_dnd)
    if out["first_time"]:
        tp.add_missing_seeds(db, user, ("customer_intro", "customer_follow_up"))
    db.delete(up)
    db.commit()
    return out


class OneCustomer(BaseModel):
    email: str
    group: str
    name: str = ""
    company: str = ""
    city: str = ""


@router.post("/customers/add-one")
def add_customer(body: OneCustomer, user: User = Depends(active_user), db: Session = Depends(get_db)):
    msg = cu.add_one(db, user, body.email, body.group, body.name, body.company, body.city)
    db.commit()
    return {"message": msg}


class RemoveCustomer(BaseModel):
    email: str
    group: str | None = None


@router.post("/customers/remove")
def remove_customer(body: RemoveCustomer, user: User = Depends(active_user), db: Session = Depends(get_db)):
    n = cu.remove_one(db, user, body.email, body.group)
    db.commit()
    return {"removed": n}


@router.post("/customers/undo")
def undo_customers(user: User = Depends(active_user), db: Session = Depends(get_db)):
    snap = cu.undo(db, user)
    db.commit()
    return {"message": f"Went back to the customer list as it was before: {snap.reason or 'the last change'}."}


# ------------------------------------------------------------------ templates
@router.get("/templates")
def templates(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"templates": tp.list_templates(db, user)}


@router.get("/templates/{name}")
def get_template(name: str, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return tp.for_editing(tp.get_template(db, user, name))


class TemplateIn(BaseModel):
    name: str
    subject: str
    body: str
    old_name: str | None = None


@router.post("/templates")
def save_template(body: TemplateIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    t = tp.save_template(db, user, body.name, body.subject, body.body, body.old_name)
    db.commit()
    return tp.for_editing(t)


@router.delete("/templates/{name}")
def delete_template(name: str, user: User = Depends(active_user), db: Session = Depends(get_db)):
    tp.delete_template(db, user, name)
    db.commit()
    return {"ok": True}


@router.post("/templates/{name}/files")
async def add_template_file(name: str, file: UploadFile = File(...), user: User = Depends(active_user),
                            db: Session = Depends(get_db)):
    data = await read_upload(file, tp.MAX_ATTACH_BYTES)
    files = tp.add_file(db, user, name, file.filename, data)
    db.commit()
    return {"files": files}


@router.delete("/templates/{name}/files/{filename}")
def remove_template_file(name: str, filename: str, user: User = Depends(active_user), db: Session = Depends(get_db)):
    files = tp.remove_file(db, user, name, filename)
    db.commit()
    return {"files": files}


class FieldsIn(BaseModel):
    subject: str = ""
    body: str = ""


@router.post("/templates-fields")
def fields(body: FieldsIn, user: User = Depends(active_user)):
    return {"fields": field_info(body.body, body.subject)}


# ------------------------------------------------------------------ sending
@router.post("/attachments")
async def attach(file: UploadFile = File(...), user: User = Depends(active_user), db: Session = Depends(get_db)):
    data = await read_upload(file, tp.MAX_ATTACH_BYTES)
    name = (file.filename or "file")[-120:]
    if not tp.FILE_NAME_RE.match(name):
        raise UserError("That file name cannot be used. Rename the file and try again.")
    up = Upload(id=secrets.token_hex(16), user_id=user.id, name=name, data=data)
    db.add(up)
    db.commit()
    return {"id": up.id, "name": name, "size": len(data)}


class FollowUpIn(BaseModel):
    campaign: str
    days: int = 3
    skip_replied: bool = True


class SendIn(BaseModel):
    audience: str = "carriers"   # carriers | customers | follow_up
    port: str = ""
    services: list[str] = []
    groups: list[str] = []       # customers
    follow_up: FollowUpIn | None = None
    template: str
    subject: str = ""          # empty = the template's subject
    campaign: str = ""
    limit: int | None = None
    values: dict[str, Any] = {}
    signature: bool = True
    attachments: list[str] = []
    resend: bool = False
    test_to: str = ""


def _plan(db, user, b: SendIn):
    return campaigns.plan_campaign(db, user, b.port, b.services, b.template, b.campaign, b.limit, b.values,
                                   b.signature, b.attachments, b.resend, subject=b.subject, audience=b.audience,
                                   groups=b.groups, follow_up=b.follow_up.model_dump() if b.follow_up else None)


def _remember_values(db, user, b: SendIn, plan):
    user.last_values = {**(user.last_values or {}), plan["template"]["name"]: plan["values"]}
    db.commit()


@router.post("/send/preview")
def preview(body: SendIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return campaigns.preview_json(_plan(db, user, body))


@router.post("/send/test")
def send_test(body: SendIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    plan = _plan(db, user, body)
    to = (body.test_to or user.email).strip()
    if to.lower() != user.email:
        raise UserError("Test emails go to your own address only.")
    try:
        campaigns.send_test(mailbox.make_client(user), plan, to)
    except google.AuthError as e:
        raise UserError(str(e)) from None
    except (google.SendError, OSError) as e:
        raise UserError(f"The test email could not be sent: {e}") from None
    return {"message": f"Test email sent to {to}. Check your inbox."}


@router.post("/send/start")
def start(body: SendIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    plan = _plan(db, user, body)
    if plan["problems"]:
        raise UserError("Fix these first: " + " ".join(plan["problems"]))
    try:
        job = sender.start(db, user, plan)
    except google.AuthError as e:
        raise UserError(str(e)) from None
    _remember_values(db, user, body, plan)
    return sender.job_json(job)


@router.get("/send/job")
def job(job_id: int | None = None, user: User = Depends(active_user), db: Session = Depends(get_db)):
    q = select(SendJob).where(SendJob.user_id == user.id)
    q = q.where(SendJob.id == job_id) if job_id else q.order_by(SendJob.id.desc())
    return {"job": sender.job_json(db.scalars(q.limit(1)).first())}


@router.post("/send/stop")
def stop(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return sender.job_json(sender.request_stop(db, user))


@router.get("/send/last-values")
def last_values(template: str, user: User = Depends(active_user)):
    return {"values": (user.last_values or {}).get(template, {})}


# ------------------------------------------------------------------ history
@router.get("/history")
def history(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"campaigns": campaigns.history(db, user), "sent_today": campaigns.sent_today(db, user),
            "cap": plans.effective_cap(user)}


@router.get("/history/campaign")
def campaign_detail(name: str, user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"rows": campaigns.campaign_rows(db, user, name)}


# ------------------------------------------------------------------ do-not-email, bounced
@router.get("/lists")
def get_lists(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return {"unsubscribes": lists.unsubscribe_rows(db, user), "bad": lists.bad_rows(db, user),
            "can_check_bounces": lists.can_check_bounces(user),
            "bounce_checked_at": lists.iso(user.bounce_checked_at)}


class TextIn(BaseModel):
    text: str = ""
    note: str = ""


@router.post("/lists/unsubscribes")
def add_unsub(body: TextIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    new = lists.add_unsubscribes(db, user, body.text, body.note)
    db.commit()
    return {"added": new}


class EmailIn(BaseModel):
    email: str


@router.post("/lists/unsubscribes/remove")
def remove_unsub(body: EmailIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    lists.remove_unsubscribe(db, user, body.email)
    db.commit()
    return {"ok": True}


class CheckIn(BaseModel):
    full: bool = False


@router.post("/lists/check")
def check_bad(body: CheckIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    client = None
    if lists.can_check_bounces(user):
        client = mailbox.make_client(user)
    try:
        out = lists.check_bad_emails(db, user, client, full=body.full)
    except google.AuthError as e:
        raise UserError(str(e)) from None
    except (google.SendError, OSError) as e:
        raise UserError(f"Could not read your inbox: {e}") from None
    db.commit()
    return out


@router.post("/lists/put-back")
def put_back(body: EmailIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    ports = lists.put_back(db, user, body.email)
    db.commit()
    return {"ports": ports}


@router.post("/lists/remove-now")
def remove_now(body: EmailIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    n = lists.remove_now(db, user, body.email)
    db.commit()
    return {"removed": n}


# ------------------------------------------------------------------ your account: export, delete
@router.get("/me/export")
def export(user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Everything stored about the signed-in user, as one JSON file (files attached to templates are
    listed by name; download them from the Templates page)."""
    data = {
        "account": {"email": user.email, "name": user.name, "created_at": lists.iso(user.created_at),
                    "team": user.org.name if user.org else "", "plan": plans.current(user.org),
                    "daily_cap": user.daily_cap, "delay_seconds": user.delay_seconds,
                    "gmail_connected": bool(user.gmail_token)},
        "signature": user.signature,
        "carriers": cr.load_rows(db, user),
        "customers": cu.load_rows(db, user),
        "templates": [{"name": t.name, "subject": t.subject, "body": t.body, "files": [f.name for f in t.files]}
                      for t in tp.all_templates(db, user)],
        "do_not_email": lists.unsubscribe_rows(db, user),
        "failed_or_bounced": lists.bad_rows(db, user),
        "history": [{**c, "emails": campaigns.campaign_rows(db, user, c["campaign"])}
                    for c in campaigns.history(db, user, limit=100000)],
    }
    audit(db, user.email, "export_data", user.email)
    db.commit()
    return Response(json.dumps(data, indent=1), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="my-mailer-data.json"'})


class DeleteIn(BaseModel):
    confirm_email: str


@router.post("/me/delete")
def delete_account(body: DeleteIn, request: Request, user: User = Depends(active_user),
                   db: Session = Depends(get_db)):
    if body.confirm_email.strip().lower() != user.email:
        raise UserError("Type your email address exactly to confirm.")
    if user.email in get_settings().admins:
        raise UserError("This address is set as an admin in the server settings (ADMIN_EMAILS) and cannot "
                        "be deleted here.")
    if sender.running_job(db, user):
        raise UserError("Stop the send that is running first.")
    tok = mailbox.clear_connection(user)
    if tok:
        google.revoke(tok.get("refresh_token") or tok.get("access_token"))
    orgs.leave(db, user)
    audit(db, user.email, "delete_own_account", user.email, "all of their data was deleted")
    db.delete(user)
    db.commit()
    request.session.clear()
    return {"ok": True}
