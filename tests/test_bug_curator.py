"""The bug-memory curator proposes small playbook changes and keeps only those a replay
shows help (HIR-1043)."""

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
    return [(c, changed[str(c["pr"])]) for c in cases if c.get("bugs")]


REPLAYS = _replays()


def test_the_changed_files_fixture_covers_every_bug_change():
    assert len(REPLAYS) == 14
    assert sum(len(c["bugs"]) for c, _ in REPLAYS) == 18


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
