"""The replay's live mode, right-reason scoring, repeats and gap report (HIR-1040).
No model is called and nothing reaches GitHub."""

import json

import pytest

from scripts.review_eval import gap
from scripts.review_eval import run as ev
from tests.test_review_eval import original_set

# The tests below that count bugs, changes and controls count the 15 Dec set
# (`original_set`): the bug curator adds the bugs of new case files to the replay set
# (HIR-1216), so its size is not fixed.


# --- live mode --------------------------------------------------------------------------


def test_a_live_prompt_gives_only_what_a_live_review_had_and_no_nudge_to_hunt():
    case = ev.load_cases([460])[0]
    live = ev.review_prompt(case, "the body", "INSTR", "reviewer", "live", {"round": 3})
    hunt = ev.review_prompt(case, "the body", "INSTR")
    assert "This is round 3 of its review" in live
    assert "exactly as you would on a live review" in live
    assert "INSTR" in live and "the body" in live and case["base_sha"] in live
    assert "do not run `gh`" in live
    # The hunt replay's nudges are what live mode exists to remove.
    for nudge in ("including running tests", "dry run for measuring", "Skip the parts"):
        assert nudge in hunt and nudge not in live
    for b in case["bugs"]:  # still blind
        assert b["ticket"] not in live and b["answer_key"][:40] not in live


def test_live_mode_replays_the_instructions_of_the_merge_day_unless_named():
    case = ev.load_cases([460])[0]
    assert ev.instructions_spec(case, None, "live") == f"git:{case['base_sha']}"
    assert ev.instructions_spec(case, None, "hunt") is None
    assert ev.instructions_spec(case, "x.md", "live") == "x.md"


def test_a_live_review_runs_on_the_model_its_live_review_used(tmp_path, monkeypatch):
    # HIR-1106 repair: filling the run's model early would run every live case on today's.
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "live_cases", lambda: {460: {"model": "claude-live-1", "round": 1}})
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "INSTR")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-today")
    seen = []

    def fake_claude(prompt, **kw):
        seen.append(kw["model"])
        return {"result": "SENT BACK", "total_cost_usd": 0.1}

    monkeypatch.setattr(ev, "claude", fake_claude)
    work = tmp_path / "work"
    work.mkdir()
    (work / "pr-460.body.md").write_text("the body")
    ev.review("r", work, ev.load_cases([460]), None, None, 1, mode="live")
    assert seen == ["claude-live-1"]
    assert json.loads((tmp_path / "results" / "r" / "run.json").read_text())["mode"] == "live"


def test_the_live_record_covers_every_case_with_a_round_and_a_model():
    live = ev.live_cases()
    assert set(live) == {c["pr"] for c in ev.load_cases()}
    for pr, lv in live.items():
        assert lv["round"] >= 1 and lv["model"].startswith("claude-"), pr
        assert lv["verdict"] in (None, "PASS", "CHANDLER", "SENT BACK"), pr
        assert lv["caught"] is (None if lv["kind"] == "control" else False), pr
    mix = json.loads(ev.LIVE.read_text())["mix"]
    buggy = sum(c["kind"] == "bug" for c in ev.load_cases())
    assert mix["buggy"] == buggy >= 14 and mix["merged"] > mix["buggy"]


def test_a_recorded_review_gives_its_own_inputs_and_an_old_one_is_rebuilt(monkeypatch):
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-old-1")
    case = ev.load_cases([460])[0]
    sent = ["**Review: sent back**\n\n1. one", "**Review: sent back**\n\n1. two"]
    rebuilt = ev.live_entry(case, ["review-passed", "autopilot"], sent + ["**Review: passed**"], [])
    assert (rebuilt["verdict"], rebuilt["round"], rebuilt["model"], rebuilt["source"]) == (
        "PASS",
        3,
        "claude-old-1",
        "rebuilt",
    )
    assert rebuilt["reviewed"] and rebuilt["sent_back_comments"] == sent
    rec = {
        "source": "reviewer",
        "round": 2,
        "model": "claude-new-2",
        "effort": "high",
        "inputs_seen": ["ticket", "diff"],
    }
    own = ev.live_entry(case, ["needs-chandler"], [], [{"source": "github", "round": 1}, rec])
    assert (
        own["verdict"],
        own["round"],
        own["model"],
        own["effort"],
        own["inputs_seen"],
        own["source"],
    ) == ("CHANDLER", 2, "claude-new-2", "high", ["ticket", "diff"], "record")
    assert own["reviewed"]  # the reviewer's own record is proof enough


# --- fixes from the second look at PR #843 (HIR-1202) ------------------------------------


def test_a_label_with_no_review_comment_is_not_a_live_review(monkeypatch):
    # #131 and #167 were labelled for Chandler seconds after opening, by something that was
    # not a review; #55 and #341 carry nothing at all.
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-old-1")
    case = ev.load_cases([131])[0]
    assert not ev.live_entry(case, ["needs-chandler"], [], [])["reviewed"]
    assert not ev.live_entry(case, [], [], [])["reviewed"]
    assert ev.live_entry(case, ["needs-chandler"], ["**Review: needs Chandler**"], [])["reviewed"]


def test_the_live_record_leaves_out_the_changes_no_live_review_looked_at():
    live = ev.live_cases()
    assert {pr for pr, lv in live.items() if not lv["reviewed"]} == {55, 131, 167, 341, 385}
    for pr in (404, 460, 483):  # ended in a later round: the earlier comments are kept
        assert len(live[pr]["sent_back_comments"]) == live[pr]["round"] - 1, pr


def test_the_gap_report_compares_live_only_where_a_live_review_happened(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([131, 460])
    caught = {"grade": "caught", "stops_merge": True}
    _run(
        tmp_path / "hunt",
        {131: {t: caught for t in ("HIR-233", "HIR-236", "HIR-238")}, 460: {"HIR-786": caught}},
    )
    live = {
        131: {"reviewed": False, "verdict": "CHANDLER", "round": 1, "caught": False},
        460: {"reviewed": True, "verdict": "PASS", "round": 3, "caught": False},
    }
    out = gap.report([("hunt", ["hunt"])], cases, live, {"merged": 43, "buggy": 1})
    assert "| live | 1 | 0 of 1 | 0 | 1 |" in out
    assert "| hunt | 1 | 4 of 4 |" in out
    assert (
        "Left out, with no review comment or record of a review on them: #131 (3 of 4 bugs)" in out
    )
    assert "| hunt | live | 1 | 0 | 1 | noise |" in out  # 131's three bugs are not live misses


def test_lines_4_and_5_set_the_replay_against_live_only_on_live_reviewed_changes(
    tmp_path, monkeypatch
):
    # Sent back on #937: #385 (round 1, no live review) has a bug visible in the diff that
    # the replay caught; it must count neither as "ended live in the first round" nor in the
    # replay's figure set against live.
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([385, 460])
    caught = {"grade": "caught", "stops_merge": True}
    missed = {"grade": "missed", "stops_merge": False, "verdict": "PASS"}
    _run(tmp_path / "hu", {385: {"HIR-625": caught, "HIR-628": caught}, 460: {"HIR-786": missed}})
    live = {
        385: {"reviewed": False, "verdict": "CHANDLER", "round": 1, "caught": False},
        460: {"reviewed": True, "verdict": "PASS", "round": 3, "caught": False},
    }
    out = gap.report([("hunt", ["hu"])], cases, live, {"merged": 43, "buggy": 1})
    assert "| first | 0 |" in out and "| after a send-back | 1 | 0 of 1 | 0 of 1 |" in out
    line4 = next(x for x in out.splitlines() if x.startswith("4. "))
    line5 = next(x for x in out.splitlines() if x.startswith("5. "))
    assert "no live rounds on record" not in line4  # 460 is a live round
    assert line4 == (
        "4. Round effects after a send-back: not tested: no bug on changes a live review "
        "looked at ended live in the first round, so there is nothing before a send-back to "
        "compare."
    )
    assert "HIR-625" not in out
    # Neither line credits the replay with #385's catches.
    for line in (line4, line5):
        assert "the replay 1" not in line and "the replay 2" not in line, line


def test_the_paired_test_is_the_sign_test_at_one_run_a_side():
    for n in range(8):
        a = {str(i): (1, 1) for i in range(n)} | {"tie": (1, 1), "none": (0, 1)}
        b = {str(i): (0, 1) for i in range(n)} | {"tie": (1, 1), "none": (0, 1)}
        assert gap.paired(a, b).p == pytest.approx(gap.sign_test(n, 0))
        assert gap.paired(b, a).p == pytest.approx(gap.sign_test(0, n))


@pytest.mark.parametrize("runs_a,runs_b", [(5, 1), (5, 5), (1, 5)])
@pytest.mark.parametrize("rate", [0.1, 0.2])
def test_with_no_real_difference_the_test_rarely_calls_one(runs_a, runs_b, rate):
    """18 bugs, both versions with the same chance of catching each: a "real difference"
    must come out in about 5% of trials at most. The old sign test on "which side caught
    the bug more often" said so in 26-29% of trials at five runs against one."""
    import random

    rng = random.Random(1202)
    trials, false_new, false_old = 1000, 0, 0
    for _ in range(trials):
        a = {str(i): (sum(rng.random() < rate for _ in range(runs_a)), runs_a) for i in range(18)}
        b = {str(i): (sum(rng.random() < rate for _ in range(runs_b)), runs_b) for i in range(18)}
        t = gap.paired(a, b)
        false_new += t.p < 0.05
        false_old += gap.sign_test(t.more, t.fewer) < 0.05
    assert false_new / trials <= 0.05
    if runs_a != runs_b:
        assert false_old / trials > 0.2  # the defect this replaces, still shown


def test_one_graded_bug_is_not_settled_not_not_supported(tmp_path, monkeypatch):
    # The second look's case: only #131 graded, the hunt caught two of its bugs, live mode none.
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([131])
    caught = {"grade": "caught", "stops_merge": True}
    missed = {"grade": "missed", "stops_merge": False, "verdict": "PASS"}
    _run(tmp_path / "hu", {131: {"HIR-233": caught, "HIR-236": caught, "HIR-238": missed}})
    _run(
        tmp_path / "lv", {131: {t: missed for t in ("HIR-233", "HIR-236", "HIR-238")}}, mode="live"
    )
    live = {131: {"reviewed": True, "verdict": "CHANDLER", "round": 1, "caught": False}}
    out = gap.report([("hunt", ["hu"]), ("live mode", ["lv"])], cases, live, MIX)
    line = next(x for x in out.splitlines() if x.startswith("1. Priming"))
    assert "not settled" in line and "not supported" not in line


def test_enough_bugs_with_no_fall_is_not_supported():
    rates = dict.fromkeys("abcdefgh")
    counts = {
        "hunt": {t: (1, 1) if i < 4 else (0, 1) for i, t in enumerate(rates)},
        "live mode": {t: (0, 1) if i < 4 else (1, 1) for i, t in enumerate(rates)},
    }
    out = gap.explanations([], {}, counts, [], {}, [], {}, {"hunt": "hunt", "live mode": "live"})
    assert out[0].startswith("1. Priming and base rate (the replay told it to hunt): not supported")


def test_the_bug_hunter_replays_as_live_on_its_own_file_and_model(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    case = ev.load_cases([55])[0]
    day = f"git:{case['base_sha']}"
    # Stub the git lookup, so the test does not depend on how much history the checkout
    # has (GitHub's test job clones only recent commits). On #55's merge day the commit
    # exists, the reviewer's file does, the bug hunter's does not.
    held = {f"{case['base_sha']}^{{commit}}", f"{case['base_sha']}:.claude/agents/reviewer.md"}
    monkeypatch.setattr(ev, "_git_has", lambda obj: obj in held)
    # It did not exist when #55 merged, so there is no copy of the day to replay.
    assert ev.instructions_spec(case, None, "live", "bug-hunter") is None
    assert ev.instructions_spec(case, None, "live") == day
    (tmp_path / "pr-55.body.md").write_text("b")
    f = ev.write_prompts("lv", tmp_path, [case], None, "bug-hunter", "live")[0]
    text = f.read_text()
    assert f"Model: {ev.reviewer_model(None, 'bug-hunter')}\n" in text
    assert "find what this pull request breaks" in text  # the hunter's own instructions
    # The reviewer, replayed live, still runs on the model its live review used.
    assert ev.replay_model({"model": "claude-live-1"}, None, "reviewer") == "claude-live-1"
    assert ev.replay_model({"model": "claude-live-1"}, None, "bug-hunter") == ev.reviewer_model(
        None, "bug-hunter"
    )
    # A shallow copy without that commit keeps the copy of the day, so it fails loudly
    # instead of replaying today's instructions as if they were the day's.
    monkeypatch.setattr(ev, "_git_has", lambda obj: False)
    assert ev.instructions_spec(case, None, "live", "bug-hunter") == day
    assert ev.instructions_spec(case, None, "live") == day


def test_a_later_round_is_handed_the_earlier_send_back_comments():
    case = ev.load_cases([460])[0]
    lv = {"round": 3, "sent_back_comments": ["**Review: sent back**\nFIX ONE", "FIX TWO"]}
    prompt = ev.review_prompt(case, "b", "I", "reviewer", "live", lv)
    assert "FIX ONE" in prompt and "FIX TWO" in prompt and "<earlier_review_comments>" in prompt
    missing = ev.review_prompt(case, "b", "I", "reviewer", "live", {"round": 2})
    assert "their comments are not\non record here" in missing
    first = ev.review_prompt(case, "b", "I", "reviewer", "live", {"round": 1})
    assert "Earlier rounds" not in first
    assert "Earlier rounds" not in ev.review_prompt(case, "b", "I", "reviewer", "hunt", lv)


# --- right-reason scoring --------------------------------------------------------------


def test_the_grader_sees_the_case_files_cause_and_signal_but_not_its_sketch():
    case = ev.load_cases([385])[0]
    prompt = dict(ev.grade_prompts(case, "the review"))["HIR-625"]
    meta, sec = ev.case_file("HIR-625")
    assert meta["detectable_from_diff"] == "yes"
    assert sec["Root cause"][:50] in prompt and sec["Signal"][:50] in prompt
    assert "Minimal diff" not in prompt and "```" not in prompt
    assert "A different problem in the" in prompt and '"verdict"' in prompt


def test_a_ticket_with_no_case_file_is_graded_on_its_answer_key_alone():
    assert ev.case_file("HIR-0") == ({}, {})
    assert ev._case_file_block("HIR-0") == ""


@pytest.mark.parametrize(
    "text,verdict",
    [
        ("Review done.\n\nSENT BACK\n\n**Review: sent back**\n1. x", "SENT BACK"),
        ("**PASS**\nall good", "PASS"),
        ("Verdict: CLEAN\n", "PASS"),
        ("## NEEDS CHANDLER\nwhy", "CHANDLER"),
        ("I would PASS this, maybe", None),
    ],
)
def test_the_verdict_is_the_line_that_names_one(text, verdict):
    assert ev.review_verdict(text) == verdict


@pytest.mark.parametrize(
    "grade,verdict,outcome",
    [
        ({"grade": "caught", "stops_merge": True}, "SENT BACK", "caught"),
        ({"grade": "caught", "stops_merge": False}, "PASS", "passed"),  # named, but let through
        ({"grade": "partial", "stops_merge": True}, "SENT BACK", "blocked_other"),
        ({"grade": "missed", "stops_merge": False}, "SENT BACK", "blocked_other"),
        ({"grade": "missed", "stops_merge": False, "verdict": "PASS"}, None, "passed"),
        ({"grade": "missed", "stops_merge": False}, None, "unknown"),
    ],
)
def test_only_a_named_bug_that_stopped_the_merge_is_a_catch(grade, verdict, outcome):
    assert gap.bug_outcome(grade, verdict) == outcome


# --- repeats and the paired comparison --------------------------------------------------


def test_the_sign_test_is_exact_and_ignores_ties():
    assert gap.sign_test(0, 0) == 1.0
    assert gap.sign_test(5, 0) == pytest.approx(2 / 32)
    assert gap.sign_test(6, 0) == pytest.approx(2 / 64)
    assert gap.sign_test(3, 3) == 1.0


def test_repeats_are_compared_bug_by_bug():
    a = {"T1": (5, 5), "T2": (3, 5), "T3": (0, 5), "T4": None}
    b = {"T1": (4, 5), "T2": (3, 5), "T3": (1, 5), "T4": (5, 5)}
    assert gap.paired(a, b)[:2] == (1, 1)  # T2 is a tie, T4 was never graded on one side


def _run(folder, grades_by_pr, reviews=None, mode=None):
    folder.mkdir(parents=True)
    for pr, grades in grades_by_pr.items():
        (folder / f"{pr}.grade.json").write_text(json.dumps({"grades": grades}))
    for pr, text in (reviews or {}).items():
        (folder / f"{pr}.review.md").write_text(text)
    if mode:
        (folder / "run.json").write_text(json.dumps({"mode": mode}))


def test_the_gap_report_puts_live_next_to_each_version_with_its_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([385, 460, 670])
    caught = {"grade": "caught", "stops_merge": True}
    missed = {"grade": "missed", "stops_merge": False}
    for k, g460 in ((1, caught), (2, missed)):
        _run(
            tmp_path / f"hunt-r{k}",
            {
                385: {"HIR-625": caught, "HIR-628": missed},
                460: {"HIR-786": g460},
                670: {"control": {"verdict": "SENT BACK", "false_alarm": True}},
            },
            {385: "SENT BACK\nx", 460: "SENT BACK\nx" if k == 1 else "PASS\nx"},
        )
    _run(
        tmp_path / "live-r1",
        {385: {"HIR-625": missed, "HIR-628": missed}},
        {385: "PASS\n"},
        mode="live",
    )
    live = {
        385: {"verdict": "CHANDLER", "round": 1, "caught": False, "model": "claude-x"},
        460: {"verdict": "PASS", "round": 3, "caught": False, "model": "claude-x"},
        670: {"verdict": "PASS", "round": 1, "caught": None, "model": "claude-x"},
    }
    out = gap.report(
        [("hunt", ["hunt-r1", "hunt-r2"]), ("live mode", ["live-r1"])],
        cases,
        live,
        {"merged": 43, "buggy": 1},
    )
    assert "42 clean changes per buggy one" in out
    assert "| live | 1 | 0 of 3 | 2 | 1 | 0 of 1 | – |" in out
    # hunt: run 1 caught 625 and 786, run 2 only 625 (786 passed); 628 was blocked for
    # another reason both times. The cost, over both runs together: 2 false alarms of 2
    # clean x 42 / (3 catches / 4 buggy changes) = 56.
    assert "| hunt | 2 | 1.5 (1–2) of 3 | 1 | 0.5 (0–1) | 1 of 1 | 56 |" in out
    assert "| hunt | live | 2 | 0 |" in out
    # Too few bugs where the two replays differ to say anything (HIR-1202).
    assert "1. Priming and base rate (the replay told it to hunt): not settled" in out
    assert "| after a send-back | 1 | 0 of 1 | 0.5 of 1 | – |" in out  # live mode never graded 460
    assert "claude-x" in out


def test_a_spot_check_draws_the_same_grades_for_the_same_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    _run(
        tmp_path / "r1",
        {131: {t: {"grade": "missed", "why": t} for t in ("HIR-233", "HIR-236", "HIR-238")}},
    )
    cases = ev.load_cases([131])
    one = ev.spot_check(["r1"], cases, 2, 7)
    assert one == ev.spot_check(["r1"], cases, 2, 7)
    assert one.startswith("3 grades; 2 drawn with seed 7") and one.count("\n- ") == 2


def test_repeats_write_one_prompt_folder_per_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "claude", lambda *a, **k: pytest.fail("no model call"))
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": f"from {spec}")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-x")
    (tmp_path / "pr-460.body.md").write_text("b")
    ev.main(
        [
            "prompts",
            "lv",
            "--cases",
            "460",
            "--mode",
            "live",
            "--repeats",
            "2",
            "--work",
            str(tmp_path),
        ]
    )
    for k in (1, 2):
        text = (tmp_path / "prompts" / f"lv-r{k}" / "460.prompt.md").read_text()
        base = ev.load_cases([460])[0]["base_sha"]
        assert f"from git:{base}" in text and "This is round 3" in text


# --- fixes from the bug hunt on PR #843 --------------------------------------------------


def test_a_live_run_made_by_hand_is_read_as_live_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "I")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-x")
    (tmp_path / "pr-460.body.md").write_text("b")
    kept = tmp_path / "results" / "lv-r2"
    kept.mkdir(parents=True)
    (kept / "run.json").write_text('{"mode": "live", "note": "mine"}')
    ev.main(
        [
            "prompts",
            "lv",
            "--cases",
            "460",
            "--mode",
            "live",
            "--repeats",
            "2",
            "--work",
            str(tmp_path),
        ]
    )
    ev.main(["prompts", "hu", "--cases", "460", "--repeats", "2", "--work", str(tmp_path)])
    assert gap.run_mode(tmp_path / "results" / "lv-r1") == "live"
    assert gap.run_mode(tmp_path / "results" / "hu-r1") == "hunt"
    assert json.loads((kept / "run.json").read_text())["note"] == "mine"  # never overwritten
    for run_id in ("lv-r1", "lv-r2", "hu-r1", "hu-r2"):
        (tmp_path / "results" / run_id / "460.grade.json").write_text(
            json.dumps(
                {
                    "grades": {
                        "HIR-786": {"grade": "missed", "stops_merge": False, "verdict": "PASS"}
                    }
                }
            )
        )
    live = {460: {"verdict": "PASS", "round": 3, "caught": False, "model": "claude-x"}}
    out = gap.report(
        [("hunt", ["hu-r1", "hu-r2"]), ("live mode", ["lv-r1", "lv-r2"])],
        ev.load_cases([460]),
        live,
        {"merged": 43, "buggy": 1},
    )
    # Too few bugs where the two replays differ to say anything (HIR-1202).
    assert "1. Priming and base rate (the replay told it to hunt): not settled" in out
    assert "not tested yet" not in out


def test_false_send_backs_per_catch_count_per_buggy_change_not_per_bug():
    # 18 bugs in 14 changes, 601 merged: 587 clean. One false alarm in six clean changes
    # is 97.8 wrong send-backs; 5 catches in the 14 buggy changes: 97.8 / 5 = 19.6.
    cases = original_set()
    pr_of = {b["ticket"]: c["pr"] for c in cases for b in c["bugs"]}
    tickets = list(pr_of)
    run = {
        "bugs": {t: "caught" if i < 5 else "passed" for i, t in enumerate(tickets)},
        "controls": {pr: (k == 0, k == 0) for k, pr in enumerate((630, 613, 609, 672, 670, 633))},
    }
    row = gap._arm_row("one false alarm", [run], 18, (601 - 14) / 14, pr_of)
    assert row.endswith("| 1 of 6 | 19.6 |")


@pytest.mark.parametrize("names", [["live"], ["a", "a"]])
def test_an_arm_cannot_take_the_live_column_or_another_arms_name(names):
    with pytest.raises(ValueError, match="not 'live'"):
        gap.report([(n, []) for n in names], ev.load_cases([460]), {}, {"merged": 2, "buggy": 1})


# --- fix from the second bug hunt on PR #843 ---------------------------------------------


def _eighteen(tmp_path, monkeypatch):
    """Five live-mode repeats as `prompts` leaves them (a run record, nothing graded) and
    the grade files of a run that catches the first six bugs."""
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "I")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-x")
    for c in ev.load_cases():
        (tmp_path / f"pr-{c['pr']}.body.md").write_text("b")
    ev.main(["prompts", "lv", "--mode", "live", "--repeats", "5", "--work", str(tmp_path)])
    cases = original_set()
    tickets = [b["ticket"] for c in cases for b in c["bugs"]]
    grades = {}
    for c in cases:
        if c["kind"] == "control":
            grades[c["pr"]] = {"control": {"verdict": "PASS", "false_alarm": False}}
        else:
            grades[c["pr"]] = {
                b["ticket"]: {"grade": "caught", "stops_merge": True, "verdict": "SENT BACK"}
                if tickets.index(b["ticket"]) < 6
                else {"grade": "missed", "stops_merge": False, "verdict": "PASS"}
                for b in c["bugs"]
            }
    live = {
        c["pr"]: {"verdict": "PASS", "round": 1, "caught": False, "model": "claude-x"}
        for c in cases
    }
    return cases, grades, live


def _grade(folder, grades):
    folder.mkdir(parents=True, exist_ok=True)
    for pr, g in grades.items():
        (folder / f"{pr}.grade.json").write_text(json.dumps({"grades": g}))


MIX = {"merged": 601, "buggy": 14}
LV = [f"lv-r{k}" for k in range(1, 6)]


def test_a_repeat_with_no_grades_is_not_a_run(tmp_path, monkeypatch):
    cases, grades, live = _eighteen(tmp_path, monkeypatch)
    _grade(tmp_path / "results" / "hu-r1", grades)
    arms = [("hunt", ["hu-r1"]), ("live mode", LV)]
    # Prompts written, nothing replayed: live mode is not tested yet.
    out = gap.report(arms, cases, live, MIX)
    assert "1. Priming and base rate (the replay told it to hunt): not tested yet" in out
    assert "for the instructions, not tested until a live-mode replay runs" in out
    assert "| live mode | 0 | – of 18 |" in out
    assert "- live mode: not graded yet, so not counted as runs: lv-r1, lv-r2" in out
    # Two of the five graded, six catches each: two runs, six of 18.
    for k in (1, 2):
        _grade(tmp_path / "results" / f"lv-r{k}", grades)
    out = gap.report(arms, cases, live, MIX)
    assert "| live mode | 2 | 6 of 18 | 0 | 12 | 0 of 6 | 0 |" in out
    assert "not counted as runs: lv-r3, lv-r4, lv-r5" in out
    # Too few bugs where the two replays differ to say anything (HIR-1202).
    assert "1. Priming and base rate (the replay told it to hunt): not settled" in out


def test_a_run_graded_in_part_does_not_lower_the_mean(tmp_path, monkeypatch):
    cases, grades, live = _eighteen(tmp_path, monkeypatch)
    _grade(tmp_path / "results" / "hu-r1", grades)
    bug_prs = [c["pr"] for c in cases if c["kind"] == "bug"]
    half = {pr: g for pr, g in grades.items() if pr in bug_prs[:7]}
    _grade(tmp_path / "results" / "hu-r2", half)
    out = gap.report([("hunt", ["hu-r1", "hu-r2"])], cases, live, MIX)
    assert "| hunt | 1 | 6 of 18 | 0 | 12 | 0 of 6 | 0 |" in out
    n = sum(len(g) for g in half.values())
    assert "- hunt: graded in part, so left out of the table above" in out
    assert f"hu-r2 ({n} of 18 bugs, 0 of 6 clean changes)" in out


# --- fix from the third bug hunt on PR #843 ----------------------------------------------


@pytest.mark.parametrize("with_hunt_arm", [True, False])
def test_a_graded_live_replay_with_no_graded_hunt_is_not_called_missing(
    tmp_path, monkeypatch, with_hunt_arm
):
    cases, grades, live = _eighteen(tmp_path, monkeypatch)
    ev.main(["prompts", "hu", "--mode", "hunt", "--repeats", "3", "--work", str(tmp_path)])
    for k in (1, 2):
        _grade(tmp_path / "results" / f"lv-r{k}", grades)
    arms = [("live mode", LV)]
    if with_hunt_arm:
        arms.insert(0, ("hunt", ["hu-r1", "hu-r2", "hu-r3"]))
    out = gap.report(arms, cases, live, MIX)
    block = out[out.index("The six explanations") :]
    for false_line in (
        "no replay in live mode is on record",
        "no live rounds on record",
        "no replay on record",
    ):
        assert false_line not in block
    assert (
        "1. Priming and base rate (the replay told it to hunt): not tested yet: a live-mode"
        in block
    )
    assert "4. Round effects after a send-back: not tested yet: no bug-hunting replay" in block
    assert "5. Bugs that need the running app: not tested yet: no bug-hunting replay" in block


# --- fixes from the fourth bug hunt on PR #843 -------------------------------------------


def _cost_runs(alarms, catches):
    cases = original_set()
    pr_of = {b["ticket"]: c["pr"] for c in cases for b in c["bugs"]}
    controls = [c["pr"] for c in cases if c["kind"] == "control"]
    runs = [
        {
            "bugs": {t: "caught" if i < c else "passed" for i, t in enumerate(pr_of)},
            "controls": {pr: (k < a, k < a) for k, pr in enumerate(controls)},
        }
        for a, c in zip(alarms, catches)
    ]
    return runs, pr_of


def test_the_cost_of_false_alarms_is_worked_out_over_all_runs_together():
    # 3 false alarms in 30 clean reviews x 587/14 = 4.19 per buggy change; 1 catch in
    # 70 buggy changes reviewed = 0.0143: about 293 false send-backs per real catch.
    runs, pr_of = _cost_runs([1, 1, 0, 1, 0], [0, 0, 1, 0, 0])
    row = gap._arm_row("live mode", runs, 18, (601 - 14) / 14, pr_of)
    assert row.endswith("| 0.6 (0–1) of 6 | 293.5 |")


def test_false_alarms_with_no_catch_at_all_are_said_in_words():
    runs, pr_of = _cost_runs([1, 2], [0, 0])
    row = gap._arm_row("noisy", runs, 18, (601 - 14) / 14, pr_of)
    assert row.endswith("| 1.5 (1–2) of 6 | no real catch |")


def test_a_hunt_replay_that_graded_no_visible_bug_is_not_said_to_have_caught_none(
    tmp_path, monkeypatch
):
    cases, grades, live = _eighteen(tmp_path, monkeypatch)
    for k in (1, 2):
        _grade(tmp_path / "results" / f"lv-r{k}", grades)
    _grade(tmp_path / "results" / "hu-r1", {55: grades[55]})  # its one bug: not visible
    out = gap.report([("hunt", ["hu-r1"]), ("live mode", LV)], cases, live, MIX)
    line5 = next(ln for ln in out.splitlines() if ln.startswith("5. "))
    assert "the replay 0;" not in line5
    assert "not tested yet: the bug-hunting replay has graded none of the 6 bugs" in line5
    # Once it has graded them, the sentence gives the count against what it graded.
    _grade(tmp_path / "results" / "hu-r1", grades)
    out = gap.report([("hunt", ["hu-r1"]), ("live mode", LV)], cases, live, MIX)
    line5 = next(ln for ln in out.splitlines() if ln.startswith("5. "))
    assert " of 6; on the 4 not visible" in line5
