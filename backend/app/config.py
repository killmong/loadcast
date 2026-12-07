"""All settings come from environment variables (or a .env file next to the backend folder)."""
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"),
                                      env_file_encoding="utf-8", extra="ignore")

    # Public address of the site, e.g. https://mailer.sgrlogistics.us (no trailing slash).
    app_url: str = "http://localhost:8000"
    # Long random text. Signs login cookies and encrypts saved Google sign-ins. Never share it.
    secret_key: str = ""
    database_url: str = "sqlite:///./data/sgrmailer.db"

    google_client_id: str = ""
    google_client_secret: str = ""

    # People with these email domains (as confirmed by Google Workspace) get in without approval.
    allowed_domains: str = "sgrlogistics.us"
    # These addresses are admins as soon as they sign in.
    admin_emails: str = ""
    # When true, anyone else may sign in and ask for access; an admin approves or rejects.
    allow_access_requests: bool = True

    # Bounce checking needs Google's "read email" permission (gmail.readonly), a restricted scope:
    # outside users can only be given it after Google's yearly security assessment. Turn it off
    # (false) to publish the app with just "send email", which needs a simpler verification.
    allow_bounce_checking: bool = True

    # Highest daily limit a user may set for themselves.
    max_daily_cap: int = 2000
    # "Today" for daily limits and dates shown on screen.
    timezone: str = "America/New_York"

    # Local testing only: "fake" records emails instead of sending them, and the dev sign-in page
    # lets you sign in as any address without Google. Refused unless app_url is localhost.
    mail_backend: str = "gmail"
    dev_login: bool = False

    @property
    def domains(self):
        return {d.strip().lower().lstrip("@") for d in self.allowed_domains.split(",") if d.strip()}

    @property
    def admins(self):
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def is_local(self):
        return urlparse(self.app_url).hostname in ("localhost", "127.0.0.1")

    @property
    def secure_cookies(self):
        return self.app_url.startswith("https://")

    @property
    def redirect_uri(self):
        return self.app_url.rstrip("/") + "/auth/google/callback"

    def check(self):
        problems = []
        if len(self.secret_key) < 32:
            problems.append("SECRET_KEY must be set to at least 32 random characters.")
        if (self.dev_login or self.mail_backend == "fake") and not self.is_local:
            problems.append("DEV_LOGIN and MAIL_BACKEND=fake are for local testing only (APP_URL must be localhost).")
        if not self.dev_login and not (self.google_client_id and self.google_client_secret):
            problems.append("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set.")
        if problems:
            raise RuntimeError("Configuration problem:\n  - " + "\n  - ".join(problems))


@lru_cache
def get_settings():
    return Settings()
