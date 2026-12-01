"""Rules the job-fit numbers must keep for every count (HIR-494).

Best fit ranked a job listing 2 skills, both covered, as a perfect match (HIR-154), and
"few skills listed" showed on jobs with 6 required skills (HIR-161). The browser's copy of
these rules has its own property tests (web/src/profile.property.test.js); these hold the
Python copy, which the assistant tools rank by, to the same rules.
"""

import pytest
from hypothesis import given, strategies as st

from app import fit

total = st.integers(1, 200)


@given(st.integers(0, 200))
def test_few_skills_listed_means_one_to_three(n):
    assert fit.are_job_skills_thinly_listed(n) == (1 <= n < fit.SKILLS_FLOOR)


@pytest.mark.xfail(strict=True, reason="HIR-513: 0 of 15 covered scores a hair below zero "
                   "(-2e-17); the browser's copy returns exactly 0")
@given(total, st.data())
def test_scores_stay_between_0_and_1(n, data):
    covered = data.draw(st.integers(0, n))
    for score in (fit.confidence_adjusted_score(covered, n), fit.skills_rank_scorer(covered, n)):
        assert 0.0 <= score <= 1.0


@given(total, total)
def test_a_full_match_on_more_skills_never_ranks_below_one_on_fewer(a, b):
    """All of 2 covered is weaker evidence than all of 10 covered, never stronger."""
    small, big = sorted((a, b))
    assert fit.skills_rank_scorer(small, small) <= fit.skills_rank_scorer(big, big)
    assert fit.confidence_adjusted_score(small, small) <= fit.confidence_adjusted_score(big, big)


@given(total, st.data())
def test_covering_one_more_skill_never_lowers_the_score(n, data):
    covered = data.draw(st.integers(0, n - 1))
    assert fit.skills_rank_scorer(covered, n) <= fit.skills_rank_scorer(covered + 1, n)
