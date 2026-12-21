"""The end-to-end test bench's own machinery (HIR-1007, testbench/): the case loader, the
fake job board, the fake model, the web server config it derives from deploy/Caddyfile, and
one real build of the bench database through the daily collection.

The browser half (web/e2e/bench/) runs in CI's "Test bench" job, not here. What is checked
here is that the bench itself cannot quietly go wrong: a half-written case is refused, a
posting with no recorded answer is an error and never a model call, the bench's web server
keeps the live rules about what asks for the password, and the build stores what it says.
"""

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import queries
from app.ingest import now_iso
from app.sources import ashby, greenhouse, lever
from testbench import fake_board
from testbench.cases import CHECKS, BadCase, load_cases
from testbench.fake_model import FakeModel, NoRecordedAnswer
from testbench.serve import ADMIN_USER, BenchServeError, Mailbox, bench_caddyfile

ROOT = Path(__file__).resolve().parent.parent
CASES = load_cases()
BY_ID = {c.id: c for c in CASES}


# --- the cases ---------------------------------------------------------------------------


def test_the_bench_has_about_forty_cases_each_saying_what_the_visitor_sees():
    assert len(CASES) >= 40
    for c in CASES:
        assert len(c.visitor_sees) > 40, c.id
        assert "listed" in c.expect, c.id


@pytest.mark.parametrize(
    "ticket",
    ["HIR-922", "HIR-923", "HIR-924", "HIR-925", "HIR-926", "HIR-927", "HIR-928", "HIR-929"]
    + ["HIR-817"],
)
def test_every_bug_the_ticket_names_has_a_case(ticket):
    assert [c.id for c in CASES if c.bug == ticket]


def test_a_case_expected_to_fail_says_which_checks_are_wrong_today():
    marked = [c for c in CASES if c.expected_to_fail]
    assert marked
    for c in marked:
        assert c.wrong_today and set(c.wrong_today) <= CHECKS, c.id
        assert c.bug == c.expected_to_fail, c.id


def test_every_recorded_quote_is_in_its_posting():
    """A recorded answer that quotes words the posting does not hold would be dropped by the
    site's own checks, and the case would then test nothing."""
    for c in CASES:
        text = " ".join(f"{c.title}\n\n{c.text}".lower().split())
        skills, facts = c.model["record_skills"], c.model["record_facts"]
        quotes = [s["raw_text"] for s in skills["skills"]]
        quotes += [v for k, v in {**skills, **facts}.items() if k.endswith("_signal") and v]
        for q in quotes:
            assert " ".join(q.lower().split()) in text, f"{c.id}: {q!r} is not in the posting"


def _write_case(folder: Path, **changes) -> None:
    good = BY_ID["salary-none-stated"]
    meta = {
        "board": good.board,
        "company": good.company,
        "title": good.title,
        "location": good.location,
        "visitor_sees": good.visitor_sees,
        "expect": good.expect,
        **changes,
    }
    folder.mkdir(parents=True)
    (folder / "case.json").write_text(json.dumps(meta))
    (folder / "model.json").write_text(json.dumps(good.model))
    (folder / "posting.txt").write_text(good.text)


@pytest.mark.parametrize(
    "changes",
    [
        {"visitor_sees": " "},
        {"board": "linkedin:acme"},
        {"expect": {"title": "AI Engineer"}},  # no "listed"
        {"expect": {"listed": True, "pay": "$1"}},  # a check the suite does not have
        {"expected_to_fail": "HIR-922"},  # no wrong_today
        {"wrong_today": ["salary"]},  # no ticket
        {"expected_to_fail": "HIR-922", "wrong_today": ["pay"]},
        {"expected_to_fail": "soon", "wrong_today": ["salary"]},
        {"expect": {"listed": True, "same_job_as": "no-such-case"}},
    ],
)
def test_a_half_written_case_is_refused_by_name(tmp_path, changes):
    _write_case(tmp_path / "broken-case", **changes)
    with pytest.raises(BadCase, match="broken-case"):
        load_cases(tmp_path)


def test_a_well_formed_case_loads(tmp_path):
    _write_case(tmp_path / "fine", expected_to_fail="HIR-922", wrong_today=["salary"])
    (only,) = load_cases(tmp_path)
    assert (only.id, only.expected_to_fail, only.wrong_today) == ("fine", "HIR-922", ("salary",))


# --- the fake job board ------------------------------------------------------------------


def test_each_posting_comes_back_through_its_boards_real_adapter():
    fetch_json = fake_board.fetch_json_for(CASES)
    parse = {"greenhouse": greenhouse, "ashby": ashby, "lever": lever}
    seen = {}
    for feed in fake_board.feeds(CASES):
        system = parse[feed["type"]]
        for p in system.parse(fetch_json(system.board_url(feed["token"])), feed["company"]):
            seen[(p.source, p.source_job_id)] = p
    assert len(seen) == len(CASES)
    for c in CASES:
        p = seen[(c.system, c.id)]
        assert (p.title, p.company) == (c.title, c.company)
        assert " ".join(p.description_text.split()) == " ".join(c.text.split()), c.id


def test_a_posting_that_closes_is_on_its_board_at_the_first_collection_only():
    """HIR-1240: the board takes it down between the two collections, and keeps the rest."""
    closing = [c for c in CASES if c.closes]
    assert [c.id for c in closing] == ["job-that-closes"]
    (c,) = closing
    url = greenhouse.board_url(c.token)
    first = [j["id"] for j in fake_board.fetch_json_for(CASES, collection=1)(url)["jobs"]]
    second = [j["id"] for j in fake_board.fetch_json_for(CASES, collection=2)(url)["jobs"]]
    assert first[-1] == c.id and c.id not in second
    assert second == first[:-1] and second  # the board is still up, with its other postings


def test_a_closing_posting_is_listed_last_so_no_other_case_changes_job_number():
    """Job numbers follow the order the board answers in; the closing posting comes after
    every other, so adding it moves no other case's job (HIR-1240)."""
    feeds = fake_board.feeds(CASES)
    (c,) = [c for c in CASES if c.closes]
    assert (feeds[-1]["type"], feeds[-1]["token"]) == (c.system, c.token)
    last_board = fake_board.responses(CASES)[greenhouse.board_url(c.token)]["jobs"]
    assert last_board[-1]["id"] == c.id


def test_the_fake_board_knows_only_the_bench_boards():
    fetch_json = fake_board.fetch_json_for(CASES)
    with pytest.raises(fake_board.NotABenchBoard):
        fetch_json(greenhouse.board_url("a-real-company"))
    with pytest.raises(fake_board.NotABenchBoard):
        fetch_json("https://hiringradar.app/api/stats")


# --- the fake model ----------------------------------------------------------------------


def _request(tool: str, text: str) -> dict:
    return {"tools": [{"name": tool}], "messages": [{"role": "user", "content": text}]}


def test_the_fake_model_answers_a_posting_with_its_own_recording():
    model = FakeModel(CASES)
    c = BY_ID["salary-stated-range-us"]
    wrapped = f"<job_description>\n{c.title}\n\n{c.text}\n</job_description>"
    skills = model.messages.create(**_request("record_skills", wrapped))
    facts = model.messages.create(**_request("record_facts", wrapped))
    assert skills.stop_reason == "tool_use"
    assert skills.content[0].input == c.model["record_skills"]
    assert facts.content[0].input == c.model["record_facts"]
    assert model.calls == 2


def test_a_posting_with_no_recording_is_an_error_never_a_guess():
    model = FakeModel(CASES)
    with pytest.raises(NoRecordedAnswer):
        model.messages.create(**_request("record_skills", "A posting nobody recorded."))
    batch = model.messages.batches.create(
        requests=[{"custom_id": "7", "params": _request("record_skills", "Not recorded.")}]
    )
    assert batch.processing_status == "ended"
    (item,) = model.messages.batches.results(batch.id)
    assert (item.custom_id, item.result.type) == ("7", "errored")
    assert model.calls == 0


# --- the bench's web server config ---------------------------------------------------------


def test_the_bench_web_server_keeps_the_live_rules_and_changes_only_address_port_password():
    live = (ROOT / "deploy" / "Caddyfile").read_text()
    made = bench_caddyfile(live, 8010, 8011, "HASH")
    assert "http://127.0.0.1:8010 {" in made
    assert "hiringradar.app {" not in made and "sslip.io" not in made
    assert "127.0.0.1:8000" not in made and "reverse_proxy 127.0.0.1:8011" in made
    assert f"{ADMIN_USER} HASH" in made and "REPLACE_WITH_BCRYPT_HASH" not in made
    assert "/opt/hiring-radar/app/web/dist" not in made
    assert f'root * "{ROOT / "web" / "dist"}"' in made
    # What is open and what asks for the password is the live block, line for line.
    start = live.index("hiringradar.app {")
    block = live[start : live.index("\nwww.hiringradar.app")]
    rules = [
        line.strip()
        for line in block.splitlines()
        if line.strip().startswith(("@", "method", "path", "not path", "handle", "basicauth"))
    ]
    assert len(rules) > 10
    for line in rules:
        assert line in made, line


def test_a_caddyfile_the_bench_cannot_read_is_an_error():
    with pytest.raises(BenchServeError):
        bench_caddyfile("example.com {\n}\n", 8010, 8011, "HASH")
    with pytest.raises(BenchServeError):
        bench_caddyfile("hiringradar.app {\n\treverse_proxy 127.0.0.1:8000\n}\n", 8010, 8011, "H")


def test_the_fake_email_box_keeps_what_was_sent():
    box = Mailbox()
    box.send("a@bench.test", "Your Hiring Radar sign-in link", "Open this link")
    assert box.all() == [
        {
            "to": "a@bench.test",
            "subject": "Your Hiring Radar sign-in link",
            "text": "Open this link",
        }
    ]
    box.clear()
    assert box.all() == []


# --- one real build ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The bench database, built once in a process of its own: the build swaps the model
    and the boards out for the whole process, which must not leak into this test run."""
    out = tmp_path_factory.mktemp("bench")
    done = subprocess.run(
        [sys.executable, "-m", "testbench.build", "--db", out / "bench.db"]
        + ["--manifest", out / "manifest.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return json.loads((out / "manifest.json").read_text())["cases"], done.stdout, out / "bench.db"


def test_the_build_stores_reads_and_folds_as_the_collection_does(built):
    found, log, _ = built
    assert set(found) == set(BY_ID)
    assert "0 failed" in log and "failed=0" in log
    # Turned away at the door: a sales job and a city the site does not cover.
    assert found["sales-job-with-ai-in-the-title"]["job_ids"] == []
    assert found["ai-job-in-a-city-we-do-not-cover"]["job_ids"] == []
    # Copies are one job; different roles are different jobs.
    one = found["one-role-posted-per-city-berlin"]["job_ids"]
    assert len(one) == 1
    assert found["one-role-posted-per-city-munich"]["job_ids"] == one
    assert found["same-job-on-a-second-board"]["job_ids"] == one
    assert found["two-roles-at-one-employer"]["job_ids"] != one
    assert (
        found["recruiter-founding-engineer-berlin"]["job_ids"]
        != found["recruiter-founding-engineer-san-francisco"]["job_ids"]
    )


def test_the_closing_posting_is_stored_once_and_closed_by_the_open_rule(built):
    """HIR-1240: seen at the first collection, three days back; not at the second, now. The
    site's own open rule then counts it closed, and every other job open."""
    found, log, db = built
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        now = now_iso()
        shown = {i for v in found.values() if v["expect"]["listed"] for i in v["job_ids"]}
        # A job a known open bug hides has no page: None.
        details = {i: queries.job_detail(conn, i, now) for i in shown}
        status = {i: d["status"] for i, d in details.items() if d}
    finally:
        conn.close()
    closed = [i for i, s in status.items() if s == "closed"]
    assert closed == found["job-that-closes"]["job_ids"]
    assert set(status.values()) == {"open", "closed"}
    closed_id = found["job-that-closes"]["job_ids"]
    assert len(closed_id) == 1
    assert closed_id[0] == max(i for v in found.values() for i in v["job_ids"])
    assert found["job-that-closes"]["closes"] is True
    second = log.split("--- collection 2 ---")[1]
    assert "greenhouse:lanternjobs: seen=1 " in second


def test_the_second_collection_adds_nothing(built):
    _, log, _ = built
    second = log.split("--- collection 2 ---")[1]
    assert " new=0 " in second.split("TOTAL")[1].splitlines()[0]
    assert "extracted=0/0" in second


def test_the_build_refuses_the_real_databases_file_name(tmp_path):
    done = subprocess.run(
        [sys.executable, "-m", "testbench.build", "--db", tmp_path / "hiring-radar.db"]
        + ["--manifest", tmp_path / "m.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0 and "real database" in done.stderr
    assert not (tmp_path / "hiring-radar.db").exists()
