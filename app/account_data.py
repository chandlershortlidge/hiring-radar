"""What a signed-in person keeps on the server: their profile, saved and archived jobs, their last
search (HIR-793), the first sign-in's copy from the browser, "download my data" and "delete my account" (HIR-562).

Does: under /api/me, read and replace the profile, add and remove saved jobs and archived
jobs (HIR-740: the jobs a person cleared out of their list), read and replace the last search
(HIR-793: the city page and filters the site's main address brings back), say which archived jobs a job
list's filters would show (so the list can take them out of its count), bring the
browser's profile and saved jobs over on first sign-in (`POST /api/me/import`), hand back
everything stored about the person as one JSON file (`GET /api/me/export`), and delete the
account with every row that belongs to it (`DELETE /api/me`).

Does NOT: decide who is signed in (app/accounts.py does, from the session cookie), work out
how well a job fits (that stays in the browser, web/src/profile.js), or draw anything (the
site's buttons and Account page are HIR-563). Exists only when accounts are switched on,
like every route in app/accounts.py.

Invariants:
- Signed out, every route here answers 401. A route reads and writes only the signed-in
  person's rows: no route takes a user id, so another person's data cannot be asked for.
- Every request that changes something comes from the site's own pages (Origin), as in
  app/accounts.py.
- A stored profile is in the shape the browser keeps since HIR-668 (web/src/profile.js
  EMPTY): role, seniority (a list of levels), languages (free text), degree, degree_field
  (free text), production (yes/no), skills (ids on the skill list). Nothing else is stored,
  and a profile with an unknown field, value or skill is refused whole (422), never trimmed.
- A saved or archived job is an open or closed job that exists; a copy folded into another
  job is saved or archived as the job it was folded into (app/invariants.py
  "saved-retired-copy").
- A job is never both saved and archived for one person: archiving removes the save, and
  saving removes the archive. The first sign-in's import leaves an archived job archived,
  and brings the browser's archived jobs over too (HIR-788).
- A stored last search is the shape web/src/lastSearch.js keeps: the page's address, the query
  row's menus and the profile's menus they were set over, the job list's company-or-title
  search and sort, and the
  browser's time of the search. Anything else is refused whole (422), never trimmed. The
  browser decides which copy is newer; the server keeps whatever it was last sent.
- Deleting the account removes the user row; the database removes the rest (migration 039:
  cascades and a trigger), so no later table can be forgotten here.
"""

import json
from typing import Callable

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app import queries as q
from app.accounts import SESSION_COOKIE, Settings, session_user, site_check

# The profile drawer's roles (web/src/ProfileDrawer.jsx ROLES); "" is a profile with no role
# picked yet. Levels and degrees as web/src/profile.js and web/src/format.js store them ("" is
# "None / bootcamp").
ROLES = ("", "AI engineer", "ML engineer", "Data scientist", "LLM / applied scientist", "Other")
LEVELS = ("junior", "mid", "senior")
DEGREES = ("", "bachelor", "master", "phd")
FIELDS = ("role", "seniority", "languages", "degree", "degree_field", "production", "skills")

PROFILE_MAX_BYTES = 16_000  # a profile with every skill on the list is about 4 KB
LANGUAGES_MAX = 30
LANGUAGE_CHARS = 60
DEGREE_FIELD_CHARS = 200
SAVED_MAX = 2_000  # saved jobs per account
ARCHIVED_MAX = 5_000  # archived jobs per account
COPY_HOPS = 10  # a copy folded into a copy: at most this many steps to the kept job

# The last search (HIR-793): the query row's menus (web/src/visitFilters.js MENU_KEYS).
SEARCH_FIELDS = ("path", "menus", "from", "query", "sort", "at")
MENU_KEYS = ("seniorities", "german", "degree", "production", "window", "text")
SEARCH_MAX_BYTES = 4_000
PATH_CHARS = 300
MENU_CHARS = 500  # the posting-text search is the only long one
SORT_CHARS = 40

EXPORT_NAME = "hiring-radar-my-data.json"
NO_STORE = {"Cache-Control": "no-store"}


def check_profile(raw, skill_ids) -> dict:
    """The profile to store, in field order, or ValueError saying what is wrong with it.
    Nothing is coerced: "true" is not a yes, "3" is not a level."""
    if not isinstance(raw, dict):
        raise ValueError("profile must be an object")
    if len(json.dumps(raw)) > PROFILE_MAX_BYTES:
        raise ValueError("profile is too large")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise ValueError(f"unknown profile fields: {', '.join(unknown)}")
    missing = [f for f in FIELDS if f not in raw]
    if missing:
        raise ValueError(f"missing profile fields: {', '.join(missing)}")

    def strings(name: str) -> list[str]:
        xs = raw[name]
        if not isinstance(xs, list) or not all(isinstance(x, str) for x in xs):
            raise ValueError(f"{name} must be a list of strings")
        if len(set(xs)) != len(xs):
            raise ValueError(f"{name} lists a value twice")
        return xs

    if raw["role"] not in ROLES or not isinstance(raw["role"], str):
        raise ValueError("unknown role")
    seniority = strings("seniority")
    if not set(seniority) <= set(LEVELS):
        raise ValueError("unknown seniority level")
    languages = strings("languages")
    if len(languages) > LANGUAGES_MAX:
        raise ValueError("too many languages")
    if any(not x.strip() or len(x) > LANGUAGE_CHARS for x in languages):
        raise ValueError("a language is empty or too long")
    if not isinstance(raw["degree"], str) or raw["degree"] not in DEGREES:
        raise ValueError("unknown degree")
    if not isinstance(raw["degree_field"], str) or len(raw["degree_field"]) > DEGREE_FIELD_CHARS:
        raise ValueError("degree_field must be text of at most 200 characters")
    if not isinstance(raw["production"], bool):
        raise ValueError("production must be true or false")
    skills = strings("skills")
    unknown_skills = [s for s in skills if s not in skill_ids]
    if unknown_skills:
        raise ValueError(f"unknown skills: {', '.join(unknown_skills[:5])}")
    return {f: raw[f] for f in FIELDS}


def check_last_search(raw) -> dict:
    """The last search to store, in field order, or ValueError saying what is wrong with it.
    Only its shape is checked: the browser drops a city or a filter value it no longer
    offers when it reads the search back."""
    if not isinstance(raw, dict):
        raise ValueError("last search must be an object")
    if len(json.dumps(raw)) > SEARCH_MAX_BYTES:
        raise ValueError("last search is too large")
    if set(raw) != set(SEARCH_FIELDS):
        raise ValueError(f"last search must have exactly: {', '.join(SEARCH_FIELDS)}")
    path = raw["path"]
    if not isinstance(path, str) or not path.startswith("/") or len(path) > PATH_CHARS:
        raise ValueError("path must be a page address")
    for name in ("menus", "from"):
        menus = raw[name]
        if not isinstance(menus, dict) or not set(menus) <= set(MENU_KEYS):
            raise ValueError(f"{name} must hold only the query row's menus")
        for key, value in menus.items():
            if key == "seniorities":
                if not isinstance(value, list) or not all(
                    isinstance(x, str) and len(x) <= SORT_CHARS for x in value
                ):
                    raise ValueError(f"{name}.seniorities must be a list of levels")
            elif not isinstance(value, str) or len(value) > MENU_CHARS:
                raise ValueError(f"{name}.{key} must be text")
    if not isinstance(raw["query"], str) or len(raw["query"]) > MENU_CHARS:
        raise ValueError("query must be text")
    sort = raw["sort"]
    if sort is not None and (not isinstance(sort, str) or len(sort) > SORT_CHARS):
        raise ValueError("sort must be text or null")
    at = raw["at"]
    if isinstance(at, bool) or not isinstance(at, int) or at < 0:
        raise ValueError("at must be a time in milliseconds")
    return {f: raw[f] for f in SEARCH_FIELDS}


# --- the database -------------------------------------------------------------------------


def stored_profile(conn, user_id: int) -> tuple[dict | None, str | None]:
    row = conn.execute(
        "SELECT profile_json, updated_at FROM user_profile WHERE user_id = ?", (user_id,)
    ).fetchone()
    return (json.loads(row[0]), row[1]) if row else (None, None)


def store_profile(conn, user_id: int, profile: dict, now: str) -> None:
    conn.execute(
        "INSERT INTO user_profile (user_id, profile_json, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (user_id) DO UPDATE SET profile_json = excluded.profile_json,"
        " updated_at = excluded.updated_at",
        (user_id, json.dumps(profile), now),
    )


def stored_last_search(conn, user_id: int) -> tuple[dict | None, str | None]:
    row = conn.execute(
        "SELECT search_json, updated_at FROM user_last_search WHERE user_id = ?", (user_id,)
    ).fetchone()
    return (json.loads(row[0]), row[1]) if row else (None, None)


def store_last_search(conn, user_id: int, search: dict, now: str) -> None:
    conn.execute(
        "INSERT INTO user_last_search (user_id, search_json, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (user_id) DO UPDATE SET search_json = excluded.search_json,"
        " updated_at = excluded.updated_at",
        (user_id, json.dumps(search), now),
    )


def saved_ids(conn, user_id: int) -> list[int]:
    """Oldest save first, as the browser keeps them (newest save last)."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT job_id FROM user_saved_job WHERE user_id = ? ORDER BY saved_at, rowid",
            (user_id,),
        )
    ]


def kept_job(conn, job_id: int) -> int | None:
    """The job to save for this id: itself, or the job a copy was folded into. None when no
    such job exists."""
    for _ in range(COPY_HOPS):
        row = conn.execute("SELECT duplicate_of FROM job WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        if row[0] is None:
            return job_id
        job_id = row[0]
    return None


def _kept_jobs_bulk(conn, job_ids: list[int]) -> dict[int, int]:
    """Resolve many job ids to their kept (non-duplicate) job id in one query."""
    unique = list(dict.fromkeys(job_ids))
    if not unique:
        return {}
    rows = conn.execute(
        "WITH RECURSIVE hop(orig, cur, dup, depth) AS ("
        " SELECT j.id, j.id, j.duplicate_of, 1 FROM job j"
        " WHERE j.id IN (SELECT value FROM json_each(?))"
        " UNION ALL"
        " SELECT h.orig, j.id, j.duplicate_of, h.depth + 1 FROM hop h"
        " JOIN job j ON j.id = h.dup"
        " WHERE h.dup IS NOT NULL AND h.depth < ?"
        ") SELECT orig, cur FROM hop WHERE dup IS NULL",
        (json.dumps(unique), COPY_HOPS),
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def archived_ids(conn, user_id: int) -> list[int]:
    """Oldest archive first."""
    return [
        r[0]
        for r in conn.execute(
            "SELECT job_id FROM user_archived_job WHERE user_id = ? ORDER BY archived_at, rowid",
            (user_id,),
        )
    ]


def is_archived(conn, user_id: int, job_id: int) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM user_archived_job WHERE user_id = ? AND job_id = ?", (user_id, job_id)
        ).fetchone()
    )


def archive_job(conn, user_id: int, job_id: int, now: str) -> bool:
    """Archive one job and drop its save (already archived is fine). False when the account
    is at ARCHIVED_MAX; then nothing changes."""
    if not is_archived(conn, user_id, job_id):
        count = conn.execute(
            "SELECT count(*) FROM user_archived_job WHERE user_id = ?", (user_id,)
        ).fetchone()[0]
        if count >= ARCHIVED_MAX:
            return False
        conn.execute(
            "INSERT INTO user_archived_job (user_id, job_id, archived_at) VALUES (?, ?, ?)",
            (user_id, job_id, now),
        )
    conn.execute("DELETE FROM user_saved_job WHERE user_id = ? AND job_id = ?", (user_id, job_id))
    return True


def save_job(conn, user_id: int, job_id: int, now: str) -> bool:
    """Save one job (already saved is fine) and drop its archive. False when the account is
    at SAVED_MAX; then nothing changes."""
    if conn.execute(
        "SELECT 1 FROM user_saved_job WHERE user_id = ? AND job_id = ?", (user_id, job_id)
    ).fetchone():
        return True
    count = conn.execute(
        "SELECT count(*) FROM user_saved_job WHERE user_id = ?", (user_id,)
    ).fetchone()[0]
    if count >= SAVED_MAX:
        return False
    conn.execute(
        "INSERT INTO user_saved_job (user_id, job_id, saved_at) VALUES (?, ?, ?)",
        (user_id, job_id, now),
    )
    conn.execute(
        "DELETE FROM user_archived_job WHERE user_id = ? AND job_id = ?", (user_id, job_id)
    )
    return True


def export(conn, user_id: int, now: str) -> dict:
    """Everything stored about the account, in one object. Left out, and said so: the SHA-256
    of each session cookie and sign-in link, which describe a random code and not the person,
    and which are kept secret so a copy of this file signs no one in."""
    user = conn.execute(
        "SELECT email, created_at, last_seen_at FROM user WHERE id = ?", (user_id,)
    ).fetchone()
    rows = lambda sql: [dict(r) for r in conn.execute(sql, (user_id,))]  # noqa: E731
    profile, updated = stored_profile(conn, user_id)
    search, search_updated = stored_last_search(conn, user_id)
    return {
        "exported_at": now,
        "account": dict(user),
        "sign_in_methods": rows(
            "SELECT provider, provider_subject, created_at FROM user_identity"
            " WHERE user_id = ? ORDER BY created_at, provider"
        ),
        "sessions": rows(
            "SELECT created_at, expires_at FROM session WHERE user_id = ? ORDER BY created_at"
        ),
        "sign_in_links": [
            dict(r)
            for r in conn.execute(
                "SELECT created_at, expires_at, used_at FROM login_token WHERE email = ?"
                " ORDER BY created_at",
                (user["email"],),
            )
        ],
        "profile": profile,
        "profile_updated_at": updated,
        "saved_jobs": rows(
            "SELECT job_id, saved_at FROM user_saved_job WHERE user_id = ? ORDER BY saved_at, rowid"
        ),
        "archived_jobs": rows(
            "SELECT job_id, archived_at FROM user_archived_job WHERE user_id = ?"
            " ORDER BY archived_at, rowid"
        ),
        "last_search": search,
        "last_search_updated_at": search_updated,
        "left_out": (
            "The scrambled form of each session cookie and sign-in link. It is a random code, "
            "not information about you, and it is kept secret so that this file cannot be "
            "used to sign in."
        ),
    }


# --- the routes ---------------------------------------------------------------------------


def add_routes(
    r: FastAPI,
    settings: Settings,
    conn_dep,
    now: Callable[[], str],
    skill_ids,
    filters_dep=None,
) -> None:
    """Added to the app itself, after app/accounts.py's routes and before the /api catch-all.
    `filters_dep` reads the job list's filters from the query string (app/api.py), for the
    archived jobs a list would show; without it that one route is left out."""
    same_site = site_check(settings)
    secure = settings.site.startswith("https://")
    skill_ids = frozenset(skill_ids)

    def me(request: Request, conn=Depends(conn_dep)) -> int:
        """The signed-in account's id, or 401."""
        user = session_user(conn, request.cookies.get(SESSION_COOKIE), now())
        if user is None:
            raise HTTPException(401, "not signed in")
        return user["id"]

    def answer(body: dict) -> JSONResponse:
        return JSONResponse(body, headers=NO_STORE)

    def valid(raw) -> dict:
        try:
            return check_profile(raw, skill_ids)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @r.get("/api/me/bootstrap")
    def get_bootstrap(user_id: int = Depends(me), conn=Depends(conn_dep)):
        """Combined read of profile, saved/archived job ids, and last search in one request."""
        profile, updated = stored_profile(conn, user_id)
        search, search_updated = stored_last_search(conn, user_id)
        return answer(
            {
                "profile": profile,
                "updated_at": updated,
                "job_ids": saved_ids(conn, user_id),
                "archived": archived_ids(conn, user_id),
                "search": search,
                "search_updated_at": search_updated,
            }
        )

    @r.get("/api/me/profile")
    def get_profile(user_id: int = Depends(me), conn=Depends(conn_dep)):
        profile, updated = stored_profile(conn, user_id)
        return answer({"profile": profile, "updated_at": updated})

    @r.put("/api/me/profile", dependencies=[Depends(same_site)])
    def put_profile(raw=Body(...), user_id: int = Depends(me), conn=Depends(conn_dep)):
        profile = valid(raw)
        stamp = now()
        store_profile(conn, user_id, profile, stamp)
        conn.commit()
        return answer({"profile": profile, "updated_at": stamp})

    @r.delete("/api/me/profile", dependencies=[Depends(same_site)])
    def delete_profile(user_id: int = Depends(me), conn=Depends(conn_dep)):
        """Clearing the profile in the drawer clears the stored one too."""
        conn.execute("DELETE FROM user_profile WHERE user_id = ?", (user_id,))
        conn.commit()
        return answer({"profile": None, "updated_at": None})

    @r.get("/api/me/last-search")
    def get_last_search(user_id: int = Depends(me), conn=Depends(conn_dep)):
        search, updated = stored_last_search(conn, user_id)
        return answer({"search": search, "updated_at": updated})

    @r.put("/api/me/last-search", dependencies=[Depends(same_site)])
    def put_last_search(raw=Body(...), user_id: int = Depends(me), conn=Depends(conn_dep)):
        try:
            search = check_last_search(raw)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        stamp = now()
        store_last_search(conn, user_id, search, stamp)
        conn.commit()
        return answer({"search": search, "updated_at": stamp})

    @r.get("/api/me/saved")
    def get_saved(user_id: int = Depends(me), conn=Depends(conn_dep)):
        return answer({"job_ids": saved_ids(conn, user_id)})

    @r.put("/api/me/saved/{job_id}", dependencies=[Depends(same_site)])
    def put_saved(job_id: int, user_id: int = Depends(me), conn=Depends(conn_dep)):
        kept = kept_job(conn, job_id)
        if kept is None:
            raise HTTPException(404, "no such job")
        if not save_job(conn, user_id, kept, now()):
            raise HTTPException(409, f"at most {SAVED_MAX} saved jobs")
        conn.commit()
        return answer({"job_id": kept, "saved": True})

    @r.delete("/api/me/saved/{job_id}", dependencies=[Depends(same_site)])
    def delete_saved(job_id: int, user_id: int = Depends(me), conn=Depends(conn_dep)):
        ids = {job_id, kept_job(conn, job_id)} - {None}
        conn.execute(
            f"DELETE FROM user_saved_job WHERE user_id = ? AND job_id IN"
            f" ({','.join('?' * len(ids))})",
            (user_id, *ids),
        )
        conn.commit()
        return answer({"job_id": job_id, "saved": False})

    @r.get("/api/me/archived")
    def get_archived(user_id: int = Depends(me), conn=Depends(conn_dep)):
        return answer({"job_ids": archived_ids(conn, user_id)})

    if filters_dep is not None:

        @r.get("/api/me/archived/matching")
        def get_archived_matching(
            f: q.Filters = Depends(filters_dep),
            user_id: int = Depends(me),
            conn=Depends(conn_dep),
        ):
            """The archived jobs the job list would show under these filters: the list
            hides them and takes them off its count."""
            ids = q.matching_job_ids(conn, f, now(), archived_ids(conn, user_id))
            return answer({"job_ids": ids})

    @r.put("/api/me/archived/{job_id}", dependencies=[Depends(same_site)])
    def put_archived(job_id: int, user_id: int = Depends(me), conn=Depends(conn_dep)):
        kept = kept_job(conn, job_id)
        if kept is None:
            raise HTTPException(404, "no such job")
        if not archive_job(conn, user_id, kept, now()):
            raise HTTPException(409, f"at most {ARCHIVED_MAX} archived jobs")
        conn.commit()
        return answer({"job_id": kept, "archived": True})

    @r.delete("/api/me/archived/{job_id}", dependencies=[Depends(same_site)])
    def delete_archived(job_id: int, user_id: int = Depends(me), conn=Depends(conn_dep)):
        ids = {job_id, kept_job(conn, job_id)} - {None}
        conn.execute(
            f"DELETE FROM user_archived_job WHERE user_id = ? AND job_id IN"
            f" ({','.join('?' * len(ids))})",
            (user_id, *ids),
        )
        conn.commit()
        return answer({"job_id": job_id, "archived": False})

    @r.post("/api/me/import", dependencies=[Depends(same_site)])
    def post_import(
        profile=Body(None),
        saved: list[int] = Body(default_factory=list, max_length=SAVED_MAX),
        archived: list[int] = Body(default_factory=list, max_length=ARCHIVED_MAX),
        user_id: int = Depends(me),
        conn=Depends(conn_dep),
    ):
        """The browser's copy on first sign-in. The profile: the server's wins when there is
        one, otherwise the browser's is stored. Saved jobs: both lists together, oldest
        first; ids of jobs that no longer exist, or that the account has archived (the
        archive is the later choice), are skipped and listed back. Archived jobs (HIR-788:
        a signed-out visitor archives in the browser): both lists together, and an archive
        from the browser drops the account's save of that job; ids of jobs that no longer
        exist are dropped quietly."""
        browser = valid(profile) if profile is not None else None
        stamp = now()
        kept, updated = stored_profile(conn, user_id)
        source = "server" if kept is not None else None
        if kept is None and browser is not None:
            store_profile(conn, user_id, browser, stamp)
            kept, updated, source = browser, stamp, "browser"
        resolved = _kept_jobs_bulk(conn, [*saved, *archived])
        existing_saved = set(saved_ids(conn, user_id))
        existing_archived = set(archived_ids(conn, user_id))
        to_save: list[int] = []
        skipped, full = [], False
        for job_id in saved:
            target = resolved.get(job_id)
            if target is None or target in existing_archived:
                skipped.append(job_id)
            elif target in existing_saved:
                continue
            elif len(existing_saved) >= SAVED_MAX:
                full = True
                skipped.append(job_id)
            else:
                existing_saved.add(target)
                to_save.append(target)
        to_archive: list[int] = []
        to_unsave: set[int] = set()
        for job_id in archived:
            target = resolved.get(job_id)
            if target is None:
                continue
            if target in existing_archived:
                to_unsave.add(target)
            elif len(existing_archived) >= ARCHIVED_MAX:
                full = True
            else:
                existing_archived.add(target)
                to_archive.append(target)
                to_unsave.add(target)
        if to_save:
            conn.executemany(
                "INSERT OR IGNORE INTO user_saved_job (user_id, job_id, saved_at) VALUES (?, ?, ?)",
                [(user_id, jid, stamp) for jid in to_save],
            )
        if to_archive:
            conn.executemany(
                "INSERT OR IGNORE INTO user_archived_job (user_id, job_id, archived_at)"
                " VALUES (?, ?, ?)",
                [(user_id, jid, stamp) for jid in to_archive],
            )
        if to_unsave:
            conn.execute(
                "DELETE FROM user_saved_job WHERE user_id = ?"
                " AND job_id IN (SELECT value FROM json_each(?))",
                (user_id, json.dumps(sorted(to_unsave))),
            )
        conn.commit()
        return answer(
            {
                "profile": kept,
                "updated_at": updated,
                "profile_from": source,
                "job_ids": saved_ids(conn, user_id),
                "archived": archived_ids(conn, user_id),
                "skipped": skipped,
                "full": full,
            }
        )

    @r.get("/api/me/export")
    def get_export(user_id: int = Depends(me), conn=Depends(conn_dep)):
        return JSONResponse(
            export(conn, user_id, now()),
            headers=NO_STORE | {"Content-Disposition": f'attachment; filename="{EXPORT_NAME}"'},
        )

    @r.delete("/api/me", dependencies=[Depends(same_site)])
    def delete_me(user_id: int = Depends(me), conn=Depends(conn_dep)):
        """The account and everything in it, now. The database removes every row that belongs
        to the user (migration 039), sessions included, so every device is signed out."""
        conn.execute("DELETE FROM user WHERE id = ?", (user_id,))
        conn.commit()
        resp = answer({"deleted": True})
        resp.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
        return resp
