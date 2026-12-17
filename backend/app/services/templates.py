"""A user's email templates, the files always attached to them, and their signature."""
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.htmltools import is_blank, sanitize_html
from ..core.templating import field_info
from ..models import Template, TemplateFile, User
from ..security import UserError

SEED_DIR = Path(__file__).resolve().parent.parent / "seed_templates"
TEMPLATE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$")
FILE_NAME_RE = re.compile(r'^[^\\/:*?"<>|\x00-\x1f]{1,120}$')
MAX_ATTACH_BYTES = 3 * 1024 * 1024  # files + pictures per email


def seed_templates(db: Session, user: User):
    """New users start with the ready-made templates."""
    for path in sorted(SEED_DIR.glob("*.html")):
        first, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
        db.add(Template(user_id=user.id, name=path.stem, subject=first.split(":", 1)[1].strip(),
                        body=sanitize_html(body.lstrip("\r\n"))))


def add_missing_seeds(db: Session, user: User, names):
    """Add ready-made templates the user does not have (e.g. the customer ones, on their first customer list)."""
    have = {n.casefold() for n in list_templates(db, user)}
    for name in names:
        path = SEED_DIR / f"{name}.html"
        if name.casefold() in have or not path.exists():
            continue
        first, _, body = path.read_text(encoding="utf-8-sig").partition("\n")
        db.add(Template(user_id=user.id, name=name, subject=first.split(":", 1)[1].strip(),
                        body=sanitize_html(body.lstrip("\r\n"))))
    db.flush()


def list_templates(db: Session, user: User):
    return list(db.scalars(select(Template.name).where(Template.user_id == user.id).order_by(Template.name)))


def all_templates(db: Session, user: User):
    return db.scalars(select(Template).where(Template.user_id == user.id).order_by(Template.name)).all()


def get_template(db: Session, user: User, name) -> Template:
    t = db.scalar(select(Template).where(Template.user_id == user.id, Template.name == (name or "")))
    if not t:
        raise UserError(f"Template not found: {name}" if name else "Choose a template.")
    return t


def files_info(t: Template):
    return [{"name": f.name, "size": len(f.data)} for f in t.files]


def for_editing(t: Template):
    return {"name": t.name, "subject": t.subject, "body": t.body, "fields": field_info(t.body, t.subject),
            "files": files_info(t), "updated_at": t.updated_at.isoformat() + "Z"}


def save_template(db: Session, user: User, name, subject, body, old_name=None):
    name = (name or "").strip()
    if not TEMPLATE_NAME_RE.match(name):
        raise UserError("Template name: use letters, numbers, spaces, - or _ (up to 60 characters).")
    subject = " ".join((subject or "").split())
    if not subject:
        raise UserError("The subject cannot be empty.")
    if len(subject) > 500:
        raise UserError("The subject is too long.")
    body = sanitize_html(body)
    if is_blank(body):
        raise UserError("The email text cannot be empty.")
    if len(body) > 4 * 1024 * 1024:
        raise UserError("The email is too big. Use smaller pictures.")
    t = db.scalar(select(Template).where(Template.user_id == user.id, Template.name == name))
    if t is None:
        t = Template(user_id=user.id, name=name, subject=subject, body=body)
        db.add(t)
        if old_name and old_name != name:  # a renamed copy keeps its attached files
            src = db.scalar(select(Template).where(Template.user_id == user.id, Template.name == old_name))
            if src:
                t.files = [TemplateFile(name=f.name, data=f.data) for f in src.files]
    else:
        t.subject, t.body = subject, body
    db.flush()
    return t


def delete_template(db: Session, user: User, name):
    db.delete(get_template(db, user, name))


def add_file(db: Session, user: User, name, filename, data):
    t = get_template(db, user, name)
    filename = Path(filename or "").name.strip()
    if not filename or filename in (".", "..") or not FILE_NAME_RE.match(filename):
        raise UserError("That file name cannot be used. Rename the file and try again.")
    others = sum(len(f.data) for f in t.files if f.name != filename)
    if others + len(data) > MAX_ATTACH_BYTES:
        raise UserError("Files attached to a template must add up to 3 MB or less.")
    t.files = [f for f in t.files if f.name != filename] + [TemplateFile(name=filename, data=data)]
    db.flush()
    return files_info(t)


def remove_file(db: Session, user: User, name, filename):
    t = get_template(db, user, name)
    t.files = [f for f in t.files if f.name != filename]
    db.flush()
    return files_info(t)


def save_signature(user: User, body):
    body = sanitize_html(body)
    if is_blank(body):
        body = ""
    if len(body) > 2 * 1024 * 1024:
        raise UserError("The signature is too big. Use a smaller picture.")
    user.signature = body
    return body
