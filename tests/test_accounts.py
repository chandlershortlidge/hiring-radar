"""Sign-in on the server (HIR-561, app/accounts.py): emailed links, Google, sessions,
sign-out, the switch that keeps it all off, and the web server letting it through."""

import base64
import json
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import accounts, db
from app.accounts import SESSION_COOKIE, Settings, token_hash
from app.api import create_app
from tests.test_admin import asks_for_password
from tests.test_api import TAX
from tests.test_discovery import CADDYFILE

SITE = "https://testserver"
ON = Settings(
    enabled=True,
    site=SITE,
    google_client_id="cid",
    google_client_secret="secret",
    resend_api_key="re_key",
)
T0 = "2026-12-06T12:00:00Z"


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def move(self, **delta):
        self.now = accounts.later(self.now, **delta)


class Mail:
    def __init__(self):
        self.sent = []

    def __call__(self, to, subject, text):
        self.sent.append((to, subject, text))

    def last_link(self):
        return next(w for w in self.sent[-1][2].split() if w.startswith(SITE))


class FakeGoogle:
    def __init__(self, info):
        self.info, self.calls = info, []

    def exchange(self, code, verifier, redirect_uri):
        self.calls.append((code, verifier, redirect_uri))
        return "access"

    def userinfo(self, access_token):
        return self.info


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    clock, mail = Clock(), Mail()
    google = FakeGoogle({"sub": "g-123", "email": "Ada@Example.com", "email_verified": True})
    monkeypatch.setattr("app.api.now_iso", clock)

    def client(settings=ON, **kw):
        app = create_app(path, TAX, {}, account_settings=settings, mailer=mail, google=google)
        return TestClient(app, base_url=SITE, follow_redirects=False, **kw)

    class Env:
        pass

    e = Env()
    e.path, e.clock, e.mail, e.google, e.client = path, clock, mail, google, client
    e.conn = lambda: db.connect(path)
    return e


def ask(client, email, next_page=None, origin=SITE):
    body = {"email": email} | ({"next": next_page} if next_page else {})
    return client.post("/api/auth/email", json=body, headers={"Origin": origin} if origin else {})


def sign_in_by_email(env, client, email="ada@example.com", next_page="/berlin"):
    assert ask(client, email, next_page).status_code == 200
    link = env.mail.last_link()
    return client.get(link.removeprefix(SITE))


# --- the switch ---------------------------------------------------------------------------


def test_switched_off_every_account_address_is_unknown(env):
    c = env.client(Settings())
    assert c.get("/api/me").status_code == 404
    assert ask(c, "ada@example.com").status_code == 404
    assert c.get("/api/auth/google").status_code == 404
    assert c.post("/api/auth/logout", headers={"Origin": SITE}).status_code == 404
    assert env.mail.sent == []


def test_the_switch_and_keys_come_from_the_servers_settings():
    s = Settings.from_env(
        {
            "HIRING_RADAR_ACCOUNTS": " On ",
            "GOOGLE_CLIENT_ID": "a",
            "GOOGLE_CLIENT_SECRET": "b",
            "RESEND_API_KEY": "c",
        }
    )
    assert s == Settings(True, "https://hiringradar.app", "a", "b", "c")
    assert Settings.from_env({}).enabled is False
    assert Settings.from_env({"HIRING_RADAR_ACCOUNTS": "yes"}).enabled is False


# --- the emailed link ---------------------------------------------------------------------


def test_an_emailed_link_signs_in_and_goes_back_to_the_page(env):
    c = env.client()
    r = sign_in_by_email(env, c)
    assert r.status_code == 303 and r.headers["location"] == "/berlin"
    assert c.get("/api/me").json() == {"email": "ada@example.com"}
    to, subject, text = env.mail.sent[0]
    assert to == "ada@example.com" and "sign-in" in subject
    assert "<" not in text and "15 minutes" in text  # plain text: no pixel, no markup


def test_the_link_and_the_session_are_stored_only_as_hashes(env):
    c = env.client()
    sign_in_by_email(env, c)
    link_token = parse_qs(urlparse(env.mail.last_link()).query)["token"][0]
    cookie = c.cookies[SESSION_COOKIE]
    conn = env.conn()
    dump = "\n".join(conn.iterdump())
    assert link_token not in dump and cookie not in dump
    assert conn.execute("SELECT token_hash FROM login_token").fetchone()[0] == token_hash(
        link_token
    )
    assert conn.execute("SELECT id FROM session").fetchone()[0] == token_hash(cookie)


def test_a_link_works_once(env):
    c = env.client()
    ask(c, "ada@example.com")
    path = env.mail.last_link().removeprefix(SITE)
    assert c.get(path).status_code == 303
    again = env.client().get(path)
    assert again.status_code == 400 and "already used" in again.text
    assert SESSION_COOKIE not in again.cookies


def test_a_link_expires_after_15_minutes(env):
    c = env.client()
    ask(c, "ada@example.com")
    path = env.mail.last_link().removeprefix(SITE)
    env.clock.move(minutes=15)
    r = c.get(path)
    assert r.status_code == 400 and "expired" in r.text
    assert c.get("/api/me").status_code == 401


def test_a_link_one_second_before_expiry_still_works(env):
    c = env.client()
    ask(c, "ada@example.com")
    env.clock.move(minutes=14, seconds=59)
    assert c.get(env.mail.last_link().removeprefix(SITE)).status_code == 303


def test_a_made_up_token_is_refused(env):
    c = env.client()
    assert c.get("/api/auth/email/callback?token=nope").status_code == 400
    assert c.get("/api/auth/email/callback").status_code == 400


def test_an_unknown_email_gets_the_same_answer_as_a_known_one(env):
    c = env.client()
    sign_in_by_email(env, c, "known@example.com")
    known = ask(env.client(), "known@example.com")
    unknown = ask(env.client(), "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert known.headers.get("set-cookie") == unknown.headers.get("set-cookie") is None
    conn = env.conn()
    assert [r[0] for r in conn.execute("SELECT email FROM user")] == ["known@example.com"]


def test_five_links_per_email_per_hour(env):
    c = env.client()
    for _ in range(5):
        assert ask(c, "ada@example.com").status_code == 200
    assert ask(c, " ADA@example.com ").status_code == 429  # the same address, written otherwise
    assert len(env.mail.sent) == 5
    assert ask(c, "bob@example.com").status_code == 200  # another address is not held back
    env.clock.move(hours=1)
    assert ask(c, "ada@example.com").status_code == 200


def test_twenty_links_per_visitor_address_per_hour(env):
    c = env.client()
    for i in range(20):
        assert ask(c, f"p{i}@example.com").status_code == 200
    assert ask(c, "p20@example.com").status_code == 429
    assert len(env.mail.sent) == 20


def test_the_per_address_count_forgets_after_an_hour():
    t = [0.0]
    limit = accounts.PerHour(2, clock=lambda: t[0])
    assert limit.take("1.2.3.4") and limit.take("1.2.3.4") and not limit.take("1.2.3.4")
    assert limit.take("5.6.7.8")
    t[0] = 3600.0
    assert limit.take("1.2.3.4")


def test_not_an_email_is_refused(env):
    assert ask(env.client(), "not-an-email").status_code == 422
    assert env.mail.sent == []


@pytest.mark.parametrize(
    "raw,kept",
    [
        ("/berlin?skill=python", "/berlin?skill=python"),
        ("//evil.example/x", "/"),
        ("/\\evil.example", "/"),
        ("https://evil.example", "/"),
        ("/a\nb", "/"),
        (None, "/"),
        (["/x"], "/"),
    ],
)
def test_after_sign_in_a_person_only_goes_to_a_page_of_this_site(raw, kept):
    assert accounts.safe_next(raw) == kept


def test_the_link_cannot_send_a_person_to_another_site(env):
    c = env.client()
    ask(c, "ada@example.com", "//evil.example")
    link = env.mail.last_link()
    assert parse_qs(urlparse(link).query)["next"] == ["/"]
    r = c.get(link.removeprefix(SITE).replace("next=%2F", "next=%2F%2Fevil.example"))
    assert r.headers["location"] == "/"


# --- CSRF ---------------------------------------------------------------------------------


@pytest.mark.parametrize("origin", [None, "https://evil.example", "http://testserver", "null"])
def test_writes_from_anywhere_but_the_site_are_refused(env, origin):
    c = env.client()
    assert ask(c, "ada@example.com", origin=origin).status_code == 403
    headers = {"Origin": origin} if origin else {}
    assert c.post("/api/auth/logout", headers=headers).status_code == 403
    assert env.mail.sent == []


# --- sessions and sign-out ----------------------------------------------------------------


def test_the_session_cookie_is_secure_http_only_lax_and_lasts_30_days(env):
    c = env.client()
    r = sign_in_by_email(env, c)
    cookie = r.headers["set-cookie"]
    parts = [p.strip().lower() for p in cookie.split(";")]
    assert parts[0].startswith(f"{SESSION_COOKIE}=")
    assert "secure" in parts and "httponly" in parts and "samesite=lax" in parts
    assert f"max-age={30 * 86400}" in parts and "path=/" in parts
    conn = env.conn()
    assert conn.execute("SELECT created_at, expires_at FROM session").fetchone()[:] == (
        T0,
        "2027-01-05T12:00:00Z",
    )


def test_a_session_ends_after_30_days(env):
    c = env.client()
    sign_in_by_email(env, c)
    env.clock.move(days=30)
    assert c.get("/api/me").status_code == 401


def test_me_without_a_session_is_401(env):
    c = env.client()
    assert c.get("/api/me").status_code == 401
    c.cookies.set(SESSION_COOKIE, "made-up", domain="testserver")
    assert c.get("/api/me").status_code == 401


def test_sign_out_ends_the_session_on_the_server_too(env):
    c = env.client()
    sign_in_by_email(env, c)
    cookie = c.cookies[SESSION_COOKIE]
    r = c.post("/api/auth/logout", headers={"Origin": SITE})
    assert r.status_code == 200 and r.json() == {"signed_in": False}
    assert "max-age=0" in r.headers["set-cookie"].lower()
    assert env.conn().execute("SELECT count(*) FROM session").fetchone()[0] == 0
    # The old cookie, kept by someone, no longer signs anyone in.
    other = env.client()
    other.cookies.set(SESSION_COOKIE, cookie, domain="testserver")
    assert other.get("/api/me").status_code == 401


def test_sign_out_without_a_session_is_fine(env):
    assert env.client().post("/api/auth/logout", headers={"Origin": SITE}).status_code == 200


# --- Google -------------------------------------------------------------------------------


def start_google(c, next_page="/jobs/3"):
    r = c.get(f"/api/auth/google?next={next_page}")
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    return r, {k: v[0] for k, v in q.items()}


def test_google_sends_the_person_to_google_with_state_and_pkce(env):
    c = env.client()
    r, q = start_google(c)
    assert r.headers["location"].startswith(accounts.GOOGLE_AUTH)
    assert q["client_id"] == "cid" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == f"{SITE}/api/auth/google/callback"
    assert q["scope"] == "openid email" and len(q["state"]) >= 40
    held = json.loads(base64.urlsafe_b64decode(c.cookies[accounts.OAUTH_COOKIE]))
    assert accounts.pkce_challenge(held["verifier"]) == q["code_challenge"]
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_google_signs_in_and_goes_back_to_the_page(env):
    c = env.client()
    _, q = start_google(c)
    r = c.get(f"/api/auth/google/callback?code=abc&state={q['state']}")
    assert r.status_code == 303 and r.headers["location"] == "/jobs/3"
    assert c.get("/api/me").json() == {"email": "ada@example.com"}
    [(code, verifier, redirect)] = env.google.calls
    assert code == "abc" and accounts.pkce_challenge(verifier) == q["code_challenge"]


def test_google_state_mismatch_is_refused(env):
    c = env.client()
    start_google(c)
    r = c.get("/api/auth/google/callback?code=abc&state=forged")
    assert r.status_code == 400
    assert env.google.calls == [] and c.get("/api/me").status_code == 401


def test_google_callback_without_the_start_is_refused(env):
    """Someone else's state, sent to a browser that never began a Google sign-in."""
    _, q = start_google(env.client())
    fresh = env.client()
    assert fresh.get(f"/api/auth/google/callback?code=abc&state={q['state']}").status_code == 400
    assert env.google.calls == []


def test_google_unverified_email_is_refused(env):
    env.google.info = {"sub": "g-9", "email": "x@example.com", "email_verified": False}
    c = env.client()
    _, q = start_google(c)
    assert c.get(f"/api/auth/google/callback?code=abc&state={q['state']}").status_code == 400
    assert env.conn().execute("SELECT count(*) FROM user").fetchone()[0] == 0


def test_google_and_an_emailed_link_to_one_address_are_one_account(env):
    c = env.client()
    sign_in_by_email(env, c, "ada@example.com")
    g = env.client()
    _, q = start_google(g)
    g.get(f"/api/auth/google/callback?code=abc&state={q['state']}")
    conn = env.conn()
    assert conn.execute("SELECT count(*) FROM user").fetchone()[0] == 1
    assert sorted(r[0] for r in conn.execute("SELECT provider FROM user_identity")) == [
        "email",
        "google",
    ]
    # Google's account id finds the account again even if its email changes there.
    env.google.info = {"sub": "g-123", "email": "new@example.com", "email_verified": True}
    _, q = start_google(g)
    g.get(f"/api/auth/google/callback?code=abc&state={q['state']}")
    assert g.get("/api/me").json() == {"email": "ada@example.com"}


def test_the_stored_rows_pass_the_account_checks(env):
    from app import invariants

    c = env.client()
    sign_in_by_email(env, c)
    conn = env.conn()
    assert invariants.session_too_long(conn) == [] and invariants.login_link_too_long(conn) == []


# --- the web server -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/auth/email"),
        ("GET", "/api/auth/email/callback"),
        ("GET", "/api/auth/google"),
        ("GET", "/api/auth/google/callback"),
        ("POST", "/api/auth/logout"),
        ("GET", "/api/me"),
    ],
)
def test_the_web_server_lets_sign_in_through_without_the_password(method, path):
    assert not asks_for_password(CADDYFILE, path, method), f"{method} {path} asks for it"


def test_the_password_still_guards_the_admin_page_and_flagging():
    assert asks_for_password(CADDYFILE, "/admin")
    assert asks_for_password(CADDYFILE, "/api/jobs/1/flag", "POST")
    assert asks_for_password(CADDYFILE, "/api/messages", "POST")  # /api/me* is not a prefix


# --- the calls to Resend and Google (no network: urlopen is replaced) -----------------------


class Answer:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return json.dumps(self.body).encode()


def test_the_sign_in_email_goes_to_resend_as_plain_text(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout: sent.append(req) or Answer({"id": "x"})
    )
    accounts.resend_mailer("re_key")("ada@example.com", "Subject", "Open this link")
    [req] = sent
    assert req.full_url == accounts.RESEND_SEND and req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer re_key"
    assert json.loads(req.data) == {
        "from": "Hiring Radar <login@hiringradar.app>",
        "to": ["ada@example.com"],
        "subject": "Subject",
        "text": "Open this link",
    }


def test_google_code_exchange_sends_the_pkce_verifier(monkeypatch):
    sent = []
    answers = iter([Answer({"access_token": "at"}), Answer({"sub": "1", "email": "a@b.co"})])
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout: sent.append(req) or next(answers)
    )
    g = accounts.GoogleHttp("cid", "secret")
    assert g.exchange("code", "verifier", "https://x/cb") == "at"
    assert g.userinfo("at") == {"sub": "1", "email": "a@b.co"}
    form = parse_qs(sent[0].data.decode())
    assert form["code_verifier"] == ["verifier"] and form["grant_type"] == ["authorization_code"]
    assert sent[1].full_url == accounts.GOOGLE_USERINFO
    assert sent[1].get_header("Authorization") == "Bearer at"
