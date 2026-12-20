"""The daily check of the GitHub protections on main (HIR-483).

Offline: the live ruleset and repository are JSON fixtures; Linear is a fake client.
"""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import protections_check as pc

EXPECTED = json.loads(
    (Path(__file__).resolve().parents[1] / "config" / "github-protections.json").read_text()
)

GOOD_RULESET = {
    "name": "Never merge to main unattended",
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
    "rules": [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
        {
            "type": "required_status_checks",
            "parameters": {
                # Off since HIR-1035: the merger re-checks only a PR sharing a file with main.
                "strict_required_status_checks_policy": False,
                "required_status_checks": [
                    {"context": "Python tests"},
                    {"context": "Frontend build"},
                    {"context": "Rules gate"},
                ],
            },
        },
    ],
}
GOOD_REPO = {"default_branch": "main", "allow_auto_merge": True}


def test_matching_live_state_has_no_drift():
    assert pc.drift(EXPECTED, GOOD_RULESET, GOOD_REPO) == []


def test_missing_ruleset_is_drift():
    diffs = pc.drift(EXPECTED, None, GOOD_REPO)
    assert len(diffs) == 1 and "missing" in diffs[0]


@pytest.mark.parametrize(
    "change, phrase",
    [
        (lambda r: r.update(enforcement="disabled"), "enforcement"),
        (
            lambda r: r.update(
                bypass_actors=[
                    {"actor_type": "RepositoryRole", "actor_id": 5, "bypass_mode": "always"}
                ]
            ),
            "bypass actors",
        ),
        (
            lambda r: r["conditions"]["ref_name"].update(include=["refs/heads/other"]),
            "default branch",
        ),
        (lambda r: r["rules"].pop(0), "deletion"),
        (lambda r: r["rules"].pop(1), "non fast forward"),
        (lambda r: r["rules"].pop(2), "pull request"),
        (lambda r: r["rules"].pop(3), "required checks"),
        (
            lambda r: r["rules"][3]["parameters"].update(strict_required_status_checks_policy=True),
            "up to date",
        ),
        (lambda r: r["rules"][3]["parameters"]["required_status_checks"].pop(), "required checks"),
    ],
)
def test_each_loosening_is_named(change, phrase):
    r = copy.deepcopy(GOOD_RULESET)
    change(r)
    diffs = pc.drift(EXPECTED, r, GOOD_REPO)
    assert diffs and any(phrase in d for d in diffs), diffs


def test_repo_flag_change_is_drift():
    diffs = pc.drift(EXPECTED, GOOD_RULESET, {"default_branch": "main", "allow_auto_merge": False})
    assert diffs == ["repository setting allow_auto_merge: expected True, found False"]


def test_repo_flag_hidden_from_token_is_not_drift(capsys):
    assert pc.drift(EXPECTED, GOOD_RULESET, {"default_branch": "main"}) == []
    assert "not visible" in capsys.readouterr().err


class FakeLinear:
    def __init__(self):
        self.filed = []

    def file(self, t):
        self.filed.append(t)
        return "filed HIR-0"


def _write(tmp_path, ruleset, repo):
    rs = tmp_path / "rs.json"
    rs.write_text(json.dumps(ruleset) if ruleset is not None else "")
    rp = tmp_path / "repo.json"
    rp.write_text(json.dumps(repo))
    return ["--ruleset", str(rs), "--repo", str(rp)]


def test_main_exit_zero_and_no_ticket_when_matching(tmp_path):
    linear = FakeLinear()
    assert pc.main(_write(tmp_path, GOOD_RULESET, GOOD_REPO), linear=linear) == 0
    assert linear.filed == []


def test_main_alerts_on_linear_when_drifted(tmp_path):
    linear = FakeLinear()
    code = pc.main(
        _write(tmp_path, None, GOOD_REPO) + ["--run-url", "https://x/run/1"], linear=linear
    )
    assert code == 1
    (t,) = linear.filed
    assert t["title"] == pc.TITLE
    assert t["label"] == "attended" and t["assignee"] == pc.CHANDLER_ID
    assert t["comment_again"] is True  # drift that lasts is said again every day
    assert "missing" in t["body"] and "https://x/run/1" in t["body"]
    assert "nothing was changed" in t["body"]


def test_no_linear_flag_never_files(tmp_path):
    linear = FakeLinear()
    assert pc.main(_write(tmp_path, None, GOOD_REPO) + ["--no-linear"], linear=linear) == 1
    assert linear.filed == []


def test_without_key_still_exits_nonzero(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    assert pc.main(_write(tmp_path, None, GOOD_REPO)) == 1
    assert "LINEAR_API_KEY is not set" in capsys.readouterr().err


def test_live_json_from_github_matches_expected_file():
    """The expected file must describe the shape GitHub actually returns (saved 3 Dec 2026)."""
    live = copy.deepcopy(GOOD_RULESET)
    live["rules"][2]["parameters"].update(
        {
            "dismiss_stale_reviews_on_push": False,
            "allowed_merge_methods": ["merge", "squash", "rebase"],
        }
    )
    live["rules"][3]["parameters"]["required_status_checks"] = [
        {"context": c, "integration_id": 15368}
        for c in ("Python tests", "Frontend build", "Rules gate")
    ]
    assert pc.drift(EXPECTED, live, {**GOOD_REPO, "delete_branch_on_merge": True}) == []
