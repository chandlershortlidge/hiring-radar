"""Tests for HIR-241: 'intern' seniority level end-to-end across extractor, rules, DB, API, MCP, and evals."""

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import (
    account_data,
    api,
    db,
    evaluation,
    extract,
    flags,
    invariants,
    mcp_server,
    pipeline,
    queries,
    seniority,
)
from app.extract import Extraction, Mention, Seniority
from app.ingest import ingest_one
from app.sources import Posting
from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent


# --- 1. Extractor schema, prompt, and parser ------------------------------------------------


def test_seniority_levels_put_intern_before_junior():
    assert extract.SENIORITY_LEVELS == ("intern", "junior", "mid", "senior")
    assert queries.SENIORITIES == ("intern", "junior", "mid", "senior")
    assert account_data.LEVELS == ("intern", "junior", "mid", "senior")


def test_prompt_and_labeling_guide_define_intern_and_stated_only_rule():
    flat = " ".join(extract.PRINCIPLES.split())
    guide = " ".join((ROOT / "evals" / "LABELING.md").read_text().split())
    for text in (flat, guide):
        assert "Praktikum" in text
        assert "Pflichtpraktikum" in text
        assert "Werkstudent" in text
        assert "working student" in text
        assert "workingstudent" in text
        assert "trainee" in text.lower()
        assert "only ever" in text.lower()
    # LABELING.md has concrete Praktikum and Werkstudent examples.
    assert "Example (Praktikum)" in guide
    assert "Example (Werkstudent)" in guide


def test_parse_seniority_accepts_stated_intern_and_rejects_inferred_intern():
    jd = "AI Engineering - Workingstudent. Build Python agents. 0-1 years experience."
    assert extract.parse_seniority(
        {
            "seniority": "intern",
            "seniority_basis": "stated",
            "seniority_signal": "AI Engineering - Workingstudent",
        },
        jd,
    ) == Seniority("intern", "stated", "AI Engineering - Workingstudent")
    # Intern is only ever stated, never inferred.
    assert (
        extract.parse_seniority(
            {
                "seniority": "intern",
                "seniority_basis": "inferred",
                "seniority_signal": "0-1 years experience",
            },
            jd,
        )
        == extract.NO_SENIORITY
    )
    # Stated intern without a verbatim quote collapses to NO_SENIORITY.
    assert (
        extract.parse_seniority(
            {
                "seniority": "intern",
                "seniority_basis": "stated",
                "seniority_signal": "Not in posting",
            },
            jd,
        )
        == extract.NO_SENIORITY
    )


# --- 2. app/seniority.py title rules & settle() --------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineering - Workingstudent",
        "Working Student Machine Learning (m/w/d)",
        "Werkstudent AI Engineering (m/w/d)",
        "Werkstudentin Data Science",
        "Praktikum Machine Learning / KI",
        "Pflichtpraktikum AI Engineering (m/w/d)",
        "Praktikant Generative AI",
        "Applied Scientist Intern",
        "Machine Learning Internship",
        "(Intern) AI Engineer",
    ],
)
def test_intern_and_working_student_titles_resolve_to_intern_stated(title):
    found = seniority.title_level(title)
    assert found is not None and found[0] == "intern"
    assert seniority.settle(title, None, None, None)[:2] == ("intern", "stated")
    # Even if the model folded it into junior, settle() corrects it to intern (stated).
    assert seniority.settle(title, "junior", "stated", title)[:2] == ("intern", "stated")


@pytest.mark.parametrize(
    "title",
    [
        "Graduate AI Engineer",
        "Entry-Level Machine Learning Engineer",
        "AI Engineer Trainee Programme",
        "Junior AI Engineer (m/f/d)",
        "(Junior) ML Engineer",
    ],
)
def test_graduate_entry_level_and_trainee_stay_junior(title):
    found = seniority.title_level(title)
    assert found is not None and found[0] == "junior"
    assert seniority.settle(title, None, None, None)[:2] == ("junior", "stated")


def test_seniority_settle_rejects_inferred_intern_and_guards_false_positives():
    assert seniority.settle("AI Engineer", "intern", "inferred", "0-1 years") == (None, None, None)
    assert seniority.settle("AI Intern", "intern", "inferred", "0-1 years") == (
        "intern",
        "stated",
        "Intern",
    )
    assert seniority.title_level("DevOps Praktiker AI") is None
    assert seniority.title_level("Intern/Junior AI Engineer") is None
    assert seniority.title_level("Working Student / Junior AI Engineer") is None


# --- 3. Migration 069, pipeline storage, queries, API, MCP, flags, invariants ---------------


def test_migration_069_preserves_rows_and_indexes_and_allows_intern(tmp_path):
    """Apply migrations 001..068, insert existing rows (including data-engineer), then apply 069 and verify everything survives."""
    pre_dir = tmp_path / "pre"
    pre_dir.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(f.name[:3]) < 69:
            (pre_dir / f.name).write_bytes(f.read_bytes())

    conn = db.connect(tmp_path / "mig.db")
    db.migrate(conn, pre_dir)
    for idx, (lvl, fam) in enumerate(
        (
            ("junior", "ai-engineer"),
            ("mid", "data-engineer"),
            ("senior", "ml-engineer"),
            (None, "data-engineer"),
        ),
        start=1,
    ):
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, city, family, description_text,"
            " first_seen, last_seen, seniority, seniority_basis, seniority_signal)"
            " VALUES (?, 'Co', 'AI Engineer', ?, 'Berlin', ?, ?, '2026-12-01T00:00:00Z',"
            " '2026-12-01T00:00:00Z', ?, ?, ?)",
            (idx, f"k{idx}", fam, "x" * 500, lvl, "stated" if lvl else None, lvl),
        )
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO job (company, title, title_key, city, description_text,"
            " first_seen, last_seen, seniority) VALUES ('Co', 'AI Intern', 'ki', 'Berlin',"
            " 'x', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'intern')"
        )

    applied = db.migrate(conn)
    assert applied == [69]
    rows = conn.execute("SELECT id, family, seniority FROM job ORDER BY id").fetchall()
    assert [(r["id"], r["family"], r["seniority"]) for r in rows] == [
        (1, "ai-engineer", "junior"),
        (2, "data-engineer", "mid"),
        (3, "ml-engineer", "senior"),
        (4, "data-engineer", None),
    ]
    indexes = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='job'"
        )
    }
    assert {"job_family", "job_seniority", "job_filter"} <= indexes
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()] == ["ok"]
    # Now 'intern' + 'data-engineer' inserts cleanly.
    conn.execute(
        "INSERT INTO job (company, title, title_key, city, family, description_text,"
        " first_seen, last_seen, seniority, seniority_basis, seniority_signal)"
        " VALUES ('Co', 'Data Engineering Intern', 'ki', 'Berlin', 'data-engineer', 'x',"
        " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'intern', 'stated', 'Intern')"
    )
    conn.commit()
    assert conn.execute("SELECT count(*) FROM job WHERE seniority='intern'").fetchone()[0] == 1


def _seed_intern_and_junior_jobs(conn):
    now = "2026-12-28T12:00:00Z"
    postings = [
        (
            "p1",
            "Acme",
            "Pflichtpraktikum AI Engineering (m/w/d)",
            "intern",
            "stated",
            "Pflichtpraktikum",
        ),
        ("p2", "Beta", "Werkstudent AI Engineering (m/w/d)", "intern", "stated", "Werkstudent"),
        ("p3", "Gamma", "Graduate AI Engineer Programme", "junior", "stated", "Graduate"),
    ]
    ids = {}
    for sid, company, title, lvl, basis, sig in postings:
        desc = f"{title}. Build AI agents with Python and RAG. " + ("Details. " * 60)
        res = ingest_one(
            conn,
            Posting(
                "greenhouse", sid, f"https://example.com/{sid}", company, title, "Berlin", desc
            ),
            when=now,
        )
        pipeline.store_extraction(
            conn,
            res.job_id,
            Extraction(
                seniority=Seniority(lvl, basis, sig),
                mentions=[Mention("python", "required", "Python")],
                extractor_version="x2-test",
                taxonomy_version=1,
            ),
        )
        ids[sid] = res.job_id
    return ids, now


def test_praktikum_werkstudent_and_graduate_store_and_filter_cleanly(tmp_path):
    db_path = tmp_path / "t.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    ids, now = _seed_intern_and_junior_jobs(conn)

    stored = {
        r["id"]: (r["seniority"], r["seniority_basis"])
        for r in conn.execute("SELECT id, seniority, seniority_basis FROM job")
    }
    assert stored[ids["p1"]] == ("intern", "stated")
    assert stored[ids["p2"]] == ("intern", "stated")
    assert stored[ids["p3"]] == ("junior", "stated")

    tax = Taxonomy.load()
    f_intern = queries.make_filters(tax.skills, cities=["Berlin"], seniorities=["intern"])
    f_junior = queries.make_filters(tax.skills, cities=["Berlin"], seniorities=["junior"])
    intern_jobs = queries.list_jobs(conn, f_intern, now)
    junior_jobs = queries.list_jobs(conn, f_junior, now)
    assert [j["company"] for j in intern_jobs["jobs"]] == ["Beta", "Acme"] or {
        j["company"] for j in intern_jobs["jobs"]
    } == {"Acme", "Beta"}
    assert intern_jobs["total"] == 2
    assert [j["company"] for j in junior_jobs["jobs"]] == ["Gamma"]
    assert junior_jobs["total"] == 1

    # Option counts include intern before junior.
    counts = queries.option_counts(conn, queries.make_filters(tax.skills, cities=["Berlin"]), now)
    assert list(counts["options"]["seniorities"].keys()) == [
        "intern",
        "junior",
        "mid",
        "senior",
        "unstated",
    ]
    assert counts["options"]["seniorities"]["intern"] == 2
    assert counts["options"]["seniorities"]["junior"] == 1

    # HTTP API accepts ?seniority=intern and isolates intern from junior.
    client = TestClient(api.create_app(db_path=db_path))
    r_int = client.get(
        "/api/jobs", params={"city": "Berlin", "seniority": "intern", "window": "all"}
    )
    assert r_int.status_code == 200 and r_int.json()["total"] == 2
    r_jun = client.get(
        "/api/jobs", params={"city": "Berlin", "seniority": "junior", "window": "all"}
    )
    assert r_jun.status_code == 200 and r_jun.json()["total"] == 1
    conn.close()


def test_mcp_accepts_intern_in_search_and_match_profile(tmp_path):
    db_path = tmp_path / "mcp.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    ids, _ = _seed_intern_and_junior_jobs(conn)
    conn.close()

    server = mcp_server.build_server(db_path, Taxonomy.load(), now=lambda: "2026-12-28T12:00:00Z")
    assert "intern" in mcp_server.ARG_CHOICES["seniority"]
    search_fn = server._tool_manager.get_tool("search_jobs").fn
    res = search_fn(city="Berlin", seniority="intern")
    assert res["total"] == 2
    assert all(j["seniority"] == "intern" for j in res["jobs"])

    match_fn = server._tool_manager.get_tool("match_profile").fn
    matched = match_fn(skills=["python"], seniority="intern", city="Berlin")
    by_id = {j["id"]: j for j in matched["jobs"]}
    assert by_id[ids["p1"]]["gated_by"] == []
    assert by_id[ids["p2"]]["gated_by"] == []
    assert by_id[ids["p3"]]["gated_by"] == ["seniority"]


def test_account_profile_and_invariants_and_flags_handle_intern(tmp_path):
    tax = Taxonomy.load()
    checked = account_data.check_profile(
        {
            "role": "AI engineer",
            "seniority": ["intern"],
            "languages": ["English"],
            "degree": "",
            "degree_field": "",
            "production": False,
            "skills": ["python"],
        },
        tax.skills,
    )
    assert checked["seniority"] == ["intern"]

    assert flags.title_level("AI Engineering - Workingstudent")[0] == "intern"
    assert flags.title_level("Pflichtpraktikum ML")[0] == "intern"
    assert flags.title_level("Junior AI Engineer")[0] == "junior"

    conn = db.connect(tmp_path / "inv.db")
    db.migrate(conn)
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text,"
        " first_seen, last_seen, seniority, seniority_basis, seniority_signal)"
        " VALUES (1, 'Co', 'AI Intern', 'k1', 'Berlin', 'x', '2026-12-01T00:00:00Z',"
        " '2026-12-01T00:00:00Z', 'intern', 'inferred', '0-1 years')"
    )
    conn.commit()
    assert invariants.half_answer(conn) == [1]


# --- 4. Goldens and eval scoring ------------------------------------------------------------


def test_dev_golden_002_is_relabeled_to_intern_and_eval_scores_intern_separately():
    g = json.loads((ROOT / "evals" / "goldens" / "golden_002.json").read_text())
    assert g["split"] == "dev"
    assert g["seniority"] == "intern"
    assert g["seniority_basis"] == "stated"
    assert g["seniority_signal"] == "AI Engineering - Workingstudent"

    hit = evaluation.attribute_hits(g, {"seniority": {"level": "intern", "basis": "stated"}})
    miss = evaluation.attribute_hits(g, {"seniority": {"level": "junior", "basis": "stated"}})
    assert hit["seniority_accuracy"] is True
    assert miss["seniority_accuracy"] is False


# --- 5. Bug Hunter regressions (idempotency, agent_label, hyphenated/plural titles) ---------


@pytest.mark.parametrize(
    "title, initial, text, expected",
    [
        (
            "AI Engineer",
            ("intern", "inferred", "0-1 years"),
            "We require 3-5 years of experience in ML.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "Internal Tools AI Engineer",
            ("intern", "stated", "Internal"),
            "We require 3-5 years of experience in ML.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "Internal Tools AI Engineer",
            ("junior", "stated", "Internal"),
            "We require 3-5 years of experience in ML.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "AI Engineer",
            ("intern", "inferred", "0-1 years"),
            "Build Python agents.",
            (None, None, None),
        ),
    ],
)
def test_settle_is_strictly_idempotent_after_clearing_intern_or_internal(
    title, initial, text, expected
):
    first = seniority.settle(title, *initial, text)
    second = seniority.settle(title, *first, text)
    assert first == expected
    assert second == first


@pytest.mark.parametrize(
    "title",
    [
        "Working-Student AI Engineering",
        "Werkstudenten Machine Learning",
        "Praktikanten AI Research",
    ],
)
def test_hyphenated_working_student_and_plural_german_titles_align_across_modules(title):
    from app import fit

    assert seniority.title_level(title)[0] == "intern"
    assert fit.job_seniority({"title": title, "seniority": None}) == "intern"
    assert flags.title_level(title)[0] == "intern"


def test_agent_label_auto_check_rejects_inferred_intern_and_accepts_stated_intern():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "agent_label", ROOT / "scripts" / "agent_label.py"
    )
    agent_label = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent_label)

    tax = Taxonomy.load()
    posting = "AI Engineering - Workingstudent. Requires Python and 0-1 years experience."
    base = {
        "expected": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}],
        "unmapped": [],
        "german": None,
        "german_basis": None,
        "german_signal": None,
        "degree": None,
        "degree_requirement": None,
        "degree_or_equivalent": False,
        "degree_signal": None,
    }
    inferred = {
        **base,
        "seniority": "intern",
        "seniority_basis": "inferred",
        "seniority_signal": "0-1 years experience",
    }
    problems = agent_label.auto_check(inferred, posting, tax)
    assert any(p["scope"] == "field:seniority" and "non-stated" in p["problem"] for p in problems)

    stated = {
        **base,
        "seniority": "intern",
        "seniority_basis": "stated",
        "seniority_signal": "AI Engineering - Workingstudent",
    }
    assert agent_label.auto_check(stated, posting, tax) == []
