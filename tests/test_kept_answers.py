"""Every heavy read a click makes is kept per exact question until the database changes
(HIR-801): a repeat click is answered from memory, and the answer is always the one the
site would work out afresh."""

import asyncio
import random

import httpx
import pytest

from app import api as api_module, db
from tests.test_api import api  # noqa: F401 — the fixture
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
]


@pytest.mark.parametrize("route,params", READS)
def test_a_repeat_click_is_answered_from_memory_with_the_same_bytes(
    api,
    monkeypatch,
    route,
    params,  # noqa: F811
):
    first = api.get(route, params=params)
    assert first.status_code == 200 and first.headers["content-type"] == "application/json"
    opened = []
    real = db.connect_readonly
    monkeypatch.setattr(db, "connect_readonly", lambda *a, **k: opened.append(1) or real(*a, **k))
    second = api.get(route, params=params)
    assert second.content == first.content
    assert opened == []  # the database was not read


def test_a_write_reaches_the_next_answer(api):  # noqa: F811
    jobs = api.get("/api/jobs").json()["jobs"]
    job_id = jobs[0]["id"]
    assert not jobs[0]["flagged"]
    assert api.post(f"/api/jobs/{job_id}/flag", json={"view": {}}).status_code == 200
    after = {j["id"]: j for j in api.get("/api/jobs").json()["jobs"]}
    assert after[job_id]["flagged"]  # not the answer kept from before the flag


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
