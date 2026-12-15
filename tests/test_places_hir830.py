"""HIR-830: Celonis job 1680 kept Remote (EU) because its stored text still holds HTML tags
that hide "a relocation opportunity to Germany" from the place rules. The wording is the
posting's own; the tags are the kind an Arbeitnow description carries."""

import html
import importlib.util

import pytest

from app import db, geo
from app.html_text import clean_posting_text
from app.ingest import ingest_one
from app.sources import Posting, arbeitnow

R = geo.REMOTE_EU
TITLE = "Principal Enterprise Architect - AI & Cloud Integrations"
URL = (
    "https://www.arbeitnow.nl/jobs/companies/celonis/"
    "remote-principal-enterprise-architect-ai-cloud-integrations-162065"
)
MARKUP = (
    "<p><strong>The Role:</strong></p><p>This is an excellent career step if you’re looking for "
    "a relocation opportunity to <strong>Germany</strong>. Right to work in the region and "
    "fluent German will be required.</p><ul><li><strong>Work-Life Integration:</strong> Enjoy "
    "Unlimited PTO (in applicable regions) and generous PTO globally, as well as a flexible "
    "hybrid work model that balances remote focus with vibrant office collaboration.</li></ul>"
)
CLEAN = clean_posting_text(MARKUP)
EU_REMOTE = "<p>Work <strong>remotely</strong> from anywhere in <strong>Europe</strong>.</p>"

# (id, title, text, places)
JOBS = [
    (1680, TITLE, MARKUP, [R]),
    (5000, "AI Engineer", EU_REMOTE, [R]),  # marked up, placed the same either way
    (5001, TITLE, MARKUP, [R]),  # reads like 1680 but is not named: listed, not changed
    (5002, TITLE, CLEAN, [R]),  # no markup: stored and shown text are one
]


def _load_script():
    spec = importlib.util.spec_from_file_location("fix830", "scripts/fix_places_hir830.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id = ?", (job_id,))}


def _texts(conn):
    return [tuple(r) for r in conn.execute("SELECT id, description_text FROM job ORDER BY id")]


@pytest.fixture
def empty(tmp_path):
    c = db.connect(str(tmp_path / "r.db"))
    db.migrate(c)
    return c


@pytest.fixture
def conn(empty):
    for job_id, title, text, places in JOBS:
        row = {
            "id": job_id,
            "company": "Celonis",
            "title": title,
            "location_raw": "Remote",
            "description_text": text,
            "city": places[0],
        }
        notnull = [
            r[1]
            for r in empty.execute("PRAGMA table_info(job)")
            if r[3] and r[4] is None and not r[5]
        ]
        row.update({c: f"{c}{job_id}" for c in notnull if c not in row})
        empty.execute(
            f"INSERT INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        )
        empty.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
            " VALUES (?, 'arbeitnow', ?, ?, '2026-11-22', '2026-11-25')",
            (job_id, str(job_id), URL),
        )
    empty.commit()
    return empty


def test_the_stored_markup_is_what_hides_the_wording():
    assert geo.places_of("Remote", TITLE, MARKUP, URL) == [R]
    assert geo.places_of("Remote", TITLE, CLEAN, URL) == []


def test_dry_run_changes_nothing(conn):
    texts = _texts(conn)
    lines = _load_script().fix(conn, commit=False)
    assert lines[-1] == "1 places taken off"
    assert not any("skipped" in line for line in lines)
    assert all(_places(conn, j[0]) == set(j[3]) for j in JOBS)
    assert _texts(conn) == texts


def test_apply_takes_remote_eu_off_1680_and_changes_no_other_job_or_text(conn):
    texts = _texts(conn)
    lines = _load_script().fix(conn, commit=True)
    assert [line for line in lines if line.startswith("look:")] == [
        f"look: job 5001 {TITLE!r}: stored text gives Remote (EU), shown text gives no place,"
        " now under Remote (EU), not changed"
    ]
    assert _places(conn, 1680) == set()
    assert conn.execute("SELECT city FROM job WHERE id = 1680").fetchone()[0] is None
    assert all(_places(conn, j[0]) == {R} for j in JOBS[1:])
    removed = [tuple(r) for r in conn.execute("SELECT job_id, place FROM job_place_removed")]
    assert removed == [(1680, R)]
    assert _texts(conn) == texts
    # A second run finds nothing left to do.
    assert _load_script().fix(conn, commit=True)[-1] == "0 places taken off"


def test_a_job_whose_shown_text_is_remote_in_europe_is_skipped(conn):
    conn.execute("UPDATE job SET description_text = ? WHERE id = 1680", (EU_REMOTE,))
    conn.commit()
    lines = _load_script().fix(conn, commit=True)
    assert "job 1680: skipped, today's reader does not agree" in lines
    assert _places(conn, 1680) == {R}


@pytest.mark.parametrize("encode", [str, html.escape, lambda m: f"<div><p>{html.escape(m)}</p>"])
@pytest.mark.parametrize("markup, places", [(MARKUP, set()), (EU_REMOTE, {R})])
def test_a_new_arbeitnow_posting_with_markup_is_placed_as_its_clean_text(
    empty, encode, markup, places
):
    """Ingest cleans a posting before the place rules read it, however its tags arrive."""
    [p] = arbeitnow.parse(
        {
            "data": [
                {
                    "slug": "ai-engineer-162065",
                    "title": "AI Engineer",
                    "company_name": "Celonis",
                    "location": "Remote",
                    "remote": True,
                    "url": URL,
                    "description": encode(markup),
                }
            ]
        }
    )
    clean = Posting("url", "c", URL, "Other", "AI Engineer", "Remote", clean_posting_text(markup))
    for posting in (p, clean):
        job_id = ingest_one(empty, posting, require_city=False).job_id
        assert _places(empty, job_id) == places


def test_repair_script_passes_the_repair_workflow_guard():
    from scripts import repair_guard

    assert repair_guard.check("fix_places_hir830.py") is None
