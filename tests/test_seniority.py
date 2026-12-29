"""One seniority rule after the model's reading (HIR-537). Each case is a stored job from
the ticket or the daily audits, by id: its title, what the model read, what is stored now."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import db, pipeline
from app.extract import Extraction, Seniority
from app.seniority import settle, title_level

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import repair_guard  # noqa: E402


# --- a years range is read at its midpoint ------------------------------------------------


@pytest.mark.parametrize(
    "job, title, signal, want",
    [
        (
            2229,
            "AI Innovation Engineer NCE (m/f/d) 79836",
            "Approximately 2-5 years of experience developing software",
            "mid",
        ),
        (2240, "AI Innovation Engineer NCE", "Etwa 2–5 Jahre Erfahrung in der Entwicklung", "mid"),
        (
            271,
            "Machine Learning Engineer/Machine Learning Specialist",
            "2–5 years of experience in machine learning or AI-related roles",
            "mid",
        ),
        (3142, "Forward Deployed Engineer – AI", "5-7+ years of experience", "senior"),
        (
            1487,
            "Internal Acceleration, Research Engineer (ASIC)",
            "at least 1-5+ years of experience building and shipping software",
            "mid",
        ),
    ],
)
def test_a_years_range_is_read_at_its_midpoint(job, title, signal, want):
    assert settle(title, "junior" if job != 3142 else "mid", "inferred", signal) == (
        want,
        "inferred",
        signal,
    )


def test_3147_a_null_reading_takes_the_one_range_in_the_text():
    text = "What we look for: often 3–5+ years of experience shipping ML systems."
    assert settle("Machine Learning (ML) Engineer", None, None, None, text) == (
        "mid",
        "inferred",
        "3–5+ years",
    )


def test_two_different_ranges_in_the_text_leave_a_null_reading_alone():
    text = "2-3 years of Python, and 5-7 years of leading teams."
    assert settle("ML Engineer", None, None, None, text) == (None, None, None)


# --- the title decides when it names one level --------------------------------------------


@pytest.mark.parametrize(
    "job, title, read, want",
    [
        (2811, "(Senior) Agentic AI Algorithm Engineer (f/m/d)", (None, None, None), "senior"),
        (
            1006,
            "(Senior) Data Scientist – Machine Learning & Optimization",
            ("mid", "inferred", "3–5 Jahre Berufserfahrung"),
            "senior",
        ),
        (
            188,
            "(Senior) AI Web & GTM Engineer (f/m/d)",
            ("mid", "inferred", "3–5 years of experience"),
            "senior",
        ),
        (1149, "(Senior) GenAI Engineer", (None, None, None), "senior"),
        (1194, "Senior Python Engineer (ML) - DV Required", (None, None, None), "senior"),
        (
            1964,
            "Ai Software Engineer, Senior to Lead Consultant - Remote",
            (None, None, None),
            "senior",
        ),
        (
            777,
            "AI & Automation Engineer / Technical Project Lead (w/m/d)",
            ("mid", "inferred", "Mehrjährige Berufserfahrung"),
            "senior",
        ),
        (290, "(Junior) AI Security Engineer (m/w/d)", (None, None, None), "junior"),
    ],
)
def test_a_title_with_one_level_decides(job, title, read, want):
    level, basis, signal = settle(title, *read)
    assert (level, basis) == (want, "stated") and signal and signal.lower() in title.lower()


@pytest.mark.parametrize(
    "job, title, want",
    [
        (2782, "Machine Learning Software Engineer 1", "junior"),
        (None, "Software Engineer II, ML", "mid"),
        (None, "Applied Scientist III", "mid"),
        (2774, "Machine Learning Engineer 5 - Ads Platform Engineering", "senior"),
        (None, "ML Engineer IV", "senior"),
    ],
)
def test_a_level_number_maps_1_junior_2_3_mid_4_up_senior(job, title, want):
    assert settle(title, None, None, None)[0] == want


def test_2087_associate_is_never_senior():
    assert settle(
        "Associate Data Engineer, AI Studio",
        "senior",
        "inferred",
        "Coach and mentor junior team members",
    )[:2] == ("junior", "stated")
    # 1650: "Senior Associate" is not senior either.
    assert (
        settle(
            "GenAI Python Systems Engineer – Senior Associate",
            "mid",
            "inferred",
            "At least 3 years",
        )[0]
        == "mid"
    )
    assert settle(
        "GenAI Python Systems Engineer – Senior Associate", "senior", "inferred", "Lead the team"
    )[:2] == ("mid", "stated")
    assert title_level("Associate Director, Machine Learning") is None


@pytest.mark.parametrize(
    "title",
    [
        "(Mid)-Senior Software Engineer (m/w/d)",  # 2253: two levels, the reading stays
        "Junior/Senior ML Engineer",
        "ML Engineer (all levels)",
        "AI Engineer (m/f/d) 79836",  # a requisition number is not a level
    ],
)
def test_a_title_naming_two_levels_or_none_leaves_the_reading(title):
    assert settle(title, "mid", "inferred", "Mehrjährige Erfahrung") == (
        "mid",
        "inferred",
        "Mehrjährige Erfahrung",
    )


# --- "internal" is not "intern" ------------------------------------------------------------


def test_1487_internal_is_not_intern():
    assert title_level("Internal Acceleration, Research Engineer (ASIC)") is None
    assert settle("Internal Tools AI Engineer", "junior", "stated", "Internal") == (
        None,
        None,
        None,
    )
    assert settle("Internal Tools AI Engineer", "intern", "stated", "Internal") == (
        None,
        None,
        None,
    )
    assert settle("AI Intern (m/w/d)", None, None, None)[0] == "intern"


# --- stored by the pipeline, and repaired on stored jobs -----------------------------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def _job(conn, job_id, title, text="jd"):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen, last_seen)"
        " VALUES (?, 'Acme', ?, 'x', 'Berlin', ?, '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
        (job_id, title, text),
    )
    conn.commit()


def test_the_pipeline_stores_the_settled_seniority_for_2240(conn):
    signal = "Etwa 2–5 Jahre Erfahrung"
    _job(conn, 2240, "AI Innovation Engineer NCE", f"Wir suchen: {signal} in KI.")
    pipeline.store_extraction(
        conn,
        2240,
        Extraction(
            seniority=Seniority("junior", "inferred", signal),
            extractor_version="x",
            taxonomy_version=1,
        ),
    )
    row = conn.execute("SELECT seniority, seniority_basis, seniority_signal FROM job").fetchone()
    assert tuple(row) == ("mid", "inferred", signal)


def test_reseniority_script_dry_run_then_apply_for_2229_2811_2087(tmp_path):
    path = tmp_path / "copy.db"
    c = db.connect(path)
    db.migrate(c)
    stored = {
        2229: (
            "AI Innovation Engineer NCE",
            "junior",
            "inferred",
            "Approximately 2-5 years of experience",
        ),
        2811: ("(Senior) Agentic AI Algorithm Engineer (f/m/d)", None, None, None),
        2087: (
            "Associate Data Engineer, AI Studio",
            "senior",
            "inferred",
            "Coach and mentor junior team members",
        ),
        9001: ("Senior ML Engineer", "senior", "stated", "Senior"),
    }
    for job_id, (title, level, basis, signal) in stored.items():
        c.execute(
            "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen, last_seen,"
            " read_version, seniority, seniority_basis, seniority_signal) VALUES (?, 'Acme', ?, 'x', 'Berlin',"
            " 'jd', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'v1', ?, ?, ?)",
            (job_id, title, level, basis, signal),
        )
    c.commit()
    c.close()

    def run(*args):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "reseniority_jobs.py"), *args],
            env={**os.environ, "HIRING_RADAR_DB": str(path)},
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def levels():
        with sqlite3.connect(path) as conn:
            return dict(conn.execute("SELECT id, seniority FROM job"))

    out = run()
    assert "2229 · " in out and "2811 · " in out and "2087 · " in out and "9001 · " not in out
    assert "dry run: 3 job(s)" in out
    assert levels() == {2229: "junior", 2811: None, 2087: "senior", 9001: "senior"}
    assert "applied: 3 job(s)" in run("--apply")
    assert levels() == {2229: "mid", 2811: "senior", 2087: "junior", 9001: "senior"}
    assert "dry run: 0 job(s)" in run()


def test_the_repair_workflow_accepts_the_script():
    assert repair_guard.check("reseniority_jobs.py") is None


# --- HIR-643: a customer segment and a manager title are not levels -----------------------


def test_2982_mid_market_is_a_segment_not_a_level():
    title = "Manager, Applied AI Engineering (SMB & Mid-Market)"
    assert title_level(title) is None
    assert settle(title, "senior", "inferred", "Lead and mentor a team") == (
        "senior",
        "inferred",
        "Lead and mentor a team",
    )
    assert title_level("Account Executive, Mid Market") is None
    assert title_level("Solutions Engineer, Mid-Size Customers") is None
    assert title_level("Mid-Level ML Engineer") == ("mid", "Mid-Level")


def test_1931_engineer_iii_decides_not_mid_market():
    title = "Customer Engineer III, AI/ML, Mid-Market Enterprise, Google Cloud"
    assert title_level(title) == ("mid", "Engineer III")


def test_1665_associate_manager_is_not_junior():
    title = "Associate Manager, Agentic AI Engineer"
    assert title_level(title) is None
    assert settle(title, "mid", "inferred", "4+ years of experience") == (
        "mid",
        "inferred",
        "4+ years of experience",
    )


# --- HIR-643, round 2: the stored-job dry run of 2026-12-08 ------------------------------


@pytest.mark.parametrize(
    "job, title, level, signal",
    [
        (175, "Member of Technical Staff (Machine Learning Research Engineer)", "mid", "3 years"),
        (412, "Member of Technical Staff (AI Inference Engineer)", "mid", "3+ years"),
        (413, "Member of Technical Staff (AI Infrastructure Engineer)", "mid", "3-5 years"),
        (
            418,
            "Member of Technical Staff (Software Engineer, Enterprise AI Products)",
            "mid",
            "4+ years of software engineering experience",
        ),
        (
            1225,
            "Member of Technical Staff (Machine Learning Engineer, Ranking Quality - Search)",
            "mid",
            "Proven ownership of a large-scale production ranking system",
        ),
        (350, "Member of Technical Staff (Machine Learning Engineer, Search Agent RL)", None, None),
        (414, "Member of Technical Staff (AI Researcher)", None, None),
        (
            417,
            "Member of Technical Staff (ML Engineer, Recommendations & User Modeling)",
            None,
            None,
        ),
        (422, "Member of Technical Staff (AI Software Engineer, Agent Engine)", None, None),
        (
            822,
            "Member of Technical Staff (Software Engineer, AI Policy and Strategic Initiatives)",
            None,
            None,
        ),
        (
            1141,
            "Member of Technical Staff, Integration/RL Team (Research Engineer)",
            None,
            None,
        ),
    ],
)
def test_member_of_technical_staff_is_not_a_staff_level(job, title, level, signal):
    """Real titles from the 2026-12-08 dry run; each keeps the level it has."""
    basis = "inferred" if level else None
    assert title_level(title) is None
    assert settle(title, level, basis, signal) == (level, basis, signal)


def test_414_a_range_that_depends_on_the_level_decides_nothing():
    text = "Minimum 2-6 years of experience on relevant projects (depending on seniority level)"
    title = "Member of Technical Staff (AI Researcher)"
    assert settle(title, None, None, None, text) == (None, None, None)


def test_staff_alone_is_still_senior():
    assert title_level("Staff Machine Learning Engineer") == ("senior", "Staff")
    assert title_level("Senior Member of Technical Staff")[0] == "senior"


def test_687_mid_training_is_a_training_stage_not_a_level():
    title = "Research Engineer, Mid-Training"
    assert title_level(title) is None
    assert settle(title, None, None, None) == (None, None, None)


@pytest.mark.parametrize(
    "job, text",
    [
        (1135, "Candidates ranging from 0 to 10+ years of experience considered."),
        (1136, "We typically hire engineers with 1 to 10+ years of experience."),
    ],
)
def test_a_range_open_to_every_level_decides_nothing(job, text):
    assert settle("AI Engineer", None, None, None, text) == (None, None, None)
    assert settle("AI Engineer", "junior", "inferred", text) == ("junior", "inferred", text)


@pytest.mark.parametrize(
    "job, title, level, signal, want",
    [
        (1118, "AI Engineer (m/w/d)", "junior", "2 bis 5 Jahre Berufserfahrung", "mid"),
        (599, "Machine Learning Engineer", "junior", "2-4 years of experience", "mid"),
    ],
)
def test_narrow_ranges_still_decide(job, title, level, signal, want):
    assert settle(title, level, "inferred", signal) == (want, "inferred", signal)


@pytest.mark.parametrize(
    "job, signal",
    [
        (1184, "2-10 years of experience"),
        (2589, "2–10 years of experience"),
    ],
)
def test_a_2_to_10_year_range_still_reads_senior(job, signal):
    """Only a range from 0 or 1 to 10+ welcomes every level; 2-10 is read at its midpoint."""
    assert settle("AI Engineer", "junior", "inferred", signal) == ("senior", "inferred", signal)


def test_depending_on_level_elsewhere_in_the_posting_does_not_silence_the_range():
    text = (
        "Requirements: 2-5 years of experience building ML systems.\n"
        "Salary depending on level of experience."
    )
    assert settle("ML Engineer", None, None, None, text) == ("mid", "inferred", "2-5 years")


# --- HIR-643 follow-up: a title offering several levels as "/" alternatives ---------------


def test_2703_a_title_offering_several_levels_decides_none():
    """Slalom hires at three levels with three pay bands and asks "3+ years"."""
    title = "AI/ML Engineer - Consultant/Senior Consultant/ Principal - (US-CENTRAL)"
    text = (
        "3+ years of experience designing and building data, AI, software, or machine"
        " learning solutions. The targeted base salary range at the Consultant level is"
        " $106,000 - $133,000, at the Senior Consultant level is $133,000 - $166,000, and at"
        " the Principal level is $157,000 - $196,000."
    )
    assert title_level(title) is None
    assert settle(title, None, None, None, text) == (None, None, None)


@pytest.mark.parametrize(
    "title",
    [
        "ML Engineer / Senior ML Engineer",
        "Data Scientist/Senior Data Scientist (m/f/d)",
        "Mid/Senior AI Engineer",
    ],
)
def test_the_same_role_at_several_levels_leaves_the_reading(title):
    assert title_level(title) is None
    assert settle(title, "mid", "inferred", "3+ years") == ("mid", "inferred", "3+ years")


@pytest.mark.parametrize(
    "title, want",
    [
        ("(Senior) AI/ML Engineer (m/f/d)", ("senior", "(Senior)")),  # one optional level
        ("(Senior) GenAI Engineer", ("senior", "(Senior)")),
        ("Senior AI/ML Engineer", ("senior", "Senior")),  # "/" between subjects, not levels
        ("Senior Data/ML Engineer", ("senior", "Senior")),
        ("Senior/Staff ML Engineer", ("senior", "Senior")),  # both alternatives mean senior
    ],
)
def test_a_slash_between_subjects_or_one_bracketed_level_still_decides(title, want):
    assert title_level(title) == want
    assert settle(title, None, None, None)[:2] == ("senior", "stated")


# --- HIR-747: "Senior Associate" in the posting text, and a level-dependent range ---------


def test_3747_a_senior_associate_named_in_the_text_is_mid():
    """PwC: the model stated senior from "As a Senior Associate"; the title names no level.
    An Associate is never senior, in the text as in the title."""
    title = "Cybersecurity, Privacy and Forensics - Agentic AI Engineer"
    signal = "As a Senior Associate"
    assert settle(title, "senior", "stated", signal) == ("mid", "stated", signal)
    assert settle(title, "mid", "stated", signal) == ("mid", "stated", signal)  # settled twice


@pytest.mark.parametrize(
    "signal",
    [
        "Senior Associate Director of AI",
        "As a Senior Associate Manager",
        "Senior ML Engineer",
        # job 3768: mentoring Senior Associates is a senior role's duty
        "Mentor Principal and Senior Associates on scalable design, performance tuning and"
        " research-to-production translation",
    ],
)
def test_a_senior_signal_without_a_senior_associate_stays_senior(signal):
    assert settle("AI Engineer", "senior", "stated", signal) == ("senior", "stated", signal)


def test_a_senior_associate_signal_does_not_override_a_title_level():
    signal = "As a Senior Associate"
    assert settle("Lead AI Engineer", "senior", "stated", signal) == ("senior", "stated", signal)


def test_414_stays_blank_because_its_range_depends_on_the_level():
    """Perplexity: "Minimum 2-6 years ... (depending on seniority level)". A range that
    depends on the level hires at every level and sets none (HIR-643); HIR-747 keeps that."""
    text = " - Minimum 2-6 years of experience on relevant projects (depending on seniority level)"
    title = "Member of Technical Staff (AI Researcher)"
    assert settle(title, None, None, None, text) == (None, None, None)


# --- HIR-913: only experience-related ranges in the text fallback set a level -------------


@pytest.mark.parametrize(
    "text",
    [
        "This is a fixed-term contract for 1-2 years.",
        "Our customers are aged 18-25 years.",
        "You will grow into a lead role within 2-3 years.",
        "We have grown rapidly over the past 3-5 years.",
        "Founded 8-10 years ago",
        "Befristeter Vertrag für 1-2 Jahre.",
        "This is a fixed-term contract for 1-2 years. We value experience.",
        "We have grown rapidly over the past 3-5 years, building deep experience in AI.",
        "Ein Familienunternehmen mit 10–15 Jahren Erfahrung.",
        "Our customers are aged 18-25 years; we require experience in B2C.",
        "2-4 years of experience (depending on seniority level)",
        # Bug Hunter regressions: anchored context rejects non-role ranges even with "experience"
        "We have 5-7 years of experience serving enterprises.",
        "Our team brings 10-15 years of combined experience.",
        "Our founders have 10-15 years of experience in AI.",
        "Seit 5-10 Jahren entwickeln wir Software mit Erfahrung in KI.",
        "In den vergangenen 5-10 Jahren haben wir viel Erfahrung gesammelt.",
        "A 1-2 years contract with opportunity to gain experience.",
        "Grow your career in 2-3 years with hands-on experience.",
        "Your experience helping 3-5 years old startups scale.",
        "Building user experience products for 3-5 years.",
        "Our experience includes 1-2 years, e.g. fixed-term contract.",
        "Opening a new medical Praxis in 3-5 years.",
        "1-2 Jahre dauernder Vertrag mit Erfahrung.",
        "Projektlaufzeit 1-2 Jahre mit Erfahrung in Python.",
        "2-4 years of experience (depending on seniority level). 2-4 years of experience in Python.",
        "2-4 years of experience in Python. 2-4 years of experience (depending on seniority level).",
        # Bug Hunter R2 regressions
        "We have between 5-10 years of experience.",
        "Our team has between 5-10 years of combined experience.",
        "Fixed-term contract of between 1-2 years with great experience.",
        "Our engineering team has 5-10 years of experience.",
        "Wir bringen 5-10 Jahre Erfahrung mit.",
        "Unsere Gründer haben 10-15 Jahre Erfahrung.",
        "The startup has 5-10 years of experience.",
        "The contract lasts 1-2 years with great experience.",
        "Der Vertrag läuft 1-2 Jahre mit Erfahrung.",
        "2-4 years of experience in Node.js (depending on seniority level).",
        "Our experience includes 1-2 years, e.g. fixed-term.",
        "Unsere Erfahrung: 1-2 Jahre, z.B. befristeter Vertrag.",
        # Bug Hunter R3 regressions
        "Join a company with 10-15 years of experience.",
        "Verstärke ein Unternehmen mit 10-15 Jahren Erfahrung.",
        "The contract lasts for 1-2 years with great experience.",
        "Our experience includes 1-2 years, e.g., fixed-term.",
    ],
)
def test_non_experience_ranges_in_text_leave_null_reading_empty(text):
    assert settle("AI Engineer", None, None, None, text) == (None, None, None)


@pytest.mark.parametrize(
    "text, want",
    [
        ("2-4 years of experience", ("mid", "inferred", "2-4 years")),
        # job 4556: 3–5+ midpoint is 4.0 -> mid
        (
            "3–5+ years of experience in AI/ML engineering or software development",
            ("mid", "inferred", "3–5+ years"),
        ),
        ("Experience: 5-7 years", ("senior", "inferred", "5-7 years")),
        ("2–4 Jahre Berufserfahrung", ("mid", "inferred", "2–4 Jahre")),
        ("2–4 Jahre Berufspraxis in Python", ("mid", "inferred", "2–4 Jahre")),
        ("2-4 years background in software engineering", ("mid", "inferred", "2-4 years")),
        ("Berufserfahrung: mind. 2–4 Jahre", ("mid", "inferred", "2–4 Jahre")),
        ("Experience, e.g. 2-4 years.", ("mid", "inferred", "2-4 years")),
        ("Experience with Python 3.12 (2-4 years).", ("mid", "inferred", "2-4 years")),
        ("Experience with .NET (2-4 years).", ("mid", "inferred", "2-4 years")),
        # Bug Hunter regressions: legitimate experience near unrelated non-experience phrases
        (
            "Founded in 2015, we need 3-5 years of experience.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "2-4 years of experience with a fixed-term contract.",
            ("mid", "inferred", "2-4 years"),
        ),
        (
            "We offer a fixed-term contract and require 2-4 years of experience.",
            ("mid", "inferred", "2-4 years"),
        ),
        (
            "3-5 years of experience working with children aged 6-12.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "3-5 years of experience and the chance to grow into a Tech Lead.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "3-5 years of experience, ideally starting within 4 weeks.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "3-5 years of experience in den nächsten Projekten.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "3-5 years of experience in the next 6 months.",
            ("mid", "inferred", "3-5 years"),
        ),
        ("Experience with Node.js (2-4 years)", ("mid", "inferred", "2-4 years")),
        ("Experience with ASP.NET (2-4 years)", ("mid", "inferred", "2-4 years")),
        ("Experience with Python 3.x (2-4 years)", ("mid", "inferred", "2-4 years")),
        ("2-4 years of e.g. Python experience", ("mid", "inferred", "2-4 years")),
        (
            "2-4 years of experience. 2–4 years of experience.",
            ("mid", "inferred", "2-4 years"),
        ),
        (
            "We require between 2-4 years of experience.",
            ("mid", "inferred", "2-4 years"),
        ),
        # Bug Hunter R2 regressions
        (
            "2-4 years of experience; salary is 60-80k depending on level.",
            ("mid", "inferred", "2-4 years"),
        ),
        (
            "Join our team with 2-4 years of experience in Python.",
            ("mid", "inferred", "2-4 years"),
        ),
        (
            "Support our team with 3-5 years of experience in ML.",
            ("mid", "inferred", "3-5 years"),
        ),
        (
            "Verstärke unser Team mit 3-5 Jahren Erfahrung in Python.",
            ("mid", "inferred", "3-5 Jahren"),
        ),
        (
            "Join our company with 2-4 years of experience in Python.",
            ("mid", "inferred", "2-4 years"),
        ),
        ("2-4 years contract management experience", ("mid", "inferred", "2-4 years")),
        ("2-4 years contract-management experience", ("mid", "inferred", "2-4 years")),
        ("Experience with React.js (2-4 years)", ("mid", "inferred", "2-4 years")),
        ("U.K. experience: 2-4 years", ("mid", "inferred", "2-4 years")),
    ],
)
def test_experience_ranges_in_text_still_set_level(text, want):
    assert settle("AI Engineer", None, None, None, text) == want


def test_non_experience_range_does_not_silence_single_experience_range():
    text = "This is a fixed-term contract for 1-2 years. You bring 3-5 years of experience."
    assert settle("AI Engineer", None, None, None, text) == ("mid", "inferred", "3-5 years")
