"""Database tables. Every piece of mailing data belongs to exactly one user (user_id)."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored as UTC


class Base(DeclarativeBase):
    pass


class Organization(Base):
    """A customer team. Billing, seats and the mailing address in email footers belong to it.
    Mailing data (carriers, templates, lists) still belongs to each user."""
    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    postal_address: Mapped[str] = mapped_column(String(500), default="")
    plan: Mapped[str] = mapped_column(String(20), default="free")            # internal | free | pro
    seats: Mapped[int] = mapped_column(Integer, default=1)
    stripe_customer_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    stripe_subscription_id: Mapped[str] = mapped_column(String(100), default="")
    subscription_status: Mapped[str] = mapped_column(String(30), default="")  # Stripe's status
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"),
                                               nullable=True, index=True)
    org_role: Mapped[str | None] = mapped_column(String(20), nullable=True, default="member")  # owner | member
    name: Mapped[str] = mapped_column(String(200), default="")
    picture: Mapped[str] = mapped_column(String(500), default="")
    role: Mapped[str] = mapped_column(String(20), default="user")          # user | admin
    status: Mapped[str] = mapped_column(String(20), default="pending")     # active | pending | rejected | disabled
    how: Mapped[str] = mapped_column(String(20), default="")               # domain | invite | request | admin | signup | password
    # Set only for people who signed up with email and password (scrypt hash, see security.py).
    password_hash: Mapped[str] = mapped_column(String(300), default="")
    # One-time password reset link: only its SHA-256 is kept. Cleared when used.
    reset_token_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    reset_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reset_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    request_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str] = mapped_column(String(254), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # per-user preferences
    signature: Mapped[str] = mapped_column(Text, default="")
    daily_cap: Mapped[int] = mapped_column(Integer, default=300)
    delay_seconds: Mapped[float] = mapped_column(Float, default=3.0)
    last_values: Mapped[dict] = mapped_column(JSON, default=dict)          # last shipment details per template

    # Gmail connection (token is encrypted)
    gmail_token: Mapped[str] = mapped_column(Text, default="")
    gmail_scopes: Mapped[str] = mapped_column(Text, default="")
    gmail_connected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    bounce_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    org: Mapped[Organization | None] = relationship(lazy="joined")

    @property
    def is_admin(self):
        """Site admin: runs the whole site (users & access). Not the same as a team owner."""
        return self.role == "admin"


class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    invited_by: Mapped[str] = mapped_column(String(254))
    # Set when a team owner invited a teammate: they join that team.
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditEvent(Base):
    """Who did what in the admin area, and sign-ins."""
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    actor: Mapped[str] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(254), default="")
    detail: Mapped[str] = mapped_column(Text, default="")


class Carrier(Base):
    __tablename__ = "carriers"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    port: Mapped[str] = mapped_column(String(200))
    service: Mapped[str] = mapped_column(String(200), default="General")
    email: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(200), default="")
    __table_args__ = (UniqueConstraint("user_id", "port", "service", "email"),)


class CarrierSnapshot(Base):
    """The list as it was before a change, so "Undo last change" can go back (last 20 kept)."""
    __tablename__ = "carrier_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reason: Mapped[str] = mapped_column(String(200), default="")
    rows: Mapped[list] = mapped_column(JSON)


class RemovedCarrier(Base):
    """Carrier rows taken off because the address failed or bounced, so "Put back" can restore them."""
    __tablename__ = "removed_carriers"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    removed_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    port: Mapped[str] = mapped_column(String(200))
    service: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")


class Customer(Base):
    """A customer contact. `group` is the list it came from (one sheet of a workbook, renamable),
    so one group can be emailed at a time."""
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    group: Mapped[str] = mapped_column(String(60))
    email: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(200), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    city: Mapped[str] = mapped_column(String(60), default="")
    __table_args__ = (UniqueConstraint("user_id", "group", "email"),)


class CustomerSnapshot(Base):
    """The customer list as it was before a change, for "Undo last change" (last 20 kept)."""
    __tablename__ = "customer_snapshots"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    reason: Mapped[str] = mapped_column(String(200), default="")
    rows: Mapped[list] = mapped_column(JSON)


class RemovedCustomer(Base):
    """Customer rows taken off because the address failed or bounced, so "Put back" can restore them."""
    __tablename__ = "removed_customers"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    removed_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    group: Mapped[str] = mapped_column(String(60))
    email: Mapped[str] = mapped_column(String(254), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    company: Mapped[str] = mapped_column(String(200), default="")
    city: Mapped[str] = mapped_column(String(60), default="")


class Template(Base):
    __tablename__ = "templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    files: Mapped[list["TemplateFile"]] = relationship(cascade="all, delete-orphan", order_by="TemplateFile.name")
    __table_args__ = (UniqueConstraint("user_id", "name"),)


class TemplateFile(Base):
    """A file always attached when this template is sent."""
    __tablename__ = "template_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("templates.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    data: Mapped[bytes] = mapped_column(LargeBinary)


class Upload(Base):
    """A file attached to one send only. Removed after a day."""
    __tablename__ = "uploads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Unsubscribe(Base):
    __tablename__ = "unsubscribes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254))
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("user_id", "email"),)


class BadEmail(Base):
    """An address that failed to send or bounced.
    status: removed      taken off the carrier list; never emailed again
            not removed  bounced once in a way that may be temporary (e.g. full mailbox);
                         a second such bounce on another day removes it
            put back     the user put it back on the list"""
    __tablename__ = "bad_emails"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    happened_at: Mapped[datetime] = mapped_column(DateTime)
    email: Mapped[str] = mapped_column(String(254), index=True)
    what: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(300), default="")
    ports: Mapped[str] = mapped_column(String(500), default="")
    campaign: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(20))
    status_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SendJob(Base):
    __tablename__ = "send_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    campaign: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="running")   # running | done | stopped | failed
    total: Mapped[int] = mapped_column(Integer, default=0)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    left: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    events: Mapped[list] = mapped_column(JSON, default=list)              # last lines of progress
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SendLog(Base):
    """One row per email attempt."""
    __tablename__ = "send_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[int | None] = mapped_column(ForeignKey("send_jobs.id", ondelete="SET NULL"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=now)
    campaign: Mapped[str] = mapped_column(String(300))
    port: Mapped[str] = mapped_column(String(500))
    services: Mapped[str] = mapped_column(String(500))
    email: Mapped[str] = mapped_column(String(254))
    status: Mapped[str] = mapped_column(String(10))                       # sent | failed
    detail: Mapped[str] = mapped_column(String(300), default="")
    __table_args__ = (Index("ix_send_log_user_at", "user_id", "at"), Index("ix_send_log_user_campaign", "user_id", "campaign"))
