"""lead_ping: Chandler hears on his phone, once a day, about a pull request that has sat
in the log for a day and now holds back picked tickets (HIR-819).

The replay uses the real "Lead agent log" comments of 12 to 15 Dec, when #574 held back
every ticket picked in its files and nothing reached him.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("lead_ping", ROOT / "scripts" / "lead_ping.py")
lp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lp)

REAL_LOG = json.loads((ROOT / "tests" / "fixtures" / "lead_log_2026_12_12_to_15.json").read_text())

# What each run's ticket lines and notes say #574 held back (result `not-started`, because
# the tickets change files #574 changes). Runs not listed held back no picked ticket: they
# picked nothing, or what they picked ran.
HELD_BY_574 = {
    "2026-12-14T01:35:59.915Z": ["HIR-791", "HIR-794"],  # Mon 02:30
    "2026-12-14T09:37:25.235Z": ["HIR-791", "HIR-794"],  # Mon 10:30
    "2026-12-14T13:36:12.796Z": ["HIR-791", "HIR-766"],  # Mon 14:30
    "2026-12-15T09:35:45.160Z": ["HIR-791"],  # Tue 10:30
    "2026-12-15T13:36:24.570Z": ["HIR-791", "HIR-794"],  # Tue 14:30
}


def comment(at, body):
    return {"createdAt": at, "body": body}


def log_line(n):
    return f"Needs you: the fix ([#{n}](https://github.com/o/r/pull/{n})) clashes with main."


# --- the replay ------------------------------------------------------------------------


def test_replaying_13_to_15_dec_pings_once_on_14_dec_and_once_on_15_dec():
    """Each run sees the comments before it, with the ping line added to the runs that
    pinged, exactly as the rule has the run write it."""
    pings = []
    earlier = []
    for entry in REAL_LOG:
        now = entry["createdAt"]
        held = {"574": HELD_BY_574[now]} if now in HELD_BY_574 else {}
        out = lp.decide(now, held, earlier)
        body = entry["body"]
        if out["line"]:
            pings.append((now, out["ping"]))
            body += "\n" + out["line"]
        earlier.append(comment(now, body))

    assert [at for at, _ in pings] == ["2026-12-14T01:35:59.915Z", "2026-12-15T09:35:45.160Z"]
    first, second = pings[0][1], pings[1][1]
    assert [p["pr"] for p in first] == [574] and first[0]["tickets"] == ["HIR-791", "HIR-794"]
    # The clock starts with the first run that named #574, Saturday 18:30 Berlin.
    assert first[0]["since"].startswith("2026-12-12T17:35:10")
    assert first[0]["hours"] >= 24
    assert [p["pr"] for p in second] == [574]


def test_no_ping_on_13_dec_even_with_work_held_before_a_day_had_passed():
    """Had a ticket been held behind #574 at Sunday 14:30, the pull request had been in
    the log for under 24 hours: no ping."""
    now = "2026-12-13T13:34:49.787Z"
    earlier = [c for c in REAL_LOG if c["createdAt"] < now]
    out = lp.decide(now, {"574": ["HIR-782"]}, earlier)
    assert out["ping"] == [] and out["line"] is None
    assert out["skipped"] == [{"pr": 574, "why": "in the log for 19 hours, under 24"}]


# --- no blocking, no ping ----------------------------------------------------------------


def test_a_round_where_nothing_is_held_back_sends_nothing():
    out = lp.decide("2026-12-14T13:40:00Z", {}, REAL_LOG[:12])
    assert out == {"ping": [], "skipped": [], "line": None}


def test_a_pull_request_with_an_empty_list_held_back_nothing():
    out = lp.decide("2026-12-14T13:40:00Z", {"574": []}, REAL_LOG[:12])
    assert out["line"] is None and out["skipped"] == []


def test_a_pull_request_stuck_for_days_that_holds_nothing_back_is_not_pinged():
    """Waiting for him is the Monday summary's; holding back picked work is what pings."""
    log = [comment(f"2026-12-1{d}T10:00:00Z", log_line(574)) for d in range(0, 5)]
    assert lp.decide("2026-12-15T10:00:00Z", {"599": ["HIR-1"]}, log)["ping"] == []


# --- the 24 hours -------------------------------------------------------------------------


def test_the_clock_runs_from_the_oldest_comment_naming_the_pull_request():
    """A log comment between that does not name it does not start the clock again
    (HIR-1101): the pull request holds work back now, so it was open all along."""
    log = [
        comment("2026-12-10T10:00:00Z", log_line(574)),
        comment("2026-12-11T10:00:00Z", "Needs you: nothing"),
        comment("2026-12-12T09:00:00Z", log_line(574)),
        comment("2026-12-12T20:00:00Z", log_line(574)),
    ]
    just_under = lp.decide("2026-12-11T09:59:00Z", {"574": ["HIR-1"]}, log)
    just_over = lp.decide("2026-12-13T09:00:00Z", {"574": ["HIR-1"]}, log)
    assert just_under["ping"] == []
    assert [p["pr"] for p in just_over["ping"]] == [574]
    assert just_over["ping"][0]["since"] == "2026-12-10T10:00:00+00:00"
    assert just_over["ping"][0]["hours"] == 71


def test_a_last_finished_comment_that_does_not_name_it_does_not_reset_the_clock():
    log = [
        comment("2026-12-10T10:00:00Z", log_line(574)),
        comment("2026-12-12T10:00:00Z", "Needs you: nothing"),
    ]
    out = lp.decide("2026-12-12T11:00:00Z", {"574": ["HIR-1"]}, log)
    assert [p["pr"] for p in out["ping"]] == [574]
    assert out["ping"][0]["hours"] == 49


@pytest.mark.parametrize(
    "gap",
    [
        "**Lead agent log, 09:30 run**\n\nPaused: Chandler paused the lead agent.\n",
        "**Lead agent log, 09:30 run**\n\n- repair #600 (HIR-9) | clash | result: repaired\n"
        "Held back by: nothing\n",
    ],
)
def test_the_real_log_still_pings_on_14_dec_with_a_round_that_left_574_out(gap):
    """The defect of 17 Dec: one round that did not name #574 (the pause line, or a
    round that only ran a repair) used to silence the 14 Dec 10:30 message."""
    now = "2026-12-14T09:37:25.235Z"
    earlier = [c for c in REAL_LOG if c["createdAt"] < now]
    earlier.append(comment("2026-12-14T08:30:00Z", gap))
    out = lp.decide(now, {"574": ["HIR-791", "HIR-794"]}, earlier)
    assert [p["pr"] for p in out["ping"]] == [574]
    assert out["ping"][0]["since"].startswith("2026-12-12T17:35:10")


def test_a_pull_request_the_log_never_named_has_no_clock_yet():
    log = [comment("2026-12-10T10:00:00Z", "Needs you: nothing")]
    out = lp.decide("2026-12-12T11:00:00Z", {"574": ["HIR-1"]}, log)
    assert out["ping"] == [] and out["skipped"][0]["why"] == "in the log for 0 hours, under 24"


def test_a_pull_request_only_ever_named_in_passing_has_no_clock_yet():
    """Review of HIR-1101: a mention that is not a problem (it was decided for him, or
    repaired) must not make a pull request that first holds work back today look stuck
    for two days."""
    log = [
        comment(
            "2026-12-16T09:35:00Z",
            "Decided for you: renamed the salary column, undo by revert (PR #610)",
        ),
        comment("2026-12-17T09:35:00Z", "Needs you: nothing"),
    ]
    out = lp.decide("2026-12-18T09:40:00Z", {"610": ["HIR-12"]}, log)
    assert out["ping"] == []
    assert out["skipped"] == [{"pr": 610, "why": "in the log for 0 hours, under 24"}]


def test_the_clock_starts_at_the_first_problem_not_at_an_earlier_repair():
    log = [
        comment(
            "2026-12-15T09:40:00Z",
            "- repair #610 (HIR-9) | clash | result: repaired | spend: €0.00\n"
            "Unstuck: #610 (HIR-9): checks never started; empty commit pushed",
        ),
        comment("2026-12-17T03:40:00Z", "Needs you:\n1. The fix (#610) clashes with main.\n"),
    ]
    out = lp.decide("2026-12-18T09:40:00Z", {"610": ["HIR-12"]}, log)
    assert [p["pr"] for p in out["ping"]] == [610]
    assert out["ping"][0]["hours"] == 30


@pytest.mark.parametrize(
    "body, problem",
    [
        ("Needs you: the fix (#610) clashes with main.", True),
        ("Needs you:\n1. Unchanged: the fix\n2. Also #610 waits for a reviewer.", True),
        ("Held back by: #610 (HIR-1, HIR-2)", True),
        ("- repair #610 (HIR-9) | clash | result: failed | spend: €0.00", True),
        ("- check-fix #610 (HIR-9) | red | result: waiting | spend: €0.00", True),
        ("- repair #610 (HIR-9) | clash | result: repaired | spend: €0.00", False),
        ("- check-fix #610 (HIR-9) | red | result: fixed | spend: €0.00", False),
        ("Unstuck: #610 (HIR-9): fresh reviewer", False),
        ("Needs you: nothing\nQueue: all held by #610", False),
        ("Needs you:\n1. Something else\nDecided for you: a rename (PR #610)", False),
        ("Notes for the next run: #610 merged", False),
    ],
)
def test_which_mentions_name_a_pull_request_as_a_problem(body, problem):
    assert lp._names_as_problem(body, 610) is problem


def test_this_rounds_own_working_comment_does_not_break_the_run_of_names():
    """The round posts its comment, heading and `Status: working` only, before it knows
    what was held back."""
    log = [
        comment("2026-12-12T09:00:00Z", log_line(574)),
        comment("2026-12-13T09:30:00Z", "**Lead agent log, 10:30 run**\n\nStatus: working\n"),
    ]
    out = lp.decide("2026-12-13T09:40:00Z", {"574": ["HIR-1"]}, log)
    assert [p["pr"] for p in out["ping"]] == [574]


def test_number_prefixes_do_not_count_as_naming():
    log = [comment("2026-12-10T10:00:00Z", "#5740 and #57 are open")]
    out = lp.decide("2026-12-12T10:00:00Z", {"574": ["HIR-1"]}, log)
    assert out["ping"] == []


def test_comments_after_now_are_not_read():
    log = [comment("2026-12-10T10:00:00Z", log_line(574)), comment("2026-12-12T10:00:00Z", "x")]
    assert (
        lp.decide("2026-12-11T10:00:00Z", {"574": ["HIR-1"]}, log)["line"]
        == "Pinged Chandler: #574 (sent 2026-12-11 11:00 Berlin time)"
    )
    log = [comment("2026-12-12T10:00:00Z", log_line(574))]
    assert lp.decide("2026-12-11T10:00:00Z", {"574": ["HIR-1"]}, log)["ping"] == []


# --- once a day, Berlin -------------------------------------------------------------------


def test_one_ping_per_pull_request_per_berlin_day():
    named = comment("2026-12-12T09:00:00Z", log_line(574))
    pinged = comment("2026-12-13T22:30:00Z", log_line(574) + "\nPinged Chandler: #574")
    # 22:30 UTC on 13 Dec is 23:30 in Berlin, still 13 Dec there.
    same_day = lp.decide("2026-12-13T22:50:00Z", {"574": ["HIR-1"]}, [named, pinged])
    # 23:10 UTC is 00:10 on 14 Dec in Berlin: a new day.
    next_day = lp.decide("2026-12-13T23:10:00Z", {"574": ["HIR-1"]}, [named, pinged])
    assert same_day["ping"] == [] and same_day["skipped"] == [
        {"pr": 574, "why": "already pinged today"}
    ]
    assert [p["pr"] for p in next_day["ping"]] == [574]


def test_a_ping_line_in_a_round_that_died_still_counts():
    named = comment("2026-12-12T09:00:00Z", log_line(574))
    died = comment("2026-12-13T10:00:00Z", "Status: working\n\n**Pinged Chandler:** #574, #599")
    out = lp.decide("2026-12-13T12:00:00Z", {"574": ["HIR-1"]}, [named, died])
    assert out["ping"] == []


def test_a_ping_for_one_pull_request_does_not_silence_another():
    log = [
        comment("2026-12-12T09:00:00Z", log_line(574) + " " + log_line(599)),
        comment(
            "2026-12-13T10:00:00Z", log_line(574) + " " + log_line(599) + "\nPinged Chandler: #574"
        ),
    ]
    out = lp.decide("2026-12-13T12:00:00Z", {"574": ["HIR-1"], "#599": ["HIR-2"]}, log)
    assert [p["pr"] for p in out["ping"]] == [599]
    assert out["line"] == "Pinged Chandler: #599 (sent 2026-12-13 13:00 Berlin time)"


def test_a_mention_of_the_number_outside_the_ping_line_is_not_a_ping():
    log = [comment("2026-12-12T09:00:00Z", log_line(574) + "\nNot pinged: #574 waits")]
    assert lp.decide("2026-12-13T12:00:00Z", {"574": ["HIR-1"]}, log)["line"].startswith(
        "Pinged Chandler: #574 "
    )


def test_a_round_that_began_before_midnight_and_pinged_after_it_counts_for_the_new_day():
    """HIR-1101: the comment is created at 23:40 Berlin on 14 Dec, the message goes out
    after midnight; a round at 00:59 on 15 Dec must not send a second one that day."""
    named = comment("2026-12-12T09:00:00Z", log_line(574))
    sent = lp.decide("2026-12-14T23:05:00Z", {"574": ["HIR-1"]}, [named])["line"]
    assert sent == "Pinged Chandler: #574 (sent 2026-12-15 00:05 Berlin time)"
    crossed = comment("2026-12-14T22:40:00Z", log_line(574) + "\n" + sent)
    out = lp.decide("2026-12-14T23:59:00Z", {"574": ["HIR-1"]}, [named, crossed])
    assert out["ping"] == [] and out["skipped"] == [{"pr": 574, "why": "already pinged today"}]


def test_a_message_sent_before_midnight_still_allows_one_the_next_day():
    named = comment("2026-12-12T09:00:00Z", log_line(574))
    sent = lp.decide("2026-12-14T22:50:00Z", {"574": ["HIR-1"]}, [named])["line"]
    before = comment("2026-12-14T22:40:00Z", log_line(574) + "\n" + sent)
    out = lp.decide("2026-12-14T23:59:00Z", {"574": ["HIR-1"]}, [named, before])
    assert [p["pr"] for p in out["ping"]] == [574]


def test_an_undated_ping_line_counts_for_the_day_its_comment_was_last_edited():
    """A line written before HIR-1101 has no date: the comment's last edit, after
    midnight, is when the message may have gone out."""
    named = comment("2026-12-12T09:00:00Z", log_line(574))
    old = {
        "createdAt": "2026-12-14T22:40:00Z",
        "updatedAt": "2026-12-14T23:20:00Z",
        "body": log_line(574) + "\nPinged Chandler: #574",
    }
    out = lp.decide("2026-12-14T23:59:00Z", {"574": ["HIR-1"]}, [named, old])
    assert out["ping"] == []


# --- a state put together wrongly is refused ------------------------------------------------


@pytest.mark.parametrize(
    "now, held, log",
    [
        ("not a time", {}, []),
        ("2026-12-13T12:00:00Z", [], []),
        ("2026-12-13T12:00:00Z", {"abc": ["HIR-1"]}, []),
        ("2026-12-13T12:00:00Z", {"574": "HIR-1"}, []),
        ("2026-12-13T12:00:00Z", {"574": ["ticket one"]}, []),
        ("2026-12-13T12:00:00Z", {}, {"body": "x"}),
        ("2026-12-13T12:00:00Z", {}, [{"body": "no time"}]),
        ("2026-12-13T12:00:00Z", {}, [{"createdAt": "yesterday", "body": "x"}]),
    ],
)
def test_a_wrong_state_is_refused(now, held, log):
    with pytest.raises(ValueError):
        lp.decide(now, held, log)


def test_the_command_refuses_a_state_with_a_field_missing(tmp_path, capsys):
    state = tmp_path / "s.json"
    state.write_text(json.dumps({"now": "2026-12-13T12:00:00Z", "log": []}))
    with pytest.raises(SystemExit):
        lp.main([str(state)])
    assert "held" in capsys.readouterr().err


def test_the_command_prints_the_answer(tmp_path, capsys):
    state = tmp_path / "s.json"
    state.write_text(
        json.dumps(
            {
                "now": "2026-12-13T12:00:00Z",
                "held": {"574": ["HIR-1"]},
                "log": [comment("2026-12-12T09:00:00Z", log_line(574))],
            }
        )
    )
    assert lp.main([str(state)]) == 0
    assert (
        json.loads(capsys.readouterr().out)["line"]
        == "Pinged Chandler: #574 (sent 2026-12-13 13:00 Berlin time)"
    )
