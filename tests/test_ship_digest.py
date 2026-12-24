"""Tests for scripts/ship_digest.py and .github/workflows/ship-digest.yml (HIR-1289, Rule 6)."""

import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import ship_digest as sd  # noqa: E402


def test_constants_match_linear_project():
    assert sd.DIGEST_TITLE == "Ship Digest"
    assert sd.TEAM_ID == "536d7e60-8726-44aa-9e3a-b273910d72d5"
    assert sd.PROJECT_ID == "8d3f9ae9-c441-43ef-9714-3fbc2bbbebcf"


def test_classify_pr_bug_ui_and_internal():
    assert sd.classify_pr("Update button color", ["web/src/App.jsx"], ["Bug"]) == "Bug Fix"
    assert sd.classify_pr("HIR-123: fix crash on empty list", ["app/api.py"], []) == "Bug Fix"
    assert sd.classify_pr("fix: handle missing field", ["app/ingest.py"], []) == "Bug Fix"
    assert sd.classify_pr("Add salary chart", ["web/src/SkillChart.jsx"], []) == "UI"
    assert sd.classify_pr("Update title tag", ["web/index.html"], []) == "UI"
    assert sd.classify_pr("Add favicon", ["web/public/icon.png"], []) == "UI"
    assert sd.classify_pr("Refactor poll queue", ["app/poll.py"], []) == "Internal"


def test_extract_screenshot_urls_finds_evidence_links_and_dedupes():
    comments = [
        {
            "body": (
                "Before/after:\n"
                "![home](https://github.com/o/r/blob/pr-evidence/home.png)\n"
                "See https://github.com/o/r/blob/pr-evidence/home.png and "
                "https://example.com/playwright-after.webp\n"
                "Docs: https://example.com/readme"
            )
        }
    ]
    urls = sd.extract_screenshot_urls(comments)
    assert urls == [
        "https://github.com/o/r/blob/pr-evidence/home.png",
        "https://example.com/playwright-after.webp",
    ]


def test_summarize_pr_strips_ticket_prefix_and_links_pr_and_screenshots():
    line = sd.summarize_pr(
        {
            "number": 42,
            "url": "https://github.com/o/r/pull/42",
            "title": "HIR-999: fix: keep filter drawer open after selecting a city",
            "screenshots": ["https://github.com/o/r/blob/pr-evidence/drawer.png"],
        }
    )
    assert line.startswith("- Keep filter drawer open after selecting a city.")
    assert "HIR-999" not in line
    assert "[#42](https://github.com/o/r/pull/42)" in line
    assert "[screenshot](https://github.com/o/r/blob/pr-evidence/drawer.png)" in line


def test_render_digest_groups_sections_and_marks_empty():
    entries = [
        {
            "number": 1,
            "url": "https://github.com/o/r/pull/1",
            "title": "HIR-10: fix empty chart state",
            "category": "Bug Fix",
            "screenshots": [],
        },
        {
            "number": 2,
            "url": "https://github.com/o/r/pull/2",
            "title": "HIR-11: speed up board poll",
            "category": "Internal",
            "screenshots": [],
        },
    ]
    out = sd.render_digest(entries, "last 4 days, ending 2026-12-24")
    assert "## Bug Fix" in out
    assert "## UI" in out
    assert "## Internal" in out
    assert "_None in this window._" in out
    assert out.index("## Bug Fix") < out.index("## UI") < out.index("## Internal")


def test_tags_in_window_filters_by_cutoff():
    raw = (
        "merge/pr-10\0merged: 2026-12-20T10:00:00Z\nchange: Old PR\npr: #10 https://github.com/o/r/pull/10\x1e"
        "merge/pr-11\0merged: 2026-12-23T12:00:00Z\nchange: New PR\npr: #11 https://github.com/o/r/pull/11\x1e"
    )
    cutoff = datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc)
    records = sd.tags_in_window(raw, cutoff)
    assert [r["number"] for r in records] == [11]


def test_ship_digest_workflow_schedule_and_full_clone():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ship-digest.yml").read_text())
    triggers = wf[True]
    assert triggers["schedule"] == [{"cron": "0 18 * * 1,4"}]
    assert "workflow_dispatch" in triggers
    job = wf["jobs"]["digest"]
    checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["fetch-depth"] == 0
    assert "LINEAR_API_KEY" in job["env"]
    assert "GH_TOKEN" in job["env"]
    assert wf["permissions"]["issues"] == "read"


def test_classify_pr_excludes_test_files_from_ui():
    assert sd.classify_pr("Add unit tests", ["web/src/App.test.tsx"], []) == "Internal"
    assert sd.classify_pr("Add spec", ["web/src/App.spec.js"], []) == "Internal"
    assert sd.classify_pr("Add test helper", ["web/src/__tests__/helper.js"], []) == "Internal"


def test_extract_screenshot_urls_preserves_balanced_parens():
    comments = [{"body": "Shot: ![after](https://example.com/pr-evidence/shot(1).png)"}]
    assert sd.extract_screenshot_urls(comments) == ["https://example.com/pr-evidence/shot(1).png"]
