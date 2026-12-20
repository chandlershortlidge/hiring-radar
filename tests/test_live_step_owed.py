"""A merged ticket whose live step is still owed is held open, not left Done (HIR-1093).

The "Done when" texts below are taken from real tickets of 17-18 December (shortened): the
first group closed on their merge although the live step was never done; the second are
ordinary code tickets that must stay closed. Linear is a fake; nothing is sent anywhere.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import live_step_owed as lso  # noqa: E402

OWED = {
    # HIR-964: a repair whose dry run and live check never ran.
    "HIR-964": """## Done when

- [ ] The script compares tidied titles; a test covers a title with a city in it.
- [ ] A dry run is posted here and read before the change is applied.
- [ ] On the live site, the Berlin job is its own entry and 432 is not under Berlin.
""",
    # HIR-558: a check whose answer is a comment on the ticket.
    "HIR-558": """## Done when

* A comment on this ticket lists the six jobs, the stored salary and the posting's words for each.

## Out of scope

Changing any instructions or stored data.
""",
    # HIR-1012: a report posted on another ticket; Linear's issue tag around the id.
    "HIR-1012": """## Done when

* The output is posted on <issue id="bbc6" label="HIR-468" href="https://linear.app/x/issue/HIR-468/a" />.

## Out of scope
""",
    # HIR-765: a list on this ticket.
    "HIR-765": """## Done when

* The list is on this ticket, with a one-line verdict per posting: seller or builder.
* If any builder was hidden, a follow-up ticket narrows the wording list.
""",
    # HIR-565: a check that must run on the live site.
    "HIR-565": """## Done when

* Review findings are all fixed or ticketed, listed on this ticket.
* The sign-in check runs on the live site and passes.

## Authorized
""",
    # HIR-424: a count on the live database, wrapped over two lines.
    "HIR-424": """## Done when

* The count and the boards are written on this ticket and on HIR-420.
* No stored posting is web-page code any more: the counting command prints 0
  on the live database.
""",
    # HIR-1153: a fold of duplicate jobs.
    "HIR-1153": """## Done when

- [ ] Each pair is one open job on the live site.
- [ ] 3705 keeps its full text, its skills and London.
""",
    # HIR-1133: one real round's line posted on the parent ticket.
    "HIR-1133": """## Done when

- [ ] Tests use made-up records.
- [ ] One real round's line is posted on the parent ticket.
""",
    # HIR-397: a heading with a note after it.
    "HIR-397": """## Done when (this ticket)

* The draft skill list and overlap report are on this ticket, waiting for Chandler's review.
""",
    # HIR-966: only a status line says the step comes after the merge.
    "HIR-966": """**Status (17 Dec):** fix in PR 734. Left after merge: dispatch the clean-up dry run.

## Problem

Text.
""",
}

NOT_OWED = {
    # HIR-1211: "a comment is posted" describes the code, not a step on a ticket.
    "HIR-1211": """## Done when

- [ ] No comment is posted when the pictures weren't saved, and the command fails.
- [ ] A second post keeps the first one's pictures.
- [ ] The Archived view shows its jobs.
""",
    # HIR-853: an ordinary site bug.
    "HIR-853": """## Done when

- [ ] Opening an address for a job not in the list loads and shows that job.
- [ ] A test that fails before the fix and passes after.
""",
    # HIR-1126: the one-line form.
    "HIR-1126": """The morning check found 1 fix.

**Done when:** a pull request that changes only the list of job sources makes exactly these fixes.
""",
    # HIR-1204: a later scheduled run, but nothing on the live site or a ticket.
    "HIR-1204": """## Done when

- [ ] A Monday run shows at least one final 60-day week.
- [ ] All tables use the same age rule.
""",
    # Live words only in the agent notes, which are hints, not what is asked.
    "notes": """## Done when

- [ ] A test covers it.

>>> Agent notes

Check it on the live site with a dry run.

>>>
""",
    "none": "Just a problem, no list.",
    # Review of #959: a bold-label paragraph after the list is not a list item.
    "bold-after": "**Done when:**\n- [ ] The parser skips empty titles; a test covers it.\n\n"
    "**Out of scope:** the repair of stored jobs on the live database is HIR-1100.",
    # Review of #959: nor is text after a "---" rule.
    "rule-after": "## Done when\n- [ ] A test covers it.\n\n---\n\n"
    "Context: last week's dry run posted on HIR-468 showed 12 jobs.",
    # A plain paragraph after the list, separated by a blank line.
    "paragraph-after": "## Done when\n\n- [ ] A test covers it.\n\n"
    "Background: the dry run on the live site last week found 12 jobs.",
    # Second review of #959: a status line that says nothing is left.
    "status-nothing-left": "**Status (19 Dec):** code done, nothing left after the merge.",
    # ... a problem paragraph that only describes the bug (no bold Status label).
    "problem-paragraph": "## Problem\n\n"
    "Twenty tickets closed although work was still to do after the merge.",
    # ... a status line waiting on another pull request, with no live step.
    "status-other-pr": "**Status (18 Dec):** Not Done until #940 merges too.",
}


@pytest.mark.parametrize("tid", sorted(OWED))
def test_owed_tickets_are_found(tid):
    assert lso.owed(OWED[tid]), tid


@pytest.mark.parametrize("tid", sorted(NOT_OWED))
def test_code_only_tickets_are_left_closed(tid):
    assert lso.owed(NOT_OWED[tid]) == [], tid


def test_an_indented_paragraph_does_not_end_the_list():
    # Second review of #959: an item's indented second paragraph belongs to it, and the
    # dry-run item after it is still read.
    text = """## Done when
- [ ] Code change lands.

  With a test for the empty title.

- [ ] The dry run is posted here.
"""
    assert lso.owed(text) == ["The dry run is posted here."]


def test_a_status_line_is_shown_without_stray_stars():
    assert lso.owed(OWED["HIR-966"]) == [
        "Status (17 Dec): fix in PR 734. Left after merge: dispatch the clean-up dry run."
    ]


def test_only_the_live_items_are_named():
    found = lso.owed(OWED["HIR-964"])
    assert found == [
        "A dry run is posted here and read before the change is applied.",
        "On the live site, the Berlin job is its own entry and 432 is not under Berlin.",
    ]


def test_a_wrapped_item_is_read_whole():
    found = lso.owed(OWED["HIR-424"])
    assert found[-1].endswith("prints 0 on the live database.")


def test_ticked_live_items_are_met_even_with_an_old_status_line():
    text = """**Status:** Not Done until the dry run is read.

## Done when

- [x] A dry run is posted here.
- [X] On the live site, 432 is not under Berlin.
- [ ] A test covers it.
"""
    assert lso.owed(text) == []


def test_one_unticked_live_item_is_still_owed():
    text = """## Done when

- [x] A dry run is posted here.
- [ ] On the live site, 432 is not under Berlin.
"""
    assert lso.owed(text) == ["On the live site, 432 is not under Berlin."]


def test_the_ticket_comes_from_the_branch_then_the_title():
    assert lso.ticket_of("chandlershortlidge/hir-964-split", "HIR-1: x") == "HIR-964"
    assert lso.ticket_of("some-branch", "HIR-558: a check") == "HIR-558"
    assert lso.ticket_of("some-branch", "no id") is None


class FakeTracker:
    """Linear as a list of states the issue passes through, one per read."""

    def __init__(self, description, states, labels=()):
        self.description = description
        self.states = list(states)
        self.labels = list(labels)
        self.reads = 0
        self.held = []

    def issue(self, tid):
        state = self.states[min(self.reads, len(self.states) - 1)]
        self.reads += 1
        return {
            "id": "uuid",
            "identifier": tid,
            "description": self.description,
            "state": {"name": state[0], "type": state[1]},
            "team": {"id": "team"},
            "labels": {"nodes": [{"id": n, "name": n} for n in self.labels]},
        }

    def wait_for_done(self, tid):
        while True:
            issue = self.issue(tid)
            if issue["state"]["type"] in ("completed", "canceled") or self.reads >= len(
                self.states
            ):
                return issue

    def hold_open(self, issue, body):
        self.held.append((issue["identifier"], body))


IN_REVIEW = ("In Review", "started")
DONE = ("Done", "completed")


def test_waits_for_linear_to_close_it_then_holds_it_open():
    t = FakeTracker(OWED["HIR-964"], [IN_REVIEW, IN_REVIEW, DONE])
    found = lso.run(t, "HIR-964", pr="731", log=lambda *_: None)
    assert len(found) == 2
    assert t.reads == 3  # read once to check, then until Done
    [(tid, body)] = t.held
    assert tid == "HIR-964"
    assert "#731" in body and "On the live site" in body and "`live-step-owed`" in body


def test_nothing_owed_changes_nothing():
    t = FakeTracker(NOT_OWED["HIR-853"], [DONE])
    assert lso.run(t, "HIR-853", log=lambda *_: None) == []
    assert t.held == []


def test_a_cancelled_ticket_is_left_alone():
    t = FakeTracker(OWED["HIR-964"], [("Canceled", "canceled")])
    lso.run(t, "HIR-964", log=lambda *_: None)
    assert t.held == []


def test_print_changes_nothing():
    t = FakeTracker(OWED["HIR-558"], [DONE])
    assert lso.run(t, "HIR-558", show_only=True, log=lambda *_: None)
    assert t.held == []


def test_an_open_ticket_already_labelled_is_not_commented_twice():
    t = FakeTracker(OWED["HIR-558"], [("In Progress", "started")], labels=[lso.LABEL])
    lso.run(t, "HIR-558", log=lambda *_: None)
    assert t.held == []


def test_a_second_merge_after_closing_holds_it_open_again():
    t = FakeTracker(OWED["HIR-558"], [DONE], labels=[lso.LABEL])
    lso.run(t, "HIR-558", log=lambda *_: None)
    assert len(t.held) == 1


@pytest.mark.parametrize(
    "branch,title",
    [("bug-memory/hir-485", "HIR-485: draft bug-memory note"), ("x", "Undo #731: the split")],
)
def test_undo_and_bug_memory_merges_are_skipped(branch, title):
    t = FakeTracker(OWED["HIR-964"], [DONE])
    assert lso.main(["--branch", branch, "--title", title], tracker=t) == 0
    assert t.reads == 0


def test_main_without_a_key_fails_loudly(monkeypatch):
    monkeypatch.delenv("LINEAR_API_KEY", raising=False)
    assert lso.main(["--branch", "chandlershortlidge/hir-964-x"]) == 2


class FakePost:
    """Linear's GraphQL endpoint, answering by the first word of each query."""

    def __init__(self, labels):
        self.labels = labels
        self.sent = []

    def __call__(self, payload):
        q = payload["query"]
        self.sent.append(payload)
        if "issueLabels" in q:
            return {"data": {"issueLabels": {"nodes": self.labels}}}
        if "issueLabelCreate" in q:
            return {"data": {"issueLabelCreate": {"issueLabel": {"id": "new-label"}}}}
        if "states" in q:
            return {
                "data": {
                    "team": {
                        "states": {
                            "nodes": [
                                {"id": "s-done", "name": "Done"},
                                {"id": "s-ip", "name": "In Progress"},
                            ]
                        }
                    }
                }
            }
        return {"data": {"issueUpdate": {"success": True}, "commentCreate": {"success": True}}}


def _issue():
    return {"id": "uuid", "team": {"id": "team"}}


def test_hold_open_moves_labels_and_comments():
    post = FakePost(labels=[{"id": "lab", "team": {"id": "team"}}])
    lso.Tracker("key", post=post).hold_open(_issue(), "body")
    update = next(p for p in post.sent if "issueUpdate" in p["query"])
    assert update["variables"]["state"] == "s-ip"
    assert update["variables"]["labels"] == ["lab"]
    assert any("commentCreate" in p["query"] for p in post.sent)
    assert not any("issueLabelCreate" in p["query"] for p in post.sent)


def test_hold_open_creates_the_label_once_when_missing():
    post = FakePost(labels=[{"id": "other-team", "team": {"id": "elsewhere"}}])
    lso.Tracker("key", post=post).hold_open(_issue(), "body")
    update = next(p for p in post.sent if "issueUpdate" in p["query"])
    assert update["variables"]["labels"] == ["new-label"]


def test_wait_for_done_stops_after_the_time_limit():
    reads = []

    def post(payload):
        reads.append(1)
        return {
            "data": {
                "issue": {
                    "id": "u",
                    "identifier": "HIR-1",
                    "description": "",
                    "state": {"name": "In Review", "type": "started"},
                    "team": {"id": "t"},
                    "labels": {"nodes": []},
                }
            }
        }

    slept = []
    t = lso.Tracker("key", post=post, sleep=slept.append)
    issue = t.wait_for_done("HIR-1", seconds=30, every=10)
    assert issue["state"]["name"] == "In Review"
    assert len(reads) == 4 and sum(slept) == 30


ROOT = Path(__file__).resolve().parent.parent


def test_the_agents_who_act_on_the_label_are_told_of_it():
    """The label is only useful if the lead agent lists and starts these tickets, and the
    worker it starts knows the job is the live step, not new code."""
    lead = " ".join((ROOT / ".claude/skills/lead-agent/SKILL.md").read_text().split())
    assert f'label: "{lso.LABEL}"' in lead
    assert "Owed: <every open ticket labelled `live-step-owed`" in lead
    work = (ROOT / ".claude/skills/work-issue/SKILL.md").read_text()
    assert "`live-step-owed`" in work and "`live-step.md`" in work
    step = (ROOT / ".claude/skills/work-issue/live-step.md").read_text()
    assert f'removeLabels: ["{lso.LABEL}"]' in step
    assert "**Live step owed**" in step and lso.comment(["x"], 1).startswith("**Live step owed.**")


def test_a_ticket_its_worker_left_waiting_is_not_sent_a_worker_every_round():
    """Review of #959: a live-step worker that stops on a wait leaves a marked comment,
    and the lead agent only lists such a ticket until the wait is over."""
    lead = " ".join((ROOT / ".claude/skills/lead-agent/SKILL.md").read_text().split())
    block = lead[lead.index("**First, the merged tickets whose live step is owed**") :]
    block = block[: block.index("Then, for every other ticket")]
    assert "**Its worker left it waiting**: a comment starting `**Live step waits:**`" in block
    assert "never return it to Todo for that alone" in block
    assert block.index("**Its worker left it waiting**") < block.index("**Otherwise**")
    step = " ".join((ROOT / ".claude/skills/work-issue/live-step.md").read_text().split())
    assert "post one comment starting `**Live step waits:**`" in step


def test_workflow_accepts_dispatch_from_merger_and_human_merges():
    """Review of #959: automatic merges dispatch live-step-owed.yml with pr, title and
    branch, while human merges still fire pull_request_target: closed."""
    wf = (ROOT / ".github/workflows/live-step-owed.yml").read_text()
    assert "pull_request_target:" in wf and "types: [closed]" in wf
    assert "workflow_dispatch:" in wf
    for name in ("ticket:", "pr:", "title:", "branch:"):
        assert name in wf
    assert "PR: ${{ github.event.pull_request.number || inputs.pr }}" in wf
    assert "TITLE: ${{ github.event.pull_request.title || inputs.title }}" in wf
    assert "BRANCH: ${{ github.event.pull_request.head.ref || inputs.branch }}" in wf
