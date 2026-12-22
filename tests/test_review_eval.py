"""The reviewer eval (HIR-834): its case list, its prompts and its table. No model is called."""

import json
from pathlib import Path

import pytest

from scripts.review_eval import run as ev

ROOT = Path(__file__).resolve().parent.parent
REVIEWER = ROOT / ".claude" / "agents" / "reviewer.md"
BUG_HUNTER = ROOT / ".claude" / "agents" / "bug-hunter.md"


ORIGINAL_BUG_PRS = {55, 131, 167, 244, 275, 310, 336, 341, 385, 404, 460, 483, 535, 600}
ORIGINAL_CONTROLS = {609, 613, 630, 633, 670, 672}


def original_set():
    """The 15 Dec set as it was, whatever the curator added since (HIR-1216): its 14 bug
    changes with only their 18 bugs, and its 6 controls as controls."""
    base = set(json.loads(ev.BASELINE.read_text())["grades"])
    out = []
    for c in ev.load_cases(sorted(ORIGINAL_BUG_PRS | ORIGINAL_CONTROLS)):
        if c["pr"] in ORIGINAL_CONTROLS:
            out.append({**c, "kind": "control", "bugs": []})
        else:
            out.append({**c, "bugs": [b for b in c["bugs"] if b["ticket"] in base]})
    return out


def test_the_case_list_keeps_the_original_18_bugs_in_14_pull_requests():
    """The 15 Dec set: 18 bugs in 14 pull requests, and 6 controls. The bug curator adds
    the bugs of new case files (HIR-1216), so the set only grows; a control may become a
    bug case when it turns out to have shipped one."""
    cases = ev.load_cases()
    controls = [c for c in cases if c["kind"] == "control"]
    original = [c for c in cases if c["pr"] in ORIGINAL_BUG_PRS]
    assert {c["pr"] for c in original} == ORIGINAL_BUG_PRS
    assert all(c["kind"] == "bug" for c in original)
    base = set(json.loads(ev.BASELINE.read_text())["grades"])
    assert len(base) == 18
    assert base <= {b["ticket"] for c in original for b in c["bugs"]}
    assert len(controls) <= 6
    assert all(not c["bugs"] for c in controls)


def test_every_case_names_full_commits_and_every_bug_has_an_answer_key():
    for c in ev.load_cases():
        for k in ("head_sha", "base_sha", "merge_sha"):
            assert len(c[k]) == 40 and int(c[k], 16) >= 0, (c["pr"], k)
        for b in c["bugs"]:
            assert b["ticket"].startswith("HIR-") and len(b["answer_key"]) > 40


def test_the_december_bugs_are_seven_in_six_pull_requests():
    dec = [(c["pr"], b["ticket"]) for c in ev.load_cases() for b in c["bugs"] if b["december"]]
    assert len(dec) == 7
    assert {pr for pr, _ in dec} == {385, 404, 483, 460, 535, 600}


def test_the_baseline_grades_every_bug_of_the_15_dec_set_and_no_other():
    """Bugs added later (HIR-1216) have no 15 Dec grade; the table shows them as "?"."""
    base = json.loads(ev.BASELINE.read_text())["grades"]
    all_bugs = {b["ticket"] for c in ev.load_cases() for b in c["bugs"]}
    assert set(base) <= all_bugs
    assert len(base) == 18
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


def test_braces_inside_a_grade_reason_do_not_break_the_reading():
    # HIR-1106: a "why" quoting a style rule raised ValueError and ended the whole run.
    reply = '{"grade": "caught", "stops_merge": true, "why": "the rule .a{color:#fff} wins"}'
    assert ev.parse_json_reply(reply)["why"] == "the rule .a{color:#fff} wins"
    nested = 'see {not json} then {"grade": "partial", "extra": {"k": 1}, "why": "x"}'
    assert ev.parse_json_reply(nested)["grade"] == "partial"


def test_one_unreadable_grade_fails_only_its_own_case(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    run = tmp_path / "g"
    run.mkdir()
    cases = ev.load_cases([55, 630])
    for c in cases:
        (run / f"{c['pr']}.review.md").write_text(f"review of {c['pr']}")

    def fake_claude(prompt, **kw):
        if "review of 55" in prompt:
            return {"result": "I cannot grade this", "total_cost_usd": 0.2}
        return {"result": '{"verdict": "PASS", "false_alarm": false, "why": "ok"}'}

    monkeypatch.setattr(ev, "claude", fake_claude)
    ev.grade("g", cases, jobs=1)
    assert not (run / "55.grade.json").exists()  # graded again on the next run
    assert (
        json.loads((run / "630.grade.json").read_text())["grades"]["control"]["verdict"] == "PASS"
    )
    assert "#55: grading FAILED" in capsys.readouterr().err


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
    assert f"Read(/{ev.ROOT}/**)" in seen["cmd"]  # nor read the answer keys (HIR-1106)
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


def test_a_run_id_is_refused_for_another_setup(tmp_path, monkeypatch):
    # HIR-1106: model A then model B on one run id kept A's reviews under B's name.
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    monkeypatch.setattr(ev, "claude", lambda *a, **k: pytest.fail("no model call"))
    (tmp_path / "r").mkdir()
    for c in ev.load_cases([55]):
        (tmp_path / "r" / f"{c['pr']}.review.md").write_text("done")
    ev.review("r", tmp_path, ev.load_cases([55]), None, "model-a", 1)
    ev.review("r", tmp_path, ev.load_cases([55]), None, "model-a", 1)  # same setup: fine
    with pytest.raises(SystemExit, match="model"):
        ev.review("r", tmp_path, ev.load_cases([55]), None, "model-b", 1)
    assert json.loads((tmp_path / "r" / "run.json").read_text())["model"] == "model-a"


def test_a_hand_made_run_record_is_not_reused_for_a_paid_run(tmp_path):
    (tmp_path / "run.json").write_text(
        json.dumps({"reviewer": "working tree", "model": "x (chat)"})
    )
    setup = {"agent": "reviewer", "reviewer": "working tree", "model": "x", "grader": "g"}
    with pytest.raises(SystemExit):
        ev.check_same_run(tmp_path, setup)


def test_the_whole_set_compares_with_the_whole_first_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    (tmp_path / "r3").mkdir()
    out = ev.table("r3", original_set())
    assert "| Bugs caught | 13 of 18 (1 partial, 4 missed) | 0 of 18 (0 partial, 0 missed) |" in out
    assert "| Would have stopped the merge | 11 | 0 |" in out
    assert "| December bugs caught | 6 of 7 | 0 of 7 |" in out
    assert "| Caught among bugs the instructions don't describe | 7 of 10 | 0 of 10 |" in out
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


# --- blind to the answers (HIR-1106) ----------------------------------------------------


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_every_bug_the_instructions_describe_is_marked_and_quoted_exactly():
    hunter = _flat(ev.reviewer_instructions(None, "bug-hunter"))
    taught = {
        b["ticket"]: b["taught_by"] for c in ev.load_cases() for b in c["bugs"] if "taught_by" in b
    }
    assert set(taught) == {
        "HIR-233",
        "HIR-238",
        "HIR-484",
        "HIR-485",
        "HIR-615",
        "HIR-659",
        "HIR-786",
        "HIR-814",
    }
    for ticket, phrase in taught.items():  # a phrase that leaves the instructions unmarks it
        assert phrase in hunter, (ticket, phrase)


def test_the_table_counts_untaught_catches_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path)
    cases = ev.load_cases([131])
    _write_grades(
        tmp_path / "t",
        {
            131: {
                "HIR-233": {"grade": "caught", "stops_merge": True},  # taught
                "HIR-236": {"grade": "caught", "stops_merge": True},
                "HIR-238": {"grade": "missed", "stops_merge": False},  # taught
            }
        },
    )
    s = ev.summarize(tmp_path / "t", cases)
    assert (s["caught"], s["untaught"], s["untaught_caught"]) == (2, 1, 1)


@pytest.mark.parametrize("agent", ["reviewer", "bug-hunter"])
def test_the_replayed_instructions_claim_no_replay_count(agent):
    # The claims "found 13 of 18" and "stopped 13 of 14" came from a different setup, and a
    # count of shipped bugs tells a replayed session that a bug is there.
    for c in ev.load_cases([460, 131]):
        prompt = ev.review_prompt(c, "body", ev.reviewer_instructions(None, agent), agent)
        for b in c["bugs"]:
            assert b["ticket"] not in prompt and b["answer_key"][:40] not in prompt
        for claim in ("13 of", "stopped 13", "18 bugs", "14 changes", "14 past"):
            assert claim not in prompt, claim


def test_the_review_comment_has_one_first_line():
    text = _flat(REVIEWER.read_text())
    assert "opens with a line `Defects:`" not in text
    assert "the line right after it is `Defects:`" in text
    assert "starts with the line `**Review: sent back**`" in text


def _git(cwd, *args):
    return ev.subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def fake_repo(tmp_path, monkeypatch):
    """A repository with main, a pull request's head, and a later commit holding the answer."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("v1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "app.py").write_text("v2 with the bug\n")
    _git(repo, "commit", "-qam", "the pull request")
    head = _git(repo, "rev-parse", "HEAD")
    (repo / "cases.json").write_text("ANSWER KEY\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "HIR-999 fix and answer key")
    later = _git(repo, "rev-parse", "HEAD")
    monkeypatch.setattr(ev, "ROOT", repo)
    work = tmp_path / "work"
    work.mkdir()
    case = {"pr": 7, "head_sha": head, "base_sha": base}
    (work / "pr-7.body.md").write_text("body")  # no gh call
    return work, case, later


def test_a_prepared_checkout_holds_nothing_after_the_change(fake_repo):
    work, case, later = fake_repo
    ev.prepare(work, [case])
    tree = work / "pr-7"
    assert (tree / ".git").is_dir()  # a repository of its own, not a worktree of this one
    assert _git(tree, "rev-parse", "HEAD") == case["head_sha"]
    assert _git(tree, "cat-file", "-t", case["base_sha"]) == "commit"
    everything = _git(tree, "log", "--all", "--format=%H %s")
    assert later not in everything and "HIR-999" not in everything
    with pytest.raises(ev.subprocess.CalledProcessError):
        _git(tree, "cat-file", "-e", later)
    assert _git(tree, "remote") == ""
    # the file a fetch leaves names this repository's path
    assert not (tree / ".git" / "FETCH_HEAD").exists()


def test_preparing_again_resets_a_changed_checkout(fake_repo):
    work, case, _ = fake_repo
    ev.prepare(work, [case])
    tree = work / "pr-7"
    (tree / "app.py").write_text("edited by a session\n")
    (tree / "scratch.txt").write_text("left behind\n")
    ev.prepare(work, [case])
    assert (tree / "app.py").read_text() == "v2 with the bug\n"
    assert not (tree / "scratch.txt").exists()
    assert _git(tree, "status", "--porcelain") == ""


def test_the_work_folder_must_be_outside_the_repository(fake_repo):
    work, case, _ = fake_repo
    with pytest.raises(SystemExit, match="outside"):
        ev.prepare(ev.ROOT / "inside", [case])


def test_a_half_made_checkout_is_rebuilt(fake_repo):
    # Sent back on PR 849: a prepare stopped after `git init` left a folder that every
    # later prepare failed on ("reference is not a tree").
    work, case, _ = fake_repo
    _git(work, "init", "-q", str(work / "pr-7"))
    ev.prepare(work, [case])
    assert _git(work / "pr-7", "rev-parse", "HEAD") == case["head_sha"]
    assert not (work / "pr-7.partial").exists()


def test_a_case_whose_commits_changed_is_rebuilt_without_the_old_ones(fake_repo):
    work, case, later = fake_repo
    ev.prepare(work, [{**case, "head_sha": later}])  # an earlier case pointed further on
    ev.prepare(work, [case])
    tree = work / "pr-7"
    assert _git(tree, "rev-parse", "HEAD") == case["head_sha"]
    with pytest.raises(ev.subprocess.CalledProcessError):
        _git(tree, "cat-file", "-e", later)


def test_a_failed_case_is_named_and_the_others_still_prepared(fake_repo, capsys):
    work, case, _ = fake_repo
    broken = {**case, "pr": 8, "head_sha": "0" * 40}
    (work / "pr-8.body.md").write_text("body")
    with pytest.raises(SystemExit, match="#8"):
        ev.prepare(work, [broken, case])
    assert _git(work / "pr-7", "rev-parse", "HEAD") == case["head_sha"]
    assert "#8: FAILED git fetch" in capsys.readouterr().err


# --- the bug memory in a replay (HIR-1041) -----------------------------------------------


def _memory_files(case):
    """Stand-in for the case's changed files: its own bugs' files from their case files, so
    each case surely matches its own bugs before they are hidden."""
    files = []
    for b in case["bugs"]:
        meta, _ = ev.case_file(b["ticket"])
        files += [f.strip() for f in meta.get("files", "").strip("[]").split(",") if f.strip()]
    return files or ["web/src/JobList.jsx"]


@pytest.mark.parametrize("case", ev.load_cases(), ids=lambda c: str(c["pr"]))
def test_a_replay_with_the_bug_memory_never_sees_its_own_bug(case, monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "case_files", lambda work, c: _memory_files(c))
    memory = ev.memory_for(tmp_path, case)
    # The memory only: a title can name its own ticket (#600 does), as it did live.
    for b in case["bugs"]:
        assert b["ticket"] not in memory and b["ticket"].lower() not in memory
        assert b["answer_key"][:40] not in memory


def test_a_replay_with_matching_memory_is_handed_it(monkeypatch, tmp_path):
    case = ev.load_cases([672])[0]  # a clean change to the response cache
    monkeypatch.setattr(ev, "case_files", lambda work, c: ["app/response_cache.py"])
    prompt = ev.review_prompt(
        case, "body", "HUNT", "bug-hunter", memory=ev.memory_for(tmp_path, case)
    )
    assert "<bug_memory>" in prompt and "HIR-814" in prompt and "Do not run the script" in prompt


def test_a_replay_that_matches_nothing_is_told_so_and_is_otherwise_unchanged(monkeypatch, tmp_path):
    case = ev.load_cases([613])[0]
    monkeypatch.setattr(ev, "case_files", lambda work, c: ["README.md"])
    before = ev.review_prompt(case, "body", "HUNT", "bug-hunter")
    after = ev.review_prompt(
        case, "body", "HUNT", "bug-hunter", memory=ev.memory_for(tmp_path, case)
    )
    assert after == before + ev.MEMORY_NONE
    assert "<bug_memory>" not in after


def test_a_run_from_before_the_bug_memory_is_one_without_it(tmp_path):
    (tmp_path / "run.json").write_text(
        json.dumps({"agent": "bug-hunter", "reviewer": "working tree", "model": "x", "grader": "g"})
    )
    same = {"agent": "bug-hunter", "reviewer": "working tree", "model": "x", "grader": "g"}
    ev.check_same_run(tmp_path, dict(same, memory=False))
    with pytest.raises(SystemExit, match="memory"):
        ev.check_same_run(tmp_path, dict(same, memory=True))


# --- recorded effort in live-mode replays (HIR-1222) -----------------------------------


def test_claude_passes_effort_flag_only_when_set(monkeypatch):
    calls = []

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "ok", "total_cost_usd": 0.1}), ""

    def fake_run(cmd, **kw):
        calls.append((cmd, kw["env"]))
        return Done()

    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    monkeypatch.setattr(ev.subprocess, "run", fake_run)

    ev.claude("p", model="m", cwd=Path("/tmp"), tools=True, effort="high")
    ev.claude("p", model="m", cwd=Path("/tmp"), tools=True, effort=None)
    ev.claude("p", model="m", cwd=Path("/tmp"), tools=True, effort="")
    ev.claude("p", model="m", cwd=Path("/tmp"), tools=True, effort="   ")

    cmd_with, env_with = calls[0]
    idx = cmd_with.index("--effort")
    assert cmd_with[idx + 1] == "high"
    assert "CLAUDE_CODE_EFFORT_LEVEL" not in env_with

    for cmd_without, env_without in calls[1:]:
        assert "--effort" not in cmd_without
        assert env_without["CLAUDE_CODE_EFFORT_LEVEL"] == "low"
    # No-effort calls are identical to the default call.
    assert calls[1][0] == calls[2][0] == calls[3][0]


def test_live_replay_uses_recorded_effort_and_writes_it_in_prompt_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "_git_has", lambda obj: True)
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "INSTR")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-today")
    monkeypatch.setattr(
        ev,
        "live_cases",
        lambda: {
            460: {"model": "claude-live-1", "round": 1, "effort": "xhigh"},
            670: {"model": "claude-live-2", "round": 1, "effort": None},
        },
    )

    cmds = {}

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "PASS", "total_cost_usd": 0.1}), ""

    def fake_run(cmd, **kw):
        if cmd[0] == "claude":
            cmds[kw["cwd"].name] = cmd
        return Done()

    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    work = tmp_path / "work"
    work.mkdir()
    cases = ev.load_cases([460, 670])
    for c in cases:
        (work / f"pr-{c['pr']}.body.md").write_text(f"body of {c['pr']}")

    ev.review("lv-effort", work, cases, None, None, 1, mode="live")
    assert "--effort" in cmds["pr-460"]
    assert cmds["pr-460"][cmds["pr-460"].index("--effort") + 1] == "xhigh"
    assert "--effort" not in cmds["pr-670"]

    files = ev.write_prompts("lv-effort-prompts", work, cases, None, "reviewer", mode="live")
    by_name = {f.name: f.read_text() for f in files}
    assert by_name["460.prompt.md"].startswith(
        f"Working directory: {work / 'pr-460'}\nModel: claude-live-1\nEffort: xhigh\n\n"
    )
    assert by_name["670.prompt.md"].startswith(
        f"Working directory: {work / 'pr-670'}\nModel: claude-live-2\n\n"
    )
    assert "Effort:" not in by_name["670.prompt.md"]


@pytest.mark.parametrize("raw_effort", [None, "", "  "])
def test_live_replay_without_recorded_effort_is_unchanged(tmp_path, monkeypatch, raw_effort):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "_git_has", lambda obj: True)
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "INSTR")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-today")
    entry = {"model": "claude-live-1", "round": 1}
    if raw_effort is not None:
        entry["effort"] = raw_effort
    monkeypatch.setattr(ev, "live_cases", lambda: {460: entry})

    seen_cmds = []

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "PASS", "total_cost_usd": 0.1}), ""

    def fake_run(cmd, **kw):
        if cmd[0] == "claude":
            seen_cmds.append(cmd)
        return Done()

    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    work = tmp_path / "work"
    work.mkdir()
    case = ev.load_cases([460])[0]
    (work / "pr-460.body.md").write_text("body")

    ev.review("lv-none", work, [case], None, None, 1, mode="live")
    assert len(seen_cmds) == 1
    assert "--effort" not in seen_cmds[0]

    prompt_file = ev.write_prompts("lv-none-p", work, [case], None, "reviewer", mode="live")[0]
    text = prompt_file.read_text()
    assert text.startswith(f"Working directory: {work / 'pr-460'}\nModel: claude-live-1\n\n")
    assert "Effort:" not in text


def test_hunt_mode_and_bug_hunter_ignore_live_effort(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "INSTR")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-today")
    monkeypatch.setattr(
        ev,
        "live_cases",
        lambda: {460: {"model": "claude-live-1", "round": 1, "effort": "high"}},
    )

    seen_efforts = []

    def fake_claude(prompt, **kw):
        seen_efforts.append(kw.get("effort"))
        return {"result": "PASS", "total_cost_usd": 0.1}

    monkeypatch.setattr(ev, "claude", fake_claude)
    work = tmp_path / "work"
    work.mkdir()
    case = ev.load_cases([460])[0]
    (work / "pr-460.body.md").write_text("body")

    # Hunt mode ignores live.json completely.
    ev.review("hunt-run", work, [case], None, None, 1, agent="reviewer", mode="hunt")
    hunt_prompt = ev.write_prompts("hunt-p", work, [case], None, "reviewer", mode="hunt")[0]
    assert "Effort:" not in hunt_prompt.read_text()

    # Bug hunter in live mode does not inherit the reviewer's recorded effort.
    ev.review("bh-live", work, [case], None, None, 1, agent="bug-hunter", mode="live")
    bh_prompt = ev.write_prompts("bh-p", work, [case], None, "bug-hunter", mode="live")[0]
    assert "Effort:" not in bh_prompt.read_text()

    assert seen_efforts == [None, None]
    assert ev.replay_effort({"effort": "high"}, "reviewer") == "high"
    assert ev.replay_effort({"effort": "high"}, "bug-hunter") is None


@pytest.mark.parametrize("bad_effort", [3, True, {"level": "high"}, ["high"]])
def test_non_string_effort_is_ignored_by_replay_effort_and_claude(monkeypatch, bad_effort):
    assert ev.replay_effort({"effort": bad_effort}, "reviewer") is None

    seen = []

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "ok", "total_cost_usd": 0.1}), ""

    def fake_run(cmd, **kw):
        seen.append((cmd, kw["env"]))
        return Done()

    monkeypatch.setenv("CLAUDE_CODE_EFFORT_LEVEL", "low")
    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    ev.claude("p", model="m", cwd=Path("/tmp"), tools=True, effort=bad_effort)
    assert len(seen) == 1
    assert "--effort" not in seen[0][0]
    assert seen[0][1]["CLAUDE_CODE_EFFORT_LEVEL"] == "low"


# --- blind isolation, clean reset, run fingerprinting, and gh errors (HIR-1203) ---------


def test_grading_prompts_live_outside_the_work_folder_and_are_denied_to_reviews(
    tmp_path, monkeypatch
):
    # 849-1: grading prompts (which contain "Known bug ...") must not sit beside pr-<N>
    # checkouts under `work`, and deny rules must cover both ROOT and the grading folder.
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    work = tmp_path / "work"
    work.mkdir()
    run_dir = tmp_path / "results" / "h1"
    run_dir.mkdir(parents=True)
    (run_dir / "460.review.md").write_text("PASS\nnothing found")

    cases = ev.load_cases([460])
    graded = ev.write_grade_prompts("h1", work, cases)
    assert len(graded) == 1
    grade_file = graded[0]
    assert "Known bug (HIR-786)" in grade_file.read_text()
    assert work.resolve() not in grade_file.resolve().parents
    assert grade_file.resolve().parent == ev.grade_prompts_dir(work) / "h1"
    assert not list(work.rglob("*.grade-prompt.md"))

    seen_cmd = []

    class Done:
        returncode, stdout, stderr = 0, json.dumps({"result": "ok", "total_cost_usd": 0.1}), ""

    def fake_run(cmd, **kw):
        seen_cmd.append(cmd)
        return Done()

    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    ev.claude("p", model="m", cwd=work, tools=True, work=work)
    assert f"Read(/{ev.ROOT}/**)" in seen_cmd[0]
    assert f"Read(/{ev.grade_prompts_dir(work)}/**)" in seen_cmd[0]
    assert f"Read(/{ev.grade_prompts_dir(ev.DEFAULT_WORK)}/**)" in ev.DISALLOWED


@pytest.mark.parametrize("mode", ["hunt", "live"])
@pytest.mark.parametrize("agent", ["reviewer", "bug-hunter"])
def test_hand_run_prompts_forbid_reading_the_repo_and_grading_folder(
    tmp_path, monkeypatch, mode, agent
):
    # 849-2: hand-run prompts written by write_prompts must carry the same isolation limits.
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "_git_has", lambda obj: False)
    monkeypatch.setattr(ev, "reviewer_instructions", lambda spec, agent="reviewer": "INSTR")
    monkeypatch.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-m")
    monkeypatch.setattr(ev, "live_cases", lambda: {460: {"model": "claude-m", "round": 1}})
    work = tmp_path / "work"
    work.mkdir()
    case = ev.load_cases([460])[0]
    (work / "pr-460.body.md").write_text("body of 460")

    files = ev.write_prompts(f"p-{mode}-{agent}", work, [case], None, agent, mode=mode)
    text = files[0].read_text()
    assert str(ev.ROOT) in text
    assert str(ev.grade_prompts_dir(work)) in text
    for forbidden in ("curl", "WebFetch", "WebSearch"):
        assert forbidden in text


def test_preparing_again_removes_worktrees_nested_repos_stashes_and_branches(fake_repo):
    # 849-3: re-preparing an existing checkout must wipe nested worktrees, nested git repos,
    # stashes, and leftover local branches.
    work, case, _ = fake_repo
    ev.prepare(work, [case])
    tree = work / "pr-7"

    # Leftover local branch
    _git(tree, "branch", "left")

    # Leftover linked worktree inside the checkout with notes
    _git(tree, "worktree", "add", "-q", str(tree / "scratch-wt"), "left")
    (tree / "scratch-wt" / "NOTES.md").write_text("leftover notes\n")

    # Leftover nested git repository
    nested = tree / "nested"
    nested.mkdir()
    _git(nested, "init", "-q", "-b", "main")
    (nested / "n.md").write_text("nested repo note\n")
    _git(nested, "add", ".")
    _git(nested, "commit", "-qm", "nested")

    # Leftover stash
    (tree / "app.py").write_text("stashed edit\n")
    _git(tree, "stash", "push", "-q", "-m", "leftover")

    ev.prepare(work, [case])

    assert not (tree / "scratch-wt").exists()
    assert not (tree / "nested").exists()
    wt_lines = [
        ln
        for ln in _git(tree, "worktree", "list", "--porcelain").splitlines()
        if ln.startswith("worktree ")
    ]
    assert len(wt_lines) == 1
    assert _git(tree, "stash", "list") == ""
    assert _git(tree, "for-each-ref", "--format=%(refname)", "refs/heads") == ""
    assert _git(tree, "status", "--porcelain") == ""
    assert (tree / "app.py").read_text() == "v2 with the bug\n"


def test_editing_instructions_or_model_mid_run_is_refused(tmp_path, monkeypatch):
    # 849-4: run.json records instruction hash and resolved model; editing the agent file
    # mid-run must refuse to continue under the same run id (both review and write_prompts).
    monkeypatch.setattr(ev, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(ev, "claude", lambda *a, **k: {"result": "PASS", "total_cost_usd": 0.1})
    work = tmp_path / "work"
    work.mkdir()
    cases = ev.load_cases([460, 483])
    for c in cases:
        (work / f"pr-{c['pr']}.body.md").write_text(f"body {c['pr']}")

    agent_file = tmp_path / "reviewer.md"
    agent_file.write_text("---\nname: reviewer\nmodel: claude-a\n---\n\nInstructions v1.\n")

    # Paid run: initial case succeeds, continuing with same file succeeds.
    ev.review("r1", work, [cases[0]], str(agent_file), None, 1)
    rec = json.loads((tmp_path / "results" / "r1" / "run.json").read_text())
    assert rec["model"] == "claude-a"
    assert len(rec["instructions_sha256"]) == 64
    ev.review("r1", work, cases, str(agent_file), None, 1)

    # Editing instructions text mid-run is refused.
    agent_file.write_text("---\nname: reviewer\nmodel: claude-a\n---\n\nInstructions v2.\n")
    with pytest.raises(SystemExit, match="instructions_sha256"):
        ev.review("r1", work, cases, str(agent_file), None, 1)

    # Editing only the model in front matter mid-run is also refused.
    agent_file.write_text("---\nname: reviewer\nmodel: claude-b\n---\n\nInstructions v1.\n")
    with pytest.raises(SystemExit, match="model"):
        ev.review("r1", work, cases, str(agent_file), None, 1)

    # Hand-run prompts: same protection via write_prompts.
    agent_file.write_text("---\nname: reviewer\nmodel: claude-a\n---\n\nInstructions v1.\n")
    ev.write_prompts("p1", work, [cases[0]], str(agent_file), "reviewer")
    ev.write_prompts("p1", work, cases, str(agent_file), "reviewer")  # unchanged: allowed
    agent_file.write_text("---\nname: reviewer\nmodel: claude-a\n---\n\nInstructions v2.\n")
    with pytest.raises(SystemExit, match="instructions_sha256"):
        ev.write_prompts("p1", work, cases, str(agent_file), "reviewer")


def test_a_failed_gh_body_fetch_names_the_case_and_prepares_the_rest(
    fake_repo, monkeypatch, capsys
):
    # 849-6: a failed `gh` call for one case must name that case and still prepare the rest.
    work, case7, _ = fake_repo
    (work / "pr-7.body.md").unlink()  # force gh fetch for #7
    case8 = {**case7, "pr": 8}

    real_run = ev.subprocess.run

    class FakeDone:
        def __init__(self, returncode, stdout="", stderr=""):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd, *args, **kwargs):
        if cmd and cmd[0] == "gh":
            if "pulls/7" in " ".join(cmd):
                return FakeDone(1, stderr="HTTP 502 Bad Gateway")
            return FakeDone(0, stdout="body of 8")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ev.subprocess, "run", fake_run)
    with pytest.raises(SystemExit, match="#7"):
        ev.prepare(work, [case7, case8])

    assert not (work / "pr-7.body.md").exists()
    assert (work / "pr-8.body.md").read_text() == "body of 8"
    assert _git(work / "pr-8", "rev-parse", "HEAD") == case8["head_sha"]
    err = capsys.readouterr().err
    assert "#7: FAILED gh api" in err and "HTTP 502" in err
