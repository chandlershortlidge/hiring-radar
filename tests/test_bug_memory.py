"""The bug-memory case files stay complete and indexed (HIR-1038)."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "bug-memory"
CASES = sorted((ROOT / "cases").glob("*.md"))

FRONT_MATTER = [
    "id",
    "introduced_in",
    "found_in",
    "found_by",
    "missed_by_runs",
    "area",
    "category",
    "severity",
    "files",
    "detectable_from_diff",
]
SECTIONS = [
    "What happened",
    "Root cause",
    "Signal",
    "Minimal diff",
    "Generalizes to",
    "Does not apply to",
    "How it was found",
]
HOW = ("Visible in the diff", "Needs the running app", "Needs the data")
EXPECTED_IDS = {
    "HIR-154",
    "HIR-233",
    "HIR-236",
    "HIR-238",
    "HIR-293",
    "HIR-393",
    "HIR-484",
    "HIR-485",
    "HIR-615",
    "HIR-642",
    "HIR-659",
    "HIR-625",
    "HIR-628",
    "HIR-643",
    "HIR-786",
    "HIR-717",
    "HIR-783",
    "HIR-814",
}
HARD_FROM_DIFF = {"HIR-154", "HIR-484", "HIR-615", "HIR-717"}
MAX_LINES = 50
SKETCH_LINES = (2, 15)  # the range bug-memory/README.md gives for a minimal diff (HIR-1107)


def split(path):
    text = path.read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    assert m, f"{path.name}: no front matter"
    fields = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in fields.items()}, m.group(2)


def section(body, name):
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", body, re.S | re.M)
    return m.group(1).strip() if m else None


def test_the_18_cases_exist():
    ids = {split(p)[0]["id"] for p in CASES}
    assert EXPECTED_IDS <= ids, f"missing: {sorted(EXPECTED_IDS - ids)}"


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.name)
def test_case_file_is_complete(path):
    fields, body = split(path)
    for key in FRONT_MATTER:
        assert fields.get(key), f"{path.name}: front matter lacks '{key}'"
    assert fields["detectable_from_diff"] in ("yes", "no", "unsure")
    assert fields["severity"] in ("high", "medium", "low")
    assert fields["id"].lower() in path.name, f"{path.name}: file name lacks the bug id"
    for name in SECTIONS:
        assert section(body, name), f"{path.name}: section '{name}' is missing or empty"
    assert section(body, "How it was found").startswith(HOW), (
        f"{path.name}: 'How it was found' must start with one of {HOW}"
    )
    assert len(path.read_text().splitlines()) <= MAX_LINES, f"{path.name}: longer than one screen"


def sketch_lines(body):
    m = re.search(r"^```diff\n(.*?)^```", section(body, "Minimal diff") or "", re.S | re.M)
    return len(m.group(1).splitlines()) if m else 0


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.name)
def test_minimal_diff_length_matches_the_readme(path):
    low, high = SKETCH_LINES
    assert f"{low} to {high} lines" in (ROOT / "README.md").read_text(), (
        "README states another range"
    )
    n = sketch_lines(split(path)[1])
    assert low <= n <= high, f"{path.name}: minimal diff has {n} lines, not {low} to {high}"


def test_the_four_hard_cases_stay_marked():
    # A subset, not equality: a new case may be marked `no` too (HIR-1107).
    hard = {split(p)[0]["id"] for p in CASES if split(p)[0]["detectable_from_diff"] == "no"}
    assert HARD_FROM_DIFF <= hard, f"no longer marked `no`: {sorted(HARD_FROM_DIFF - hard)}"


def test_index_lists_every_case():
    index = (ROOT / "INDEX.md").read_text()
    rows = [line for line in index.splitlines() if line.startswith("| HIR-")]
    for path in CASES:
        fields, _ = split(path)
        assert f"({'cases/' + path.name})" in index, f"{path.name} is not in INDEX.md"
        assert any(line.startswith(f"| {fields['id']} |") for line in rows), (
            f"{fields['id']} has no row in INDEX.md"
        )
    assert len(rows) == len(CASES), "INDEX.md has a row without a case file, or a duplicate"


def test_folders_are_defined():
    for rel in (
        "README.md",
        "false-positives/README.md",
        "playbook/by-category",
        "playbook/by-area",
    ):
        assert (ROOT / rel).exists(), f"bug-memory/{rel} is missing"


DRAFTS = sorted((ROOT / "drafts").glob("*.md"))
DRAFTS = [p for p in DRAFTS if p.name != "README.md"]


@pytest.mark.parametrize("path", DRAFTS, ids=lambda p: p.name)
def test_draft_has_the_front_matter(path):
    """A draft (HIR-1039) may say "to complete", but every field is there to fill in."""
    fields, _ = split(path)
    for key in FRONT_MATTER:
        assert key in fields, f"{path.name}: front matter lacks '{key}'"
    assert fields["id"].lower() in path.name
