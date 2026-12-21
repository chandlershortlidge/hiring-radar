"""Sign-in on the server: a one-time emailed link, Google or GitHub, sessions, sign-out
(HIR-561; GitHub HIR-657).

Does: send a sign-in link by email (through Resend), sign a person in with Google (OAuth
with PKCE and state, verified emails only) or GitHub (the same, asking only for the email
and using the account's primary verified one), keep them signed in with a cookie for 30
days, say who is signed in (/api/me) and which ways in are set up (/api/auth/providers),
and sign them out, on this device or on every device at once (HIR-1031). One email is one account however the person signs in
(decisions/2026-12-06-hir-560-optional-accounts.md).

Does NOT: store a profile or saved jobs (app/account_data.py, HIR-562), draw any button
(HIR-563), keep any Google or GitHub token (each is used once during the sign-in, then
dropped), or touch the admin page's password, which is the web server's and stays apart
from these sessions (deploy/Caddyfile).

Off unless `HIRING_RADAR_ACCOUNTS=on` (the server's settings file, /etc/hiring-radar.env):
switched off, none of these routes exists and every one answers 404, like any unknown /api
address, except `GET /api/auth/state`, which always exists so the site can ask without an error
whether to draw a Sign in button: off, it answers only `{"enabled": false}` (HIR-563). The keys it needs on, in the same file: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
RESEND_API_KEY, and GITHUB_CLIENT_ID, GITHUB_CLIENT_SECRET for GitHub. A way in whose keys
are missing answers 503 and /api/auth/providers reports it off, so the site hides its button.

Invariants:
- No token is stored as given: the session cookie and the emailed link hold a random token
  (`secrets.token_urlsafe(32)`); the database keeps its SHA-256, so a backup signs no one in.
- An emailed link works once and for 15 minutes; a session lasts 30 days (app/invariants.py
  holds both numbers and checks the stored rows against them).
- A browser holds one session at most: signing in again ends the one its cookie held.
- Asking for a link answers the same whether or not the email has an account.
- Every request here that changes something (asking for a link, signing out) must come from
  the site itself: its Origin header is the site's address, or it is refused (CSRF).
- After signing in a person goes back to a page of this site, never to another address.
- An emailed link signs in at once only in the browser that asked for it (a short-lived cookie
  holds the hashes of the links it asked for). Opened anywhere else it signs no one in until
  the person presses "Sign in" on a page naming the account, so a stranger cannot sign a
  visitor into the stranger's account with a link of their own (HIR-932).
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from app.invariants import LOGIN_LINK_MINUTES, SESSION_DAYS

SESSION_COOKIE = "hr_session"
OAUTH_COOKIE = "hr_google"  # the Google sign-in in progress: state, PKCE verifier, next page
GITHUB_COOKIE = "hr_github"  # the same for a GitHub sign-in in progress
EMAIL_COOKIE = "hr_email"  # the hashes of the sign-in links this browser asked for (HIR-932)
OAUTH_MINUTES = 10
EMAIL_LINKS_PER_HOUR = 5  # per email address
IP_LINKS_PER_HOUR = 20  # per visitor address, counted in the database as a hash (HIR-866)
SENDER = "Hiring Radar <login@hiringradar.app>"

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
RESEND_SEND = "https://api.resend.com/emails"
GITHUB_AUTH = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN = "https://github.com/login/oauth/access_token"
GITHUB_USER = "https://api.github.com/user"
GITHUB_EMAILS = "https://api.github.com/user/emails"
# Only the email: both are read-only and give no access to any repository.
GITHUB_SCOPE = "read:user user:email"
# Only the email and the account id: no name, no picture. The privacy page names these.
GOOGLE_SCOPE = "openid email"

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    site: str = "https://hiringradar.app"  # the address the links point to and Origin must be
    google_client_id: str = ""
    google_client_secret: str = ""
    resend_api_key: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Settings":
        env = os.environ if env is None else env
        return cls(
            enabled=env.get("HIRING_RADAR_ACCOUNTS", "").strip().lower() == "on",
            site=env.get("HIRING_RADAR_SITE", "").strip().rstrip("/") or cls.site,
            google_client_id=env.get("GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=env.get("GOOGLE_CLIENT_SECRET", "").strip(),
            resend_api_key=env.get("RESEND_API_KEY", "").strip(),
            github_client_id=env.get("GITHUB_CLIENT_ID", "").strip(),
            github_client_secret=env.get("GITHUB_CLIENT_SECRET", "").strip(),
        )


# --- what talks to the outside: replaced in tests ------------------------------------------


class Mailer(Protocol):
    def __call__(self, to: str, subject: str, text: str) -> None: ...


class Google(Protocol):
    def exchange(self, code: str, verifier: str, redirect_uri: str) -> str:
        """The access token for an authorization code."""
        ...

    def userinfo(self, access_token: str) -> dict:
        """Google's answer about the account: sub, email, email_verified."""
        ...


class GitHub(Protocol):
    def exchange(self, code: str, verifier: str, redirect_uri: str) -> str:
        """The access token for an authorization code."""
        ...

    def user_id(self, access_token: str) -> str:
        """GitHub's numeric id for the account: it stays when the account is renamed."""
        ...

    def emails(self, access_token: str) -> list[dict]:
        """The account's emails as GitHub lists them: email, primary, verified."""
        ...


def _call(url: str, body: bytes | None = None, headers: dict | None = None) -> dict:
    """One HTTPS request with the standard library (no new package on the server); JSON back.
    An answer other than 2xx raises."""
    req = urllib.request.Request(url, data=body, headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read() or b"{}")


def resend_mailer(api_key: str) -> Mailer:
    """Plain text only: no HTML, so no tracking pixel and no rewritten links."""

    def send(to: str, subject: str, text: str) -> None:
        _call(
            RESEND_SEND,
            json.dumps({"from": SENDER, "to": [to], "subject": subject, "text": text}).encode(),
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )

    return send


@dataclass
class GoogleHttp:
    client_id: str
    client_secret: str

    def exchange(self, code: str, verifier: str, redirect_uri: str) -> str:
        form = {
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }
        return _call(GOOGLE_TOKEN, urlencode(form).encode())["access_token"]

    def userinfo(self, access_token: str) -> dict:
        return _call(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {access_token}"})


@dataclass
class GitHubHttp:
    client_id: str
    client_secret: str

    def _api(self, url: str, access_token: str):
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "hiring-radar",
        }
        return _call(url, headers=headers)

    def exchange(self, code: str, verifier: str, redirect_uri: str) -> str:
        form = {
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
        # GitHub answers a refused code with 200 and an "error" field, so a missing token
        # raises here (KeyError). A refresh token may come too; it is never read or kept.
        answer = _call(GITHUB_TOKEN, urlencode(form).encode(), {"Accept": "application/json"})
        return answer["access_token"]

    def user_id(self, access_token: str) -> str:
        return str(self._api(GITHUB_USER, access_token)["id"])

    def emails(self, access_token: str) -> list[dict]:
        return list(self._api(GITHUB_EMAILS, access_token))


def github_email(emails) -> str | None:
    """The account's primary email when GitHub has verified it, else None. Another verified
    address is not used: the primary is the one the person chose to be known by."""
    for entry in emails or []:
        if isinstance(entry, dict) and entry.get("primary") is True:
            if entry.get("verified") is not True:
                return None
            return clean_email(str(entry.get("email", "")))
    return None


# --- pure helpers ---------------------------------------------------------------------------


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def clean_email(raw: str) -> str | None:
    """The one stored form (lower case, no spaces around), or None when it is not an email."""
    email = (raw or "").strip().lower()
    return email if len(email) <= 254 and _EMAIL.fullmatch(email) else None


def safe_next(raw: str | None) -> str:
    """A page of this site to go back to: a path starting with one slash, else the home page.
    "//evil.example" and "/\\evil.example" are other sites to a browser, so they are refused."""
    if not isinstance(raw, str) or not raw.startswith("/") or raw.startswith("//") or "\\" in raw:
        return "/"
    if any(ord(ch) < 32 for ch in raw):
        return "/"
    return raw[:500]


def later(now: str, **delta) -> str:
    return (
        datetime.strptime(now, _STAMP).replace(tzinfo=timezone.utc) + timedelta(**delta)
    ).strftime(_STAMP)


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


# --- the database -------------------------------------------------------------------------


def user_for(conn, provider: str, subject: str, email: str, now: str) -> int:
    """The account for this sign-in, made if new. A known sign-in method finds its account;
    otherwise the email does, so Google and an emailed link to one address are one account."""
    row = conn.execute(
        "SELECT user_id FROM user_identity WHERE provider = ? AND provider_subject = ?",
        (provider, subject),
    ).fetchone()
    if row:
        user_id = row[0]
    else:
        row = conn.execute("SELECT id FROM user WHERE email = ?", (email,)).fetchone()
        if row:
            user_id = row[0]
        else:
            user_id = conn.execute(
                "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)",
                (email, now, now),
            ).lastrowid
        conn.execute(
            "INSERT INTO user_identity (user_id, provider, provider_subject, created_at)"
            " VALUES (?, ?, ?, ?)",
            (user_id, provider, subject, now),
        )
    conn.execute("UPDATE user SET last_seen_at = ? WHERE id = ?", (now, user_id))
    return user_id


def sign_in_methods(conn, user_id: int) -> list[str]:
    """The ways this account has signed in ("email", "google", "github"), first used first."""
    rows = conn.execute(
        "SELECT provider FROM user_identity WHERE user_id = ? GROUP BY provider"
        " ORDER BY min(created_at), provider",
        (user_id,),
    )
    return [r[0] for r in rows]


def start_session(conn, user_id: int, now: str) -> str:
    """A new session; returns the token for the cookie (only its hash is stored)."""
    conn.execute("DELETE FROM session WHERE expires_at <= ?", (now,))
    prune_login_addresses(conn, now)
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO session (id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash(token), user_id, now, later(now, days=SESSION_DAYS)),
    )
    return token


def end_session(conn, token: str | None) -> None:
    """Ends the session a cookie holds, if any (sign-out, or a new sign-in in its browser)."""
    if token:
        conn.execute("DELETE FROM session WHERE id = ?", (token_hash(token),))


def end_all_sessions(conn, user_id: int) -> int:
    """Ends every session of the account, on every device (HIR-1031); returns how many."""
    return conn.execute("DELETE FROM session WHERE user_id = ?", (user_id,)).rowcount


def session_user(conn, token: str | None, now: str):
    """The signed-in account for a session cookie, or None."""
    if not token:
        return None
    return conn.execute(
        "SELECT u.id, u.email FROM session s JOIN user u ON u.id = s.user_id"
        " WHERE s.id = ? AND s.expires_at > ?",
        (token_hash(token), now),
    ).fetchone()


def new_login_link(conn, email: str, now: str) -> str:
    """Store a sign-in link for `email`; returns its token (only the hash is stored). Links
    expired for a day are dropped: the last hour is all the rate limit reads."""
    conn.execute("DELETE FROM login_token WHERE expires_at < ?", (later(now, days=-1),))
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO login_token (token_hash, email, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash(token), email, now, later(now, minutes=LOGIN_LINK_MINUTES)),
    )
    return token


def links_in_last_hour(conn, email: str, now: str) -> int:
    return conn.execute(
        "SELECT count(*) FROM login_token WHERE email = ? AND created_at > ?",
        (email, later(now, hours=-1)),
    ).fetchone()[0]


_EPHEMERAL_ADDRESS_SECRET = secrets.token_bytes(32)


def _address_secret(secret: bytes | str | None = None) -> bytes:
    """Secret key for keyed visitor-address hashing (HIR-1169): explicit secret if given,
    else `HIRING_RADAR_HASH_SECRET` from the environment, else an ephemeral per-process
    random key so an address is never hashed with an unkeyed public digest."""
    if secret is not None:
        raw = secret.encode() if isinstance(secret, str) else secret
        if raw:
            return raw
    env = os.environ.get("HIRING_RADAR_HASH_SECRET", "").strip()
    if env:
        return env.encode()
    return _EPHEMERAL_ADDRESS_SECRET


def address_hash(address: str, secret: bytes | str | None = None) -> str:
    """A keyed one-way hash (HMAC-SHA256) of a visitor address: what the per-address limit
    stores, never the address itself and not reversible by brute-forcing IPv4 against an
    unkeyed hash (decisions/2026-12-17-hir-866, HIR-1169)."""
    return hmac.new(
        _address_secret(secret),
        f"hiring-radar sign-in address:{address}".encode(),
        hashlib.sha256,
    ).hexdigest()


def prune_login_addresses(conn, now: str) -> int:
    """Delete visitor-address limit rows older than 1 hour (HIR-1169)."""
    return conn.execute("DELETE FROM login_address WHERE at <= ?", (later(now, hours=-1),)).rowcount


# guardrail: allow HR004: caller post_email holds BEGIN IMMEDIATE
def take_address_slot(conn, address: str, now: str, secret: bytes | str | None = None) -> bool:
    """Count one sign-in email for this visitor address, unless it already had
    IP_LINKS_PER_HOUR in the last hour. Kept in the database, so every server process reads
    the same count (HIR-866). The delete comes first and takes the write lock, so two
    processes cannot both read 19 and both add the 20th; the caller commits."""
    hour_ago = later(now, hours=-1)
    prune_login_addresses(conn, now)
    h = address_hash(address, secret)
    n = conn.execute(
        "SELECT count(*) FROM login_address WHERE address_hash = ? AND at > ?", (h, hour_ago)
    ).fetchone()[0]
    if n >= IP_LINKS_PER_HOUR:
        return False
    conn.execute("INSERT INTO login_address (address_hash, at) VALUES (?, ?)", (h, now))
    return True


# guardrail: allow HR004: atomic conditional UPDATE precedes SELECT
def use_login_link(conn, token: str, now: str) -> str | None:
    """The email a link was sent to, if the link is unused and unexpired; marks it used.
    The update is the check, so two clicks at once cannot both sign in."""
    h = token_hash(token or "")
    cur = conn.execute(
        "UPDATE login_token SET used_at = ? WHERE token_hash = ? AND used_at IS NULL"
        " AND expires_at > ?",
        (now, h, now),
    )
    if cur.rowcount != 1:
        return None
    return conn.execute("SELECT email FROM login_token WHERE token_hash = ?", (h,)).fetchone()[0]


# --- the routes -----------------------------------------------------------------------------


def site_check(settings: Settings):
    """CSRF: a request that changes something must come from the site's own pages, so its
    Origin header is the site's address. A FastAPI dependency; refuses with 403."""

    def same_site(request: Request) -> None:
        if request.headers.get("origin", "") != settings.site:
            raise HTTPException(403, "request from another site")

    return same_site


def _failed(message: str) -> HTMLResponse:
    """A sign-in that did not work: a plain page that says so, with the way back."""
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>Sign-in failed</title><p>{message}</p><p><a href='/'>Back to Hiring Radar</a></p>",
        status_code=400,
        headers={"Cache-Control": "no-store"},
    )


def _confirm_page(email: str, token: str, next: str) -> HTMLResponse:
    """A link opened in a browser that did not ask for it (HIR-932): sign in only on a press of
    the button, which posts back from this page. It may not be shown inside another site's
    frame, so the press cannot be tricked out of anyone. Above the button it says what the
    press does: this browser's profile, jobs and last search then go into that account (HIR-959,
    HIR-1058)."""
    e = html.escape
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        "<title>Sign in to Hiring Radar?</title>"
        f"<p>This sign-in link is for <strong>{e(email)}</strong>. It was asked for in another"
        " browser or on another device.</p>"
        "<p>If you asked for it, sign in here. If you did not, close this page: nothing happens"
        " and nothing from this browser is sent anywhere.</p>"
        # What the press does with this browser's data (HIR-959): the site then copies it in,
        # the last search too (HIR-1058).
        "<p>Signing in adds the profile, saved jobs, archived jobs and last search in this browser"
        " to that account.</p>"
        "<form method=post action='/api/auth/email/callback'>"
        f"<input type=hidden name=token value='{e(token, quote=True)}'>"
        f"<input type=hidden name=next value='{e(safe_next(next), quote=True)}'>"
        f"<button type=submit>Sign in as {e(email)}</button></form>"
        "<p><a href='/'>Back to Hiring Radar without signing in</a></p>",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "frame-ancestors 'none'",
        },
    )


def link_email(conn, token: str, now: str) -> str | None:
    """The email an unused, unexpired link was sent to, without using it up; else None."""
    row = conn.execute(
        "SELECT email FROM login_token WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
        (token_hash(token or ""), now),
    ).fetchone()
    return row[0] if row else None


def add_off_route(r: FastAPI) -> None:
    """Accounts switched off: the one address that still answers, so the site's question
    "are accounts on?" is never a failed request (the robot visitor fails on any 4xx)."""

    @r.get("/api/auth/state")
    def state_off():
        return JSONResponse({"enabled": False}, headers={"Cache-Control": "no-store"})


def add_routes(
    r: FastAPI,
    settings: Settings,
    conn_dep,
    now: Callable[[], str],
    mailer: Mailer | None = None,
    google: Google | None = None,
    github: GitHub | None = None,
    ro_conn=None,
) -> None:
    """Add the sign-in routes to the app itself (not through a sub-router), so every check
    that walks the app's routes sees them."""
    mailer = mailer or (resend_mailer(settings.resend_api_key) if settings.resend_api_key else None)
    if google is None and settings.google_client_id and settings.google_client_secret:
        google = GoogleHttp(settings.google_client_id, settings.google_client_secret)
    if github is None and settings.github_client_id and settings.github_client_secret:
        github = GitHubHttp(settings.github_client_id, settings.github_client_secret)
    secure = settings.site.startswith("https://")
    google_redirect = f"{settings.site}/api/auth/google/callback"
    github_redirect = f"{settings.site}/api/auth/github/callback"

    same_site = site_check(settings)

    def signed_in(request: Request, response: Response, conn, user_id: int) -> Response:
        # A session this browser already held ends here: nothing would hold its cookie any
        # more, yet it would stay valid for the rest of its 30 days (HIR-1031).
        end_session(conn, request.cookies.get(SESSION_COOKIE))
        token = start_session(conn, user_id, now())
        conn.commit()
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_DAYS * 86400,
            path="/",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return response

    def oauth_start(url: str, query: dict, cookie: str, state: str, verifier: str, next: str):
        """Send the person to Google or GitHub, holding the state, the PKCE verifier and the
        page to go back to in a short-lived cookie that only that provider's addresses get."""
        resp = RedirectResponse(f"{url}?{urlencode(query)}", 303)
        held = json.dumps({"state": state, "verifier": verifier, "next": safe_next(next)})
        resp.set_cookie(
            cookie,
            base64.urlsafe_b64encode(held.encode()).decode(),
            max_age=OAUTH_MINUTES * 60,
            path=f"/api/auth/{cookie.removeprefix('hr_')}",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return resp

    def oauth_held(request: Request, cookie: str) -> tuple[dict, str, str]:
        """What the start put in the cookie: (all of it, state, verifier); empty when none."""
        try:
            held = json.loads(base64.urlsafe_b64decode(request.cookies.get(cookie, "")))
            return held, str(held["state"]), str(held["verifier"])
        except (ValueError, KeyError, TypeError):
            return {}, "", ""

    def state_ok(expected: str, state: str, code: str) -> bool:
        return bool(expected and state and code and hmac.compare_digest(expected, state))

    class EmailRequest(BaseModel):
        email: str
        next: str | None = None

    @r.post("/api/auth/email", dependencies=[Depends(same_site)])
    def post_email(body: EmailRequest, request: Request, conn=Depends(conn_dep)):
        email = clean_email(body.email)
        if email is None:
            raise HTTPException(422, "not an email address")
        if mailer is None:
            raise HTTPException(503, "sign-in by email is not set up")
        stamp = now()
        # Hold the write lock across both limits and the token insert so simultaneous requests
        # for one inbox cannot all read 0 and send more than EMAIL_LINKS_PER_HOUR (HIR-1170).
        conn.execute("BEGIN IMMEDIATE")
        try:
            prune_login_addresses(conn, stamp)
            if links_in_last_hour(conn, email, stamp) >= EMAIL_LINKS_PER_HOUR:
                conn.commit()
                raise HTTPException(429, "too many sign-in links; try again in an hour")
            if not take_address_slot(conn, request.client.host if request.client else "", stamp):
                conn.commit()
                raise HTTPException(429, "too many sign-in links; try again in an hour")
            token = new_login_link(conn, email, stamp)
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        asked = [*asked_here(request), token_hash(token)][-EMAIL_LINKS_PER_HOUR:]
        link = f"{settings.site}/api/auth/email/callback?" + urlencode(
            {"token": token, "next": safe_next(body.next)}
        )
        mailer(
            email,
            "Your Hiring Radar sign-in link",
            "Open this link to sign in to Hiring Radar:\n\n"
            f"{link}\n\n"
            f"It works once, for {LOGIN_LINK_MINUTES} minutes.\n"
            "If you did not ask for it, ignore this email: nothing happens.\n",
        )
        # The same answer for every address, with an account or without (no account discovery).
        resp = JSONResponse({"sent": True})
        resp.set_cookie(
            EMAIL_COOKIE,
            base64.urlsafe_b64encode(json.dumps(asked).encode()).decode(),
            max_age=LOGIN_LINK_MINUTES * 60,
            path="/api/auth/email",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return resp

    def asked_here(request: Request) -> list[str]:
        """The hashes of the links this browser asked for in the last minutes; [] when none."""
        try:
            held = json.loads(base64.urlsafe_b64decode(request.cookies.get(EMAIL_COOKIE, "")))
        except (ValueError, TypeError):
            return []
        return [h for h in held if isinstance(h, str)] if isinstance(held, list) else []

    def email_sign_in(request: Request, token: str, next: str, conn):
        stamp = now()
        email = use_login_link(conn, token, stamp)
        if email is None:
            conn.commit()
            return _failed("This sign-in link has expired or was already used. Ask for a new one.")
        user_id = user_for(conn, "email", email, email, stamp)
        return signed_in(request, RedirectResponse(safe_next(next), 303), conn, user_id)

    @r.get("/api/auth/email/callback", include_in_schema=False)
    def email_callback(request: Request, token: str = "", next: str = "/", conn=Depends(conn_dep)):
        """The link from the email. The browser that asked for it is signed in at once; any
        other browser gets a page that asks first, and the link stays unused (HIR-932)."""
        if token and any(hmac.compare_digest(h, token_hash(token)) for h in asked_here(request)):
            return email_sign_in(request, token, next, conn)
        email = link_email(conn, token, now())
        if email is None:
            return _failed("This sign-in link has expired or was already used. Ask for a new one.")
        return _confirm_page(email, token, next)

    @r.post("/api/auth/email/callback", include_in_schema=False, dependencies=[Depends(same_site)])
    def email_confirm(
        request: Request, token: str = Form(""), next: str = Form("/"), conn=Depends(conn_dep)
    ):
        """The "Sign in" button on the page above, pressed on this site's own page."""
        return email_sign_in(request, token, next, conn)

    @r.get("/api/auth/google", include_in_schema=False)
    def google_start(next: str = "/"):
        if google is None:
            raise HTTPException(503, "sign-in with Google is not set up")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        query = {
            "client_id": settings.google_client_id,
            "redirect_uri": google_redirect,
            "response_type": "code",
            "scope": GOOGLE_SCOPE,
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return oauth_start(GOOGLE_AUTH, query, OAUTH_COOKIE, state, verifier, next)

    @r.get("/api/auth/google/callback", include_in_schema=False)
    def google_callback(request: Request, code: str = "", state: str = "", conn=Depends(conn_dep)):
        held, expected, verifier = oauth_held(request, OAUTH_COOKIE)
        if google is None:
            raise HTTPException(503, "sign-in with Google is not set up")
        if not state_ok(expected, state, code):
            return _failed(
                "This Google sign-in did not come from here, or took too long. Try again."
            )
        try:
            info = google.userinfo(google.exchange(code, verifier, google_redirect))
        except Exception:  # noqa: BLE001 — Google said no, or did not answer
            return _failed("Google did not confirm the sign-in. Try again.")
        email = clean_email(str(info.get("email", "")))
        if email is None or info.get("email_verified") is not True or not info.get("sub"):
            return _failed("Google has not verified this account's email address.")
        user_id = user_for(conn, "google", str(info["sub"]), email, now())
        resp = signed_in(request, RedirectResponse(safe_next(held.get("next")), 303), conn, user_id)
        resp.delete_cookie(OAUTH_COOKIE, path="/api/auth/google", secure=secure, httponly=True)
        return resp

    @r.get("/api/auth/github", include_in_schema=False)
    def github_start(next: str = "/"):
        if github is None:
            raise HTTPException(503, "sign-in with GitHub is not set up")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        query = {
            "client_id": settings.github_client_id,
            "redirect_uri": github_redirect,
            "scope": GITHUB_SCOPE,
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        return oauth_start(GITHUB_AUTH, query, GITHUB_COOKIE, state, verifier, next)

    @r.get("/api/auth/github/callback", include_in_schema=False)
    def github_callback(request: Request, code: str = "", state: str = "", conn=Depends(conn_dep)):
        held, expected, verifier = oauth_held(request, GITHUB_COOKIE)
        if github is None:
            raise HTTPException(503, "sign-in with GitHub is not set up")
        if not state_ok(expected, state, code):
            return _failed(
                "This GitHub sign-in did not come from here, or took too long. Try again."
            )
        try:
            # The token lives only inside this call: the id and emails are read, then it is
            # dropped, never stored (nor the refresh token GitHub may send with it).
            access = github.exchange(code, verifier, github_redirect)
            subject, emails = github.user_id(access), github.emails(access)
        except Exception:  # noqa: BLE001 — GitHub said no, or did not answer
            return _failed("GitHub did not confirm the sign-in. Try again.")
        email = github_email(emails)
        if email is None or not subject:
            return _failed(
                "Your GitHub account has no verified primary email address, so it cannot be "
                "used to sign in. Please sign in with Google or an emailed link instead."
            )
        user_id = user_for(conn, "github", subject, email, now())
        resp = signed_in(request, RedirectResponse(safe_next(held.get("next")), 303), conn, user_id)
        resp.delete_cookie(GITHUB_COOKIE, path="/api/auth/github", secure=secure, httponly=True)
        return resp

    def providers_on() -> dict:
        return {
            "email": mailer is not None,
            "google": google is not None,
            "github": github is not None,
        }

    @r.get("/api/auth/providers")
    def providers():
        """Which ways in are set up, so the site shows only those buttons."""
        return JSONResponse(providers_on(), headers={"Cache-Control": "no-store"})

    def signed_out() -> JSONResponse:
        resp = JSONResponse({"signed_in": False}, headers={"Cache-Control": "no-store"})
        resp.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
        return resp

    @r.post("/api/auth/logout", dependencies=[Depends(same_site)])
    def logout(request: Request, conn=Depends(conn_dep)):
        end_session(conn, request.cookies.get(SESSION_COOKIE))
        conn.commit()
        return signed_out()

    @r.post("/api/auth/logout-everywhere", dependencies=[Depends(same_site)])
    def logout_everywhere(request: Request, conn=Depends(conn_dep)):
        """Sign out on all devices (HIR-1031): every session of the signed-in account ends,
        this one included, so a lost phone or a shared computer is signed out too.
        With no live session here (signed out in another tab, expired) it cannot know whose
        devices to end, so it ends none and answers 401, never a 200 that reads as done
        (HIR-1168): someone signing out a lost phone must not believe it worked."""
        user = session_user(conn, request.cookies.get(SESSION_COOKIE), now())
        if user is None:
            resp = JSONResponse(
                {"detail": "not signed in"}, status_code=401, headers={"Cache-Control": "no-store"}
            )
            resp.delete_cookie(
                SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="lax"
            )
            return resp
        end_all_sessions(conn, user["id"])
        conn.commit()
        return signed_out()

    @r.get("/api/auth/state")
    def state(request: Request):
        """Everything the site needs to draw the header in one answer, always 200 (so a
        signed-out visitor's page has no failed request): accounts on, which ways in are set
        up, and who is signed in with which sign-in methods, or null."""
        body = {"enabled": True, "providers": providers_on(), "user": None}
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            cm = ro_conn() if ro_conn is not None else contextmanager(conn_dep)()
            with cm as conn:
                user = session_user(conn, token, now())
                if user is not None:
                    body["user"] = {
                        "email": user["email"],
                        "methods": sign_in_methods(conn, user["id"]),
                    }
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    @r.get("/api/me")
    def me(request: Request, conn=Depends(conn_dep)):
        user = session_user(conn, request.cookies.get(SESSION_COOKIE), now())
        if user is None:
            raise HTTPException(401, "not signed in")
        return JSONResponse({"email": user["email"]}, headers={"Cache-Control": "no-store"})
