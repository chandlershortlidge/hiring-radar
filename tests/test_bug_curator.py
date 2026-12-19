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


def write(change: dict) -> None:
    change["path"].parent.mkdir(parents=True, exist_ok=True)
    change["path"].write_text(change["text"])


@pytest.mark.parametrize("path", REAL_CASES, ids=lambda p: p.name)
def test_every_real_case_gives_a_rule_with_its_signal(path, tmp_path):
    shutil.copytree(ROOT / "bug-memory", tmp_path / "m")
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
    write(bc.propose(first, m))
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
    assert rule["escaped"] == 1, "a bug merged after the rule existed got through despite it"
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
    write(bc.propose(case(m, "2026-12-09-hir-2-b.md", "HIR-2", "two-paths", "x."), m))
    write(bc.propose(case(m, "2026-11-01-hir-1-a.md", "HIR-1", "two-paths", "y."), m))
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
