import threading
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, mcp_server, queries as q
from app.api import DRAWER_SKILLS, EVERY_CITY_SKILLS, create_app
from app.taxonomy import Taxonomy
from tests.test_queries import NOW, RELATED_JOBS, add, ts

TAX = Taxonomy(
    {
        "version": 3,
        "skills": [
            {"id": "python", "display": "Python"},
            {
                "id": "rag",
                "display": "RAG",
                "aliases": ["Retrieval Augmented Generation"],
                "parents": ["llms"],
            },
            {"id": "llms", "display": "LLMs"},
            {"id": "aws", "display": "AWS"},
            {"id": "docker", "display": "Docker"},
            {"id": "rust-lang", "display": "Rust"},
        ],
    }
)


@pytest.fixture
def api(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    add(
        c,
        "Acme",
        "AI Engineer",
        "Berlin",
        "arbeitnow",
        ts(1),
        [("python", "required"), ("rag", "required"), ("aws", "nice_to_have")],
        "mid",
    )
    add(
        c,
        "Gamma",
        "AI Engineer",
        "San Francisco",
        "greenhouse",
        ts(0),
        [("python", "required"), ("aws", "required")],
        "junior",
        proposed=["Rust"],
    )
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)
    app = create_app(path, TAX)
    return TestClient(app)


def test_stats_and_skills(api):
    client = api
    s = client.get("/api/stats").json()
    assert s["jobs"] == 2 and s["open"] == 2 and s["skills_tracked"] == 6
    r = client.get("/api/skills").json()
    assert r["total"] == 2 and r["skills"][0] == {
        "skill_id": "python",
        "count": 2,
        "by_city": {"Berlin": 1, "San Francisco": 1},
        "pct": 100.0,
        "display": "Python",
    }
    assert r["city_totals"] == {"Berlin": 1, "San Francisco": 1}
    r = client.get("/api/skills", params={"city": "Berlin", "requirement": "all"}).json()
    assert {s["skill_id"] for s in r["skills"]} == {"python", "rag", "aws"} and r["total"] == 1


def test_job_counts_for_the_filter_menus(api):
    """HIR-671: one request answers "N of M jobs" and the number beside each menu option."""
    r = api.get("/api/jobs/counts", params={"city": "Berlin", "seniority": ["junior", "unstated"]})
    assert r.status_code == 200
    body = r.json()
    assert (
        body["total"]
        == api.get(
            "/api/jobs", params={"city": "Berlin", "seniority": ["junior", "unstated"]}
        ).json()["total"]
    )
    assert body["all"] == api.get("/api/jobs", params={"city": "Berlin"}).json()["total"]
    assert set(body["options"]) == {"seniorities", "german", "degree", "production", "window"}
    assert set(body["options"]["seniorities"]) == {"intern", "junior", "mid", "senior", "unstated"}
    assert api.get("/api/jobs/counts", params={"seniority": "principal"}).status_code == 422


def test_the_city_pickers_numbers_match_the_list_in_each_place(api):
    """HIR-833: the picker's number beside a place is the list's count there, filters and all."""
    params = {"window": "all", "seniority": "mid"}
    body = api.get("/api/jobs/places", params={**params, "city": ["Berlin", "Munich"]}).json()
    berlin = api.get("/api/jobs", params={**params, "city": "Berlin"}).json()["total"]
    assert body["by_place"].get("Berlin", 0) == berlin
    both = api.get("/api/jobs", params={**params, "city": ["Berlin", "Munich"]}).json()["total"]
    assert body["total"] == both
    assert api.get("/api/jobs/places", params={"seniority": "principal"}).status_code == 422


def test_jobs_matching_names_the_given_jobs_the_list_holds(api):
    """HIR-788: a signed-out visitor's archived jobs live in the browser, so the list sends
    their ids to learn which of them its filters cover and takes those off its count."""
    ids = {
        j["company"]: j["id"] for j in api.get("/api/jobs", params={"window": "all"}).json()["jobs"]
    }
    acme, gamma = ids["Acme"], ids["Gamma"]
    ask = lambda params, job_ids: api.post(
        "/api/jobs/matching", params=params, json={"job_ids": job_ids}
    )
    assert ask({"window": "all"}, [gamma, acme, 999999]).json() == {
        "job_ids": sorted([acme, gamma])
    }
    # With a city filter the answer names them per city too (HIR-766: compare mode's
    # per-city numbers leave them out).
    assert ask({"window": "all", "city": "Berlin"}, [acme, gamma]).json() == {
        "job_ids": [acme],
        "by_city": {"Berlin": [acme]},
    }
    assert ask({"window": "all", "city": ["Berlin", "San Francisco"]}, [acme, gamma]).json() == {
        "job_ids": sorted([acme, gamma]),
        "by_city": {"Berlin": [acme], "San Francisco": [gamma]},
    }
    assert ask({"window": "all", "q": "nosuchword"}, [acme]).json() == {"job_ids": []}
    assert ask({"window": "all"}, []).json() == {"job_ids": []}
    assert ask({"seniority": "astronaut"}, [acme]).status_code == 422
    assert ask({}, list(range(1, 5_002))).status_code == 422  # one account's cap at most


def test_compare_returns_only_the_same_requirements_without_changing_list_cache(api, tmp_path):
    c = db.connect(tmp_path / "t.db")
    add(c, "Both", "AI Engineer", "Berlin; Munich", "lever", NOW, [])
    c.execute("UPDATE job SET extracted_version=NULL WHERE company='Both'")
    c.execute("UPDATE skill_mention SET alternative_group=1 WHERE requirement='required'")
    c.commit()
    c.close()
    for offset in range(3):
        params = {"city": "Berlin", "limit": 1, "offset": offset}
        full = api.get("/api/jobs", params=params).json()
        small = api.get("/api/jobs", params={**params, "requirements_only": True}).json()
        assert small == {
            **full,
            "jobs": [
                {k: j[k] for k in ("required_skills", "required_groups")} for j in full["jobs"]
            ],
        }
        assert full["total"] == 2
        assert api.get("/api/jobs", params=params).json() == full


def test_jobs_by_ids_gives_the_kept_jobs_in_the_lists_short_form(api):
    """HIR-869: the Saved and Archived views load every kept job in one request, each in
    the same form as a row of the main list, whatever the filters or the window."""
    listed = {
        j["company"]: j for j in api.get("/api/jobs", params={"window": "all"}).json()["jobs"]
    }
    acme, gamma = listed["Acme"]["id"], listed["Gamma"]["id"]
    ask = lambda job_ids: api.post("/api/jobs/by-ids", json={"job_ids": job_ids})
    got = ask([gamma, acme, 999999]).json()["jobs"]
    # A job that is gone is left out; the rest come back smallest id first.
    assert [j["id"] for j in got] == sorted([acme, gamma])
    assert {j["id"]: j for j in got} == {j["id"]: j for j in listed.values()}
    assert "description_text" not in got[0]  # the short form, not the whole posting
    assert ask([]).json() == {"jobs": []}
    assert ask(list(range(1, 5_002))).status_code == 422  # one account's cap at most


def test_filter_validation(api):
    client = api
    assert client.get("/api/skills", params={"window": "yesterday"}).status_code == 422
    assert client.get("/api/skills", params={"skill": "cobol"}).status_code == 422
    assert client.get("/api/jobs", params={"sort": "random"}).status_code == 422
    assert client.get("/api/jobs", params={"seniority": "principal"}).status_code == 422
    assert client.get("/api/jobs", params={"german": "fluent"}).status_code == 422
    assert client.get("/api/jobs", params={"production": "shipped"}).status_code == 422
    assert (
        client.get("/api/jobs", params={"production": "nice_to_have"}).status_code == 422
    )  # not one of the four keys
    assert client.get("/api/skills", params={"degree": "masters"}).status_code == 422
    assert (
        client.get("/api/skills", params={"degree": "open", "german": "not_required"}).status_code
        == 200
    )
    assert client.get("/api/skills", params={"production": "not_required"}).status_code == 200
    assert client.get("/api/jobs", params={"production": "required"}).status_code == 200
    # The largest page the route serves. "Best fit" ranks in the browser and so asks for
    # exactly this many rows in one request (web/src/JobList.jsx FIT_MAX) — raising that
    # constant past this bound silently empties the job list, so the bound is pinned here.
    assert client.get("/api/jobs", params={"limit": 200}).status_code == 200
    assert client.get("/api/jobs", params={"limit": 201}).status_code == 422


def test_jobs_and_detail(api):
    client = api
    r = client.get("/api/jobs", params={"skill": "rag"}).json()
    assert (
        r["total"] == 1 and r["jobs"][0]["company"] == "Acme" and r["jobs"][0]["status"] == "open"
    )
    d = client.get(f"/api/jobs/{r['jobs'][0]['id']}").json()
    assert d["skills"][0]["display"] == "Python" and d["sources"][0]["source"] == "arbeitnow"
    # the stored posting text is served on detail (the job page shows it), never on the list
    assert d["description_text"].startswith("Acme AI Engineer wants python, rag, aws")
    assert "description_text" not in r["jobs"][0]
    assert client.get("/api/jobs/999").status_code == 404


def test_jobs_text_search(api):
    """`text` searches the posting text, `q` the company and title; neither touches the other."""
    client = api
    r = client.get("/api/jobs", params={"text": "rag aws"}).json()
    assert r["total"] == 1 and r["jobs"][0]["company"] == "Acme"
    assert client.get("/api/jobs", params={"text": "kubernetes"}).json()["total"] == 0
    # No syntax error from FTS5's own operators, and nothing matches the literal word.
    assert client.get("/api/jobs", params={"text": 'OR "('}).json()["total"] == 0
    assert client.get("/api/jobs", params={"text": "  "}).json()["total"] == 2
    # Sent together they narrow together: no job is Gamma's and mentions Acme.
    assert client.get("/api/jobs", params={"q": "gamma", "text": "acme"}).json()["total"] == 0
    assert client.get("/api/jobs", params={"q": "acme", "text": "acme"}).json()["total"] == 1


def test_jobs_text_search_refuses_text_over_max_length(api):
    """HIR-1239: the website's job search enforces the same MAX_TEXT limit and wording as the
    AI assistant (HIR-1009), across /api/jobs and every other route sharing the text filter."""
    assert q.MAX_TEXT == mcp_server.MAX_TEXT == 1000
    at_limit = ("rag " * (q.MAX_TEXT // 4))[: q.MAX_TEXT]
    assert len(at_limit) == q.MAX_TEXT
    assert api.get("/api/jobs", params={"text": at_limit}).status_code == 200
    assert api.get("/api/jobs/counts", params={"text": at_limit}).status_code == 200

    over_limit = "a" * (q.MAX_TEXT + 1)
    expected = (
        f"text must be at most {q.MAX_TEXT} characters "
        f"(it has {len(over_limit)}): search for a few words"
    )
    for method, path, body in [
        ("GET", "/api/jobs", None),
        ("GET", "/api/jobs/counts", None),
        ("GET", "/api/jobs/places", None),
        ("POST", "/api/jobs/matching", {"job_ids": [1]}),
    ]:
        r = api.request(method, path, params={"text": over_limit}, json=body)
        assert r.status_code == 422, (method, path, r.status_code, r.text)
        assert r.json()["detail"] == expected


def test_taxonomy_revalidation_tracks_the_complete_response(api, tmp_path):
    first = api.get("/api/taxonomy")
    tag = first.headers["etag"]
    assert first.headers["cache-control"] == "no-cache"
    headers = {"If-None-Match": f'"old", {tag}'}
    same = api.get("/api/taxonomy", headers=headers)
    assert same.status_code == 304 and same.content == b"" and same.headers["etag"] == tag
    for field, value in [("display", "New"), ("parents", []), ("aliases", []), ("version", 4)]:
        body = first.json()
        target = body if field == "version" else next(s for s in body["skills"] if s["id"] == "rag")
        target[field] = value
        client = TestClient(create_app(tmp_path / "t.db", Taxonomy(body)))
        changed = client.get("/api/taxonomy", headers=headers)
        assert changed.status_code == 200 and changed.json() == body
        assert changed.headers["etag"] != tag


def test_taxonomy_endpoint(api):
    client = api
    t = client.get("/api/taxonomy").json()
    # aliases ride along: the chart's filter box matches on them (HIR-67A).
    assert (
        t["version"] == 3
        and {
            "id": "rag",
            "display": "RAG",
            "aliases": ["Retrieval Augmented Generation"],
            "parents": ["llms"],
        }
        in t["skills"]
    )
    assert {"id": "python", "display": "Python", "aliases": [], "parents": []} in t["skills"]


# --- several skills at once (HIR-75) -----------------------------------------------------

# The 15-job set from tests/test_queries.py, with a taxonomy of its own so the snapshot
# below answers for the code and not for taxonomy/skills.json.
WIDE_TAX = Taxonomy(
    {
        "version": 3,
        "skills": [
            {"id": "python", "display": "Python"},
            {"id": "docker", "display": "Docker"},
            {"id": "pytorch", "display": "PyTorch"},
            {"id": "aws", "display": "AWS"},
            {"id": "rag", "display": "RAG"},
            {"id": "kubernetes", "display": "Kubernetes"},
        ],
    }
)


@pytest.fixture
def wide_api(tmp_path, monkeypatch):
    path = tmp_path / "wide.db"
    c = db.connect(path)
    db.migrate(c)
    for company, city, skills in RELATED_JOBS:
        add(c, company, "AI Engineer", city, "arbeitnow", ts(1), [(s, "required") for s in skills])
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)
    return TestClient(create_app(path, WIDE_TAX))


def test_repeated_skill_params_are_anded(wide_api):
    companies = lambda **p: {
        j["company"]
        for j in wide_api.get("/api/jobs", params={"window": "all", "limit": 50, **p}).json()[
            "jobs"
        ]
    }
    assert companies(skill="python") == {f"Co{n:02d}" for n in range(1, 7)}
    assert companies(skill=["python", "docker"]) == {f"Co{n:02d}" for n in range(1, 6)}
    assert companies(skill=["python", "docker", "kubernetes"]) == {
        f"Co{n:02d}" for n in range(1, 5)
    }
    assert companies(skill=["docker", "rag"]) == {"Co01", "Co02", "Co05"}
    # A skill sent twice is the same query as once: the dedup keeps the clause list clean.
    assert companies(skill=["python", "python"]) == companies(skill="python")


def test_skills_together_names_its_pool_and_reads_the_filters(wide_api):
    """The profile drawer's suggestions (HIR-672): the pool carries display names, the pairs
    follow the city filter, and a bad filter value is refused like on every other route."""
    r = wide_api.get("/api/skills/together", params={"window": "all"}).json()
    assert r["total"] == len(RELATED_JOBS)
    assert r["skills"][0] == {"skill_id": "rag", "display": "RAG", "count": 13, "pct": 86.7}
    assert r["together"]["rag"]["aws"] == 7
    sf = wide_api.get(
        "/api/skills/together", params={"window": "all", "city": "San Francisco"}
    ).json()
    assert [s["skill_id"] for s in sf["skills"]] == ["rag"] and sf["together"] == {"rag": {}}
    assert wide_api.get("/api/skills/together", params={"window": "yesterday"}).status_code == 422


def test_skill_tree_carries_both_shares_and_display_names(wide_api):
    r = wide_api.get("/api/skills/tree", params={"window": "all"}).json()
    assert r["total"] == len(RELATED_JOBS) and r["size"] > 0
    by = {n["skill_id"]: n for n in r["nodes"]}
    assert by["rag"]["display"] == "RAG"  # the id resolved through the taxonomy
    assert (by["rag"]["mentioned"], by["rag"]["mentioned_pct"]) == (13, 86.7)
    assert by["rag"]["required_pct"] == 86.7  # every mention in the fixture is required
    assert {e["child"] for e in r["edges"]} == set(by)  # one edge per node, parent or spoke


def test_skill_tree_rejects_a_bad_filter_like_every_other_read(wide_api):
    assert wide_api.get("/api/skills/tree", params={"window": "yesterday"}).status_code == 422
    assert wide_api.get("/api/skills/tree", params={"seniority": "staff"}).status_code == 422


def test_related_skills_over_a_skill_set(wide_api):
    r = wide_api.get(
        "/api/skills/related", params={"window": "all", "skill": ["python", "docker"]}
    ).json()
    assert (r["selected_count"], r["total"]) == (5, 15)
    assert "python" not in {s["skill_id"] for s in r["skills"]}
    assert "docker" not in {s["skill_id"] for s in r["skills"]}
    # Five jobs require both; pytorch is in four of them, under MIN_CO_JOBS, so the list is
    # pruned to nothing. selected_count is what tells the panel to say that rather than
    # "no jobs require these".
    assert r["skills"] == [] and r["selected_count"] > 0


def test_skill_validation_over_a_list(api):
    client = api
    assert client.get("/api/jobs", params={"skill": ["python", "rag"]}).status_code == 200
    r = client.get("/api/jobs", params={"skill": ["python", "cobol"]})
    assert r.status_code == 422 and r.json()["detail"] == "unknown skill 'cobol'"
    assert client.get("/api/skills/related", params={"skill": ["rag", "cobol"]}).status_code == 422
    # The related panel still needs at least one skill.
    r = client.get("/api/skills/related", params={"window": "all"})
    assert r.status_code == 422 and r.json()["detail"] == "skill is required"


# Captured by replaying these URLs against the tree as it stood just before HIR-75 (that is,
# with HIR-69's production field already on the job rows): with one `skill=` the responses
# must be identical, field for field, to what the single-skill `Filters.skill_id` produced.
# Regenerate it the same way — against the last commit before the change under test — rather
# than from the current code, or it stops being a before/after. A later migration that puts a
# new field on every job row is the one allowed edit: HIR-186 added `family` to the stored
# rows (derived from each row's title), leaving every other field as captured; HIR-251 added
# `required_groups` (always [] here: no fixture job has alternatives) the same way, and HIR-289
# added `places` (here always the job's one city), and HIR-226 added `flagged` (always false: no
# fixture job carries a flag), and HIR-484 added `read` (always true: every fixture job was read),
# and HIR-557 added `salary` (always null: no fixture job has had its facts read), and
# HIR-487 added `nice_groups` (always [], as `required_groups`), and HIR-604 added
# `work_mode` (always null: no fixture job has had its facts read), and HIR-694 added
# `summary` (always null, for the same reason), and HIR-843 added `apply_url` (always null:
# no fixture job's sighting has a link).
SNAPSHOT = json.loads(
    (Path(__file__).parent / "fixtures" / "single_skill_api_snapshot.json").read_text()
)


def test_single_skill_responses_are_unchanged(api, wide_api):
    clients = {"small": api, "wide": wide_api}
    assert len(SNAPSHOT) == 9
    for key, case in SNAPSHOT.items():
        dataset, _ = key.split(":", 1)
        r = clients[dataset].get(case["url"])
        assert r.status_code == case["status"], key
        assert r.json() == case["body"], key


def test_family_filter_and_per_family_counts(api):
    """Both fixture jobs are AI Engineer, so the family filter either keeps or drops them."""
    client = api
    assert client.get("/api/stats").json()["open_by_family"] == {"ai-engineer": 2}
    # The related panel needs a skill of its own; the other three take the filter alone.
    extra = {"/api/skills/related": {"skill": "python"}}
    for path in ("/api/skills", "/api/skills/related", "/api/skills/tree", "/api/jobs"):
        base = extra.get(path, {})
        assert client.get(path, params={**base, "family": "ai-engineer"}).status_code == 200
        assert client.get(path, params={**base, "family": "bogus"}).status_code == 422
    assert client.get("/api/skills", params={"family": "ai-engineer"}).json()["total"] == 2
    assert client.get("/api/skills", params={"family": "data-scientist"}).json()["total"] == 0
    jobs = client.get("/api/jobs", params={"family": "ai-engineer"}).json()
    assert jobs["total"] == 2 and {j["family"] for j in jobs["jobs"]} == {"ai-engineer"}
    assert client.get("/api/jobs", params={"family": "data-scientist"}).json()["total"] == 0
    # Repeated params are an OR, the same shape as seniority.
    assert (
        client.get("/api/jobs", params=[("family", "ai-engineer"), ("family", "research")]).json()[
            "total"
        ]
        == 2
    )


# --- adding a job and settling a proposed skill are not on the site (HIR-346) -----------------


@pytest.mark.parametrize(
    "path", ["/api/add/url", "/api/add/text", "/api/add/screenshot", "/api/proposed/resolve"]
)
def test_the_removed_write_routes_answer_404(api, path):
    assert (
        api.post(path, json={"url": "https://x", "ids": [1], "status": "rejected"}).status_code
        == 404
    )


def test_the_removed_proposed_get_route_answers_404(api):
    assert api.get("/api/proposed").status_code == 404


def test_the_removed_write_routes_answer_404_when_the_built_site_is_served(tmp_path, monkeypatch):
    """The live site serves the built pages from a catch-all GET route, which would answer a
    POST to any unknown path with 405 and a GET with the home page; under /api it is 404."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>home</html>")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    client = TestClient(create_app(tmp_path / "t.db", TAX))
    for path in ("/api/add/url", "/api/add/text", "/api/add/screenshot", "/api/proposed/resolve"):
        assert client.post(path, json={}).status_code == 404
    assert client.get("/api/proposed").status_code == 404
    assert client.get("/api/nothing-here").status_code == 404
    assert client.get("/api/stats").status_code == 200  # the real routes are untouched
    assert client.get("/berlin").text == "<html>home</html>"  # and so are the pages


def test_the_page_route_serves_only_files_inside_the_built_site(tmp_path, monkeypatch):
    """HIR-931: the catch-all page route must never hand out a file outside the built site."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>home</html>")
    (dist / "robots.txt").write_text("robots")
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    app = create_app(tmp_path / "t.db", TAX)
    assert TestClient(app).get("/robots.txt").text == "robots"  # real site files still load
    # HIR-983: sent through the test client, `//x` and `/../x` are tidied before they reach
    # the app, so the old unsafe code passed with them. A real server passes the address on
    # as sent (percent codes decoded), so each one goes in raw, exactly as the app gets it.
    for raw in (
        "//etc/passwd",  # the address in the original report
        f"/{secret}",  # `//` and then any file's path
        "/" + str(secret).replace("/", "%2F"),
        "/../secret.txt",
        "/..%2Fsecret.txt",
        "/%2E%2E/secret.txt",
    ):
        status, body = _raw_get(app, raw)
        assert status == 200 and body == "<html>home</html>", raw


def _raw_get(app, raw_path: str) -> tuple[int, str]:
    """GET `raw_path` straight into the app, as uvicorn would hand it over: `path` is the
    address with percent codes decoded and nothing else changed (no `..` or `//` tidied)."""
    import asyncio
    from urllib.parse import unquote

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": unquote(raw_path),
        "raw_path": raw_path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 1),
        "server": ("testserver", 80),
    }
    sent: list[dict] = []
    asked: list[bool] = []

    async def receive():
        if not asked:  # the empty request body, once
            asked.append(True)
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.sleep(3600)  # then no disconnect: the app stops listening when done
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body.decode(errors="replace")


@pytest.mark.parametrize("path", ["/a%00b", "/" + "a" * 300, "/assets/x/" + "a" * 300 + "/y"])
def test_the_page_route_answers_odd_addresses_with_the_page_not_an_error(
    tmp_path, monkeypatch, path
):
    """HIR-971: a null character or a part longer than the file system allows made the
    page route's file check raise, and the server answered 500. Scanners send these."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>home</html>")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    client = TestClient(create_app(tmp_path / "t.db", TAX), raise_server_exceptions=False)
    response = client.get(path)
    if path.startswith("/assets/"):  # the asset folder has its own handler: a 404, not a 500
        assert response.status_code == 404
    else:
        assert response.status_code == 200
        assert response.text == "<html>home</html>"


def test_stats_no_longer_carries_the_proposed_count(api):
    assert "proposed_pending" not in api.get("/api/stats").json()


# HIR-705: the profile drawer asks for the whole market's skill counts on every visit. Worked
# out afresh that took 7 to 20 s live, past the robot visitor's 15 s wait, and a deploy was
# rolled back. The answer is worked out at startup and the drawer's request reads it.
DRAWER_SKILLS_URL = "/api/skills?requirement=all&window=all"  # web/src/ProfileDrawer.jsx


def test_the_drawers_skill_counts_are_worked_out_at_startup_not_per_visit(api, monkeypatch):
    import app.queries as queries

    real, calls = queries.skill_frequency, []

    def counted(conn, f, now, **kwargs):
        calls.append(f)
        return real(conn, f, now, **kwargs)

    monkeypatch.setattr(queries, "skill_frequency", counted)
    with api as client:  # startup runs, as it does on a deploy
        for _ in range(50):
            if DRAWER_SKILLS in calls:
                break
            threading.Event().wait(0.05)
        first = client.get(DRAWER_SKILLS_URL).json()
        for _ in range(3):
            assert client.get(DRAWER_SKILLS_URL).json() == first
    assert calls.count(DRAWER_SKILLS) == 1, "the drawer's counts were worked out again on a visit"
    assert first["total"] == 2 and {s["skill_id"] for s in first["skills"]} == {
        "python",
        "rag",
        "aws",
    }
    assert {s["skill_id"]: s["display"] for s in first["skills"]}["python"] == "Python"


def test_the_drawers_counts_follow_a_new_job_without_a_visitor_waiting(api, tmp_path):
    with api as client:
        assert client.get(DRAWER_SKILLS_URL).json()["total"] == 2
        c = db.connect(tmp_path / "t.db")
        add(
            c, "Delta", "AI Engineer", "Berlin", "arbeitnow", ts(0), [("docker", "required")], "mid"
        )
        c.close()
        totals = []
        for _ in range(100):  # the stored answer first, the new one once the background is done
            totals.append(client.get(DRAWER_SKILLS_URL).json()["total"])
            if totals[-1] == 3:
                break
            threading.Event().wait(0.05)
        assert totals[0] == 2 and totals[-1] == 3


def test_other_skill_requests_are_worked_out_fresh(api, tmp_path):
    with api as client:
        assert client.get("/api/skills?requirement=all&window=all&city=Berlin").json()["total"] == 1
        c = db.connect(tmp_path / "t.db")
        add(
            c, "Delta", "AI Engineer", "Berlin", "arbeitnow", ts(0), [("docker", "required")], "mid"
        )
        c.close()
        assert client.get("/api/skills?requirement=all&window=all&city=Berlin").json()["total"] == 2


# HIR-707: the home page and the Compare cities chart ask for every city's skill counts in
# one request (compare mode keeps the cities empty, HIR-196). Worked out afresh that took
# about 14 s live and the robot visitor's compare check, which waits 15, flaked on a phone.
# At the default filters, for all roles and for each job family, it is worked out at startup.
COMPARE_SKILLS_URLS = [  # web/src/api.js filterParams, as compare mode sends it
    "/api/skills?requirement=required&window=open&german=any&production=any&degree=any",
    "/api/skills?family=ai-engineer&requirement=required&window=open&german=any"
    "&production=any&degree=any",
]


def test_the_compare_charts_skill_counts_are_worked_out_at_startup_not_per_visit(api, monkeypatch):
    import app.queries as queries

    real, calls = queries.skill_frequency, []

    def counted(conn, f, now, **kwargs):
        calls.append(f)
        return real(conn, f, now, **kwargs)

    monkeypatch.setattr(queries, "skill_frequency", counted)
    with api as client:  # startup runs, as it does on a deploy
        for _ in range(100):
            if set(EVERY_CITY_SKILLS) <= set(calls):
                break
            threading.Event().wait(0.05)
        answers = [client.get(url).json() for url in COMPARE_SKILLS_URLS]
        for _ in range(3):
            assert [client.get(url).json() for url in COMPARE_SKILLS_URLS] == answers
    for f in EVERY_CITY_SKILLS:
        assert calls.count(f) == 1, (
            f"the every-city counts for {f.families} were worked out on a visit"
        )
    every, ai = answers
    assert every["total"] == 2 and every["city_totals"] == {"Berlin": 1, "San Francisco": 1}
    assert {s["skill_id"]: s["by_city"] for s in every["skills"]}["python"] == {
        "Berlin": 1,
        "San Francisco": 1,
    }
    assert ai["total"] == 2


def test_the_compare_chart_with_a_picked_level_is_worked_out_fresh(api, tmp_path):
    url = COMPARE_SKILLS_URLS[0] + "&seniority=mid"
    with api as client:
        assert client.get(url).json()["total"] == 1
        c = db.connect(tmp_path / "t.db")
        add(
            c, "Delta", "AI Engineer", "Berlin", "arbeitnow", ts(0), [("docker", "required")], "mid"
        )
        c.close()
        assert client.get(url).json()["total"] == 2


def test_a_request_never_applies_a_migration(api, monkeypatch):
    """HIR-757: on a deploy the new code is on disk minutes before the restart, and the old
    app, migrating on every request, applied the new change and two requests raced on it."""

    def no_migrating(*_a, **_k):
        raise AssertionError("a request applied migrations")

    monkeypatch.setattr(db, "migrate", no_migrating)
    assert api.get("/api/skills/tree").status_code == 200
    assert api.get("/api/jobs/1").status_code in (200, 404)
    assert api.get("/api/stats").status_code == 200


def test_a_fresh_database_is_fully_migrated_before_the_first_request(tmp_path):
    path = tmp_path / "new" / "t.db"
    client = TestClient(create_app(path, TAX))
    c = db.connect(path)
    applied = {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
    c.close()
    assert db.pending_migrations(applied) == []
    assert client.get("/api/stats").status_code == 200
    assert client.get("/api/skills/tree").status_code == 200


def test_a_migration_that_fails_at_start_stops_the_server(tmp_path, monkeypatch):
    """Requests no longer migrate, so a failed start-up migration must not be swallowed."""

    def broken(*_a, **_k):
        raise RuntimeError("migration 999 failed")

    monkeypatch.setattr(db, "migrate", broken)
    with pytest.raises(RuntimeError, match="migration 999"):
        create_app(tmp_path / "t.db", TAX)


def test_bad_input_from_a_scanner_answers_without_a_server_error(api):
    """16 Dec: a 20-digit job number, a huge offset and a null character in a search each
    gave a 500 (Sentry HIRING-RADAR-WEB-E and -G)."""
    huge = "99999999999999999999"
    assert api.get(f"/api/jobs/{huge}").status_code == 404
    assert api.get(f"/api/jobs?offset={huge}").status_code in (404, 422)
    assert api.get("/api/jobs?text=a%00b&window=all").status_code == 200
    assert api.get("/api/jobs/counts?text=a%00b").status_code == 200


@pytest.mark.parametrize(
    "method, path, body",
    [
        ("POST", "/api/jobs/{n}/flag", {"view": {}}),  # flag
        ("DELETE", "/api/jobs/{n}/flag", None),  # un-flag
        ("POST", "/api/flags/{n}/note", {"note": "wrong city"}),  # the note on a flag
    ],
)
def test_a_huge_number_on_a_flag_request_answers_not_found(api, method, path, body):
    """HIR-983: HIR-907 asked for flag, un-flag and note to be covered too; a number past
    what the database can hold must answer 404, never a server error."""
    url = path.format(n="99999999999999999999")
    assert api.request(method, url, json=body).status_code == 404
