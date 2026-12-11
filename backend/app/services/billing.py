"""Stripe billing for the Pro plan, without the Stripe library: Checkout for buying, the Customer
Portal for changing seats, cards and cancelling, and webhooks to learn what happened.

Set up in Stripe: one Product "Pro" with a recurring per-unit (per seat) monthly Price -> STRIPE_PRICE_PRO;
turn on the Customer Portal (allow quantity changes and cancellation); add a webhook endpoint
https://<site>/stripe/webhook for checkout.session.completed and customer.subscription.created,
.updated and .deleted -> STRIPE_WEBHOOK_SECRET."""
import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Organization, User
from ..security import UserError, audit
from . import orgs, plans

log = logging.getLogger("sgrmailer.billing")
API = "https://api.stripe.com/v1"


def stripe_request(method, path, data=None):
    """One Stripe API call. Raises UserError with Stripe's message when it fails."""
    s = get_settings()
    try:
        r = httpx.request(method, API + path, data=data, auth=(s.stripe_secret_key, ""), timeout=30)
    except httpx.HTTPError:
        raise UserError("Could not reach the payment service. Try again in a minute.") from None
    body = r.json() if r.content else {}
    if r.status_code >= 300:
        log.warning("Stripe %s %s failed: %s", method, path, body)
        msg = (body.get("error") or {}).get("message") or "The payment service refused the request."
        raise UserError(msg)
    return body


def _require_billing():
    if not get_settings().billing_enabled:
        raise UserError("Billing is not switched on for this site.")


def checkout_url(db: Session, user: User, seats: int) -> str:
    _require_billing()
    orgs.require_manager(user)
    s, org = get_settings(), user.org
    if plans.current(org) == "pro":
        raise UserError("Your team is already on Pro. Use Manage billing to change seats.")
    seats = max(int(seats or 1), len(orgs.members(db, org)))
    if seats > 200:
        raise UserError("For more than 200 seats, contact us.")
    base = s.app_url.rstrip("/")
    data = {
        "mode": "subscription",
        "line_items[0][price]": s.stripe_price_pro,
        "line_items[0][quantity]": seats,
        "success_url": base + "/team?billing=success",
        "cancel_url": base + "/team?billing=cancel",
        "client_reference_id": str(org.id),
        "metadata[org_id]": str(org.id),
        "subscription_data[metadata][org_id]": str(org.id),
        "allow_promotion_codes": "true",
    }
    if org.stripe_customer_id:
        data["customer"] = org.stripe_customer_id
    else:
        data["customer_email"] = user.email
    if s.trial_days and not org.stripe_subscription_id:  # one trial per team
        data["subscription_data[trial_period_days]"] = s.trial_days
    session = stripe_request("POST", "/checkout/sessions", data)
    audit(db, user.email, "billing_checkout", org.name, f"{seats} seats")
    db.commit()
    return session["url"]


def portal_url(user: User) -> str:
    _require_billing()
    orgs.require_manager(user)
    if not user.org.stripe_customer_id:
        raise UserError("Your team has no billing account yet. Choose a plan first.")
    session = stripe_request("POST", "/billing_portal/sessions", {
        "customer": user.org.stripe_customer_id, "return_url": get_settings().app_url.rstrip("/") + "/team"})
    return session["url"]


def cancel_subscription(org: Organization):
    """When a team is deleted. Failing to cancel must not stop the deletion: it is logged."""
    if not (get_settings().stripe_secret_key and org.stripe_subscription_id):
        return
    try:
        stripe_request("DELETE", f"/subscriptions/{org.stripe_subscription_id}")
    except UserError:
        log.error("could not cancel Stripe subscription %s of deleted team %s: cancel it in Stripe",
                  org.stripe_subscription_id, org.id)


# ------------------------------------------------------------------ webhooks
def verify(payload: bytes, header: str, secret: str, tolerance=300) -> bool:
    """Stripe-Signature: t=<unix time>,v1=<hex HMAC-SHA256 of "t.payload">[,v1=...]"""
    parts = [p.split("=", 1) for p in (header or "").split(",") if "=" in p]
    stamp = next((v for k, v in parts if k == "t"), "")
    sigs = [v for k, v in parts if k == "v1"]
    if not stamp.isdigit() or not sigs or abs(time.time() - int(stamp)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), stamp.encode() + b"." + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


def _find_org(db: Session, obj) -> Organization | None:
    oid = (obj.get("metadata") or {}).get("org_id") or obj.get("client_reference_id")
    org = db.get(Organization, int(oid)) if str(oid or "").isdigit() else None
    if org is None and obj.get("customer"):
        org = db.scalar(select(Organization).where(Organization.stripe_customer_id == obj["customer"]))
    return org


def _ts(value):
    return datetime.fromtimestamp(int(value), timezone.utc).replace(tzinfo=None) if value else None


def handle_event(db: Session, event: dict):
    kind, obj = event.get("type", ""), (event.get("data") or {}).get("object") or {}
    if kind == "checkout.session.completed":
        org = _find_org(db, obj)
        if org:
            org.stripe_customer_id = obj.get("customer") or org.stripe_customer_id
            org.stripe_subscription_id = obj.get("subscription") or org.stripe_subscription_id
    elif kind.startswith("customer.subscription."):
        org = _find_org(db, obj)
        if org is None or org.plan == "internal":
            log.warning("Stripe event %s for an unknown team", event.get("id"))
            return
        if org.stripe_subscription_id and obj.get("id") != org.stripe_subscription_id \
                and plans.current(org) == "pro" and kind != "customer.subscription.created":
            return  # an old subscription changing after a newer one took over
        items = ((obj.get("items") or {}).get("data") or [{}])
        item = items[0]
        org.stripe_customer_id = obj.get("customer") or org.stripe_customer_id
        org.stripe_subscription_id = obj.get("id") or org.stripe_subscription_id
        org.subscription_status = "canceled" if kind.endswith(".deleted") else obj.get("status", "")
        if (item.get("price") or {}).get("id") == get_settings().stripe_price_pro:
            org.plan = "pro"
        org.seats = max(int(item.get("quantity") or 1), 1)
        org.current_period_end = _ts(item.get("current_period_end") or obj.get("current_period_end"))
        audit(db, "stripe", kind.split(".")[-1] + "_subscription", org.name,
              f"status={org.subscription_status} seats={org.seats}")
    else:
        return
    db.commit()
