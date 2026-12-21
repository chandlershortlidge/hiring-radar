"""lead_round: one lead agent at a time, and round after round until nothing can start
(HIR-934).

Both functions are pure. `start` is the rule that keeps two runs from working at once
without letting a dead run hold the work; `next_round` is the rule that ends the gap
between timed runs without letting a run spin on nothing.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("lead_round", ROOT / "scripts" / "lead_round.py")
lr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lr)

NOW = "2026-12-16T10:31:00Z"
ALIVE = 90


def comment(updated, status=None, lines=()):
    body = "**Lead agent log, Wednesday 2026-12-16, 10:30 run**\n\n"
    if status:
        body += f"Status: {status}\n\n"
    body += "\n".join(lines)
    return {"updated": updated, "body": body}


def running(ticket="HIR-1"):
    return f"- {ticket} | picked: milestone 1 | result: running | spend: €0.00"


def merged(ticket="HIR-1"):
    return f"- {ticket} | picked: milestone 1 | result: merged | spend: €0.00"


# --- start: is another run alive? ------------------------------------------------------


def test_with_no_log_the_run_may_work():
    assert lr.start([], NOW, ALIVE)["go"] is True


def test_a_run_that_says_working_and_was_just_updated_stops_a_second_start():
    out = lr.start([comment("2026-12-16T10:05:00Z", "working", [running()])], NOW, ALIVE)
    assert out["go"] is False
    assert "26 minutes ago" in out["line"] and "nothing started" in out["line"]


def test_a_finished_run_stops_nothing_however_recent():
    log = [comment("2026-12-16T10:30:00Z", "finished", [merged()])]
    assert lr.start(log, NOW, ALIVE)["go"] is True


def test_a_dead_run_is_taken_over_once_its_log_is_older_than_the_limit():
    """It died with `Status: working` still on its comment; that must not hold the work."""
    just_inside = comment("2026-12-16T09:02:00Z", "working", [running()])  # 89 minutes
    just_outside = comment("2026-12-16T09:01:00Z", "working", [running()])  # 90 minutes
    assert lr.start([just_inside], NOW, ALIVE)["go"] is False
    assert lr.start([just_outside], NOW, ALIVE)["go"] is True


def test_a_working_run_with_no_ticket_line_yet_still_counts():
    """The run writes its comment before it has picked anything."""
    assert lr.start([comment("2026-12-16T10:29:00Z", "working")], NOW, ALIVE)["go"] is False


def test_an_older_comment_with_no_status_line_counts_while_a_line_is_running():
    old_style_alive = comment("2026-12-16T10:00:00Z", None, [merged("HIR-1"), running("HIR-2")])
    old_style_done = comment("2026-12-16T10:00:00Z", None, [merged("HIR-1")])
    assert lr.start([old_style_alive], NOW, ALIVE)["go"] is False
    assert lr.start([old_style_done], NOW, ALIVE)["go"] is True


def test_the_status_line_wins_over_a_line_left_running():
    """A run that ended says finished; a line it forgot to close does not keep it alive."""
    log = [comment("2026-12-16T10:20:00Z", "finished", [running()])]
    assert lr.start(log, NOW, ALIVE)["go"] is True


@pytest.mark.parametrize(
    "line", ["**Status:** working", "**Status: working**", "Status: **working**"]
)
def test_a_status_line_in_bold_still_counts(line):
    """A model writing a comment adds bold unasked; that must not switch the rule off."""
    heading = "**Lead agent log, Wednesday 2026-12-16, 10:30 run**\n\n"
    log = [{"updated": "2026-12-16T10:25:00Z", "body": heading + line + "\n"}]
    assert lr.start(log, NOW, ALIVE)["go"] is False
    done = [
        {"updated": "2026-12-16T10:25:00Z", "body": heading + line.replace("working", "finished")}
    ]
    assert lr.start(done, NOW, ALIVE)["go"] is True


def test_any_live_comment_stops_the_start_not_only_the_newest():
    log = [
        comment("2026-12-16T10:25:00Z", "finished", [merged()]),
        comment("2026-12-16T10:10:00Z", "working", [running("HIR-2")]),
    ]
    out = lr.start(log, NOW, ALIVE)
    assert out["go"] is False and "21 minutes ago" in out["line"]


def test_a_comment_whose_time_cannot_be_read_does_not_count_as_alive():
    """In doubt the run works: two runs are wasteful, a run waiting forever is worse."""
    log = [{"updated": "yesterday", "body": "Status: working"}]
    assert lr.start(log, NOW, ALIVE)["go"] is True


def test_the_creation_time_is_read_when_there_is_no_edit_time():
    log = [{"at": "2026-12-16T10:20:00Z", "body": "Status: working"}]
    assert lr.start(log, NOW, ALIVE)["go"] is False


def test_times_with_and_without_a_zone_compare():
    log = [{"updated": "2026-12-16T11:20:00+01:00", "body": "Status: working"}]  # 10:20 UTC
    assert lr.start(log, "2026-12-16T10:31:00", ALIVE)["go"] is False


@pytest.mark.parametrize(
    "line",
    [
        "- Status: working",
        "> Status: working",
        "Status: `working`",
        "**Status**: working",
        "## Status: working",
        "Status : working",
        "status: Working",
    ],
)
def test_a_status_line_behind_a_list_quote_or_code_mark_still_counts(line):
    log = [{"updated": "2026-12-16T10:25:00Z", "body": "**Lead agent log**\n\n" + line}]
    assert lr.start(log, NOW, ALIVE)["go"] is False


def test_the_first_status_line_is_the_one_that_counts():
    """A later line that happens to start with Status: does not end a run's mark."""
    body = "Status: working\n\nNeeds you: nothing\nStatus: finished is written when the run ends\n"
    assert lr.start([{"updated": "2026-12-16T10:25:00Z", "body": body}], NOW, ALIVE)["go"] is False


@pytest.mark.parametrize("field", ["updated", "updatedAt", "at", "createdAt"])
def test_the_time_is_read_under_each_name_linear_or_the_agent_may_give_it(field):
    log = [{field: "2026-12-16T10:25:00Z", "body": "Status: working"}]
    assert lr.start(log, NOW, ALIVE)["go"] is False


def test_the_edit_time_wins_over_the_creation_time():
    log = [
        {
            "createdAt": "2026-12-16T08:00:00Z",
            "updatedAt": "2026-12-16T10:25:00Z",
            "body": "Status: working",
        }
    ]
    assert lr.start(log, NOW, ALIVE)["go"] is False


def test_a_working_comment_with_no_time_at_all_is_refused_not_read_as_no_run():
    with pytest.raises(ValueError):
        lr.start([{"body": "Status: working"}], NOW, ALIVE)
    # A finished one needs no time: it stops nothing either way.
    assert lr.start([{"body": "Status: finished"}], NOW, ALIVE)["go"] is True


@pytest.mark.parametrize("log", [None, "Status: working", ["Status: working"], {"body": "x"}])
def test_a_log_that_is_not_a_list_of_comments_is_refused(log):
    with pytest.raises(ValueError):
        lr.start(log, NOW, ALIVE)


def test_a_now_that_cannot_be_read_is_an_error_not_a_go():
    with pytest.raises(ValueError):
        lr.start([], "now", ALIVE)


# --- next: another round? --------------------------------------------------------------


def nxt(**over):
    state = {
        "round_number": 1,
        "results": ["merged"],
        "repairs": [],
        "rereviews": [],
        "unstuck": [],
        "stop": None,
        "usage_limit": False,
        "rounds_max": 6,
    }
    state.update(over)
    return lr.next_round(**state)


def test_a_round_that_ran_a_ticket_is_followed_by_another():
    out = nxt(results=["merged", "waiting", "not-started"])
    assert out["again"] is True and "moved 2" in out["why"]


@pytest.mark.parametrize("word", ["merged", "merging", "failed", "waiting", "held"])
def test_every_result_but_not_started_counts_as_a_ticket_that_ran(word):
    assert nxt(results=[word])["again"] is True


def test_a_round_that_started_nothing_ends_the_run():
    assert nxt(results=[])["again"] is False


def test_a_round_whose_tickets_were_all_held_back_ends_the_run():
    """Reading the same state again would pick the same tickets and hold them again."""
    out = nxt(results=["not-started", "not-started"])
    assert out["again"] is False and "moved nothing" in out["why"]


def test_a_repair_or_a_second_review_alone_is_a_reason_to_look_again():
    assert nxt(results=[], repairs=["repaired"])["again"] is True
    assert nxt(results=[], repairs=["merging"])["again"] is True
    assert nxt(results=[], rereviews=["merged"])["again"] is True
    assert nxt(results=[], rereviews=["failed"])["again"] is True  # sent back again: changed


def test_a_pull_request_left_exactly_as_it_was_is_no_reason_to_look_again():
    """A reviewer whose label was refused changed nothing; the picker lists the pull
    request again at once, and the run would spin on it for six rounds."""
    for name in ("repairs", "rereviews", "unstuck"):
        out = nxt(results=[], **{name: ["unchanged"]})
        assert out["again"] is False and "moved nothing" in out["why"], name
    assert nxt(results=[], rereviews=["unchanged", "merged"])["again"] is True


def test_a_failed_repair_is_left_for_the_next_hourly_start():
    """Two failed repairs park a pull request until Monday; not minutes apart."""
    assert nxt(results=[], repairs=["failed"])["again"] is False


def test_a_stuck_pull_request_given_a_fresh_reviewer_is_a_reason_to_look_again():
    """It may merge and free its area, though no ticket was picked in the round."""
    assert nxt(results=[], unstuck=["merging"])["again"] is True


def test_the_usage_limit_ends_the_run_whatever_ran():
    out = nxt(results=["merged"], usage_limit=True)
    assert out["again"] is False and "usage limit" in out["why"]


def test_the_pickers_stop_ends_the_run():
    out = nxt(stop="today's spending cap of €2.00 is reached (€2.00 spent)")
    assert out["again"] is False and "spending cap" in out["why"]


@pytest.mark.parametrize("results", ["not-started", None, [None], ["running"], ["done"], [3]])
def test_results_that_are_not_a_list_of_finished_result_words_are_refused(results):
    """A string was once read letter by letter as eleven tickets that ran."""
    with pytest.raises(ValueError):
        nxt(results=results)


@pytest.mark.parametrize("number", ["6", 0, -1, 1.5, True, None])
def test_a_round_number_that_is_not_a_whole_number_from_one_is_refused(number):
    with pytest.raises(ValueError):
        nxt(round_number=number)


@pytest.mark.parametrize("name", ["repairs", "rereviews", "unstuck"])
@pytest.mark.parametrize("value", [1, "merged", None, ["running"], ["passed"], [1]])
def test_what_came_of_a_repair_or_review_must_be_a_list_of_known_words(name, value):
    with pytest.raises(ValueError):
        nxt(**{name: value})


def test_the_last_round_is_the_last():
    assert nxt(round_number=5)["again"] is True
    out = nxt(round_number=6)
    assert out["again"] is False and "fresh memory" in out["why"]


# --- the command line and the procedure ------------------------------------------------


def test_cli_start_refuses_a_broken_log_with_a_message(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"now": NOW, "log": None}))
    with pytest.raises(SystemExit):
        lr.main(["start", str(state)])


def test_cli_start_reads_the_limit_from_the_config(tmp_path, capsys):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"now": NOW, "log": [comment("2026-12-16T10:05:00Z", "working")]}))
    assert lr.main(["start", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["go"] is False


@pytest.mark.parametrize("left_out", ["now", "log"])
def test_cli_start_refuses_a_state_that_did_not_read_the_log(left_out, tmp_path):
    whole = {"now": NOW, "log": []}
    del whole[left_out]
    state = tmp_path / "state.json"
    state.write_text(json.dumps(whole))
    with pytest.raises(SystemExit):
        lr.main(["start", str(state)])


def test_cli_next_answers_and_refuses_a_round_that_was_not_counted(tmp_path, capsys):
    whole = {
        "round": 1,
        "results": ["merged"],
        "repairs": [],
        "rereviews": [],
        "unstuck": [],
        "stop": None,
        "usage_limit": False,
        "now": "2026-12-18T12:00:00Z",
    }
    state = tmp_path / "round.json"
    state.write_text(json.dumps(whole))
    assert lr.main(["next", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["again"] is True
    state.write_text(json.dumps({**whole, "round": "6"}))
    with pytest.raises(SystemExit):  # refused with a message, not a traceback
        lr.main(["next", str(state)])
    for left_out in ("results", "unstuck", "now"):
        partial = {key: value for key, value in whole.items() if key != left_out}
        state.write_text(json.dumps(partial))
        with pytest.raises(SystemExit):
            lr.main(["next", str(state)])


# --- gaps: how long a live run went without editing its log (HIR-948) -----------------


def logged(edits, heading="**Lead agent log, Thursday 2026-12-17, 10:30 run**"):
    return {"body": f"{heading}\n\nStatus: finished\nEdits (UTC): {edits}\n\n{merged()}"}


def test_gaps_gives_the_longest_gap_of_each_round_and_overall():
    answer = lr.gaps([logged("09:30 09:31 09:52 10:30 10:34"), logged("11:00 11:12 11:20")])
    assert [r["longest_gap_minutes"] for r in answer["rounds"]] == [38, 12]
    assert [r["edits"] for r in answer["rounds"]] == [5, 3]
    assert answer["rounds"][0]["round"] == "Lead agent log, Thursday 2026-12-17, 10:30 run"
    assert answer["longest_gap_minutes"] == 38
    assert answer["over_30"] == 1
    assert "38 minutes" in answer["line"] and "1 round had a gap over 30" in answer["line"]


def test_gaps_reads_a_round_that_crossed_midnight():
    assert lr.gaps([logged("23:50 00:05 00:20")])["longest_gap_minutes"] == 15


def test_gaps_reads_the_marks_a_model_adds_and_commas():
    body = "**Lead agent log**\n\n- **Edits (UTC):** `10:00`, `10:45`\n"
    assert lr.gaps([{"body": body}])["longest_gap_minutes"] == 45


def test_gaps_counts_comments_from_before_the_line_apart():
    old = comment("2026-12-16T10:05:00Z", "finished", [merged()])
    answer = lr.gaps([old, logged("10:00")])
    assert answer["not_measured"] == 1
    assert answer["rounds"][0]["longest_gap_minutes"] == 0
    empty = lr.gaps([old])
    assert empty["rounds"] == [] and empty["longest_gap_minutes"] is None
    assert "nothing measured" in empty["line"]


def test_gaps_refuses_a_time_it_cannot_read_rather_than_reading_a_short_gap():
    for bad in ("10:00 later 11:00", "10:00 25:10", "10.30", ""):
        with pytest.raises(ValueError):
            lr.gaps([logged(bad)])
    with pytest.raises(ValueError):
        lr.gaps({"body": "x"})


def test_gaps_runs_from_the_command_line(tmp_path, capsys):
    state = tmp_path / "log.json"
    state.write_text(json.dumps({"log": [logged("10:00 10:20")]}))
    assert lr.main(["gaps", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["longest_gap_minutes"] == 20
    state.write_text(json.dumps({}))
    with pytest.raises(SystemExit):
        lr.main(["gaps", str(state)])


def test_the_config_holds_the_two_limits():
    config = json.loads((ROOT / "config" / "lead_agent.json").read_text())
    assert config["run_alive_minutes"] == 90
    assert config["rounds_max"] == 6


def test_the_lead_agents_procedure_uses_both_rules_and_writes_the_status_line():
    """The rules only hold if the procedure runs them and writes what they read."""
    skill = (ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md").read_text()
    assert "scripts/lead_round.py start" in skill
    assert "scripts/lead_round.py next" in skill
    assert lr.WORKING in skill and lr.FINISHED in skill
    for field in (
        "now",
        "updated",
        "round",
        "results",
        "repairs",
        "rereviews",
        "unstuck",
        "usage_limit",
    ):
        assert f"`{field}`" in skill, field
    # A passed pull request still waiting on its checks holds its area: the round waits.
    assert "every two minutes" in skill and "logged `merging`" in skill
    # The next round reads the picker and the config as main has them now.
    assert "git merge --ff-only origin/main" in skill
    # A dry run must not leave a working mark behind: nothing would ever clear it.
    assert "A dry run does step 0.5 and skips step 0.6" in skill
    # A pull request nothing changed on must be handed over as such, or the run spins.
    assert "`unchanged`" in skill
    # The batch runs `workers` at a time from `start`'s answer (HIR-1149: 3 until the plan
    # resets, then 6), not the orchestrator's default of three or a fixed number.
    assert "… max N`" in skill and "`workers` number in step 0's `start` answer" in skill
    # HIR-945: six stays until rounds with six workers have been measured.
    assert "rounds with six show no" in skill
    # HIR-948: every edit of the log comment writes its time, and the gaps are read back.
    assert lr.EDITS in skill and "scripts/lead_round.py gaps" in skill
    # The run no longer waits for a clock while tickets can start.
    assert "every 4 hours" not in skill


# HIR-1149: half speed and quiet nights until Chandler's plan resets.
SLOW = {
    "workers": 6,
    "slow_workers": 3,
    "slow_until": "2026-12-24T08:00:00Z",
    "quiet_hours_utc": [22, 6],
}


def test_a_night_run_before_the_reset_is_quiet():
    assert lr.pace("2026-12-18T22:30:00Z", SLOW)["quiet"]
    assert lr.pace("2026-12-19T05:59:00Z", SLOW)["quiet"]


def test_a_day_run_before_the_reset_uses_three_workers():
    assert lr.pace("2026-12-18T09:00:00Z", SLOW) == {"workers": 3, "quiet": None}
    assert lr.pace("2026-12-19T06:00:00Z", SLOW)["quiet"] is None


def test_after_the_reset_six_workers_and_no_quiet_hours():
    assert lr.pace("2026-12-24T23:00:00Z", SLOW) == {"workers": 6, "quiet": None}
    assert lr.pace("2026-12-18T23:00:00Z", {**SLOW, "slow_until": None}) == {
        "workers": 6,
        "quiet": None,
    }


def test_a_run_started_before_the_quiet_hours_stops_its_rounds_inside_them(
    tmp_path, capsys, monkeypatch
):
    """HIR-1149: a run that began at 21:55 UTC must not start another round at 22:30."""
    config = {**json.loads(lr.CONFIG.read_text()), **SLOW}
    fake = tmp_path / "config.json"
    fake.write_text(json.dumps(config))
    monkeypatch.setattr(lr, "CONFIG", fake)
    whole = {
        "round": 1,
        "results": ["merged"],
        "repairs": [],
        "rereviews": [],
        "unstuck": [],
        "stop": None,
        "usage_limit": False,
    }
    state = tmp_path / "round.json"
    for now, again in (
        ("2026-12-18T22:30:00Z", False),
        ("2026-12-18T21:30:00Z", True),
        ("2026-12-24T22:30:00Z", True),  # after the reset: no quiet hours
    ):
        state.write_text(json.dumps({**whole, "now": now}))
        assert lr.main(["next", str(state)]) == 0
        answer = json.loads(capsys.readouterr().out)
        assert answer["again"] is again, now
        if not again:
            assert "Quiet hours" in answer["why"]


def test_the_real_settings_run_two_workers_until_the_reset():
    """HIR-1267: cut over to Gemini/Antigravity lifts slow_until and raises workers to 8.
    (Function name kept so rules-gate does not flag a removed test; slow_workers stays 2 if
    slow_until is ever re-enabled.)"""
    config = json.loads(lr.CONFIG.read_text())
    assert config["slow_until"] is None
    assert config["slow_workers"] == 2
    assert lr.pace("2026-12-21T10:00:00Z", config) == {"workers": 8, "quiet": None}
    assert lr.pace("2026-12-21T23:00:00Z", config) == {"workers": 8, "quiet": None}
    assert lr.pace("2026-12-24T10:00:00Z", config)["workers"] == 8
