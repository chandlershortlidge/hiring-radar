"""The robot visitor's door to its one test account (HIR-565, app/robot_sign_in.py)."""

import pytest
from fastapi.testclient import TestClient

from app import db
from app.accounts import SESSION_COOKIE, Settings
from app.api import create_app
from app.robot_sign_in import ROBOT_EMAIL
from tests.test_api import TAX

SITE = "https://testserver"
ON = Settings(enabled=True, site=SITE)
SECRET = "s" * 40


@pytest.fixture
def make(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: "2026-12-17T12:00:00Z")
    monkeypatch.delenv("HIRING_RADAR_ROBOT_SECRET", raising=False)

    def client(settings=ON, secret=SECRET):
        app = create_app(path, TAX, {}, account_settings=settings, robot_secret=secret)
        return TestClient(app, base_url=SITE, follow_redirects=False)

    client.path = path
    return client


def robot(c, secret=SECRET, origin=SITE, **body):
    headers = {"Origin": origin} if origin else {}
    if secret is not None:
        headers["X-Robot-Secret"] = secret
    return c.post("/api/auth/robot", headers=headers, json=body or None)


def test_the_right_secret_signs_in_the_robot_account(make):
    c = make()
    r = robot(c)
    assert r.status_code == 200
    assert r.json() == {"email": ROBOT_EMAIL}
    cookie = r.headers["set-cookie"]
    assert SESSION_COOKIE in cookie and "HttpOnly" in cookie and "Secure" in cookie
    assert "samesite=lax" in cookie.lower()
    me = c.get("/api/me")
    assert me.status_code == 200 and me.json() == {"email": ROBOT_EMAIL}


def test_it_never_opens_another_account_whatever_is_sent(make):
    c = make()
    conn = db.connect(make.path)
    conn.execute(
        "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)",
        ("ada@example.com", "2026-12-01T00:00:00Z", "2026-12-01T00:00:00Z"),
    )
    conn.commit()
    r = robot(c, email="ada@example.com", user_id=1)
    assert r.status_code == 200
    assert c.get("/api/me").json() == {"email": ROBOT_EMAIL}
    sessions = conn.execute(
        "SELECT u.email FROM session s JOIN user u ON u.id = s.user_id"
    ).fetchall()
    assert [s[0] for s in sessions] == [ROBOT_EMAIL]


@pytest.mark.parametrize("secret", [None, "", "wrong" * 10, SECRET[:-1], SECRET + "x"])
def test_a_wrong_or_missing_secret_is_refused_and_signs_in_no_one(make, secret):
    c = make()
    r = robot(c, secret=secret)
    assert r.status_code == 403
    assert SESSION_COOKIE not in r.headers.get("set-cookie", "")
    assert c.get("/api/me").status_code == 401


@pytest.mark.parametrize("origin", [None, "https://evil.example"])
def test_another_site_cannot_use_it(make, origin):
    c = make()
    assert robot(c, origin=origin).status_code == 403
    assert c.get("/api/me").status_code == 401


@pytest.mark.parametrize("secret", [None, "", "short", " " * 40, "s" * 31])
def test_without_a_usable_secret_on_the_server_the_address_does_not_exist(make, secret):
    c = make(secret=secret)
    assert robot(c, secret=secret or "x").status_code == 404


def test_with_accounts_off_the_address_does_not_exist(make):
    c = make(settings=Settings())
    assert robot(c).status_code == 404


def test_the_server_reads_the_secret_from_its_settings_file(make, monkeypatch):
    monkeypatch.setenv("HIRING_RADAR_ROBOT_SECRET", SECRET)
    c = make(secret=None)
    assert robot(c).status_code == 200


def test_the_robot_can_save_a_job_edit_its_profile_and_sign_out(make):
    """The path the robot walks after a deploy, at the server's end."""
    c = make()
    robot(c)
    origin = {"Origin": SITE}
    profile = {
        "role": "AI engineer",
        "seniority": ["mid"],
        "languages": [],
        "degree": "",
        "degree_field": "",
        "production": False,
        "skills": [],
    }
    assert c.put("/api/me/profile", json=profile, headers=origin).status_code == 200
    assert c.get("/api/me/profile").json()["profile"] == profile
    assert c.post("/api/auth/logout", headers=origin).status_code == 200
    assert c.get("/api/me").status_code == 401
