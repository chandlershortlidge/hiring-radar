"""The inbox scan's save step (HIR-509): jobs from the alert emails become checks, hit or
miss, with no company link, counted under the inbox; a second run adds nothing."""

import json

import pytest

from app import db, inbox, misses, send_checks
from app.check import ALREADY_HAD, LINKEDIN_ONLY, NOT_IN_SOURCES, OTHER

HIT = {"source": "linkedin", "source_id": "4495066959", "company": "Google",
       "title": "AI Innovation Engineer, Google Cloud", "city": "Berlin", "result": "hit",
       "board_job_id": 2242}
MISS = {"source": "linkedin", "source_id": "4495313316", "company": "Voyfai",
        "title": "Applied AI Engineer", "city": "Berlin", "result": "miss",
        "reason": NOT_IN_SOURCES, "detail": "board ashby:voyfai"}
NO_LINK_LI = {**MISS, "source_id": "4493439944", "company": "AI Futures", "reason": None,
              "detail": None, "no_company_link": True}
NO_LINK_IN = {"source": "indeed", "source_id": "3c074024e903efb9", "company": "Clera",
              "title": "Robot Learning Engineer", "city": "Munich", "result": "miss",
              "no_company_link": True}
NOW = "2026-11-30T09:00:00Z"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def rows(conn):
    return [dict(r) for r in conn.execute(
        "SELECT url, verdict, feed_had_it, job_id, reason, reason_detail, check_source, found_via,"
        " company, city FROM url_check ORDER BY id")]


def test_a_hit_and_a_miss_are_saved_as_inbox_checks_with_no_company_link(conn):
    assert inbox.save(conn, inbox.parse([HIT, MISS]), NOW) == (2, 0)
    hit, miss = rows(conn)
    assert hit == {"url": "https://www.linkedin.com/jobs/view/4495066959/", "verdict": "found",
                   "feed_had_it": 1, "job_id": None, "reason": ALREADY_HAD,
                   "reason_detail": "board job 2242", "check_source": "inbox", "found_via": "linkedin",
                   "company": "Google", "city": "Berlin"}
    assert (miss["verdict"], miss["feed_had_it"], miss["reason"], miss["reason_detail"]) == (
        "not_found", 0, NOT_IN_SOURCES, "board ashby:voyfai")


def test_a_second_run_over_the_same_jobs_saves_nothing(conn):
    inbox.save(conn, inbox.parse([HIT, MISS]), NOW)
    assert inbox.save(conn, inbox.parse([MISS, HIT]), "2026-12-01T09:00:00Z") == (0, 2)
    assert len(rows(conn)) == 2


def test_the_same_job_twice_in_one_batch_is_one_check(conn):
    assert inbox.save(conn, inbox.parse([HIT, dict(HIT)]), NOW) == (1, 0)


def test_a_link_checked_by_hand_first_keeps_its_check(conn):
    conn.execute("INSERT INTO url_check (url, checked_at, verdict, feed_had_it) VALUES (?, ?, 'found', 1)",
                 (inbox.alert_url("linkedin", "4495066959"), "2026-11-29T09:00:00Z"))
    assert inbox.save(conn, inbox.parse([HIT]), NOW) == (0, 1)
    assert [r["check_source"] for r in rows(conn)] == ["manual"]


def test_no_company_link_is_linkedin_only_on_linkedin_and_other_on_indeed(conn):
    inbox.save(conn, inbox.parse([NO_LINK_LI, NO_LINK_IN]), NOW)
    li, ind = rows(conn)
    assert (li["reason"], li["reason_detail"]) == (LINKEDIN_ONLY, inbox.NO_COMPANY_LINK)
    assert (ind["reason"], ind["reason_detail"]) == (OTHER, inbox.NO_COMPANY_LINK)
    assert ind["url"] == "https://de.indeed.com/viewjob?jk=3c074024e903efb9"


@pytest.mark.parametrize("bad", [
    {**HIT, "source": "xing"},
    {**HIT, "source_id": "https://www.linkedin.com/jobs/view/1/"},    # an ID, not a link
    {**NO_LINK_IN, "source_id": "4495066959"},                         # a LinkedIn ID on Indeed
    {**HIT, "company": ""},
    {**HIT, "city": "Bonn"},                                           # a place the board doesn't cover
    {**HIT, "board_job_id": None},
    {**MISS, "reason": "nope"},
    {**MISS, "reason": ALREADY_HAD},
    {**HIT, "result": "maybe"},
])
def test_one_bad_record_refuses_the_whole_batch(conn, bad):
    with pytest.raises(inbox.BadRecord):
        inbox.parse([HIT, bad])
    assert rows(conn) == []


def test_saved_checks_count_in_the_weekly_hit_rate_under_the_inbox(conn):
    inbox.save(conn, inbox.parse([HIT, MISS, NO_LINK_LI]), "2026-11-25T09:00:00Z")
    week = misses.records(conn, "2026-11-23", "2026-11-29")
    assert [m.source for m in week] == ["inbox"] * 3
    assert misses.history_row(week, "2026-11-23").startswith("| 2026-11-23 | 3 | 1 | 33% | n/a | 33% (3) |")


def test_saved_checks_go_up_to_the_server_as_inbox_checks(conn, tmp_path):
    inbox.save(conn, inbox.parse([HIT, MISS]), NOW)
    server = db.connect(tmp_path / "s.db")
    db.migrate(server)
    assert send_checks.receive(server, send_checks.outgoing(conn)) == (2, 0)
    got = server.execute("SELECT check_source, reason_detail FROM url_check ORDER BY id").fetchall()
    assert [tuple(r) for r in got] == [("inbox", "board job 2242"), ("inbox", "board ashby:voyfai")]


def test_the_command_saves_the_file_and_refuses_a_bad_one(tmp_path, monkeypatch, capsys):
    from app import __main__ as cli
    path = tmp_path / "t.db"
    db.migrate(db.connect(path))
    monkeypatch.setattr(cli, "open_db", lambda: db.connect(path))
    good, bad = tmp_path / "good.json", tmp_path / "bad.json"
    good.write_text(json.dumps([HIT, MISS]))
    bad.write_text(json.dumps([HIT, {**MISS, "reason": "nope"}]))
    cli.main(["record-inbox", "--file", str(good)])
    assert "2 saved, 0 already in the check log" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="nothing saved"):
        cli.main(["record-inbox", "--file", str(bad)])
    assert db.connect(path).execute("SELECT count(*) FROM url_check").fetchone()[0] == 2
