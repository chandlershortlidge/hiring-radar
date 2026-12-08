"""Stored jobs get the employer's name new postings now get, and nothing else changes (HIR-539)."""

import importlib.util
from pathlib import Path

import pytest

from app import db

_spec = importlib.util.spec_from_file_location(
    "fix_employer_names", Path(__file__).parent.parent / "scripts" / "fix_employer_names.py"
)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

NOW = "2026-12-02T00:00:00Z"


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    db.migrate(c)
    return c


def _add(conn, company, text="jd", title="ML Engineer", url=None):
    job = conn.execute(
        "INSERT INTO job (company, title, title_key, city, location_raw, description_text, first_seen, last_seen)"
        " VALUES (?, ?, ?, 'Berlin', 'Berlin', ?, ?, ?)",
        (company, title, title.lower(), text, NOW, NOW),
    ).lastrowid
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', NULL, ?, ?, ?)",
        (job, url, NOW, NOW),
    )
    conn.commit()
    return job


def _company(conn, job):
    return conn.execute("SELECT company FROM job WHERE id = ?", (job,)).fetchone()[0]


def test_dry_run_lists_and_writes_nothing(conn):
    job = _add(conn, "Loomans & Matz AG", "On behalf of KPMG we are hiring.")
    found = script.renames(conn)
    script.apply(conn, found, commit=False)
    assert [(c["id"], c["new"]) for c in found] == [(job, "KPMG")]
    assert _company(conn, job) == "Loomans & Matz AG"


def test_apply_renames_reposters_and_tidies_names_and_leaves_the_rest(conn):
    hrt = _add(
        conn,
        "wehrtyou",
        "Hudson River Trading brings a scientific approach.",
        url="https://www.hudsonrivertrading.com/careers/job/1",
    )
    cisco = _add(conn, "020 Cisco Systems, Inc.")
    vinted = _add(conn, "Vinteden", "Vinted is Europe's largest marketplace.")
    kept = _add(conn, "Primetime", "We are hiring for a fast-growing scale-up.")
    fine = _add(conn, "Acme Robotics", "Join Melotech is not our name.")
    script.apply(conn, script.renames(conn), commit=True)
    assert [_company(conn, j) for j in (hrt, cisco, vinted, kept, fine)] == [
        "Hudson River Trading",
        "Cisco Systems, Inc.",
        "Vinted",
        "via Primetime",
        "Acme Robotics",
    ]
    assert script.renames(conn) == []  # a second run finds nothing


def test_a_rename_that_makes_two_jobs_alike_is_listed(conn):
    reposted = _add(conn, "SportsTechJobs", "Flo Health is looking for an ML Engineer.")
    direct = _add(conn, "Flo Health", "Our ML team.")
    found = script.renames(conn)
    script.apply(conn, found, commit=True)
    assert script.now_alike(conn, {c["id"] for c in found}) == [(reposted, direct)]


def test_a_recruiter_with_no_client_named_is_stored_via_it_and_a_second_run_finds_nothing(conn):
    # HIR-590: job 3025, a Jobot posting that names no client.
    job = _add(conn, "Jobot", "Jobot is hiring for a fast-growing client.")
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "via Jobot"
    assert script.renames(conn) == []


def test_another_link_that_names_the_employer_wins_over_the_via_mark(conn):
    job = _add(conn, "Hawksworth", "Melotech builds music software.", url="https://example.org/1")
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'url', NULL, 'https://www.melotech.com/jobs/2', ?, ?)",
        (job, NOW, NOW),
    )
    conn.commit()
    assert [c["new"] for c in script.renames(conn)] == ["Melotech"]


def test_board_slugs_and_second_names_become_one_spelling(conn):
    # HIR-590: archer56 (1427-1431), axon (1382-1386), OpenAI, Inc. (2999), DoorDash High Volume (3002).
    jobs = {
        name: _add(conn, name)
        for name in ("archer56", "axon", "OpenAI, Inc.", "DoorDash High Volume")
    }
    script.apply(conn, script.renames(conn), commit=True)
    assert {n: _company(conn, j) for n, j in jobs.items()} == {
        "archer56": "Archer",
        "axon": "Axon",
        "OpenAI, Inc.": "OpenAI",
        "DoorDash High Volume": "DoorDash",
    }


# --- "Confidential" is no employer (HIR-601) ----------------------------------------------


def test_3076_confidential_with_no_client_named_becomes_unnamed_client_and_a_second_run_finds_nothing(
    conn,
):
    job = _add(conn, "Confidential", "Für unseren Kunden suchen wir einen KI-Entwickler (m/w/d).")
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "Unnamed client"
    assert script.renames(conn) == []


def test_2143_confidential_whose_posting_names_avanti_is_stored_as_avanti(conn):
    job = _add(
        conn, "Confidential", "About Avanti\nAvanti is hiring an ML Engineer to build our models."
    )
    script.apply(conn, script.renames(conn), commit=True)
    assert _company(conn, job) == "Avanti"


def test_1549_lower_case_confidential_and_1613_are_renamed_too(conn):
    lower = _add(conn, "confidential", "We are a fast-growing scale-up.")
    upper = _add(conn, "Confidential", "We are a fast-growing scale-up.")
    script.apply(conn, script.renames(conn), commit=True)
    assert (_company(conn, lower), _company(conn, upper)) == ("Unnamed client", "Unnamed client")


# --- The boards of the 2026-12-07 audit (HIR-687) ------------------------------------------


def test_the_stored_jobs_of_the_2026_12_07_audit_get_their_employer_and_a_dry_run_writes_nothing(
    conn,
):
    jobs = {
        3475: _add(
            conn,
            "Vacaturebank",
            "Media Distillery is an Amsterdam-based B2B software company using AI. "
            "As a Medior AI Engineer, you will build applied products with LLMs.",
            title="Applied GenAI Engineer",
            url="https://www.jobleads.com/nl/job/applied-genai-engineer--amsterdam--e485f4",
        ),
        1766: _add(
            conn,
            "Vacaturebank",
            "Omoda Brands zoekt een AI Engineer. Je werkt met Python.",
            title="AI Engineer",
            url="https://www.jobleads.com/nl/job/ai-engineer--amsterdam--ef6915",
        ),
        3472: _add(
            conn,
            "Jooble",
            "Bij Zypp werken we aan AI. Python is een must.\nOver Zypp\n"
            "Zypp is een innovatief softwarebedrijf. Zypp werkt samen met &Work.",
            title="Software Engineer AI",
            url="https://nl.jooble.org/jdp/3549469333674331362",
        ),
        3468: _add(
            conn,
            "Datacareers",
            "Datacareers is recruiting a Machine Learning Engineer for an innovative business.",
            title="Remote Full-Stack ML Engineer",
            url="https://uk.jobrapido.com/jobpreview/5535889331501137920",
        ),
    }
    want = {
        3475: "Media Distillery",
        1766: "Omoda Brands",
        3472: "Zypp",
        3468: "via Datacareers",
    }
    found = script.renames(conn)
    script.apply(conn, found, commit=False)  # the dry run
    assert {c["id"]: c["new"] for c in found} == {jobs[k]: v for k, v in want.items()}
    assert [_company(conn, jobs[k]) for k in (3475, 1766, 3472, 3468)] == [
        "Vacaturebank",
        "Vacaturebank",
        "Jooble",
        "Datacareers",
    ]
    script.apply(conn, script.renames(conn), commit=True)
    assert {k: _company(conn, j) for k, j in jobs.items()} == want
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 4  # nothing deleted
    assert script.renames(conn) == []  # a second run finds nothing


# --- One employer under several spellings (HIR-703) -----------------------------------------


def test_one_employer_under_several_spellings_gets_one_name_on_every_job(conn):
    """REPLY / Reply / Reply Group, Databricks, Inc., Amazon.com Inc. and Kimchi as the
    2026-12-08 audit found them; Machine Learning Reply and a lone legal form untouched."""
    shouted = _add(conn, "REPLY", title="Junior AI Engineer")
    plain = [_add(conn, "Reply", title=f"AI Engineer {i}") for i in range(2)]
    group = _add(conn, "Reply Group", title="Lead AI Engineer")
    mlr = _add(conn, "Machine Learning Reply", title="Data Scientist")
    dbx = _add(conn, "Databricks", title="FDE")
    dbx_inc = _add(conn, "Databricks, Inc.", title="Sr. Data Scientist")
    amazon = _add(conn, "Amazon Inc.", title="AI Engineer")
    amazon_com = _add(conn, "Amazon.com Inc.", title="Software Dev Engineer; ML")
    kimchi = _add(conn, "Kimchi", "Made by Cast AI, a remote-first team.", title="ML Engineer")
    cisco = _add(conn, "Cisco Systems, Inc.", title="ML Engineer")
    script.apply(conn, script.renames(conn), commit=True)
    assert [_company(conn, j) for j in (shouted, *plain, group)] == ["Reply"] * 4
    assert _company(conn, mlr) == "Machine Learning Reply"
    assert [_company(conn, j) for j in (dbx, dbx_inc)] == ["Databricks"] * 2
    assert [_company(conn, j) for j in (amazon, amazon_com)] == ["Amazon"] * 2
    assert _company(conn, kimchi) == "Cast AI"
    assert _company(conn, cisco) == "Cisco Systems, Inc."
    assert conn.execute("SELECT COUNT(*) FROM job").fetchone()[0] == 11  # nothing deleted
    assert script.renames(conn) == []  # a second run finds nothing
