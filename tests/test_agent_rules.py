"""The reviewer's definition must work in a cloud run as well as on the Mac (HIR-151).

Two things stopped every review in the lead agent's first cloud run: the reviewer was
granted the Linear tools under the Mac's name only, and its instructions used `gh pr …`
commands that fail there. These read the rule files as text; no agent is started.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REVIEWER = ROOT / ".claude" / "agents" / "reviewer.md"
RULE_FILES = [
    REVIEWER,
    ROOT / ".claude" / "skills" / "work-issue" / "SKILL.md",
    ROOT / ".claude" / "skills" / "work-issue-orchestrator" / "SKILL.md",
    ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md",
]
# The worker's steps for some runs only, moved out of its SKILL.md (HIR-1138).
WORK_ISSUE_PARTS = [
    ROOT / ".claude" / "skills" / "work-issue" / name
    for name in ("eval-gate.md", "review-and-merge.md", "repair.md", "fix-check.md")
]

LINEAR_PREFIXES = ("mcp__claude_ai_Linear__", "mcp__Linear__")  # the Mac's name, the cloud's
LINEAR_TOOLS = ("get_issue", "list_comments", "save_comment")
BOTH_NAMES = [prefix + tool for prefix in LINEAR_PREFIXES for tool in LINEAR_TOOLS]


def reviewer_tools():
    front = REVIEWER.read_text().split("---")[1]
    line = next(l for l in front.splitlines() if l.startswith("tools:"))
    return [t.strip() for t in line.removeprefix("tools:").split(",")]


@pytest.mark.parametrize("name", BOTH_NAMES)
def test_reviewer_is_granted_each_linear_tool_under_both_names(name):
    assert name in reviewer_tools()


def test_reviewer_can_look_its_linear_tools_up():
    assert "ToolSearch" in reviewer_tools()


def test_reviewer_holds_no_tool_that_edits_an_issue():
    assert not [t for t in reviewer_tools() if t.endswith("save_issue")]


def test_reviewer_loads_both_names_in_one_lookup():
    query = re.search(r"`(select:[^`]+)`", REVIEWER.read_text()).group(1)
    assert sorted(query.removeprefix("select:").split(",")) == sorted(BOTH_NAMES)


@pytest.mark.parametrize(
    "path", RULE_FILES + WORK_ISSUE_PARTS, ids=lambda p: f"{p.parent.name}/{p.name}"
)
def test_no_instruction_runs_a_gh_pr_command(path):
    """`gh pr list/create/edit/merge/checks` fail in a cloud run; `gh api` works in both.

    A line may name those commands to say they fail; it may not carry one with arguments,
    which is what an instruction to run it looks like.
    """
    runs = re.findall(
        r"gh pr (?:list|create|edit|merge|checks|view) +[-<\d][^`\n]*", path.read_text()
    )
    assert runs == []


# --- the small and the big side of Chandler's list (HIR-278) -------------------------------

AGENTS_MD = ROOT / "AGENTS.md"
POINT_AT_THE_LIST = RULE_FILES + [
    ROOT / ".claude" / "agents" / "decider.md",
    ROOT / ".claude" / "agents" / "senior.md",
    ROOT / ".github" / "pull_request_template.md",
]


def the_list():
    """The six numbered items under AGENTS.md "What Chandler is asked", by number."""
    section = (
        AGENTS_MD.read_text().split("### What Chandler is asked")[1].split("**Small calls:")[0]
    )
    items = re.split(r"^(\d)\. \*\*", section, flags=re.M)[1:]
    return {int(n): " ".join(text.split()) for n, text in zip(items[::2], items[1::2])}


def test_the_one_list_has_six_items_each_with_a_big_side():
    items = the_list()
    assert sorted(items) == [1, 2, 3, 4, 5, 6]
    assert all("big" in text for text in items.values())


def test_the_score_and_the_agents_own_rules_have_no_small_side():
    items = the_list()
    assert "nothing small" in items[2] and "labelling guide" in items[2]
    assert "nothing small" in items[6]
    assert all("*Small:*" in items[n] for n in (1, 3, 4, 5))


def test_the_small_side_keeps_the_tickets_limits():
    items = the_list()
    assert "up to 5 stored jobs" in items[4] and "copy of the database" in items[4]
    assert "last night's backup" in items[4] and "deleting stored jobs, at any count" in items[4]
    # HIR-574: any count, but only through the checked repair workflow; deleting stays big.
    assert "at any count through the repair workflow" in items[4]
    assert "up to €10 a week that he can switch off" in items[5]


@pytest.mark.parametrize("path", POINT_AT_THE_LIST, ids=lambda p: p.parent.name + "/" + p.name)
def test_every_agent_and_skill_points_at_the_list_and_keeps_no_copy(path):
    text = " ".join(path.read_text().split())
    assert "What Chandler is asked" in text and "small" in text.lower()
    # The limits live in AGENTS.md only: a second copy is one that drifts.
    assert "5 stored jobs" not in text and "€10 a week" not in text


# --- the big side comes in two kinds: to think about, to approve (HIR-297) -----------------


def the_two_kinds():
    """AGENTS.md's paragraph block on the two kinds of big call, as one line of text."""
    section = (
        AGENTS_MD.read_text()
        .split("**Big calls come in two kinds")[1]
        .split("How the list is used:")[0]
    )
    return " ".join(section.split())


def test_the_list_says_what_he_thinks_through_and_what_he_only_approves():
    text = the_two_kinds()
    for skill in (
        "how quality is measured",
        "the model and its instructions",
        "cost engineering",
        "how the system is designed",
        "data-science work on the collected data",
    ):
        assert skill in text, skill
    for chore in (
        "launch chores (domain, legal pages, analytics)",
        "deleting stored data",
        "changes to the agents' own rules",
    ):
        assert chore in text, chore


def test_a_recommendation_to_approve_is_three_fixed_lines():
    text = the_two_kinds()
    assert "> **Recommend:**" in text and "> **What it is:**" in text and "> **Why:**" in text
    assert "three lines at most" in text and "No options list" in text
    assert "If it cannot be said in those three lines, it is not ready to ask." in text


def test_a_question_to_think_about_says_what_he_would_learn():
    assert "**What you would learn**" in the_two_kinds()


def test_the_senior_agent_says_the_kind_and_doubt_never_costs_his_thinking_time():
    text = the_two_kinds()
    assert "The **senior agent**" in text
    assert "When unsure whether a call teaches a career skill, it is to approve" in text
    assert (
        "Anything about how quality is measured is always to think about, never downgraded." in text
    )


def test_the_split_puts_nothing_on_the_list_and_takes_nothing_off_it():
    # HIR-297's "Out of scope": what is small does not change. Which big calls still wait
    # for him is HIR-315's, below.
    text = the_two_kinds()
    assert "puts nothing on the list and takes nothing off it" in text
    assert "no big call is decided without his yes" not in text


# --- a recommendation to approve is decided, not asked (HIR-315) ---------------------------


def decided_not_asked():
    """AGENTS.md's block on which big calls are decided for him, as one line of text."""
    section = AGENTS_MD.read_text().split("**A recommendation to approve is decided, not asked")[1]
    return " ".join(section.split("How the list is used:")[0].split())


def test_a_recommendation_is_decided_by_the_senior_agent_and_reported_with_its_undo():
    text = decided_not_asked()
    assert "**To approve → decided.** The senior agent takes its own written recommendation" in text
    assert "**Decided for you**" in text and "He reverses it by replying on the ticket." in text
    assert "No @mention, no `needs-chandler`, no `attended` label." in text
    assert "never the worker that asked, the decider, the reviewer or the lead agent" in text


def test_a_question_to_think_about_is_his_for_24_hours_and_there_is_no_one_a_week_limit():
    # HIR-826: 24 hours, not a week, counted from when it was first put to him.
    text = decided_not_asked()
    assert "no limit of one question a week" in text
    assert "talks it through with Claude by voice" in text
    assert "24 hours have passed with no" in text and "seven days" not in text
    assert "One never put to him is never decided this way" in text
    # The number in the rule is the number in the code.
    assert "\nTHINK_HOURS = 24\n" in (ROOT / "scripts" / "lead_pick.py").read_text()


def test_money_stored_data_and_how_quality_is_measured_keep_their_safety():
    text = decided_not_asked()
    assert "a spend on the big side of item 5, or any real money outside the day's" in text
    assert "however long it waits" in text  # HIR-826
    assert "*deleting stored jobs* waits for his yes" in text
    assert "*a ticket labelled `hands-on`*" in text
    assert "the trial on a copy of the database, last night's backup" in text
    assert "nobody is asked and nothing is changed" in text
    assert "the reason goes into the decisions log in the same pull request" in text


def test_what_only_he_can_do_goes_under_yours_this_week_at_most_three():
    text = decided_not_asked()
    assert "**Yours this week**" in text and "at most three; the rest wait" in text
    for action in (
        "A merge that one of the two path stops requires from him",
        "a credential, account, payment or setting only he can change",
        "work that has to run by hand on his Mac or the server",
    ):
        assert action in text, action
    # HIR-610: a rule change is no longer one of them.
    assert "A pull request that changes the agents' own rules is not one of them" in text


@pytest.mark.parametrize(
    "name",
    [
        ".claude/agents/senior.md",
        ".claude/agents/decider.md",
        ".claude/agents/reviewer.md",
        ".claude/skills/work-issue/SKILL.md",
        ".claude/skills/work-issue-orchestrator/SKILL.md",
        ".claude/skills/lead-agent/SKILL.md",
        ".github/pull_request_template.md",
    ],
)
def test_every_agent_and_skill_points_at_that_paragraph(name):
    text = " ".join((ROOT / name).read_text().split())
    assert "A recommendation to approve is decided, not asked" in text


def test_the_senior_agent_decides_and_the_lead_agent_only_hands_over():
    senior = " ".join((ROOT / ".claude" / "agents" / "senior.md").read_text().split())
    assert "do not ask: reply **DECISION:**" in senior and "**DECIDED FOR YOU:**" in senior
    assert "Money above his limit is never yours: TO APPROVE." in senior
    lead = " ".join((ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md").read_text().split())
    assert "`monday_decisions.decide`" in lead and "Hand the ticket to the `senior` agent" in lead
    assert "You never decide one yourself" in lead
    reviewer = " ".join(REVIEWER.read_text().split())
    assert "**Recommendations decided for him**" in reviewer
    assert "One of the two path stops in the diff is still CHANDLER" in reviewer


def test_monday_and_the_speed_limit_are_written_where_the_list_is():
    text = " ".join(AGENTS_MD.read_text().split())
    assert (
        "**To think about**, at most 3 a week" in text and "**To approve**, the rest of the" in text
    )
    assert "Only the to-think-about pile slows the lead agent down." in text
    assert "Recommendations waiting for his yes do not count" in text


@pytest.mark.parametrize("path", POINT_AT_THE_LIST, ids=lambda p: p.parent.name + "/" + p.name)
def test_every_agent_and_skill_knows_the_two_kinds_and_keeps_no_copy_of_the_career_list(path):
    text = " ".join(path.read_text().split())
    assert "to approve" in text.lower() and "to think about" in text.lower()
    assert "Big calls come in two kinds" in text
    # What counts as a career skill is written in AGENTS.md only.
    assert "data-science work" not in text and "cost engineering" not in text


def test_a_rules_pull_request_needs_no_approval_lines_but_a_path_stop_does():
    # HIR-610: the three lines to approve are for the two path stops only.
    gate = " ".join(
        AGENTS_MD.read_text().split("### The rules gate")[1].split("### Undoing a merge")[0].split()
    )
    assert "merges after review like any other PR" in gate and "`rule-change`" in gate
    assert "No approval lines, no block in the description, no `needs-chandler`" in gate
    reviewer = " ".join(REVIEWER.read_text().split())
    assert "No three approval lines are needed for a rule file" in reviewer
    # HIR-656: a path stop's three lines go on the ticket, before any PR, unless the
    # ticket already carries his approval; then the reviewer quotes the Authorized line.
    assert "**The two path stops**" in reviewer and "the three lines to approve" in reviewer
    assert "**Approved ahead**" in reviewer and "`approved`" in reviewer
    agents = " ".join(AGENTS_MD.read_text().split())
    assert "**Chandler approves ahead, never at merge**" in agents
    assert "No PR is opened to wait on `needs-chandler` for his merge" in agents
    template = (ROOT / ".github" / "pull_request_template.md").read_text()
    assert "**Recommend:**" in template and "**What it is:**" in template and "**Why:**" in template
    assert "do not open the PR: ask on the ticket first" in template


def test_the_senior_agent_has_a_reply_for_each_kind():
    senior = " ".join((ROOT / ".claude" / "agents" / "senior.md").read_text().split())
    assert "**TO APPROVE:**" in senior and "**TO THINK ABOUT:**" in senior
    assert "**What you would learn:**" in senior
    decider = " ".join((ROOT / ".claude" / "agents" / "decider.md").read_text().split())
    assert "You do not say which" in decider


# --- a reviewer that cannot open the ticket (HIR-306) --------------------------------------

ORCHESTRATOR = ROOT / ".claude" / "skills" / "work-issue-orchestrator" / "SKILL.md"
LEAD = ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md"
WORK_ISSUE = ROOT / ".claude" / "skills" / "work-issue" / "SKILL.md"
REVIEW_AND_MERGE = ROOT / ".claude" / "skills" / "work-issue" / "review-and-merge.md"
REPAIR = ROOT / ".claude" / "skills" / "work-issue" / "repair.md"
NO_REVIEW_COMMENT = "**Review: could not reach the ticket**"
HANDOVER_LINE = "word for word, opened by the session that started this reviewer:"


def flat(path):
    return " ".join(path.read_text().split())


def test_a_reviewer_without_the_ticket_labels_nothing_and_says_no_ticket():
    """On 14 Nov two reviewers had no Linear tools and the first labelled the PR
    needs-chandler; it waited eleven hours for nothing but a second try."""
    reviewer = flat(REVIEWER)
    case = reviewer.split("**It does not.**")[1].split("**When you do have the tools")[0]
    assert "Add **no label**" in case
    assert NO_REVIEW_COMMENT in case
    assert "`NO TICKET`" in case
    # Only the third such comment on one PR reaches Chandler, and without an @mention.
    assert "already carries two comments" in case and "**no @mention**" in case


def test_a_missing_ticket_is_still_never_permission_to_merge():
    reviewer = flat(REVIEWER)
    assert "A ticket you cannot read is never permission to merge" in reviewer
    assert "Do not fall back to the issue text quoted in the PR body" in reviewer


def test_the_reviewer_prefers_its_own_reading_and_says_when_the_ticket_was_handed_over():
    reviewer = flat(REVIEWER)
    assert HANDOVER_LINE in reviewer
    assert "When you do have the tools, you use them, and ignore any handed-over block" in reviewer
    assert "The reviewer could not open the ticket itself" in reviewer


def test_the_orchestrator_hands_over_the_ticket_and_the_author_never_does():
    orchestrator = flat(ORCHESTRATOR)
    assert HANDOVER_LINE in orchestrator
    assert "Copy, never summarise" in orchestrator
    assert "A worker never hands over the ticket for its own PR" in orchestrator
    worker = (
        flat(REVIEW_AND_MERGE).split("- **`NO TICKET`**")[1].split("If you cannot get this far")[0]
    )
    assert "You never hand it the ticket's text" in worker
    assert "add no label" in worker
    # The block is written once; the lead agent points at it.
    for path in (LEAD, WORK_ISSUE, REVIEW_AND_MERGE):
        assert HANDOVER_LINE not in flat(path), path


def test_the_next_run_reviews_it_again_whatever_its_label():
    lead = flat(LEAD)
    case = lead.split(f"Every review comment on it starts `{NO_REVIEW_COMMENT}`")[1]
    case = case.split("- **`needs-chandler`**, any other")[0]
    assert "Whatever its labels, and stuck or not" in case
    assert "you still never change that label yourself" in case
    # No review took place, so it does not count towards "failed twice".
    assert "that is not `failed`" in lead


# --- HIR-608: the pause switch is the first step of every unattended session ---------------


@pytest.mark.parametrize(
    "name, heading",
    [
        (".claude/skills/lead-agent/SKILL.md", "## 0. Can this run work at all?"),
        (".claude/skills/work-issue-orchestrator/SKILL.md", "## 1. Pick"),
    ],
)
def test_the_pause_check_is_the_first_thing_each_unattended_skill_does(name, heading):
    text = (ROOT / name).read_text()
    first = text.split(heading, 1)[1].split("\n## ", 1)[0]
    first = " ".join(first.split())
    pause = first.index("**AGENTS PAUSED**")
    # The pause check comes before any pick, state read or worker start in that step.
    for later in (
        "Lead agent log**. If there is none",
        "state Todo, no open blockers",
        "`gh api user",
    ):
        if later in first:
            assert pause < first.index(later), (name, later)
    assert "Agents are paused (AGENTS PAUSED is open); nothing started" in first
    assert "Pausing the agents" in first


def test_the_lead_agent_still_logs_the_paused_line():
    text = " ".join((ROOT / ".claude" / "skills" / "lead-agent" / "SKILL.md").read_text().split())
    assert "write that one line as this run's comment on the **Lead agent log** issue" in text


def test_a_repair_that_cannot_ask_the_senior_agent_hands_the_question_to_the_lead_agent():
    """HIR-401: a repair worker started by a lead agent run cannot start the senior agent;
    the lead agent carries the question and the answer, both unchanged, and decides
    nothing."""
    work = " ".join(REPAIR.read_text().split())
    assert "**When you cannot start the senior agent**" in work
    assert "scripts/collision.py --for-senior" in work and "Reply `ASK SENIOR`" in work
    assert "Do not settle the file yourself." in work
    assert "**When your prompt carries the senior agent's reply**" in work
    assert "never ask a second time in the same run" in work
    lead = " ".join(LEAD.read_text().split())
    assert "**`ASK SENIOR`**" in lead
    assert "`Senior agent's reply:`, and the senior agent's reply unchanged" in lead
    assert "You judge neither the question nor the answer." in lead
    assert "A second `ASK SENIOR` for the same pull request in one run → result `failed`" in lead
    assert "Resolve a collision yourself, or tell a repair worker how to." in lead
    agents = " ".join(AGENTS_MD.read_text().split())
    assert "The lead agent still decides nothing about the collision." in agents


# --- HIR-1138: the steps only some runs need live in their own files ----------------------


def test_the_worker_file_stays_small():
    assert len(WORK_ISSUE.read_bytes()) < 26_000


def test_a_repair_or_fix_check_worker_is_sent_to_its_file_before_anything_else():
    top = " ".join(WORK_ISSUE.read_text().split("## 0.")[0].split())
    assert "Read `repair.md` in this folder first" in top
    assert "Read `fix-check.md` in this folder first" in top


def test_a_change_to_the_extractor_still_runs_the_eval_before_the_pr():
    text = " ".join(WORK_ISSUE.read_text().split())
    gate = text.split("## 3a. The eval gate")[1].split("## 4. Verify")[0]
    assert "`app/extract.py` or `taxonomy/skills.json`" in gate
    assert "read `eval-gate.md` in this folder and do it before you open the PR" in gate


@pytest.mark.parametrize("path", WORK_ISSUE_PARTS, ids=lambda p: p.name)
def test_each_moved_part_is_named_in_the_worker_file(path):
    assert f"`{path.name}`" in WORK_ISSUE.read_text()
    assert path.read_text().startswith("## ")


def test_a_re_review_of_a_behind_pr_starts_the_merger_and_never_updates_the_branch():
    # HIR-1100: a re-review adds a `review-passed` label the PR already has, which fires no
    # event, so the reviewer must start the merger itself; and it must never update the
    # branch, which would jump the merger's line.
    text = REVIEWER.read_text()
    start = text.index("**Anything else → no merge command")
    bullet = text[start : text.index("   - **", start + 1)]
    assert "merge-reviewed.yml/dispatches" in bullet
    assert "inputs[pr]=<n>" in bullet
    assert "update-branch" not in text
