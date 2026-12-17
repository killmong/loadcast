"""Template fields, filling them in, and rendering one email for one carrier.

{delivery}          a shipment detail that must be filled in before sending
{pickup_date|ASAP}  optional; "ASAP" when left empty
{notes|}            optional; the whole line (or table row) is left out when empty
{port} {service} {name} {email}  filled in per carrier
"""
import html
import re

from .htmltools import EMAIL_WRAPPER, extract_inline_images, html_to_text

FIELD_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?:\|([^{}<>\n]{0,80}))?\}")
FILL_ME_RE = re.compile(r"\[(?:your|company)[^\]]*\]", re.I)
BUILTIN_FIELDS = ("port", "service", "name", "email", "group", "first_name", "company", "city")
_BLOCK_TAGS = ("tr", "li", "p", "div")


def field_label(name):
    return name.replace("_", " ").strip().capitalize()


def template_fields(*texts):
    """Shipment-detail fields: every {field} that is not filled in automatically, in order of appearance."""
    seen = []
    for text in texts:
        for f, _ in FIELD_RE.findall(text or ""):
            if f not in BUILTIN_FIELDS and f not in seen:
                seen.append(f)
    return seen


def optional_fields(*texts):
    """Fields that only ever appear with a fallback ({field|...}), so they may be left empty."""
    required, optional = set(), set()
    for text in texts:
        for m in FIELD_RE.finditer(text or ""):
            (optional if m.group(2) is not None else required).add(m.group(1))
    return optional - required


def field_info(*texts):
    opt = optional_fields(*texts)
    return [{"name": f, "label": field_label(f), "optional": f in opt} for f in template_fields(*texts)]


def drop_blank_lines(text, fields, is_html=True):
    """Leave out every line (or table row) holding an optional {field|} that is empty."""
    for key in {m.group(1) for m in FIELD_RE.finditer(text) if m.group(2) == ""}:
        if (fields.get(key) or "").strip():
            continue
        tok = re.escape("{" + key + "|}")
        if is_html:
            for tag in _BLOCK_TAGS:
                inner = rf"(?:(?!<{tag}\b|</{tag}>).)*?"
                text = re.sub(rf"<{tag}\b[^>]*>{inner}{tok}{inner}</{tag}>", "", text, flags=re.S | re.I)
        else:
            text = re.sub(rf"^[^\n]*{tok}[^\n]*(?:\n|$)", "", text, flags=re.M)
    return text


def fill(text, fields, escape=False):
    """Put the values into {field} and {field|fallback} in one pass, so a value that itself
    contains {something} is never filled in again. Unknown fields are left as they are."""
    def swap(m):
        key, fallback = m.group(1), m.group(2)
        val = (fields.get(key) or "").strip()
        if not val:
            if fallback is None:
                return m.group(0) if key not in fields else ""
            val = html.unescape(fallback) if escape else fallback
        return html.escape(val) if escape else val
    return FIELD_RE.sub(swap, text)


def recipient_fields(rec):
    """Filled in for each person. For customers the group stands where the port is."""
    return {"port": " / ".join(rec["ports"]), "group": " / ".join(rec["ports"]),
            "service": ", ".join(rec["services"]), "name": rec["name"], "email": rec["email"],
            "first_name": rec.get("first_name", ""), "company": rec.get("company", ""), "city": rec.get("city", "")}


def render_email(subject_tpl, body_tpl, rec, values=None, signature="", footer=""):
    """Build one email (templates are always HTML). Returns subject, body ready to send,
    inline pictures, a preview version (pictures still embedded) and the filled text used for checks."""
    fields = {k: v for k, v in (values or {}).items() if k not in BUILTIN_FIELDS}
    fields.update(recipient_fields(rec))
    subject = " ".join(fill(subject_tpl, fields).split())
    filled = fill(drop_blank_lines(body_tpl, fields, True), fields, escape=True)
    doc = EMAIL_WRAPPER.replace("{content}", filled + ("<div><br></div>" + signature if signature else "") + footer)
    body, inline = extract_inline_images(doc)
    return {"subject": subject, "body": body, "inline": inline, "preview": doc, "check": filled}


def template_problems(subject, text, fields=(), values=None):
    problems = [f"Replace the placeholder {m} with your real details."
                for m in sorted(set(FILL_ME_RE.findall(subject + "\n" + text)))]
    values = values or {}
    problems += [f'Fill in "{field_label(f)}" in the shipment details.'
                 for f in fields if not str(values.get(f, "")).strip()]
    leftover = sorted({m.group(0) for m in FIELD_RE.finditer(subject + "\n" + text)
                       if m.group(1) not in BUILTIN_FIELDS and m.group(1) not in fields})
    problems += [f"The email still contains {x}, which nothing fills in. Check its spelling in the template."
                 for x in leftover]
    return problems


def check_text(rendered, signature):
    return rendered["check"] + "\n" + html_to_text(signature)
