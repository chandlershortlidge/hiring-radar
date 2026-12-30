"""A signed-in person's profile, last search, saved and archived jobs on the server (HIR-562, app/account_data.py):
each route, signed out = 401, one account never reaching another's rows, the first-sign-in
import rules, the download holding exactly what is stored, and delete leaving no row."""

import json

import pytest

from app import account_data
from app.accounts import SESSION_COOKIE, Settings
from tests import test_accounts
from tests.test_accounts import SITE, sign_in_by_email
from tests.test_accounts_schema import job

env = test_accounts.env  # the signed-in test site, shared with the sign-in tests
ORIGIN = {"Origin": SITE}
PROFILE = {
    "role": "AI engineer",
    "seniority": ["mid", "senior"],
    "languages": ["English", "German"],
    "degree": "master",
    "degree_field": "Journalism",
    "production": True,
    "skills": ["python", "rag"],
}
EMPTY = {
    "role": "",
    "seniority": [],
    "languages": [],
    "degree": "",
    "degree_field": "",
    "production": False,
    "skills": [],
}
SEARCH = {
    "path": "/berlin/ai-engineer/market",
    "menus": {
        "seniorities": ["junior"],
        "german": "not_required",
        "degree": "any",
        "production": "any",
        "window": "open",
        "text": "openai",
    },
    "from": {
        "seniorities": [],
        "german": "not_required",
        "degree": "any",
        "production": "any",
        "window": "open",
        "text": "",
    },
    "query": "OpenAI",
    "sort": "company",
    "at": 1765650000000,
}


@pytest.fixture
def jobs(env):
    """Three stored jobs: their ids."""
    conn = env.conn()
    ids = [job(conn, n) for n in (1, 2, 3)]
    conn.commit()
    conn.close()
    return ids


def signed_in(env, email="ada@example.com"):
    c = env.client()
    assert sign_in_by_email(env, c, email).status_code == 303
    return c


def rows(env, sql, *args):
    conn = env.conn()
    try:
        return [tuple(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def account_rows(env):
    """Every row in a table that belongs to an account, by table."""
    out = {}
    for table in (
        "user",
        "user_identity",
        "session",
        "login_token",
        "user_profile",
        "user_saved_job",
        "user_archived_job",
        "user_last_search",
    ):
        out[table] = rows(env, f"SELECT * FROM {table}")
    return out


# --- signed out, and the switch ------------------------------------------------------------

ROUTES = [
    ("get", "/api/me/profile", None),
    ("put", "/api/me/profile", PROFILE),
    ("delete", "/api/me/profile", None),
    ("get", "/api/me/saved", None),
    ("put", "/api/me/saved/1", None),
    ("delete", "/api/me/saved/1", None),
    ("get", "/api/me/archived", None),
    ("get", "/api/me/archived/matching", None),
    ("put", "/api/me/archived/1", None),
    ("delete", "/api/me/archived/1", None),
    ("get", "/api/me/last-search", None),
    ("put", "/api/me/last-search", SEARCH),
    ("post", "/api/me/import", {"profile": PROFILE, "saved": [1]}),
    ("get", "/api/me/export", None),
    ("delete", "/api/me", None),
]


def call(c, method, path, body=None):
    kw = {"headers": ORIGIN}
    if body is not None:
        return c.request(method.upper(), path, json=body, **kw)
    return c.request(method.upper(), path, **kw)


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_signed_out_every_route_is_401(env, jobs, method, path, body):
    r = call(env.client(), method, path, body)
    assert r.status_code == 401
    assert rows(env, "SELECT count(*) FROM user_profile") == [(0,)]


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_a_stale_or_made_up_cookie_is_401(env, jobs, method, path, body):
    c = signed_in(env)
    env.clock.move(days=31)  # the session has expired
    assert call(c, method, path, body).status_code == 401
    other = env.client()
    other.cookies.set(SESSION_COOKIE, "not-a-session")
    assert call(other, method, path, body).status_code == 401


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_switched_off_every_route_is_unknown(env, method, path, body):
    assert call(env.client(Settings()), method, path, body).status_code == 404


@pytest.mark.parametrize("method,path,body", [r for r in ROUTES if r[0] != "get"])
def test_a_write_from_another_site_is_refused(env, jobs, method, path, body):
    c = signed_in(env)
    before = account_rows(env)
    r = c.request(method.upper(), path, json=body, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert account_rows(env) == before


# --- the profile ---------------------------------------------------------------------------


def test_the_profile_is_stored_and_read_back(env):
    c = signed_in(env)
    assert c.get("/api/me/profile").json() == {"profile": None, "updated_at": None}
    r = c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["profile"] == PROFILE
    assert r.headers["cache-control"] == "no-store"
    got = c.get("/api/me/profile").json()
    assert got == {"profile": PROFILE, "updated_at": env.clock()}
    env.clock.move(minutes=5)
    c.put("/api/me/profile", json=EMPTY, headers=ORIGIN)
    assert c.get("/api/me/profile").json() == {"profile": EMPTY, "updated_at": env.clock()}
    assert rows(env, "SELECT count(*) FROM user_profile") == [(1,)]


@pytest.mark.parametrize(
    "role",
    ["Forward deployed engineer", "Data engineer", "ML platform"],
)
def test_the_new_track_roles_save_and_read_back(env, role):
    from app.taxonomy import Taxonomy

    profile = PROFILE | {"role": role}
    assert account_data.check_profile(profile, Taxonomy.load().skills) == profile
    c = signed_in(env)
    r = c.put("/api/me/profile", json=profile, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["profile"] == profile
    assert c.get("/api/me/profile").json()["profile"] == profile


def test_clearing_the_profile_removes_it(env):
    c = signed_in(env)
    c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    assert c.delete("/api/me/profile", headers=ORIGIN).json()["profile"] is None
    assert c.get("/api/me/profile").json()["profile"] is None
    assert rows(env, "SELECT count(*) FROM user_profile") == [(0,)]


BAD = [
    ({"german": True}, "unknown profile fields"),
    ({"role": "Astronaut"}, "unknown role"),
    ({"role": None}, "unknown role"),
    ({"seniority": "mid"}, "list of strings"),
    ({"seniority": ["lead"]}, "unknown seniority"),
    ({"seniority": ["mid", "mid"]}, "twice"),
    ({"languages": [3]}, "list of strings"),
    ({"languages": ["x" * 61]}, "too long"),
    ({"languages": [" "]}, "empty"),
    ({"languages": [f"L{n}" for n in range(31)]}, "too many"),
    ({"degree": "bootcamp"}, "unknown degree"),
    ({"degree_field": "x" * 201}, "degree_field"),
    ({"degree_field": None}, "degree_field"),
    ({"production": "true"}, "true or false"),
    ({"production": 1}, "true or false"),
    ({"skills": ["python", "cobol"]}, "unknown skills: cobol"),
    ({"skills": ["python", "python"]}, "twice"),
]


@pytest.mark.parametrize("change,says", BAD)
def test_a_profile_with_an_unknown_value_is_refused_whole(env, change, says):
    c = signed_in(env)
    c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    r = c.put("/api/me/profile", json=PROFILE | change, headers=ORIGIN)
    assert r.status_code == 422 and says in r.json()["detail"]
    assert c.get("/api/me/profile").json()["profile"] == PROFILE  # untouched


def test_a_profile_missing_a_field_or_not_an_object_is_refused(env):
    c = signed_in(env)
    partial = {k: v for k, v in PROFILE.items() if k != "languages"}
    r = c.put("/api/me/profile", json=partial, headers=ORIGIN)
    assert r.status_code == 422 and "missing profile fields: languages" in r.json()["detail"]
    assert c.put("/api/me/profile", json=["AI engineer"], headers=ORIGIN).status_code == 422
    assert c.get("/api/me/profile").json()["profile"] is None


def test_a_profile_over_the_size_cap_is_refused(env):
    c = signed_in(env)
    huge = PROFILE | {"degree_field": "x" * (account_data.PROFILE_MAX_BYTES + 1)}
    r = c.put("/api/me/profile", json=huge, headers=ORIGIN)
    assert r.status_code == 422 and "too large" in r.json()["detail"]


def test_every_skill_on_the_list_fits_under_the_cap():
    """The cap refuses padding, never a real profile: one holding every skill id on today's
    list, with its longest names, still fits."""
    from app.taxonomy import Taxonomy

    tax = Taxonomy.load()
    full = PROFILE | {
        "skills": sorted(tax.skills),
        "degree_field": "x" * 200,
        "languages": ["y" * 60] * 1,
    }
    assert account_data.check_profile(full, tax.skills) == full


# --- saved jobs ----------------------------------------------------------------------------


def test_saving_and_unsaving_a_job(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)
    assert c.get("/api/me/saved").json() == {"job_ids": []}
    assert c.put(f"/api/me/saved/{a}", headers=ORIGIN).json() == {"job_id": a, "saved": True}
    env.clock.move(minutes=1)
    c.put(f"/api/me/saved/{b}", headers=ORIGIN)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)  # again: still one row, keeps its place
    assert c.get("/api/me/saved").json() == {"job_ids": [a, b]}
    assert c.delete(f"/api/me/saved/{a}", headers=ORIGIN).json() == {"job_id": a, "saved": False}
    assert c.get("/api/me/saved").json() == {"job_ids": [b]}
    assert c.delete(f"/api/me/saved/{a}", headers=ORIGIN).status_code == 200  # already gone


def test_saving_a_job_that_does_not_exist_is_404(env, jobs):
    c = signed_in(env)
    assert c.put("/api/me/saved/999999", headers=ORIGIN).status_code == 404
    assert c.put("/api/me/saved/abc", headers=ORIGIN).status_code == 422
    assert c.get("/api/me/saved").json() == {"job_ids": []}


@pytest.mark.parametrize("method", ["put", "delete"])
@pytest.mark.parametrize("kind", ["saved", "archived"])
def test_a_huge_job_number_on_saving_or_archiving_answers_not_found(env, jobs, method, kind):
    """HIR-983 (after HIR-907): a number past what the database holds is a 404, not a 500."""
    c = signed_in(env)
    url = f"/api/me/{kind}/99999999999999999999"
    assert getattr(c, method)(url, headers=ORIGIN).status_code == 404
    assert c.get(f"/api/me/{kind}").json() == {"job_ids": []}


def test_saving_a_folded_copy_saves_the_job_it_was_folded_into(env, jobs):
    from app.repair import merge_jobs

    kept, copy, _ = jobs
    conn = env.conn()
    merge_jobs(conn, kept, copy, retire=True)
    conn.commit()
    conn.close()
    c = signed_in(env)
    assert c.put(f"/api/me/saved/{copy}", headers=ORIGIN).json()["job_id"] == kept
    assert c.get("/api/me/saved").json() == {"job_ids": [kept]}
    c.delete(f"/api/me/saved/{copy}", headers=ORIGIN)  # unsaving the copy unsaves it too
    assert c.get("/api/me/saved").json() == {"job_ids": []}


def test_saved_jobs_stop_at_the_cap(env, jobs, monkeypatch):
    monkeypatch.setattr(account_data, "SAVED_MAX", 2)
    a, b, x = jobs
    c = signed_in(env)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/saved/{b}", headers=ORIGIN)
    assert c.put(f"/api/me/saved/{x}", headers=ORIGIN).status_code == 409
    assert c.put(f"/api/me/saved/{a}", headers=ORIGIN).status_code == 200  # already saved
    assert c.get("/api/me/saved").json() == {"job_ids": [a, b]}


# --- one account never reaches another's ---------------------------------------------------


def test_one_account_never_sees_or_changes_anothers_rows(env, jobs):
    a, b, _ = jobs
    ada = signed_in(env, "ada@example.com")
    ada.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    ada.put(f"/api/me/saved/{a}", headers=ORIGIN)
    ada.put(f"/api/me/archived/{b}", headers=ORIGIN)
    ada_rows = account_rows(env)

    bob = signed_in(env, "bob@example.com")
    assert bob.get("/api/me/profile").json()["profile"] is None
    assert bob.get("/api/me/saved").json() == {"job_ids": []}
    assert bob.get("/api/me/archived").json() == {"job_ids": []}
    assert bob.get("/api/me/archived/matching").json() == {"job_ids": []}
    export = bob.get("/api/me/export").json()
    assert "ada@example.com" not in json.dumps(export)
    bob.put("/api/me/profile", json=EMPTY, headers=ORIGIN)
    bob.delete(f"/api/me/saved/{a}", headers=ORIGIN)
    bob.delete("/api/me/profile", headers=ORIGIN)
    bob.put(f"/api/me/saved/{b}", headers=ORIGIN)
    bob.delete(f"/api/me/archived/{b}", headers=ORIGIN)
    bob.put(f"/api/me/archived/{a}", headers=ORIGIN)
    bob.delete("/api/me", headers=ORIGIN)

    # Ada's rows are exactly as they were: Bob's whole life left no mark on them.
    ada_uid = rows(env, "SELECT id FROM user WHERE email = 'ada@example.com'")[0][0]
    for table, before in ada_rows.items():
        now = account_rows(env)[table]
        if table == "login_token":
            now = [r for r in now if r[1] == "ada@example.com"]
            before = [r for r in before if r[1] == "ada@example.com"]
        elif table in ("user",):
            now = [r for r in now if r[0] == ada_uid]
        else:
            now = [r for r in now if (r[1] if table == "session" else r[0]) == ada_uid]
        assert now == before, table
    assert ada.get("/api/me/profile").json()["profile"] == PROFILE
    assert ada.get("/api/me/saved").json() == {"job_ids": [a]}
    assert ada.get("/api/me/archived").json() == {"job_ids": [b]}


# --- archived jobs (HIR-740) ---------------------------------------------------------------


def test_archiving_and_restoring_a_job(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)
    assert c.get("/api/me/archived").json() == {"job_ids": []}
    r = c.put(f"/api/me/archived/{a}", headers=ORIGIN)
    assert r.json() == {"job_id": a, "archived": True}
    assert r.headers["cache-control"] == "no-store"
    env.clock.move(minutes=1)
    c.put(f"/api/me/archived/{b}", headers=ORIGIN)
    c.put(f"/api/me/archived/{a}", headers=ORIGIN)  # again: still one row, keeps its place
    assert c.get("/api/me/archived").json() == {"job_ids": [a, b]}
    r = c.delete(f"/api/me/archived/{a}", headers=ORIGIN)
    assert r.json() == {"job_id": a, "archived": False}
    assert c.get("/api/me/archived").json() == {"job_ids": [b]}
    assert c.delete(f"/api/me/archived/{a}", headers=ORIGIN).status_code == 200  # already gone


def test_archiving_a_job_that_does_not_exist_is_404(env, jobs):
    c = signed_in(env)
    assert c.put("/api/me/archived/999999", headers=ORIGIN).status_code == 404
    assert c.put("/api/me/archived/abc", headers=ORIGIN).status_code == 422
    assert c.get("/api/me/archived").json() == {"job_ids": []}


def test_a_job_is_never_both_saved_and_archived(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/saved/{b}", headers=ORIGIN)
    c.put(f"/api/me/archived/{a}", headers=ORIGIN)  # archiving a saved job unsaves it
    assert c.get("/api/me/saved").json() == {"job_ids": [b]}
    assert c.get("/api/me/archived").json() == {"job_ids": [a]}
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)  # saving an archived job restores it
    assert c.get("/api/me/saved").json() == {"job_ids": [b, a]}
    assert c.get("/api/me/archived").json() == {"job_ids": []}
    both = rows(
        env,
        "SELECT count(*) FROM user_saved_job s JOIN user_archived_job x"
        " ON x.user_id = s.user_id AND x.job_id = s.job_id",
    )
    assert both == [(0,)]


def test_archiving_a_folded_copy_archives_the_job_it_was_folded_into(env, jobs):
    from app.repair import merge_jobs

    kept, copy, _ = jobs
    conn = env.conn()
    merge_jobs(conn, kept, copy, retire=True)
    conn.commit()
    conn.close()
    c = signed_in(env)
    assert c.put(f"/api/me/archived/{copy}", headers=ORIGIN).json()["job_id"] == kept
    assert c.get("/api/me/archived").json() == {"job_ids": [kept]}
    c.delete(f"/api/me/archived/{copy}", headers=ORIGIN)
    assert c.get("/api/me/archived").json() == {"job_ids": []}


def test_archived_jobs_stop_at_the_cap_and_keep_the_save(env, jobs, monkeypatch):
    monkeypatch.setattr(account_data, "ARCHIVED_MAX", 2)
    a, b, x = jobs
    c = signed_in(env)
    c.put(f"/api/me/saved/{x}", headers=ORIGIN)
    c.put(f"/api/me/archived/{a}", headers=ORIGIN)
    c.put(f"/api/me/archived/{b}", headers=ORIGIN)
    assert c.put(f"/api/me/archived/{x}", headers=ORIGIN).status_code == 409
    assert c.put(f"/api/me/archived/{a}", headers=ORIGIN).status_code == 200  # already in
    assert c.get("/api/me/archived").json() == {"job_ids": [a, b]}
    assert c.get("/api/me/saved").json() == {"job_ids": [x]}  # the refused one stays saved


def test_matching_names_the_archived_jobs_the_list_would_show(env, jobs):
    """The list hides these and takes them off its count, so they must be exactly the
    archived jobs inside the list's own job set for the same filters."""
    a, b, _ = jobs
    c = signed_in(env)
    listed = {j["id"] for j in c.get("/api/jobs?window=all&limit=200").json()["jobs"]}
    assert {a, b} <= listed
    c.put(f"/api/me/archived/{b}", headers=ORIGIN)
    c.put(f"/api/me/archived/{a}", headers=ORIGIN)
    assert c.get("/api/me/archived/matching?window=all").json() == {"job_ids": sorted([a, b])}
    # A filter that leaves a job out of the list leaves it out here too.
    assert c.get("/api/me/archived/matching?window=all&q=nosuchword").json() == {"job_ids": []}
    assert c.get("/api/me/archived/matching?window=all&city=Nowhere").json() == {"job_ids": []}
    assert c.get("/api/me/archived/matching?seniority=astronaut").status_code == 422
    # Archiving changes nothing in the list itself, for anyone.
    assert {j["id"] for j in c.get("/api/jobs?window=all&limit=200").json()["jobs"]} == listed


def test_import_leaves_an_archived_job_archived(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)
    c.put(f"/api/me/archived/{a}", headers=ORIGIN)
    body = c.post("/api/me/import", json={"saved": [a, b]}, headers=ORIGIN).json()
    assert body["job_ids"] == [b] and body["skipped"] == [a]
    assert body["archived"] == [a]  # so the browser learns the archive in the same answer
    assert c.get("/api/me/archived").json() == {"job_ids": [a]}


def test_import_brings_the_browsers_archived_jobs_over(env, jobs):
    """HIR-788: archived while signed out, kept at sign-in. An archive from the browser drops
    the account's save of that job, so a job is never both; a job that is gone is dropped."""
    a, b, x = jobs
    c = signed_in(env)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/archived/{x}", headers=ORIGIN)
    env.clock.move(minutes=1)
    body = c.post(
        "/api/me/import", json={"saved": [b], "archived": [a, 999999]}, headers=ORIGIN
    ).json()
    assert body["job_ids"] == [b]
    assert body["archived"] == [x, a]  # both lists, oldest archive first
    assert body["skipped"] == [] and body["full"] is False
    assert c.get("/api/me/archived").json() == {"job_ids": [x, a]}


def test_import_refuses_an_archived_list_longer_than_the_cap(env):
    c = signed_in(env)
    r = c.post(
        "/api/me/import",
        json={"archived": list(range(1, account_data.ARCHIVED_MAX + 2))},
        headers=ORIGIN,
    )
    assert r.status_code == 422


# --- the first sign-in's import ------------------------------------------------------------


def test_import_stores_the_browsers_profile_when_the_server_has_none(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)
    r = c.post("/api/me/import", json={"profile": PROFILE, "saved": [a, b]}, headers=ORIGIN)
    body = r.json()
    assert r.status_code == 200
    assert body["profile"] == PROFILE and body["profile_from"] == "browser"
    assert body["job_ids"] == [a, b] and body["skipped"] == [] and body["full"] is False
    assert c.get("/api/me/profile").json()["profile"] == PROFILE


def test_import_keeps_the_servers_profile_when_there_is_one(env, jobs):
    c = signed_in(env)
    c.put("/api/me/profile", json=EMPTY, headers=ORIGIN)
    env.clock.move(minutes=1)
    body = c.post("/api/me/import", json={"profile": PROFILE}, headers=ORIGIN).json()
    assert body["profile"] == EMPTY and body["profile_from"] == "server"
    assert c.get("/api/me/profile").json()["profile"] == EMPTY


def test_import_without_a_profile_stores_none(env):
    c = signed_in(env)
    body = c.post("/api/me/import", json={"profile": None, "saved": []}, headers=ORIGIN).json()
    assert body["profile"] is None and body["profile_from"] is None
    assert c.post("/api/me/import", json={}, headers=ORIGIN).json()["job_ids"] == []


def test_import_joins_the_saved_lists_and_skips_jobs_that_are_gone(env, jobs):
    a, b, x = jobs
    c = signed_in(env)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/saved/{b}", headers=ORIGIN)
    env.clock.move(minutes=1)
    body = c.post(
        "/api/me/import", json={"profile": None, "saved": [b, 999999, x]}, headers=ORIGIN
    ).json()
    assert body["job_ids"] == [a, b, x]  # both lists, each job once, oldest save first
    assert body["skipped"] == [999999]


def test_import_with_a_bad_profile_changes_nothing(env, jobs):
    a, _, _ = jobs
    c = signed_in(env)
    r = c.post(
        "/api/me/import",
        json={"profile": PROFILE | {"german": True}, "saved": [a]},
        headers=ORIGIN,
    )
    assert r.status_code == 422
    assert c.get("/api/me/saved").json() == {"job_ids": []}
    assert c.get("/api/me/profile").json()["profile"] is None


def test_import_stops_at_the_saved_cap(env, jobs, monkeypatch):
    a, b, x = jobs
    c = signed_in(env)
    monkeypatch.setattr(account_data, "SAVED_MAX", 2)  # after the routes: the list may be 3
    body = c.post("/api/me/import", json={"saved": [a, b, x]}, headers=ORIGIN).json()
    assert body["job_ids"] == [a, b] and body["skipped"] == [x] and body["full"] is True


def test_import_refuses_a_list_longer_than_the_cap(env):
    c = signed_in(env)
    r = c.post("/api/me/import", json={"saved": list(range(1, 2002))}, headers=ORIGIN)
    assert r.status_code == 422


# --- the last search (HIR-793) -------------------------------------------------------------


def test_the_last_search_is_stored_and_read_back(env):
    c = signed_in(env)
    assert c.get("/api/me/last-search").json() == {"search": None, "updated_at": None}
    r = c.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    assert r.status_code == 200 and r.json()["search"] == SEARCH
    got = c.get("/api/me/last-search")
    assert got.json()["search"] == SEARCH and got.json()["updated_at"]
    assert got.headers["cache-control"] == "no-store"


def test_a_later_last_search_replaces_the_earlier_one(env):
    c = signed_in(env)
    c.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    later = {**SEARCH, "path": "/munich", "at": SEARCH["at"] + 1}
    c.put("/api/me/last-search", json=later, headers=ORIGIN)
    assert c.get("/api/me/last-search").json()["search"] == later
    assert rows(env, "SELECT count(*) FROM user_last_search") == [(1,)]


def test_another_device_of_the_same_account_reads_the_last_search(env):
    desktop = signed_in(env)
    desktop.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    phone = signed_in(env)
    assert phone.get("/api/me/last-search").json()["search"] == SEARCH


def test_one_account_never_sees_anothers_last_search(env):
    ada = signed_in(env, "ada@example.com")
    ada.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    bob = signed_in(env, "bob@example.com")
    assert bob.get("/api/me/last-search").json()["search"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"path": "berlin"},  # not an address
        {"path": "/" + "x" * 400},
        {"menus": {**SEARCH["menus"], "salary": "high"}},  # not a menu
        {"menus": {**SEARCH["menus"], "seniorities": "junior"}},
        {"from": {**SEARCH["from"], "german": 3}},
        {"menus": {**SEARCH["menus"], "text": "x" * 600}},
        {"sort": 7},
        {"query": None},
        {"query": "x" * 600},
        {"at": "yesterday"},
        {"at": -1},
        {"at": True},
        {"extra": 1},
    ],
)
def test_a_last_search_of_the_wrong_shape_is_refused_whole(env, change):
    c = signed_in(env)
    c.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    r = c.put("/api/me/last-search", json={**SEARCH, **change}, headers=ORIGIN)
    assert r.status_code == 422
    assert c.get("/api/me/last-search").json()["search"] == SEARCH


def test_a_last_search_missing_a_field_or_not_an_object_is_refused(env):
    c = signed_in(env)
    no_sort = {k: v for k, v in SEARCH.items() if k != "sort"}
    for body in (no_sort, ["/berlin"], "x"):
        assert c.put("/api/me/last-search", json=body, headers=ORIGIN).status_code == 422
    assert rows(env, "SELECT count(*) FROM user_last_search") == [(0,)]


def test_a_last_search_with_no_sort_picked_is_stored(env):
    c = signed_in(env)
    r = c.put("/api/me/last-search", json={**SEARCH, "sort": None}, headers=ORIGIN)
    assert r.status_code == 200


def test_the_site_sends_exactly_the_menus_the_account_checks():
    """The site keeps the query row's menus under these keys (web/src/visitFilters.js
    MENU_KEYS); a key added there and not here would be refused (422)."""
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "web" / "src" / "visitFilters.js").read_text()
    keys = re.search(r"export const MENU_KEYS = \[([^\]]*)\]", src).group(1)
    assert tuple(re.findall(r'"([a-z_]+)"', keys)) == account_data.MENU_KEYS


# --- download my data ----------------------------------------------------------------------


def test_the_download_holds_exactly_what_is_stored(env, jobs):
    a, b, _ = jobs
    c = signed_in(env)  # an emailed link: one sign-in method, one link, one session
    c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/saved/{b}", headers=ORIGIN)
    c.put(f"/api/me/archived/{jobs[2]}", headers=ORIGIN)
    c.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    google = env.client()
    google_start = google.get("/api/auth/google")
    state = google_start.headers["location"].split("state=")[1].split("&")[0]
    google.get(f"/api/auth/google/callback?code=c&state={state}")  # a second way in, session

    r = c.get("/api/me/export")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="hiring-radar-my-data.json"'
    assert r.headers["cache-control"] == "no-store"
    got = r.json()

    uid, email, created, seen = rows(env, "SELECT * FROM user")[0]
    assert got["account"] == {"email": email, "created_at": created, "last_seen_at": seen}
    assert sorted(tuple(m.values()) for m in got["sign_in_methods"]) == sorted(
        (p, s, t) for _, p, s, t in rows(env, "SELECT * FROM user_identity WHERE user_id = ?", uid)
    )
    assert {m["provider"] for m in got["sign_in_methods"]} == {"email", "google"}
    assert sorted(tuple(s.values()) for s in got["sessions"]) == sorted(
        rows(env, "SELECT created_at, expires_at FROM session WHERE user_id = ?", uid)
    )
    assert len(got["sessions"]) == 2
    assert [tuple(x.values()) for x in got["sign_in_links"]] == rows(
        env, "SELECT created_at, expires_at, used_at FROM login_token WHERE email = ?", email
    )
    profile_json, updated = rows(env, "SELECT profile_json, updated_at FROM user_profile")[0]
    assert got["profile"] == json.loads(profile_json) and got["profile_updated_at"] == updated
    assert [tuple(s.values()) for s in got["saved_jobs"]] == rows(
        env, "SELECT job_id, saved_at FROM user_saved_job WHERE user_id = ? ORDER BY rowid", uid
    )
    assert [tuple(s.values()) for s in got["archived_jobs"]] == rows(
        env, "SELECT job_id, archived_at FROM user_archived_job WHERE user_id = ?", uid
    )
    assert len(got["archived_jobs"]) == 1
    search_json, search_updated = rows(env, "SELECT search_json, updated_at FROM user_last_search")[
        0
    ]
    assert got["last_search"] == json.loads(search_json) == SEARCH
    assert got["last_search_updated_at"] == search_updated
    # Nothing beyond those, and no session or link code in any form.
    assert set(got) == {
        "exported_at",
        "account",
        "sign_in_methods",
        "sessions",
        "sign_in_links",
        "profile",
        "profile_updated_at",
        "saved_jobs",
        "archived_jobs",
        "last_search",
        "last_search_updated_at",
        "left_out",
    }
    dump = json.dumps(got)
    for (secret,) in rows(env, "SELECT id FROM session") + rows(
        env, "SELECT token_hash FROM login_token"
    ):
        assert secret not in dump
    assert c.cookies[SESSION_COOKIE] not in dump


def test_the_download_of_a_new_account_is_nearly_empty(env):
    c = signed_in(env)
    got = c.get("/api/me/export").json()
    assert got["profile"] is None and got["saved_jobs"] == [] and got["archived_jobs"] == []
    assert got["last_search"] is None
    assert got["account"]["email"] == "ada@example.com"


# --- delete my account ---------------------------------------------------------------------


def test_deleting_the_account_leaves_no_row_behind(env, jobs):
    a, _, _ = jobs
    c = signed_in(env)
    c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    c.put(f"/api/me/saved/{a}", headers=ORIGIN)
    c.put(f"/api/me/archived/{jobs[1]}", headers=ORIGIN)
    c.put("/api/me/last-search", json=SEARCH, headers=ORIGIN)
    other_device = env.client()
    sign_in_by_email(env, other_device)  # a second session and a second link
    assert other_device.get("/api/me").status_code == 200

    r = c.delete("/api/me", headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"deleted": True}
    assert SESSION_COOKIE in r.headers["set-cookie"] and "Max-Age=0" in r.headers["set-cookie"]

    # Every table that can hold a row about a person is empty: found by column, so a table
    # added later with a user_id or an email is checked too.
    conn = env.conn()
    tables = [t for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    for t in tables:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}
        if t == "user" or cols & {"user_id", "email"}:
            assert conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0, t
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 3  # jobs untouched
    conn.close()

    # Every device is signed out at once.
    assert other_device.get("/api/me").status_code == 401
    assert c.get("/api/me/profile").status_code == 401


def test_deleting_one_account_leaves_the_other_whole(env, jobs):
    a, _, _ = jobs
    ada = signed_in(env, "ada@example.com")
    ada.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    ada.put(f"/api/me/saved/{a}", headers=ORIGIN)
    bob = signed_in(env, "bob@example.com")
    bob.put(f"/api/me/saved/{a}", headers=ORIGIN)
    bob.delete("/api/me", headers=ORIGIN)
    assert ada.get("/api/me/profile").json()["profile"] == PROFILE
    assert ada.get("/api/me/saved").json() == {"job_ids": [a]}
    assert rows(env, "SELECT email FROM user") == [("ada@example.com",)]


def test_signing_in_again_after_deleting_starts_a_new_empty_account(env, jobs):
    c = signed_in(env)
    c.put("/api/me/profile", json=PROFILE, headers=ORIGIN)
    c.delete("/api/me", headers=ORIGIN)
    again = signed_in(env)
    assert again.get("/api/me/profile").json()["profile"] is None


def test_the_site_sends_exactly_the_profile_fields_the_account_stores():
    """The site picks these fields out of the browser's profile before sending it (HIR-563,
    web/src/accountSync.js FIELDS): a field missing there is refused here (422), and one
    added here but not there never reaches the account."""
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "web/src/accountSync.js").read_text()
    m = re.search(r"export const FIELDS = \[([^\]]*)\]", src)
    assert m, "FIELDS is no longer a flat list in web/src/accountSync.js"
    assert tuple(re.findall(r'"([^"]+)"', m.group(1))) == account_data.FIELDS


def test_the_profile_drawer_keeps_free_text_to_the_accounts_limits():
    """HIR-1166: the drawer cuts the field of study and the languages to what the account takes
    (web/src/ProfileDrawer.jsx); a limit changed here and not there gets profiles refused (422)."""
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "web/src/ProfileDrawer.jsx").read_text()
    for name in ("LANGUAGES_MAX", "LANGUAGE_CHARS", "DEGREE_FIELD_CHARS"):
        m = re.search(rf"export const {name} = (\d+);", src)
        assert m, f"{name} is no longer a plain number in web/src/ProfileDrawer.jsx"
        assert int(m.group(1)) == getattr(account_data, name), name
