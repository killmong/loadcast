"""Reading customer contacts out of messy Excel or CSV files (moved over from Carrier Mailer's customers.py).

Customer workbooks are rarely tidy: some sheets have a header row (Company | Address | Email | Phone |
Responsible person), some have none, some put the company on one row and its address, contact and emails on
the next, and some are just a column of addresses. Each sheet becomes a "group" (named after the sheet, and
renamable before saving), so one group can be emailed at a time.

To avoid embarrassing emails, a company or contact name is only kept when it clearly belongs to the address:
every email on that row must share one domain (rows that mix several companies get no company), the company
name must match the domain, and a contact name is only used when the row has one address or the name matches it.
"""
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import PurePath

from .carrier_import import EMAIL_RE, ListError, parse_cell, read_csv, read_workbook

FIELDS = ["group", "email", "name", "company", "city"]
DEFAULT_GROUP = "Customers"

COMPANY_WORDS = {"company", "companyname", "customer", "customername", "client", "clientname", "importer",
                 "importername", "account", "accountname", "business", "businessname", "nameaddress", "shipper",
                 "consignee", "organization", "organisation", "firm"}
# most specific first: a column called "Contact" sometimes holds phone numbers, so plain "contact" comes last
PERSON_WORDS = ["nameofperson", "contactname", "contactperson", "maincontact", "responsibleperson",
                "responsiblepersons", "person", "firstname", "fullname", "name", "contact"]
CITY_WORDS = {"city", "location", "town"}
HEADER_HINTS = COMPANY_WORDS | set(PERSON_WORDS) | CITY_WORDS | {"address", "phone", "tel", "telephone",
                                                                 "website", "remarks", "notes", "state"}

DND_RE = re.compile(r"\bDND\b|do\s*not\s*(?:e-?mail|contact|call)|don'?t\s*(?:e-?mail|contact)|"
                    r"\bunsubscribe|\bremove\s+me\b|\bnot\s+interested\b", re.I)
PHONE_RE = re.compile(r"^[\d\s()+./x#-]{7,}$|^\+?\d[\d\s().-]{6,}", re.I)
NOISE = {"vm", "phone number", "n/a", "na", "none", "-", "--", "#error!", "(not listed)", "not listed", "emails",
         "email", "tbd", "unknown", "cold", "dnd"}
FREE_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com", "live.com",
                "msn.com", "163.com", "126.com", "qq.com", "sbcglobal.net", "comcast.net", "att.net",
                "optonline.net", "ymail.com", "me.com", "mail.com", "protonmail.com", "gmx.com"}
KEEP_UPPER = {"LLC", "LTD", "USA", "US", "CO", "LP", "LLP", "PLC", "DBA", "NA", "II", "III", "IV", "SA", "SRL",
              "SPA", "AG", "BV", "NV", "UK", "HK", "JV", "PVT", "INTL", "3PL", "NVOCC", "CHB", "LTL", "FTL"}
GENERIC_WORDS = {"inc", "llc", "ltd", "corp", "company", "corporation", "group", "international", "intl", "the",
                 "and", "logistics", "logistic", "shipping", "trading", "services", "service", "global", "freight",
                 "usa", "america", "american", "express", "cargo", "transport", "transportation", "limited", "imports",
                 "import", "export", "foods", "food", "products", "enterprises", "holding", "holdings", "line", "lines"}
BIG_CELL = 15  # a single cell holding more addresses than this was probably pasted from somewhere


# ---------------------------------------------------------------- cleaning values
def _key(h):
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def one_line(text):
    return " ".join((text or "").split())


def nice_case(text):
    """"SEABOARD SOLUTIONS INC" -> "Seaboard Solutions Inc"; mixed-case text is kept as typed."""
    if not text or text != text.upper() or not re.search(r"[A-Z]{3}", text):
        return text

    def word(w):
        core = re.sub(r"[^A-Z0-9]", "", w)
        if core in KEEP_UPPER or "." in w.strip(".") or (len(core) <= 3 and not re.search(r"[AEIOU]", core)):
            return w  # LLC, S.R.L., A.S.P., TNM
        return re.sub(r"(^|[^A-Za-z'])([a-z])", lambda m: m.group(1) + m.group(2).upper(), w.lower())
    return " ".join(word(w) for w in text.split())


def domain(email):
    return email.rsplit("@", 1)[-1].lower()


def looks_like_company(text):
    t = one_line(text)
    if not (2 <= len(t) <= 90) or "@" in t or t.lower() in NOISE or not re.search(r"[A-Za-z]{2}", t):
        return False
    if not re.match(r"[A-Za-zÀ-ÿ0-9(]", t) or re.match(r"page\b", t, re.I):  # "--- Page 3 ---"
        return False
    if PHONE_RE.match(t) or re.match(r"^\d", t):  # a phone number, or an address like "11130 NW 122ND ST"
        return False
    if re.match(r"^(https?://|www\.)", t, re.I) or re.fullmatch(r"[\w-]+\.(com|net|org|us|cn|it|vn)", t, re.I):
        return False
    return True


def clean_company(text):
    t = one_line(text)
    return nice_case(t.rstrip(" ,;")) if looks_like_company(t) else ""


def clean_person(text):
    """"Mr Franco Tassinari, Manager" -> "Franco Tassinari". Several people, or anything odd -> ""."""
    t = one_line(text)
    t = re.sub(r"\(.*?\)", "", t)                     # "(General Manager)"
    t = re.split(r",| - | – ", t)[0]                 # "Name, Manager"
    t = re.sub(r"^(mr|mrs|ms|miss|dr|sr|sra)\.?\s+", "", t.strip(), flags=re.I)
    if re.search(r"[&/]|\band\b|@|\d", t, re.I) or t.lower() in NOISE:
        return ""
    if not re.fullmatch(r"[A-Za-zÀ-ÿ.' -]{2,40}", t) or len(t.split()) > 4:
        return ""
    return nice_case(t.strip(" ."))


def first_name(name):
    """The first word of a person's name, for "Hi {first_name}". Initials like "S." are skipped."""
    for w in (name or "").split():
        w = w.strip(".")
        if len(w) > 1:
            return w
    return ""


def company_fits(company, email):
    """True when the company name matches the address: a distinctive word of the name, or its initials,
    appears in the domain ("Kelly Global Logistics" - kglogistics.com). For free mail (gmail, yahoo ...) the
    part before the @ is used instead. This keeps an importer's name off its freight forwarder's address."""
    d = domain(email)
    target = email.split("@")[0] if d in FREE_DOMAINS else d.rsplit(".", 1)[0]
    target = re.sub(r"[^a-z0-9]", "", target.lower())
    words = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in re.split(r"[\s,./&()-]+", company)]
    words = [w for w in words if w]
    if any(len(w) >= 3 and w not in GENERIC_WORDS and w in target for w in words):
        return True
    legal = {"the", "and", "of", "inc", "llc", "ltd", "co", "corp", "corporation", "limited", "srl", "spa", "pvt"}
    initials = "".join(w[0] for w in words if w not in legal)
    return len(initials) >= 2 and initials in target


def _name_fits(name, email):
    """True when a part of the person's name appears in the address (jsmith@, john.smith@, john@)."""
    local = re.sub(r"[^a-z]", "", email.split("@")[0].lower())
    return any(len(p) >= 3 and p in local for p in (re.sub(r"[^a-z]", "", w.lower()) for w in name.split()))


# ---------------------------------------------------------------- reading a sheet
def _find_header(rows):
    """Index of a header row in the top 10 rows: no addresses, and an email column or two known column names."""
    for i, r in enumerate(rows[:10]):
        if any("@" in c for c in r):
            continue
        keys = [_key(c) for c in r]
        if any("email" in k or k == "mail" for k in keys) or sum(k in HEADER_HINTS for k in keys) >= 2:
            return i
    return None


def _columns(header):
    keys = [_key(h) for h in header]
    company = next((i for i, k in enumerate(keys) if k in COMPANY_WORDS), None)
    if company is None and keys and keys[0] in ("", "name", "nameaddress"):
        company = 0  # the first column has no heading (or just "Name") but holds the company
    person = None
    for word in PERSON_WORDS:
        person = next((i for i, k in enumerate(keys) if k == word and i != company), None)
        if person is not None:
            break
    city = next((i for i, k in enumerate(keys) if k in CITY_WORDS), None)
    return company, person, city


class Sheet:
    def __init__(self, name):
        self.name = name
        self.records = []          # {"email", "name", "company", "city"}
        self.dnd = set()           # addresses marked DND / not interested on their row
        self.bad = 0               # cells that looked like an address but were not usable
        self.big_cell = 0          # the most addresses found in one cell
        self.seen = {}

    def add(self, email, name, company, city):
        if email in self.seen:
            r = self.records[self.seen[email]]
            for k, v in (("name", name), ("company", company), ("city", city)):
                if v and not r[k]:
                    r[k] = v
            return
        self.seen[email] = len(self.records)
        self.records.append({"email": email, "name": name, "company": company, "city": city})


def read_sheet(name, rows):
    """Pull every customer address out of one sheet, with company / contact / city when they are clear."""
    sheet = Sheet(name)
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return sheet
    h = _find_header(rows)
    company_i, person_i, city_i = _columns(rows[h]) if h is not None else (0, None, None)
    body = rows[h + 1:] if h is not None else rows

    def cell(r, i):
        return r[i] if i is not None and i < len(r) else ""

    pending = ""                       # a company on a row of its own, for the row below it
    last = {"company": "", "domain": ""}
    for r in body:
        emails = []
        for c in r:
            if "@" not in c:
                continue
            found = [e for e, _ in parse_cell(c)]
            sheet.big_cell = max(sheet.big_cell, len(found))
            if not found:
                sheet.bad += 1
            emails += [e for e in found if e not in emails]
        company = clean_company(cell(r, company_i))
        if not emails:
            pending = company if company and not any(DND_RE.search(c) for c in r) else ""
            continue
        domains = {domain(e) for e in emails}
        one_company = len(domains) == 1
        if not company and pending:
            company = pending  # company row, then its address and emails on the next row
        elif not company and one_company and last["company"] and last["domain"] in domains:
            company = last["company"]  # more addresses of the company on the row above
        pending = ""
        if not one_company:
            company = ""  # the row mixes several companies: do not guess which is which
        if company:
            last = {"company": company, "domain": next(iter(domains))}
        person = clean_person(cell(r, person_i))
        city = nice_case(one_line(cell(r, city_i))[:60]) if city_i is not None else ""
        if city and ("@" in city or not re.search(r"[A-Za-z]{3}", city) or re.search(r"\d{3}", city)):
            city = ""
        dnd = any(DND_RE.search(c) for c in r)
        for e in emails:
            sheet.add(e, person if person and (len(emails) == 1 or _name_fits(person, e)) else "",
                      company if company and company_fits(company, e) else "", city)
            if dnd:
                sheet.dnd.add(e)
    return sheet


def read_file(filename, raw):
    """Read an uploaded customer file. Returns {"sheets": [...], "skipped": [...]} with one entry per sheet
    that holds addresses (records included). Raises ListError."""
    name = (filename or "").lower()
    if not raw:
        raise ListError("That file is empty.")
    if raw.startswith(b"\xd0\xcf\x11\xe0") or name.endswith(".xls"):
        raise ListError("That is an old-style Excel file (.xls). In Excel choose File > Save As > "
                        "\"Excel Workbook (.xlsx)\" or \"CSV\", then upload that file.")
    if raw.startswith(b"PK"):
        try:
            sheets = read_workbook(raw)
        except (zipfile.BadZipFile, KeyError, ET.ParseError, ValueError, AttributeError) as e:
            raise ListError(f"Could not read that Excel file ({e}). Try saving it again as .xlsx or CSV.") from None
    elif name.endswith((".numbers", ".pdf", ".docx", ".doc")):
        raise ListError("Please upload an Excel (.xlsx) or CSV file.")
    else:
        sheets = {PurePath(filename or DEFAULT_GROUP).stem: read_csv(raw)}
    out = []
    for sheet_name, rows in sheets.items():
        s = read_sheet(sheet_name, rows)
        if not s.records:
            continue
        warnings, on = [], True
        if s.big_cell > BIG_CELL:
            warnings.append(f"One cell holds {s.big_cell} addresses pasted together; some of them may be cut off "
                            "or misspelled, and those would bounce.")
            on = False
        if re.search(r"carrier|trucker|driver", sheet_name, re.I):
            warnings.append("The sheet name says carriers, not customers.")
            on = False
        out.append({
            "sheet": sheet_name, "group": one_line(sheet_name)[:60] or DEFAULT_GROUP, "on": on,
            "emails": len(s.records),
            "with_company": sum(1 for r in s.records if r["company"]),
            "with_name": sum(1 for r in s.records if r["name"]),
            "dnd": sorted(s.dnd), "bad": s.bad, "warnings": warnings,
            "sample": s.records[:5], "records": s.records,
        })
    if not out:
        raise ListError("No email addresses were found in that file.")
    return {"sheets": out, "skipped": [n for n in sheets if n not in {s["sheet"] for s in out}]}


def public(summary):
    """The summary without the full record lists, to show on the screen."""
    return {**summary, "sheets": [{**{k: v for k, v in s.items() if k not in ("records", "dnd")},
                                   "dnd": len(s["dnd"])} for s in summary["sheets"]]}


def clean_group(name):
    name = one_line(name)[:60]
    if not name:
        raise ListError("Every group needs a name.")
    return name


def records_from(summary, choices):
    """choices: [{"sheet", "group", "on"}] as ticked on the screen. Returns (records, DND addresses)."""
    by_sheet = {s["sheet"]: s for s in summary["sheets"]}
    records, dnd = [], set()
    for c in choices:
        s = by_sheet.get(c.get("sheet"))
        if not s or c.get("on") is not True:
            continue
        group = clean_group(c.get("group") or s["group"])
        records += [{**r, "group": group} for r in s["records"]]
        dnd.update(s["dnd"])
    if not records:
        raise ListError("Tick at least one sheet to add.")
    return merge([], records), dnd


def merge(old, new):
    """Add new rows to old ones; the same group + email is kept once (filling in a missing name or company)."""
    out, seen = [], {}
    for r in list(old) + list(new):
        email = (r.get("email") or "").strip().strip("<>").lower()
        if not EMAIL_RE.fullmatch(email) or not r.get("group"):
            continue
        key = (r["group"].casefold(), email)
        if key in seen:
            have = out[seen[key]]
            for k in ("name", "company", "city"):
                if r.get(k) and not have[k]:
                    have[k] = r[k]
            continue
        seen[key] = len(out)
        out.append({"group": r["group"], "email": email, **{k: r.get(k) or "" for k in ("name", "company", "city")}})
    return out
