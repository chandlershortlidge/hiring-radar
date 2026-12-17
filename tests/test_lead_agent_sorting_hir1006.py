"""The lead agent reads each ticket's sorting from its labels and names every ticket that waited (HIR-1006).

Before this, a round re-read the whole queue, shortened it itself, and parked tickets it had
not read under a busy area, so most of the queue was never started and never mentioned.
These read the lead agent's instructions as text; no agent is started.
"""

from pathlib import Path

SKILL = (
    Path(__file__).resolve().parent.parent / ".claude" / "skills" / "lead-agent" / "SKILL.md"
).read_text()
AREAS = (
    "web-chart",
    "web-job-list",
    "web-cities",
    "web-other",
    "feeds",
    "extractor",
    "skill-list",
    "dedup",
    "eval",
    "ci",
    "deploy",
    "agents",
    "docs",
)


def test_area_comes_from_the_label():
    assert "Labels first (HIR-1006)" in SKILL
    assert "is its `area`. Copy it" in SKILL


def test_unlabelled_tickets_are_sorted_and_labelled_not_parked():
    assert "**No `area` label**" in SKILL
    assert "Never give an unsorted ticket a busy area" in SKILL
    assert "give it the area of a ticket\n  already under way" not in SKILL


def test_not_ready_tickets_are_left_out_with_their_reason_on_the_ticket():
    assert "`not-ready` → leave the ticket out of `tickets`" in SKILL


def test_the_whole_queue_goes_to_the_script():
    assert "the whole queue, never a shortened list" in SKILL


def test_the_log_names_every_ticket_that_waited():
    waited = next(line for line in SKILL.splitlines() if line.startswith("Waited: <"))
    assert "every other ticket `skipped` in this round" in waited
    assert "a ready ticket that did not start is never left unnamed" in SKILL


def test_every_area_is_still_listed():
    for area in AREAS:
        assert f"`{area}`" in SKILL


def test_the_waited_line_names_parts_held_by_a_ticket_only_waiting():
    """HIR-1020: the picker's `held.waited` sentence leads the Waited line."""
    waited = next(line for line in SKILL.splitlines() if line.startswith("Waited: <"))
    assert waited.startswith("Waited: <the script's `held.waited` sentence first")
    assert "`waited` is not null" in SKILL


def test_the_lead_agent_starts_waiting_dry_runs_and_reports_questions_the_same_round():
    """HIR-1020, Done when 2."""
    assert "## 3a. Do the waiting steps you can do yourself (HIR-1020)" in SKILL
    section = SKILL.split("## 3a.")[1].split("## 4.")[0]
    assert "inputs[apply]=false" in section and "apply=true" in section
    assert "this round's log" in section
    assert 'Put the question under "Needs you" in this\nround\'s log at once' in SKILL
    assert "`worker` and `open_pr`, for every ticket In Progress or In Review" in SKILL


def test_sorting_records_likely_files_without_replacing_the_description():
    """HIR-1027: the likely files are written once, at sorting, and handed to the script."""
    assert "**Likely files (HIR-1027).**" in SKILL
    assert "`patch` `append`" in SKILL
    assert '- `files`: the paths on its "Likely files" line' in SKILL
