"""HIR-1188: the morning check proposes a pause or a move only on real grounds. No network:
searches and board fetches are fakes."""

from app import caretaker as ct
from app import poll
from app.caretaker import FeedRun
from tests.test_caretaker import DAY, posting


def _never_searched():
    raise AssertionError("a storing crash must not start a search")


def test_a_storing_crash_for_days_is_reported_never_searched_or_paused():
    """The board answered with two postings, our storing code crashed on them, and nothing
    has been kept from it for four days: our fault, so report it, never pause the board."""
    feed = {"type": "lever", "enabled": True, "token": "pipedrive", "company": "Pipedrive"}
    run = FeedRun(
        "lever:pipedrive",
        "board",
        ok=False,
        seen=2,
        error=poll.STORING_FAILED + "KeyError: 'location'",
        day=DAY,
    )
    found = ct.judge_board(feed, run, [], 5, "2026-11-08T08:00:00Z", _never_searched)
    assert [(f.finding, f.action) for f in found] == [("store_failed", "report")]
    assert "KeyError" in found[0].detail and "our side" in found[0].detail


def test_a_storing_crash_whose_message_says_404_is_still_not_a_gone_board():
    feed = {"type": "lever", "enabled": True, "token": "pipedrive", "company": "Pipedrive"}
    error = poll.STORING_FAILED + "KeyError: '404'"
    run = FeedRun("lever:pipedrive", "board", ok=False, seen=1, error=error, day=DAY)
    found = ct.judge_board(feed, run, [], 5, "2026-11-11T08:00:00Z", _never_searched)
    assert [f.finding for f in found] == ["store_failed"]


def test_a_board_name_under_four_letters_is_not_proof_on_its_own():
    assert not ct.same_company("webAI", "web", [])
    assert not ct.same_company("OKX", "okx", [])  # even an exact match needs its jobs
    assert ct.same_company("OKX", "okx", ["OKX"])  # the jobs naming the company is the proof
    assert not ct.same_company("webAI", "web", ["Web Studio"])
    assert ct.same_company("Doctolib", "doctolib", [])  # four letters or more: as before


def test_a_short_board_found_by_the_search_is_not_taken_as_the_companys():
    """The search turns up a "web" board with jobs we would keep and no employer named on
    them: webAI's board is not moved there."""
    feed = {"type": "greenhouse", "token": "webai", "company": "webAI"}
    search = lambda q: ["https://jobs.lever.co/web/0b8f6f8e-3a1c-4d5e-9f00-1a2b3c4d5e6f"]  # noqa: E731
    postings = [posting(company="")]
    move = ct.find_moved_board(feed, search, ct.Budget(), set(), set(), lambda s, t: postings)
    assert move is None


def _row(subject, finding, action, day):
    return ct.as_row(ct.Finding(subject, finding, action, f"{finding}."), day, "act", True)


def test_a_week_of_failed_searches_is_never_the_all_clear():
    """A pause filed the week before, then the search failing every day of this week: the
    summary lists the failures (not under "needs you") and never says all clear."""
    rows = [_row("lever:pipedrive", "board_dead", "pause", "2026-11-08")] + [
        _row("lever:pipedrive", "search_failed", "report", f"2026-11-{d:02d}") for d in range(9, 16)
    ]
    text = ct.weekly_summary(rows, "2026-11-09", "2026-11-15", acting=True)
    assert "Every source worked all week." not in text
    assert "needs you" not in text
    assert "2026-11-15: the search for lever:pipedrive's new board failed" in text
    assert "board_dead." not in text  # last week's pause is context, not listed


def test_one_failed_search_on_monday_is_enough_to_drop_the_all_clear():
    rows = [
        _row("lever:pipedrive", "board_moved", "switch", "2026-11-08"),
        _row("lever:pipedrive", "search_failed", "report", "2026-11-09"),
    ]
    text = ct.weekly_summary(rows, "2026-11-09", "2026-11-15", acting=True)
    assert "Every source worked all week." not in text


def test_a_quiet_week_is_still_all_clear():
    rows = [_row("lever:pipedrive", "board_dead", "pause", "2026-11-08")]
    text = ct.weekly_summary(rows, "2026-11-09", "2026-11-15", acting=True)
    assert text.endswith("Every source worked all week.")
