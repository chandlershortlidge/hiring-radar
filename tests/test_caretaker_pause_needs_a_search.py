"""HIR-1088: a quiet company board is put forward to pause only after a search for its new
board finished and found nothing. No network: search and board fetches are fakes."""

from app import caretaker as ct
from app.caretaker import Budget, FeedRun
from tests.test_caretaker import DAY, feeds_doc, search_returning


def _dead_board(feed, find_move):
    run = FeedRun(f"lever:{feed['token']}", "board", ok=True, seen=0, day=DAY)
    return ct.judge_board(feed, run, [], 1, "2026-10-23T08:00:33Z", find_move)


def test_boards_the_cap_stopped_are_reported_not_paused():
    """Many quiet boards on one morning: once the daily allowance runs out, the boards
    left are reported as not searched, never put forward to pause."""
    budget = Budget()
    actions = []
    for i in range(60):
        feed = {"type": "lever", "enabled": True, "token": f"quiet{i}", "company": f"Quiet {i}"}
        search = search_returning([])
        found = _dead_board(
            feed, lambda: ct.find_moved_board(feed, search, budget, set(), set(), lambda s, t: [])
        )
        actions.append((found[0].finding, found[0].action))
    assert budget.hit
    assert ("board_dead", "pause") in actions  # the ones fully searched still pause
    assert actions[-1] == ("search_failed", "report")
    assert (
        "spending cap"
        in _dead_board(
            {"type": "lever", "enabled": True, "token": "late", "company": "Late"},
            lambda: ct.find_moved_board(
                {"type": "lever", "token": "late", "company": "Late"},
                search_returning([]),
                budget,
                set(),
                set(),
                lambda s, t: [],
            ),
        )[0].detail
    )


def test_failing_searches_on_many_boards_pause_none():
    budget = Budget()

    def failing(q):
        raise RuntimeError("HTTP Error 429: Too Many Requests")

    found = []
    for i in range(60):
        feed = {"type": "lever", "enabled": True, "token": f"quiet{i}", "company": f"Quiet {i}"}
        found += _dead_board(
            feed, lambda: ct.find_moved_board(feed, failing, budget, set(), set(), lambda s, t: [])
        )
    assert not [f for f in found if f.action == "pause"]
    assert {f.finding for f in found} == {"search_failed"}


def test_a_timeout_on_the_new_board_is_retried_not_paused():
    """The right new board is found but does not answer this morning: report it, so the
    search runs again tomorrow, instead of pausing the old board."""
    feed = feeds_doc()["feeds"][2]
    search = search_returning(
        ["https://jobs.ashbyhq.com/pipedrive/0b8f6f8e-3a1c-4d5e-9f00-1a2b3c4d5e6f"]
    )

    def timing_out(s, t):
        raise TimeoutError("The read operation timed out")

    found = _dead_board(
        feed, lambda: ct.find_moved_board(feed, search, Budget(), set(), set(), timing_out)
    )
    assert [(f.finding, f.action) for f in found] == [("search_failed", "report")]
    assert "TimeoutError" in found[0].detail


def test_a_gone_candidate_still_allows_the_pause():
    feed = feeds_doc()["feeds"][2]
    search = search_returning(
        ["https://jobs.ashbyhq.com/pipedrive/0b8f6f8e-3a1c-4d5e-9f00-1a2b3c4d5e6f"]
    )

    def gone(s, t):
        raise RuntimeError("HTTP Error 404: Not Found")

    found = _dead_board(
        feed, lambda: ct.find_moved_board(feed, search, Budget(), set(), set(), gone)
    )
    assert [(f.finding, f.action) for f in found] == [("board_dead", "pause")]
