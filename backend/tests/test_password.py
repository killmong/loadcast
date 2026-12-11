"""Email and password sign-up: always waits for an admin."""
from app.services import access


def _csrf(b):
    b.csrf = b.c.get("/api/session").json()["csrf"]


def signup(b, email, password="correct horse", **kw):
    _csrf(b)
    return b.post("/auth/password/signup", json={"email": email, "password": password, **kw})


def login(b, email, password):
    _csrf(b)
    r = b.post("/auth/password/login", json={"email": email, "password": password})
    if r.status_code == 200:
        _csrf(b)
    return r


def test_password_signup_waits_then_admin_approves(browser):
    b = browser()
    r = signup(b, "Jane@Partner.com", name="Jane", note="ABC Logistics")
    assert r.status_code == 200, r.text
    _csrf(b)
    me = b.me()
    assert me["email"] == "jane@partner.com" and me["status"] == "pending"
    assert b.get("/api/carriers").status_code == 403

    admin = browser()
    admin.sign_in("boss@sgrlogistics.us")
    jane = next(u for u in admin.get("/api/admin/users").json()["users"] if u["email"] == "jane@partner.com")
    assert jane["how"] == "password" and jane["request_note"] == "ABC Logistics"
    assert admin.post(f"/api/admin/users/{jane['id']}", json={"action": "approve"}).status_code == 200

    b2 = browser()
    assert login(b2, "jane@partner.com", "wrong pass").status_code == 400
    assert login(b2, "JANE@partner.com", "correct horse").status_code == 200
    assert b2.me()["status"] == "active"
    assert b2.get("/api/carriers").status_code == 200


def test_company_and_admin_addresses_are_not_trusted_with_a_password(browser):
    for email in ("ann@sgrlogistics.us", "boss@sgrlogistics.us"):
        b = browser()
        assert signup(b, email).status_code == 200
        _csrf(b)
        me = b.me()
        assert me["status"] == "pending" and me["role"] == "user"


def test_signup_rules(browser):
    b = browser()
    assert signup(b, "not-an-email").status_code == 400
    assert signup(b, "x@y.com", password="short").status_code == 400
    assert signup(b, "x@y.com").status_code == 200
    assert "already an account" in signup(browser(), "x@y.com").json()["detail"]
    # someone who signed in with Google has no password to guess
    g = browser()
    g.sign_in("ann@sgrlogistics.us")
    assert signup(browser(), "ann@sgrlogistics.us").status_code == 400
    assert login(browser(), "ann@sgrlogistics.us", "anything at all").status_code == 400


def test_csrf_required(browser):
    b = browser()
    r = b.c.post("/auth/password/signup", json={"email": "x@y.com", "password": "correct horse"})
    assert r.status_code == 403


def test_google_sign_in_clears_unapproved_password(browser):
    assert signup(browser(), "squat@sgrlogistics.us").status_code == 200
    real = browser()
    real.sign_in("squat@sgrlogistics.us")  # the real Workspace owner
    assert real.me()["status"] == "active"
    assert login(browser(), "squat@sgrlogistics.us", "correct horse").status_code == 400


def test_too_many_wrong_tries(browser):
    access._FAILS.clear()
    assert signup(browser(), "t@y.com").status_code == 200
    b = browser()
    for _ in range(access._FAIL_LIMIT):
        assert login(b, "t@y.com", "nope nope").status_code == 400
    r = login(b, "t@y.com", "correct horse")
    assert r.status_code == 400 and "Too many" in r.json()["detail"]
    access._FAILS.clear()
