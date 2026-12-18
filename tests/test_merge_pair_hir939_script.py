"""scripts/merge_pair_hir939.py (HIR-939): job 4341 is folded into job 1058, the two are told to
be one posting by company and text, and the fold never puts Remote (EU) on the kept job."""

import importlib.util

import pytest

from app import db, geo

R = geo.REMOTE_EU
FOUR = {"Berlin", "Hamburg", "Frankfurt", "Munich"}
TITLE = "Senior AI Engineer & Consultant – Agentic Product Development (w|m|d)"
TEXT = (
    "Standort(e): Berlin, Frankfurt a.M., Hamburg, Karlsruhe, Köln, Mannheim, München, Nürnberg, "
    "Stuttgart. Software und IaC werden künftig nicht mehr nur geschrieben, sondern im "
    "Zusammenspiel von Mensch und KI-Agenten entwickelt, getestet und betrieben. Als AI Engineer "
    "gestaltest du genau diesen Wandel. Du übersetzt fachliche Anforderungen in klare "
    "Spezifikationen, entwickelst daraus gemeinsam mit KI-Agenten digitale Produkte."
)


def _load_script():
    spec = importlib.util.spec_from_file_location("merge939", "scripts/merge_pair_hir939.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _add(c, job_id, title, places, company="BridgingIT GmbH", text=TEXT):
    c.execute(
        "INSERT INTO job (id, company, title, title_key, city, description_text, first_seen,"
        " last_seen) VALUES (?,?,?,'x','Berlin',?,'2026-12-01','2026-12-16')",
        (job_id, company, title, text),
    )
    c.execute(
        "INSERT INTO job_source (job_id, source, url, first_seen, last_seen)"
        " VALUES (?,'url',?,'2026-12-01','2026-12-16')",
        (job_id, f"https://x/{job_id}"),
    )
    for p in places:
        c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?,?)", (job_id, p))


@pytest.fixture
def path(tmp_path, monkeypatch):
    p = tmp_path / "r.db"
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    c = db.connect(str(p))
    db.migrate(c)
    _add(c, 1058, TITLE, FOUR)
    c.execute("INSERT INTO job_place_removed VALUES (1058, ?, '2026-12-16', 'HIR-939')", (R,))
    _add(c, 4341, TITLE + " (Remote / Mobil möglich)", FOUR | {R}, text=TEXT + " Bewirb dich.")
    _add(c, 900, TITLE, FOUR)  # the same posting again, but no pair names it
    c.commit()
    c.close()
    return p


def _sql(path, sql, *args):
    c = db.connect(str(path))
    rows = [tuple(r) for r in c.execute(sql, args)]
    c.commit()
    c.close()
    return rows


def _dump(path):
    return {
        t: _sql(path, f"SELECT * FROM {t} ORDER BY 1, 2")
        for t in ("job", "job_source", "job_place", "job_place_removed")
    }


def _places(path, job_id):
    return {r[0] for r in _sql(path, "SELECT place FROM job_place WHERE job_id=?", job_id)}


def test_dry_run_writes_nothing(path, capsys):
    before = _dump(path)
    _load_script().main([])
    out = capsys.readouterr().out
    assert "→ merged into #1058" in out
    assert "dry run: 1 of 1 pair would be folded, nothing written" in out
    assert _dump(path) == before


def test_apply_folds_the_pair_without_bringing_remote_eu_back(path, capsys):
    _load_script().main(["--apply"])
    assert dict(_sql(path, "SELECT id, duplicate_of FROM job")) == {
        1058: None,
        4341: 1058,
        900: None,
    }
    assert _places(path, 1058) == FOUR
    assert _sql(path, "SELECT job_id, place FROM job_place_removed") == [(1058, R)]
    links = _sql(path, "SELECT url FROM job_source WHERE job_id=1058 ORDER BY url")
    assert links == [("https://x/1058",), ("https://x/4341",)]
    assert _places(path, 900) == FOUR
    capsys.readouterr()
    _load_script().main(["--apply"])
    assert "skipped, #4341 is already retired into #1058" in capsys.readouterr().out


def test_remote_eu_is_not_added_even_when_nothing_recorded_it_as_taken_off(path):
    _sql(path, "DELETE FROM job_place_removed")
    _load_script().main(["--apply"])
    assert _places(path, 1058) == FOUR


def test_a_place_taken_off_the_copy_stays_free_on_the_kept_job(path):
    """4341's own record of a place taken off does not bar a city 1058 holds."""
    _sql(path, "DELETE FROM job_place WHERE job_id=4341 AND place='Munich'")
    _sql(path, "INSERT INTO job_place_removed VALUES (4341,'Munich','2026-12-16','x')")
    _load_script().main(["--apply"])
    assert _places(path, 1058) == FOUR
    assert _sql(path, "SELECT job_id, place FROM job_place_removed") == [(1058, R)]


@pytest.mark.parametrize("extra, folded", [(7, True), (12, False)])
def test_how_alike_the_texts_must_be(path, extra, folded):
    """A board's few added lines (0.89 alike, as the stored pair is) still fold; more do not."""
    mod = _load_script()
    text = TEXT + "".join(f" zusatz{i}" for i in range(extra))
    _sql(path, "UPDATE job SET description_text=? WHERE id=4341", text)
    same = mod.dedup.similarity(TEXT, text)
    assert (0.85 <= same < 0.9) if folded else same < 0.85
    mod.main(["--apply"])
    assert _sql(path, "SELECT duplicate_of FROM job WHERE id=4341") == [(1058 if folded else None,)]


@pytest.mark.parametrize(
    "change, reason",
    [
        ("UPDATE job SET company='Acme' WHERE id=4341", "not the same company"),
        (
            "UPDATE job SET description_text='Data Engineer. Spark.' WHERE id=4341",
            "the texts are only",
        ),
        ("UPDATE job SET duplicate_of=900 WHERE id=1058", "#1058 is already retired into #900"),
    ],
)
def test_a_pair_that_is_no_longer_one_posting_is_skipped(path, capsys, change, reason):
    _sql(path, change)
    before = _dump(path)
    _load_script().main(["--apply"])
    assert reason in capsys.readouterr().out
    assert _dump(path) == before


def test_the_repair_workflow_accepts_the_script():
    from scripts import repair_guard

    assert repair_guard.check("merge_pair_hir939.py") is None
