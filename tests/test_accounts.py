"""Sign-in on the server (HIR-561, app/accounts.py): emailed links, Google, GitHub (HIR-657),
sessions, sign-out, the switch that keeps it all off, and the web server letting it through."""

import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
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


class FakeGitHub:
    def __init__(self, uid, emails):
        self.uid, self.email_list, self.calls = uid, emails, []

    def exchange(self, code, verifier, redirect_uri):
        self.calls.append((code, verifier, redirect_uri))
        return "gh-access"

    def user_id(self, access_token):
        assert access_token == "gh-access"
        return self.uid

    def emails(self, access_token):
        assert access_token == "gh-access"
        return self.email_list


ADA_ON_GITHUB = [
    {"email": "ada@work.example", "primary": False, "verified": True},
    {"email": "Ada@Example.com", "primary": True, "verified": True},
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    clock, mail = Clock(), Mail()
    google = FakeGoogle({"sub": "g-123", "email": "Ada@Example.com", "email_verified": True})
    github = FakeGitHub("4242", ADA_ON_GITHUB)
    monkeypatch.setattr("app.api.now_iso", clock)

    apps = {}

    def client(settings=ON, fresh=False, **kw):
        app = None if fresh else apps.get(settings)
        if app is None:
            app = create_app(
                path, TAX, {}, account_settings=settings, mailer=mail, google=google, github=github
            )
            if not fresh:
                apps[settings] = app
        return TestClient(app, base_url=SITE, follow_redirects=False, **kw)

    class Env:
        pass

    e = Env()
    e.path, e.clock, e.mail, e.google, e.client = path, clock, mail, google, client
    e.github = github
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
    assert c.get("/api/auth/github").status_code == 404
    assert c.get("/api/auth/providers").status_code == 404
    assert c.post("/api/auth/logout", headers={"Origin": SITE}).status_code == 404
    assert c.post("/api/auth/logout-everywhere", headers={"Origin": SITE}).status_code == 404
    assert env.mail.sent == []


def test_the_switch_and_keys_come_from_the_servers_settings():
    s = Settings.from_env(
        {
            "HIRING_RADAR_ACCOUNTS": " On ",
            "GOOGLE_CLIENT_ID": "a",
            "GOOGLE_CLIENT_SECRET": "b",
            "RESEND_API_KEY": "c",
            "GITHUB_CLIENT_ID": " d ",
            "GITHUB_CLIENT_SECRET": "e",
        }
    )
    assert s == Settings(True, "https://hiringradar.app", "a", "b", "c", "d", "e")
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


# --- a link opened in a browser that did not ask for it (HIR-932) ------------------------


def links_asked_for_by_stranger(env, email="mallory@example.com"):
    """The stranger asks for a link to their own address in their own browser."""
    stranger = env.client()
    assert ask(stranger, email, "/berlin").status_code == 200
    return env.mail.last_link().removeprefix(SITE)


def test_a_link_opened_in_another_browser_does_not_sign_it_in(env):
    path = links_asked_for_by_stranger(env)
    visitor = env.client()
    r = visitor.get(path)
    assert r.status_code == 200 and "mallory@example.com" in r.text and "Sign in" in r.text
    assert SESSION_COOKIE not in visitor.cookies
    assert visitor.get("/api/me").status_code == 401
    assert visitor.get("/api/auth/state").json()["user"] is None
    # The page cannot be put inside another site's frame to trick the press out of anyone.
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    # It says, above the button, that signing in copies this browser's data in (HIR-959),
    # the last search included (HIR-1058).
    warning = (
        "Signing in adds the profile, saved jobs, archived jobs and last search in this browser"
        " to that account."
    )
    assert warning in r.text and r.text.index(warning) < r.text.index("<button")
    # Showing the page does not use the link up.
    conn = env.conn()
    assert conn.execute("SELECT used_at FROM login_token").fetchone()[0] is None


def test_nothing_from_the_browser_reaches_an_account_it_did_not_confirm(env):
    path = links_asked_for_by_stranger(env)
    visitor = env.client()
    visitor.get(path)
    body = {"profile": {"role": "AI engineer", "skills": ["python"]}, "saved": [1]}
    sent = visitor.post("/api/me/import", json=body, headers={"Origin": SITE})
    assert sent.status_code == 401
    conn = env.conn()
    for table in ("user_profile", "user_saved_job"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_another_browser_signs_in_after_the_person_presses_sign_in(env):
    ask(env.client(), "ada@example.com", "/berlin")  # asked for on the laptop
    token = parse_qs(urlparse(env.mail.last_link()).query)["token"][0]
    phone = env.client()
    assert phone.get(env.mail.last_link().removeprefix(SITE)).status_code == 200
    r = phone.post(
        "/api/auth/email/callback",
        data={"token": token, "next": "/berlin"},
        headers={"Origin": SITE},
    )
    assert r.status_code == 303 and r.headers["location"] == "/berlin"
    assert phone.get("/api/me").json() == {"email": "ada@example.com"}


def test_the_sign_in_button_cannot_be_pressed_from_another_site(env):
    ask(env.client(), "mallory@example.com")
    token = parse_qs(urlparse(env.mail.last_link()).query)["token"][0]
    visitor = env.client()
    for origin in ("https://evil.example", None):
        r = visitor.post(
            "/api/auth/email/callback",
            data={"token": token},
            headers={"Origin": origin} if origin else {},
        )
        assert r.status_code == 403
    assert SESSION_COOKIE not in visitor.cookies


def test_the_asking_browser_signs_in_with_any_of_its_recent_links(env):
    c = env.client()
    ask(c, "ada@example.com")
    first = env.mail.last_link().removeprefix(SITE)
    ask(c, "ada@example.com")
    assert c.get(first).status_code == 303
    assert c.get("/api/me").json() == {"email": "ada@example.com"}


def test_a_forged_asked_for_cookie_signs_nothing_in(env):
    path = links_asked_for_by_stranger(env)
    visitor = env.client()
    for junk in ("not-base64!", base64.urlsafe_b64encode(b'{"a": 1}').decode(), "W10="):
        visitor.cookies.set(
            accounts.EMAIL_COOKIE, junk, domain="testserver", path="/api/auth/email"
        )
        assert visitor.get(path).status_code == 200
        assert SESSION_COOKIE not in visitor.cookies


def test_an_unknown_email_gets_the_same_answer_as_a_known_one(env):
    c = env.client()
    sign_in_by_email(env, c, "known@example.com")
    known = ask(env.client(), "known@example.com")
    unknown = ask(env.client(), "nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    # Both set only the cookie that ties the link to this browser, alike but for the value.
    shape = [
        c.split(";", 1)[1] for c in (known.headers["set-cookie"], unknown.headers["set-cookie"])
    ]
    assert shape[0] == shape[1] and "hr_email=" in known.headers["set-cookie"]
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


def test_twenty_links_per_visitor_address_across_both_server_processes(env):
    """The live site runs two server processes (HIR-801); each env.client(fresh=True) is its own app,
    as each process is. Their count is one: the 21st request is refused (HIR-866)."""
    one, two = env.client(fresh=True), env.client(fresh=True)
    assert one.app is not two.app
    for i in range(20):
        assert ask((one, two)[i % 2], f"p{i}@example.com").status_code == 200
    assert ask(one, "p20@example.com").status_code == 429
    assert ask(two, "p21@example.com").status_code == 429
    assert len(env.mail.sent) == 20


def test_thirty_simultaneous_requests_for_one_email_send_five_emails(env):
    """30 simultaneous requests for one inbox must send 5 emails, not 20 (HIR-1170)."""
    apps = [
        create_app(
            env.path,
            TAX,
            {},
            account_settings=ON,
            mailer=env.mail,
            google=env.google,
            github=env.github,
        )
        for _ in range(2)
    ]
    clients = [TestClient(apps[i % 2], base_url=SITE, follow_redirects=False) for i in range(30)]
    barrier = threading.Barrier(len(clients))

    def send(c):
        barrier.wait()
        return ask(c, "ada@example.com").status_code

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        statuses = list(pool.map(send, clients))

    assert statuses.count(200) == 5
    assert statuses.count(429) == 25
    assert len(env.mail.sent) == 5
    assert env.conn().execute("SELECT count(*) FROM login_address").fetchone()[0] == 5


def test_the_visitor_address_is_stored_only_as_a_hash(env):
    ask(env.client(), "ada@example.com")
    conn = env.conn()
    rows = [r[0] for r in conn.execute("SELECT address_hash FROM login_address")]
    assert rows == [accounts.address_hash("testclient")]
    assert "testclient" not in rows[0]


def test_the_per_address_count_forgets_after_an_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "IP_LINKS_PER_HOUR", 2)
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    take = accounts.take_address_slot
    assert take(conn, "1.2.3.4", T0) and take(conn, "1.2.3.4", T0)
    assert not take(conn, "1.2.3.4", T0)
    assert take(conn, "5.6.7.8", T0)  # another address is not held back
    an_hour_on = accounts.later(T0, hours=1)
    assert take(conn, "1.2.3.4", an_hour_on)
    # What is over an hour old is gone, not only uncounted.
    assert conn.execute("SELECT count(*) FROM login_address WHERE at = ?", (T0,)).fetchone()[0] == 0


def test_address_hash_is_keyed_hmac_not_reversible_unkeyed_sha256(monkeypatch):
    """Visitor-address hashes use HMAC-SHA256 with a server secret (or ephemeral key),
    never an unkeyed SHA-256 that can be reversed across IPv4 (HIR-1169)."""
    import hashlib
    import hmac

    ip = "203.0.113.7"
    unkeyed_prefixed = hashlib.sha256(f"hiring-radar sign-in address:{ip}".encode()).hexdigest()
    unkeyed_bare = hashlib.sha256(ip.encode()).hexdigest()

    monkeypatch.delenv("HIRING_RADAR_HASH_SECRET", raising=False)
    ephemeral_digest = accounts.address_hash(ip)
    assert ephemeral_digest != unkeyed_prefixed
    assert ephemeral_digest != unkeyed_bare

    assert accounts.address_hash(ip, secret="key-a") != accounts.address_hash(ip, secret="key-b")

    monkeypatch.setenv("HIRING_RADAR_HASH_SECRET", "server-secret-value")
    expected = hmac.new(
        b"server-secret-value", f"hiring-radar sign-in address:{ip}".encode(), hashlib.sha256
    ).hexdigest()
    assert accounts.address_hash(ip) == expected


def test_expired_login_address_rows_are_pruned_on_session_start_and_app_startup(tmp_path):
    """Expired login_address rows (>1h old) do not sit around during quiet spells:
    they are pruned on session start and on app startup (HIR-1169)."""
    db_path = tmp_path / "t.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    old_at = "2020-01-01T00:00:00Z"
    fresh_at = accounts.later(T0, minutes=30)
    user_id = accounts.user_for(conn, "email", "ada@example.com", "ada@example.com", T0)
    conn.execute(
        "INSERT INTO login_address (address_hash, at) VALUES (?, ?), (?, ?)",
        ("old-hash", old_at, "fresh-hash", fresh_at),
    )
    conn.commit()

    accounts.start_session(conn, user_id, accounts.later(T0, minutes=45))
    conn.commit()
    remaining = [r[0] for r in conn.execute("SELECT address_hash FROM login_address")]
    assert remaining == ["fresh-hash"]

    # Insert another stale row and verify app startup prunes it automatically.
    conn.execute("INSERT INTO login_address (address_hash, at) VALUES (?, ?)", ("stale-2", old_at))
    conn.commit()
    conn.close()

    create_app(db_path, TAX, {}, account_settings=ON)
    conn2 = db.connect(db_path)
    remaining2 = [r[0] for r in conn2.execute("SELECT address_hash FROM login_address")]
    conn2.close()
    assert "stale-2" not in remaining2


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
    assert c.post("/api/auth/logout-everywhere", headers=headers).status_code == 403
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


def sign_in_with_google(c):
    _, q = start_google(c)
    assert c.get(f"/api/auth/google/callback?code=abc&state={q['state']}").status_code == 303


def sign_in_with_github(c):
    _, q = start_github(c)
    assert github_back(c, q).status_code == 303


def sessions(env):
    return env.conn().execute("SELECT count(*) FROM session").fetchone()[0]


def test_sign_out_everywhere_ends_every_session_of_the_account_only(env):
    """HIR-1031: a lost phone or a shared computer is signed out from another device."""
    phone, laptop, here = env.client(), env.client(), env.client()
    for c in (phone, laptop, here):
        sign_in_by_email(env, c)
    someone_else = env.client()
    sign_in_by_email(env, someone_else, "grace@example.com")
    assert sessions(env) == 4
    r = here.post("/api/auth/logout-everywhere", headers={"Origin": SITE})
    assert r.status_code == 200 and r.json() == {"signed_in": False}
    assert "max-age=0" in r.headers["set-cookie"].lower()
    for c in (phone, laptop, here):
        assert c.get("/api/me").status_code == 401
    assert someone_else.get("/api/me").json() == {"email": "grace@example.com"}
    assert sessions(env) == 1


def test_sign_out_everywhere_ends_sessions_from_every_way_in(env):
    by_google, by_email = env.client(), env.client()
    sign_in_with_google(by_google)
    sign_in_by_email(env, by_email)
    assert by_email.post("/api/auth/logout-everywhere", headers={"Origin": SITE}).status_code == 200
    assert by_google.get("/api/me").status_code == 401


def test_sign_out_everywhere_without_a_session_ends_nothing(env):
    c = env.client()
    sign_in_by_email(env, c)
    stranger = env.client()
    stranger.cookies.set(SESSION_COOKIE, "made-up", domain="testserver")
    r = stranger.post("/api/auth/logout-everywhere", headers={"Origin": SITE})
    assert r.status_code == 401 and r.json() == {"detail": "not signed in"}
    assert c.get("/api/me").status_code == 200


def test_sign_out_everywhere_with_an_expired_session_ends_nothing(env):
    old, current = env.client(), env.client()
    sign_in_by_email(env, old)
    env.clock.move(days=29)
    sign_in_by_email(env, current)
    env.clock.move(days=1)
    assert old.post("/api/auth/logout-everywhere", headers={"Origin": SITE}).status_code == 401
    assert current.get("/api/me").status_code == 200


def test_sign_out_everywhere_from_a_page_whose_sign_in_ended_says_nothing_was_signed_out(env):
    """HIR-1168: phone and laptop signed in, the laptop signed out in another tab, then Sign
    out on all devices from the laptop's old page. Nothing can be ended, so the answer is a
    refusal (as Delete account gives), never a success while the phone stays signed in."""
    phone, laptop = env.client(), env.client()
    sign_in_by_email(env, phone)
    sign_in_by_email(env, laptop)
    stale = laptop.cookies.get(SESSION_COOKIE)
    assert laptop.post("/api/auth/logout", headers={"Origin": SITE}).status_code == 200
    laptop.cookies.set(SESSION_COOKIE, stale, domain="testserver")  # the old tab's cookie
    r = laptop.post("/api/auth/logout-everywhere", headers={"Origin": SITE})
    assert r.status_code == 401 and r.json() == {"detail": "not signed in"}
    assert "max-age=0" in r.headers["set-cookie"].lower()
    assert phone.get("/api/me").json() == {"email": "ada@example.com"}
    assert sessions(env) == 1


def test_signing_in_again_in_the_same_browser_ends_the_old_session(env):
    """HIR-1031: the cookie a browser held is replaced, so its session ends with it."""
    c, elsewhere = env.client(), env.client()
    sign_in_by_email(env, elsewhere)
    sign_in_by_email(env, c)
    first = c.cookies[SESSION_COOKIE]
    sign_in_by_email(env, c)
    assert c.cookies[SESSION_COOKIE] != first
    assert c.get("/api/me").status_code == 200
    kept = env.client()
    kept.cookies.set(SESSION_COOKIE, first, domain="testserver")
    assert kept.get("/api/me").status_code == 401
    assert elsewhere.get("/api/me").status_code == 200  # another browser's sign-in stays
    assert sessions(env) == 2


def test_signing_in_again_with_google_or_github_ends_the_old_session(env):
    c = env.client()
    sign_in_by_email(env, c)
    sign_in_with_google(c)
    sign_in_with_github(c)
    assert c.get("/api/me").status_code == 200
    assert sessions(env) == 1


def test_signing_in_on_the_confirm_page_ends_the_old_session(env):
    """The link opened in another browser, confirmed there with the Sign in button."""
    other = env.client()
    sign_in_by_email(env, other)
    c = env.client()
    assert ask(c, "ada@example.com").status_code == 200
    token = parse_qs(urlparse(env.mail.last_link()).query)["token"][0]
    r = other.post(
        "/api/auth/email/callback", data={"token": token, "next": "/"}, headers={"Origin": SITE}
    )
    assert r.status_code == 303
    assert other.get("/api/me").status_code == 200
    assert sessions(env) == 1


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


# --- GitHub (HIR-657) ---------------------------------------------------------------------


def start_github(c, next_page="/jobs/3"):
    r = c.get(f"/api/auth/github?next={next_page}")
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    return r, {k: v[0] for k, v in q.items()}


def github_back(c, q, code="abc"):
    return c.get(f"/api/auth/github/callback?code={code}&state={q['state']}")


def test_github_asks_only_for_the_email_with_state_and_pkce(env):
    c = env.client()
    r, q = start_github(c)
    assert r.headers["location"].startswith(accounts.GITHUB_AUTH + "?")
    assert q["scope"] == "read:user user:email"  # no repo access of any kind
    assert q["redirect_uri"] == f"{SITE}/api/auth/github/callback"
    assert q["code_challenge_method"] == "S256" and len(q["state"]) >= 40
    held = json.loads(base64.urlsafe_b64decode(c.cookies[accounts.GITHUB_COOKIE]))
    assert accounts.pkce_challenge(held["verifier"]) == q["code_challenge"]
    cookie = r.headers["set-cookie"].lower()
    assert "path=/api/auth/github" in cookie
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_github_signs_in_with_the_primary_verified_email(env):
    c = env.client()
    _, q = start_github(c)
    r = github_back(c, q)
    assert r.status_code == 303 and r.headers["location"] == "/jobs/3"
    assert c.get("/api/me").json() == {"email": "ada@example.com"}
    [(code, verifier, redirect)] = env.github.calls
    assert code == "abc" and accounts.pkce_challenge(verifier) == q["code_challenge"]
    assert redirect == f"{SITE}/api/auth/github/callback"
    row = env.conn().execute("SELECT provider, provider_subject FROM user_identity").fetchone()
    assert tuple(row) == ("github", "4242")


def test_no_github_token_is_stored(env):
    c = env.client()
    _, q = start_github(c)
    github_back(c, q)
    conn = env.conn()
    for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for row in conn.execute(f"SELECT * FROM [{table}]"):
            assert "gh-access" not in " ".join(map(str, row)), table


@pytest.mark.parametrize(
    "emails",
    [
        [],
        [{"email": "ada@example.com", "primary": True, "verified": False}],
        # A verified address that is not the primary one is not used.
        [
            {"email": "ada@example.com", "primary": True, "verified": False},
            {"email": "ada@work.example", "primary": False, "verified": True},
        ],
    ],
    ids=["none", "primary-unverified", "only-a-secondary-verified"],
)
def test_github_without_a_verified_primary_email_gets_the_plain_message(env, emails):
    env.github.email_list = emails
    c = env.client()
    _, q = start_github(c)
    r = github_back(c, q)
    assert r.status_code == 400 and r.headers["content-type"].startswith("text/html")
    assert "no verified primary email" in r.text
    assert "Google or an emailed link" in r.text and "href='/'" in r.text
    assert env.conn().execute("SELECT count(*) FROM user").fetchone()[0] == 0
    assert c.get("/api/me").status_code == 401


def test_github_state_mismatch_is_refused(env):
    c = env.client()
    start_github(c)
    r = c.get("/api/auth/github/callback?code=abc&state=forged")
    assert r.status_code == 400
    assert env.github.calls == [] and c.get("/api/me").status_code == 401


def test_a_google_start_does_not_open_the_github_callback(env):
    """Each provider's state cookie reaches only its own addresses."""
    c = env.client()
    _, q = start_google(c)
    assert github_back(c, q).status_code == 400
    assert env.github.calls == []


def test_github_refusing_the_code_is_a_plain_failure(env):
    def refuse(code, verifier, redirect_uri):
        raise KeyError("access_token")

    env.github.exchange = refuse
    c = env.client()
    _, q = start_github(c)
    r = github_back(c, q)
    assert r.status_code == 400 and "GitHub did not confirm" in r.text


def test_github_google_and_an_emailed_link_to_one_address_are_one_account(env):
    gh = env.client()
    _, q = start_github(gh)
    github_back(gh, q)
    g = env.client()
    _, q = start_google(g)
    g.get(f"/api/auth/google/callback?code=abc&state={q['state']}")
    sign_in_by_email(env, env.client(), "ada@example.com")
    conn = env.conn()
    assert conn.execute("SELECT count(*) FROM user").fetchone()[0] == 1
    assert sorted(r[0] for r in conn.execute("SELECT provider FROM user_identity")) == [
        "email",
        "github",
        "google",
    ]
    # GitHub's account id finds the account again even when its primary email changes.
    env.github.email_list = [{"email": "new@example.com", "primary": True, "verified": True}]
    _, q = start_github(gh)
    github_back(gh, q)
    assert gh.get("/api/me").json() == {"email": "ada@example.com"}


def test_without_github_keys_the_button_is_reported_off_and_nothing_breaks(env):
    app = create_app(env.path, TAX, {}, account_settings=ON, mailer=env.mail, google=env.google)
    c = TestClient(app, base_url=SITE, follow_redirects=False)
    assert c.get("/api/auth/providers").json() == {"email": True, "google": True, "github": False}
    assert c.get("/api/auth/github").status_code == 503
    assert c.get("/api/auth/github/callback?code=a&state=b").status_code == 503
    # The other ways in still work.
    _, q = start_google(c)
    assert c.get(f"/api/auth/google/callback?code=abc&state={q['state']}").status_code == 303


def test_with_github_keys_the_button_is_reported_on(env):
    keys = Settings(enabled=True, site=SITE, github_client_id="gid", github_client_secret="gsecret")
    c = TestClient(create_app(env.path, TAX, {}, account_settings=keys), base_url=SITE)
    assert c.get("/api/auth/providers").json() == {"email": False, "google": False, "github": True}
    r = c.get("/api/auth/github", follow_redirects=False)
    assert parse_qs(urlparse(r.headers["location"]).query)["client_id"] == ["gid"]


# --- what the site asks before drawing the header (HIR-563) -------------------------------


def test_switched_off_the_state_says_so_and_nothing_else(env):
    """The one account address that answers when off: 200, so a visitor's page has no failed
    request, and nothing about providers or users."""
    c = env.client(Settings())
    r = c.get("/api/auth/state")
    assert r.status_code == 200 and r.json() == {"enabled": False}
    assert r.headers["cache-control"] == "no-store"
    assert c.post("/api/auth/state", headers={"Origin": SITE}).status_code in (404, 405)


def test_signed_out_the_state_is_200_with_the_ways_in_and_no_user(env):
    c = env.client()
    r = c.get("/api/auth/state")
    assert r.status_code == 200
    assert r.json() == {
        "enabled": True,
        "providers": {"email": True, "google": True, "github": True},
        "user": None,
    }
    assert r.headers["cache-control"] == "no-store"
    # A made-up or expired cookie is signed out, not an error.
    c.cookies.set(SESSION_COOKIE, "made-up")
    assert c.get("/api/auth/state").json()["user"] is None


def test_signed_in_the_state_names_the_email_and_each_way_in_once(env):
    c = env.client()
    sign_in_by_email(env, c)
    assert c.get("/api/auth/state").json()["user"] == {
        "email": "ada@example.com",
        "methods": ["email"],
    }
    env.clock.move(minutes=1)
    _, q = start_google(c)
    c.get(f"/api/auth/google/callback?code=abc&state={q['state']}")
    sign_in_by_email(env, c)  # a second link adds no second "email"
    assert c.get("/api/auth/state").json()["user"]["methods"] == ["email", "google"]
    env.clock.move(days=31)  # the session has run out
    assert c.get("/api/auth/state").json()["user"] is None


def test_the_state_never_shows_another_accounts_email(env):
    ada, bob = env.client(), env.client()
    sign_in_by_email(env, ada)
    sign_in_by_email(env, bob, "bob@example.com")
    assert ada.get("/api/auth/state").json()["user"]["email"] == "ada@example.com"
    assert bob.get("/api/auth/state").json()["user"]["email"] == "bob@example.com"


def test_signed_out_auth_state_opens_no_database_connection(env, monkeypatch):
    from app import db

    c = env.client()
    opened = []
    real_connect, real_ro = db.connect, db.connect_readonly
    monkeypatch.setattr(db, "connect", lambda *a, **k: opened.append("rw") or real_connect(*a, **k))
    monkeypatch.setattr(
        db, "connect_readonly", lambda *a, **k: opened.append("ro") or real_ro(*a, **k)
    )
    r = c.get("/api/auth/state")
    assert r.status_code == 200 and r.json()["user"] is None
    assert opened == []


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
        ("POST", "/api/auth/email/callback"),
        ("GET", "/api/auth/google"),
        ("GET", "/api/auth/google/callback"),
        ("GET", "/api/auth/github"),
        ("GET", "/api/auth/github/callback"),
        ("GET", "/api/auth/providers"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/logout-everywhere"),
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


def test_github_calls_send_the_verifier_and_read_the_id_and_emails(monkeypatch):
    sent = []
    answers = iter(
        [
            Answer({"access_token": "at", "refresh_token": "rt", "token_type": "bearer"}),
            Answer({"id": 4242, "login": "ada"}),
            Answer([{"email": "a@b.co", "primary": True, "verified": True}]),
        ]
    )
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout: sent.append(req) or next(answers)
    )
    g = accounts.GitHubHttp("gid", "gsecret")
    assert g.exchange("code", "verifier", "https://x/cb") == "at"
    assert g.user_id("at") == "4242"
    assert g.emails("at") == [{"email": "a@b.co", "primary": True, "verified": True}]
    assert sent[0].full_url == accounts.GITHUB_TOKEN and sent[0].get_method() == "POST"
    assert sent[0].get_header("Accept") == "application/json"
    form = parse_qs(sent[0].data.decode())
    assert form["code_verifier"] == ["verifier"] and form["client_secret"] == ["gsecret"]
    assert [s.full_url for s in sent[1:]] == [accounts.GITHUB_USER, accounts.GITHUB_EMAILS]
    assert all(s.get_header("Authorization") == "Bearer at" for s in sent[1:])
    assert all(s.get_header("User-agent") for s in sent[1:])


def test_github_refusing_a_code_raises(monkeypatch):
    """GitHub says no with 200 and an error field; that must not read as a token."""
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout: Answer({"error": "bad_verification_code"}),
    )
    with pytest.raises(KeyError):
        accounts.GitHubHttp("gid", "gsecret").exchange("code", "v", "https://x/cb")


@pytest.mark.parametrize(
    "emails, expected",
    [
        ([{"email": " Ada@Example.com ", "primary": True, "verified": True}], "ada@example.com"),
        ([{"email": "a@b.co", "primary": True, "verified": "true"}], None),
        ([{"email": "a@b.co", "primary": False, "verified": True}], None),
        ([{"email": "not-an-email", "primary": True, "verified": True}], None),
        (None, None),
        (["a@b.co"], None),
    ],
)
def test_github_email_takes_only_the_verified_primary(emails, expected):
    assert accounts.github_email(emails) == expected
