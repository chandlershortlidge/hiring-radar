"""The fit logic in Python gives the browser's answers (HIR-435).

tests/fixtures/fit_cases.json holds profiles, jobs and what web/src/profile.js answers for
each; web/src/fitCases.test.js checks the browser against the same file. So a change to
fit, gates or ranking on one side fails the other side's tests until both agree."""

import json
from pathlib import Path

import pytest

from app import fit as F

CASES = json.loads((Path(__file__).parent / "fixtures" / "fit_cases.json").read_text())
JOBS = CASES["jobs"]
BY_ID = {str(j["id"]): j for j in JOBS}
PROFILES = list(CASES["expected"])


def same(a, b):
    """Equal, with scores compared to 1e-12: the two languages do the same float steps."""
    if isinstance(a, float) or isinstance(b, float):
        return a == pytest.approx(b, abs=1e-12)
    return a == b


def test_the_fixture_covers_every_case_the_tool_relies_on():
    # Guards against the file being cut down to cases that agree trivially.
    assert len(JOBS) >= 20 and len(PROFILES) >= 4
    assert CASES["fit_days"] == F.FIT_DAYS


@pytest.mark.parametrize("name", PROFILES)
def test_fit_matches_the_browser(name):
    profile, expected = CASES["profiles"][name], CASES["expected"][name]
    for jid, want in expected["fit"].items():
        got = F.fit(profile, BY_ID[jid], CASES["demand"])
        assert got.keys() == want.keys(), jid
        for k in want:
            assert same(got[k], want[k]), (name, jid, k, got[k], want[k])


@pytest.mark.parametrize("name", PROFILES)
def test_missing_keeps_arrival_order_without_demand(name):
    profile = CASES["profiles"][name]
    for jid, want in CASES["expected"][name]["fit_without_demand_missing"].items():
        assert F.fit(profile, BY_ID[jid])["missing"] == want, jid


@pytest.mark.parametrize("name", PROFILES)
def test_gates_and_met_skills_match_the_browser(name):
    profile, expected = CASES["profiles"][name], CASES["expected"][name]
    for jid, job in BY_ID.items():
        assert F.gates(profile, job) == expected["gates"][jid], jid
        assert sorted(F.met_skills(profile, job)) == expected["met_skills"][jid], jid


@pytest.mark.parametrize("name", PROFILES)
def test_ranking_matches_the_browser(name):
    profile, expected = CASES["profiles"][name], CASES["expected"][name]
    assert [j["id"] for j in F.rank_jobs(profile, JOBS, CASES["demand"])] == expected["order"]
    recent = F.recent_jobs(JOBS, CASES["now"])
    assert [j["id"] for j in F.rank_jobs(profile, recent, CASES["demand"])] == expected[
        "order_recent"
    ]


@pytest.mark.parametrize("name", PROFILES)
def test_is_match_matches_the_browser(name):
    profile = CASES["profiles"][name]
    assert [j["id"] for j in JOBS if F.is_match(profile, j)] == CASES["expected"][name]["matches"]


def test_job_seniority_and_recent_jobs_match_the_browser():
    assert {str(j["id"]): F.job_seniority(j) for j in JOBS} == CASES["job_seniority"]
    assert [j["id"] for j in F.recent_jobs(JOBS, CASES["now"])] == CASES["recent"]


# The cases the fixture is built around, checked by hand so the file cannot drift into
# agreeing on wrong answers.


def test_hand_checked_cases():
    mid = CASES["profiles"]["mid_python_rag"]
    assert F.job_seniority(BY_ID["9"]) is None  # "Junior Lead": both words, so silent
    assert F.job_seniority(BY_ID["10"]) == "mid"  # the stored level beats "Lead" in the title
    assert F.job_seniority(BY_ID["19"]) is None  # "Internal" is not "intern"
    assert F.gates(mid, BY_ID["7"]) == []  # degree with "or equivalent" never gates
    assert F.gates(mid, BY_ID["6"]) == ["degree"]
    assert F.fit(mid, BY_ID["2"])["rank_score"] == pytest.approx(0.1500, abs=1e-4)  # 2/2 as 2 of 4
    assert F.fit(mid, BY_ID["11"])["total"] == 2  # a group of alternatives is one requirement
    blank = CASES["profiles"]["blank"]
    assert F.fit(blank, BY_ID["15"])["rank_score"] == 0.0  # exactly 0, not float noise (HIR-333)
    assert F.fit(blank, BY_ID["13"])["score"] is None  # no required skill: unknown, not 0
    ids = [j["id"] for j in F.recent_jobs(JOBS, CASES["now"])]
    assert (
        19 in ids and 20 not in ids and 21 not in ids
    )  # 30 days in, 30 days + 1 hour out, no date out


def test_the_assistant_orders_like_the_site_best_match_list():
    """HIR-916: the site orders by the match percentage it prints, ties newest first, and
    a failed hard ask does not push a job down. The assistant tool used the older order
    (gated jobs last, then a cautious score) and gave D, B, C, A where the site gives
    C, A, D, B."""
    skills = [f"s{i}" for i in range(14)]
    profile = {
        "skills": skills,
        "seniority": "",
        "german": False,
        "production": False,
        "degree": "",
    }

    def job(jid, covered, total, german=None):
        req = skills[:covered] + [f"x{jid}{i}" for i in range(total - covered)]
        return {
            "id": jid,
            "title": "AI Engineer",
            "first_seen": "2026-10-10T12:00:00Z",
            "required_skills": req,
            "german": german,
        }

    jobs = [job("A", 14, 15, german="required"), job("B", 11, 15), job("C", 2, 2), job("D", 10, 12)]
    assert F.gates(profile, jobs[0]) == ["german"]
    assert [j["id"] for j in F.rank_jobs(profile, jobs)] == ["C", "A", "D", "B"]


def test_ties_go_newest_first_and_jobs_with_no_match_last():
    profile = {"skills": ["python"]}
    older = {"id": 1, "first_seen": "2026-10-01T00:00:00Z", "required_skills": ["python", "go"]}
    newer = {"id": 2, "first_seen": "2026-10-02T00:00:00Z", "required_skills": ["python", "rust"]}
    none = {"id": 3, "first_seen": "2026-10-09T00:00:00Z", "required_skills": ["go"]}
    unread = {
        "id": 4,
        "first_seen": "2026-10-03T00:00:00Z",
        "required_skills": ["python"],
        "read": False,
    }
    assert [j["id"] for j in F.rank_jobs(profile, [older, none, unread, newer])] == [2, 1, 3, 4]


def test_no_profile_means_no_fit_and_no_reordering():
    assert F.fit(None, JOBS[0]) is None
    assert F.rank_jobs(None, JOBS) is JOBS
    assert F.gates(None, JOBS[3]) == []


# HIR-660: a skill meets every skill above it in the skill list, and a lone skill every
# member of a group falls under is folded into that group. The jobs are the ones the persona
# walk-throughs of 6 Dec found; web/src/fitCases.test.js checks the browser on the same cases.

ANOTHER = CASES["under_another_name"]
ANOTHER_JOBS = {str(j["id"]): j for j in ANOTHER["jobs"]}


@pytest.mark.parametrize("name", list(ANOTHER["expected"]))
def test_skills_under_another_name_match_the_browser(name):
    profile, expected = ANOTHER["profiles"][name], ANOTHER["expected"][name]
    for jid, job in ANOTHER_JOBS.items():
        got = F.fit(profile, job)
        assert got.keys() == expected["fit"][jid].keys(), jid
        for k, want in expected["fit"][jid].items():
            assert same(got[k], want), (name, jid, k, got[k], want)
        assert sorted(F.met_skills(profile, job)) == expected["met_skills"][jid], jid


def test_the_fixture_hierarchy_is_the_skill_lists():
    from app.taxonomy import Taxonomy

    tax = Taxonomy.load()
    for profile in ANOTHER["profiles"].values():
        for sid, above in (profile.get("parents") or {}).items():
            assert list(tax.skills[sid].parents) == above, sid
    # The match climbs the list as the taxonomy does: parents of parents included.
    served = [{"id": s.id, "parents": list(s.parents)} for s in tax.skills.values()]
    for sid in tax.skills:
        seen = F.have_skills(F.with_parents({"skills": [sid]}, served))
        assert seen == {sid} | tax.ancestors(sid), sid


def test_simon_kucher_aws_meets_cloud_and_cloud_is_not_counted_twice():
    f = F.fit(ANOTHER["profiles"]["daniel"], ANOTHER_JOBS["101"])
    assert "cloud" not in f["missing"] and f["total"] == 3  # python, llms, "AWS or Azure"
    before = F.fit(ANOTHER["profiles"]["daniel_without_hierarchy"], ANOTHER_JOBS["101"])
    assert "cloud" in before["missing"] and before["total"] == 4
    # Lena has neither: the cloud ask is missing once, as the group, not twice.
    lena = F.fit(ANOTHER["profiles"]["lena"], ANOTHER_JOBS["101"])
    assert lena["missing"] == ["llms", ["aws", "azure"]]


def test_pta_postgresql_meets_sql_and_aws_meets_cloud():
    f = F.fit(ANOTHER["profiles"]["daniel"], ANOTHER_JOBS["102"])
    assert f["missing"] == [] and f["covered"] == f["total"] == 3


def test_reply_machine_learning_meets_ai_ml():
    f = F.fit(ANOTHER["profiles"]["lena"], ANOTHER_JOBS["103"])
    assert f["missing"] == [] and f["covered"] == 2


def test_a_group_with_one_member_outside_cloud_keeps_cloud_as_its_own_ask():
    # "AWS or Python": meeting it with Python does not meet Cloud, so Cloud is not folded.
    lena = F.fit(ANOTHER["profiles"]["lena"], ANOTHER_JOBS["104"])
    assert lena["missing"] == ["cloud"] and lena["total"] == 2


def test_llms_next_to_langchain_or_llamaindex_stays_its_own_ask():
    # LLMs is two steps above both: a posting naming it asks it separately.
    f = F.fit(ANOTHER["profiles"]["daniel"], ANOTHER_JOBS["105"])
    assert f["total"] == 2 and f["missing"] == ["llms", ["langchain", "llamaindex"]]


def test_the_saved_profile_is_left_as_it_was():
    saved = {"skills": ["aws"]}
    seen = F.with_parents(saved, [{"id": "aws", "parents": ["cloud"]}, {"id": "cloud"}])
    assert seen["parents"] == {"aws": ["cloud"]} and "parents" not in saved
    assert F.have_skills(seen) == {"aws", "cloud"} and F.have_skills(saved) == {"aws"}
