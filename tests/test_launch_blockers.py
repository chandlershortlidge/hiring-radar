"""launch_blockers: the Monday summary's first section (HIR-921)."""

import importlib.util
from pathlib import Path

from app import launch_blockers as lb

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("lead_pick", ROOT / "scripts" / "lead_pick.py")
lp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lp)

ISSUES = [
    {
        "id": "HIR-1",
        "title": "Job list shows closed jobs",
        "url": "u1",
        "state": "Todo",
        "labels": ["launch-blocker", "Bug"],
    },
    {
        "id": "HIR-2",
        "title": "Chart counts twice",
        "url": "u2",
        "state": "In Review",
        "labels": ["launch-blocker"],
    },
    {
        "id": "HIR-3",
        "title": "Admin page is public",
        "url": "u3",
        "state": "Backlog",
        "labels": ["launch-blocker", "attended"],
    },
]


def test_the_section_gives_the_count_and_every_title_waiting_ones_first():
    text = lb.section(ISSUES)
    assert text.startswith(
        "# Launch blockers\n\nLaunch blockers: 3 open (1 in progress, 1 waiting for you)."
    )
    rows = [r for r in text.splitlines() if r.startswith("- ")]
    assert rows == [
        "- Admin page is public (waiting for you): u3",
        "- Chart counts twice (an agent is on it): u2",
        "- Job list shows closed jobs (queued for the agents): u1",
    ]


def test_the_count_line_is_the_same_sentence_as_the_lead_agents_log():
    tickets = [dict(i, labels=i["labels"]) for i in ISSUES]
    assert lb.line(ISSUES) == lp.launch_blockers(tickets)["line"]


def test_a_ticket_waiting_for_chandler_is_not_also_counted_in_progress():
    # HIR-981: HIR-667 was In Progress and labelled attended, and was counted in both.
    both = [
        {
            "id": "HIR-4",
            "title": "x",
            "state": "In Progress",
            "labels": ["launch-blocker", "attended"],
        },
        {"id": "HIR-5", "title": "y", "state": "In Review", "labels": ["launch-blocker"]},
    ]
    want = "Launch blockers: 2 open (1 in progress, 1 waiting for you)"
    assert lb.line(both) == want
    assert lp.launch_blockers(both)["line"] == want


def test_a_duplicate_is_not_counted_and_both_counts_agree():
    tickets = ISSUES + [
        {"id": "HIR-6", "title": "z", "state": "Duplicate", "labels": ["launch-blocker"]}
    ]
    nodes = [
        {
            "identifier": t["id"],
            "title": t["title"],
            "url": None,
            "state": {"name": t["state"]},
            "labels": {"nodes": [{"name": n} for n in t["labels"]]},
        }
        for t in tickets
    ]
    calls = []

    def post_json(url, payload, headers):
        calls.append(payload["query"])
        return {"data": {"issues": {"nodes": nodes}}}

    got = lb.fetch("key", "team", post_json)
    assert '"duplicate"' in calls[0]
    assert [i["id"] for i in got] == ["HIR-1", "HIR-2", "HIR-3"]
    assert lb.line(got) == lp.launch_blockers(tickets)["line"]
    assert lb.line(got).startswith("Launch blockers: 3 open")


def test_an_empty_list_says_so():
    assert "Launch blockers: 0 open (0 in progress, 0 waiting for you)." in lb.section([])


def test_fetch_reads_open_labelled_tickets_in_one_request():
    calls = []

    def post_json(url, payload, headers):
        calls.append(payload)
        return {
            "data": {
                "issues": {
                    "nodes": [
                        {
                            "identifier": "HIR-9",
                            "title": "T",
                            "url": "u",
                            "state": {"name": "Todo"},
                            "labels": {"nodes": [{"name": "launch-blocker"}]},
                        },
                    ]
                }
            }
        }

    got = lb.fetch("key", "team", post_json)
    assert len(calls) == 1 and calls[0]["variables"]["label"] == "launch-blocker"
    assert got == [
        {"id": "HIR-9", "title": "T", "url": "u", "state": "Todo", "labels": ["launch-blocker"]}
    ]


def test_no_key_or_a_linear_failure_never_raises():
    assert "Not read" in lb.week_text(None, "team", None)

    def broken(*_):
        raise OSError("down")

    assert "could not be read" in lb.week_text("key", "team", broken)
