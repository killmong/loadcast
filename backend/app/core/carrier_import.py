"""Read a carrier list (Excel .xlsx or .csv) into rows of port, service, email and name.

Two layouts are understood:

1. "One sheet per port" (the original carrier workbook): the sheet name is the port,
   each column is a service type, one or more emails per cell.
2. "Simple list": a header row with columns such as  Port | Service | Email | Name.
   Only an email column is required; column names are matched loosely.

Only the Python standard library is used.
"""
import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict

FIELDS = ["port", "service", "email", "name"]
MAX_UNZIPPED_BYTES = 150 * 1024 * 1024  # guards against "zip bomb" uploads
GENERIC_SHEET_RE = re.compile(r"^(sheet|tabelle|feuil|hoja|blad)\s*\d*$", re.I)  # "Sheet1" is not a port name
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
NAMED_RE = re.compile(r'"?([^"<>,;]+?)"?\s*<\s*([^<>\s]+@[^<>\s]+)\s*>')
DEFAULT_SERVICE = "General"

# Header names people use, compared after removing everything but letters and digits.
PORT_WORDS = {"port", "ports", "portname", "location", "terminal", "city", "market", "area", "origin",
              "pickup", "pickuplocation", "portofloading", "region"}
SERVICE_WORDS = {"service", "services", "servicetype", "type", "category", "mode", "specialty", "speciality"}
NAME_WORDS = {"name", "carrier", "carriername", "company", "companyname", "contact", "contactname",
              "trucker", "truckingcompany", "vendor", "vendorname", "dispatcher"}

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}


class ListError(ValueError):
    """The file cannot be used as a carrier list; the message says why in plain words."""


# ---------------------------------------------------------------- readers
def _col_index(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _text(el):
    return "".join(t.text or "" for t in el.iter(f"{{{NS['m']}}}t"))


def read_workbook(src):
    """Return {sheet_name: [[cell, ...], ...]} with every value as a string. src: path or bytes."""
    with zipfile.ZipFile(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src) as z:
        if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED_BYTES:
            raise ListError("That Excel file is too big. Save only the carrier sheets, or use CSV.")
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = [_text(si) for si in root.findall("m:si", NS)]
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}

        sheets = {}
        for s in wb.find("m:sheets", NS).findall("m:sheet", NS):
            if s.get("state") in ("hidden", "veryHidden"):
                continue
            target = rel_map.get(s.get(f"{{{NS['r']}}}id"), "").lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            root = ET.fromstring(z.read(target))
            rows = []
            for row in root.iter(f"{{{NS['m']}}}row"):
                cells = {}
                for c in row.findall("m:c", NS):
                    t, v = c.get("t"), c.find("m:v", NS)
                    if t == "s" and v is not None and v.text:
                        idx = int(v.text)
                        val = shared[idx] if idx < len(shared) else ""
                    elif t == "inlineStr":
                        val = _text(c)
                    else:
                        val = v.text if v is not None and v.text else ""
                    if c.get("r"):
                        cells[_col_index(c.get("r"))] = val.strip()
                    else:  # some programs leave out the cell reference
                        cells[len(cells)] = val.strip()
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
            sheets[s.get("name")] = rows
        return sheets


def decode_text(raw):
    """CSV files from Excel can be UTF-8 (with or without BOM), UTF-16 or Windows-1252."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def read_csv(raw):
    text = decode_text(raw)
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
        if sample.count(";") > sample.count(",") and "@" in sample:
            dialect = type("semi", (csv.excel,), {"delimiter": ";"})
    if dialect.delimiter not in ",;\t|":
        dialect = csv.excel
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect)]


# ---------------------------------------------------------------- understanding the table
def clean_port(name):
    name = re.sub(r"\s+", " ", name or "").strip()
    name = re.sub(r"\s+,", ",", name)
    return re.sub(r"^port\s+of\s+", "", name, flags=re.I)  # "Port of Savannah" -> "Savannah"


def clean_label(text):
    return re.sub(r"\s+", " ", text or "").strip()


def parse_cell(cell):
    """Return [(email, display_name)] found in one cell."""
    names = {e.lower(): n.strip() for n, e in NAMED_RE.findall(cell)}
    out, seen = [], set()
    for e in EMAIL_RE.findall(cell.replace("mailto:", " ")):
        e = e.strip(".'").lower()
        if e not in seen:
            seen.add(e)
            name = names.get(e, "")
            out.append((e, "" if "@" in name else name))
    return out


def _key(h):
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


def _is_email_header(h):
    k = _key(h)
    return "email" in k or k in {"mail", "emailid"}


def _first(header, words):
    for i, h in enumerate(header):
        if _key(h) in words:
            return i
    return None


def _find_header(rows):
    """Index of the header row: the first of the top 10 rows that names an email column."""
    for i, r in enumerate(rows[:10]):
        if any(_is_email_header(h) for h in r) and not any("@" in c for c in r):
            return i
    return None


def _emails_outside(rows, h):
    """True when columns other than the email column(s) hold emails too: then every column is a
    service (the one-sheet-per-port layout, where one column may simply be called "Emails")."""
    cols = {i for i, x in enumerate(rows[h]) if _is_email_header(x)}
    return any("@" in c for r in rows[h + 1:] for i, c in enumerate(r) if i not in cols)


class Report:
    def __init__(self):
        self.bad = []          # example cells that looked like emails but were not usable
        self.bad_count = 0
        self.no_port = 0       # rows skipped because they had no port
        self.skipped_sheets = []
        self.layouts = set()

    def bad_cell(self, cell):
        self.bad_count += 1
        if len(self.bad) < 8:
            self.bad.append(cell[:80])


def _table_records(rows, sheet_port, report, out, seen):
    """Simple list layout: a header row with an email column (+ optional port/service/name)."""
    h = _find_header(rows)
    header, body = rows[h], rows[h + 1:]
    email_cols = [i for i, x in enumerate(header) if _is_email_header(x)]
    port_i, service_i, name_i = _first(header, PORT_WORDS), _first(header, SERVICE_WORDS), _first(header, NAME_WORDS)
    report.layouts.add("list")
    cell = lambda r, i: r[i].strip() if i is not None and i < len(r) else ""  # noqa: E731
    for r in body:
        found = []
        for i in email_cols:
            text = cell(r, i)
            if not text:
                continue
            parsed = parse_cell(text)
            if not parsed:
                report.bad_cell(text)
            found += parsed
        if not found:
            continue
        port = clean_port(cell(r, port_i)) or sheet_port
        if not port:
            report.no_port += 1
            continue
        service = clean_label(cell(r, service_i)) or DEFAULT_SERVICE
        row_name = clean_label(cell(r, name_i))
        for email, name in found:
            _add(out, seen, port, service, email, name or row_name)


def _wide_records(rows, sheet_port, report, out, seen, legacy=True):
    """One-sheet-per-port layout: each column is a service type, cells hold emails."""
    header = rows[0]
    width = max(len(r) for r in rows)
    port_i = _first(header, PORT_WORDS)
    services = []
    for i in range(width):
        h = header[i] if i < len(header) else ""
        if "@" in h:
            # Houston, TX: the Legal Weight emails were pasted into the header cell
            services.append("Legal Weight" if i == 0 and legacy else DEFAULT_SERVICE if not legacy else "Unlabeled")
        elif _key(h) in ("emails", "email", "") or i == port_i:
            services.append(DEFAULT_SERVICE)
        else:
            services.append(clean_label(h))
    data_rows = rows if any("@" in h for h in header) else rows[1:]
    report.layouts.add("sheets")
    for r in data_rows:
        port = clean_port(r[port_i]) if port_i is not None and port_i < len(r) else ""
        port = port or sheet_port
        for i, text in enumerate(r):
            if "@" not in text or i == port_i:
                continue
            parsed = parse_cell(text)
            if not parsed:
                report.bad_cell(text)
                continue
            if not port:
                report.no_port += 1
                continue
            for email, name in parsed:
                _add(out, seen, port, services[i], email, name)


def _add(out, seen, port, service, email, name):
    key = (port.casefold(), service.casefold(), email)
    if key in seen:
        if name and not out[seen[key]]["name"]:
            out[seen[key]]["name"] = name
        return
    seen[key] = len(out)
    out.append({"port": port, "service": service, "email": email, "name": name})


def records_from_sheets(sheets, default_port=""):
    """sheets: {sheet_name or None: rows}. Returns (records, report)."""
    default_port = clean_port(default_port)
    report, out, seen = Report(), [], {}
    used = {k: v for k, v in sheets.items() if any(any(c.strip() for c in r) for r in v)}
    for sheet, rows in used.items():
        rows = [r for r in rows if any(c.strip() for c in r)]
        named = clean_port(sheet) if sheet is not None and not GENERIC_SHEET_RE.match(sheet.strip()) else ""
        h = _find_header(rows)
        if h is not None and not _emails_outside(rows, h):
            # simple list: rows without a port get the typed port; with several sheets, the sheet name
            sheet_port = default_port or (named if len(used) > 1 else "")
            _table_records(rows, sheet_port, report, out, seen)
        elif any("@" in c for r in rows for c in r):
            sheet_port = named or default_port  # one sheet per port: the sheet name is the port
            if not sheet_port and _first(rows[0], PORT_WORDS) is None and sheet is not None:
                report.skipped_sheets.append(sheet)
                continue
            _wide_records(rows, sheet_port, report, out, seen, legacy=sheet is not None)
    return out, report


def read_file(filename, raw, default_port=""):
    """Read an uploaded carrier list. Returns (records, summary). Raises ListError."""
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
        kind = "Excel"
    elif name.endswith((".numbers", ".pdf", ".docx", ".doc")):
        raise ListError("Please upload an Excel (.xlsx) or CSV file.")
    else:
        sheets = {None: read_csv(raw)}
        kind = "CSV"
    records, report = records_from_sheets(sheets, default_port)
    needs_port = report.no_port > 0 and not records
    if not records and not needs_port:
        raise ListError("No email addresses were found in that file. It needs a column of email addresses "
                        "(download the example file to see the layout).")
    return records, summarize(records, report, kind, needs_port)


def summarize(records, report=None, kind="", needs_port=False):
    by_port = defaultdict(set)
    services = defaultdict(int)
    for r in records:
        by_port[r["port"]].add(r["email"])
        services[r["service"]] += 1
    report = report or Report()
    return {
        "kind": kind,
        "layout": " + ".join(sorted(report.layouts)),
        "ports": len(by_port),
        "rows": len(records),
        "unique_emails": len({r["email"] for r in records}),
        "services": dict(sorted(services.items(), key=lambda x: -x[1])),
        "port_list": [{"name": p, "count": len(e)} for p, e in sorted(by_port.items(), key=lambda x: x[0].casefold())],
        "sample": records[:8],
        "bad_count": report.bad_count, "bad_examples": report.bad,
        "no_port": report.no_port, "needs_port": needs_port,
        "skipped_sheets": report.skipped_sheets,
    }


def merge(old, new):
    """Add new records to old ones; the same port + service + email is kept once."""
    out, seen = [], {}
    for r in list(old) + list(new):
        if r["email"]:
            _add(out, seen, r["port"], r["service"] or DEFAULT_SERVICE, r["email"].lower(), r.get("name", ""))
    return out


def drop_excluded(records, exclude):
    """Split records into (kept, left_out) by email; exclude holds addresses that failed or bounced before."""
    exclude = {e.lower() for e in exclude}
    return ([r for r in records if r["email"].lower() not in exclude],
            [r for r in records if r["email"].lower() in exclude])

