"""HTML helpers for email bodies: a strict sanitizer, plain-text conversions and inline pictures."""
import html
import re
from html.parser import HTMLParser

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
DATA_IMG_RE = re.compile(r'src="data:(image/(?:png|jpe?g|gif|webp));base64,([A-Za-z0-9+/=\s]+)"', re.I)

# Outlook/Gmail default look: Calibri 11pt. Every email is wrapped in this.
EMAIL_WRAPPER = ('<html><head><meta charset="utf-8"></head><body>'
                 '<div style="font-family:Calibri,Arial,Helvetica,sans-serif;font-size:11pt;color:#000000">'
                 '{content}</div></body></html>')

_ALLOWED_TAGS = {"p", "br", "div", "span", "b", "strong", "i", "em", "u", "s", "strike", "font", "a", "ul", "ol",
                 "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "img", "h1", "h2", "h3", "h4",
                 "blockquote", "hr", "sub", "sup", "small", "big", "center", "colgroup", "col", "caption"}
_VOID_TAGS = {"br", "img", "hr", "col"}
_DROP_WITH_CONTENT = {"script", "style", "head", "title", "iframe", "object", "embed", "noscript", "template",
                      "svg", "math", "xml", "select", "textarea", "button"}
_ALLOWED_ATTRS = {"style", "href", "src", "alt", "title", "width", "height", "align", "valign", "border",
                  "cellpadding", "cellspacing", "colspan", "rowspan", "color", "face", "size", "bgcolor"}
_BAD_STYLE_RE = re.compile(r"expression|javascript:|url\s*\(|@import|behavior|-moz-binding", re.I)


class _Sanitizer(HTMLParser):
    """Keeps ordinary email formatting; drops scripts, event handlers, forms and anything unusual."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out, self.skip = [], 0

    def _attrs(self, attrs):
        kept = []
        for k, v in attrs:
            if k not in _ALLOWED_ATTRS or v is None:
                continue
            v = v.strip()
            if k == "href" and not re.match(r"^(https?:|mailto:|tel:)", v, re.I):
                continue
            if k == "src" and not re.match(r"^(https:|cid:|data:image/(png|jpe?g|gif|webp);base64,)", v, re.I):
                continue
            if k == "style" and _BAD_STYLE_RE.search(v):
                continue
            kept.append(f'{k}="{html.escape(v, quote=True)}"')
        return kept

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        self.out.append("<" + " ".join([tag] + self._attrs(attrs)) + ">")

    def handle_startendtag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if not self.skip and tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")


def sanitize_html(text):
    s = _Sanitizer()
    s.feed(text or "")
    s.close()
    return "".join(s.out).strip()


def text_to_html(text):
    """Plain text -> HTML that keeps every line and blank line, like Gmail/Outlook compose."""
    return "".join(f"<div>{html.escape(line.rstrip()) or '<br>'}</div>" for line in (text or "").strip("\n").split("\n"))


def html_to_text(text):
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li\b[^>]*>", "\n• ", t)
    t = re.sub(r"(?i)</(p|div|tr|h[1-6]|table|blockquote|ul|ol)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", "  ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def is_blank(body):
    return not html_to_text(body) and "<img" not in (body or "")


def extract_inline_images(body):
    """Pictures pasted into the template/signature travel as inline attachments (cid:),
    because Gmail and Outlook block pictures embedded as data: links."""
    images = []

    def swap(m):
        n = len(images) + 1
        mime = m.group(1).lower().replace("image/jpg", "image/jpeg")
        cid = f"img{n}@sgrmailer"
        images.append({"name": f"image{n}.{mime.split('/')[1].replace('jpeg', 'jpg')}", "content_type": mime,
                       "content_id": cid, "b64": re.sub(r"\s+", "", m.group(2))})
        return f'src="cid:{cid}"'

    return DATA_IMG_RE.sub(swap, body), images
