"""The robot visitor's own way in (HIR-565): signs in one fixed test account, and only when
the server holds the robot's secret.

The robot visitor (web/e2e/account-watch.spec.js) checks after every deploy that signing in
still works: it signs in, saves a job, edits the profile and signs out. It cannot read an
inbox or press Google's buttons, so it uses this door instead, then does everything else
the way a visitor does.

Does: `POST /api/auth/robot` with the header `X-Robot-Secret` equal to
`HIRING_RADAR_ROBOT_SECRET` (the server's settings file) signs the browser in to the account
ROBOT_EMAIL, made on first use, with the same 30-day session cookie as any sign-in.

Does NOT: sign in to any other account, whatever is sent (the request carries no email); exist
when the secret is unset or shorter than MIN_SECRET characters (the address then answers 404
like any unknown /api address); exist when accounts are switched off.

Invariants:
- The only account this can open is ROBOT_EMAIL. A leaked secret opens the robot's account
  and nothing else.
- The secret is compared in constant time, and a wrong one is refused (403) exactly like a
  missing one.
- Like every sign-in request, it must come from the site's own pages (Origin), so another
  site cannot sign a visitor into the robot's account.
"""

import hmac
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.accounts import SESSION_COOKIE, Settings, site_check, start_session, user_for
from app.invariants import SESSION_DAYS

ROBOT_EMAIL = "robot@hiringradar.app"
MIN_SECRET = 32
HEADER = "x-robot-secret"


def secret_usable(secret: str | None) -> bool:
    return isinstance(secret, str) and len(secret.strip()) >= MIN_SECRET


def add_routes(
    r: FastAPI, settings: Settings, conn_dep, now: Callable[[], str], secret: str | None
) -> bool:
    """Add the robot's door when the secret is usable; returns whether it was added."""
    if not secret_usable(secret):
        return False
    expected = secret.strip().encode()
    same_site = site_check(settings)
    secure = settings.site.startswith("https://")

    @r.post("/api/auth/robot", include_in_schema=False, dependencies=[Depends(same_site)])
    def robot_sign_in(request: Request, conn=Depends(conn_dep)):
        given = request.headers.get(HEADER, "").encode()
        if not hmac.compare_digest(given, expected):
            raise HTTPException(403, "not the robot")
        stamp = now()
        user_id = user_for(conn, "email", ROBOT_EMAIL, ROBOT_EMAIL, stamp)
        token = start_session(conn, user_id, stamp)
        conn.commit()
        resp = JSONResponse({"email": ROBOT_EMAIL}, headers={"Cache-Control": "no-store"})
        resp.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_DAYS * 86400,
            path="/",
            secure=secure,
            httponly=True,
            samesite="lax",
        )
        return resp

    return True
