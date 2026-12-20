"""The lead agent's part of the Monday summary and the escalation count (HIR-274). Linear
and GitHub are fakes; nothing leaves the machine."""

import importlib.util
from pathlib import Path

from app import lead_log_week as ll
from app import merged_work as mw

START, END = "2026-11-09", "2026-11-15"


def run(day, lines, needs="nothing", held="nothing"):
    return {
        "date": day,
        "body": f"**Lead agent log, Monday {day}, 07:00 run**\n\n"
        + "\n".join(lines)
        + f"\n\nNeeds you: {needs}\nHeld: {held}\nDecided for you: nothing\nSorted: nothing\n",
    }


def line(ticket, result):
    return f"- {ticket} | picked: next in order | result: {result} | spend: €0.00"


LOG = [
    run("2026-11-02", [line("HIR-50", "failed"), line("HIR-60", "failed")]),  # before the week
    run("2026-11-03", [line("HIR-60", "failed")]),  # HIR-60's 2nd: last week's news
    run(
        "2026-11-10",
        [
            line("HIR-50", "failed"),
            line("HIR-51", "running"),
            "- repair #88 (HIR-40) | collides with main | result: failed | spend: €0.00",
        ],
        needs="HIR-50 failed twice already; it goes to Monday's summary, not a third try",
    ),
    run(
        "2026-11-10",
        [line("HIR-51", "merged"), line("HIR-52", "waiting")],
        needs="\n- PR #21 waits for your yes on the new instruction.\n- The eval budget is spent for November.",
    ),
    run(
        "2026-11-12",
        ["- repair #88 (HIR-40) | collides with main | result: failed | spend: €0.00"],
        needs="The eval budget is spent for November.",
    ),  # repeated: listed once
    run("2026-11-16", [line("HIR-70", "failed"), line("HIR-70", "failed")]),  # the Monday after
]
WAITING = [
    {
        "number": 21,
        "title": "HIR-321: the reader gets a new instruction",
        "head": {"ref": "hir-321-the-reader"},
    }
]


def test_the_log_patterns_are_the_ones_the_lead_agent_picks_with():
    path = Path(__file__).resolve().parent.parent / "scripts" / "lead_pick.py"
    spec = importlib.util.spec_from_file_location("lead_pick", path)
    lp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lp)
    assert ll.LOG_LINE.pattern == lp.LOG_LINE.pattern and ll.LOG_LINE.flags == lp.LOG_LINE.flags
    assert ll.REPAIR_LINE.pattern == lp.REPAIR_LINE.pattern
    assert ll.CHECK_FIX_LINE.pattern == lp.CHECK_FIX_LINE.pattern
    assert ll.CHECK_FIX_LINE.flags == lp.CHECK_FIX_LINE.flags


def fix(number, result):
    return f"- check-fix #{number} (HIR-40) | Tests failed | result: {result} | spend: €0.00"


def test_a_pull_request_whose_check_two_fixes_could_not_mend_is_listed_once():
    # HIR-1018: #90's second failed fix falls in the week; #91's fell the week before;
    # #92 failed once and was then fixed; #88's repair failures stay a repair, not a fix.
    log = LOG + [
        run("2026-11-04", [fix(90, "failed"), fix(91, "failed")]),
        run("2026-11-06", [fix(91, "failed")]),
        run("2026-11-11", [fix(90, "failed"), fix(92, "failed")]),
        run("2026-11-13", [fix(92, "fixed")]),
    ]
    assert ll.failed_twice(log, START, END) == ["HIR-50", "#88", "check-fix #90"]
    text = ll.section(log, START, END, WAITING)
    assert "- The fix of the failed check on pull request #90" in text
    assert "- The repair of pull request #88" in text
    assert "#91" not in text and "#92" not in text


def test_failed_twice_lists_only_tickets_whose_second_failure_was_in_the_week():
    assert ll.failed_twice(LOG, START, END) == ["HIR-50", "#88"]


def test_the_week_counts_runs_and_the_last_result_of_each_ticket():
    assert ll.last_results(LOG, START, END) == {
        "HIR-50": "failed",
        "HIR-51": "merged",
        "HIR-52": "waiting",
    }
    text = ll.section(LOG, START, END, WAITING)
    assert "It worked 3 rounds and started 3 tickets: 1 failed, 1 merged, 1 waiting." in text


def test_two_tries_on_one_day_report_the_last_even_when_linear_gives_newest_first():
    # HIR-981: on 14-17 Dec the log came back newest first, and sorting by the day alone
    # kept that order, so a ticket that failed at 07:00 and merged at 09:00 read "failed".
    morning = dict(run("2026-11-10", [line("HIR-80", "failed")]), at="2026-11-10T07:00:00Z")
    later = dict(run("2026-11-10", [line("HIR-80", "merged")]), at="2026-11-10T09:00:00Z")
    assert ll.last_results([later, morning], START, END) == {"HIR-80": "merged"}
    assert ll.last_results([morning, later], START, END) == {"HIR-80": "merged"}


def test_the_full_time_survives_reading_linear():
    post, _ = fake_linear([[LOG[3]]])
    assert ll.fetch("key", "team", post)[0]["at"] == "2026-11-10T07:00:00.000Z"


def test_needs_you_lines_drop_nothing_and_what_an_open_pull_request_already_carries():
    text = ll.section(LOG, START, END, WAITING)
    needs = text.split("not listed above")[1]
    assert "HIR-50 failed twice already" in needs
    assert needs.count("The eval budget is spent for November.") == 1
    assert "PR #21" not in needs  # already under "Needs you" from GitHub
    assert ll.covered("HIR-321 is waiting for you", WAITING)
    assert not ll.covered("HIR-32 is waiting for you", WAITING)


def test_a_week_with_no_runs_says_so():
    assert "it did not run" in ll.section(LOG, "2026-10-01", "2026-10-07", [])


def test_a_quiet_week_says_so_in_each_part():
    quiet = [run("2026-11-10", [line("HIR-9", "merged")])]
    text = ll.section(quiet, START, END, [])
    assert "Nothing failed twice." in text and "Nothing beyond the pull requests above." in text


def fake_linear(pages):
    calls = []

    def post(url, payload, headers):
        calls.append(payload["variables"]["after"])
        i = len(calls) - 1
        return {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "comments": {
                                "nodes": [
                                    {"body": c["body"], "createdAt": c["date"] + "T07:00:00.000Z"}
                                    for c in pages[i]
                                ],
                                "pageInfo": {
                                    "hasNextPage": i + 1 < len(pages),
                                    "endCursor": f"c{i}",
                                },
                            }
                        }
                    ]
                }
            }
        }

    return post, calls


def test_every_page_of_the_log_is_read():
    post, calls = fake_linear([LOG[:3], LOG[3:]])
    assert ll.fetch("key", "team", post) == [dict(c, at=c["date"] + "T07:00:00.000Z") for c in LOG]
    assert calls == [None, "c0"]


def test_linear_unreadable_or_no_key_says_so_and_never_raises():
    def down(url, payload, headers):
        raise OSError("HTTP Error 401: Unauthorized")

    assert "Linear could not be read this morning" in ll.week_text(START, END, [], "key", "t", down)
    assert "no Linear key" in ll.week_text(START, END, [], None, "t", down)
    missing = lambda *a: {"data": {"issues": {"nodes": []}}}  # noqa: E731
    assert "no issue titled" in ll.week_text(START, END, [], "key", "t", missing)


# --- in the Monday summary ---------------------------------------------------------------

ESC = (
    "## Escalations\n\n- Asked the senior agent how to read the log; it said: as the picker does.\n"
)
NONE = "## Escalations\n\n<!-- hint -->\nNone\n"


def pr(n, body):
    return {
        "number": n,
        "title": f"HIR-{n}: change {n}",
        "html_url": f"https://github.com/x/y/pull/{n}",
        "merged_at": "2026-11-10T09:00:00Z",
        "merge_commit_sha": f"sha{n}",
        "labels": [],
        "body": body,
        "created_at": "2026-11-10T08:00:00Z",
        "updated_at": "2026-11-10T09:00:00Z",
    }


def test_escalations_are_counted_from_the_merged_pull_requests():
    assert mw.escalated(ESC) is True
    assert mw.escalated(NONE) is False
    assert mw.escalated("## Testing\n\nran it\n") is None
    merged = [pr(1, ESC), pr(2, NONE), pr(3, ""), pr(4, ESC + "\n## Follow-ups\n\nNone\n")]
    assert mw.escalation_line(merged) == (
        "In 2 of these 4 changes, the worker asked a stronger agent for help before going on. 1 does not say."
    )


def test_the_summary_carries_the_escalation_line_and_ends_with_the_lead_agents_week():
    closed = [pr(1, ESC), pr(2, NONE)]
    get = lambda url: closed if "state=closed" in url else []  # noqa: E731
    post, _ = fake_linear([LOG])
    lead = lambda s, e, w: ll.week_text(s, e, w, "key", "t", post)  # noqa: E731
    body = mw.week_text(
        START, END, get, {"sha1": [], "sha2": []}.get, refresh=lambda: None, lead=lead
    )
    assert "In 1 of these 2 changes, the worker asked a stronger agent" in body
    heads = [h for h in body.splitlines() if h.startswith("# ")]
    assert heads[-1] == ll.HEADING
    assert "HIR-50" in body


def test_the_lead_agents_week_still_goes_out_when_github_cannot_be_read():
    def down(url):
        raise OSError("HTTP Error 403: rate limit exceeded")

    post, _ = fake_linear([LOG])
    lead = lambda s, e, w: ll.week_text(s, e, w, "key", "t", post)  # noqa: E731
    body = mw.week_text(START, END, down, {}.get, refresh=lambda: None, lead=lead)
    assert "GitHub could not be read" in body and ll.HEADING in body and "HIR-50" in body
