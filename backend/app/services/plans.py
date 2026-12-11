"""What each plan allows. The plan of a team comes from its Stripe subscription (see billing.py).

internal  the one company in private mode: no billing, the server's MAX_DAILY_CAP, any number of people
free      public sign-ups: 1 person, 50 emails a day
pro       paid per seat: as many people as seats bought, up to 2,000 emails a day each
          (Gmail's own limit is about 500 a day for personal accounts, 2,000 for Google Workspace)
"""
from ..config import get_settings
from ..models import Organization, User

FREE_DAILY_CAP = 50
PRO_DAILY_CAP = 2000
# Stripe statuses in which a subscription still gives the paid plan. past_due: Stripe is retrying
# the card; access ends when Stripe gives up and the status becomes unpaid or canceled.
PAID_STATUSES = {"active", "trialing", "past_due"}


def current(org: Organization | None) -> str:
    if org is None:
        return "free"
    if org.plan == "internal":
        return "internal"
    if org.plan == "pro" and org.subscription_status in PAID_STATUSES:
        return "pro"
    return "free"


def limits(org: Organization | None) -> dict:
    s = get_settings()
    key = current(org)
    if key == "internal":
        return {"plan": key, "name": "Company", "daily_cap": s.max_daily_cap, "seats": None}
    if key == "pro":
        return {"plan": key, "name": "Pro", "daily_cap": min(PRO_DAILY_CAP, s.max_daily_cap),
                "seats": max(org.seats or 1, 1)}
    return {"plan": key, "name": "Free", "daily_cap": min(FREE_DAILY_CAP, s.max_daily_cap), "seats": 1}


def effective_cap(user: User) -> int:
    """The daily limit actually used: the user's own setting, but never above the plan's."""
    return max(min(user.daily_cap, limits(user.org)["daily_cap"]), 0)


def catalog():
    """For the pricing cards."""
    s = get_settings()
    return [
        {"plan": "free", "name": "Free", "price": "$0", "per": "forever",
         "points": [f"{FREE_DAILY_CAP} emails a day", "1 person", "Carrier lists, templates, history",
                    "Unsubscribe links and bounce clean-up"]},
        {"plan": "pro", "name": "Pro", "price": s.pro_price_label, "per": "per person / month",
         "points": [f"Up to {min(PRO_DAILY_CAP, s.max_daily_cap):,} emails a day each (Gmail's limit applies)",
                    "Add teammates", "Everything in Free", "Priority support"]
         + ([f"{s.trial_days}-day free trial"] if s.trial_days else [])},
    ]
