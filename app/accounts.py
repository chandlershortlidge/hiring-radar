"""Sign-in on the server: a one-time emailed link or Google, sessions, sign-out (HIR-561).

Does: send a sign-in link by email (through Resend), sign a person in with Google (OAuth
with PKCE and state, verified emails only), keep them signed in with a cookie for 30 days,
say who is signed in (/api/me), and sign them out. One email is one account however the
person signs in (decisions/2026-12-06-hir-560-optional-accounts.md).

Does NOT: store a profile or saved jobs (HIR-562), draw any button (HIR-563), offer GitHub
(HIR-657), or touch the admin page's password, which is the web server's and stays apart
from these sessions (deploy/Caddyfile).

Off unless `HIRING_RADAR_ACCOUNTS=on` (the server's settings file, /etc/hiring-radar.env):
switched off, none of these routes exists and every one answers 404, like any unknown /api
address. The keys it needs on, in the same file: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET,
RESEND_API_KEY.

Invariants:
- No token is stored as given: the session cookie and the emailed link hold a random token
  (`secrets.token_urlsafe(32)`); the database keeps its SHA-256, so a backup signs no one in.
- An emailed link works once and for 15 minutes; a session lasts 30 days (app/invariants.py
  holds both numbers and checks the stored rows against them).
- Asking for a link answers the same whether or not the email has an account.
- Every request here that changes something (asking for a link, signing out) must come from
  the site itself: its Origin header is the site's address, or it is refused (CSRF).
- After signing in a person goes back to a page of this site, never to another address.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.request
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel

from app.invariants import LOGIN_LINK_MINUTES, SESSION_DAYS

SESSION_COOKIE = "hr_session"
OAUTH_COOKIE = "hr_google"  # the Google sign-in in progress: state, PKCE verifier, next page
OAUTH_MINUTES = 10
EMAIL_LINKS_PER_HOUR = 5  # per email address
IP_LINKS_PER_HOUR = 20  # per visitor address, counted in memory: addresses are never stored
SENDER = "Hiring Radar <login@hiringradar.app>"

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
RESEND_SEND = "https://api.resend.com/emails"

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_STAMP = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    site: str = "https://hiringradar.app"  # the address the links point to and Origin must be
    google_client_id: str = ""
    google_client_secret: str = ""
    resend_api_key: str = ""

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Settings":
        env = os.environ if env is None else env
        return cls(
            enabled=env.get("HIRING_RADAR_ACCOUNTS", "").strip().lower() == "on",
            site=env.get("HIRING_RADAR_SITE", "").strip().rstrip("/") or cls.site,
            google_client_id=env.get("GOOGLE_CLIENT_ID", "").strip(),
            google_client_secret=env.get("GOOGLE_CLIENT_SECRET", "").strip(),
            resend_api_key=env.get("RESEND_API_KEY", "").strip(),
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


@dataclass
class PerHour:
    """At most `limit` events per key in any hour, in memory. One server process answers
    every request (deploy/hiring-radar.service), so this counts all of them; a restart forgets."""

    limit: int
    clock: Callable[[], float] = time.monotonic
    seen: dict[str, deque] = field(default_factory=lambda: defaultdict(deque))

    def take(self, key: str) -> bool:
        now = self.clock()
        q = self.seen[key]
        while q and q[0] <= now - 3600:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.seen) > 10_000:  # forget addresses with nothing left in their hour
            for k in [k for k, v in self.seen.items() if not v or v[-1] <= now - 3600]:
                del self.seen[k]
        return True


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


def start_session(conn, user_id: int, now: str) -> str:
    """A new session; returns the token for the cookie (only its hash is stored)."""
    conn.execute("DELETE FROM session WHERE expires_at <= ?", (now,))
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO session (id, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash(token), user_id, now, later(now, days=SESSION_DAYS)),
    )
    return token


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


def _failed(message: str) -> HTMLResponse:
    """A sign-in that did not work: a plain page that says so, with the way back."""
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        f"<title>Sign-in failed</title><p>{message}</p><p><a href='/'>Back to Hiring Radar</a></p>",
        status_code=400,
        headers={"Cache-Control": "no-store"},
    )


def add_routes(
    r: FastAPI,
    settings: Settings,
    conn_dep,
    now: Callable[[], str],
    mailer: Mailer | None = None,
    google: Google | None = None,
    ip_limit: PerHour | None = None,
) -> None:
    """Add the sign-in routes to the app itself (not through a sub-router), so every check
    that walks the app's routes sees them."""
    mailer = mailer or (resend_mailer(settings.resend_api_key) if settings.resend_api_key else None)
    if google is None and settings.google_client_id and settings.google_client_secret:
        google = GoogleHttp(settings.google_client_id, settings.google_client_secret)
    ip_limit = ip_limit or PerHour(IP_LINKS_PER_HOUR)
    secure = settings.site.startswith("https://")
    google_redirect = f"{settings.site}/api/auth/google/callback"

    def same_site(request: Request) -> None:
        """CSRF: a request that changes something must come from the site's own pages."""
        if request.headers.get("origin", "") != settings.site:
            raise HTTPException(403, "request from another site")

    def signed_in(response: Response, conn, user_id: int) -> Response:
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
        if links_in_last_hour(conn, email, stamp) >= EMAIL_LINKS_PER_HOUR:
            raise HTTPException(429, "too many sign-in links; try again in an hour")
        if not ip_limit.take(request.client.host if request.client else ""):
            raise HTTPException(429, "too many sign-in links; try again in an hour")
        token = new_login_link(conn, email, stamp)
        conn.commit()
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
        return {"sent": True}

    @r.get("/api/auth/email/callback", include_in_schema=False)
    def email_callback(token: str = "", next: str = "/", conn=Depends(conn_dep)):
        stamp = now()
        email = use_login_link(conn, token, stamp)
        if email is None:
            conn.commit()
            return _failed("This sign-in link has expired or was already used. Ask for a new one.")
        user_id = user_for(conn, "email", email, email, stamp)
        return signed_in(RedirectResponse(safe_next(next), 303), conn, user_id)

    @r.get("/api/auth/google", include_in_schema=False)
    def google_start(next: str = "/"):
        if google is None:
            raise HTTPException(503, "sign-in with Google is not set up")
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        query = urlencode(
            {
                "client_id": settings.google_client_id,
                "redirect_uri": google_redirect,
                "response_type": "code",
                "scope": "openid email",
                "state": state,
                "code_challenge": pkce_challenge(verifier),
                "code_challenge_method": "S256",
                "prompt": "select_account",
            }
        )
        resp = RedirectResponse(f"{GOOGLE_AUTH}?{query}", 303)
        held = json.dumps({"state": state, "verifier": verifier, "next": safe_next(next)})
        resp.set_cookie(
            OAUTH_COOKIE,
            base64.urlsafe_b64encode(held.encode()).decode(),
            max_age=OAUTH_MINUTES * 60,
            path="/api/auth/google",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return resp

    @r.get("/api/auth/google/callback", include_in_schema=False)
    def google_callback(request: Request, code: str = "", state: str = "", conn=Depends(conn_dep)):
        try:
            held = json.loads(base64.urlsafe_b64decode(request.cookies.get(OAUTH_COOKIE, "")))
            expected, verifier = str(held["state"]), str(held["verifier"])
        except (ValueError, KeyError, TypeError):
            held, expected, verifier = {}, "", ""
        if google is None:
            raise HTTPException(503, "sign-in with Google is not set up")
        if not expected or not state or not hmac.compare_digest(expected, state) or not code:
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
        resp = signed_in(RedirectResponse(safe_next(held.get("next")), 303), conn, user_id)
        resp.delete_cookie(OAUTH_COOKIE, path="/api/auth/google", secure=secure, httponly=True)
        return resp

    @r.post("/api/auth/logout", dependencies=[Depends(same_site)])
    def logout(request: Request, conn=Depends(conn_dep)):
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            conn.execute("DELETE FROM session WHERE id = ?", (token_hash(token),))
            conn.commit()
        resp = JSONResponse({"signed_in": False}, headers={"Cache-Control": "no-store"})
        resp.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
        return resp

    @r.get("/api/me")
    def me(request: Request, conn=Depends(conn_dep)):
        user = session_user(conn, request.cookies.get(SESSION_COOKIE), now())
        if user is None:
            raise HTTPException(401, "not signed in")
        return JSONResponse({"email": user["email"]}, headers={"Cache-Control": "no-store"})
