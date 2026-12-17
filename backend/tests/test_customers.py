"""The customer list, sending to customer groups, and follow-ups that skip people who replied."""
import time

from app.core import customer_import as ci
from app.core.google import FakeMailClient

# a messy customer sheet: header row, a DND row, one row with two companies' addresses
CUSTOMERS_CSV = ("Company,Contact name,Email,City,Notes\n"
                 "ACME IMPORTS LLC,Mr Jane Smith,jane@acmeimports.com,Atlanta,\n"
                 "Blue Harbor Trading,,orders@blueharbor.com,Savannah,\n"
                 "Delta Foods,Raj Patel,raj@deltafoods.com,Miami,DND\n"
                 "Mixed Row,,x@one.com; y@two.com,,\n").encode()


def import_customers(b, mode="replace", group=""):
    r = b.post("/api/customers/upload", files={"file": ("Key accounts.csv", CUSTOMERS_CSV, "text/csv")})
    assert r.status_code == 200, r.text
    up = r.json()
    sheet = up["sheets"][0]
    assert sheet["emails"] == 5 and sheet["dnd"] == 1 and sheet["group"] == "Key accounts"
    assert "records" not in sheet  # the screen gets counts and a sample, not the whole list
    r = b.post("/api/customers/apply", json={"upload_id": up["upload_id"], "mode": mode, "add_dnd": True,
                                             "sheets": [{"sheet": sheet["sheet"], "group": group or sheet["group"], "on": True}]})
    assert r.status_code == 200, r.text
    return r.json()


def test_reading_a_messy_sheet_keeps_only_names_that_fit():
    s = ci.read_sheet("Leads", [["Company", "Contact name", "Email"],
                                ["ACME IMPORTS LLC", "Mr Jane Smith", "jane@acmeimports.com"],
                                ["Acme Imports", "", "ops@forwarder.com"],
                                ["Mixed", "", "x@one.com, y@two.com"]])
    by = {r["email"]: r for r in s.records}
    assert by["jane@acmeimports.com"]["company"] == "Acme Imports LLC"
    assert by["jane@acmeimports.com"]["name"] == "Jane Smith"
    assert by["ops@forwarder.com"]["company"] == ""        # the name does not fit the forwarder's address
    assert by["x@one.com"]["company"] == by["y@two.com"]["company"] == ""


def test_customer_list_import_dnd_add_one_undo(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    out = import_customers(b)
    assert out["unique_emails"] == 5 and out["groups"] == 1 and out["dnd"] == 1
    me = b.me()
    assert me["customers"]["unique_emails"] == 5 and me["groups"] == [{"name": "Key accounts", "count": 5}]
    assert "raj@deltafoods.com" in [u["email"] for u in b.get("/api/lists").json()["unsubscribes"]]

    r = b.post("/api/customers/add-one", json={"email": "new@client.com", "group": "key ACCOUNTS", "name": "Lee"})
    assert r.status_code == 200 and "Key accounts" in r.json()["message"]
    assert b.get("/api/customers", params={"q": "client"}).json()["total"] == 1
    assert b.post("/api/customers/add-one", json={"email": "new@client.com", "group": "Key accounts"}).status_code == 400
    assert b.post("/api/customers/undo").status_code == 200
    assert b.get("/api/customers", params={"q": "client"}).json()["total"] == 0
    csv = b.get("/api/customers/download").text
    assert "group,email,name,company,city" in csv and "jane@acmeimports.com" in csv


def test_send_to_customers_then_follow_up_skips_replies(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    import_customers(b)
    b.post("/api/me/settings", json={"daily_cap": 300, "delay_seconds": 1})
    req = {"audience": "customers", "groups": ["Key accounts"], "template": "customer_intro", "values": {}}
    p = b.post("/api/send/preview", json=req).json()
    assert p["total"] == 5 and p["will_send"] == 4 and p["n_unsub"] == 1 and not p["problems"], p
    assert "Hi Jane," in p["preview_html"] and "Acme Imports LLC" in p["preview_html"]

    assert b.post("/api/send/start", json=req).status_code == 200
    done = b.wait_job(timeout=30)
    assert done["sent"] == 4, done
    campaign = done["campaign"]
    hist = b.get("/api/history").json()["campaigns"]
    assert hist[0]["campaign"] == campaign and hist[0]["to_customers"] is True

    # Jane replied; someone else at Blue Harbor replied; an out-of-office does not count
    later = int(time.time() * 1000) + 5000
    FakeMailClient.inbox[:] = [
        {"from": "Jane Smith <jane@acmeimports.com>", "subject": "Re: Drayage", "date_ms": later},
        {"from": "boss@blueharbor.com", "subject": "Re: Drayage", "date_ms": later},
        {"from": "x@one.com", "subject": "Automatic reply: away", "date_ms": later},
    ]
    try:
        fu = {"audience": "follow_up", "template": "customer_follow_up", "values": {},
              "follow_up": {"campaign": campaign, "days": 0, "skip_replied": True}}
        p = b.post("/api/send/preview", json=fu).json()
        status = {r["email"]: r["status"] for r in p["recipients"]}
        assert status["jane@acmeimports.com"] == "skip: replied"
        assert status["orders@blueharbor.com"] == "skip: someone at the same company replied"
        assert status["x@one.com"] == "will send" and status["y@two.com"] == "will send"
        assert p["will_send"] == 2 and p["n_held"] == 2

        # wait 3 days: everyone was emailed just now, so nobody is due yet
        p = b.post("/api/send/preview", json={**fu, "follow_up": {**fu["follow_up"], "days": 3}}).json()
        assert p["will_send"] == 0 and all(r["status"].startswith(("skip", "later")) for r in p["recipients"])

        # without skipping replies, Jane is included again
        p = b.post("/api/send/preview", json={**fu, "follow_up": {**fu["follow_up"], "skip_replied": False}}).json()
        assert p["will_send"] == 4
    finally:
        FakeMailClient.inbox.clear()


def test_bounced_customer_is_taken_off_and_put_back(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    r = b.post("/api/customers/upload", files={"file": ("c.csv", b"Email\ninvalid@acme.com\nok@acme.com\n", "text/csv")})
    up = r.json()
    b.post("/api/customers/apply", json={"upload_id": up["upload_id"], "mode": "replace",
                                         "sheets": [{"sheet": up["sheets"][0]["sheet"], "group": "Leads", "on": True}]})
    b.post("/api/me/settings", json={"daily_cap": 300, "delay_seconds": 1})
    req = {"audience": "customers", "groups": ["Leads"], "template": "customer_intro", "values": {}}
    assert b.post("/api/send/start", json=req).status_code == 200
    assert b.wait_job(timeout=20)["failed"] == 1
    assert b.get("/api/customers", params={"q": "invalid"}).json()["total"] == 0
    assert b.post("/api/lists/put-back", json={"email": "invalid@acme.com"}).json()["ports"] == ["Leads"]
    assert b.get("/api/customers", params={"q": "invalid"}).json()["total"] == 1


def test_customer_templates_added_on_first_import_for_older_accounts(browser):
    b = browser()
    b.sign_in("ann@sgrlogistics.us")
    for name in ("customer_intro", "customer_follow_up"):
        assert b.delete(f"/api/templates/{name}").status_code == 200
    import_customers(b)
    assert {"customer_intro", "customer_follow_up"} <= set(b.me()["templates"])
