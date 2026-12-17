import hashlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

from app import db

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "track_postings_hir1012.py"
_spec = importlib.util.spec_from_file_location("track_postings_hir1012", SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

NOW = "2026-12-17T12:00:00Z"
CHOICE_TEXT = "Join us on one of our tracks: choose one of Typescript, Python, DevOps, AI or Data."


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "t.db"
    c = db.connect(p)
    db.migrate(c)
    _add(
        c,
        1884,
        "Almedia",
        "Junior Engineer (Typescript / Python / DevOps / AI / Data)",
        CHOICE_TEXT,
        [
            ("typescript", "required", 1),
            ("python", "required", 1),
            ("docker", "nice_to_have", None),
        ],
    )
    _add(
        c,
        75,
        "Almedia",
        "Junior Engineer (Typescript / Python / DevOps / AI / Data)",
        CHOICE_TEXT,
        [("python", "required", None)],
        duplicate_of=1884,
    )
    # A slash in the title, no choice in the text: skipped.
    _add(c, 10, "Acme", "Backend / Platform Engineer", "Python and Go, both required.", [])
    # A choice in the text, but the only slash is the gender marker: skipped.
    _add(c, 11, "Beta", "Data Engineer (m/w/d)", "Bewirb dich für einer der folgenden Teams.", [])
    # German two-track posting: found.
    _add(
        c,
        12,
        "Gamma",
        "ML Engineer / Data Scientist (m/w/d)",
        "Du arbeitest in einer der folgenden Rollen.",
        [("python", "required", None)],
    )
    c.close()
    return p


def _add(conn, job_id, company, title, text, skills, duplicate_of=None):
    conn.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
        " last_seen, extracted_version, duplicate_of)"
        " VALUES (?, ?, ?, ?, 'Berlin', ?, '2026-12-01T00:00:00Z', '2026-12-16T00:00:00Z', 'x1', ?)",
        (job_id, company, title, title.lower(), text, duplicate_of),
    )
    for skill, req, group in skills:
        conn.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, taxonomy_version,"
            " extractor_version, alternative_group) VALUES (?, ?, ?, 'q', 1, 'x1', ?)",
            (job_id, skill, req, group),
        )
    conn.commit()


def test_finds_two_track_postings_and_skips_the_rest(path):
    conn = db.connect_readonly(path)
    found = {f["id"]: f for f in script.track_postings(conn, NOW)}
    assert set(found) == {75, 1884, 12}
    assert found[1884]["required"] == 2
    assert found[1884]["phrase"].lower() == "one of our tracks"
    assert found[12]["phrase"] == "einer der folgenden"
    assert found[75]["open"] is False  # a retired copy is never open
    assert found[1884]["open"] is True


def test_title_rule():
    assert script.title_names_tracks("Junior Engineer (Typescript / Python / DevOps)")
    assert not script.title_names_tracks("Data Engineer (m/w/d)")
    assert not script.title_names_tracks("Data Engineer (f/m/x/d)")
    assert not script.title_names_tracks("Data Engineer")


def test_job_skills_lists_requirement_and_group(path):
    conn = db.connect_readonly(path)
    job = script.job_skills(conn, 1884)
    assert job["skills"] == [
        {"skill_id": "docker", "requirement": "nice_to_have", "alternative_group": None},
        {"skill_id": "python", "requirement": "required", "alternative_group": 1},
        {"skill_id": "typescript", "requirement": "required", "alternative_group": 1},
    ]
    assert script.job_skills(conn, 999) is None


@pytest.mark.parametrize("args", [[], ["--apply"]])
def test_writes_nothing_with_or_without_apply(path, args):
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    out = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env={"HIRING_RADAR_DB": str(path), "PATH": ""},
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
    ).stdout
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert "job 1884: 'Almedia'" in out
    assert "python                           required      1" in out
    assert "3 found" in out
    assert "Backend / Platform" not in out


def test_repair_guard_accepts_it():
    spec = importlib.util.spec_from_file_location(
        "repair_guard", ROOT / "scripts" / "repair_guard.py"
    )
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert guard.check("track_postings_hir1012.py") is None
