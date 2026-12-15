"""The public version: sign-up with teams, plans, unsubscribe links, Stripe billing, export and delete."""
import hashlib
import hmac
import json
import re
import time

import pytest
from sqlalchemy import func, select

from app.core.google import FakeMailClient
from tests.test_app import SEND, fill_values, upload_list


@pytest.fixture
def public(monkeypatch):
    from app.config import get_settings
    s = get_settings()
    for k, v in dict(signup_mode="public", support_email="help@mailer.test", operator_address="1 Main St",
                     stripe_secret_key="sk_test_x", stripe_webhook_secret="whsec_test",
                     stripe_price_pro="price_pro").items():
        monkeypatch.setattr(s, k, v)
    return s


def set_address(b, address="9 Dock St, Houston, TX 77001"):
    team = b.get("/api/team").json()
    r = b.post("/api/team", json={"name": team["name"], "postal_address": address})
    assert r.status_code == 200, r.text


def webhook(b, event, secret="whsec_test", stamp=None):
    body = json.dumps(event).encode()
    t = str(stamp or int(time.time()))
    sig = hmac.new(secret.encode(), t.encode() + b"." + body, hashlib.sha256).hexdigest()
    return b.c.post("/stripe/webhook", content=body, headers={"Stripe-Signature": f"t={t},v1={sig}"})


def subscription_event(org_id, status="active", seats=3, kind="customer.subscription.updated"):
    return {"id": "evt_1", "type": kind, "data": {"object": {
        "id": "sub_1", "customer": "cus_1", "status": status, "metadata": {"org_id": str(org_id)},
        "items": {"data": [{"price": {"id": "price_pro"}, "quantity": seats,
                            "current_period_end": int(time.time()) + 86400 * 30}]}}}}


def org_id_of(email):
    from app import db as dbmod
    from app.models import User
    with dbmod.session_scope() as db:
        return db.scalar(select(User.org_id).where(User.email == email))


# ------------------------------------------------------------------ sign-up and plans
def test_anyone_signs_up_into_own_free_team(public, browser):
    b = browser()
    assert b.sign_in("joe@truckco.com", "Joe") == "/"
    me = b.me()
    assert me["status"] == "active"
    assert me["org"] == {"name": "Joe's team", "plan": "free", "plan_name": "Free", "can_manage": True,
                         "has_address": False}
    assert me["daily_cap"] == 50 and me["max_daily_cap"] == 50
    assert b.post("/api/me/settings", json={"daily_cap": 51, "delay_seconds": 3}).status_code == 400
    s = b.get("/api/session").json()
    assert s["public"] and s["billing"] and [p["plan"] for p in s["plans"]] == ["free", "pro"]


def test_free_plan_has_one_seat_and_pro_adds_teammates(public, browser):
    owner = browser()
    owner.sign_in("joe@truckco.com", "Joe")
    r = owner.post("/api/team/invites", json={"emails": "amy@truckco.com"})
    assert r.status_code == 400 and "Upgrade to Pro" in r.json()["detail"]

    assert webhook(owner, subscription_event(org_id_of("joe@truckco.com"), seats=2)).status_code == 200
    assert owner.me()["org"]["plan"] == "pro" and owner.me()["max_daily_cap"] == 2000
    assert owner.post("/api/team/invites", json={"emails": "amy@truckco.com"}).status_code == 200
    assert owner.post("/api/team/invites", json={"emails": "bo@truckco.com"}).status_code == 400  # 2 seats

    amy = browser()
    amy.sign_in("amy@truckco.com")
    assert amy.me()["org"]["name"] == "Joe's team" and not amy.me()["org"]["can_manage"]
    team = owner.get("/api/team").json()
    assert [m["email"] for m in team["members"]] == ["joe@truckco.com", "amy@truckco.com"]
    assert team["seats_used"] == 2 and team["invites"] == []
    assert amy.post("/api/team/invites", json={"emails": "x@y.com"}).status_code == 400  # not the owner

    # cancelled subscription: back to Free limits, nobody is thrown out
    webhook(owner, subscription_event(org_id_of("joe@truckco.com"), kind="customer.subscription.deleted"))
    assert owner.me()["org"]["plan"] == "free" and amy.me()["daily_cap"] == 50


def test_webhook_rejects_bad_or_old_signatures(public, browser):
    b = browser()
    b.sign_in("joe@truckco.com")
    ev = subscription_event(org_id_of("joe@truckco.com"))
    assert webhook(b, ev, secret="wrong").status_code == 400
    assert webhook(b, ev, stamp=int(time.time()) - 3600).status_code == 400
    assert b.me()["org"]["plan"] == "free"


def test_checkout_and_portal_call_stripe(public, browser, monkeypatch):
    from app.services import billing
    calls = []

    def fake(method, path, data=None):
        calls.append((method, path, data))
        return {"url": "https://checkout.stripe.test/s/1"}
    monkeypatch.setattr(billing, "stripe_request", fake)
    b = browser()
    b.sign_in("joe@truckco.com")
    assert b.post("/api/billing/portal").status_code == 400  # no customer yet
    r = b.post("/api/billing/checkout", json={"seats": 3})
    assert r.json()["url"].startswith("https://checkout.stripe.test")
    _, path, data = calls[0]
    assert path == "/checkout/sessions" and data["line_items[0][quantity]"] == 3
    assert data["subscription_data[metadata][org_id]"] == str(org_id_of("joe@truckco.com"))
    assert data["customer_email"] == "joe@truckco.com" and data["subscription_data[trial_period_days]"] == 14


def test_company_accounts_have_no_plan_limits_in_public_mode(public, browser):
    ann = browser()
    ann.sign_in("ann@sgrlogistics.us", "Ann")
    me = ann.me()
    assert me["org"]["plan"] == "internal" and me["org"]["plan_name"] == "Company"
    assert me["max_daily_cap"] == 2000  # the server's MAX_DAILY_CAP, not Free's 50
    assert ann.post("/api/me/settings", json={"daily_cap": 1500, "delay_seconds": 3}).status_code == 200
    team = ann.get("/api/team").json()
    assert team["catalog"] == [] and team["plan"]["seats"] is None

    # a second company account joins the same company team, no seat limit
    bob = browser()
    bob.sign_in("bob@sgrlogistics.us")
    assert org_id_of("bob@sgrlogistics.us") == org_id_of("ann@sgrlogistics.us")

    # outsiders still get their own Free team
    joe = browser()
    joe.sign_in("joe@truckco.com")
    assert joe.me()["org"]["plan"] == "free" and joe.me()["max_daily_cap"] == 50


def test_site_admin_with_any_address_gets_company_plan(public, browser, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "admin_emails", "owner@gmail.com")
    b = browser()
    b.sign_in("owner@gmail.com")
    assert b.me()["org"]["plan"] == "internal" and b.me()["max_daily_cap"] == 2000


def test_company_account_on_free_team_moves_to_company_plan(public, browser, monkeypatch):
    from app import db as dbmod
    from app.models import Organization, User
    from app.services import orgs
    ann = browser()
    ann.sign_in("ann@sgrlogistics.us")
    # as if the account was made before this change: alone on a Free team
    with dbmod.session_scope() as db:
        u = db.scalar(select(User).where(User.email == "ann@sgrlogistics.us"))
        orgs.new_team(db, u)
    old = org_id_of("ann@sgrlogistics.us")
    ann.sign_in("ann@sgrlogistics.us")  # next sign-in moves it
    assert ann.me()["org"]["plan"] == "internal"
    with dbmod.session_scope() as db:
        assert db.get(Organization, old) is None  # the empty Free team is gone


def test_billing_is_off_in_private_mode(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    assert b.me()["org"]["plan"] == "internal"
    assert b.post("/api/billing/checkout", json={"seats": 1}).status_code == 400
    assert b.c.post("/stripe/webhook", content=b"{}").status_code == 404


# ------------------------------------------------------------------ compliance
def test_sending_needs_a_mailing_address(public, browser):
    b = browser()
    b.sign_in("joe@truckco.com")
    upload_list(b)
    req = {**SEND, "values": fill_values(b, "hot_load")}
    p = b.post("/api/send/preview", json=req).json()
    assert any("mailing address" in x for x in p["problems"])
    assert b.post("/api/send/start", json=req).status_code == 400
    set_address(b)
    assert b.post("/api/send/preview", json=req).json()["problems"] == []


def test_every_email_has_unsubscribe_link_that_works(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    req = {**SEND, "values": fill_values(b, "hot_load")}
    b.post("/api/send/start", json=req)
    b.wait_job()
    mail = next(m for m in FakeMailClient.outbox if m["to"] == "b@carrier2.com")
    assert "1 Harbor Rd, Savannah, GA 31401" in mail["body"]
    url = re.search(r'href="http://localhost:8000(/u/[^"]+)"', mail["body"]).group(1)
    assert mail["headers"]["List-Unsubscribe"] == f"<http://localhost:8000{url}>"
    assert mail["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    anon = browser()
    page = anon.get(url)
    assert page.status_code == 200 and "b@carrier2.com" in page.text  # GET alone changes nothing
    assert "b@carrier2.com" not in [u["email"] for u in b.get("/api/lists").json()["unsubscribes"]]
    assert anon.c.post(url, data={"List-Unsubscribe": "One-Click"}).status_code == 200
    assert "b@carrier2.com" in [u["email"] for u in b.get("/api/lists").json()["unsubscribes"]]

    tampered = url[:-3] + ("aaa" if not url.endswith("aaa") else "bbb")
    assert anon.c.post(tampered).status_code == 404


def test_many_bounces_pause_sending(browser):
    from app import db as dbmod
    from app.models import BadEmail, SendLog, User, now
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    with dbmod.session_scope() as db:
        uid = db.scalar(select(User.id).where(User.email == "ann@sgrlogistics.us"))
        db.add_all([SendLog(user_id=uid, campaign="old", port="p", services="s", email=f"x{i}@c.com",
                            status="sent") for i in range(60)])
        db.add_all([BadEmail(user_id=uid, happened_at=now(), email=f"x{i}@c.com", what="bounced",
                             status="removed") for i in range(10)])
    p = b.post("/api/send/preview", json={**SEND, "values": fill_values(b, "hot_load")}).json()
    assert any("Sending is paused" in x for x in p["problems"])


def test_legal_pages(public, browser):
    b = browser()
    terms, privacy = b.get("/terms"), b.get("/privacy")
    assert terms.status_code == privacy.status_code == 200
    assert "CAN-SPAM" in terms.text and "Limited Use" in privacy.text and "help@mailer.test" in privacy.text
    example = b.get("/example-carrier-list.csv")
    assert example.status_code == 200 and "attachment" in example.headers["content-disposition"]
    assert example.text.lstrip("\ufeff").startswith("port,service,email,name")


def test_privacy_policy_matches_gmail_permissions(public, browser, monkeypatch):
    b = browser()
    assert "gmail.readonly" in b.get("/privacy").text          # bounce checking allowed: read access disclosed
    monkeypatch.setattr(public, "allow_bounce_checking", False)
    text = b.get("/privacy").text
    assert "gmail.send" in text and "gmail.readonly" not in text and "cannot and do not read" in text


# ------------------------------------------------------------------ export and delete
def test_export_and_delete_own_account(public, browser):
    from app import db as dbmod
    from app.models import Carrier, Organization, User
    b = browser()
    b.sign_in("joe@truckco.com")
    upload_list(b)
    r = b.get("/api/me/export")
    data = r.json()
    assert "attachment" in r.headers["content-disposition"]
    assert len(data["carriers"]) == 5 and data["account"]["email"] == "joe@truckco.com"

    assert b.post("/api/me/delete", json={"confirm_email": "nope"}).status_code == 400
    assert b.post("/api/me/delete", json={"confirm_email": "JOE@truckco.com "}).status_code == 200
    assert b.get("/api/session").json()["user"] is None
    with dbmod.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
        assert db.scalar(select(func.count()).select_from(Carrier)) == 0
        assert db.scalar(select(func.count()).select_from(Organization)) == 0


def test_owner_leaving_hands_team_to_member(public, browser):
    owner = browser()
    owner.sign_in("joe@truckco.com")
    webhook(owner, subscription_event(org_id_of("joe@truckco.com"), seats=2))
    owner.post("/api/team/invites", json={"emails": "amy@truckco.com"})
    amy = browser()
    amy.sign_in("amy@truckco.com")
    owner.post("/api/me/delete", json={"confirm_email": "joe@truckco.com"})
    assert amy.me()["org"]["can_manage"] and amy.me()["org"]["plan"] == "pro"


def test_removed_member_keeps_account_in_own_team(public, browser):
    owner = browser()
    owner.sign_in("joe@truckco.com")
    webhook(owner, subscription_event(org_id_of("joe@truckco.com"), seats=2))
    owner.post("/api/team/invites", json={"emails": "amy@truckco.com"})
    amy = browser()
    amy.sign_in("amy@truckco.com", "Amy")
    upload_list(amy)
    amy_id = next(m["id"] for m in owner.get("/api/team").json()["members"] if m["email"] == "amy@truckco.com")
    assert owner.delete(f"/api/team/members/{amy_id}").status_code == 200
    assert amy.me()["org"]["name"] == "Amy's team" and amy.me()["org"]["plan"] == "free"
    assert amy.me()["list"]  # her carriers are still there
