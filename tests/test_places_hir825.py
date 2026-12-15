"""HIR-825: the repair of six stored remote jobs that sit under a city today's rules take
off. The wording is the stored postings' own."""

import importlib.util

import pytest

from app import db, geo

R = geo.REMOTE_EU
VAIA = "https://talents.vaia.com/companies/"

# (id, title, text, url, stored places, places after)
JOBS = [
    (
        275,
        "Freelance Full-Stack Developer | Django | AI Products | Python & LLM Integration",
        "Remote (worldwide)\nFreelance | ~60 hours/month\nWe are an independent German digital "
        "marketing agency with proprietary technology.\n\nFind more English Speaking Jobs in "
        "Germany on Arbeitnow",
        "https://www.arbeitnow.com/jobs/companies/hurracom/freelance-full-stack-developer-"
        "django-ai-products-python-llm-integration-remote-100-stuttgart-200558",
        ["Berlin", R],
        {R},
    ),
    (
        3116,
        "AI Engineer (RAG) - Grounded Gen & Vector DB",
        "BairesDev is seeking an experienced AI Engineer (RAG) to join our fully remote global "
        "team. You will explore agentic RAG techniques, all while working flexibly from anywhere "
        "in the world.",
        VAIA + "bairesdev/new-york/remote-ai-engineer-rag-grounded-gen-vector-db-267909201/",
        ["New York"],
        {R},
    ),
    (
        3120,
        "Remote A/AI ML Engineer - Staff, GenAI & Autonomy",
        "Lockheed Martin Corporation in the United States seeks an A/AI Machine Learning Engineer "
        "Staff to design, develop, and deploy autonomy and AI algorithms for mission systems.",
        VAIA + "lockheed-martin-corporation/new-york/remote-a-ai-ml-engineer-staff-267908319/",
        ["New York"],
        set(),
    ),
    (
        4021,
        "Senior Principal Machine Learning Engineer, Click Yield Optimization",
        "Savvy, now part of Gen Digital, builds software and machine learning models that power "
        "an insurance marketplace. This role operates within a remote-first team.",
        VAIA + "gen-digital/new-york/senior-principal-machine-learning-engineer-279804359/",
        ["New York"],
        set(),
    ),
    (
        4036,
        "Senior AI/ML Engineer - Remote NLP & LLMs for Health Care",
        "UnitedHealth Group’s Optum AI team seeks an accomplished AI/ML scientist. You will help "
        "drive adoption of new science across service teams while working remotely within the U.S.",
        VAIA + "unitedhealth-group/san-francisco/senior-ai-ml-engineer-remote-nlp-279864453/",
        ["San Francisco"],
        set(),
    ),
    (
        4079,
        "Senior AI Voice Agent Engineer — Remote-First",
        "Invoca is seeking a Senior Software Engineer I to join Jetstream, its team building "
        "customer-facing features for an AI voice agent.",
        VAIA + "invoca/chicago/senior-ai-voice-agent-engineer-remote-first-279839487/",
        ["Chicago"],
        set(),
    ),
]
# Read the same way today, not on the ticket: never changed.
BYSTANDER = (5001, *JOBS[3][1:5])


def _load_script():
    spec = importlib.util.spec_from_file_location("fix825", "scripts/fix_places_hir825.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _add_job(conn, job_id, title, text, url, places):
    row = {
        "id": job_id,
        "company": "C",
        "title": title,
        "location_raw": "; ".join(places),
        "description_text": text,
        "city": places[0],
    }
    notnull = [
        r[1] for r in conn.execute("PRAGMA table_info(job)") if r[3] and r[4] is None and not r[5]
    ]
    row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
    conn.execute(
        f"INSERT INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
        list(row.values()),
    )
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', ?, ?, '2026-12-14', '2026-12-14')",
        (job_id, str(job_id), url),
    )
    for p in places:
        conn.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (job_id, p))


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    for job in [j[:5] for j in JOBS] + [BYSTANDER]:
        _add_job(c, *job)
    c.commit()
    return c


def test_dry_run_changes_nothing(conn):
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "1 places added, 6 places taken off"
    assert not any("skipped" in l for l in lines)
    assert all(_places(conn, j[0]) == set(j[4]) for j in JOBS)


@pytest.mark.parametrize("flag", ["", "; Remote (US)"])
def test_apply_moves_the_six_jobs_and_no_other(conn, flag):
    # A US search's own remote flag may sit beside the town in the stored location.
    conn.execute("UPDATE job SET location_raw = location_raw || ? WHERE id != 275", (flag,))
    conn.commit()
    _load_script().fix(conn, commit=True)
    for job_id, *_, after in JOBS:
        assert _places(conn, job_id) == after
        city = conn.execute("SELECT city FROM job WHERE id = ?", (job_id,)).fetchone()[0]
        assert city == (R if after else None)
    removed = {
        (r[0], r[1]): r[2]
        for r in conn.execute("SELECT job_id, place, reason FROM job_place_removed")
    }
    assert set(removed) == {(j[0], j[4][0]) for j in JOBS}
    assert all("HIR-825" in why for why in removed.values())
    assert _places(conn, 5001) == {"New York"}
    # A second run finds nothing left to do.
    assert _load_script().fix(conn, commit=True)[-1] == "0 places added, 0 places taken off"


def test_a_job_whose_text_now_names_the_city_is_skipped(conn):
    conn.execute(
        "UPDATE job SET description_text = description_text || ' Join our Chicago office.'"
        " WHERE id = 4079"
    )
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 4079: skipped, today's reader does not agree" in lines
    assert _places(conn, 4079) == {"Chicago"}


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir825.py") is None
