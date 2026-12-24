"""Every heavy read a click makes is kept per exact question until the database changes
(HIR-801): a repeat click is answered from memory, and the answer is always the one the
site would work out afresh."""

import asyncio
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app import api as api_module, db
from tests.test_api import TAX, api  # noqa: F401 — the fixture
from tests.test_queries import add, ts

READS = [
    ("/api/stats", {}),
    ("/api/skills", {"city": "Berlin"}),
    ("/api/skills", {"seniority": "mid", "requirement": "all"}),
    ("/api/skills/related", {"skill": "python"}),
    ("/api/skills/together", {"city": "Berlin"}),
    ("/api/skills/rising", {"city": "Berlin"}),
    ("/api/jobs", {"city": "Berlin"}),
    ("/api/jobs", {"city": ["Berlin", "San Francisco"], "sort": "newest", "limit": 5}),
    ("/api/jobs/counts", {"city": "Berlin"}),
    ("/api/jobs/places", {"city": ["Berlin", "Munich"]}),
]


@pytest.mark.parametrize("route,params", READS)
def test_a_repeat_click_is_answered_from_memory_with_the_same_bytes(
    api,  # noqa: F811
    monkeypatch,
    route,
    params,
):
    first = api.get(route, params=params)
    assert first.status_code == 200 and first.headers["content-type"] == "application/json"
    opened = []
    real = db.connect_readonly
    monkeypatch.setattr(db, "connect_readonly", lambda *a, **k: opened.append(1) or real(*a, **k))
    second = api.get(route, params=params)
    assert second.content == first.content
    assert opened == []  # the database was not read


def test_job_bytes_match_fastapi_with_flags_salary_and_unicode(api, tmp_path):  # noqa: F811
    c = db.connect(tmp_path / "t.db")
    job = add(c, "München ☀", "AI Engineer", "Berlin", "paste", ts(0), [])
    c.execute(
        "INSERT INTO job_facts (job_id, facts_version, model, read_at, salary_min,"
        " salary_max, salary_currency, salary_period) VALUES (?, 'f1', 'm', ?, 100, 150, 'USD', 'year')",
        (job, ts(0)),
    )
    c.commit()
    c.close()
    assert api.post(f"/api/jobs/{job}/flag", json={"view": {}}).status_code == 200
    kept = api.post("/api/jobs/by-ids", json={"job_ids": [job]})
    row = kept.json()["jobs"][0]
    assert row["flagged"] and row["salary"]["min"] == 100
    for r in (kept, api.get("/api/jobs?city=Berlin&city=Munich"), api.get("/api/jobs?offset=200")):
        assert r.status_code == 200 and r.headers["content-type"] == "application/json"
        assert r.content == JSONResponse(jsonable_encoder(r.json())).body


def test_a_write_reaches_the_next_answer(api):  # noqa: F811
    jobs = api.get("/api/jobs").json()["jobs"]
    job_id = jobs[0]["id"]
    assert not jobs[0]["flagged"]
    assert api.post(f"/api/jobs/{job_id}/flag", json={"view": {}}).status_code == 200
    after = {j["id"]: j for j in api.get("/api/jobs").json()["jobs"]}
    assert after[job_id]["flagged"]  # not the answer kept from before the flag


def test_cache_hits_can_finish_while_a_cold_read_waits_for_a_slot(
    api,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    attempted = threading.Event()
    slots = []

    class ObservedSemaphore(threading.BoundedSemaphore):
        def __init__(self, value):
            assert value == 2
            super().__init__(value)
            slots.append(self)

        def __enter__(self):
            attempted.set()
            return super().__enter__()

    monkeypatch.setattr(api_module, "BoundedSemaphore", ObservedSemaphore)
    client = TestClient(api_module.create_app(tmp_path / "t.db", TAX))
    cached = client.get("/api/stats")
    assert cached.status_code == 200
    assert len(slots) == 1
    slot = slots[0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        # Occupy both fill slots without relying on real query timings.
        with slot, slot:
            attempted.clear()
            miss = pool.submit(client.get, "/api/jobs?city=Berlin")
            assert attempted.wait(5)
            assert pool.submit(client.get, "/api/stats").result(timeout=5).content == cached.content
            assert not miss.done()
        assert miss.result(timeout=5).json()["total"] == 1


def test_a_new_job_reaches_the_counts_and_the_chart(api, tmp_path):  # noqa: F811
    before = api.get("/api/stats").json()["jobs"]
    skills_before = api.get("/api/skills", params={"city": "Berlin"}).json()["total"]
    c = db.connect(tmp_path / "t.db")
    add(c, "Delta", "ML Engineer", "Berlin", "arbeitnow", ts(0), [("python", "required")], "mid")
    c.close()
    assert api.get("/api/stats").json()["jobs"] == before + 1
    assert api.get("/api/skills", params={"city": "Berlin"}).json()["total"] == skills_before + 1


def test_the_memory_kept_has_a_cap():
    assert 0 < api_module.ANSWERS_MAX_BYTES <= 256 * 1024 * 1024


# --- the load test's own helpers (tools/loadtest.py) -------------------------------------

import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import loadtest  # noqa: E402


def test_the_load_test_only_swaps_in_real_cities_and_families():
    rng = random.Random(1)
    seen = set()
    for _ in range(200):
        p = loadtest.vary(
            "/api/skills?city=Berlin&family=ai-engineer&requirement=required",
            ["Remote (EU)", "New York"],
            ["research"],
            rng,
        )
        seen.add(p)
    assert seen <= {
        "/api/skills?city=Berlin&family=ai-engineer&requirement=required",
        "/api/skills?city=Remote+%28EU%29&family=research&requirement=required",
        "/api/skills?city=New+York&family=research&requirement=required",
    }
    assert len(seen) == 3


def test_the_load_test_ships_recorded_clicks():
    actions = loadtest.load_actions()
    assert len(actions) > 50 and all(p.startswith("/api/") for a in actions for p in a)


def test_a_busy_answer_is_retried_once_like_the_page_does(monkeypatch):
    monkeypatch.setattr(loadtest, "RETRY_WAIT_MAX_S", 0.0)
    answers = iter([503, 200, 503, 503])
    transport = httpx.MockTransport(
        lambda req: httpx.Response(next(answers), headers={"retry-after": "1"})
    )

    async def go():
        async with httpx.AsyncClient(transport=transport, base_url="http://x") as c:
            return await loadtest.fetch(c, "/a"), await loadtest.fetch(c, "/b")

    assert asyncio.run(go()) == ((200, True), (503, True))


def test_the_summary_leaves_out_the_warm_up_and_counts_errors():
    reqs = [(0.0, "/a", 5000, 200, False)] + [
        (20.0 + i, "/a", 100 + i, 200 if i else 503, i == 1) for i in range(20)
    ]
    clicks = [(0.0, 9000, True)] + [(20.0 + i, 100 + i, True) for i in range(20)]
    row = loadtest.summarize(5, 0.0, 60.0, reqs, clicks)
    assert row["requests"] == 20 and row["error_pct"] == 5.0 and row["busy_answers"] == 1
    assert row["click_max"] == 119 and row["click_p50"] == 110


# --- what drops the kept answers: job data, nothing else (migration 047) -----------------

import sqlite3  # noqa: E402

from app.response_cache import data_version  # noqa: E402

KEPT_READ_TABLES = {
    "job",
    "skill_mention",
    "job_place",
    "job_source",
    "job_facts",
    "job_pay_band",  # per-city and per-zone salary bands (HIR-1288, migration 063)
    "job_flag",
    "posting_check",
    "job_place_removed",  # a job a cleanup left with no place is hidden (HIR-653, migration 054)
}


def _triggered_tables(conn) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'data_version_%'"
        )
    }


def test_a_write_outside_the_job_data_keeps_the_answers(api, tmp_path, monkeypatch):  # noqa: F811
    first = api.get("/api/skills", params={"city": "Berlin"}).content
    c = db.connect(tmp_path / "t.db")
    c.execute(
        "INSERT INTO mcp_call (called_at, tool, ok, duration_ms, db_ms, client)"
        " VALUES ('2026-12-14T00:00:00Z', 'search_jobs', 1, 1, 1, 'claude')"
    )
    c.execute("INSERT INTO user (email, created_at, last_seen_at) VALUES ('a@b.c', 'x', 'x')")
    c.commit()
    c.close()
    opened = []
    real = db.connect_readonly
    monkeypatch.setattr(db, "connect_readonly", lambda *a, **k: opened.append(1) or real(*a, **k))
    assert api.get("/api/skills", params={"city": "Berlin"}).content == first
    assert opened == []


def test_the_count_moves_on_every_kind_of_write_to_each_job_data_table(tmp_path):
    path = tmp_path / "v.db"
    c = db.connect(path)
    db.migrate(c)
    assert _triggered_tables(c) == KEPT_READ_TABLES
    add(c, "Acme", "AI Engineer", "Berlin", "arbeitnow", ts(0), [("python", "required")], "mid")
    c.commit()
    job_id = c.execute("SELECT id FROM job").fetchone()[0]
    seen = [data_version(path)]
    for sql in [
        f"UPDATE job SET title = 'ML Engineer' WHERE id = {job_id}",
        f"UPDATE skill_mention SET requirement = 'nice_to_have' WHERE job_id = {job_id}",
        f"INSERT INTO job_place VALUES ({job_id}, 'Munich')",
        f"UPDATE job_source SET last_seen = 'z' WHERE job_id = {job_id}",
        f"INSERT INTO job_flag (job_id, created_at, view, job) VALUES ({job_id}, 'x', '{{}}', '{{}}')",
        f"DELETE FROM job_place WHERE job_id = {job_id} AND place = 'Munich'",
        f"INSERT INTO job_place_removed VALUES ({job_id}, 'Munich', 'x', 'r')",
        f"UPDATE job_place_removed SET reason = 's' WHERE job_id = {job_id}",
        f"DELETE FROM job WHERE id = {job_id}",
    ]:
        c.execute(sql)
        c.commit()
        seen.append(data_version(path))
    assert len(set(seen)) == len(seen)  # every write moved it
    assert all(v[0] == "v" for v in seen)  # read from the counter, not the file


def test_every_kept_read_reads_only_tables_that_move_the_count(api, tmp_path, monkeypatch):  # noqa: F811
    """A change that makes a kept answer read a new table must give that table the
    triggers too (a new migration), or the answer would outlive a change to it."""
    read: set[str] = set()

    def watch(action, table, *_):
        if action == sqlite3.SQLITE_READ and table:
            read.add(table)
        return sqlite3.SQLITE_OK

    real = db.connect_readonly

    def watched(*a, **k):
        conn = real(*a, **k)
        conn.set_authorizer(watch)
        return conn

    monkeypatch.setattr(db, "connect_readonly", watched)
    for route, params in READS:
        assert api.get(route, params={**params, "window": "all"}).status_code == 200
    assert {"job", "skill_mention", "job_place", "job_source"} <= read  # it did watch
    c = db.connect(tmp_path / "t.db")
    fts = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'job_fts%'")}
    others = read - KEPT_READ_TABLES - fts - {"sqlite_master", "json_each"}
    assert others == set(), (
        f"kept answers read {others}, which no data_version trigger (047, 048, 050) watches"
    )
    assert _triggered_tables(c) >= read - fts - {"sqlite_master", "json_each"}


def test_a_database_without_the_count_falls_back_to_the_file(tmp_path):
    path = tmp_path / "old.db"
    sqlite3.connect(path).execute("CREATE TABLE x (a)").connection.commit()
    assert data_version(path)[0] != "v"


# --- the daily link check moves the count only when a job opens or closes (HIR-880) ------

from app import posting_check  # noqa: E402


def test_a_link_check_that_changes_nothing_keeps_the_answers(api, tmp_path, monkeypatch):  # noqa: F811
    """Re-checking a live link, or a refused or unclear visit, keeps every kept answer:
    the daily check looks at about one job a second, and each write used to drop them all."""
    path = tmp_path / "t.db"
    c = db.connect(path)
    job_id = c.execute("SELECT id FROM job ORDER BY id LIMIT 1").fetchone()[0]
    posting_check.record(c, job_id, "https://x/1", "2026-12-15T09:00:00Z", "live", "200")
    c.commit()
    first = api.get("/api/skills", params={"city": "Berlin"}).content
    opened = []
    real = db.connect_readonly
    monkeypatch.setattr(db, "connect_readonly", lambda *a, **k: opened.append(1) or real(*a, **k))
    before = data_version(path)
    for outcome in ("live", "refused", "unclear", "live"):
        posting_check.record(c, job_id, "https://x/1", "2026-12-16T09:00:00Z", outcome, "")
        c.commit()
    assert data_version(path) == before
    assert api.get("/api/skills", params={"city": "Berlin"}).content == first
    assert opened == []
    c.close()


def test_a_link_found_dead_or_live_again_moves_the_count(tmp_path):
    path = tmp_path / "v.db"
    c = db.connect(path)
    db.migrate(c)
    add(c, "Acme", "AI Engineer", "Berlin", "arbeitnow", ts(0), [("python", "required")], "mid")
    c.commit()
    job_id = c.execute("SELECT id FROM job").fetchone()[0]

    def check(outcome, now):
        before = data_version(path)
        posting_check.record(c, job_id, "https://x/1", now, outcome, "")
        c.commit()
        return data_version(path) != before

    assert check("gone", "2026-12-15T09:00:00Z")  # first check finds it dead: closes it
    assert not check("refused", "2026-12-16T09:00:00Z")  # dead_at kept as it was
    assert check("ended", "2026-12-17T09:00:00Z")  # the date it was found dead moves
    assert check("live", "2026-12-18T09:00:00Z")  # live again: reopens it
    assert not check("live", "2026-12-19T09:00:00Z")
    c.execute(f"DELETE FROM posting_check WHERE job_id = {job_id}")
    c.commit()
    before = data_version(path)
    posting_check.record(c, job_id, "https://x/1", "2026-12-20T09:00:00Z", "live", "")
    c.commit()
    assert data_version(path) == before  # a first check that finds it live changes nothing
    posting_check.record(c, job_id, "https://x/1", "2026-12-21T09:00:00Z", "gone", "")
    c.commit()
    before = data_version(path)
    c.execute(f"DELETE FROM posting_check WHERE job_id = {job_id}")
    c.commit()
    assert data_version(path) != before  # forgetting a dead link reopens the job


def test_kept_answers_read_only_the_dead_date_from_the_link_check(api, monkeypatch):  # noqa: F811
    """The triggers on the link check (migration 050) fire only when dead_at changes. A kept
    answer that read another of its columns would outlive a change to that column."""
    read: set[str] = set()

    def watch(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and table == "posting_check":
            read.add(column)
        return sqlite3.SQLITE_OK

    real = db.connect_readonly

    def watched(*a, **k):
        conn = real(*a, **k)
        conn.set_authorizer(watch)
        return conn

    monkeypatch.setattr(db, "connect_readonly", watched)
    for route, params in READS:
        assert api.get(route, params={**params, "window": "all"}).status_code == 200
    assert read <= {"job_id", "dead_at"}
