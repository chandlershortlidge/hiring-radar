"""HIR-1188: the morning check proposes a pause or a move only on real grounds. No network:
searches and board fetches are fakes."""

from app import caretaker as ct
from app import poll
from app.caretaker import FeedRun
from tests.test_caretaker import DAY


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
