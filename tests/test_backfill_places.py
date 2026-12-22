"""Stored jobs gain the tracked cities their location names (HIR-331)."""

import re

import pytest

from app import __main__ as cli
from app import backfill_places as bp
from app import db, discover, geo, queries
from app.sources import brave

NOW = "2026-11-19T00:00:00Z"
SQL = (
    "INSERT INTO job (company, title, city, location_raw, description_text, first_seen, last_seen)"
    " VALUES (?, 'AI Engineer', ?, ?, ?, ?, ?)"
)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def add(conn, company, city, location, first="2026-11-10T00:00:00Z", last=NOW, text="jd"):
    job_id = conn.execute(SQL, (company, city, location, text, first, last)).lastrowid
    conn.commit()
    return job_id


def places(conn, job_id):
    return {r[0] for r in conn.execute("SELECT place FROM job_place WHERE job_id=?", (job_id,))}


def track(monkeypatch, city, *aliases):
    """`city` becomes a tracked city, as a launch PR makes it."""
    cities = {**geo.CITIES, city: aliases or (city.lower(),)}
    monkeypatch.setattr(geo, "CITIES", cities)
    monkeypatch.setattr(bp, "CITIES", cities)
    monkeypatch.setattr(
        geo,
        "_PATTERNS",
        {
            c: re.compile(r"\b(" + "|".join(map(re.escape, a)) + r")\b", re.I)
            for c, a in cities.items()
        },
    )


def test_a_berlin_job_naming_paris_gains_paris_once_paris_is_tracked(conn, monkeypatch):
    job = add(conn, "Acme", "Berlin", "Berlin, Paris")
    assert bp.backfill(conn).gains == []  # Paris not a city yet
    track(monkeypatch, "Paris")
    assert bp.backfill(conn).counts() == {"Paris": 1}
    assert places(conn, job) == {"Berlin", "Paris"}
    assert conn.execute("SELECT city FROM job WHERE id=?", (job,)).fetchone()[0] == "Berlin"


def test_a_second_run_adds_nothing(conn, monkeypatch):
    add(conn, "Acme", "Berlin", "Berlin, Paris")
    track(monkeypatch, "Paris")
    assert bp.backfill(conn).counts() == {"Paris": 1}
    assert bp.backfill(conn).gains == []


def test_dry_run_writes_nothing(conn, monkeypatch):
    job = add(conn, "Acme", "Berlin", "Berlin, Paris")
    track(monkeypatch, "Paris")
    b = bp.backfill(conn, apply=False)
    assert b.counts() == {"Paris": 1} and not b.applied
    assert places(conn, job) == {"Berlin"}
    assert "dry run, nothing written" in "\n".join(bp.report_lines(b))


def test_a_closed_job_is_backfilled_and_counts_only_when_it_was_open(conn, monkeypatch):
    closed = add(
        conn,
        "OldCo",
        "Berlin",
        "Berlin; Paris",
        first="2026-06-01T00:00:00Z",
        last="2026-07-01T00:00:00Z",
        text="a full posting " * queries.MIN_TEXT_CHARS,
    )  # the chart skips fragments
    # ... and jobs the model has not read yet (HIR-914)
    conn.execute("UPDATE job SET extracted_version='t', read_version='t' WHERE id=?", (closed,))
    track(monkeypatch, "Paris")
    assert bp.backfill(conn).counts() == {"Paris": 1}
    assert places(conn, closed) == {"Berlin", "Paris"}
    paris = lambda window: queries.city_totals(  # noqa: E731
        conn, queries.make_filters(set(), cities=["Paris"], window=window), NOW
    ).get("Paris", 0)
    # Closed in July: not open now, not in the last 90 days, but in all-time.
    assert (paris("open"), paris("90d"), paris("all")) == (0, 0, 1)
    total, _ = queries._open_during(
        conn,
        queries.make_filters(set(), cities=["Paris"], window="all"),
        "2026-06-10T00:00:00Z",
        "2026-06-20T00:00:00Z",
    )
    assert total == 1  # counted in the weeks it was open


def test_city_limits_the_run_to_that_city(conn, monkeypatch):
    job = add(conn, "Acme", "Berlin", "Berlin, Paris, Munich")
    track(monkeypatch, "Paris")
    assert bp.backfill(conn, city="Paris").counts() == {"Paris": 1}
    assert places(conn, job) == {"Berlin", "Paris"}
    with pytest.raises(ValueError):
        bp.backfill(conn, city="Atlantis")


def test_remote_eu_is_never_added(conn):
    job = add(conn, "Acme", None, "Remote", text="We are a fully remote team across Europe.")
    assert geo.places_of("Remote", "AI Engineer", "We are a fully remote team across Europe.") == [
        geo.REMOTE_EU
    ]
    assert bp.backfill(conn).gains == [] and places(conn, job) == set()


def test_posting_text_alone_never_adds_a_city(conn, monkeypatch):
    job = add(
        conn, "Acme", "Berlin", "Berlin", text="Work with our Paris office and clients in Paris."
    )
    track(monkeypatch, "Paris")
    assert bp.backfill(conn).gains == [] and places(conn, job) == {"Berlin"}


def test_a_job_gaining_more_than_three_cities_is_listed_for_a_look(conn):
    job = add(conn, "Everywhere", "Berlin", "Berlin, Munich, Hamburg, Frankfurt, New York")
    conn.execute("DELETE FROM job_place WHERE job_id=? AND place != 'Berlin'", (job,))
    conn.commit()
    b = bp.backfill(conn, apply=False)
    assert [g.job_id for g in b.many()] == [job]
    assert "for a look" in "\n".join(bp.report_lines(b))


def test_the_launch_runs_the_backfill_for_the_launched_city(conn, monkeypatch, capsys):
    job = add(conn, "Acme", "Berlin", "Berlin, Paris")
    track(monkeypatch, "Paris")
    monkeypatch.setattr(geo, "ACTIVE_CITIES", (*geo.ACTIVE_CITIES, "Paris"))
    monkeypatch.setattr(geo, "REGION_OF", {**geo.REGION_OF, "Paris": geo.EUROPE})  # HIR-369
    monkeypatch.setattr(cli, "open_db", lambda: conn)
    monkeypatch.setattr(brave, "api_key", lambda: "k")
    monkeypatch.setattr(discover, "run", lambda *a, **k: discover.Report())
    cli.main(["discover-boards", "--launch", "Paris"])
    assert places(conn, job) == {"Berlin", "Paris"}
    out = capsys.readouterr().out
    assert "Paris: 1" in out and "job " in out


def test_a_dry_run_launch_reports_the_gain_and_writes_nothing(conn, monkeypatch, capsys):
    job = add(conn, "Acme", "Berlin", "Berlin, Paris")
    track(monkeypatch, "Paris")
    monkeypatch.setattr(geo, "ACTIVE_CITIES", (*geo.ACTIVE_CITIES, "Paris"))
    monkeypatch.setattr(geo, "REGION_OF", {**geo.REGION_OF, "Paris": geo.EUROPE})  # HIR-369
    monkeypatch.setattr(cli, "open_db", lambda: conn)
    monkeypatch.setattr(brave, "api_key", lambda: "k")
    monkeypatch.setattr(discover, "run", lambda *a, **k: discover.Report())
    cli.main(["discover-boards", "--launch", "Paris", "--dry-run"])
    assert places(conn, job) == {"Berlin"}
    assert "would gain" in capsys.readouterr().out


def test_a_federal_board_job_gains_the_cities_its_standorte_line_lists(conn):
    """HIR-518: stored as "Berlin" only, its text names six places; the tracked ones are
    added. HIR-652 made the "Standorte:" line count for every source, not only the federal
    job board, so the other board's copy gains them too."""
    text = (
        "Consultant\n\nStandorte: Berlin, Düsseldorf, Frankfurt, Hamburg, Köln, München\n\nPython"
    )
    federal = add(conn, "Deloitte", "Berlin", "Berlin", text=text)
    other = add(conn, "Other", "Berlin", "Berlin", text=text)
    for job_id, source in ((federal, "arbeitsagentur"), (other, "greenhouse")):
        conn.execute(
            "INSERT INTO job_source (job_id, source, source_job_id, first_seen, last_seen)"
            " VALUES (?, ?, ?, ?, ?)",
            (job_id, source, f"s{job_id}", NOW, NOW),
        )
    conn.commit()
    result = bp.backfill(conn)
    assert [(g.job_id, g.cities) for g in result.gains] == [
        (federal, ["Hamburg", "Frankfurt", "Munich"]),
        (other, ["Hamburg", "Frankfurt", "Munich"]),
    ]
    assert places(conn, federal) == {"Berlin", "Hamburg", "Frankfurt", "Munich"}
    assert places(conn, other) == {"Berlin", "Hamburg", "Frankfurt", "Munich"}
    assert bp.backfill(conn).gains == []


MUNICH_TEXT = "The team is based in Munich. You will work from our Munich office."


def _source(conn, job_id, source, url, sid):
    conn.execute(
        "INSERT INTO job_source (job_id, source, source_job_id, url, first_seen, last_seen)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (job_id, source, sid, url, NOW, NOW),
    )
    conn.commit()


def test_a_jooble_job_filed_under_the_search_town_stays_munich_only(conn):
    """HIR-846: Jooble filed it under the town of the search ("Berlin"); with its link the
    place rules read Munich, as collection did. Without the link the backfill added Berlin."""
    job = add(conn, "Acme", "Munich", "Berlin", text=MUNICH_TEXT)
    _source(conn, job, "jsearch", "https://de.jooble.org/desc/123", "j1")
    assert places(conn, job) == {"Munich"}
    assert bp.backfill(conn).gains == []
    assert places(conn, job) == {"Munich"}


def test_the_link_read_is_the_first_sightings_the_stored_location_came_from(conn):
    """HIR-846: the stored location is the first sighting's, so its link is the one read."""
    job = add(conn, "Acme", "Munich", "Berlin", text=MUNICH_TEXT)
    _source(conn, job, "jsearch", "https://de.jooble.org/desc/123", "j1")
    _source(conn, job, "greenhouse", "https://boards.greenhouse.io/acme/jobs/1", "g1")
    assert bp.backfill(conn).gains == []
    assert places(conn, job) == {"Munich"}


def test_a_place_removed_on_purpose_is_not_added_back(conn):
    """HIR-846: a place a repair took off a job (`job_place_removed`, HIR-589) stays off,
    as it does when collection sees the job again."""
    job = add(
        conn, "Acme", "Berlin", "Berlin", text="Du arbeitest am Standort Berlin oder München."
    )
    conn.execute(
        "INSERT INTO job_place_removed (job_id, place, removed_at, reason) VALUES (?, ?, ?, ?)",
        (job, "Munich", NOW, "test"),
    )
    conn.commit()
    assert places(conn, job) == {"Berlin"}
    assert bp.backfill(conn).gains == []
    assert places(conn, job) == {"Berlin"}


@pytest.mark.parametrize("retire", [False, True], ids=["delete", "retire"])
def test_folded_older_duplicate_does_not_readd_search_town_on_backfill(conn, retire):
    """HIR-1180 (795-1): older job 1 has a Greenhouse link; kept job 2 has a Jooble link,
    location 'Berlin', and Munich text. After merge_jobs(keep=2, drop=1), job 2's own Jooble
    link must stay first by id so backfill does not re-add Berlin."""
    from app.repair import merge_jobs

    older = add(conn, "Acme", "Munich", "Munich", text=MUNICH_TEXT)
    _source(conn, older, "greenhouse", "https://boards.greenhouse.io/acme/jobs/1", "g1")

    kept = add(conn, "Acme", "Munich", "Berlin", text=MUNICH_TEXT)
    _source(conn, kept, "jsearch", "https://de.jooble.org/desc/123", "j1")

    assert bp.backfill(conn).gains == []
    merge_jobs(conn, keep=kept, drop=older, retire=retire)
    conn.commit()

    urls = [
        r[0] for r in conn.execute("SELECT url FROM job_source WHERE job_id=? ORDER BY id", (kept,))
    ]
    assert urls == [
        "https://de.jooble.org/desc/123",
        "https://boards.greenhouse.io/acme/jobs/1",
    ]
    assert bp.backfill(conn).gains == []
    assert places(conn, kept) == {"Munich"}
    assert (
        conn.execute("SELECT count(*) FROM job_source WHERE job_id=?", (older,)).fetchone()[0] == 0
    )


def test_merge_jobs_preserves_kept_first_and_relative_order_of_folded_sources(conn):
    """HIR-1180: when `drop` has multiple links (both older and newer than `keep`), `keep`'s
    own links stay lowest by id and `drop`'s links keep their relative order."""
    from app.repair import merge_jobs

    older = add(conn, "Acme", "Munich", "Munich", text=MUNICH_TEXT)
    _source(conn, older, "greenhouse", "https://boards.greenhouse.io/acme/jobs/1", "g1")

    kept = add(conn, "Acme", "Munich", "Berlin", text=MUNICH_TEXT)
    _source(conn, kept, "jsearch", "https://de.jooble.org/desc/123", "j1")

    _source(conn, older, "lever", "https://jobs.lever.co/acme/2", "l1")

    merge_jobs(conn, keep=kept, drop=older, retire=True)
    conn.commit()

    urls = [
        r[0] for r in conn.execute("SELECT url FROM job_source WHERE job_id=? ORDER BY id", (kept,))
    ]
    assert urls == [
        "https://de.jooble.org/desc/123",
        "https://boards.greenhouse.io/acme/jobs/1",
        "https://jobs.lever.co/acme/2",
    ]
    assert (
        conn.execute("SELECT count(*) FROM job_source WHERE job_id=?", (older,)).fetchone()[0] == 0
    )
    assert bp.backfill(conn).gains == []
