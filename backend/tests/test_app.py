from app.core.google import FakeMailClient

LIST_CSV = ("Port,Service,Email,Name\n"
            "\"Savannah, GA\",Hazmat,a@carrier1.com,ABC Trucking\n"
            "\"Savannah, GA\",Overweight,a@carrier1.com,ABC Trucking\n"
            "\"Savannah, GA\",Hazmat,b@carrier2.com,\n"
            "\"Savannah, GA\",General,invalid@carrier3.com,\n"
            "\"Charleston, SC\",General,c@carrier4.com,\n").encode()


def upload_list(b, mode="replace", data=LIST_CSV):
    r = b.post("/api/carriers/upload", files={"file": ("list.csv", data, "text/csv")})
    assert r.status_code == 200, r.text
    up = r.json()
    assert up["unique_emails"] == 4
    r = b.post("/api/carriers/apply", json={"upload_id": up["upload_id"], "mode": mode})
    assert r.status_code == 200, r.text
    return r.json()


SEND = {"port": "Savannah, GA", "services": [], "template": "hot_load", "values": {}}


def fill_values(b, template):
    fields = b.get(f"/api/templates/{template}").json()["fields"]
    return {f["name"]: "x" for f in fields if not f["optional"]}


# ------------------------------------------------------------------ access
def test_domain_user_gets_in_and_gets_starter_templates(browser):
    b = browser()
    assert b.sign_in("ann@sgrlogistics.us") == "/"
    me = b.me()
    assert me["status"] == "active" and me["role"] == "user"
    assert set(me["templates"]) == {"carrier_intro", "customer_follow_up", "customer_intro", "follow_up",
                                  "hot_load", "rate_request"}


def test_outsider_waits_for_approval_and_cannot_use_api(browser):
    b = browser()
    b.sign_in("joe@partner.com")
    assert b.me()["status"] == "pending"
    assert b.get("/api/carriers").status_code == 403
    assert b.post("/api/me/request-note", json={"note": "I work with SGR on Savannah loads"}).status_code == 200

    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    assert admin.me()["role"] == "admin"
    users = admin.get("/api/admin/users").json()["users"]
    joe = next(u for u in users if u["email"] == "joe@partner.com")
    assert joe["request_note"].startswith("I work")
    assert admin.post(f"/api/admin/users/{joe['id']}", json={"action": "approve"}).status_code == 200
    assert b.get("/api/carriers").status_code == 200


def test_invited_outsider_gets_in_directly(browser):
    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    r = admin.post("/api/admin/invites", json={"emails": "Kim@Other.com, lee@third.com"})
    assert r.json()["added"] == ["kim@other.com", "lee@third.com"]
    b = browser()
    b.sign_in("kim@other.com")
    assert b.me()["status"] == "active"


def test_domain_address_without_workspace_is_not_trusted(app):
    from app import db as dbmod
    from app.services import access
    dbmod.init_engine()
    with dbmod.session_scope() as db:
        u = access.sign_in(db, {"email": "fake@sgrlogistics.us", "email_verified": True, "hd": None})
        assert u.status == "pending"


def test_requests_off_refuses_strangers(browser, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "allow_access_requests", False)
    b = browser()
    assert "error=not_allowed" in b.sign_in("x@nowhere.com")


def test_non_admin_cannot_use_admin_api_and_csrf_is_required(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    assert b.get("/api/admin/users").status_code == 403
    assert b.c.post("/api/me/settings", json={"daily_cap": 10, "delay_seconds": 3}).status_code == 403


def test_admin_cannot_lock_out_fixed_admin(browser):
    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    me = next(u for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "boss@sgrlogistics.us")
    assert admin.post(f"/api/admin/users/{me['id']}", json={"action": "disable"}).status_code == 400


def test_disabled_user_loses_access_immediately(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    ann = next(u for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "ann@sgrlogistics.us")
    admin.post(f"/api/admin/users/{ann['id']}", json={"action": "disable"})
    assert b.get("/api/carriers").status_code == 403
    b.sign_in("ann@sgrlogistics.us")  # signing in again does not undo an admin's decision
    assert b.me()["status"] == "disabled"


# ------------------------------------------------------------------ per-user data
def test_users_never_see_each_others_data(browser):
    a, b = browser(), browser()
    a.sign_in("ann@sgrlogistics.us")
    b.sign_in("bob@sgrlogistics.us")
    upload_list(a)
    a.post("/api/templates", json={"name": "mine", "subject": "Hi", "body": "<div>Hello</div>"})
    assert b.get("/api/carriers").json()["total"] == 0
    assert "mine" not in b.get("/api/templates").json()["templates"]
    assert b.get("/api/templates/mine").status_code == 400


def test_carrier_list_upload_add_undo(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    out = upload_list(b)
    assert out["unique_emails"] == 4 and out["ports"] == 2
    assert b.post("/api/carriers/add-one", json={"email": "new@x.com", "port": "savannah, ga"}).status_code == 200
    rows = b.get("/api/carriers", params={"q": "new@"}).json()["rows"]
    assert rows[0]["port"] == "Savannah, GA"  # joined the existing spelling
    assert b.post("/api/carriers/undo").status_code == 200
    assert b.get("/api/carriers", params={"q": "new@"}).json()["total"] == 0
    csv_text = b.get("/api/carriers/download").text
    assert "a@carrier1.com" in csv_text


def test_template_save_fields_and_files(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    body = '<div>Hi {name|there}, rate to {delivery}?</div><div>Notes: {notes|}</div><script>alert(1)</script>'
    r = b.post("/api/templates", json={"name": "quote", "subject": "Rate {port}", "body": body}).json()
    assert "<script" not in r["body"]
    assert [(f["name"], f["optional"]) for f in r["fields"]] == [("delivery", False), ("notes", True)]
    r = b.post("/api/templates/quote/files", files={"file": ("rates.pdf", b"%PDF-1.4 data", "application/pdf")})
    assert r.json()["files"] == [{"name": "rates.pdf", "size": 13}]
    big = b.post("/api/templates/quote/files", files={"file": ("big.bin", b"0" * (3 * 1024 * 1024 + 1))})
    assert big.status_code == 400


# ------------------------------------------------------------------ sending
def test_preview_test_send_and_campaign(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    b.post("/api/signature", json={"body": "<div>Ann, SGR Logistics</div>"})
    req = {**SEND, "values": fill_values(b, "hot_load")}
    p = b.post("/api/send/preview", json=req).json()
    assert p["total"] == 3 and p["will_send"] == 3 and not p["problems"]
    assert "SGR Logistics" in p["preview_html"]

    r = b.post("/api/send/test", json=req)
    assert r.status_code == 200 and FakeMailClient.outbox[-1]["subject"].startswith("[TEST]")
    assert FakeMailClient.outbox[-1]["to"] == "ann@sgrlogistics.us"

    att = b.post("/api/attachments", files={"file": ("load.pdf", b"pdfdata")}).json()
    b.post("/api/me/settings", json={"daily_cap": 300, "delay_seconds": 2})
    job = b.post("/api/send/start", json={**req, "attachments": [att["id"]]})
    assert job.status_code == 200, job.text
    done = b.wait_job(timeout=20)
    assert done["sent"] == 2 and done["failed"] == 1, done
    assert all("load.pdf" in m["attachments"] for m in FakeMailClient.outbox[1:])

    # the refused address is recorded and taken off the list
    lists = b.get("/api/lists").json()
    assert [x["email"] for x in lists["bad"]] == ["invalid@carrier3.com"]
    assert b.get("/api/carriers", params={"q": "invalid"}).json()["total"] == 0

    # sending the same campaign again skips who already got it
    p2 = b.post("/api/send/preview", json=req).json()
    assert p2["will_send"] == 0 and p2["n_done"] == 2
    h = b.get("/api/history").json()
    assert h["campaigns"][0]["sent"] == 2 and h["sent_today"] == 2

    # put back restores it to the list
    assert b.post("/api/lists/put-back", json={"email": "invalid@carrier3.com"}).json()["ports"] == ["Savannah, GA"]


def test_daily_cap_and_do_not_email(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    b.post("/api/lists/unsubscribes", json={"text": "please remove A@carrier1.com"})
    b.post("/api/me/settings", json={"daily_cap": 1, "delay_seconds": 2})
    p = b.post("/api/send/preview", json={**SEND, "values": fill_values(b, "hot_load")}).json()
    statuses = {r["email"]: r["status"] for r in p["recipients"]}
    assert statuses["a@carrier1.com"] == "skip: on do-not-email list"
    assert p["will_send"] == 1 and p["later"] == 1


def test_missing_details_block_sending(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    r = b.post("/api/send/start", json=SEND)
    assert r.status_code == 400 and "Fill in" in r.json()["detail"]


def test_deleting_user_removes_their_data(browser):
    a = browser()
    a.sign_in("ann@sgrlogistics.us")
    upload_list(a)
    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    ann = next(u for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "ann@sgrlogistics.us")
    assert ann["carriers"] == 5
    assert admin.delete(f"/api/admin/users/{ann['id']}").status_code == 200
    from sqlalchemy import func, select
    from app import db as dbmod
    from app.models import Carrier, Template
    with dbmod.session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Carrier)) == 0
        assert db.scalar(select(func.count()).select_from(Template).where(Template.user_id == ann["id"])) == 0


def test_own_subject_replaces_template_subject_for_one_send(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    values = fill_values(b, "hot_load")
    template_subject = b.get("/api/templates/hot_load").json()["subject"]

    p = b.post("/api/send/preview", json={**SEND, "values": values, "subject": "  Need a truck   today  "}).json()
    assert p["subject"] == "Need a truck today" and p["problems"] == []

    FakeMailClient.outbox.clear()
    assert b.post("/api/send/test", json={**SEND, "values": values, "subject": "Need a truck today"}).status_code == 200
    assert FakeMailClient.outbox[-1]["subject"] == "[TEST] Need a truck today"

    FakeMailClient.outbox.clear()
    assert b.post("/api/send/start", json={**SEND, "values": values, "subject": "Need a truck today"}).status_code == 200
    b.wait_job()
    assert FakeMailClient.outbox and {m["subject"] for m in FakeMailClient.outbox} == {"Need a truck today"}

    # empty = the template's subject; the template itself is unchanged
    p = b.post("/api/send/preview", json={**SEND, "values": values, "subject": ""}).json()
    assert "Need a truck" not in p["subject"]
    assert b.get("/api/templates/hot_load").json()["subject"] == template_subject
    assert b.post("/api/send/preview", json={**SEND, "values": values, "subject": "x" * 501}).status_code == 400


def test_own_subject_makes_shipment_details_optional(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    upload_list(b)
    # the template's subject needs every detail
    p = b.post("/api/send/preview", json={**SEND, "values": {}}).json()
    assert any('"Delivery"' in x for x in p["problems"]) and any('"Equipment"' in x for x in p["problems"])
    # an own subject: empty details are fine, and their rows are left out of the email
    req = {**SEND, "values": {"weight": "40,000 lbs"}, "subject": "Need a truck today"}
    p = b.post("/api/send/preview", json=req).json()
    assert p["problems"] == []
    FakeMailClient.outbox.clear()
    assert b.post("/api/send/start", json=req).status_code == 200
    b.wait_job()
    body = FakeMailClient.outbox[0]["body"]
    assert "40,000 lbs" in body and ">Equipment<" not in body and ">Delivery<" not in body and "{" not in body
    # a detail the own subject uses is still needed
    p = b.post("/api/send/preview", json={**SEND, "values": {}, "subject": "Truck to {delivery}"}).json()
    assert any('"Delivery"' in x for x in p["problems"]) and not any('"Equipment"' in x for x in p["problems"])
