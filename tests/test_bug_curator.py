"""The bug-memory curator proposes small playbook changes and keeps only those a replay
shows help (HIR-1043)."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bug_curator as bc  # noqa: E402
import bug_memory as bm  # noqa: E402

REAL_CASES = sorted((ROOT / "bug-memory" / "cases").glob("*.md"))


def case(folder: Path, name: str, id_: str, category: str, signal: str, area="search", files=None):
    files = files or ["app/queries.py"]
    p = folder / "cases" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"---\nid: {id_}\narea: {area}\ncategory: {category}\nfiles: [{', '.join(files)}]\n---\n"
        f"# {id_}\n\n## Signal\n{signal}\n\n## Does not apply to\nNot {id_}.\n"
    )
    return p


def real_memory(dest: Path) -> Path:
    """A copy of the real bug-memory folder with its playbook emptied (HIR-1237), so the
    tests that write a rule for each real note run the same before and after real rules
    are merged."""
    shutil.copytree(ROOT / "bug-memory", dest)
    for sub in ("by-category", "by-area"):
        folder = dest / "playbook" / sub
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
    return dest


def write(change: dict) -> None:
    change["path"].parent.mkdir(parents=True, exist_ok=True)
    change["path"].write_text(change["text"])


@pytest.mark.parametrize("path", REAL_CASES, ids=lambda p: p.name)
def test_every_real_case_gives_a_rule_with_its_signal(path, tmp_path):
    real_memory(tmp_path / "m")
    change = bc.propose(tmp_path / "m" / "cases" / path.name, tmp_path / "m")
    assert change["kind"] == "new"
    rule = change["text"]
    c = bc.read_case(path)
    assert c["signal"] and c["not_for"], "a case with no signal teaches nothing"
    assert f"- {c['id']}: {c['signal']}" in rule
    assert f"cases: [{c['id']}]" in rule


def test_a_second_case_of_the_same_kind_joins_the_rule_and_moves_nothing(tmp_path):
    m = tmp_path / "m"
    first = case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "Two lists built apart.")
    write(bc.propose(first, m, today="2026-12-01"))
    before = bc.rule_path("two-paths", m).read_text().splitlines()

    second = case(
        m,
        "2026-12-09-hir-2-b.md",
        "HIR-2",
        "two-paths",
        "Two counts built apart.",
        area="mcp-tools",
        files=["app/mcp_tools.py"],
    )
    change = bc.propose(second, m)
    assert change["kind"] == "add"
    write(change)
    after = bc.rule_path("two-paths", m).read_text().splitlines()

    rule = bc.read_rule(bc.rule_path("two-paths", m))
    assert rule["cases"] == ["HIR-1", "HIR-2"]
    assert rule["areas"] == ["search", "mcp-tools"]
    assert rule["files"] == ["app/queries.py", "app/mcp_tools.py"]
    assert rule["since"] == "2026-12-01"
    assert rule["escaped"] == 1, "a bug merged after the rule was written got through despite it"
    # Only the lists and the counter changed; every other line is still there, in order,
    # and two lines were added, each under its own heading.
    changed = {"cases:", "areas:", "files:", "escaped:"}
    kept = [x for x in before if not any(x.startswith(k) for k in changed)]
    it = iter(after)
    assert all(x in it for x in kept)
    assert len(after) == len(before) + 2
    signals = after.index("## Signals")
    assert after[signals + 2] == "- HIR-2: Two counts built apart."
    assert after[-1] == "- HIR-2: Not HIR-2."


def test_a_bug_older_than_the_rule_does_not_count_as_escaped(tmp_path):
    m = tmp_path / "m"
    write(bc.propose(case(m, "2026-12-09-hir-2-b.md", "HIR-2", "two-paths", "x."), m, "2026-12-09"))
    write(bc.propose(case(m, "2026-11-01-hir-1-a.md", "HIR-1", "two-paths", "y."), m))
    assert bc.read_rule(bc.rule_path("two-paths", m))["escaped"] == 0


def test_a_rule_written_after_both_bugs_merged_counts_neither_as_escaped(tmp_path):
    """Sent back on #924: the rule is dated the day it is written, not its first bug's
    merge date, or every later case of a backlog counts as getting through despite it."""
    m = tmp_path / "m"
    write(bc.propose(case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "x."), m, "2026-12-19"))
    write(bc.propose(case(m, "2026-12-08-hir-2-b.md", "HIR-2", "two-paths", "y."), m, "2026-12-19"))
    rule = bc.read_rule(bc.rule_path("two-paths", m))
    assert rule["since"] == "2026-12-19"
    assert rule["escaped"] == 0


def test_a_bug_merged_the_day_the_rule_was_written_is_not_escaped(tmp_path):
    m = tmp_path / "m"
    write(bc.propose(case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "x."), m, "2026-12-08"))
    write(bc.propose(case(m, "2026-12-08-hir-2-b.md", "HIR-2", "two-paths", "y."), m))
    assert bc.read_rule(bc.rule_path("two-paths", m))["escaped"] == 0


def test_a_case_already_in_its_rule_changes_nothing(tmp_path):
    m = tmp_path / "m"
    p = case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "x.")
    write(bc.propose(p, m))
    change = bc.propose(p, m)
    assert change["kind"] == "none" and change["text"] is None


def test_the_hunter_is_shown_a_rule_even_when_its_case_is_hidden(tmp_path):
    """The gate replays a rule on the change its case came from, with that case hidden:
    the rule must still reach the replay by its area and files, or the gate never passes."""
    m = tmp_path / "m"
    p = case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "x.", files=["app/queries.py"])
    write(bc.propose(p, m))
    found = bm.match(["app/queries.py"], exclude={"HIR-1"}, memory=m)
    assert found["cases"] == []
    assert found["sections"] == [bc.rule_path("two-paths", m)]
    assert bm.match(["web/src/App.jsx"], exclude={"HIR-1"}, memory=m)["sections"] == []


def test_a_hidden_cases_rule_is_named_ahead_of_rules_from_other_cases_in_its_area(tmp_path):
    """Sent back on #924: three web-ui cases, each with its own rule. With one case hidden,
    its rule (which names the changed file) must still be among the two sections named,
    not cut by the rules the other two cases bring in by category."""
    m = tmp_path / "m"
    for i, f in ((1, "web/src/A.jsx"), (2, "web/src/B.jsx"), (3, "web/src/C.jsx")):
        p = case(m, f"2026-12-0{i}-hir-{i}-x.md", f"HIR-{i}", f"kind-{i}", "x.", "web-ui", [f])
        write(bc.propose(p, m))
    found = bm.match(["web/src/C.jsx"], exclude={"HIR-3"}, memory=m)
    assert {c["id"] for c in found["cases"]} == {"HIR-1", "HIR-2"}
    assert found["sections"][0] == bc.rule_path("kind-3", m)


def test_with_a_rule_for_every_real_case_each_hidden_cases_rule_still_reaches_it(tmp_path):
    """The reviewer's reproduction, on the 18 real cases: every rule reaches the replay of
    its own case, with that case hidden."""
    real_memory(tmp_path / "m")
    m = tmp_path / "m"
    paths = sorted((m / "cases").glob("*.md"))
    for p in paths:
        write(bc.propose(p, m))
    for p in paths:
        c = bc.read_case(p)
        found = bm.match(c["files"], exclude={c["id"]}, memory=m)
        assert bc.rule_path(c["category"], m) in found["sections"], c["id"]


def _replays():
    """Each bug change in the replay set, with the files its pull request changed (saved
    from `git diff base...head`, so the test does not need the full history)."""
    import json

    cases = json.loads((ROOT / "scripts" / "review_eval" / "cases.json").read_text())
    cases = cases["cases"] if isinstance(cases, dict) else cases
    changed = json.loads(
        (ROOT / "tests" / "fixtures" / "review_eval_changed_files.json").read_text()
    )
    return [(c, changed.get(str(c["pr"]))) for c in cases if c.get("bugs")]


REPLAYS = _replays()


def test_the_changed_files_fixture_covers_every_bug_change():
    """The 18 bugs in 14 changes of 15 Dec, and every bug the curator added since (HIR-1216):
    the curator writes a new change's files into the fixture with its replay entry."""
    assert [c["pr"] for c, files in REPLAYS if files is None] == []
    assert len(REPLAYS) >= 14
    assert sum(len(c["bugs"]) for c, _ in REPLAYS) >= 18


@pytest.mark.parametrize("replay", REPLAYS, ids=lambda r: f"pr{r[0]['pr']}")
def test_every_rule_under_test_is_shown_in_its_real_replay(replay, tmp_path):
    """Sent back twice on #924: in the gate replay of a real change, with that change's
    bugs hidden exactly as `run.py memory_for` hides them, and a rule written for every
    real case, the rule of each hidden bug must be among the sections shown. Uses the
    replayed pull request's changed files, not the case file's own `files`; PR 131 has
    three bugs of three kinds, more than the two-section limit."""
    c, files = replay
    real_memory(tmp_path / "m")
    m = tmp_path / "m"
    for p in sorted((m / "cases").glob("*.md")):
        write(bc.propose(p, m))
    own = {b["ticket"] for b in c["bugs"]}
    found = bm.match(files, exclude=own, memory=m)
    by_id = {bc.read_case(p)["id"]: bc.read_case(p) for p in (m / "cases").glob("*.md")}
    for ticket in own:
        assert bc.rule_path(by_id[ticket]["category"], m) in found["sections"], ticket
    assert not own & {x["id"] for x in found["cases"]}


def test_a_hidden_rule_is_kept_even_when_other_rules_share_more_files(tmp_path):
    """The reviewer's smallest reproduction: PR 55's files, only three rules written."""
    real_memory(tmp_path / "m")
    m = tmp_path / "m"
    for name in ("hir-154", "hir-393", "hir-625"):
        write(bc.propose(next((m / "cases").glob(f"*-{name}-*.md")), m))
    files = dict((str(c["pr"]), f) for c, f in REPLAYS)["55"]
    found = bm.match(files, exclude={"HIR-154"}, memory=m)
    c = bc.read_case(next((m / "cases").glob("*-hir-154-*.md")))
    assert found["sections"][0] == bc.rule_path(c["category"], m)
    assert len(found["sections"]) == bm.MAX_SECTIONS


def test_a_live_review_hides_nothing_and_keeps_the_two_section_limit(tmp_path):
    real_memory(tmp_path / "m")
    m = tmp_path / "m"
    for p in sorted((m / "cases").glob("*.md")):
        write(bc.propose(p, m))
    files = dict((str(c["pr"]), f) for c, f in REPLAYS)["131"]
    assert len(bm.match(files, memory=m)["sections"]) <= bm.MAX_SECTIONS


def run(bugs: dict, controls: dict) -> dict:
    return {"bugs": bugs, "controls": controls}


CLEAN = {630: (False, False), 613: (False, False)}
ALARM = {630: (True, True), 613: (False, False)}


def test_judge_keeps_a_rule_that_catches_its_case_without_new_false_alarms():
    with_ = [run({"HIR-1": "caught"}, CLEAN)] * 2 + [run({"HIR-1": "passed"}, CLEAN)]
    without = [run({"HIR-1": "passed"}, CLEAN)] * 3
    result = bc.judge("HIR-1", with_, without, ratio=42)
    assert result["keep"], result["reasons"]


def test_judge_rejects_a_rule_caught_in_too_few_repeats():
    with_ = [run({"HIR-1": "caught"}, CLEAN)] + [run({"HIR-1": "blocked_other"}, CLEAN)] * 2
    without = [run({"HIR-1": "passed"}, CLEAN)] * 3
    result = bc.judge("HIR-1", with_, without, ratio=42)
    assert not result["keep"]
    assert "caught in 1 of 3" in result["reasons"][0]


def test_judge_rejects_a_rule_that_raises_false_alarms():
    with_ = [run({"HIR-1": "caught"}, ALARM)] + [run({"HIR-1": "caught"}, CLEAN)] * 2
    without = [run({"HIR-1": "passed"}, CLEAN)] * 3
    result = bc.judge("HIR-1", with_, without, ratio=42)
    assert not result["keep"]
    assert "more false alarms" in result["reasons"][0]
    assert "7.0 more false send-backs" in result["reasons"][0]  # 1/6 x 42


def test_judge_rejects_a_single_lucky_run():
    result = bc.judge(
        "HIR-1", [run({"HIR-1": "caught"}, CLEAN)], [run({"HIR-1": "passed"}, CLEAN)], 42
    )
    assert not result["keep"]
    assert "too few repeats" in result["reasons"][0]


def test_judge_rejects_when_no_clean_change_was_graded():
    with_ = [run({"HIR-1": "caught"}, {})] * 3
    result = bc.judge("HIR-1", with_, [run({}, {})] * 3, ratio=42)
    assert not result["keep"]
    assert "no clean changes" in result["reasons"][0]


def test_judge_refuses_a_case_the_replay_cannot_run():
    result = bc._judge_cli("HIR-999999", "nothing-*", "nothing-*")
    assert not result["keep"]
    assert "not in the replay set" in result["reasons"][0]


def test_digest_lists_each_merged_change_with_its_counters_and_its_undo(tmp_path):
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    m = tmp_path / "bug-memory"
    write(bc.propose(case(m, "2026-12-01-hir-1-a.md", "HIR-1", "two-paths", "x."), m))
    git("add", ".")
    git("commit", "-qm", "HIR-1: new rule two-paths")
    sha = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=tmp_path, capture_output=True, text=True
    ).stdout.strip()
    out = bc.digest(7, m, tmp_path)
    assert (
        "| two-paths | HIR-1: new rule two-paths | HIR-1 | fired 0, accepted 0, escaped 0 |" in out
    )
    assert f"`git revert {sha}`" in out


def test_digest_says_so_when_nothing_merged(tmp_path):
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    (tmp_path / "bug-memory").mkdir()
    (tmp_path / "README.md").write_text("other work\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "other work"], cwd=tmp_path, check=True)
    assert "No playbook changes merged." in bc.digest(7, tmp_path / "bug-memory", tmp_path)


# --- HIR-1216: the workflow that runs the curator, and the scoreboard's digest -------------


def full_case(folder: Path, name: str, id_: str, category: str, intro='"#700"', what=None):
    """A case file with the sections the replay set's answer key is built from."""
    what = (
        what if what is not None else f"{id_} showed the wrong count on the city page for a week."
    )
    p = folder / "cases" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"---\nid: {id_}\nintroduced_in: {intro}\narea: search\ncategory: {category}\n"
        f"files: [app/queries.py]\n---\n# {id_}\n\n## What happened\n{what}\n\n"
        f"## Root cause\nTwo queries counted the same jobs apart.\n\n"
        f"## Signal\nTwo counts built apart.\n\n## Does not apply to\nOne count.\n"
    )
    return p


def replay_file(tmp_path: Path, cases: list[dict]) -> Path:
    p = tmp_path / "cases.json"
    p.write_text(json.dumps({"about": "x", "cases": cases}, indent=2) + "\n")
    return p


BUG_CASE = {"pr": 55, "kind": "bug", "bugs": [{"ticket": "HIR-1", "answer_key": "k"}]}
CONTROL = {"pr": 672, "kind": "control", "bugs": []}
FACTS = {
    "title": "t",
    "merged_at": "2026-12-20T10:00:00Z",
    "merge_sha": "a" * 40,
    "base_sha": "b" * 40,
    "head_sha": "c" * 40,
}


def test_a_new_bug_s_change_joins_the_replay_set_between_the_bugs_and_the_controls(tmp_path):
    replay = replay_file(tmp_path, [BUG_CASE, CONTROL])
    c = full_case(tmp_path / "m", "2026-12-20-hir-9-a.md", "HIR-9", "two-paths")
    asked = []
    out = bc.replay_change(c, lambda pr: asked.append(pr) or FACTS, replay)
    assert out["kind"] == "case" and asked == [700]
    cases = json.loads(out["text"])["cases"]
    assert [x["pr"] for x in cases] == [55, 700, 672]
    new = cases[1]
    assert new["kind"] == "bug" and new["head_sha"] == "c" * 40 and new["base_sha"] == "b" * 40
    (bug,) = new["bugs"]
    assert bug["ticket"] == "HIR-9" and bug["december"] is False
    assert "wrong count" in bug["answer_key"] and "counted the same jobs apart" in bug["answer_key"]
    assert out["text"].startswith('{\n  "about"')  # the file's own layout, so the diff is small


def test_a_bug_in_a_change_already_replayed_joins_that_change(tmp_path):
    replay = replay_file(tmp_path, [BUG_CASE, CONTROL])
    c = full_case(tmp_path / "m", "2026-12-20-hir-9-a.md", "HIR-9", "x", intro='"#672"')
    out = bc.replay_change(c, lambda pr: pytest.fail("no GitHub call needed"), replay)
    entry = next(x for x in json.loads(out["text"])["cases"] if x["pr"] == 672)
    assert entry["kind"] == "bug" and [b["ticket"] for b in entry["bugs"]] == ["HIR-9"]
    assert "was a clean control" in out["summary"]


def test_a_bug_already_in_the_replay_set_changes_nothing(tmp_path):
    replay = replay_file(tmp_path, [BUG_CASE])
    c = full_case(tmp_path / "m", "2026-12-20-hir-1-a.md", "HIR-1", "x")
    assert bc.replay_change(c, lambda pr: FACTS, replay) == {
        "kind": "present",
        "summary": "HIR-1 is in the replay set",
        "text": None,
    }


@pytest.mark.parametrize(
    "intro, what, facts, says",
    [
        ('"not found: the fix only added lines"', None, FACTS, "names no change"),
        ('"#700"', None, None, "never merged"),
        ('"#700"', "", FACTS, "too short"),
    ],
)
def test_a_bug_the_replay_set_cannot_take_is_left_out_with_the_reason(
    tmp_path, intro, what, facts, says
):
    replay = replay_file(tmp_path, [BUG_CASE])
    c = full_case(tmp_path / "m", "2026-12-20-hir-9-a.md", "HIR-9", "x", intro=intro, what=what)
    if what == "":
        c.write_text(c.read_text().replace("Two queries counted the same jobs apart.", "Bad."))
    out = bc.replay_change(c, lambda pr: facts, replay)
    assert out["kind"] == "cannot" and out["text"] is None and says in out["summary"]


def test_every_real_case_could_be_replayed_from_its_case_file(tmp_path):
    """The 18 real cases all name the change that introduced them and say enough to grade."""
    for path in REAL_CASES:
        c = bc.read_case(path)
        assert bc.introduced_pr(c), path.name
        assert len(bc.answer_key(c)) > 40, path.name


def test_the_plan_opens_one_pull_request_per_new_case_and_never_a_second(tmp_path):
    m = tmp_path / "m"
    a = full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "two-paths")
    b = full_case(m, "2026-12-20-hir-10-b.md", "HIR-10", "other")
    c = full_case(m, "2026-12-20-hir-11-c.md", "HIR-11", "third")
    prs = [
        {"number": 5, "branch": "bug-memory/curate-hir-10", "state": "closed", "title": "x"},
        {"number": 6, "branch": "bug-memory/curate-hir-11", "state": "open", "title": "x"},
    ]
    rows = bc.plan([a, b, c], prs, m, min_pattern_count=1)
    assert [(r["branch"], r["open"]) for r in rows] == [
        ("bug-memory/curate-hir-9", True),
        ("bug-memory/curate-hir-10", False),
        ("bug-memory/curate-hir-11", False),
    ]
    assert rows[1]["why"] == "has pull request #5 (closed)"


def test_the_plan_skips_a_case_already_in_its_rule(tmp_path):
    m = tmp_path / "m"
    a = full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "two-paths")
    write(bc.propose(a, m))
    (row,) = bc.plan([a], [], m, min_pattern_count=1)
    assert not row["open"] and row["why"] == "already in the rule two-paths"


def test_two_cases_of_one_kind_open_one_at_a_time_so_they_never_collide(tmp_path):
    m = tmp_path / "m"
    a = full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "two-paths")
    b = full_case(m, "2026-12-21-hir-10-b.md", "HIR-10", "two-paths")
    assert [r["open"] for r in bc.plan([a, b], [], m)] == [True, False]
    open_pr = {
        "number": 7,
        "branch": "bug-memory/curate-hir-9",
        "state": "open",
        "title": bc.title_for(bc.read_case(a), "new"),
    }
    rows = bc.plan([a, b], [open_pr], m)
    assert [r["open"] for r in rows] == [False, False]
    assert "waits for #7, which changes the same rule (two-paths)" == rows[1]["why"]
    # once #7 merged, its rule is on main and the second case joins it
    write(bc.propose(a, m))
    merged = {**open_pr, "state": "closed"}
    assert [r["open"] for r in bc.plan([a, b], [merged], m)] == [False, True]


def git_repo(tmp_path: Path):
    def git(*args, env=None):
        import os

        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **(env or {})},
        ).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    return git


def test_only_case_files_added_since_the_curator_went_live_are_picked(tmp_path, monkeypatch):
    git = git_repo(tmp_path)
    monkeypatch.setattr(bc, "CASES", tmp_path / "bug-memory" / "cases")
    monkeypatch.setattr(bc, "ROOT", tmp_path)
    old = full_case(tmp_path / "bug-memory", "2026-11-03-hir-1-a.md", "HIR-1", "x")
    git("add", ".")
    git("commit", "-qm", "old", env={"GIT_COMMITTER_DATE": "2026-12-17T10:00:00"})
    new = full_case(tmp_path / "bug-memory", "2026-12-20-hir-9-a.md", "HIR-9", "y")
    git("add", ".")
    git("commit", "-qm", "new", env={"GIT_COMMITTER_DATE": "2026-12-20T10:00:00"})
    gone = full_case(tmp_path / "bug-memory", "2026-12-20-hir-10-a.md", "HIR-10", "y")
    git("add", ".")
    git("commit", "-qm", "gone", env={"GIT_COMMITTER_DATE": "2026-12-20T11:00:00"})
    git("rm", "-q", str(gone))
    git("commit", "-qm", "rm", env={"GIT_COMMITTER_DATE": "2026-12-20T12:00:00"})
    assert bc.added_cases(tmp_path, "2026-12-19") == [new]
    assert old.exists()


def test_the_digest_dates_a_change_by_its_merge_and_undoes_the_merge(tmp_path):
    """A curator pull request waits days for its replay: its commit is old when it merges."""
    git = git_repo(tmp_path)
    (tmp_path / "README.md").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "start", env={"GIT_COMMITTER_DATE": "2026-01-01T10:00:00"})
    git("switch", "-q", "-c", "bug-memory/curate-hir-1")
    m = tmp_path / "bug-memory"
    write(bc.propose(case(m, "2026-01-01-hir-1-a.md", "HIR-1", "two-paths", "x."), m))
    git("add", ".")
    git("commit", "-qm", "HIR-1: rule", env={"GIT_COMMITTER_DATE": "2026-01-02T10:00:00"})
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "Merge pull request #9", "bug-memory/curate-hir-1")
    sha = git("rev-parse", "--short", "HEAD")
    out = bc.digest(7, m, tmp_path)
    assert "| two-paths | Merge pull request #9 | HIR-1 |" in out
    assert f"`git revert -m 1 {sha}`" in out


def test_the_scoreboard_section_is_there_even_when_nothing_merged(tmp_path):
    git = git_repo(tmp_path)
    (tmp_path / "bug-memory").mkdir()
    (tmp_path / "README.md").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "other")
    out = bc.scoreboard_section(7, tmp_path / "bug-memory", tmp_path)
    assert out.startswith("**Bug-memory rules merged in the last 7 days**")
    assert "No playbook changes merged." in out and "# Bug-memory playbook" not in out


def test_the_curator_pull_request_has_every_section_the_paperwork_check_asks(tmp_path):
    import paperwork_check

    m = tmp_path / "m"
    c = full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "two-paths")
    change = bc.propose(c, m)
    change["path"] = bc.ROOT / "bug-memory" / "playbook" / "by-category" / "two-paths.md"
    replay = {"kind": "case", "summary": "#700 added", "text": "{}"}
    body = bc.pr_body(bc.read_case(c), change, replay)
    for s in paperwork_check.SECTIONS:
        assert f"## {s}\n" in body, s
    assert "judge HIR-9" in body and "--cases 700," in body and "draft" in body
    cannot = {"kind": "cannot", "summary": "HIR-9 names no change", "text": None}
    assert "cannot be judged" in bc.pr_body(bc.read_case(c), change, cannot)


def test_the_workflow_runs_on_a_timer_because_robot_merges_fire_no_push():
    import yaml

    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "bug-curator.yml").read_text())
    on = wf[True]  # YAML reads the bare key `on` as true
    assert on["push"]["paths"] == ["bug-memory/cases/**"]
    assert on["schedule"] and "workflow_dispatch" in on
    steps = "\n".join(s.get("run", "") for s in wf["jobs"]["curate"]["steps"])
    assert "bug_curator.py pending" in steps and "bug_curator.py curate" in steps
    assert "-F draft=true" in steps and "UNDO_PR_TOKEN" in str(wf)
    assert "tests/fixtures/review_eval_changed_files.json" in steps
    assert "scripts/review_eval/live.json" in steps  # the live record curate writes
    assert bc.BRANCH + "hir-9" == bc.branch_for({"id": "HIR-9"})


def test_a_new_replayed_change_brings_its_changed_files_for_the_tests(tmp_path):
    git = git_repo(tmp_path)
    (tmp_path / "a.py").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / "b.py").write_text("y\n")
    (tmp_path / "a.py").write_text("z\n")
    git("add", ".")
    git("commit", "-qm", "head")
    head = git("rev-parse", "HEAD")
    fixture = tmp_path / "changed.json"
    fixture.write_text(json.dumps({"55": ["x.py"]}, indent=1) + "\n")
    entry = {"pr": 700, "base_sha": base, "head_sha": head}
    text = bc.changed_files_change(entry, tmp_path, fixture)
    assert json.loads(text) == {"55": ["x.py"], "700": ["a.py", "b.py"]}
    assert bc.changed_files_change({**entry, "pr": 55}, tmp_path, fixture) is None


def test_a_batch_of_new_cases_opens_a_few_a_run(tmp_path):
    m = tmp_path / "m"
    paths = [full_case(m, f"2026-12-20-hir-{n}-a.md", f"HIR-{n}", f"kind-{n}") for n in range(9)]
    rows = bc.plan(paths, [], m, limit=3, min_pattern_count=1)
    assert [r["open"] for r in rows] == [True] * 3 + [False] * 6
    assert rows[3]["why"] == "next run (at most 3 a run)"


def _curate_on_branch(git, root: Path, case_path: Path, branch: str, facts: dict) -> None:
    """What the workflow's `build` does for one case: a branch from main, the replay set and
    the changed-files fixture written by the curator, one commit."""
    git("switch", "-q", "main")
    git("switch", "-q", "-C", branch)
    replay, fixture = root / "cases.json", root / "changed.json"
    out = bc.replay_change(case_path, lambda pr: facts, replay)
    replay.write_text(out["text"])
    pr = bc.introduced_pr(bc.read_case(case_path))
    entry = next(c for c in json.loads(out["text"])["cases"] if c["pr"] == pr)
    text = bc.changed_files_change(entry, root, fixture)
    if text:
        fixture.write_text(text)
    git("add", ".")
    git("commit", "-qm", branch)


def test_after_one_curator_pull_request_merges_the_next_collides_and_a_rebuild_clears_it(
    tmp_path,
):
    """Sent back on #955: two kinds of mistake, two new changes, both inserted at the same
    line of the replay set and the fixture. Opened together from one main, the second
    collides once the first merges; rebuilt from main as it is then, it merges cleanly."""
    git = git_repo(tmp_path)
    replay_file(tmp_path, [BUG_CASE, CONTROL])
    (tmp_path / "changed.json").write_text(json.dumps({"55": ["x.py"]}, indent=1) + "\n")
    m = tmp_path / "m"
    a = full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "cat-a", intro='"#700"')
    b = full_case(m, "2026-12-20-hir-10-b.md", "HIR-10", "cat-b", intro='"#701"')
    git("add", ".")
    git("commit", "-qm", "base")
    sha = git("rev-parse", "HEAD")
    facts = {**FACTS, "base_sha": sha, "head_sha": sha}

    _curate_on_branch(git, tmp_path, a, "bug-memory/curate-hir-9", facts)
    _curate_on_branch(git, tmp_path, b, "bug-memory/curate-hir-10", facts)
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "#1", "bug-memory/curate-hir-9")
    clash = subprocess.run(
        ["git", "merge", "--no-ff", "-m", "#2", "bug-memory/curate-hir-10"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert clash.returncode != 0 and "cases.json" in clash.stdout + clash.stderr
    git("merge", "--abort")

    prs = [
        {"number": 2, "branch": "bug-memory/curate-hir-10", "state": "open", "mergeable": False},
        {"number": 3, "branch": "bug-memory/curate-hir-11", "state": "open", "mergeable": None},
    ]
    assert bc.to_rebuild(prs, m / "cases") == [
        {"case": b, "branch": "bug-memory/curate-hir-10", "number": 2}
    ]

    _curate_on_branch(git, tmp_path, b, "bug-memory/curate-hir-10", facts)
    git("switch", "-q", "main")
    git("merge", "-q", "--no-ff", "-m", "#2", "bug-memory/curate-hir-10")
    cases = json.loads((tmp_path / "cases.json").read_text())["cases"]
    assert [c["pr"] for c in cases] == [55, 700, 701, 672]
    assert set(json.loads((tmp_path / "changed.json").read_text())) == {"55", "700", "701"}


def test_only_open_pull_requests_github_says_collide_are_rebuilt(tmp_path, capsys):
    m = tmp_path / "m"
    full_case(m, "2026-12-20-hir-9-a.md", "HIR-9", "cat-a")
    prs = [
        {"number": 1, "branch": "bug-memory/curate-hir-9", "state": "open", "mergeable": True},
        {"number": 2, "branch": "bug-memory/curate-hir-9", "state": "closed", "mergeable": None},
        {"number": 4, "branch": "bug-memory/curate-hir-12", "state": "open", "mergeable": False},
    ]
    assert bc.to_rebuild(prs, m / "cases") == []
    assert "#4 collides with main but its case file is gone" in capsys.readouterr().out


def test_the_workflow_rebuilds_colliding_pull_requests_and_one_failure_stops_no_other():
    wf = (ROOT / ".github" / "workflows" / "bug-curator.yml").read_text()
    assert "--rebuild-out" in wf and 'gh api -X PATCH "repos/$REPO/pulls/$number"' in wf
    assert "git push -q -f origin" in wf  # a branch left without its pull request is rewritten
    assert wf.count("failed=1") >= 2 and "exit $failed" in wf


def test_a_case_written_on_a_branch_before_the_start_day_counts_from_its_merge(
    tmp_path, monkeypatch
):
    """Not confirmed in the #955 review, fixed anyway: `--since=<date>` meant that day at the
    current hour, and a branch commit's own date counted, not the day it reached main."""
    git = git_repo(tmp_path)
    monkeypatch.setattr(bc, "CASES", tmp_path / "bug-memory" / "cases")
    monkeypatch.setattr(bc, "ROOT", tmp_path)
    (tmp_path / "README.md").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "start", env={"GIT_COMMITTER_DATE": "2026-12-10T10:00:00Z"})
    git("switch", "-q", "-c", "notes")
    early = full_case(tmp_path / "bug-memory", "2026-12-18-hir-9-a.md", "HIR-9", "y")
    git("add", ".")
    git("commit", "-qm", "note", env={"GIT_COMMITTER_DATE": "2026-12-18T10:00:00Z"})
    git("switch", "-q", "main")
    git(
        "merge", "-q", "--no-ff", "-m", "merge", "notes",
        env={"GIT_COMMITTER_DATE": "2026-12-19T00:30:00Z"},
    )  # fmt: skip
    assert bc.added_cases(tmp_path, "2026-12-19") == [early]


# --- fix from the second bug hunt on #955 ------------------------------------------------


def _green_after_curate(module, tmp_path: Path, monkeypatch) -> list[str]:
    """Run every test of `module` that needs nothing but `tmp_path` and `monkeypatch`, each
    in a folder of its own; the names of the ones that failed, with the reason."""
    import inspect

    failed = []
    for name, fn in inspect.getmembers(module, inspect.isfunction):
        if not name.startswith("test_") or fn.__module__ != module.__name__:
            continue
        params = set(inspect.signature(fn).parameters)
        if not params <= {"tmp_path", "monkeypatch"}:
            continue
        here = tmp_path / name
        here.mkdir(parents=True)
        kw = {"tmp_path": here, "monkeypatch": monkeypatch}
        with monkeypatch.context() as mp:
            kw["monkeypatch"] = mp
            try:
                fn(**{k: kw[k] for k in params})
            except Exception as e:  # noqa: BLE001 - the name and reason are the report
                failed.append(f"{name}: {type(e).__name__}: {str(e)[:200]}")
    return failed


@pytest.mark.parametrize(
    "intro, kind", [("#931", "a change not in the replay set"), ("#672", "a clean control")]
)
def test_what_curate_writes_leaves_the_replay_tests_green(tmp_path, monkeypatch, intro, kind):
    """Sent back on #955: `curate` added a new change to the replay set but not to its live
    record, and six replay tests that pinned the 15 Dec set's size failed. Run on copies of
    the real replay set, live record and changed-files fixture, `curate` must leave every
    test that reads them passing, for a new change and for a control that shipped a bug."""
    from scripts.review_eval import run as ev
    from tests import test_review_eval, test_review_eval_gap

    replay_dir = tmp_path / "review_eval"
    replay_dir.mkdir()
    for f in ("cases.json", "live.json"):
        shutil.copy(ev.HERE / f, replay_dir / f)
    changed = tmp_path / "changed.json"
    shutil.copy(bc.CHANGED, changed)
    memory = tmp_path / "bug-memory"
    real_memory(memory)
    c = full_case(
        memory, "2026-12-20-hir-9001-fake.md", "HIR-9001", "fake-cat-a", intro=f'"{intro}"'
    )

    for mod, attrs in (
        (bc, {"REPLAY": replay_dir / "cases.json", "LIVE": replay_dir / "live.json"}),
        (bc, {"CHANGED": changed, "MEMORY": memory}),
        (ev, {"CASES": replay_dir / "cases.json", "LIVE": replay_dir / "live.json"}),
    ):
        for k, v in attrs.items():
            monkeypatch.setattr(mod, k, v)
    # Stub git-backed changed-files lookup so this test passes in a --depth 1 shallow clone.
    first = ev.load_cases([55])[0]
    facts = {k: first[k] for k in ("title", "merged_at", "merge_sha", "base_sha", "head_sha")}
    monkeypatch.setattr(bc, "github_pr", lambda n, repo: facts)

    def _stub_changed_files(entry, root=bc.ROOT, fixture=bc.CHANGED):
        data = json.loads(fixture.read_text())
        if str(entry["pr"]) in data:
            return None
        data[str(entry["pr"])] = ["app/queries.py"]
        return json.dumps(data, indent=1, ensure_ascii=False) + "\n"

    monkeypatch.setattr(bc, "changed_files_change", _stub_changed_files)
    old_mix = json.loads(ev.LIVE.read_text())["mix"]
    monkeypatch.setattr(
        bc,
        "_replay_tools",
        lambda: (
            lambda case: ev.live_entry(case, ["review-passed"], ["**Review: passed**"], []),
            lambda cases: {**old_mix, "buggy": sum(x["kind"] == "bug" for x in cases)},
        ),
    )
    monkeypatch.setattr(bc, "pr_body", lambda *a: "body")
    out = tmp_path / "out"
    out.mkdir()
    args = ["curate", str(c), "--repo", "o/r"]
    with monkeypatch.context() as mp:  # the live review's model, without reading git
        mp.setattr(ev, "reviewer_model", lambda spec, agent="reviewer": "claude-x")
        assert bc.main([*args, "--body-out", str(out / "b"), "--title-out", str(out / "t")]) == 0

    pr = int(intro[1:])
    live = ev.live_cases()
    assert live[pr]["kind"] == "bug" and live[pr]["caught"] is False, kind
    assert {x["pr"] for x in ev.load_cases()} == set(live)
    assert str(pr) in json.loads(changed.read_text())
    failed = _green_after_curate(test_review_eval_gap, tmp_path / "gap", monkeypatch)
    failed += _green_after_curate(test_review_eval, tmp_path / "eval", monkeypatch)
    assert failed == []


# --- HIR-1260 Layer 4 guardrails ---------------------------------------------------------


def test_layer4_pattern_threshold_skips_one_offs_and_promotes_recurring_or_structural(tmp_path):
    """Guardrail A: wait for a recurring pattern (>= 2 confirmed notes) before promoting
    a bug note to a guardrail PR, unless explicitly marked `structural: yes` / `true`."""
    m = tmp_path / "m"
    one_off = full_case(m, "2026-12-20-hir-101-a.md", "HIR-101", "freak-edge-case")
    # Recurring category with 2 confirmed notes in memory/cases/
    full_case(m, "2026-12-10-hir-102-a.md", "HIR-102", "recurring-cat")
    recurring = full_case(m, "2026-12-20-hir-103-b.md", "HIR-103", "recurring-cat")
    # Structural single occurrence
    structural = full_case(m, "2026-12-20-hir-104-c.md", "HIR-104", "structural-cat")
    structural.write_text(
        structural.read_text().replace("area: search\n", "area: search\nstructural: yes\n")
    )

    assert bc.MIN_PATTERN_COUNT == 2
    rows = bc.plan([one_off, recurring, structural], [], m)
    by_name = {r["case"].name: r for r in rows}

    assert not by_name[one_off.name]["open"]
    assert by_name[one_off.name]["why"] == "skipped: single occurrence, waiting for pattern"

    assert by_name[recurring.name]["open"]
    assert by_name[recurring.name]["why"] == "to open"

    assert by_name[structural.name]["open"]
    assert by_name[structural.name]["why"] == "to open"


def test_layer4_recommend_guardrail_kind_follows_inverse_trust_pyramid(tmp_path):
    """Guardrail B: deterministic classifier prefers guardrail_lint -> property_invariant ->
    prose_rule (last resort), and pr_body surfaces the classification and target file."""
    lint_case = {
        "id": "HIR-201",
        "category": "case-insensitive-regex-country",
        "area": "geo",
        "files": ["app/geo.py"],
        "signal": "re.compile with re.I matching short US token",
        "cause": "Regex matched lowercase 'us' in prose.",
        "what": "False US geo matches.",
        "structural": False,
    }
    rec_lint = bc.recommend_guardrail_kind(lint_case)
    assert rec_lint["kind"] == "guardrail_lint"
    assert rec_lint["target"] == "scripts/guardrail_lint.py"

    tx_case = {
        "id": "HIR-202",
        "category": "rate-limit-race",
        "area": "accounts",
        "files": ["app/accounts.py"],
        "signal": "SQLite check-then-write without BEGIN IMMEDIATE transaction",
        "cause": "Two concurrent requests passed the limit check.",
        "what": "Rate limit bypassed.",
        "structural": False,
    }
    assert bc.recommend_guardrail_kind(tx_case)["kind"] == "guardrail_lint"

    prop_geo = {
        "id": "HIR-203",
        "category": "city-place-mismatch",
        "area": "geo",
        "files": ["app/geo.py"],
        "signal": "Office city dropped when country also listed",
        "cause": "Place parser discarded office city.",
        "what": "Wrong location shown.",
        "structural": False,
    }
    rec_geo = bc.recommend_guardrail_kind(prop_geo)
    assert rec_geo["kind"] == "property_invariant"
    assert rec_geo["target"] == "tests/test_geo_properties.py"

    prop_ui = {
        "id": "HIR-204",
        "category": "stale-selection-after-filter",
        "area": "web-ui",
        "files": ["web/src/App.jsx"],
        "signal": "Filter change kept stale selected job id",
        "cause": "State machine did not reset selection.",
        "what": "Drawer showed filtered-out job.",
        "structural": False,
    }
    rec_ui = bc.recommend_guardrail_kind(prop_ui)
    assert rec_ui["kind"] == "property_invariant"
    assert rec_ui["target"] == "web/src/guardrailState.property.test.js"

    prose_case = {
        "id": "HIR-205",
        "category": "copy-tone-judgment",
        "area": "docs",
        "files": ["README.md"],
        "signal": "Tone was overly technical for job seekers",
        "cause": "Editorial judgment call.",
        "what": "Confusing copy.",
        "structural": False,
    }
    rec_prose = bc.recommend_guardrail_kind(prose_case)
    assert rec_prose["kind"] == "prose_rule"
    assert "AGENTS.md" in rec_prose["target"]

    # pr_body includes the classification and concrete target file
    m = tmp_path / "m"
    c = full_case(m, "2026-12-20-hir-203-a.md", "HIR-203", "city-place-mismatch")
    c.write_text(c.read_text().replace("files: [app/queries.py]", "files: [app/geo.py]"))
    change = bc.propose(c, m)
    change["path"] = bc.ROOT / "bug-memory" / "playbook" / "by-category" / "city-place-mismatch.md"
    replay = {"kind": "case", "summary": "#700 added", "text": "{}"}
    body = bc.pr_body(bc.read_case(c), change, replay)
    assert "`property_invariant`" in body
    assert "`tests/test_geo_properties.py`" in body
    assert "`rule-change`" in body and "`needs-chandler`" in body


def test_layer4_curator_prs_always_apply_rule_change_and_needs_chandler_labels(monkeypatch):
    """Guardrail C: both scripts/bug_curator.py and .github/workflows/bug-curator.yml
    enforce that every curator PR carries `rule-change` AND `needs-chandler` labels."""
    assert set(bc.CURATOR_PR_LABELS) == {"rule-change", "needs-chandler"}

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(bc.subprocess, "run", fake_run)
    assert bc.main(["label-pr", "--repo", "o/r", "--pr", "955"]) == 0
    assert len(calls) == 1
    cmd = calls[0]
    assert "repos/o/r/issues/955/labels" in cmd
    assert "labels[]=rule-change" in cmd
    assert "labels[]=needs-chandler" in cmd

    wf = (ROOT / ".github" / "workflows" / "bug-curator.yml").read_text()
    assert "--min-pattern-count 2" in wf
    assert "labels[]=rule-change" in wf
    assert "labels[]=needs-chandler" in wf
    assert "label_pr" in wf
