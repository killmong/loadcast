"""The public version: free sign-up for everyone, unsubscribe links, legal pages, export and delete."""
import re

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


# ------------------------------------------------------------------ free for everyone
def test_everyone_is_free_with_the_full_daily_limit(public, browser):
    b = browser()
    assert b.sign_in("joe@truckco.com", "Joe") == "/"
    me = b.me()
    assert me["status"] == "active" and me["max_daily_cap"] == 2000  # the server's MAX_DAILY_CAP
    assert b.post("/api/me/settings", json={"daily_cap": 1500, "delay_seconds": 3}).status_code == 200
    assert b.post("/api/me/settings", json={"daily_cap": 1500, "delay_seconds": 1}).status_code == 200
    assert b.me()["delay_seconds"] == 1
    assert b.post("/api/me/settings", json={"daily_cap": 1500, "delay_seconds": 0.5}).status_code == 400
    s = b.get("/api/session").json()
    assert s["public"] and not s["billing"] and s["plans"] == []
    # no team page, no billing, even with Stripe keys set
    assert b.get("/api/team").status_code == 404
    assert b.post("/api/billing/checkout", json={"seats": 1}).status_code in (404, 405)  # no such route
    assert b.c.post("/stripe/webhook", content=b"{}").status_code == 404


def test_every_email_carries_the_server_name_and_address(public, browser):
    b = browser()
    b.sign_in("joe@truckco.com", "Joe")
    upload_list(b)
    req = {**SEND, "values": fill_values(b, "hot_load")}
    assert b.post("/api/send/preview", json=req).json()["problems"] == []  # nothing to type first
    FakeMailClient.outbox.clear()
    b.post("/api/send/start", json=req)
    b.wait_job()
    body = FakeMailClient.outbox[0]["body"]
    assert "1 Harbor Rd, Savannah, GA 31401" in body and "SGR Logistics" in body and "Joe's team" not in body
    url = re.search(r'href="http://localhost:8000(/u/[^"]+)"', body).group(1)
    assert "SGR Logistics" in browser().get(url).text


def test_sending_needs_a_mailing_address(public, browser, monkeypatch):
    monkeypatch.setattr(public, "company_address", "")
    monkeypatch.setattr(public, "operator_address", "")
    b = browser()
    b.sign_in("joe@truckco.com")
    upload_list(b)
    req = {**SEND, "values": fill_values(b, "hot_load")}
    p = b.post("/api/send/preview", json=req).json()
    assert any("Company details" in x for x in p["problems"])
    assert b.post("/api/send/start", json=req).status_code == 400
    assert b.post("/api/me/company", json={"name": "  ", "postal_address": "x"}).status_code == 400
    assert b.post("/api/me/company", json={"name": "Truck Co", "postal_address": "9 Dock St, Houston, TX"}).status_code == 200
    assert b.post("/api/send/preview", json=req).json()["problems"] == []


def test_company_details_go_in_every_email(public, browser):
    b = browser()
    b.sign_in("joe@truckco.com", "Joe")
    upload_list(b)
    assert b.me()["org"]["footer"] == {"name": "SGR Logistics", "address": "1 Harbor Rd, Savannah, GA 31401"}
    b.post("/api/me/company", json={"name": "Truck Co", "postal_address": "9 Dock St, Houston, TX 77001"})
    assert b.me()["org"]["footer"] == {"name": "Truck Co", "address": "9 Dock St, Houston, TX 77001"}
    FakeMailClient.outbox.clear()
    b.post("/api/send/start", json={**SEND, "values": fill_values(b, "hot_load")})
    b.wait_job()
    body = FakeMailClient.outbox[0]["body"]
    assert "Truck Co" in body and "9 Dock St, Houston, TX 77001" in body and "1 Harbor Rd" not in body
    url = re.search(r'href="http://localhost:8000(/u/[^"]+)"', body).group(1)
    assert "Truck Co" in browser().get(url).text


def test_only_admins_change_the_company_teams_details(public, browser):
    ann = browser()
    ann.sign_in("ann@sgrlogistics.us")  # joins the company team, not an admin
    assert not ann.me()["org"]["can_manage"]
    assert ann.post("/api/me/company", json={"name": "Mine", "postal_address": "x"}).status_code == 400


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
    assert "Stripe" not in terms.text + privacy.text and "free" in terms.text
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
