"""Google sign-in (OAuth 2.0 web flow with PKCE) and the Gmail API.

Sign-in asks only for name and email. Sending (gmail.send) and bounce checking (gmail.readonly)
are asked for later, one at a time, with "incremental authorization", so people who are still
waiting for access never give the app permission to touch their mailbox.
"""
import base64
import hashlib
import mimetypes
import re
import secrets
import time
import urllib.parse
from email.message import EmailMessage
from email.utils import formataddr
from html import unescape

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
SEND_URL = "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send?uploadType=media"

LOGIN_SCOPES = "openid email profile"
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"

# Google says "slow down" with these; the message was NOT accepted, so it is safe to try again.
RETRY_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}


class AuthError(Exception):
    """The Gmail connection is missing, was revoked or expired: the user must connect again."""


class SendError(Exception):
    def __init__(self, status, message, retry_after=None, reason=""):
        super().__init__(f"HTTP {status}: {message}")
        self.status, self.retry_after, self.reason = status, retry_after, reason


def pkce_pair():
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def auth_url(client_id, redirect_uri, scopes, state, challenge, login_hint="", offline=False):
    params = {
        "client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri,
        "scope": scopes, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "include_granted_scopes": "true", "prompt": "select_account",
    }
    if login_hint:
        params["login_hint"] = login_hint
    if offline:  # a refresh token, so sending keeps working after the hour-long access token ends
        params.update(access_type="offline", prompt="consent")
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def _token_post(client_id, client_secret, fields):
    r = httpx.post(TOKEN_URL, data={"client_id": client_id, "client_secret": client_secret, **fields}, timeout=30)
    if r.status_code != 200:
        try:
            err = r.json()
        except ValueError:
            err = {}
        desc = (err.get("error_description") or err.get("error") or "token request failed").splitlines()[0]
        raise AuthError(f"Google refused the sign-in ({desc}).")
    tok = r.json()
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 120
    return tok


def exchange_code(client_id, client_secret, code, redirect_uri, verifier):
    return _token_post(client_id, client_secret, {"grant_type": "authorization_code", "code": code,
                                                  "redirect_uri": redirect_uri, "code_verifier": verifier})


def userinfo(access_token):
    r = httpx.get(USERINFO_URL, headers={"Authorization": "Bearer " + access_token}, timeout=30)
    if r.status_code != 200:
        raise AuthError("Could not read your Google profile.")
    return r.json()


def revoke(token):
    try:
        httpx.post(REVOKE_URL, data={"token": token}, timeout=15)
    except httpx.HTTPError:
        pass  # signing out locally still works


def html_to_plain(html):
    """A plain-text copy of the HTML email, sent alongside it (helps with spam filters)."""
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html or "")
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li\b[^>]*>", "\n- ", t)
    t = re.sub(r"(?i)</(p|div|tr|h[1-6]|table|blockquote|ul|ol)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", "  ", t)
    t = unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip() + "\n"


def build_message(to, subject, body, to_name="", attachments=(), inline=(), sender="", headers=None):
    """attachments: [(filename, bytes)]; inline: [{"name", "content_type", "content_id", "b64"}]."""
    msg = EmailMessage()
    msg["To"] = formataddr((to_name, to)) if to_name else to
    if sender:
        msg["From"] = sender
    msg["Subject"] = subject
    for k, v in (headers or {}).items():
        msg[k] = v
    msg.set_content(html_to_plain(body))
    msg.add_alternative(body, subtype="html")
    if inline:
        html_part = msg.get_payload()[1]
        for img in inline:
            maintype, _, subtype = img["content_type"].partition("/")
            html_part.add_related(base64.b64decode(img["b64"]), maintype=maintype, subtype=subtype,
                                  cid=f"<{img['content_id']}>", filename=img["name"], disposition="inline")
    for name, data in attachments:
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        maintype, _, subtype = ctype.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


class GmailClient:
    """Sends mail as one user. `store` keeps the user's token: store.load() -> dict|None, store.save(dict)."""

    def __init__(self, client_id, client_secret, store):
        self.client_id, self.client_secret, self.store = client_id, client_secret, store

    def access_token(self):
        tok = self.store.load()
        if not tok or not tok.get("refresh_token"):
            raise AuthError("Gmail is not connected. Connect it on the Settings page.")
        if time.time() < tok.get("expires_at", 0):
            return tok["access_token"]
        try:
            new = _token_post(self.client_id, self.client_secret,
                              {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
        except AuthError:
            raise AuthError("Your Gmail connection has expired or was removed. "
                            "Connect Gmail again on the Settings page.") from None
        new.setdefault("refresh_token", tok["refresh_token"])
        new.setdefault("scope", tok.get("scope", ""))
        self.store.save(new)
        return new["access_token"]

    def _call(self, method, url, content=None, content_type=None, params=None):
        headers = {"Authorization": "Bearer " + self.access_token()}
        if content_type:
            headers["Content-Type"] = content_type
        try:
            r = httpx.request(method, url, content=content, params=params, headers=headers, timeout=60)
        except httpx.HTTPError as e:
            raise OSError(str(e)) from None
        if r.status_code < 300:
            return r.json() if r.content else None
        reason, msg = "", r.text[:300]
        try:
            err = r.json()["error"]
            msg = err.get("message") or str(err)
            reason = ((err.get("errors") or [{}])[0]).get("reason", "")
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        if r.status_code == 401:
            raise AuthError("Your Gmail connection has expired. Connect Gmail again on the Settings page.")
        ra = r.headers.get("Retry-After")
        raise SendError(r.status_code, msg, int(ra) if ra and ra.isdigit() else None, reason)

    def send_mail(self, to, subject, body, to_name="", attachments=(), inline=(), headers=None):
        """Send one message. Retries only when Google says it did not accept it (rate limits)."""
        raw = build_message(to, subject, body, to_name=to_name, attachments=attachments, inline=inline,
                            headers=headers)
        for attempt in range(4):
            try:
                self._call("POST", SEND_URL, content=raw, content_type="message/rfc822")
                return
            except SendError as e:
                slow_down = e.status in (429, 503) or e.reason in RETRY_REASONS
                if slow_down and attempt < 3:
                    time.sleep(e.retry_after or 15 * (attempt + 1))
                    continue
                if "quota" in str(e).lower() or "limit exceeded" in str(e).lower():
                    raise SendError(e.status, str(e).split(": ", 1)[-1] + " (Google's daily sending limit "
                                    "was reached; try again tomorrow)") from None
                raise

    def iter_bounce_notices(self, query, after_epoch):
        """Yield {id, subject, from, date_ms, text} for each matching message since after_epoch."""
        q = f"{query} after:{int(after_epoch)}"
        page = None
        while True:
            params = {"q": q, "maxResults": 100, "includeSpamTrash": "true"}
            if page:
                params["pageToken"] = page
            data = self._call("GET", GMAIL + "/messages", params=params) or {}
            for m in data.get("messages", []):
                yield self._message(m["id"])
            page = data.get("nextPageToken")
            if not page:
                return

    def iter_senders(self, query, after_epoch):
        """Yield {from, subject, date_ms} for each message matching query since after_epoch. Only the From
        and Subject headers are fetched; the messages themselves are not opened."""
        q = f"{query} after:{int(after_epoch)}"
        page = None
        while True:
            params = {"q": q, "maxResults": 100}
            if page:
                params["pageToken"] = page
            data = self._call("GET", GMAIL + "/messages", params=params) or {}
            for m in data.get("messages", []):
                msg = self._call("GET", f"{GMAIL}/messages/{m['id']}",
                                 params=[("format", "metadata"), ("metadataHeaders", "From"),
                                         ("metadataHeaders", "Subject")])
                headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
                yield {"from": headers.get("from", ""), "subject": headers.get("subject", ""),
                       "date_ms": int(msg.get("internalDate") or 0)}
            page = data.get("nextPageToken")
            if not page:
                return

    def _message(self, mid):
        msg = self._call("GET", f"{GMAIL}/messages/{mid}", params={"format": "full"})
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        return {"id": mid, "subject": headers.get("subject", ""), "from": headers.get("from", ""),
                "date_ms": int(msg.get("internalDate") or 0), "text": _payload_text(msg.get("payload", {}))}


def _payload_text(part):
    """All text/plain (or, failing that, text/html) of a Gmail message payload, decoded."""
    plain, html = [], []

    def walk(p):
        mime = p.get("mimeType", "")
        data = (p.get("body") or {}).get("data")
        if data and mime in ("text/plain", "text/html", "message/delivery-status"):
            text = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
            (html if mime == "text/html" else plain).append(text)
        for sub in p.get("parts", []) or []:
            walk(sub)

    walk(part)
    return "\n".join(plain) if plain else html_to_plain("\n".join(html))


class FakeMailClient:
    """MAIL_BACKEND=fake (local testing): records each email instead of sending it.
    Addresses containing "invalid" fail like an invalid recipient would."""
    outbox = []

    def __init__(self, store=None):
        self.store = store

    def send_mail(self, to, subject, body, to_name="", attachments=(), inline=(), headers=None):
        if "invalid" in to:
            raise SendError(400, "Invalid To header")
        build_message(to, subject, body, to_name=to_name, attachments=attachments, inline=inline, headers=headers)
        FakeMailClient.outbox.append({"to": to, "subject": subject, "attachments": [n for n, _ in attachments],
                                      "body": body, "headers": dict(headers or {})})

    def iter_bounce_notices(self, query, after_epoch):
        return iter(())

    # messages people sent you, for "skip anyone who replied": {"from", "subject", "date_ms"}
    inbox = []

    def iter_senders(self, query, after_epoch):
        return iter([m for m in FakeMailClient.inbox if m["date_ms"] >= after_epoch * 1000])
