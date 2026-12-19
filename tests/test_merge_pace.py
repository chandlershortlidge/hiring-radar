"""merge_pace: merges per hour and re-checks skipped, read from main's history (HIR-1035)."""

import importlib.util
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("merge_pace", ROOT / "scripts" / "merge_pace.py")
mp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mp)

NOW = datetime(2026, 12, 18, 18, 30, tzinfo=timezone.utc)


def at(hour, minute=0):
    return datetime(2026, 12, 18, hour, minute, tzinfo=timezone.utc)


def test_counts_merges_per_hour_and_skipped_rechecks():
    merges = [(at(15, 5), False), (at(15, 40), True), (at(17, 1), True), (at(9), False)]
    out = mp.pace(merges, NOW)
    assert out["merges"] == 4 and out["skipped"] == 2
    assert out["by_hour"] == {"09": 1, "15": 2, "17": 1}
    assert "24 hours: 4, about 0.2 an hour (busiest: 2 at 15:00 UTC)" in out["line"]
    assert "2 of them merged without their checks being run again" in out["line"]


def test_only_the_window_counts():
    old = NOW - timedelta(hours=25)
    out = mp.pace([(old, True), (at(18), False)], NOW)
    assert out["merges"] == 1 and out["skipped"] == 0


def test_no_merges_says_none():
    assert mp.pace([], NOW)["line"] == "Merges into main, last 24 hours: none."


def _git(repo, *args, when=None):
    env = {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@x",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@x",
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "HOME": str(repo),
    }
    if when:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = when.isoformat()
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def test_a_merge_of_a_branch_behind_main_is_a_skipped_recheck(tmp_path, monkeypatch):
    repo = tmp_path
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "base", when=at(10))
    for b in ("one", "two"):
        _git(repo, "branch", b)
        _git(repo, "checkout", "-q", b)
        _git(repo, "commit", "-q", "--allow-empty", "-m", b, when=at(11))
        _git(repo, "checkout", "-q", "main")
    # "one" is level with main when it merges; "two" branched off before that merge.
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge one", "one", when=at(12))
    _git(repo, "merge", "-q", "--no-ff", "-m", "Merge two", "two", when=at(13))
    monkeypatch.chdir(repo)
    merges = sorted(mp.read_merges("main", 24, NOW))
    assert [s for _, s in merges] == [False, True]


def test_main_prints_one_json_line(capsys, monkeypatch):
    monkeypatch.setattr(mp, "read_merges", lambda ref, hours, now: [(at(17), True)])
    assert mp.main([], now=NOW) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["merges"] == 1 and out["skipped"] == 1
