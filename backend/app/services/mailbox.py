"""The Gmail connection of one user: saving the token (encrypted) and making a sending client."""
from ..config import get_settings
from ..core.google import AuthError, FakeMailClient, GmailClient
from ..db import session_scope
from ..models import User, now
from ..security import decrypt_json, encrypt_json


class TokenStore:
    """Reads and writes the user's token in its own database session, so sending threads can use it."""

    def __init__(self, user_id):
        self.user_id = user_id

    def load(self):
        with session_scope() as db:
            u = db.get(User, self.user_id)
            return decrypt_json(u.gmail_token) if u else None

    def save(self, tok):
        with session_scope() as db:
            u = db.get(User, self.user_id)
            if u:
                u.gmail_token = encrypt_json(tok)


def save_connection(user: User, tok: dict):
    user.gmail_token = encrypt_json(tok)
    user.gmail_scopes = tok.get("scope", "")
    user.gmail_connected_at = now()


def clear_connection(user: User):
    tok = decrypt_json(user.gmail_token)
    user.gmail_token, user.gmail_scopes, user.gmail_connected_at = "", "", None
    return tok


def is_connected(user: User):
    if get_settings().mail_backend == "fake":
        return True
    return bool(user.gmail_token)


def make_client(user: User):
    s = get_settings()
    if s.mail_backend == "fake":
        return FakeMailClient()
    if not user.gmail_token:
        raise AuthError("Gmail is not connected yet. Connect it on the Settings page.")
    return GmailClient(s.google_client_id, s.google_client_secret, TokenStore(user.id))
