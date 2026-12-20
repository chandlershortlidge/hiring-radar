"""scripts/compare_thin_listings_hir1005.py (HIR-1005): prints both jobs of each pair, opens
only the thin listing's links, names the same-employer job closest to the opened page, and
writes nothing."""

import hashlib
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import db
from app.posting_check import Page

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import repair_guard  # noqa: E402


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "compare1005", "scripts/compare_thin_listings_hir1005.py"
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["compare1005"] = mod
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load_script()


# One instant for every row the tests write (HIR-1145): reading the clock per row let a job
# and its own link straddle a second, so the link looked older than its job.
CLOCK = datetime.now(timezone.utc)


def _ago(days):
    t = CLOCK - timedelta(days=days)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _words(tag, n=120):
    return " ".join(f"{tag}word{i}" for i in range(n))


def _add(c, job_id, company, title, text, url):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, description_text, first_seen,"
        " last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (job_id, company, title, title.lower(), text, _ago(10), _ago(1)),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, 'jsearch', ?, ?, ?, ?)",
        (job_id, str(job_id), url, _ago(10), _ago(1)),
    )
    c.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Seattle')", (job_id,))


def _build(tmp_path, monkeypatch):
    p = tmp_path / "db.sqlite"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    _add(c, 1386, "Axon", "Senior ML Engineer", _words("fusion"), "https://axon/1386")
    _add(c, 1382, "Axon", "Perception Engineer", _words("radar"), "https://axon/1382")
    _add(
        c,
        1542,
        "Axon",
        "Senior ML Engineer: Sensor Fusion",
        "Two short lines.",
        "https://board/1542",
    )
    _add(c, 3989, "BaFin", "AI Engineer", _words("bafin"), "https://bafin/3989")
    _add(c, 2634, "BaFin", "AI Engineer (w/m/d)", "Four sentences.", "https://board/2634")
    _add(c, 7, "Elsewhere", "Unrelated", _words("fusion"), "https://other/7")
    c.commit()
    c.close()
    return p


def _digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_opens_only_the_thin_listings_links_and_names_the_closest_job(tmp_path, monkeypatch):
    p = _build(tmp_path, monkeypatch)
    monkeypatch.setattr(SCRIPT.time, "sleep", lambda s: None)
    opened = []

    def fetch(url):
        opened.append(url)
        # The board's full page is the 1386 posting with a header of its own.
        return Page(200, f"<html><body><h1>Apply</h1><p>{_words('fusion')}</p></body></html>")

    monkeypatch.setattr(SCRIPT.posting_check, "fetch", fetch)
    conn = db.connect_readonly(p)
    out = "\n".join(SCRIPT.compare(conn, 1542, 1386, SCRIPT.now_iso(), fetch))
    assert opened == ["https://board/1542"]
    assert "#1542: Axon · Senior ML Engineer: Sensor Fusion — open" in out
    assert "https://axon/1386" in out  # the original's links are listed, not opened
    assert "page held by #1386: 99." in out  # all but the page's own header
    # Same employer only, best first: 1386 then 1382; job 7 (another employer) is not listed.
    closest = out.split("closest jobs of Axon: ")[1].splitlines()[0]
    assert closest.startswith("#1386 99.") and "#1382" in closest and "#7" not in closest
    assert "#1542 " not in closest


def test_a_link_that_does_not_answer_is_reported_not_fatal(tmp_path, monkeypatch):
    p = _build(tmp_path, monkeypatch)

    def fetch(url):
        raise OSError("timed out")

    conn = db.connect_readonly(p)
    out = "\n".join(SCRIPT.compare(conn, 2634, 3989, SCRIPT.now_iso(), fetch))
    assert "opened https://board/2634: no answer (OSError: timed out)" in out


def test_a_missing_job_is_said_and_nothing_is_opened(tmp_path, monkeypatch):
    p = _build(tmp_path, monkeypatch)
    conn = db.connect_readonly(p)

    def fetch(url):
        raise AssertionError("must not open a link")

    out = "\n".join(SCRIPT.compare(conn, 9999, 3989, SCRIPT.now_iso(), fetch))
    assert "#9999: not in the database" in out


def test_main_writes_nothing_with_or_without_apply(tmp_path, monkeypatch, capsys):
    p = _build(tmp_path, monkeypatch)
    before = _digest(p)
    monkeypatch.setattr(SCRIPT.time, "sleep", lambda s: None)
    monkeypatch.setattr(SCRIPT.posting_check, "fetch", lambda url: Page(404))
    assert SCRIPT.main([]) == 0
    out = capsys.readouterr().out
    assert "== #1542" in out and "== #2634" in out and "status 404" in out
    assert SCRIPT.main(["--apply"]) == 0
    assert "nothing to apply" in capsys.readouterr().out
    assert _digest(p) == before


def test_the_repair_workflow_accepts_it():
    assert repair_guard.check("compare_thin_listings_hir1005.py") is None


def test_a_very_short_job_does_not_outrank_the_full_posting(tmp_path, monkeypatch):
    """HIR-1184: the score is how much of the page a job holds, so a job of a few words
    that the page happens to contain no longer scores 100% and comes first."""
    p = _build(tmp_path, monkeypatch)
    c = db.connect(str(p))
    page_words = _words("fusion", 600)
    c.execute("UPDATE job SET description_text = ? WHERE id = 1386", (_words("fusion", 500),))
    _add(c, 1390, "Axon", "Stub", " ".join(page_words.split()[:8]), "https://axon/1390")
    c.commit()
    c.close()
    monkeypatch.setattr(SCRIPT.time, "sleep", lambda s: None)
    conn = db.connect_readonly(p)
    out = "\n".join(
        SCRIPT.compare(
            conn, 1542, 1386, SCRIPT.now_iso(), lambda u: Page(200, f"<p>{page_words}</p>")
        )
    )
    closest = out.split("closest jobs of Axon: ")[1].splitlines()[0]
    assert closest.startswith("#1386 83.")
    assert "#1390 1.0% Stub" in closest


def test_the_possible_original_is_listed_though_closed_and_named_differently(tmp_path, monkeypatch):
    """HIR-1184: BaFin's two spellings give two company keys, and 3989 has closed; the
    closest list still names it."""
    p = _build(tmp_path, monkeypatch)
    c = db.connect(str(p))
    c.execute(
        "UPDATE job SET company = 'Bundesanstalt für Finanzdienstleistungsaufsicht',"
        " last_seen = ? WHERE id = 3989",
        (_ago(200),),
    )
    c.execute(
        "UPDATE job SET company = 'Bundesanstalt für Finanzdienstleistungsaufsicht (BaFin)'"
        " WHERE id = 2634"
    )
    c.commit()
    c.close()
    monkeypatch.setattr(SCRIPT.time, "sleep", lambda s: None)
    conn = db.connect_readonly(p)
    out = "\n".join(
        SCRIPT.compare(
            conn, 2634, 3989, SCRIPT.now_iso(), lambda u: Page(200, f"<p>{_words('bafin')}</p>")
        )
    )
    assert "#3989: " in out and " — closed;" in out
    closest = out.split("closest jobs of ")[1].splitlines()[0]
    assert "#3989 100.0% AI Engineer" in closest


def test_the_possible_original_stays_listed_when_three_others_hold_more(tmp_path, monkeypatch):
    """HIR-1184 review: the list is cut to three after sorting; the original is added back
    at the end when three other jobs of the employer hold more of the page."""
    p = _build(tmp_path, monkeypatch)
    c = db.connect(str(p))
    page_words = _words("fusion", 200)
    for job_id in (1401, 1402, 1403):
        _add(c, job_id, "Axon", f"Other {job_id}", page_words, f"https://axon/{job_id}")
    c.execute("UPDATE job SET description_text = ? WHERE id = 1386", (_words("fusion", 60),))
    c.commit()
    c.close()
    monkeypatch.setattr(SCRIPT.time, "sleep", lambda s: None)
    conn = db.connect_readonly(p)
    out = "\n".join(
        SCRIPT.compare(
            conn, 1542, 1386, SCRIPT.now_iso(), lambda u: Page(200, f"<p>{page_words}</p>")
        )
    )
    listed = out.split("closest jobs of Axon: ")[1].splitlines()[0].split(", ")
    assert [x.split()[0] for x in listed] == ["#1403", "#1402", "#1401", "#1386"]
