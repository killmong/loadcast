"""Unsubscribe links: every campaign email carries a footer with a personal unsubscribe link and the
sender's mailing address (US CAN-SPAM), plus List-Unsubscribe headers so Gmail and Outlook show their
own "Unsubscribe" button and can unsubscribe in one click (RFC 8058, required by Gmail for bulk senders).

The link is signed, so it cannot be changed to unsubscribe someone else, and never expires, because
people click links in old emails. Clicking adds the address to the sender's do-not-email list."""
import html

from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Unsubscribe, User


def _signer():
    return URLSafeSerializer(get_settings().secret_key, salt="unsubscribe-link")


def make_token(user_id: int, email: str) -> str:
    return _signer().dumps([user_id, email.lower()])


def read_token(token: str):
    """(user_id, email), or None for a damaged link."""
    try:
        uid, email = _signer().loads(token)
        return int(uid), str(email)
    except (BadSignature, ValueError, TypeError):
        return None


def link(user_id: int, email: str) -> str:
    return get_settings().app_url.rstrip("/") + "/u/" + make_token(user_id, email)


def headers(user_id: int, email: str) -> dict:
    return {"List-Unsubscribe": f"<{link(user_id, email)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}


def footer(company: str, address: str, url: str) -> str:
    who = ", ".join(html.escape(x) for x in (company, address) if x)
    return ('<div style="margin-top:28px;padding-top:10px;border-top:1px solid #dddddd;'
            'font-size:12px;line-height:1.5;color:#777777">'
            f'Don\'t want emails like this? <a href="{html.escape(url)}" style="color:#777777">Unsubscribe</a>.'
            + (f"<br>{who}" if who else "") + "</div>")


def unsubscribe(db: Session, user_id: int, email: str) -> bool:
    """Adds the address to the sender's do-not-email list. False if the sender no longer exists."""
    if not db.get(User, user_id):
        return False
    exists = db.scalar(select(Unsubscribe).where(Unsubscribe.user_id == user_id, Unsubscribe.email == email))
    if not exists:
        db.add(Unsubscribe(user_id=user_id, email=email[:254], note="clicked unsubscribe in an email"))
        db.commit()
    return True
