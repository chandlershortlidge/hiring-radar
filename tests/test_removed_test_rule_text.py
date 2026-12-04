"""HIR-630: no rule file still says a pull request that removes a test waits for Chandler.

Since Chandler's answer of 2026-12-04, a removed or switched-off test that the ticket
explains merges after review and reaches him the same day on "Risky merges"; one the
ticket does not explain is sent back to its author. Any sentence in the agents' rules
that still parks such a PR on him is a leftover.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted((ROOT / ".claude").rglob("*.md")) + [
    ROOT / "AGENTS.md",
    ROOT / ".github" / "pull_request_template.md",
]

ABOUT_A_REMOVED_TEST = re.compile(
    r"remov\w* (?:a |the )?tests?\b|removed tests?\b|skip ?/ ?xfail", re.I
)
# "is asked" as in the old heading "a removed test is asked"; not the section title
# "What Chandler is asked".
WAITS = re.compile(r"\bwaits? for (?:chandler|him)\b|(?<!Chandler )\bis asked\b", re.I)
# Negation right before the verb only: "does not wait for him", "no longer waits".
NEGATED = re.compile(r"\b(?:not|never|no longer)\s+(?:\w+\s+)?(?:waits?|is asked)\b", re.I)


def _clauses(text):
    """Clauses of the text with whitespace flattened, split at . ; : ! ? and line breaks
    between blocks, so a 'waits for him' is judged with the clause it sits in."""
    flat = re.sub(r"\s+", " ", re.sub(r"[*`]", "", text))
    return [c.strip() for c in re.split(r"[.;:!?](?:\s+|$)|\s#+\s", flat) if c.strip()]


def leftovers(text):
    """Clauses that park a removed test on Chandler: the clause says it waits for him (not
    negated) and it, or one of the two clauses before it, is about a removed test."""
    cs = _clauses(text)
    out = []
    for i, c in enumerate(cs):
        if WAITS.search(c) and not NEGATED.search(c):
            if any(ABOUT_A_REMOVED_TEST.search(x) for x in cs[max(0, i - 2) : i + 1]):
                out.append(c)
    return out


def test_the_check_catches_the_old_wording():
    """The four sentences main carried before HIR-630, one per file, are each caught."""
    old = [
        "### The rules gate: a rule change is labelled and told, a removed test is asked\n\n**A PR",
        "skip/xfail marker (HIR-332; the check is red until the block is there). Then this PR waits for Chandler. Do three",
        "`needs-chandler`; he merges it. A PR that removes a test or adds a skip/xfail also waits\nfor him: the reviewer",
        'If this PR removes a test or adds a skip/xfail, the reviewer writes the "Did you authorize\nthese?" '
        "block here and the PR waits for Chandler; you do not write it.",
    ]
    assert [len(leftovers(t)) for t in old] == [1, 1, 1, 1]
    assert leftovers("A PR that removes a test does **not** wait for him (HIR-630).") == []
    assert leftovers('A removed test is not on this list ("What Chandler is asked", below).') == []


def test_no_rule_file_says_a_removed_test_waits_for_chandler():
    found = {
        str(p.relative_to(ROOT)): leftovers(p.read_text(encoding="utf-8"))
        for p in FILES
        if p.exists()
    }
    assert {k: v for k, v in found.items() if v} == {}


def test_the_reviewer_ties_each_removed_test_to_a_ticket_line_and_sends_back_otherwise():
    text = re.sub(
        r"\s+", " ", (ROOT / ".claude" / "agents" / "reviewer.md").read_text(encoding="utf-8")
    )
    assert "which line of the ticket removes that behaviour" in text
    assert "restore the test, or say in the ticket why the behaviour goes" in text
    assert "Never `needs-chandler` for a removed test" in text
