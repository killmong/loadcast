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
    # When true, people can also sign up with an email address and password instead of Google.
    # Those accounts always wait for an admin's approval, whatever the address or signup mode,
    # because nobody has checked that they own the address.
    allow_password_login: bool = True
    # "Forgot password" emails are sent from this address's connected Gmail. It must be a user of the
    # site who has connected Gmail. Empty: the first ADMIN_EMAILS address with Gmail connected.
    # If nobody qualifies, no email goes out and an admin makes the reset link on Users & access.
    password_reset_sender: str = ""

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

    # ---- public version
    # "private": one company (the original SGR set-up: domain staff, invites, approved requests).
    # "public": anyone with a verified Google account signs up and gets their own team on the Free plan.
    signup_mode: str = "private"
    product_name: str = "Loadcast"
    # Who runs the site: shown on the terms and privacy pages.
    operator_name: str = "SGR Logistics"
    operator_address: str = ""
    support_email: str = ""
    # Private mode only: the one company's mailing address, put in every email's footer (CAN-SPAM).
    # The postal address in every email footer (falls back to OPERATOR_ADDRESS).
    company_address: str = ""

    # Stripe billing (public mode). Leave empty to switch billing off.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_pro: str = ""          # a recurring per-seat price, e.g. price_123
    pro_price_label: str = "$10"        # shown on the pricing cards; must match the Stripe price
    trial_days: int = 14

    # Sending is paused for a user whose failed + bounced addresses in the last 7 days are above this
    # share of what they sent (after at least 50 emails). Protects everyone's Google app standing.
    max_bad_rate: float = 0.10

    @property
    def public(self):
        return self.signup_mode == "public"

    @property
    def billing_enabled(self):
        """Loadcast is free for everyone: no paid plans, so Stripe billing is always off."""
        return False

    @property
    def footer_name(self):
        """The sender shown in every email footer and on the unsubscribe page."""
        return self.operator_name

    @property
    def footer_address(self):
        """The postal address in every email footer (CAN-SPAM): COMPANY_ADDRESS, else OPERATOR_ADDRESS.
        Set on the server; nobody types it on the site."""
        return (self.company_address or self.operator_address).strip()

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
        if self.signup_mode not in ("private", "public"):
            problems.append('SIGNUP_MODE must be "private" or "public".')
        if self.public and not (self.support_email and self.operator_address):
            problems.append("SUPPORT_EMAIL and OPERATOR_ADDRESS must be set in public mode (terms, privacy).")
        if self.stripe_secret_key and not self.stripe_webhook_secret:
            problems.append("STRIPE_WEBHOOK_SECRET must be set when STRIPE_SECRET_KEY is.")
        if problems:
            raise RuntimeError("Configuration problem:\n  - " + "\n  - ".join(problems))


@lru_cache
def get_settings():
    return Settings()
