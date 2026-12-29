"""Consistency checks across the Golden answer keys (HIR-243).

Open-ended experience floors ("N+ years", "N or more years", "at least N years",
"mindestens N Jahre") are read at N: 0-2 is junior, 3-4 mid, 5+ senior.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GOLDENS_DIR = ROOT / "evals" / "goldens"

# Open-ended 1-2 year floors anchored on year units, with an explicit boundary after `+`.
OPEN_ENDED_1_2_YEARS_RE = re.compile(
    r"\b(?:1|2|one|two|ein|eine|zwei)\s*(?:\+|or\s+more)\s+(?:years?|jahre?n?)\b"
    r"|\b(?:at\s+least|mindestens)\s+(?:1|2|one|two|ein|eine|zwei)\s+(?:years?|jahre?n?)\b",
    re.IGNORECASE,
)

# Lead/mentoring duties override years-based junior inference to senior.
LEAD_OR_MENTOR_RE = re.compile(r"\b(?:lead\w*|mentor\w*)", re.IGNORECASE)


def _matches_open_ended_junior_floor(signal: str) -> bool:
    return bool(OPEN_ENDED_1_2_YEARS_RE.search(signal)) and not bool(
        LEAD_OR_MENTOR_RE.search(signal)
    )


@pytest.mark.parametrize(
    "signal",
    [
        "two or more years work experience",
        "2+ years",
        "1+ year of professional experience",
        "Mindestens zwei Jahre Erfahrung",
        "at least 2 years of experience",
    ],
)
def test_open_ended_junior_floor_pattern_matches(signal: str) -> None:
    assert _matches_open_ended_junior_floor(signal)


@pytest.mark.parametrize(
    "signal",
    [
        "2+ publications",
        "5+ years",
        "2+ years leading a team",
        "2+ years mentoring junior engineers",
        "3-5 years of experience",
    ],
)
def test_open_ended_junior_floor_pattern_excludes(signal: str) -> None:
    assert not _matches_open_ended_junior_floor(signal)


def test_inferred_open_ended_1_2_year_floor_goldens_are_junior() -> None:
    golden_paths = sorted(GOLDENS_DIR.glob("golden_*.json"))
    assert len(golden_paths) >= 134

    matched: list[str] = []
    violations: list[str] = []
    for path in golden_paths:
        data = json.loads(path.read_text())
        if data.get("seniority_basis") != "inferred":
            continue
        signal = data.get("seniority_signal") or ""
        if _matches_open_ended_junior_floor(signal):
            matched.append(path.name)
            if data.get("seniority") != "junior":
                violations.append(
                    f"{path.name}: seniority={data.get('seniority')!r} signal={signal!r}"
                )

    assert matched, "expected at least one golden to match open-ended 1-2 year floor"
    assert not violations, "open-ended 1-2 year floor goldens must be junior:\n" + "\n".join(
        violations
    )


@pytest.mark.parametrize(
    ("golden_id", "expected_split", "expected_phrase", "check_adjudicated"),
    [
        (
            "golden_002",
            "dev",
            "Currently studying or recently completed a degree",
            False,
        ),
        (
            "golden_062",
            "dev",
            "Bachelor, Master’s or PhD graduate or candidate",
            True,
        ),
        (
            "golden_092",
            "dev",
            "Expect to complete a bachelor's or master's degree",
            True,
        ),
        (
            "golden_033",
            "heldout",
            "Open to current undergraduate students",
            True,
        ),
    ],
)
def test_option_a_current_enrolment_degree_goldens_are_null(
    golden_id: str,
    expected_split: str,
    expected_phrase: str,
    check_adjudicated: bool,
) -> None:
    """HIR-571 / HIR-1310 Option (a): roles accepting current students/candidates record no
    completed-degree requirement."""
    data = json.loads((GOLDENS_DIR / f"{golden_id}.json").read_text())
    assert data["split"] == expected_split
    assert expected_phrase in data["job_description"]
    assert data["degree"] is None
    assert data["degree_requirement"] is None
    assert data["degree_or_equivalent"] is False
    assert data["degree_signal"] is None
    assert data["attrs_reviewed"] is True
    if check_adjudicated:
        assert "degree" in (data.get("adjudicated") or [])
        assert "degree" not in (data.get("adjudicated_by_model") or [])
