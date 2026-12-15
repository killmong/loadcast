"""Plans. Loadcast is free for everyone: one plan, no seats, no billing. The daily limit is the
server's MAX_DAILY_CAP (Gmail's own limit still applies: about 500 a day for personal accounts,
2,000 for Google Workspace). Teams and Stripe fields stay in the database but no longer limit anything.
"""
from ..config import get_settings
from ..models import Organization, User


def current(org: Organization | None) -> str:
    return "free"


def limits(org: Organization | None = None) -> dict:
    return {"plan": "free", "name": "Free", "daily_cap": get_settings().max_daily_cap, "seats": None}


def effective_cap(user: User) -> int:
    """The daily limit actually used: the user's own setting, but never above the server's."""
    return max(min(user.daily_cap, limits()["daily_cap"]), 0)


def catalog():
    """No price list: everything is free."""
    return []
