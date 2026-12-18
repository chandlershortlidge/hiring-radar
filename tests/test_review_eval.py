"""The reviewer eval (HIR-834): its case list, its prompts and its table. No model is called."""

import json
from pathlib import Path

import pytest

from scripts.review_eval import run as ev

ROOT = Path(__file__).resolve().parent.parent
REVIEWER = ROOT / ".claude" / "agents" / "reviewer.md"
BUG_HUNTER = ROOT / ".claude" / "agents" / "bug-hunter.md"


def test_the_case_list_holds_18_bugs_in_14_pull_requests_and_6_controls():
    cases = ev.load_cases()
    bugs = [c for c in cases if c["kind"] == "bug"]
    controls = [c for c in cases if c["kind"] == "control"]
    assert sum(len(c["bugs"]) for c in bugs) == 18
    assert len(bugs) == 14 and len(controls) == 6
    assert all(not c["bugs"] for c in controls)


def test_every_case_names_full_commits_and_every_bug_has_an_answer_key():
    for c in ev.load_cases():
        for k in ("head_sha", "base_sha", "merge_sha"):
            assert len(c[k]) == 40 and int(c[k], 16) >= 0, (c["pr"], k)
        for b in c["bugs"]:
            assert b["ticket"].startswith("HIR-") and len(b["answer_key"]) > 40


def test_the_six_december_bugs_are_the_ones_the_ticket_names():
    dec = {c["pr"] for c in ev.load_cases() for b in c["bugs"] if b["december"]}
    assert dec == {385, 404, 483, 460, 535, 600}


def test_the_baseline_grades_cover_exactly_the_cases_bugs():
    base = json.loads(ev.BASELINE.read_text())["grades"]
    assert set(base) == {b["ticket"] for c in ev.load_cases() for b in c["bugs"]}
    assert sorted(base.values()).count("caught") == 13


def test_cases_can_be_picked_by_pull_request_number():
    assert [c["pr"] for c in ev.load_cases([460, 55])] == [55, 460]


def test_the_review_prompt_is_a_blind_dry_run_with_the_instructions_given():
    case = ev.load_cases([460])[0]
    prompt = ev.review_prompt(case, "the body", "INSTRUCTIONS HERE")
    assert "INSTRUCTIONS HERE" in prompt and "the body" in prompt
    assert case["base_sha"] in prompt
    assert "Do not run `gh`" in prompt
    for b in case["bugs"]:  # blind: nothing of the answer key reaches the reviewer
        assert b["answer_key"][:40] not in prompt
        assert b["ticket"] not in prompt


def test_the_instructions_are_read_without_their_front_matter(tmp_path):
    f = tmp_path / "r.md"
    f.write_text("---\nname: reviewer\nmodel: claude-x-1\n---\n\nBody text.\n")
    assert ev.reviewer_instructions(str(f)) == "Body text."
    assert ev.reviewer_model(str(f)) == "claude-x-1"


def test_a_bug_case_gets_one_grading_per_bug_and_a_control_one():
    by_pr = {c["pr"]: c for c in ev.load_cases()}
    assert [k for k, _ in ev.grade_prompts(by_pr[131], "r")] == ["HIR-233", "HIR-236", "HIR-238"]
    assert [k for k, _ in ev.grade_prompts(by_pr[670], "r")] == ["control"]
    assert "documented rule" in ev.grade_prompts(by_pr[670], "r")[0][1]


def test_the_last_json_object_in_a_reply_is_the_grade():
    reply = 'Thinking {"x": 1} ... final:\n{"grade": "caught", "stops_merge": true, "why": "a"}'
    assert ev.parse_json_reply(reply)["grade"] == "caught"
    with pytest.raises(ValueError):
        ev.parse_json_reply("no json here")


def test_a_review_session_cannot_reach_github(monkeypatch):
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "ok", "total_cost_usd": 1.5}), ""

    def fake_run(cmd, **kw):
        seen["cmd"], seen["env"] = cmd, kw["env"]
        return Done()

    monkeypatch.setenv("GH_TOKEN", "secret")
    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    assert ev.claude("p", model="m", cwd=Path("/tmp"), tools=True)["result"] == "ok"
    assert "Bash(gh:*)" in seen["cmd"] and "--max-budget-usd" in seen["cmd"]
    assert "GH_TOKEN" not in seen["env"]


def _write_grades(run_dir, grades_by_pr):
    run_dir.mkdir(parents=True)
    for pr, grades in grades_by_pr.items():
        (run_dir / f"{pr}.grade.json").write_text(
            json.dumps({"grades": grades, "total_cost_usd": 0.1})
        )


def test_the_table_counts_catches_stops_december_and_false_alarms(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([131, 385, 670, 633])
    _write_grades(
        tmp_path / "r1",
        {
            131: {
                "HIR-233": {"grade": "caught", "stops_merge": True},
                "HIR-236": {"grade": "partial", "stops_merge": False},
                "HIR-238": {"grade": "missed", "stops_merge": False},
            },
            385: {
                "HIR-625": {"grade": "caught", "stops_merge": True},
                "HIR-628": {"grade": "caught", "stops_merge": True},
            },
            670: {"control": {"verdict": "SENT BACK", "false_alarm": True}},
            633: {"control": {"verdict": "PASS", "false_alarm": False}},
        },
    )
    s = ev.summarize(tmp_path / "r1", cases)
    assert (s["bugs"], s["caught"], s["partial"], s["missed"], s["stops"]) == (5, 3, 1, 1, 3)
    assert (s["december"], s["december_caught"]) == (2, 2)
    assert (s["controls"], s["false_alarms"], s["controls_sent_back"]) == (2, 1, 1)
    out = ev.table("r1", cases)
    assert "| Bugs caught | 5 of 5 (0 partial, 0 missed) | 3 of 5 (1 partial, 1 missed) |" in out
    assert "| Would have stopped the merge | not recorded per bug | 3 |" in out
    assert (
        "| False alarms on the clean PRs | 0 of 6 (other PRs) | 1 of 2 (1 sent back in all) |"
        in out
    )


def test_the_whole_set_compares_with_the_whole_first_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    (tmp_path / "r3").mkdir()
    out = ev.table("r3", ev.load_cases())
    assert "| Bugs caught | 13 of 18 (1 partial, 4 missed) | 0 of 18 (0 partial, 0 missed) |" in out
    assert "| Would have stopped the merge | 11 | 0 |" in out
    assert "24 bug(s) or control(s) not graded yet." in out


def test_an_ungraded_case_is_counted_as_such_not_as_a_miss(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    (tmp_path / "r2").mkdir()
    s = ev.summarize(tmp_path / "r2", ev.load_cases([55]))
    assert s["ungraded"] == 1 and s["missed"] == 0


# --- the reviewer's defect pass (HIR-834) --------------------------------------------------


def test_the_reviewer_looks_for_defects_before_the_process_checks():
    # Since HIR-1036 the defect hunt is the bug hunter's, and the reviewer reviews nothing
    # a hunt has not cleared, before any of its own checks.
    text = REVIEWER.read_text()
    hunt = text.index("The bug hunter went first")
    checks = text.index("**Check, in order.**")
    assert hunt < checks
    assert "NO HUNT" in text[hunt:checks]


def test_the_defect_pass_names_each_kind_of_case_and_sends_a_defect_back():
    section = BUG_HUNTER.read_text()
    for case in (
        "Edge inputs",
        "Data not ready yet",
        "Phone and desktop",
        "Size and speed",
        "Other callers",
        "What the change says it does",
        "When in doubt, run it",
    ):
        assert case in section, case
    assert "Defects found → SENT BACK" in section
    assert "**Review: sent back**" in section  # counted with the reviewer's rounds
    assert "Not confirmed" in section  # an unconfirmed doubt does not stop the merge


def test_a_clean_hunt_names_the_commit_the_reviewer_looks_for():
    # A clean hunt named after a merge of main was never found again: the reviewer answered
    # NO HUNT and the next hunter hunted the same change, round after round (HIR-1036).
    text = BUG_HUNTER.read_text()
    clean = text[text.index("**None found → CLEAN.**") :]
    clean = clean[: clean.index("Then the cases you checked")]
    assert "`**Bug hunt: none found** at <newest non-merge sha>`" in clean
    assert "not a merge of main into it" in clean
    assert "parents | length == 1" in clean
    assert "not a merge of main into it" in REVIEWER.read_text()


# --- the bug hunter (HIR-1036) ---------------------------------------------------------


def test_the_bug_hunter_is_replayed_from_its_own_file_and_model():
    text = ev.reviewer_instructions(None, "bug-hunter")
    assert text.startswith("You have one job: find what this pull request breaks")
    assert ev.reviewer_model(None, "bug-hunter").startswith("claude-")


def test_a_bug_hunter_prompt_names_it_and_maps_clean_to_pass():
    case = ev.load_cases([460])[0]
    prompt = ev.review_prompt(case, "the body", "HUNT", "bug-hunter")
    assert prompt.startswith("You are the bug hunter agent")
    assert "write PASS where your instructions say CLEAN" in prompt
    assert "Do not run `gh`" in prompt
    reviewer = ev.review_prompt(case, "the body", "R")
    assert reviewer.startswith("You are the reviewer agent") and "CLEAN" not in reviewer


def test_prompts_are_written_as_files_without_calling_a_model(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "claude", lambda *a, **k: pytest.fail("no model call"))
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    cases = ev.load_cases([460, 670])
    for c in cases:
        (tmp_path / f"pr-{c['pr']}.body.md").write_text(f"body of {c['pr']}")
    files = ev.write_prompts("hunt", tmp_path, cases, None, "bug-hunter")
    assert [f.name for f in files] == ["460.prompt.md", "670.prompt.md"]
    text = files[0].read_text()
    assert text.startswith(f"Working directory: {tmp_path / 'pr-460'}")
    assert "body of 460" in text and "find what this pull request breaks" in text

    run = tmp_path / "results" / "hunt"
    run.mkdir(parents=True, exist_ok=True)  # `prompts` now writes the run's record there (HIR-1040)
    (run / "460.review.md").write_text("PASS\nnothing found")
    graded = ev.write_grade_prompts("hunt", tmp_path, cases)
    assert [f.name for f in graded] == ["460.HIR-786.grade-prompt.md"]  # 670 has no review yet
    assert "nothing found" in graded[0].read_text()
