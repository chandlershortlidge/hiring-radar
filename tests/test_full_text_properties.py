"""Rules the full-text matcher keeps for every input (HIR-667): a wrong full text is far worse
than none, so nothing that says "another job" may be outvoted by shared words."""

import itertools
from dataclasses import replace

from hypothesis import given, strategies as st

from app import full_text as ft
from tests.test_full_text import CASES, RARITY, posting, thin

MATCHES = ((4064, "safeguards"), (4197, "self"), (2672, "everlaw"), (2578, "samba_ml"))
pair = st.sampled_from(MATCHES)
every = [posting(k) for k in CASES["posting"]]


@given(pair, st.sampled_from(("OpenAI", "Siemens AG", "Some Board", "Metabase")))
def test_never_another_employer(match, company):
    job_id, key = match
    assert not ft.judge(thin(job_id), posting(key, company=company), RARITY).ok


@given(pair, st.integers(1, 9), st.sampled_from((" {}", ", Level {}", " L{}", " (IC{})")))
def test_never_a_level_the_summary_does_not_state(match, level, shape):
    job_id, key = match
    p = posting(key)
    p = replace(p, title=p.title + shape.format(level))
    assert not ft.judge(thin(job_id), p, RARITY).ok


@given(pair, st.integers(50, 900), st.integers(50, 900))
def test_never_other_pay(match, ours, theirs):
    job_id, key = match
    job = thin(job_id)
    job = replace(job, text=f"{job.summary} The salary is ${ours},100.")
    p = posting(key)
    others = ft.pay_figures(p.description_text)
    p = replace(p, description_text=f"{p.description_text} The salary is ${theirs},100.")
    fits = theirs == ours or ours * 1000 + 100 in others
    assert ft.judge(job, p, RARITY).ok is fits


@given(pair, st.integers(0, 1499))
def test_never_a_short_text(match, length):
    job_id, key = match
    p = posting(key)
    p = replace(p, description_text=p.description_text[:length])
    assert not ft.judge(thin(job_id), p, RARITY).ok


@given(st.sampled_from(sorted(CASES["thin"])), st.permutations(range(len(every))))
def test_the_choice_does_not_depend_on_the_order_of_the_results(job_id, order):
    verdicts = [ft.judge(thin(int(job_id)), p, RARITY) for p in every]
    first, _ = ft.choose(verdicts)
    again, _ = ft.choose([verdicts[i] for i in order])
    assert (first and first.posting) == (again and again.posting)


def test_no_thin_job_matches_a_posting_that_is_not_its_own():
    found = {
        (int(i), p.source_job_id)
        for i, p in itertools.product(CASES["thin"], every)
        if ft.judge(thin(int(i)), p, RARITY).ok
    }
    assert found == set(MATCHES)
