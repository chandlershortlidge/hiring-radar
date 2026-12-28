from datetime import datetime, timedelta, timezone

import pytest

from app import db, queries as q
from app.extract import Extraction, Mention, Proposed, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting

NOW = "2026-10-17T12:00:00Z"


def ts(days_ago: int) -> str:
    return q._days_ago(NOW, days_ago)


def add(conn, company, title, city, source, when, skills, seniority=None, sid=None, proposed=()):
    p = Posting(
        source,
        sid or (f"{source}-{company}-{title}" if source in q.FEED_SOURCES else ""),
        "",
        company,
        title,
        city,
        f"{company} {title} wants "
        + ", ".join(s for s, _ in skills)
        + f" {company} {title} posting body." * 50,
    )  # past THIN_CHARS (1500): a full posting
    job_id = ingest_one(conn, p, when, require_city=False, trust_title=True).job_id
    ex = Extraction(
        seniority=Seniority(seniority, "stated", seniority)
        if seniority
        else Seniority(None, None, None),
        mentions=[Mention(s, r, s) for s, r in skills],
        proposed=[Proposed(l, "required", l) for l in proposed],
        extractor_version="t",
        taxonomy_version=3,
    )
    store_extraction(conn, job_id, ex)
    return job_id


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    # Berlin, feed, open: python+rag required, aws nice
    add(
        c,
        "Acme",
        "AI Engineer",
        "Berlin",
        "greenhouse",
        ts(1),
        [("python", "required"), ("rag", "required"), ("aws", "nice_to_have")],
        "mid",
    )
    # Berlin, feed, closed (last seen 10 days ago)
    add(
        c,
        "Beta",
        "ML Engineer",
        "Berlin",
        "greenhouse",
        ts(10),
        [("python", "required"), ("docker", "required")],
        "senior",
    )
    # SF, feed, open
    add(
        c,
        "Gamma",
        "AI Engineer",
        "San Francisco",
        "greenhouse",
        ts(0),
        [("python", "required"), ("aws", "required")],
        "junior",
    )
    # Berlin, manual (screenshot) 20 days ago: still open under the 30-day rule
    add(
        c,
        "Delta",
        "Junior AI Engineer",
        "Berlin",
        "screenshot",
        ts(20),
        [("rag", "required")],
        "junior",
        proposed=["Rust", "DSPy"],
    )
    # Berlin, manual 70 days ago: closed
    add(
        c,
        "Epsilon",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(70),
        [("python", "required")],
        None,
        proposed=["rust"],
    )
    return c


def test_open_rule_feed_vs_manual(conn):
    s = q.stats(conn, NOW, skills_tracked=143)
    assert s["jobs"] == 5 and s["open"] == 3  # Acme, Gamma, Delta
    assert s["open_by_city"] == {"Berlin": 2, "San Francisco": 1}
    assert s["companies"] == 5


def test_search_sources_use_the_manual_rule_and_never_keep_a_closed_feed_job_open(conn):
    # JSearch-only, last seen 20 days ago: open (absence from a search sample proves nothing).
    add(conn, "Zeta", "AI Engineer", "Berlin", "jsearch", ts(20), [("python", "required")])
    # Arbeitsagentur-only, 70 days: closed under the 30-day rule.
    add(conn, "Eta", "AI Engineer", "Berlin", "arbeitsagentur", ts(70), [("python", "required")])
    # Beta's board listing went stale 10 days ago; JSearch re-finding it today must not reopen it.
    beta = conn.execute("SELECT id FROM job WHERE company='Beta'").fetchone()[0]
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen) VALUES (?,?,?,?,?)",
        (beta, "jsearch", "js-beta", ts(0), ts(0)),
    )
    conn.execute("UPDATE job SET last_seen=? WHERE id=?", (ts(0), beta))
    s = {j["company"]: j["status"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert (s["Zeta"], s["Eta"], s["Beta"]) == ("open", "closed", "closed")
    assert q.stats(conn, NOW, 1)["open"] == 4  # Acme, Gamma, Delta, Zeta
    assert q.job_detail(conn, beta, NOW)["status"] == "closed"


def test_an_arbeitnow_job_seen_once_five_days_ago_is_open_but_a_board_job_is_not(conn):
    """HIR-787: Arbeitnow's list only reaches about a week back, so a live posting drops out
    of it; counted as a complete feed, its jobs closed 3 days after we first saw them. Now
    it keeps a job open for 30 days like any search source; company boards still close
    after 3 days."""
    add(conn, "Qorelo", "AI Engineer", "Berlin", "arbeitnow", ts(5), [("rag", "required")])
    add(conn, "Board", "AI Engineer", "Berlin", "greenhouse", ts(5), [("rag", "required")])
    s = {j["company"]: j["status"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert (s["Qorelo"], s["Board"]) == ("open", "closed")
    open_now = {j["company"] for j in q.list_jobs(conn, q.Filters(), NOW)["jobs"]}
    assert "Qorelo" in open_now and "Board" not in open_now


def test_a_startup_jobs_job_seen_once_two_and_a_half_days_ago_is_still_open(conn):
    """HIR-842: we read only the first 3 pages of a startup.jobs search that reports about
    2,000 results in an order that changes between calls, so a live posting falls out of
    what we read. Counted as a complete feed, its jobs closed 2 days after they slipped past
    page 3. Now it keeps a job open for 30 days like Arbeitnow; company boards still close."""
    add(conn, "Sjonly", "AI Engineer", "Berlin", "startup_jobs", ts(2.5), [("rag", "required")])
    add(conn, "Awonly", "AI Engineer", "Berlin", "arbeitnow", ts(2.5), [("rag", "required")])
    add(conn, "Board", "AI Engineer", "Berlin", "greenhouse", ts(2.5), [("rag", "required")])
    s = {j["company"]: j["status"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert (s["Sjonly"], s["Awonly"], s["Board"]) == ("open", "open", "closed")
    open_now = {j["company"] for j in q.list_jobs(conn, q.Filters(), NOW)["jobs"]}
    assert {"Sjonly", "Awonly"} <= open_now and "Board" not in open_now


def test_a_search_or_hand_added_job_unseen_for_40_days_is_closed(conn):
    """HIR-533: postings we only knew from a search site or a hand add stayed open for 60
    days after we last saw them, so weeks-dead jobs were ranked like live ones. Now 30."""
    add(conn, "Kappa", "AI Engineer", "Berlin", "screenshot", ts(40), [("python", "required")])
    add(conn, "Lambda", "AI Engineer", "Berlin", "jsearch", ts(40), [("python", "required")])
    s = {j["company"]: j["status"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert (s["Kappa"], s["Lambda"], s["Delta"]) == ("closed", "closed", "open")
    open_now = {j["company"] for j in q.list_jobs(conn, q.Filters(), NOW)["jobs"]}
    assert not {"Kappa", "Lambda"} & open_now and "Delta" in open_now


def test_a_board_job_its_board_stopped_listing_over_2_days_ago_is_closed(conn):
    """HIR-739: a job its board no longer lists closes after 2 days, not 3, so a taken-down
    posting leaves the list a day sooner. One missed daily poll still keeps it open."""
    add(conn, "Mu", "AI Engineer", "Berlin", "greenhouse", _hours_ago(60), [("python", "required")])
    add(conn, "Nu", "AI Engineer", "Berlin", "greenhouse", _hours_ago(40), [("python", "required")])
    s = {j["company"]: j["status"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert (s["Mu"], s["Nu"]) == ("closed", "open")
    open_now = {j["company"] for j in q.list_jobs(conn, q.Filters(), NOW)["jobs"]}
    assert "Mu" not in open_now and "Nu" in open_now


# --- the open rule is written twice (HIR-200) -------------------------------------------

# `open_clause` (SQL: the job list, the chart and the re-read queue) and `_status` (Python:
# the open/closed label a job shows) are two spellings of one rule, and nothing else checks
# that they agree. These cases keep them in step and pin the window itself: the offsets are
# absolute hours, so shortening or lengthening either window flips an expectation here.
#
# One case per branch of the rule, each just inside and just outside its window:
# (name, ((source, hours since that source last saw the job), ...), expected status)
OPEN_AGREEMENT_CASES = [
    # Complete feed: open while a feed listed it within FEED_OPEN_DAYS (2 days = 48h, HIR-739).
    ("feed-47h", (("greenhouse", 47),), "open"),
    ("feed-48h", (("greenhouse", 48),), "open"),  # exactly on the edge counts as open
    ("feed-49h", (("greenhouse", 49),), "closed"),
    # Manual add: assumed open for MANUAL_OPEN_DAYS (30 days = 720h).
    ("manual-719h", (("paste", 719),), "open"),
    ("manual-720h", (("paste", 720),), "open"),
    ("manual-721h", (("paste", 721),), "closed"),
    # Search sample: absence proves nothing, so it follows the manual window.
    ("search-719h", (("jsearch", 719),), "open"),
    ("search-721h", (("arbeitsagentur", 721),), "closed"),
    # Arbeitnow's list holds only about a week, so it is a search sample (HIR-787).
    ("arbeitnow-120h", (("arbeitnow", 120),), "open"),
    ("arbeitnow-721h", (("arbeitnow", 721),), "closed"),
    ("board-120h", (("greenhouse", 120),), "closed"),
    # startup.jobs: only 3 pages of a ~2,000-result search are read (HIR-842).
    ("startup_jobs-60h", (("startup_jobs", 60),), "open"),
    ("startup_jobs-721h", (("startup_jobs", 721),), "closed"),
    # Mixed: once a complete feed knows the job, only that feed's last sighting counts.
    ("mixed-feed-fresh-manual-stale", (("greenhouse", 47), ("paste", 721)), "open"),
    ("mixed-feed-stale-manual-fresh", (("greenhouse", 49), ("paste", 1)), "closed"),
    ("mixed-feed-stale-search-fresh", (("greenhouse", 49), ("jsearch", 1)), "closed"),
    ("mixed-both-feeds-stale", (("lever", 49), ("greenhouse", 100)), "closed"),
    ("mixed-one-feed-fresh", (("lever", 100), ("greenhouse", 47)), "open"),
]


def _hours_ago(hours: int) -> str:
    t = datetime.strptime(NOW, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (t - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_open_clause_and_status_agree_on_every_case(tmp_path):
    """The SQL rule and its Python twin must call the same jobs open, and call them right."""
    assert (q.FEED_OPEN_DAYS, q.MANUAL_OPEN_DAYS) == (2, 30), (
        "the offsets in OPEN_AGREEMENT_CASES are absolute hours; update them with the window"
    )
    c = db.connect(tmp_path / "open.db")
    db.migrate(c)
    name_of = {}
    for name, sources, _ in OPEN_AGREEMENT_CASES:
        # ingest keeps job.last_seen at the most recent sighting from any source.
        cur = c.execute(
            "INSERT INTO job (company, title, description_text, first_seen, last_seen)"
            " VALUES (?, 'AI Engineer', 'jd', ?, ?)",
            (name, _hours_ago(max(h for _, h in sources)), _hours_ago(min(h for _, h in sources))),
        )
        name_of[cur.lastrowid] = name
        for source, hours in sources:
            c.execute(
                "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen)"
                " VALUES (?, ?, ?, ?, ?)",
                (cur.lastrowid, source, f"{name}-{source}", _hours_ago(hours), _hours_ago(hours)),
            )
    c.commit()

    clause, params = q.open_clause(NOW)
    sql_open = {
        name_of[r["id"]] for r in c.execute(f"SELECT j.id FROM job j WHERE {clause}", params)
    }
    py_open = {
        name_of[row["id"]]
        for row in c.execute("SELECT id, last_seen FROM job").fetchall()
        if q._status(
            row,
            NOW,
            c.execute(
                "SELECT source, last_seen FROM job_source WHERE job_id = ?", (row["id"],)
            ).fetchall(),
        )
        == "open"
    }

    expected = {name for name, _, status in OPEN_AGREEMENT_CASES if status == "open"}
    assert 0 < len(expected) < len(OPEN_AGREEMENT_CASES)  # the cases split both ways
    assert sql_open == expected
    assert py_open == expected
    assert sql_open == py_open


def test_status_cutoffs_follow_each_request_clock(conn):
    feed = add(conn, "Board", "AI Engineer", "Berlin", "lever", ts(2), [])
    manual = add(conn, "Manual", "AI Engineer", "Berlin", "paste", ts(30), [])
    # A fresher search result cannot extend the board deadline.
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen)"
        " VALUES (?, 'jsearch', 'search', ?, ?)",
        (feed, ts(1), ts(1)),
    )
    conn.execute("UPDATE job SET last_seen=? WHERE id=?", (ts(1), feed))
    dead = add(conn, "Gone", "AI Engineer", "Berlin", "paste", NOW, [])
    back = add(conn, "Back", "AI Engineer", "Berlin", "paste", NOW, [])
    conn.executemany(
        "INSERT INTO posting_check (job_id, url, outcome, checked_at, dead_at)"
        " VALUES (?, 'url', 'gone', ?, ?)",
        [(dead, NOW, NOW), (back, ts(1), ts(1))],
    )
    for now, expected, gone in [
        ("2026-10-17T11:59:59Z", "open", "open"),
        (NOW, "open", "closed"),
        ("2026-10-17T12:00:01Z", "closed", "closed"),
    ]:
        want = {feed: expected, manual: expected, dead: gone, back: "open"}
        listed = q.list_jobs(conn, q.Filters(window="all"), now)["jobs"]
        for rows in (listed, q.jobs_by_ids(conn, list(want), now)):
            assert {j["id"]: j["status"] for j in rows if j["id"] in want} == want
        assert {k: q.job_detail(conn, k, now)["status"] for k in want} == want
        opened = {j["id"] for j in q.list_jobs(conn, q.Filters(), now)["jobs"]}
        assert opened & want.keys() == {k for k, v in want.items() if v == "open"}


def test_status_date_work_is_constant_per_nonempty_page(conn, monkeypatch):
    calls = []
    real = q._days_ago

    def counted(now, days):
        calls.append(days)
        return real(now, days)

    monkeypatch.setattr(q, "_days_ago", counted)
    for limit in (1, 200):
        calls.clear()
        rows = q.list_jobs(conn, q.Filters(window="all"), NOW, limit=limit)["jobs"]
        assert len(rows) == min(limit, 5)
        assert sorted(calls) == [2, 30]
    calls.clear()
    assert not q.list_jobs(conn, q.Filters(window="all"), NOW, offset=5)["jobs"]
    assert not q.jobs_by_ids(conn, [999999], NOW)
    assert not calls


@pytest.mark.parametrize("requirement", ["required", "all"])
def test_city_totals_include_jobs_without_mentions_and_only_visible_places(
    conn, monkeypatch, requirement
):
    add(conn, "Empty", "AI Engineer", "Berlin; Munich; Hamburg", "lever", NOW, [])
    monkeypatch.setattr(q.scope, "incubating_places", lambda: ("Hamburg",))
    for cities in [(), ("Munich",), ("Hamburg",)]:
        f = q.Filters(cities=cities, requirement=requirement)
        result = q.skill_frequency(conn, f, NOW, with_city_totals=True)
        totals = result.pop("city_totals")
        assert result == q.skill_frequency(conn, f, NOW)
        assert totals == q.city_totals(conn, f, NOW)
        assert "Hamburg" not in totals
        if not cities:
            assert totals == {"Berlin": 3, "Munich": 1, "San Francisco": 1}


def test_empty_stats_read_the_public_jobs_once(tmp_path):
    conn = db.connect(tmp_path / "empty.db")
    db.migrate(conn)
    statements = []
    conn.set_trace_callback(statements.append)
    stats = q.stats(conn, NOW, 3)
    assert len(statements) == 1
    assert stats == {
        "jobs": 0,
        "open": 0,
        "open_by_city": {},
        "open_by_family": {},
        "open_by_family_city": {},
        "companies": 0,
        "skills_tracked": 3,
        "last_updated": None,
        "legacy": 0,
        "too_short": 0,
        "open_german_required": 0,
        "open_degree_required": 0,
        "open_production_required": 0,
        "open_rule": {"feed_days": 2, "manual_days": 30},
    }


def test_skill_frequency_required_only_over_open_jobs(conn):
    r = q.skill_frequency(conn, q.Filters(), NOW)
    assert r["total"] == 3
    by = {s["skill_id"]: s for s in r["skills"]}
    assert by["python"]["count"] == 2 and by["python"]["pct"] == pytest.approx(66.7)
    assert by["rag"]["count"] == 2 and by["rag"]["by_city"] == {"Berlin": 2}
    assert by["aws"]["count"] == 1  # Acme's aws is nice_to_have, excluded
    assert r["skills"][0]["skill_id"] in ("python", "rag")  # sorted by count desc, then id


def test_skill_frequency_without_places_matches_counts_without_by_city(conn):
    full = q.skill_frequency(conn, q.Filters(), NOW)
    slim = q.skill_frequency(conn, q.Filters(), NOW, with_places=False)
    assert slim["total"] == full["total"]
    assert slim["skills"] == [
        {k: v for k, v in s.items() if k != "by_city"} for s in full["skills"]
    ]
    assert all("by_city" not in s for s in slim["skills"])


def test_skill_frequency_with_nice_to_have_and_window_all(conn):
    r = q.skill_frequency(conn, q.Filters(requirement="all", window="all"), NOW)
    assert r["total"] == 5
    by = {s["skill_id"]: s for s in r["skills"]}
    assert by["aws"]["count"] == 2 and by["python"]["count"] == 4


def test_filters_city_and_seniority(conn):
    r = q.skill_frequency(
        conn, q.Filters(cities=("Berlin",), seniorities=("junior",), window="all"), NOW
    )
    assert r["total"] == 1 and [s["skill_id"] for s in r["skills"]] == ["rag"]
    assert q.city_totals(conn, q.Filters(window="all"), NOW) == {"Berlin": 4, "San Francisco": 1}


def test_a_job_posted_for_two_cities_counts_under_both(conn):
    """HIR-289: jupus posts one Senior Applied AI Engineer for Berlin, Hamburg, Frankfurt and
    Munich. It is in every one of those cities' filters and per-city counts, and still one
    job in the all-markets total."""
    add(
        conn,
        "jupus",
        "Senior Applied AI Engineer",
        "Cologne; Berlin; Frankfurt; Munich; Hamburg",
        "ashby",
        ts(0),
        [("python", "required")],
    )
    s = q.stats(conn, NOW, 1)
    assert s["open"] == 4
    assert s["open_by_city"] == {
        "Berlin": 3,
        "San Francisco": 1,
        "Hamburg": 1,
        "Frankfurt": 1,
        "Munich": 1,
    }
    for city in ("Berlin", "Munich", "Hamburg", "Frankfurt"):
        jobs = q.list_jobs(conn, q.Filters(cities=(city,)), NOW)["jobs"]
        assert "jupus" in {j["company"] for j in jobs}
    jobs = q.list_jobs(conn, q.Filters(cities=("Berlin", "Munich")), NOW)["jobs"]
    assert [j["company"] for j in jobs].count("jupus") == 1  # once, not once per city
    [jupus] = [j for j in jobs if j["company"] == "jupus"]
    assert jupus["city"] == "Berlin" and jupus["places"] == [
        "Berlin",
        "Hamburg",
        "Frankfurt",
        "Munich",
    ]
    assert q.job_detail(conn, jupus["id"], NOW)["places"] == jupus["places"]
    r = q.skill_frequency(conn, q.Filters(), NOW)
    python = {x["skill_id"]: x for x in r["skills"]}["python"]
    assert r["total"] == 4 and python["count"] == 3  # Acme, Gamma, jupus
    assert python["by_city"] == {
        "Berlin": 2,
        "San Francisco": 1,
        "Hamburg": 1,
        "Frankfurt": 1,
        "Munich": 1,
    }
    assert q.city_totals(conn, q.Filters(), NOW)["Munich"] == 1
    assert q.skill_frequency(conn, q.Filters(cities=("Munich",)), NOW)["total"] == 1


def test_city_split_says_how_many_listed_jobs_are_in_several_cities(conn):
    """HIR-663: Compare Berlin + Munich showed "Berlin 20 jobs" and "Munich 7 jobs" over a
    list of 25, with nothing saying why. The split counts a two-city job in each city and
    names how many such jobs there are, so total = sum(by_city) - in_several (two cities)."""
    add(
        conn,
        "jupus",
        "Senior Applied AI Engineer",
        "Berlin; Munich; Hamburg",
        "ashby",
        ts(0),
        [("python", "required")],
    )
    add(conn, "Zeta", "AI Engineer", "Munich", "ashby", ts(0), [("python", "required")])
    f = q.Filters(cities=("Berlin", "Munich"))
    total = q.list_jobs(conn, f, NOW)["total"]
    split = q.city_split(conn, f, NOW)
    # Open in Berlin: Acme, Gamma, jupus; in Munich: jupus, Zeta. Hamburg is not asked for.
    assert split == {"by_city": {"Berlin": 3, "Munich": 2}, "in_several": 1}
    assert total == sum(split["by_city"].values()) - split["in_several"] == 4
    assert q.city_split(conn, q.Filters(), NOW) == {"by_city": {}, "in_several": 0}


def test_matching_job_ids_by_city_names_archived_jobs_per_compared_city(conn):
    """HIR-766: comparing Berlin + Munich, an archived Berlin job came off the list's count
    but not off "Berlin N". The split names, per chosen city, which of the given jobs the
    list holds there, counting a two-city job in each, as city_split does."""
    jupus = add(
        conn,
        "jupus",
        "Senior Applied AI Engineer",
        "Berlin; Munich; Hamburg",
        "ashby",
        ts(0),
        [("python", "required")],
    )
    zeta = add(conn, "Zeta", "AI Engineer", "Munich", "ashby", ts(0), [("python", "required")])
    berlin = {
        j["company"]: j["id"] for j in q.list_jobs(conn, q.Filters(cities=("Berlin",)), NOW)["jobs"]
    }
    acme = berlin["Acme"]
    f = q.Filters(cities=("Berlin", "Munich"))
    assert q.matching_job_ids_by_city(conn, f, NOW, [acme]) == {"Berlin": [acme]}
    assert q.matching_job_ids_by_city(conn, f, NOW, [acme, jupus, zeta]) == {
        "Berlin": sorted([acme, jupus]),
        "Munich": sorted([jupus, zeta]),
    }
    assert q.matching_job_ids_by_city(conn, f, NOW, []) == {}
    assert q.matching_job_ids_by_city(conn, q.Filters(), NOW, [acme]) == {}


def test_stats_counts_open_jobs_per_city_within_each_family(conn):
    """HIR-663: the city picker showed every family's count beside a page of one family."""
    add(
        conn,
        "Theta",
        "MLOps Engineer",
        "Berlin; Munich",
        "greenhouse",
        ts(1),
        [("python", "required")],
    )
    s = q.stats(conn, NOW, skills_tracked=143)
    assert s["open_by_family_city"] == {
        "ai-engineer": {"Berlin": 2, "San Francisco": 1},
        "ml-platform": {"Berlin": 1, "Munich": 1},
    }
    for fam, by_city in s["open_by_family_city"].items():
        for city, n in by_city.items():
            assert q.list_jobs(conn, q.Filters(cities=(city,), families=(fam,)), NOW)["total"] == n


def test_list_jobs_filters_search_sort_and_status(conn):
    r = q.list_jobs(conn, q.Filters(window="all"), NOW)
    assert r["total"] == 5 and [j["company"] for j in r["jobs"]][:2] == [
        "Gamma",
        "Acme",
    ]  # newest first
    statuses = {j["company"]: j["status"] for j in r["jobs"]}
    assert statuses == {
        "Acme": "open",
        "Beta": "closed",
        "Gamma": "open",
        "Delta": "open",
        "Epsilon": "closed",
    }
    r = q.list_jobs(conn, q.Filters(window="all", skill_ids=("rag",)), NOW)
    assert {j["company"] for j in r["jobs"]} == {"Acme", "Delta"}
    r = q.list_jobs(conn, q.Filters(window="all", query="ml engineer"), NOW)
    assert [j["company"] for j in r["jobs"]] == ["Beta"]
    r = q.list_jobs(conn, q.Filters(window="all"), NOW, sort="company", limit=2, offset=1)
    assert [j["company"] for j in r["jobs"]] == ["Beta", "Delta"] and r["total"] == 5
    assert r["jobs"][0]["skill_counts"] == {"required": 2, "nice_to_have": 0}
    assert r["jobs"][0]["required_skills"] == ["docker", "python"]
    assert r["jobs"][0]["nice_skills"] == []


def test_list_jobs_carries_required_and_nice_skill_ids(conn):
    """Both lists ride on every row: the browser ranks on required, breaks ties on nice (HIR-51)."""
    acme = q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"][0]
    assert acme["required_skills"] == ["python", "rag"] and acme["nice_skills"] == ["aws"]


def test_job_detail(conn):
    jid = q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"][0]["id"]
    d = q.job_detail(conn, jid, NOW)
    assert d["company"] == "Acme" and d["status"] == "open" and d["seniority"] == "mid"
    assert [(s["skill_id"], s["requirement"]) for s in d["skills"]] == [
        ("python", "required"),
        ("rag", "required"),
        ("aws", "nice_to_have"),
    ]
    assert d["sources"][0]["source"] == "greenhouse"
    assert q.job_detail(conn, 999, NOW) is None


def test_job_detail_shows_a_posting_stored_as_markup_as_text(conn):
    """A posting stored before ingest cleaned markup still has it on its row (job 1679,
    HIR-420). The page and the MCP read the text from here, so here it is text."""
    jid = q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"][0]["id"]
    stored = (
        '<div><p><span style="font-size: 12pt; font-family: helvetica">RAG &amp; agents&nbsp;team</span></p>'
        "<ul><li>Python</li></ul><script>alert(1)</script></div>"
    )
    conn.execute("UPDATE job SET description_text = ? WHERE id = ?", (stored, jid))
    assert q.job_detail(conn, jid, NOW)["description_text"] == "RAG & agents\xa0team\n\n- Python"
    assert (
        conn.execute("SELECT description_text FROM job WHERE id = ?", (jid,)).fetchone()[0]
        == stored
    )


def test_german_and_degree_filters(conn):
    # Acme: German required, master's or equivalent. Gamma: German nice, bachelor required. Beta: nothing.
    conn.execute(
        "UPDATE job SET german='required', german_basis='stated', german_signal='German', degree='master',"
        " degree_requirement='required', degree_or_equivalent=1, degree_signal='M.Sc. or equivalent' WHERE company='Acme'"
    )
    conn.execute(
        "UPDATE job SET german='nice_to_have', german_basis='stated', german_signal='German is a plus', degree='bachelor',"
        " degree_requirement='required', degree_or_equivalent=0, degree_signal='B.Sc.' WHERE company='Gamma'"
    )
    names = lambda f: {j["company"] for j in q.list_jobs(conn, f, NOW)["jobs"]}
    assert names(q.Filters(window="all", german="required")) == {"Acme"}
    assert names(q.Filters(window="all", german="not_required")) == {
        "Beta",
        "Gamma",
        "Delta",
        "Epsilon",
    }
    assert names(q.Filters(window="all", german="none")) == {"Beta", "Delta", "Epsilon"}
    assert names(q.Filters(window="all", degree="required")) == {"Gamma"}
    assert names(q.Filters(window="all", degree="open")) == {"Acme", "Beta", "Delta", "Epsilon"}
    assert names(q.Filters(window="all", degree="none")) == {"Beta", "Delta", "Epsilon"}
    assert q.skill_frequency(conn, q.Filters(window="all", german="required"), NOW)["total"] == 1
    s = q.stats(conn, NOW, 1)
    assert s["open_german_required"] == 1 and s["open_degree_required"] == 1
    d = q.job_detail(
        conn, q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"][0]["id"], NOW
    )
    assert (
        d["degree"] == "master"
        and d["degree_or_equivalent"] is True
        and d["german_signal"] == "German"
    )


def test_production_filters_stats_and_detail(conn):
    # Acme: production required. Gamma: nice_to_have. Everything else: not asked for.
    conn.execute(
        "UPDATE job SET production='required', production_basis='stated',"
        " production_signal='You have shipped production systems' WHERE company='Acme'"
    )
    conn.execute(
        "UPDATE job SET production='nice_to_have', production_basis='stated',"
        " production_signal='production ML is a plus' WHERE company='Gamma'"
    )
    names = lambda f: {j["company"] for j in q.list_jobs(conn, f, NOW)["jobs"]}
    assert names(q.Filters(window="all", production="required")) == {"Acme"}
    # not_required means the same for production as for German: not asked for, or optional.
    assert names(q.Filters(window="all", production="not_required")) == {
        "Beta",
        "Gamma",
        "Delta",
        "Epsilon",
    }
    assert names(q.Filters(window="all", production="none")) == {"Beta", "Delta", "Epsilon"}
    assert names(q.Filters(window="all", production="any")) == names(q.Filters(window="all"))
    assert (
        q.skill_frequency(conn, q.Filters(window="all", production="required"), NOW)["total"] == 1
    )
    assert q.stats(conn, NOW, 1)["open_production_required"] == 1
    jid = q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"][0]["id"]
    d = q.job_detail(conn, jid, NOW)
    assert d["production"] == "required" and d["production_basis"] == "stated"
    assert d["production_signal"] == "You have shipped production systems"
    # the list carries the value (the row's "!" flag needs it) but not the quote
    row = next(j for j in q.list_jobs(conn, q.Filters(window="all", query="acme"), NOW)["jobs"])
    assert row["production"] == "required" and "production_signal" not in row


def test_production_and_german_filters_are_independent(conn):
    conn.execute(
        "UPDATE job SET german='required', german_basis='stated', german_signal='German' WHERE company='Acme'"
    )
    conn.execute(
        "UPDATE job SET production='required', production_basis='stated',"
        " production_signal='shipped production systems' WHERE company='Gamma'"
    )
    names = lambda f: {j["company"] for j in q.list_jobs(conn, f, NOW)["jobs"]}
    # the headline set: no German asked for and no production experience asked for
    assert names(q.Filters(window="all", german="not_required", production="not_required")) == {
        "Beta",
        "Delta",
        "Epsilon",
    }
    assert names(q.Filters(window="all", german="required", production="required")) == set()


def test_legacy_jobs_stay_out_of_the_chart_but_in_the_list(conn):
    jid = add(
        conn,
        "Zeta",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(1),
        [("python", "required"), ("docker", "required")],
    )
    conn.execute("UPDATE job SET extracted_version='legacy' WHERE id=?", (jid,))
    f = q.Filters(window="all")
    assert q.skill_frequency(conn, f, NOW)["total"] == 5  # not 6
    assert {s["skill_id"]: s["count"] for s in q.skill_frequency(conn, f, NOW)["skills"]}[
        "docker"
    ] == 1
    assert q.city_totals(conn, f, NOW) == {"Berlin": 4, "San Francisco": 1}
    r = q.list_jobs(conn, f, NOW)
    assert r["total"] == 6 and {j["company"]: j["legacy"] for j in r["jobs"]}["Zeta"] is True
    assert q.job_detail(conn, jid, NOW)["legacy"] is True
    assert q.stats(conn, NOW, 1)["legacy"] == 1


def test_a_job_the_model_has_not_read_yet_says_so_in_the_list_and_the_detail(conn):
    """HIR-484: a stored posting with no reading has no skills because nobody looked yet,
    not because it asks for none. `read` is what tells the two apart."""
    p = Posting(
        "greenhouse",
        "greenhouse-fresh",
        "",
        "Fresh",
        "AI Engineer",
        "Berlin",
        "Fresh posting body. " * 40,
    )
    fresh = ingest_one(conn, p, ts(0), require_city=False, trust_title=True).job_id
    jobs = {j["company"]: j for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]}
    assert jobs["Fresh"]["read"] is False and jobs["Fresh"]["required_skills"] == []
    assert all(j["read"] for c, j in jobs.items() if c != "Fresh")
    assert q.job_detail(conn, fresh, NOW)["read"] is False
    # A legacy import is read (by the old extractor): it keeps its skills, and says so.
    conn.execute("UPDATE job SET extracted_version='legacy' WHERE id=?", (fresh,))
    assert q.job_detail(conn, fresh, NOW)["read"] is True


def test_stored_sales_jobs_stay_out_of_the_charts_but_in_the_list(conn):
    """HIR-246: a sales posting stored before the title filter refused it is not deleted,
    and does not count in the chart, the city totals, the related panel or the skill tree."""
    from app import skill_tree

    f = q.Filters(window="all", requirement="all")
    before = q.skill_frequency(conn, f, NOW)
    tree_before = skill_tree.fetch_jobs(conn, f, NOW)
    jid = add(
        conn,
        "Oediv",
        "PreSales Engineer Data & AI",
        "Berlin",
        "greenhouse",
        ts(0),
        [("python", "required"), ("kubernetes", "required")],
    )
    after = q.skill_frequency(conn, f, NOW)
    assert after == before and after["total"] == 5
    assert "kubernetes" not in {s["skill_id"] for s in after["skills"]}
    assert q.city_totals(conn, f, NOW) == {"Berlin": 4, "San Francisco": 1}
    assert skill_tree.fetch_jobs(conn, f, NOW) == tree_before
    r = q.list_jobs(conn, q.Filters(window="all"), NOW)
    assert r["total"] == 6 and "Oediv" in {j["company"] for j in r["jobs"]}
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE job_id=?", (jid,)).fetchone()[0] == 2
    )


def _stored_before_the_block(conn, url, company="Northwind Intelligence"):
    """A job as it was stored before ingest refused its site: added with a harmless link,
    which is then set to the one it really had (ingest would not store it today)."""
    jid = add(
        conn,
        company,
        "AI/ML Engineer, LLM Applications",
        "Berlin",
        "jsearch",
        ts(0),
        [("python", "required"), ("kubernetes", "required")],
        sid="scam-1",
        proposed=["Keyword Dump"],
    )
    conn.execute("UPDATE job_source SET url = ? WHERE job_id = ?", (url, jid))
    conn.commit()
    return jid


def test_a_stored_job_from_a_fake_posting_site_is_in_no_public_read(conn):
    """HIR-441: the fake posting stored before its site was blocked is not deleted, and is
    out of the job list, the charts, the counts, its own page and the suggested skills."""
    from app import skill_tree
    from app.ingest import BLOCKED_SITES

    everything, chart = q.Filters(window="all"), q.Filters(window="all", requirement="all")
    before = (
        q.list_jobs(conn, everything, NOW),
        q.skill_frequency(conn, chart, NOW),
        q.stats(conn, NOW, 0),
        q.city_totals(conn, chart, NOW),
        skill_tree.fetch_jobs(conn, chart, NOW),
        q.text_counts(conn, q.Filters(window="all", text="posting"), NOW),
    )
    jid = _stored_before_the_block(
        conn, "https://kerjainti.web.id/?jobs=en-job-ai-ml-engineer-llm-applications-1"
    )
    after = (
        q.list_jobs(conn, everything, NOW),
        q.skill_frequency(conn, chart, NOW),
        q.stats(conn, NOW, 0),
        q.city_totals(conn, chart, NOW),
        skill_tree.fetch_jobs(conn, chart, NOW),
        q.text_counts(conn, q.Filters(window="all", text="posting"), NOW),
    )
    assert after == before
    assert q.job_detail(conn, jid, NOW) is None and not q.is_public(conn, jid)
    # Nothing was deleted, and the tools that work behind the site can still read it.
    assert (
        conn.execute("SELECT count(*) FROM skill_mention WHERE job_id=?", (jid,)).fetchone()[0] == 2
    )
    assert (
        q.job_detail(conn, jid, NOW, include_incubating=True)["company"] == "Northwind Intelligence"
    )
    # Every blocked site hides, in any spelling of the link; a job with no link is shown.
    for i, site in enumerate(BLOCKED_SITES):
        other = add(
            conn, f"Fake{i}", "AI Engineer", "Berlin", "paste", ts(0), [("python", "required")]
        )
        assert q.is_public(conn, other)
        conn.execute(
            "INSERT INTO job_source (job_id, source, url, first_seen, last_seen) VALUES (?, 'url', ?, ?, ?)",
            (other, f"HTTP://Sub.{site.upper()}/x", ts(0), ts(0)),
        )
        assert not q.is_public(conn, other)


def _stored_under(conn, company, sid):
    """A job as stored before ingest refused its employer: added under a harmless name,
    which is then set to the one it really had (ingest would not store it today)."""
    jid = add(conn, "Harmless", "AI Engineer", "Berlin", "paste", ts(0), [], sid=sid)
    conn.execute("UPDATE job SET company = ? WHERE id = ?", (company, jid))
    conn.commit()
    return jid


def test_a_stored_job_from_an_interview_stand_in_employer_is_in_no_public_read(conn):
    """HIR-748: job 3716, "Skillstand In", was stored before ingest refused it. It is not
    deleted; it is out of every public read, its own page included, in any spelling of the
    name, and a company whose name only contains those words is still shown."""
    everything = q.Filters(window="all")
    before = q.list_jobs(conn, everything, NOW)
    jid = _stored_under(conn, "Skillstand In", "si")
    assert q.list_jobs(conn, everything, NOW) == before
    assert not q.is_public(conn, jid) and q.job_detail(conn, jid, NOW) is None
    assert q.job_detail(conn, jid, NOW, include_incubating=True)["company"] == "Skillstand In"
    for i, name in enumerate(("SKILL STAND-IN", "skill stand in", "Skillstand.In")):
        assert not q.is_public(conn, _stored_under(conn, name, f"si{i}")), name
    kept = add(conn, "Skillstand Inc Labs", "AI Engineer", "Berlin", "paste", ts(0), [], sid="k")
    assert q.is_public(conn, kept)


def test_a_job_whose_link_is_on_another_site_is_still_shown(conn):
    jid = _stored_before_the_block(conn, "https://lowongan.web.id/jobs/1", company="Real Employer")
    assert q.is_public(conn, jid) and q.job_detail(conn, jid, NOW)["company"] == "Real Employer"
    assert q.list_jobs(conn, q.Filters(window="all"), NOW)["total"] == 6


def test_the_chart_hides_exactly_the_titles_ingest_refuses_as_sales(conn):
    """One list, two readers: the SQL built from it and ingest.sales_title must agree."""
    from app.ingest import sales_title
    from tests.test_ingest import NOT_SALES_TITLES, SALES_TITLES

    titles = SALES_TITLES + NOT_SALES_TITLES
    for i, t in enumerate(titles):
        add(conn, f"Co{i}", t, "Berlin", "paste", ts(0), [("python", "required")])
    kept = {r["title"] for r in conn.execute(f"SELECT j.title FROM job j WHERE {q._NOT_SALES}")}
    assert {t for t in titles if t in kept} == {t for t in titles if not sales_title(t)}
    assert kept >= set(NOT_SALES_TITLES) and not kept & set(SALES_TITLES)


def test_the_chart_hides_exactly_the_texts_ingest_refuses_as_sales(conn):
    """HIR-319: one list, two readers, for the posting text as for the title."""
    from app.ingest import sales_text
    from tests.test_ingest import NOT_SALES_TEXTS, SALES_TEXTS

    texts = SALES_TEXTS + NOT_SALES_TEXTS
    for i, t in enumerate(texts):
        add_text(conn, f"Co{i}", body(t))
    kept = {
        r["company"]
        for r in conn.execute(f"SELECT j.company FROM job j WHERE {q._NOT_SALES}")
        if r["company"].startswith("Co")
    }
    assert kept == {f"Co{i}" for i, t in enumerate(texts) if not sales_text(body(t))}
    assert kept == {f"Co{i}" for i in range(len(SALES_TEXTS), len(texts))}


def test_a_stored_quota_carrying_posting_leaves_the_charts_but_stays_in_the_list(conn):
    """HIR-319: Ramp's "AI Solutions Engineer" names no sales word in its title; its text
    says it carries a quota. Not deleted, not counted, still listed."""
    from tests.test_ingest import SALES_TEXTS

    f = q.Filters(window="all", requirement="all")
    before = q.skill_frequency(conn, f, NOW)
    jid = add_text(conn, "Ramp", body(SALES_TEXTS[0]))
    store_extraction(
        conn,
        jid,
        Extraction(
            mentions=[Mention("kubernetes", "required", "Kubernetes")],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    assert q.skill_frequency(conn, f, NOW) == before
    assert q.city_totals(conn, f, NOW) == {"Berlin": 4, "San Francisco": 1}
    assert "Ramp" in companies(conn)


def test_a_builder_mentioning_a_quota_carrying_rep_stays_in_the_charts_while_seller_roles_stay_out(
    conn,
):
    """HIR-1243: Harvey's builder job (job 1069) mentions 'a quota-carrying rep' and stays
    in the charts; Databricks' seller job (job 2044, 'This quota-carrying role') stays out."""
    harvey_text = (
        "The ideal candidate is a senior IC engineer who understands how a revenue team runs"
        " — pipeline, deal cycles, quota, account planning, renewals — well enough to earn"
        " credibility with a quota-carrying rep, and who sees making Harvey's GTM team more"
        " effective with AI as the actual job."
    )
    databricks_text = (
        "This quota-carrying role goes beyond managing individual engagements — you will embed"
        " FDE into Databricks\u2019 broader platform growth, ensuring our customers achieve"
        " measurable business value from their investments."
    )

    f = q.Filters(window="all", requirement="all")
    harvey_id = add_text(conn, "Harvey", body(harvey_text))
    databricks_id = add_text(conn, "Databricks", body(databricks_text))
    store_extraction(
        conn,
        harvey_id,
        Extraction(
            mentions=[Mention("mcp", "required", "MCP")],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    store_extraction(
        conn,
        databricks_id,
        Extraction(
            mentions=[Mention("kubernetes", "required", "Kubernetes")],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    freq = q.skill_frequency(conn, f, NOW)
    skills = {s["skill_id"] for s in freq["skills"]}
    assert "mcp" in skills
    assert "kubernetes" not in skills
    assert q.city_totals(conn, f, NOW) == {"Berlin": 5, "San Francisco": 1}
    assert {"Harvey", "Databricks"} <= set(companies(conn))


def test_too_short_jobs_stay_out_of_the_chart_but_in_the_list(conn):
    p = Posting(
        "screenshot", "", "", "Theta", "AI Engineer", "Berlin", "Theta AI Engineer. Python."
    )
    jid = ingest_one(conn, p, ts(1), require_city=False, trust_title=True).job_id
    store_extraction(
        conn,
        jid,
        Extraction(
            mentions=[Mention("python", "required", "Python")],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    f = q.Filters(window="all")
    assert q.skill_frequency(conn, f, NOW)["total"] == 5  # not 6
    assert q.city_totals(conn, f, NOW) == {"Berlin": 4, "San Francisco": 1}
    r = q.list_jobs(conn, f, NOW)
    assert r["total"] == 6 and {j["company"]: j["too_short"] for j in r["jobs"]}["Theta"] is True
    assert not any(j["too_short"] for j in r["jobs"] if j["company"] != "Theta")
    assert q.job_detail(conn, jid, NOW)["too_short"] is True
    assert q.stats(conn, NOW, 1)["too_short"] == 1


# --- related skills (HIR-66) -------------------------------------------------------------

# skill_frequency's output on the fixture above, captured before related_skills factored
# the group/sort/pct block out into _skill_rows. The panel must not move the chart.
FREQ_SNAPSHOT = {
    "default": {
        "total": 3,
        "skills": [
            {
                "skill_id": "python",
                "count": 2,
                "by_city": {"Berlin": 1, "San Francisco": 1},
                "pct": 66.7,
            },
            {"skill_id": "rag", "count": 2, "by_city": {"Berlin": 2}, "pct": 66.7},
            {"skill_id": "aws", "count": 1, "by_city": {"San Francisco": 1}, "pct": 33.3},
        ],
    },
    "all_all": {
        "total": 5,
        "skills": [
            {
                "skill_id": "python",
                "count": 4,
                "by_city": {"Berlin": 3, "San Francisco": 1},
                "pct": 80.0,
            },
            {
                "skill_id": "aws",
                "count": 2,
                "by_city": {"Berlin": 1, "San Francisco": 1},
                "pct": 40.0,
            },
            {"skill_id": "rag", "count": 2, "by_city": {"Berlin": 2}, "pct": 40.0},
            {"skill_id": "docker", "count": 1, "by_city": {"Berlin": 1}, "pct": 20.0},
        ],
    },
    "berlin_all": {
        "total": 4,
        "skills": [
            {"skill_id": "python", "count": 3, "by_city": {"Berlin": 3}, "pct": 75.0},
            {"skill_id": "rag", "count": 2, "by_city": {"Berlin": 2}, "pct": 50.0},
            {"skill_id": "docker", "count": 1, "by_city": {"Berlin": 1}, "pct": 25.0},
        ],
    },
}
FREQ_CASES = {
    "default": q.Filters(),
    "all_all": q.Filters(requirement="all", window="all"),
    "berlin_all": q.Filters(cities=("Berlin",), window="all"),
}


def test_skill_frequency_output_unchanged_by_the_related_skills_refactor(conn):
    for name, f in FREQ_CASES.items():
        assert q.skill_frequency(conn, f, NOW) == FREQ_SNAPSHOT[name], name


# Twenty jobs, chosen so the numbers for the selected skill "python" are exact. Over the
# whole set (window="all"): 20 jobs, 10 of them require python. Among those 10 — docker 6,
# pytorch 5, aws 5, rag 5, kubernetes 4 (below MIN_CO_JOBS) — against baselines over all
# 20: docker 6, pytorch 5, aws 10, rag 15. So lift = 2*count/base: docker and pytorch 2.0
# (the sort's count tiebreak), aws 1.0, rag 0.667. Fifteen jobs are Berlin, five SF.
RELATED_JOBS = [
    ("Co01", "Berlin", ["python", "docker", "pytorch", "aws", "rag", "kubernetes"]),
    ("Co02", "Berlin", ["python", "docker", "pytorch", "aws", "rag", "kubernetes"]),
    ("Co03", "Berlin", ["python", "docker", "pytorch", "aws", "kubernetes"]),
    ("Co04", "Berlin", ["python", "docker", "pytorch", "aws", "kubernetes"]),
    ("Co05", "Berlin", ["python", "docker", "rag"]),
    ("Co06", "Berlin", ["python", "pytorch", "rag"]),
    ("Co07", "Berlin", ["rag", "aws"]),
    ("Co08", "Berlin", ["rag", "aws"]),
    ("Co09", "Berlin", ["rag", "aws"]),
    ("Co10", "Berlin", ["rag", "aws"]),
    ("Co11", "Berlin", ["rag", "aws"]),
    ("Co12", "San Francisco", ["rag"]),
    ("Co13", "San Francisco", ["rag"]),
    ("Co14", "San Francisco", ["rag"]),
    ("Co15", "San Francisco", ["rag"]),
]


@pytest.fixture
def wide(conn):
    for company, city, skills in RELATED_JOBS:
        add(
            conn,
            company,
            "AI Engineer",
            city,
            "greenhouse",
            ts(1),
            [(s, "required") for s in skills],
        )
    return conn


ALL = q.Filters(window="all", skill_ids=("python",))


def test_related_skills_counts_shares_and_lift(wide):
    r = q.related_skills(wide, ALL, NOW)
    assert (r["selected_count"], r["total"]) == (10, 20)
    by = {s["skill_id"]: s for s in r["skills"]}
    assert "python" not in by  # the selected skill is excluded
    assert "kubernetes" not in by  # 4 co-occurring jobs, under MIN_CO_JOBS
    assert set(by) == {"docker", "pytorch", "aws", "rag"}
    assert (by["docker"]["count"], by["docker"]["pct"], by["docker"]["base_pct"]) == (6, 60.0, 30.0)
    assert (by["pytorch"]["count"], by["pytorch"]["pct"], by["pytorch"]["base_pct"]) == (
        5,
        50.0,
        25.0,
    )
    assert (by["aws"]["count"], by["aws"]["pct"], by["aws"]["base_pct"]) == (5, 50.0, 50.0)
    assert (by["rag"]["count"], by["rag"]["pct"], by["rag"]["base_pct"]) == (5, 50.0, 75.0)
    # Returned by pct desc, then count desc: docker (60%) first, then the three at 50% by id.
    assert [s["skill_id"] for s in r["skills"]] == ["docker", "aws", "pytorch", "rag"]
    assert [s["pct"] for s in r["skills"]] == [60.0, 50.0, 50.0, 50.0]
    # lift from the counts, (count/10) / (base/20): it selects the rows, it does not order them.
    assert [s["lift"] for s in r["skills"]] == [2.0, 1.0, 2.0, 0.667]


def test_related_skills_leaves_out_a_skill_in_most_of_the_set(pair, monkeypatch):
    """HIR-80: a skill in more than BASELINE_CEILING of the whole set is no signal.

    pytorch is in 13 of the 15 jobs (87%), so next to python it reads 80% · vs 87%."""
    f = q.Filters(window="all", skill_ids=("python",))
    assert "pytorch" in {s["skill_id"] for s in q.related_skills(pair, f, NOW)["skills"]}
    monkeypatch.setattr(q, "BASELINE_CEILING", 0.75)
    r = q.related_skills(pair, f, NOW)
    assert {s["skill_id"] for s in r["skills"]} == {"docker"}
    assert (r["selected_count"], r["total"]) == (10, 15)  # the counts are untouched


def test_related_skills_keeps_a_skill_exactly_at_the_ceiling(wide):
    """rag is in 15 of the 20 jobs, exactly 75%: the ceiling is "more than", so it stays."""
    assert q.BASELINE_CEILING == 0.75
    by = {s["skill_id"]: s for s in q.related_skills(wide, ALL, NOW)["skills"]}
    assert by["rag"]["base_pct"] == 75.0


def test_related_skills_baseline_follows_the_filters(wide):
    f = q.Filters(window="all", skill_ids=("python",), cities=("Berlin",))
    r = q.related_skills(wide, f, NOW)
    assert (r["selected_count"], r["total"]) == (9, 15)  # Berlin only
    docker = next(s for s in r["skills"] if s["skill_id"] == "docker")
    freq = {s["skill_id"]: s for s in q.skill_frequency(wide, f, NOW)["skills"]}
    assert (
        docker["base_pct"] == freq["docker"]["pct"] == 40.0
    )  # the same filter set, not all 20 jobs
    unfiltered = next(
        s for s in q.related_skills(wide, ALL, NOW)["skills"] if s["skill_id"] == "docker"
    )
    assert unfiltered["base_pct"] == 30.0 and docker["base_pct"] != unfiltered["base_pct"]
    # aws is in 5 of python's jobs overall but only 4 of Berlin's: the threshold follows the filter too.
    assert "aws" not in {s["skill_id"] for s in r["skills"]}


def test_related_skills_caps_the_list_at_ten(wide):
    # Eight more skills, each in five of python's jobs and nowhere else: lift 2.0, count 5.
    # Plus "zz-six", in six of them: the same lift, a higher count, the last id of the lot.
    ids = [
        r[0]
        for r in wide.execute(
            "SELECT job_id FROM skill_mention WHERE skill_id='python' ORDER BY job_id LIMIT 6"
        )
    ]
    for skill, n_jobs in [(f"extra{n:02d}", 5) for n in range(8)] + [("zz-six", 6)]:
        for job_id in ids[:n_jobs]:
            wide.execute(
                "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
                " taxonomy_version, extractor_version) VALUES (?,?,?,?,?,?)",
                (job_id, skill, "required", "x", 3, "t"),
            )
    r = q.related_skills(wide, ALL, NOW)
    # Thirteen rows qualify. Eleven tie on lift at 2.0, so the selection's count tiebreak
    # decides the last slot: zz-six (6 jobs) is in and pytorch (5, but an earlier id) is out,
    # and aws (lift 1.0) and rag (0.667) never get close.
    assert len(r["skills"]) == 10
    assert [s["skill_id"] for s in r["skills"]] == ["docker", "zz-six"] + [
        f"extra{n:02d}" for n in range(8)
    ]
    assert [s["pct"] for s in r["skills"]] == [60.0, 60.0] + [50.0] * 8


def test_related_skills_needs_a_selected_skill_that_jobs_require(wide):
    assert q.related_skills(wide, q.Filters(window="all"), NOW) == {
        "selected_count": 0,
        "total": 20,
        "skills": [],
    }
    r = q.related_skills(wide, q.Filters(window="all", skill_ids=("nothing-asks-for-this",)), NOW)
    assert r == {"selected_count": 0, "total": 20, "skills": []}


# --- several skills at once, ANDed (HIR-75) ----------------------------------------------


def test_list_jobs_ands_the_selected_skills(conn):
    """Two skills means both, not either: only the job carrying each one is listed."""
    by_skills = lambda *ids: {
        j["company"] for j in q.list_jobs(conn, q.Filters(window="all", skill_ids=ids), NOW)["jobs"]
    }
    assert by_skills("python") == {"Acme", "Beta", "Gamma", "Epsilon"}
    assert by_skills("docker") == {"Beta"}
    assert by_skills("python", "docker") == {"Beta"}  # Beta alone has both
    assert by_skills("python", "rag") == {"Acme"}
    assert by_skills("docker", "rag") == set()  # no job has both
    assert by_skills("python", "rag", "aws") == set()  # aws is nice-to-have on Acme


def test_list_jobs_skill_set_follows_the_requirement_filter(conn):
    """ "Required + nice-to-have" widens an AND the same way it widens a single skill."""
    f = q.Filters(window="all", requirement="all", skill_ids=("python", "aws"))
    assert {j["company"] for j in q.list_jobs(conn, f, NOW)["jobs"]} == {"Acme", "Gamma"}
    strict = q.Filters(window="all", skill_ids=("python", "aws"))
    assert {j["company"] for j in q.list_jobs(conn, strict, NOW)["jobs"]} == {"Gamma"}


def test_list_jobs_and_semantics_on_the_wide_set(wide):
    f = q.Filters(window="all", skill_ids=("python", "docker"))
    got = {j["company"] for j in q.list_jobs(wide, f, NOW, limit=50)["jobs"]}
    assert got == {"Beta", "Co01", "Co02", "Co03", "Co04", "Co05"}
    both = q.list_jobs(wide, f, NOW, limit=50)["total"]
    python_only = q.list_jobs(wide, q.Filters(window="all", skill_ids=("python",)), NOW, limit=50)[
        "total"
    ]
    assert both == 6 < python_only == 10  # adding a skill can only narrow the list


# Fifteen jobs, built so the numbers for the pair (python, docker) are exact. Over the whole
# set: 10 require python, 8 require docker, 8 require both. Among those 8, pytorch is in 6
# (at or over MIN_CO_JOBS, so it survives); its baseline is 13 of the 15, over
# BASELINE_CEILING, so the fixture lifts the ceiling to keep the arithmetic in view.
PAIR_JOBS = (
    [("python", "docker", "pytorch")] * 6
    + [("python", "docker")] * 2
    + [("python", "pytorch")] * 2
    + [("pytorch",)] * 5
)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "BASELINE_CEILING", 1.0)
    c = db.connect(tmp_path / "pair.db")
    db.migrate(c)
    for n, skills in enumerate(PAIR_JOBS, start=1):
        add(
            c,
            f"Pa{n:02d}",
            "AI Engineer",
            "Berlin",
            "greenhouse",
            ts(1),
            [(s, "required") for s in skills],
        )
    return c


def test_related_skills_excludes_every_selected_skill(pair):
    one = q.related_skills(pair, q.Filters(window="all", skill_ids=("python",)), NOW)
    assert (one["selected_count"], one["total"]) == (10, 15)
    assert {s["skill_id"] for s in one["skills"]} == {"docker", "pytorch"}  # docker is a row...

    both = q.related_skills(pair, q.Filters(window="all", skill_ids=("python", "docker")), NOW)
    assert (both["selected_count"], both["total"]) == (8, 15)
    assert {s["skill_id"] for s in both["skills"]} == {"pytorch"}  # ...until it is selected
    row = both["skills"][0]
    assert (row["count"], row["pct"], row["base_pct"]) == (6, 75.0, 86.7)
    assert row["lift"] == 0.865  # (6/8) / (13/15), from the counts


def test_related_skills_conditional_set_is_the_jobs_requiring_all_of_them(pair):
    """`selected_count` is the AND, so it can only shrink as skills are added."""
    counts = [
        q.related_skills(pair, q.Filters(window="all", skill_ids=ids), NOW)["selected_count"]
        for ids in [("python",), ("python", "docker"), ("python", "docker", "pytorch")]
    ]
    assert counts == [10, 8, 6]
    # The baseline is the whole filter set either way, never the conditional one.
    assert {
        r["total"]
        for r in [
            q.related_skills(pair, q.Filters(window="all", skill_ids=ids), NOW)
            for ids in [("python",), ("python", "docker")]
        ]
    } == {15}


def test_related_skills_empty_list_distinguishes_pruned_from_no_such_jobs(wide):
    """The two empty answers the panel has to word differently."""
    # Six jobs require both, but nothing else reaches MIN_CO_JOBS among them: a pruned list.
    pruned = q.related_skills(wide, q.Filters(window="all", skill_ids=("python", "docker")), NOW)
    assert pruned["selected_count"] == 6 and pruned["skills"] == []
    # No job requires all of them: nothing to say anything about.
    none = q.related_skills(
        wide, q.Filters(window="all", skill_ids=("python", "nothing-asks-for-this")), NOW
    )
    assert none == {"selected_count": 0, "total": 20, "skills": []}


# --- posting-text search (HIR-67) -------------------------------------------------------


def test_fts_query_drops_null_characters():
    assert q.fts_query("a\x00b") == '"a" AND "b"'
    assert q.fts_query("\x00") == ""


def test_fts_query_sanitizes_what_a_person_typed():
    assert q.fts_query("langfuse") == '"langfuse"'
    assert q.fts_query("  on-call   rotation ") == '"on-call" AND "rotation"'
    # FTS5's own operators and syntax are literal words here, not query language.
    assert q.fts_query("python OR rust") == '"python" AND "OR" AND "rust"'
    assert q.fts_query('say "hello') == '"say" AND "hello"'
    assert q.fts_query("") == "" and q.fts_query('   "" ') == ""


def test_fts_query_drops_words_that_are_only_symbols():
    # HIR-840: a lone "&" or "/" has no letter or digit, so the index holds no token for
    # it and the quoted phrase matched no posting, emptying the whole search.
    assert q.fts_query("RAG & Python") == q.fts_query("RAG Python") == '"RAG" AND "Python"'
    assert q.fts_query("LLM / agents - + —") == '"LLM" AND "agents"'
    assert q.fts_query("&") == "" and q.fts_query(" / - _ ") == ""
    # A word with a letter or digit in it stays whole.
    assert q.fts_query("on-call c++ 3") == '"on-call" AND "c++" AND "3"'


def body(words: str) -> str:
    """A posting long enough to count, whose distinctive words are `words`."""
    return words + " We are hiring an engineer for our team in Berlin." * 12


def add_text(conn, company, text, when=None):
    p = Posting("paste", "", "", company, "AI Engineer", "Berlin", text)
    return ingest_one(conn, p, when or ts(1), require_city=False, trust_title=True).job_id


def companies(conn, **kw):
    return {j["company"] for j in q.list_jobs(conn, q.Filters(window="all", **kw), NOW)["jobs"]}


def test_text_search_finds_words_the_taxonomy_does_not_track(conn):
    add_text(conn, "Theta", body("You will join an on-call rotation. Office in München."))
    add_text(conn, "Iota", body("No on-call. Fully remote, founders still write code."))
    assert companies(conn, text="on-call") == {"Theta", "Iota"}
    # Several words mean AND: every one has to appear somewhere in the posting.
    assert companies(conn, text="on-call rotation") == {"Theta"}
    assert companies(conn, text="on-call founders") == {"Iota"}
    assert companies(conn, text="kubernetes") == set()
    # Diacritics are folded, so the index finds the city typed either way.
    assert companies(conn, text="munchen") == {"Theta"}
    assert companies(conn, text="München") == {"Theta"}
    # A symbol standing alone between words is ignored, not searched for (HIR-840).
    assert companies(conn, text="on-call & rotation") == {"Theta"}
    assert companies(conn, text="on-call / founders") == {"Iota"}


def test_company_title_search_matches_whole_words(conn):
    # HIR-664: "intern" found "Internationaler Versicherungsmakler". The box now matches
    # whole words only, in the company or the title, as one phrase, case ignored.
    add(
        conn,
        "Internationaler Versicherungsmakler GmbH",
        "Data Analyst",
        "Berlin",
        "greenhouse",
        ts(1),
        [],
        "mid",
    )
    add(
        conn,
        "Kappa",
        "Werkstudent/Intern (m/w/d) KI",
        "Berlin",
        "greenhouse",
        ts(1),
        [],
        "junior",
    )
    add(conn, "Lambda", "Internal Tools Engineer", "Berlin", "greenhouse", ts(1), [], "mid")

    def found(typed):
        return {
            j["company"]
            for j in q.list_jobs(conn, q.Filters(window="all", query=typed), NOW)["jobs"]
        }

    assert found("intern") == {"Kappa"}
    assert found("INTERN") == {"Kappa"}
    assert found("internationaler") == {"Internationaler Versicherungsmakler GmbH"}
    assert found("ml eng") == set()  # a word cut short no longer matches
    assert found("ml  engineer") == {"Beta"}  # one phrase; extra spaces between words are fine
    assert found("tools engineer") == {"Lambda"}
    assert found("acme") == {"Acme"}
    # The count beside the list agrees with the list.
    assert q.text_counts(conn, q.Filters(window="all", query="intern"), NOW)["total"] == 1


def test_has_words_edges():
    assert q.has_words("Intern (m/w/d)", "intern")
    assert q.has_words("Werkstudent/Intern", "intern")
    assert not q.has_words("Internationaler", "intern")
    assert not q.has_words("Praktikant", "praktikum")
    assert q.has_words("Senior C++ Engineer", "c++")
    assert q.has_words("Münchner Rück", "münchner")
    assert not q.has_words(None, "intern")
    assert not q.has_words("Intern", "   ")


def test_text_search_is_separate_from_the_company_title_search(conn):
    # "Theta" is in Iota's posting text but is not its company; `query` and `text` stay distinct.
    add_text(conn, "Theta", body("Theta runs a rotation, on-call, every third week."))
    add_text(conn, "Iota", body("We spun out of Theta. No on-call here."))
    assert companies(conn, query="theta") == {"Theta"}
    assert companies(conn, text="theta") == {"Theta", "Iota"}
    assert companies(conn, query="iota", text="theta") == {"Iota"}
    # An empty or punctuation-only search is no filter at all, as with `query`.
    assert len(companies(conn, text="  ")) == 7
    r = q.list_jobs(conn, q.Filters(window="all", text="on-call"), NOW)
    assert r["total"] == 2  # the count the UI shows is the filtered count


def test_text_index_follows_the_job_row(conn):
    jid = add_text(conn, "Theta", body("Langfuse and Phoenix for tracing."))
    assert companies(conn, text="langfuse") == {"Theta"}
    # Re-transcribing or re-fetching a posting replaces its text; the index follows.
    conn.execute(
        "UPDATE job SET description_text=? WHERE id=?", (body("Braintrust for tracing."), jid)
    )
    assert companies(conn, text="langfuse") == set()
    assert companies(conn, text="braintrust") == {"Theta"}
    # Every poll touches last_seen on every live job; that must not disturb the index.
    conn.execute("UPDATE job SET last_seen=? WHERE id=?", (ts(0), jid))
    assert companies(conn, text="braintrust") == {"Theta"}
    conn.execute("DELETE FROM job WHERE id=?", (jid,))
    assert companies(conn, text="braintrust") == set()


def test_text_index_is_backfilled_for_jobs_stored_before_the_migration(tmp_path):
    """The migration indexes what is already stored, so search is not blind to old jobs."""
    c = db.connect(tmp_path / "pre.db")
    c.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
    # The database as it looked one migration before the full-text index.
    for p in sorted(p for p in db.MIGRATIONS_DIR.glob("*.sql") if int(p.name[:3]) < 14):
        c.executescript(p.read_text())
        c.execute("INSERT INTO schema_migrations (version) VALUES (?)", (int(p.name[:3]),))
    c.commit()
    # Inserted directly rather than through ingest_one: ingest writes every column the
    # current schema has (family, from 017), and this database is deliberately behind.
    c.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text,"
        " first_seen, last_seen) VALUES ('Theta', 'AI Engineer', 'ai engineer', 'Berlin',"
        " 'Berlin', ?, ?, ?)",
        (body("An on-call rotation."), ts(1), ts(1)),
    )
    c.commit()
    assert not c.execute("SELECT name FROM sqlite_master WHERE name='job_fts'").fetchall()
    # Every migration from 14 on, in order: 14 is the index itself, and the later ones must
    # apply cleanly on top of it. Derived from the directory so a new migration does not need
    # this number edited — the test is about the backfill, not about how many migrations exist.
    expected = sorted(
        int(p.name[:3]) for p in db.MIGRATIONS_DIR.glob("*.sql") if int(p.name[:3]) >= 14
    )
    assert db.migrate(c) == expected
    assert companies(c, text="on-call") == {"Theta"}


# --- job family filter (HIR-186) --------------------------------------------------------


def test_family_filter_narrows_the_job_set(conn):
    """The families tuple is an OR, like seniorities: () means every family."""
    add(
        conn,
        "Theta",
        "Senior Data Scientist",
        "Berlin",
        "greenhouse",
        ts(1),
        [("python", "required")],
        "senior",
    )
    assert companies(conn) == {"Acme", "Beta", "Gamma", "Delta", "Epsilon", "Theta"}
    assert companies(conn, families=("data-scientist",)) == {"Theta"}
    assert companies(conn, families=("ml-engineer",)) == {"Beta"}
    assert companies(conn, families=("data-scientist", "ml-engineer")) == {"Theta", "Beta"}
    assert companies(conn, families=("research",)) == set()


def test_family_filter_narrows_the_chart(conn):
    add(
        conn,
        "Theta",
        "Senior Data Scientist",
        "Berlin",
        "greenhouse",
        ts(1),
        [("docker", "required")],
        "senior",
    )
    all_fams = q.skill_frequency(conn, q.Filters(window="all"), NOW)
    only_ds = q.skill_frequency(conn, q.Filters(window="all", families=("data-scientist",)), NOW)
    assert only_ds["total"] == 1 and all_fams["total"] == 6
    assert [s["skill_id"] for s in only_ds["skills"]] == ["docker"]


def test_family_filter_combines_with_city_and_seniority(conn):
    add(
        conn,
        "Theta",
        "Senior Data Scientist",
        "San Francisco",
        "greenhouse",
        ts(1),
        [("python", "required")],
        "senior",
    )
    assert companies(conn, families=("data-scientist",), cities=("Berlin",)) == set()
    assert companies(conn, families=("data-scientist",), cities=("San Francisco",)) == {"Theta"}
    assert companies(conn, families=("data-scientist",), seniorities=("junior",)) == set()


def test_stats_counts_open_jobs_per_family(conn):
    add(conn, "Theta", "MLOps Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])
    s = q.stats(conn, NOW, skills_tracked=143)
    # Open: Acme, Gamma, Delta (all ai-engineer) and Theta. Beta (ml-engineer) is closed,
    # so a family with no open job is simply absent, as cities are.
    assert s["open_by_family"] == {"ai-engineer": 3, "ml-platform": 1}
    assert sum(s["open_by_family"].values()) == s["open"]


def test_the_job_list_reports_each_job_family(conn):
    jobs = {
        j["company"]: j["family"] for j in q.list_jobs(conn, q.Filters(window="all"), NOW)["jobs"]
    }
    assert jobs["Acme"] == "ai-engineer" and jobs["Beta"] == "ml-engineer"
    acme = conn.execute("SELECT id FROM job WHERE company='Acme'").fetchone()[0]
    assert q.job_detail(conn, acme, NOW)["family"] == "ai-engineer"


# --- how much work the chart's request does (HIR-372) -----------------------------------


def _berlin_vs_munich(tmp_path, name, skills_per_other_job):
    """A database with one Berlin job listing python and 60 Munich jobs that each list
    `skills_per_other_job` skills."""
    c = db.connect(tmp_path / name)
    db.migrate(c)
    names = [f"skill{i}" for i in range(skills_per_other_job)]
    add(c, "Acme", "AI Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])
    for i in range(60):
        add(
            c,
            f"Co{i}",
            f"AI Engineer {i}",
            "Munich",
            "greenhouse",
            ts(1),
            [(s, "required") for s in names],
        )
    return c


def _steps(c, call):
    """(what `call(c)` returned, SQLite's own step count while it ran)."""
    steps = [0]
    c.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1) or 0, 10)
    result = call(c)
    c.set_progress_handler(None, 0)
    return result, steps[0]


def _chart_work(tmp_path, name, skills_per_other_job):
    """SQLite's own step count for the Berlin chart, with 60 Munich jobs in the database
    that each list `skills_per_other_job` skills."""
    c = _berlin_vs_munich(tmp_path, name, skills_per_other_job)
    r, steps = _steps(c, lambda c: q.skill_frequency(c, q.Filters(cities=("Berlin",)), NOW))
    assert (r["total"], [(s["skill_id"], s["count"]) for s in r["skills"]]) == (1, [("python", 1)])
    return steps


def test_the_chart_reads_only_the_skills_of_the_jobs_it_counts(tmp_path):
    # The chart's request is made by every page. It used to walk every stored skill mention
    # and re-check the job's filters for each one, so its cost grew with everything stored,
    # and on 19 Nov the server took over 15 seconds to answer it just after a release
    # (HIR-372). Jobs outside the filter may cost a look each; their skills must cost nothing.
    few, many = _chart_work(tmp_path, "few.db", 1), _chart_work(tmp_path, "many.db", 15)
    assert many <= few * 1.5, (few, many)


def _related_work(tmp_path, name, skills_per_other_job):
    """SQLite's step count for the related-skills panel on python in Berlin."""
    c = _berlin_vs_munich(tmp_path, name, skills_per_other_job)
    r, steps = _steps(
        c, lambda c: q.related_skills(c, q.Filters(cities=("Berlin",), skill_ids=("python",)), NOW)
    )
    assert (r["total"], r["selected_count"]) == (1, 1)
    return steps


def test_the_related_skills_panel_reads_only_the_skills_of_the_jobs_it_counts(tmp_path):
    # The same wasted work the chart did (HIR-372), in the request behind the panel shown
    # when a visitor picks a skill (HIR-378): skills of jobs outside the filter cost nothing.
    few, many = _related_work(tmp_path, "few.db", 1), _related_work(tmp_path, "many.db", 15)
    assert many <= few * 1.5, (few, many)


def _rising_work(tmp_path, name, skills_per_other_job):
    """SQLite's step count for "what's rising" in Berlin."""
    c = _berlin_vs_munich(tmp_path, name, skills_per_other_job)
    r, steps = _steps(
        c,
        lambda c: q.rising_skills(
            c, q.Filters(cities=("Berlin",)), NOW, {}, collecting_since={"Berlin": "2000-01-01"}
        ),
    )
    assert r["current"]["open_jobs"] == 1
    return steps


def test_whats_rising_reads_only_the_skills_of_the_jobs_it_counts(tmp_path):
    # As above, for the two periods "what's rising" compares (HIR-378).
    few, many = _rising_work(tmp_path, "few.db", 1), _rising_work(tmp_path, "many.db", 15)
    assert many <= few * 1.5, (few, many)


# --- rules mutation testing found untested (HIR-583) ------------------------------------


@pytest.mark.parametrize(
    "field, value, column, stored",
    [
        ("german", "required", "german", "required"),
        ("degree", "required", "degree", "bachelor"),
        ("production", "required", "production", "required"),
    ],
)
def test_german_degree_and_production_filters_built_by_make_filters_reach_the_job_list(
    conn, field, value, column, stored
):
    """The dashboard and the assistant tools build their filters through make_filters; if
    it dropped one of these three, the filter would be silently ignored."""
    hit = add(conn, "Hit", "AI Engineer", "Berlin", "paste", ts(0), [("python", "required")])
    conn.execute("UPDATE job SET german=NULL, degree=NULL, production=NULL")
    conn.execute(
        f"UPDATE job SET {column}=?, degree_requirement='required', degree_or_equivalent=0 WHERE id=?",
        (stored, hit),
    )
    filters = q.make_filters(set(), window="all", **{field: value})
    assert getattr(filters, field) == value
    assert [j["id"] for j in q.list_jobs(conn, filters, NOW)["jobs"]] == [hit]
    assert q.list_jobs(conn, q.make_filters(set(), window="all"), NOW)["total"] == 6


def test_a_job_in_an_unlaunched_city_is_shown_under_its_first_public_place(conn, monkeypatch):
    """A job filed under a city that is not public yet must never name that city to the
    public: the list and its page show its first public place instead. Tools behind the
    site, which may see unlaunched places, show the job's own city."""
    from app import scope

    jid = add(conn, "Iota", "AI Engineer", "Munich", "paste", ts(0), [("python", "required")])
    conn.execute("UPDATE job SET city='Munich' WHERE id=?", (jid,))
    conn.executemany(
        "INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)",
        [(jid, "Munich"), (jid, "Hamburg"), (jid, "Berlin")],
    )
    monkeypatch.setitem(scope.PLACE_STATE, "Munich", scope.INCUBATING)
    shown = {j["id"]: j for j in q.list_jobs(conn, q.Filters(window="all"), NOW, limit=100)["jobs"]}
    assert shown[jid]["city"] == "Berlin" and shown[jid]["places"] == ["Berlin", "Hamburg"]
    assert q.job_detail(conn, jid, NOW)["city"] == "Berlin"
    behind = {
        j["id"]: j
        for j in q.list_jobs(
            conn, q.Filters(window="all"), NOW, limit=100, include_incubating=True
        )["jobs"]
    }
    assert behind[jid]["city"] == "Munich"
    assert q.job_detail(conn, jid, NOW, include_incubating=True)["city"] == "Munich"
    # A job in a public city keeps its own city for everyone.
    acme = conn.execute("SELECT id FROM job WHERE company='Acme'").fetchone()[0]
    assert shown[acme]["city"] == "Berlin" and q.job_detail(conn, acme, NOW)["city"] == "Berlin"


def test_only_a_short_job_is_marked_as_a_fragment_on_its_page(conn):
    p = Posting(
        "screenshot", "", "", "Theta", "AI Engineer", "Berlin", "Theta AI Engineer. Python."
    )
    short = ingest_one(conn, p, ts(1), require_city=False, trust_title=True).job_id
    store_extraction(
        conn,
        short,
        Extraction(
            mentions=[Mention("python", "required", "Python")],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    full = conn.execute("SELECT id FROM job WHERE company='Acme'").fetchone()[0]
    assert q.job_detail(conn, short, NOW)["too_short"] is True
    assert q.job_detail(conn, full, NOW)["too_short"] is False


def test_the_job_page_says_whether_a_screenshot_is_stored(conn):
    jid = conn.execute("SELECT id FROM job WHERE company='Acme'").fetchone()[0]
    assert q.job_detail(conn, jid, NOW)["has_screenshot"] is False
    conn.execute(
        "INSERT INTO screenshot (job_id, sha256, media_type, bytes) VALUES (?, 'x', 'image/png', x'00')",
        (jid,),
    )
    assert q.job_detail(conn, jid, NOW)["has_screenshot"] is True


def test_not_stated_seniority_keeps_jobs_that_name_no_level(conn):
    """HIR-671: the city page's "Not stated" option is the jobs whose posting names no level,
    and it combines with levels as "any of these". Berlin, every window: Acme mid, Beta
    senior, Delta junior, Epsilon no level."""
    berlin = dict(cities=("Berlin",), window="all")
    names = lambda seniorities: sorted(  # noqa: E731
        j["company"]
        for j in q.list_jobs(conn, q.Filters(seniorities=seniorities, **berlin), NOW)["jobs"]
    )
    assert names(("unstated",)) == ["Epsilon"]
    assert names(("junior", "mid", "unstated")) == ["Acme", "Delta", "Epsilon"]
    assert names(("junior", "mid")) == ["Acme", "Delta"]
    # the chart reads the same clause
    assert (
        q.skill_frequency(conn, q.Filters(seniorities=("unstated",), **berlin), NOW)["total"] == 1
    )


def test_make_filters_accepts_not_stated_but_no_other_made_up_level():
    f = q.make_filters({}, seniorities=["junior", "unstated"])
    assert f.seniorities == ("junior", "unstated")
    with pytest.raises(ValueError, match="bad seniority"):
        q.make_filters({}, seniorities=["lead"])


def test_option_counts_say_what_each_choice_would_leave(conn):
    """HIR-671: "98 of 143 jobs" and the number beside each menu option. An option's number
    is the list's count with only that menu changed; `all` clears every menu but keeps the
    city."""
    f = q.Filters(cities=("Berlin",), seniorities=("junior", "mid"), window="all")
    r = q.option_counts(conn, f, NOW)
    assert r["total"] == q.list_jobs(conn, f, NOW)["total"] == 2  # Acme, Delta
    # currently open Berlin jobs: "show all" resets the menus back to the default open window (HIR-1316)
    assert (
        r["all"]
        == q.list_jobs(conn, q.Filters(cities=("Berlin",), window="open"), NOW)["total"]
        == 2
    )
    assert r["options"]["seniorities"] == {
        "intern": 0,
        "junior": 1,
        "mid": 1,
        "senior": 1,
        "unstated": 1,
    }
    assert r["options"]["window"] == {"open": 2, "30d": 2, "90d": 2, "all": 2}
    assert r["options"]["german"] == {"any": 2, "not_required": 2}
    assert set(r["options"]["degree"]) == set(q.DEGREE_FILTERS)
    assert set(r["options"]["production"]) == set(q.PRODUCTION_FILTERS)
    # every Berlin job in every window, whatever the level
    assert (
        q.option_counts(
            conn, q.Filters(cities=("Berlin",), window="all", seniorities=("senior",)), NOW
        )["options"]["window"]["all"]
        == 1
    )


@pytest.mark.parametrize(
    "f",
    [
        q.Filters(),
        q.Filters(window="all", seniorities=("junior", "unstated"), german="not_required"),
        q.Filters(window="30d", degree="open", production="none", families=("ai-engineer",)),
        q.Filters(window="all", skill_ids=("python",), text="posting"),
        q.Filters(window="open", query="Acme", text="no such words"),
    ],
    ids=["defaults", "level and German", "degree and production", "skill and text", "no match"],
)
def test_every_menu_number_is_the_lists_total_worked_out_in_at_most_two_passes(conn, f):
    """HIR-950: 20 separate counts made the first visitor wait. One pass now gives them all
    (a second when a posting-text search is on), and each is still what the list would hold."""
    listed = lambda **menus: q.list_jobs(conn, q.replace(f, **menus), NOW)["total"]  # noqa: E731
    statements = []
    conn.set_trace_callback(statements.append)
    r = q.option_counts(conn, f, NOW)
    conn.set_trace_callback(None)
    assert sum(sql.count("FROM job j") for sql in statements) == (2 if f.text else 1)
    assert r["total"] == listed()
    assert r["all"] == listed(
        seniorities=(), german="any", degree="any", production="any", window="open", text=""
    )
    for menu, numbers in r["options"].items():
        for option, n in numbers.items():
            value = (option,) if menu == "seniorities" else option
            assert n == listed(**{menu: value}), (menu, option)


def test_the_city_pickers_numbers_are_what_the_list_holds_in_each_place(conn):
    """HIR-833: "Frankfurt 72" in the picker over a list of 82 jobs. The picker counted open
    jobs only and ignored the page's filters; the list holds every job, open or not, and
    follows them. Each place's number is now the list's total for that place, and a job
    posted for two German cities is one job under "All of Germany", not two."""
    add(
        conn,
        "jupus",
        "Senior Applied AI Engineer",
        "Berlin; Munich",
        "ashby",
        ts(0),
        [("python", "required")],
        "senior",
    )
    for f in (
        q.Filters(window="all"),
        q.Filters(window="all", seniorities=("senior",)),
        q.Filters(window="all", skill_ids=("python",), text="posting"),
        q.Filters(window="open"),
    ):
        r = q.place_counts(conn, q.replace(f, cities=("Berlin", "Munich")), NOW)
        for place in ("Berlin", "Munich", "San Francisco"):
            listed = q.list_jobs(conn, q.replace(f, cities=(place,)), NOW)["total"]
            assert r["by_place"].get(place, 0) == listed, (f, place)
        both = q.list_jobs(conn, q.replace(f, cities=("Berlin", "Munich")), NOW)["total"]
        assert r["total"] == both
    r = q.place_counts(conn, q.Filters(window="all", cities=("Berlin", "Munich")), NOW)
    # the old picker added the cities up: one job in both read as two
    assert r["by_place"]["Munich"] == 1
    assert r["total"] == r["by_place"]["Berlin"] < r["by_place"]["Berlin"] + r["by_place"]["Munich"]


def test_counts_with_a_company_search_work_on_a_fresh_connection(conn, tmp_path):
    """The counts endpoint failed with "no such function: hr_has_words" when the company/title
    box was filled: option_counts and city_split never registered the word-match function."""
    fresh = db.connect(tmp_path / "t.db")
    f = q.Filters(cities=("Berlin",), window="all", query="Acme")
    assert q.option_counts(fresh, f, NOW)["total"] == 1
    fresh2 = db.connect(tmp_path / "t.db")
    assert q.city_split(fresh2, f, NOW)["by_city"] == {"Berlin": 1}


# --- the profile drawer's suggested skills (HIR-672) ------------------------------------


@pytest.fixture
def bare(tmp_path):
    c = db.connect(tmp_path / "bare.db")
    db.migrate(c)
    return c


def test_skills_together_counts_every_pair_beside_the_most_asked(bare, monkeypatch):
    """The pool is the most-asked skills; each pool skill carries the jobs it shares with
    every other skill. With "required", a nice-to-have mention counts on neither side."""
    jobs = [
        ("A1", ["python", "docker", "rag"]),
        ("A2", ["python", "docker"]),
        ("A3", ["python", "aws"]),
        ("A4", ["aws", "rag"]),
    ]
    for company, skills in jobs:
        add(
            bare,
            company,
            "AI Engineer",
            "Berlin",
            "greenhouse",
            ts(1),
            [(s, "required") for s in skills],
        )
    add(
        bare,
        "N1",
        "AI Engineer",
        "Berlin",
        "greenhouse",
        ts(1),
        [("python", "required"), ("docker", "nice_to_have")],
    )
    monkeypatch.setattr(q, "SUGGEST_POOL", 3)

    r = q.skills_together(bare, q.Filters(window="all", requirement="required"), NOW)
    assert r["total"] == 5
    # The three most-asked, count desc then id: python 4, aws 2, docker 2 (rag 2 is cut by id).
    assert [(s["skill_id"], s["count"]) for s in r["skills"]] == [
        ("python", 4),
        ("aws", 2),
        ("docker", 2),
    ]
    assert r["together"]["python"] == {
        "docker": 2,
        "rag": 1,
        "aws": 1,
    }  # N1's docker is nice-to-have
    assert r["together"]["docker"] == {"python": 2, "rag": 1}
    assert r["together"]["aws"] == {"python": 1, "rag": 1}
    # Any mention: N1's nice-to-have docker now pairs with python.
    r = q.skills_together(bare, q.Filters(window="all", requirement="all"), NOW)
    assert r["together"]["python"]["docker"] == 3


def test_skills_together_with_no_jobs_is_empty(bare):
    r = q.skills_together(bare, q.Filters(window="all"), NOW)
    assert r == {"total": 0, "skills": [], "together": {}}


# HIR-712: a job's posting text sits in the middle of its row, and every filter column
# added since sits after it, so a query that reads the row reads the posting text. The
# Skill demand chart, the filter counts and the header did that for every job, several
# times per request; on the live server the chart came after 15 s and the robot visitor
# rolled a deploy back. Their job filters are answered from one index (migration 041), and
# each per-city count walks the jobs first. Any read of the job table here must come from
# a covering index, which holds the filter columns and never the posting text. The one
# exception is a lookup on one of the narrow "is it required" indexes (`NARROW_INDEXES`),
# which reads only the few jobs that ask for German, a degree or production experience.
# A scan of the rows, a family lookup, or a row fetched by id in a join reads them all.
NARROW_INDEXES = ("job_german", "job_degree", "job_production", "job_extracted_version")


def _reads_job_rows(step: str) -> bool:
    if not (step == "SCAN j" or step.startswith(("SCAN j ", "SEARCH j "))):
        return False
    if "USING COVERING INDEX" in step:
        return False
    # Narrow only for one version: as a range it is every job the model has read (HIR-1013).
    if "job_extracted_version (extracted_version>" in step:
        return True
    return not any(step.startswith(f"SEARCH j USING INDEX {name} (") for name in NARROW_INDEXES)


def _job_row_reads(conn, run) -> list[str]:
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        run()
    finally:
        conn.set_trace_callback(None)
    bad = []
    for sql in statements:
        for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}"):
            if _reads_job_rows(row[3]):
                bad.append(f"{row[3]}: {sql[:120]}")
    return bad


@pytest.mark.parametrize(
    "f",
    [
        q.Filters(),
        q.Filters(families=("ai-engineer",)),
        q.Filters(cities=("Berlin",), families=("ai-engineer",)),
        q.Filters(cities=("Berlin",), requirement="all", window="all", seniorities=("mid",)),
        q.Filters(german="not_required", degree="open", production="required", window="30d"),
    ],
    ids=["every city", "family", "city and family", "all time, a level", "every menu"],
)
def test_the_chart_and_the_counts_never_read_a_jobs_posting_text(conn, f):
    reads = _job_row_reads(
        conn,
        lambda: (
            q.skill_frequency(conn, f, NOW),
            q.city_totals(conn, f, NOW),
            q.option_counts(conn, f, NOW),
            q.place_counts(conn, f, NOW),
            q.related_skills(conn, q.replace(f, skill_ids=("python",)), NOW),
        ),
    )
    assert reads == [], "\n".join(reads)


@pytest.mark.parametrize("answer", [q.skill_frequency, q.related_skills, q.skills_together])
def test_each_skill_answer_reads_the_jobs_and_their_skills_once(conn, answer):
    """HIR-1013: the chart, the related-skills panel and the drawer's suggestions picked the
    jobs three or four times each, and that was most of what a busy server spent on them."""
    statements = []
    conn.set_trace_callback(statements.append)
    r = answer(conn, q.Filters(window="all", skill_ids=("python",)), NOW)
    conn.set_trace_callback(None)
    assert r["total"]
    assert sum(sql.count("FROM job j") for sql in statements) == 1
    assert sum(sql.count("JOIN skill_mention") for sql in statements) == 1


def test_the_headers_counts_never_read_a_jobs_posting_text(conn):
    reads = _job_row_reads(conn, lambda: q.stats(conn, NOW, skills_tracked=3))
    assert reads == [], "\n".join(reads)


def test_jobs_the_model_has_not_read_yet_stay_out_of_the_chart_but_in_the_list(tmp_path):
    """HIR-914: a posting stored but not yet read has no skills because nobody looked yet.
    Counted in the chart's denominator, it pulled every skill's share down after each
    collection (4 read Berlin jobs all asking for Python: 100%; plus 4 unread: 50%), and
    being recent it pushed every skill toward "falling" in What's rising."""
    from app import skill_tree

    c = db.connect(tmp_path / "unread.db")
    db.migrate(c)
    for i in range(4):
        add(c, f"Read{i}", "AI Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])
    f = q.Filters(cities=("Berlin",), window="all")
    assert q.skill_frequency(c, f, NOW)["skills"][0]["pct"] == 100.0
    for i in range(4):
        p = Posting(
            "greenhouse",
            f"gh-unread-{i}",
            "",
            f"Unread{i}",
            "AI Engineer",
            "Berlin",
            "Fresh posting body. " * 40,
        )
        ingest_one(c, p, ts(0), require_city=False, trust_title=True)

    freq = q.skill_frequency(c, f, NOW)
    assert freq["total"] == 4 and freq["skills"][0]["pct"] == 100.0  # not 8 and 50%
    assert q.city_totals(c, f, NOW) == {"Berlin": 4}
    assert skill_tree.fetch_jobs(c, f, NOW)[0] == 4
    total, counts = q._open_during(c, f, ts(14), NOW)
    assert total == 4 and counts["python"] == 4
    # The job list still shows them, marked unread (HIR-484).
    listed = q.list_jobs(c, f, NOW)
    assert listed["total"] == 8
    assert sum(1 for j in listed["jobs"] if not j["read"]) == 4


def test_jobs_queued_for_reread_stay_in_charts_while_never_read_and_legacy_stay_out(tmp_path):
    """HIR-1082: a repair that clears extracted_version to queue a job for a second reading
    leaves read_version and the stored skills intact, so the job must stay in the skill
    charts and assistant skill answers until the new reading lands. A never-read job
    (both stamps NULL) and any legacy job must stay out."""
    from app import full_text, repair, skill_tree

    c = db.connect(tmp_path / "reread.db")
    db.migrate(c)
    # 4 read Berlin jobs all asking for Python (and RAG on 2 so related_skills has signal).
    j_repair = add(
        c,
        "Placeholder",
        "AI Engineer at Acme Corp",
        "Berlin",
        "greenhouse",
        ts(1),
        [("python", "required")],
    )
    # Blank the company as a pre-fix stored posting could have, so repair_companies acts on it.
    c.execute("UPDATE job SET company = '' WHERE id = ?", (j_repair,))
    j_text = add(c, "Beta", "AI Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])
    add(c, "Gamma", "AI Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])
    add(c, "Delta", "AI Engineer", "Berlin", "greenhouse", ts(1), [("python", "required")])

    f = q.Filters(cities=("Berlin",), window="all")
    assert q.skill_frequency(c, f, NOW)["total"] == 4

    # 1. Real repair_companies resolves company from the stored title tail and rewrites title,
    #    clearing extracted_version to queue a re-read while keeping read_version and skills.
    lines = repair.repair_companies(c, fetch_page=lambda _url: "")
    assert len(lines) == 1 and lines[0].company == "Acme Corp"
    row = c.execute(
        "SELECT extracted_version, read_version FROM job WHERE id = ?", (j_repair,)
    ).fetchone()
    assert row["extracted_version"] is None and row["read_version"] == "t"

    freq = q.skill_frequency(c, f, NOW)
    assert freq["total"] == 4 and freq["skills"][0]["count"] == 4
    assert freq["skills"][0]["pct"] == 100.0
    assert q.city_totals(c, f, NOW) == {"Berlin": 4}
    assert q.related_skills(c, q.replace(f, skill_ids=("python",)), NOW)["total"] == 4
    assert q.skills_together(c, f, NOW)["total"] == 4
    assert skill_tree.fetch_jobs(c, f, NOW)[0] == 4
    total, counts = q._open_during(c, f, ts(14), NOW)
    assert total == 4 and counts["python"] == 4

    # 2. Real full_text._set_text also clears extracted_version while keeping read_version.
    old_text = c.execute("SELECT description_text FROM job WHERE id = ?", (j_text,)).fetchone()[0]
    assert full_text._set_text(c, j_text, old_text, "Full posting body with python. " * 25)
    row = c.execute(
        "SELECT extracted_version, read_version FROM job WHERE id = ?", (j_text,)
    ).fetchone()
    assert row["extracted_version"] is None and row["read_version"] == "t"
    freq = q.skill_frequency(c, f, NOW)
    assert freq["total"] == 4 and freq["skills"][0]["count"] == 4

    # 3. A never-read job (extracted_version IS NULL AND read_version IS NULL) stays out.
    p_unread = Posting(
        "greenhouse",
        "gh-never-read",
        "",
        "UnreadCo",
        "AI Engineer",
        "Berlin",
        "Fresh posting body. " * 40,
    )
    ingest_one(c, p_unread, ts(0), require_city=False, trust_title=True)

    # 4. Legacy jobs stay out (both fully legacy and queued-with-legacy-read_version).
    j_legacy_both = add(
        c, "LegacyBoth", "AI Engineer", "Berlin", "paste", ts(1), [("python", "required")]
    )
    c.execute(
        "UPDATE job SET extracted_version = 'legacy', read_version = 'legacy' WHERE id = ?",
        (j_legacy_both,),
    )
    j_legacy_read = add(
        c, "LegacyRead", "AI Engineer", "Berlin", "paste", ts(1), [("python", "required")]
    )
    c.execute(
        "UPDATE job SET extracted_version = NULL, read_version = 'legacy' WHERE id = ?",
        (j_legacy_read,),
    )

    freq = q.skill_frequency(c, f, NOW)
    assert freq["total"] == 4 and freq["skills"][0]["count"] == 4
    assert freq["skills"][0]["pct"] == 100.0
    assert q.city_totals(c, f, NOW) == {"Berlin": 4}
    assert skill_tree.fetch_jobs(c, f, NOW)[0] == 4


def test_hir_532_apply_url_prefers_unflagged_link_and_keeps_only_flagged():
    flagged_board = {
        "source": "ashby",
        "url": "https://jobs.ashbyhq.com/co/wrong-role",
        "first_seen": "2026-12-01T00:00:00Z",
        "last_seen": "2026-12-20T00:00:00Z",
        "folded": 0,
        "link_mismatch": 1,
    }
    good_jsearch = {
        "source": "jsearch",
        "url": "https://co.example/jobs/ai-engineer",
        "first_seen": "2026-12-01T00:00:00Z",
        "last_seen": "2026-12-05T00:00:00Z",
        "folded": 0,
        "link_mismatch": 0,
    }
    assert q.apply_url([flagged_board, good_jsearch]) == good_jsearch["url"]
    assert q.apply_url([flagged_board]) == flagged_board["url"]


def test_hir_532_job_detail_and_list_jobs_prefer_unflagged_link(tmp_path):
    c = db.connect(tmp_path / "hir532.db")
    db.migrate(c)
    jid = add(c, "Acme", "AI Engineer", "Berlin", "jsearch", ts(10), [("python", "required")])
    c.execute(
        "UPDATE job_source SET url = ?, link_mismatch = 0 WHERE job_id = ?",
        ("https://acme.example/ai-engineer", jid),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen, link_mismatch)"
        " VALUES (?, 'ashby', 'bad1', 'https://jobs.ashbyhq.com/acme/plastics', ?, ?, 1)",
        (jid, ts(9), ts(1)),
    )
    c.commit()
    detail = q.job_detail(c, jid, NOW)
    assert detail["apply_url"] == "https://acme.example/ai-engineer"
    assert all("link_mismatch" not in s for s in detail["sources"])
    listed = q.list_jobs(c, q.Filters(cities=("Berlin",)), NOW)
    assert listed["jobs"][0]["apply_url"] == "https://acme.example/ai-engineer"
