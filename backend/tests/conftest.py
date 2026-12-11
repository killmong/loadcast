import os
import time

os.environ.update(SECRET_KEY="t" * 40, DEV_LOGIN="true", MAIL_BACKEND="fake", APP_URL="http://localhost:8000",
                  ALLOWED_DOMAINS="sgrlogistics.us", ADMIN_EMAILS="boss@sgrlogistics.us",
                  ALLOW_ACCESS_REQUESTS="true", DATABASE_URL="sqlite:///:memory:",
                  COMPANY_ADDRESS="1 Harbor Rd, Savannah, GA 31401", SIGNUP_MODE="private")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app.core.google import FakeMailClient  # noqa: E402


@pytest.fixture
def app(monkeypatch, tmp_path):
    """A fresh database file per test, set up exactly as in production."""
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "database_url", f"sqlite:///{tmp_path / 'test.db'}")
    import app.main as main
    FakeMailClient.outbox.clear()
    yield main.create_app(start_background=False)
    if dbmod._engine is not None:
        dbmod._engine.dispose()


class Browser:
    """A signed-in person using the site."""

    def __init__(self, client: TestClient):
        self.c = client
        self.csrf = ""

    def sign_in(self, email, name=""):
        r = self.c.post("/auth/dev", data={"email": email, "name": name}, follow_redirects=False)
        assert r.status_code == 303, r.text
        self.csrf = self.c.get("/api/session").json()["csrf"]
        return r.headers["location"]

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, **kw):
        return self.c.post(url, headers={"X-CSRF-Token": self.csrf}, **kw)

    def delete(self, url, **kw):
        return self.c.delete(url, headers={"X-CSRF-Token": self.csrf}, **kw)

    def me(self):
        return self.c.get("/api/session").json()["user"]

    def wait_job(self, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            job = self.get("/api/send/job").json()["job"]
            if job and job["status"] != "running":
                return job
            time.sleep(0.05)
        raise AssertionError("job did not finish")


@pytest.fixture
def browser(app):
    def make():
        return Browser(TestClient(app))
    with TestClient(app):  # runs startup
        yield make
