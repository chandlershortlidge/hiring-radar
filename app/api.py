"""HTTP API for the dashboard, plus static serving of the built frontend.

Does: expose read endpoints over app/queries.py, the MCP server at /mcp (app/mcp_server.py),
the pages that tell an agent where that server is (app/discovery.py: /llms.txt, the Server
Card and the AI Catalog), the privacy notice and the Impressum (/datenschutz, /impressum),
and the "doesn't belong here" flag on a job (app/flags.py: flag, note, un-flag), which is
the only thing a visitor can write without an account. Sign-in, when accounts are switched
on, is app/accounts.py; a signed-in person's profile and saved jobs, app/account_data.py.
Serves web/dist/ at / when it exists.

Does NOT: add a job or settle a proposed skill (HIR-346 removed both from the site: jobs
are added from the command line through app/add.py, proposed skills are settled in
skill-list pull requests), call a model, compute the profile match (the profile lives in
the browser; the frontend computes coverage from /api/skills and job detail), edit the
taxonomy, or poll feeds.

Every read route under /api answers for the public: app/queries.py leaves out the places
and career tracks that are still incubating (app/scope.py, HIR-395), and no route there asks
it not to. The one exception is /admin (app/admin.py, HIR-398), a read-only page that lists
every place and track, incubating ones included. It is not under /api, nothing on the site
links to it, and the web server keeps it behind the password (tests/test_admin.py).

Invariants: every filter is validated against the allowed values and rejected with 422
otherwise; DB connections are per request; the API boots without model credentials.
"""

import asyncio
import hashlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import (
    account_data,
    accounts,
    admin,
    body_limit,
    busy,
    client_ip,
    db,
    discovery,
    flags,
    indexnow,
    mcp_server,
    queries as q,
    rate_limit,
    robot_sign_in,
    seo,
    seo_render,
    seo_schema,
)
from app import sentry_hook
from app.response_cache import ResponseCache, data_version, file_fingerprint
from app.extract import DEFAULT_MODEL as EXTRACT_MODEL, extractor_version
from app.ingest import now_iso
from app.skill_tree import skill_tree
from app.taxonomy import Taxonomy, load_added
from app.targeted_reread import record_snapshot

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("HIRING_RADAR_DB", ROOT / "data" / "hiring-radar.db"))
WEB_DIST = ROOT / "web" / "dist"
LEGAL_DIR = ROOT / "app" / "legal"
LEGAL_PAGES = ("datenschutz", "impressum")  # the privacy notice and the Impressum (HIR-476)
# The profile drawer's skill counts (web/src/ProfileDrawer.jsx): the whole market, every
# city, every job ever collected, asked for the same way on every visit. Kept in memory and
# worked out at startup (app/response_cache.py, HIR-705): worked out afresh it took 7 to 20
# seconds on the live server.
DRAWER_SKILLS = q.Filters(requirement="all", window="all")
# The every-city skill counts at the default filters (HIR-707): what the home page and the
# Compare cities chart ask for (compare mode keeps the cities empty so one request covers
# them all, HIR-196), for all roles and for each job family. Worked out afresh about 14 s
# live, and the robot visitor's compare check, which waits 15, flaked on it. A level,
# language or other filter picked on the page is still worked out fresh.
EVERY_CITY_SKILLS = (q.Filters(), *(q.Filters(families=(f,)) for f in q.FAMILIES))
# Worked out at startup in this order: all roles first (the home page and the robot's
# compare check), then the drawer, then each family.
KEPT_SKILLS = (EVERY_CITY_SKILLS[0], DRAWER_SKILLS, *EVERY_CITY_SKILLS[1:])
# Every other read a click makes (HIR-801): counts, skills, related, together, rising,
# stats and job lists, kept per exact question until the database changes, so a click
# someone already made costs almost nothing. At 20 visitors at once the live server, which
# worked each one out afresh, took 19 s on the slowest clicks. The memory they may take, per
# server process: past it the answers asked for least recently are dropped first.
ANSWERS_MAX_BYTES = int(os.environ.get("HIRING_RADAR_ANSWERS_MB", "32")) * 1024 * 1024


PUBLIC_CACHE = {"Cache-Control": "public, max-age=60, stale-while-revalidate=300"}


class _ApiNoindexMiddleware:
    """ASGI middleware: add `X-Robots-Tag: noindex, nofollow` to `/api/*` responses (HIR-1371).

    `/robots.txt` allows public `/api/*` reads so Googlebot's Web Rendering Service can
    hydrate the React SPA without hitting blocked-fetch errors; this header ensures raw JSON
    API endpoints are never indexed as standalone search results.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path != "/api" and not path.startswith("/api/"):
            return await self.app(scope, receive, send)

        async def send_with_noindex(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                if not any(k.lower() == b"x-robots-tag" for k, _ in headers):
                    headers.append((b"x-robots-tag", b"noindex, nofollow"))
                    message = {**message, "headers": headers}
            await send(message)

        return await self.app(scope, receive, send_with_noindex)


def _json_bytes(body) -> bytes:
    """Cached readers already return JSON values. Serialize once without copying the tree."""
    return JSONResponse(body).body


def _json(body: bytes, *, headers: dict[str, str] | None = PUBLIC_CACHE) -> Response:
    return Response(content=body, media_type="application/json", headers=headers)


def _canonical_filters(f: q.Filters) -> q.Filters:
    """Canonicalize filter order/whitespace for cache keys so equivalent queries share one entry."""
    return q.Filters(
        cities=tuple(sorted(f.cities)),
        seniorities=tuple(sorted(f.seniorities)),
        families=tuple(sorted(f.families)),
        requirement=f.requirement,
        window=f.window,
        german=f.german,
        degree=f.degree,
        production=f.production,
        skill_ids=tuple(sorted(f.skill_ids)),
        query=f.query.strip(),
        text=f.text.strip(),
    )


def _legal_page(name: str):
    def page():
        return FileResponse(LEGAL_DIR / f"{name}.html", media_type="text/html; charset=utf-8")

    return page


FoundVia = Literal["linkedin", "indeed", "company_site", "referral", "other"]


def _migrate_at_start(db_path: Path) -> None:
    """Bring the database up to date once, before the first request (HIR-757). Requests no
    longer migrate. A failure here stops the server from starting, loudly, rather than
    letting every request fail against a half-updated schema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    c = db.connect(db_path)
    try:
        db.migrate(c)
    finally:
        c.close()


def _record_snapshot(db_path: Path, tax: Taxonomy) -> None:
    """Remember the skill list this version runs under (HIR-224). Every deploy restarts this
    process, so the version that was live before a skill-list merge is always on record and
    the next poll can re-read only the postings the added skills could change. Never stops
    the dashboard from starting: without a record the next change simply re-reads in full."""
    try:
        c = db.connect(db_path)
        try:
            record_snapshot(c, tax, EXTRACT_MODEL)
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001 — a missing record only costs a full re-read
        print(f"warning: could not record the extractor snapshot: {type(e).__name__}: {e}")


def create_app(
    db_path: Path = DB_PATH,
    taxonomy: Taxonomy | None = None,
    skill_added: dict[str, str] | None = None,
    account_settings: accounts.Settings | None = None,
    mailer: accounts.Mailer | None = None,
    google: accounts.Google | None = None,
    github: accounts.GitHub | None = None,
    robot_secret: str | None = None,
    alert_dispatcher: sentry_hook.Dispatcher | None = None,
    max_in_flight: int = busy.DEFAULT_LIMIT,
    api_rate_burst: int = rate_limit.DEFAULT_BURST,
    api_rate_per_sec: float = rate_limit.DEFAULT_RATE,
    api_rate_shared: mcp_server.SharedCounts | None = None,
) -> FastAPI:
    tax = taxonomy or Taxonomy.load()
    # The day each skill joined the list; only "what's rising" (here and in the MCP) reads it.
    added = load_added() if skill_added is None else skill_added
    # The MCP server (app/mcp_server.py): the same reads as tools for anyone's Claude, at /mcp.
    mcp = mcp_server.build_server(db_path, tax, lambda: now_iso(), added)

    def skills_answer(f: q.Filters) -> bytes:
        return answer(("skills", f, ()))

    def skills_response(conn, f: q.Filters) -> dict:
        r = q.skill_frequency(conn, f, now_iso(), with_city_totals=True)
        r["skills"] = with_display(r["skills"])
        return r

    def related_response(conn, f: q.Filters) -> dict:
        r = q.related_skills(conn, f, now_iso())
        r["skills"] = with_display(r["skills"])
        return r

    def together_response(conn, f: q.Filters) -> dict:
        r = q.skills_together(conn, f, now_iso())
        r["skills"] = with_display(r["skills"])
        return r

    def rising_response(conn, f: q.Filters) -> dict:
        r = q.rising_skills(conn, f, now_iso(), added)
        r["risers"], r["fallers"] = with_display(r["risers"]), with_display(r["fallers"])
        return r

    def stats_response(conn, _f) -> dict:
        return q.stats(conn, now_iso(), skills_tracked=len(tax.skills))

    def jobs_response(
        conn, f: q.Filters, sort: str, limit: int, offset: int, requirements_only: bool
    ) -> dict:
        r = q.list_jobs(conn, f, now_iso(), sort, limit, offset)
        if requirements_only:
            # Compare counts matches in the browser over the same pages as the list.
            # Keep even jobs with no requirements in the denominator.
            r["jobs"] = [
                {"required_skills": j["required_skills"], "required_groups": j["required_groups"]}
                for j in r["jobs"]
            ]
            return r
        # Several cities (compare): how the list splits over them, so its count can say how
        # many jobs are listed in more than one and the numbers add up (HIR-663).
        if len(f.cities) > 1:
            r["city_split"] = q.city_split(conn, f, now_iso())
        flagged = flags.flagged_job_ids(conn, [j["id"] for j in r["jobs"]])
        for j in r["jobs"]:
            j["flagged"] = j["id"] in flagged
        return r

    def counts_response(conn, f: q.Filters) -> dict:
        return q.option_counts(conn, f, now_iso())

    def places_response(conn, f: q.Filters) -> dict:
        return q.place_counts(conn, f, now_iso())

    readers = {
        "skills": skills_response,
        "related": related_response,
        "together": together_response,
        "rising": rising_response,
        "stats": stats_response,
        "jobs": jobs_response,
        "counts": counts_response,
        "places": places_response,
    }

    def answer(key) -> bytes:
        """Work one kept answer out: `key` is (which read, its filters, its other arguments)."""
        kind, f, extra = key
        with db.readonly(db_path) as c:
            return _json_bytes(readers[kind](c, f, *extra))

    # Many distinct cold queries competing for SQLite and Python time slow down even
    # short reads. Limit only the work after same-key requests have been coalesced.
    # Hits, startup warming and background refreshes never wait for these slots.
    fill_slots = BoundedSemaphore(2)

    def filtered_answer(key) -> bytes:
        with fill_slots:
            return answer(key)

    # Moves only when the job data changes (migration 047), not on every write to the file.
    fingerprint = lambda: data_version(db_path)  # noqa: E731
    kept = ResponseCache(skills_answer, fingerprint)
    answers = ResponseCache(
        filtered_answer, fingerprint, stale_ok=False, max_bytes=ANSWERS_MAX_BYTES
    )

    def _prune_expired_visitor_hashes() -> None:
        """Delete visitor-address hashes older than 1 hour even during quiet spells (HIR-1169)."""
        try:
            c = db.connect(db_path)
            try:
                accounts.prune_login_addresses(c, now_iso())
                c.commit()
            finally:
                c.close()
        except Exception:  # noqa: BLE001 — never crash the server over housekeeping
            pass
        for shared in (shared_api_limit, mcp_endpoint.addresses.shared):
            if shared is not None:
                try:
                    shared.prune()
                except Exception:  # noqa: BLE001
                    pass

    @asynccontextmanager
    async def lifespan(_app):
        # Before the first visitor: the kept counts are ready when the site is.
        # An async task nobody awaited, or a callback that raised, reaches Sentry (HIR-750).
        from app import error_reports

        error_reports.install_loop_hook(asyncio.get_running_loop())
        kept.warm(*KEPT_SKILLS)

        async def _periodic_prune():
            while True:
                await asyncio.sleep(600)
                await asyncio.to_thread(_prune_expired_visitor_hashes)

        prune_task = asyncio.create_task(_periodic_prune())
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            prune_task.cancel()
            try:
                await prune_task
            except asyncio.CancelledError:
                pass
        # The MCP usage log is written in the background (HIR-750): on shutdown, write what
        # is still waiting, so a deploy loses no calls.
        if mcp.usage_log is not None:
            await asyncio.to_thread(mcp.usage_log.flush, 5.0)

    app = FastAPI(title="Hiring Radar", version="0.1.0", lifespan=lifespan)
    # Past this many public reads under way, "busy, try again" at once (app/busy.py, HIR-801).
    app.add_middleware(busy.InFlightLimit, limit=max_in_flight)
    # Per-IP rate limit on public /api/* reads, shared across workers (app/rate_limit.py, HIR-1265).
    shared_api_limit = (
        api_rate_shared
        if api_rate_shared is not None
        else mcp_server.SharedCounts(mcp_server.SharedCounts.path_for(db_path))
    )
    app.add_middleware(
        rate_limit.PublicApiRateLimit,
        burst=api_rate_burst,
        rate=api_rate_per_sec,
        shared=shared_api_limit,
    )
    # Oversized requests to the open archived-jobs check (HIR-972) and sign-in/account
    # addresses (HIR-1030) are refused before they are read (app/body_limit.py). Added
    # after busy/rate-limit so a refused request is never counted as busy.
    app.add_middleware(body_limit.BodyLimit)
    # Keep raw JSON `/api/*` endpoints out of search results while `/robots.txt` allows
    # crawlers to fetch them for SPA rendering (HIR-1371).
    app.add_middleware(_ApiNoindexMiddleware)
    # Outermost middleware (HIR-471): unwrap Cloudflare's CF-Connecting-IP only when the
    # connecting peer is in Cloudflare's published ranges, so every rate limiter (/api/*,
    # /mcp, /api/auth/email) counts per real visitor and ignores spoofed headers.
    app.add_middleware(client_ip.CloudflareIPMiddleware)
    mcp_endpoint = mcp_server.endpoint(mcp)
    app.add_route(mcp_server.PATH, mcp_endpoint, include_in_schema=False)

    @app.exception_handler(OverflowError)
    def _number_too_large(request: Request, exc: OverflowError):
        # A job number or offset past SQLite's 64-bit range (16 Dec, a scanner sent
        # /api/jobs/99999999999999999999). No job has such a number: "not found", not a 500.
        return Response('{"detail":"Not found"}', status_code=404, media_type="application/json")

    _migrate_at_start(db_path)
    _prune_expired_visitor_hashes()
    _record_snapshot(db_path, tax)

    def conn_dep():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # No migrating here (HIR-757): the start did it. On a deploy the new code reaches the
        # disk minutes before the restart, and the old app must not apply its changes.
        # WAL mode was already enabled at startup, so skip per-request PRAGMA journal_mode.
        c = db.connect(db_path, same_thread=False, setup_wal=False)
        try:
            yield c
        finally:
            c.close()

    def filters(
        city: list[str] = Query(default=[]),
        seniority: list[str] = Query(default=[]),
        family: list[str] = Query(default=[]),
        requirement: str = "required",
        window: str = "open",
        german: str = "any",
        degree: str = "any",
        production: str = "any",
        skill: list[str] = Query(default=[]),
        q_: str = Query(default="", alias="q"),
        text: str = Query(default=""),
    ) -> q.Filters:
        # The same check the MCP tools use (app/mcp_server.py), so both reject the same values.
        try:
            return q.make_filters(
                tax.skills,
                cities=city,
                seniorities=seniority,
                families=family,
                requirement=requirement,
                window=window,
                german=german,
                degree=degree,
                production=production,
                skill_ids=skill,
                query=q_,
                text=text,
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    def with_display(skills: list[dict]) -> list[dict]:
        for s in skills:
            t = tax.skills.get(s["skill_id"])
            s["display"] = t.display if t else s["skill_id"]
        return skills

    # --- reads ----------------------------------------------------------------------

    @app.get("/api/stats")
    async def get_stats():
        return _json(await answers.aget(("stats", None, ())))

    @app.get("/api/skills")
    async def get_skills(f: q.Filters = Depends(filters)):
        cf = _canonical_filters(f)
        if cf in KEPT_SKILLS:
            return _json(await kept.aget(cf))
        return _json(await answers.aget(("skills", cf, ())))

    @app.get("/api/skills/related")
    async def get_related_skills(f: q.Filters = Depends(filters)):
        """What the jobs listing every `skill` also list. Same filters as /api/skills;
        at least one `skill` is required, and several mean AND."""
        if not f.skill_ids:
            raise HTTPException(422, "skill is required")
        return _json(await answers.aget(("related", _canonical_filters(f), ())))

    @app.get("/api/skills/together")
    async def get_skills_together(f: q.Filters = Depends(filters)):
        """The profile drawer's suggestions (HIR-672): the most-asked skills under these
        filters and how often each is asked beside every other skill. Unranked: the
        browser ranks them against the profile, which is never sent. `skill` is ignored:
        the job set behind the chart never narrows by it either."""
        return _json(await answers.aget(("together", _canonical_filters(f), ())))

    @app.get("/api/skills/rising")
    async def get_rising_skills(f: q.Filters = Depends(filters)):
        """What's rising (HIR-232): skills whose share of open jobs moved between the last
        4 weeks and the 4 before. Reads `city`, `family` and `requirement` only; the other
        filters are ignored, so the two periods always have the most jobs behind them."""
        only = _canonical_filters(
            q.Filters(cities=f.cities, families=f.families, requirement=f.requirement)
        )
        return _json(await answers.aget(("rising", only, ())))

    @app.get("/api/skills/tree")
    def get_skill_tree(f: q.Filters = Depends(filters)):
        """The radial skill tree over the filtered job set. Same filters as /api/skills,
        except that `requirement` and `skill` are ignored: every node carries both the
        required and the mentioned share, and the tree always maps the whole market."""
        # The display names go in, not on: a label's width decides the layout, so the
        # tree cannot place anything without knowing what will be written.
        with db.readonly(db_path) as conn:
            return skill_tree(conn, f, now_iso(), {k: v.display for k, v in tax.skills.items()})

    @app.get("/api/jobs")
    async def get_jobs(
        f: q.Filters = Depends(filters),
        sort: str = "newest",
        limit: int = Query(20, ge=1, le=200),
        offset: int = Query(0, ge=0),
        requirements_only: bool = False,
    ):
        if sort not in q.SORTS:
            raise HTTPException(422, f"bad sort {sort!r}")
        return _json(
            await answers.aget(
                ("jobs", _canonical_filters(f), (sort, limit, offset, requirements_only))
            )
        )

    @app.post("/api/jobs/matching")
    def post_jobs_matching(
        f: q.Filters = Depends(filters),
        job_ids: list[int] = Body(..., embed=True, max_length=account_data.ARCHIVED_MAX),
    ):
        """Which of these jobs the job list holds under these filters (HIR-788): the list
        hides a visitor's archived jobs and takes them off its count. Stores nothing and
        is the same for anyone, so it needs no account; the ids come from the browser.
        With a city filter, `by_city` names them per chosen city too, so compare mode can
        take them off each city's number (HIR-766)."""
        stamp = now_iso()
        with db.readonly(db_path) as conn:
            found = {"job_ids": q.matching_job_ids(conn, f, stamp, job_ids)}
            if f.cities:
                found["by_city"] = q.matching_job_ids_by_city(conn, f, stamp, job_ids)
        return found

    @app.post("/api/jobs/by-ids")
    def post_jobs_by_ids(
        job_ids: list[int] = Body(..., embed=True, max_length=account_data.ARCHIVED_MAX),
    ):
        """These jobs in the job list's short form (HIR-869): the Saved and Archived views
        load every kept job in one request, not one full job each. No filter applies; a
        job the public may not see, or that is gone, is left out. Stores nothing and is
        the same for anyone, so it needs no account; the ids come from the browser."""
        with db.readonly(db_path) as conn:
            jobs = q.jobs_by_ids(conn, job_ids, now_iso())
            flagged = flags.flagged_job_ids(conn, [j["id"] for j in jobs])  # as jobs_response
        for j in jobs:
            j["flagged"] = j["id"] in flagged
        return JSONResponse({"jobs": jobs})

    @app.get("/api/jobs/counts")
    async def get_job_counts(f: q.Filters = Depends(filters)):
        """The city page's filter menus (HIR-671): the list's count, its count with the
        menus cleared, and the count under each option of each menu."""
        return _json(await answers.aget(("counts", _canonical_filters(f), ())))

    @app.get("/api/jobs/places")
    async def get_job_places(f: q.Filters = Depends(filters)):
        """The city picker's numbers (HIR-833): the job list's count in each place under
        these filters, and its count for the given cities together, each job once."""
        return _json(await answers.aget(("places", _canonical_filters(f), ())))

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: int):
        with db.readonly(db_path) as conn:
            d = q.job_detail(conn, job_id, now_iso())
            if d is None:
                raise HTTPException(404, "no such job")
            d["skills"] = with_display(d["skills"])
            d["flagged"] = bool(flags.flagged_job_ids(conn, [job_id]))
        return d

    # --- "this job doesn't belong here" (HIR-226) --------------------------------------

    class Flag(BaseModel):
        # The dashboard's state when the button was clicked, stored as sent: no list of
        # accepted keys here, so a filter the dashboard gains later is recorded untouched.
        view: dict
        note: str | None = None

    @app.post("/api/jobs/{job_id}/flag")
    def post_flag(job_id: int, body: Flag, conn=Depends(conn_dep)):
        if len(json.dumps(body.view)) > flags.VIEW_MAX_BYTES:
            raise HTTPException(422, "view is too large")
        flag_id = flags.add_flag(
            conn,
            job_id,
            body.view,
            body.note,
            now_iso(),
            skill_names={k: v.display for k, v in tax.skills.items()},
        )
        if flag_id is None:
            raise HTTPException(404, "no such job")
        return {"flag_id": flag_id, "flagged": True}

    @app.delete("/api/jobs/{job_id}/flag")
    def delete_flag(job_id: int, conn=Depends(conn_dep)):
        """A second click on the button. The flag is closed, never deleted."""
        return {"closed": flags.unflag(conn, job_id, now_iso()), "flagged": False}

    class FlagNote(BaseModel):
        note: str

    @app.post("/api/flags/{flag_id}/note")
    def post_flag_note(flag_id: int, body: FlagNote, conn=Depends(conn_dep)):
        if not flags.set_note(conn, flag_id, body.note):
            raise HTTPException(404, "no such open flag")
        return {"flag_id": flag_id, "note": flags.clean_note(body.note)}

    # One taxonomy per app. Validate the actual representation, including changes
    # that keep the version number. The proxy may serve it with different encodings.
    taxonomy_bytes = _json_bytes(
        {
            "version": tax.version,
            "skills": [
                {
                    "id": s.id,
                    "display": s.display,
                    "aliases": list(s.aliases),
                    "parents": list(s.parents),
                }
                for s in sorted(tax.skills.values(), key=lambda s: s.id)
            ],
        }
    )
    tag = f'"{hashlib.sha256(taxonomy_bytes).hexdigest()}"'
    taxonomy_headers = {"ETag": f"W/{tag}", "Cache-Control": "no-cache"}

    @app.get("/api/taxonomy")
    async def get_taxonomy(request: Request):
        validators = request.headers.get("if-none-match", "").split(",")
        if any(value.strip().removeprefix("W/") in ("*", tag) for value in validators):
            return Response(status_code=304, headers=taxonomy_headers)
        return Response(taxonomy_bytes, media_type="application/json", headers=taxonomy_headers)

    # --- sign-in (HIR-561, app/accounts.py) --------------------------------------------
    # Only when accounts are switched on; off, these addresses are unknown like any other.
    # The web server lets them through without the password (deploy/Caddyfile): the app
    # checks the request itself (Origin on every write, the session cookie on /api/me).

    acc = account_settings if account_settings is not None else accounts.Settings.from_env()
    if acc.enabled:
        accounts.add_routes(
            app,
            acc,
            conn_dep,
            lambda: now_iso(),
            mailer,
            google,
            github=github,
            ro_conn=lambda: db.readonly(db_path),
        )
        # The profile and saved jobs kept per account (HIR-562, app/account_data.py).
        account_data.add_routes(app, acc, conn_dep, lambda: now_iso(), tax.skills, filters)
        # The robot visitor's door to its one test account, only with its secret (HIR-565).
        secret = robot_secret
        if secret is None:
            secret = os.environ.get("HIRING_RADAR_ROBOT_SECRET", "")
        robot_sign_in.add_routes(app, acc, conn_dep, lambda: now_iso(), secret)
    else:
        # Off, the site still asks whether to draw a Sign in button (HIR-563).
        accounts.add_off_route(app)

    # Nothing else lives under /api: an unknown path there is 404 for every method, so it
    # never falls through to the pages below (which would answer a POST with 405 and a GET
    # with the home page). Registered after every real /api route, so it shadows none.
    @app.api_route(
        "/api/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def no_such_api_route(path: str):
        raise HTTPException(404, "no such route")

    # --- the admin page (HIR-398) -----------------------------------------------------
    # Read-only, and the only route that shows incubating places and tracks. The app does
    # not check who asks: the web server's password does (deploy/Caddyfile), and
    # tests/test_admin.py fails when that file would answer this address without it.

    def admin_html(_key) -> str:
        now = now_iso()
        with db.readonly(db_path) as c:
            rows = admin.overview(c, now, extractor_version(tax, EXTRACT_MODEL))
            return admin.page(
                rows,
                admin.spend(c, now[:7]),
                now,
                admin.costs(c, now),
                admin.mcp_use(c, now),
                admin.site_speed(c, now),
                admin.incubating_track_skew(c),
            )

    # /admin reads tables beyond `job` (model_run, extraction_log, caretaker_log, feed_run,
    # mcp_call), so guard it with file_fingerprint rather than data_version (HIR-1266).
    admin_cache = ResponseCache(
        admin_html,
        lambda: file_fingerprint(db_path),
        max_age=300,
        stale_ok=False,
    )

    @app.get("/admin", include_in_schema=False, response_class=HTMLResponse)
    async def get_admin():
        return HTMLResponse(
            await admin_cache.aget(now_iso()[:10]),
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )

    # The MCP calls section on its own page (HIR-762), behind the same password: the web
    # server asks for it on /admin and everything under it (deploy/Caddyfile).
    @app.get(admin.MCP_PAGE, include_in_schema=False, response_class=HTMLResponse)
    def get_admin_mcp(conn=Depends(conn_dep), days: int = 7):
        now = now_iso()
        log = mcp.usage_log
        return HTMLResponse(
            admin.mcp_page(
                admin.mcp_telemetry(
                    conn,
                    now,
                    days,
                    dropped=log.dropped if log is not None else 0,
                    failed=log.failed if log is not None else 0,
                    sentry_url=os.environ.get("SENTRY_ISSUES_URL", "").strip() or None,
                ),
                now,
            ),
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"},
        )

    # --- how an agent finds the MCP server (HIR-480, app/discovery.py) ----------------
    # Open without the password, like /mcp itself (deploy/Caddyfile, tests/test_discovery.py).
    # Built once on first request and cached as bytes (static for the lifetime of this process).

    card_bytes: bytes | None = None
    catalog_bytes = _json_bytes(discovery.catalog())
    llms_bytes: bytes | None = None

    async def get_server_card():
        nonlocal card_bytes
        if card_bytes is None:
            card_bytes = _json_bytes(await discovery.server_card(mcp))
        return Response(
            content=card_bytes, media_type=discovery.CARD_TYPE, headers=discovery.CARD_HEADERS
        )

    for card_path in discovery.CARD_PATHS:
        app.add_api_route(card_path, get_server_card, methods=["GET"], include_in_schema=False)

    @app.get(discovery.CATALOG_PATH, include_in_schema=False)
    async def get_ai_catalog():
        return Response(
            content=catalog_bytes,
            media_type=discovery.CATALOG_TYPE,
            headers=discovery.CARD_HEADERS,
        )

    @app.get(discovery.LLMS_PATH, include_in_schema=False)
    async def get_llms_txt():
        nonlocal llms_bytes
        if llms_bytes is None:
            llms_bytes = (await discovery.llms_txt(mcp)).encode("utf-8")
        return Response(
            content=llms_bytes,
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    # --- legal pages (HIR-476) -------------------------------------------------------
    # Plain HTML served by the server, not the app, so the page Google's sign-in review and
    # a crawler fetch is the text itself. German first, the English version below it.

    for name in LEGAL_PAGES:
        app.add_api_route(
            f"/{name}",
            _legal_page(name),
            methods=["GET"],
            include_in_schema=False,
            response_class=HTMLResponse,
        )

    # --- Sentry's webhook (HIR-764) ----------------------------------------------------
    # Open at the web server (deploy/Caddyfile); only a post signed with the integration's
    # secret is acted on. It starts the alert-verdict agent at once (app/sentry_hook.py).

    dispatcher = alert_dispatcher or sentry_hook.Dispatcher()
    if dispatcher.db_path is None:  # shared by the server's processes (HIR-849)
        dispatcher.db_path = db_path
    app.state.alert_dispatcher = dispatcher
    background: set[asyncio.Task] = set()
    app.state.alert_tasks = background  # the waits not yet over, for the tests

    @app.post(sentry_hook.PATH, include_in_schema=False)
    async def sentry_webhook(request: Request):
        body = await request.body()
        secret = os.environ.get("SENTRY_HOOK_SECRET", "").strip()
        if not sentry_hook.signature_ok(secret, body, request.headers.get("sentry-hook-signature")):
            raise HTTPException(401, "bad signature")
        resource = request.headers.get("sentry-hook-resource", "")
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            raise HTTPException(400, "not JSON") from None
        if (
            not isinstance(payload, dict)
            or resource != "issue"
            or payload.get("action") not in sentry_hook.ACTIONS
        ):
            return Response(status_code=204)
        issue = sentry_hook.describe(payload)
        if issue:
            # Queued after the answer (HIR-974): a locked database must not make Sentry
            # give up on the post. A failure is logged by the dispatcher.
            task = asyncio.create_task(dispatcher.accept(issue))
            background.add(task)
            task.add_done_callback(background.discard)
        return Response(status_code=204)

    # --- search & crawler discovery (HIR-1356, app/seo.py) ----------------------------
    # Registered before the SPA catch-all so /robots.txt and /sitemap.xml never answer
    # with index.html. A real file at WEB_DIST/robots.txt still wins if present.

    @app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
    def get_robots_txt():
        static_robots = WEB_DIST / "robots.txt"
        if WEB_DIST.exists() and static_robots.is_file():
            return FileResponse(static_robots, media_type="text/plain; charset=utf-8")
        return Response(
            content=seo.robots_txt(),
            media_type="text/plain; charset=utf-8",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    def _build_sitemap(_key) -> bytes:
        with db.readonly(db_path) as c:
            return seo.sitemap_xml(c, now_iso())

    sitemap_cache = ResponseCache(_build_sitemap, fingerprint, max_age=3600, stale_ok=False)

    @app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
    async def get_sitemap_xml():
        return Response(
            content=await sitemap_cache.aget("sitemap"),
            media_type="application/xml; charset=utf-8",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    # Optional IndexNow ownership verification file (HIR-1358); inert when unset.
    indexnow_key = indexnow.configured_key()
    if indexnow_key:

        @app.api_route(f"/{indexnow_key}.txt", methods=["GET", "HEAD"], include_in_schema=False)
        def get_indexnow_key():
            return Response(
                content=indexnow_key,
                media_type="text/plain; charset=utf-8",
                headers={"Cache-Control": "public, max-age=86400"},
            )

    # --- frontend -------------------------------------------------------------------

    def _cached_skills_for_seo(f: q.Filters):
        cf = _canonical_filters(f)
        if cf in KEPT_SKILLS:
            return json.loads(kept.get(cf))
        return None

    def _render_page(key) -> tuple[bytes, int]:
        index_str, _mtime_ns, route = key
        template = Path(index_str).read_text(encoding="utf-8")
        if "</head>" not in template:
            status = 404 if route.kind == "not_found" else 200
            return template.encode("utf-8"), status
        now = now_iso()
        with fill_slots, db.readonly(db_path) as c:
            job = None
            job_loaded = False
            stats_data = None
            if route.kind in ("job", "city_job") and route.job_id is not None:
                job = q.job_detail(c, route.job_id, now)
                job_loaded = True
            elif route.kind in ("home", "city", "market", "about"):
                stats_data = q.stats(c, now, skills_tracked=len(tax.skills))
            meta = seo.page_meta(
                c,
                route,
                now,
                tax,
                job=job,
                job_loaded=job_loaded,
                stats_data=stats_data,
            )
            body_html = seo_render.render_body(
                c,
                route,
                now,
                tax,
                job=job,
                job_loaded=job_loaded,
                cached_skills=_cached_skills_for_seo,
            )
            last_updated = (stats_data or {}).get("last_updated")
            date_modified = last_updated[:10] if last_updated and len(last_updated) >= 10 else None
            head_extra = seo_schema.head_jsonld(
                route,
                meta,
                job=job,
                date_modified=date_modified,
            )
        rendered = seo.inject_html(template, meta, head_extra=head_extra, body_html=body_html)
        return rendered.encode("utf-8"), meta.status_code

    page_cache = ResponseCache(
        _render_page,
        fingerprint,
        max_age=300,
        stale_ok=False,
        max_bytes=12 * 1024 * 1024,
    )

    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
        async def spa(path: str, request: Request):
            # Unknown /.well-known/* paths (not registered in discovery.OPEN_PATHS) must
            # return 404, not index.html (HIR-1281): MCP clients probe OAuth metadata paths
            # expecting 404 when the server does not use OAuth.
            norm = path.lstrip("/")
            if norm == ".well-known" or norm.startswith(".well-known/"):
                raise HTTPException(404, "no such route")
            raw_path = request.scope.get("raw_path", b"").decode("latin1")
            decoded_path = request.scope.get("path", "/" + path)
            index_path = WEB_DIST / "index.html"
            # Preserve existing 200 SPA fallback for traversal/null-byte/overlong probes
            # (HIR-931, HIR-971, HIR-983).
            if seo.is_unsafe_path(raw_path, decoded_path):
                return FileResponse(index_path, headers={"Cache-Control": "no-cache"})
            # Only serve files inside the built site; any other path gets the page.
            root = WEB_DIST.resolve()
            try:
                target = (root / path).resolve()
                is_site_file = bool(path) and target.is_relative_to(root) and target.is_file()
            except (ValueError, OSError):  # a null character, or a part too long (HIR-971)
                is_site_file = False
            if is_site_file:
                return FileResponse(target)
            route = seo.parse_route(decoded_path)
            # Collapse all unknown paths into one cache key so scanners cannot fill the cache.
            cache_route = (
                seo.ParsedRoute(kind="not_found", path="/") if route.kind == "not_found" else route
            )
            mtime_ns = index_path.stat().st_mtime_ns
            body, status_code = await page_cache.aget((str(index_path), mtime_ns, cache_route))
            return Response(
                content=body,
                status_code=status_code,
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-cache"},
            )

    return app


app = None  # created lazily by `python -m app serve` or uvicorn factory


def factory() -> FastAPI:
    # The live server only: tests build the app with create_app and never start Sentry.
    from app import error_reports

    error_reports.start()
    error_reports.install_hooks()  # errors outside a request, in threads too (HIR-750)
    return create_app()
