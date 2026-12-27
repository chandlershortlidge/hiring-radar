"""Consistency checks on golden seniority labels for open-ended year floors (HIR-243)."""

from __future__ import annotations

import json
import re
from pathlib import Path

GOLDENS_DIR = Path(__file__).resolve().parent.parent / "evals" / "goldens"

LOW_FLOOR_RE = re.compile(
    r"\b(?:1|2|one|two|ein|eine|zwei)\s*\+"
    r"|\b(?:1|2|one|two|ein|eine|zwei)\s+or\s+more\b"
    r"|\bat\s+least\s+(?:1|2|one|two)\b"
    r"|\bmindestens\s+(?:1|2|ein|eine|zwei)\b",
    re.IGNORECASE,
)
LEAD_RE = re.compile(r"\b(?:lead\w*|mentor\w*)\b", re.IGNORECASE)


def _matches_junior_floor(signal: str) -> bool:
    return bool(LOW_FLOOR_RE.search(signal)) and not bool(LEAD_RE.search(signal))


def test_open_ended_one_or_two_year_floor_goldens_are_junior() -> None:
    golden_files = sorted(GOLDENS_DIR.glob("golden_*.json"))
    assert golden_files, f"No golden files found in {GOLDENS_DIR}"

    matched: list[str] = []
    mismatched: list[str] = []
    for path in golden_files:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("seniority_basis") != "inferred":
            continue
        signal = data.get("seniority_signal") or ""
        if _matches_junior_floor(signal):
            matched.append(data["id"])
            if data.get("seniority") != "junior":
                mismatched.append(f"{data['id']}: seniority={data.get('seniority')!r} ({signal!r})")

    assert matched, "Expected at least one inferred golden matching the 1-2 year floor pattern"
    assert not mismatched, "Expected junior for open-ended 1-2 year floors:\n" + "\n".join(
        mismatched
    )


def test_junior_floor_pattern_sanity() -> None:
    assert _matches_junior_floor("two or more years work experience")
    assert _matches_junior_floor("2+ years")
    assert _matches_junior_floor("Mindestens zwei Jahre Erfahrung")
    assert not _matches_junior_floor("5+ years")
    assert not _matches_junior_floor("2+ years leading a team")
