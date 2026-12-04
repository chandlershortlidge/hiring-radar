"""The real-postings comparison on pull requests (HIR-365): which PRs it runs for, the fixed
sample, the two sides, and the plain-words comment. No network, and the model is faked."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import extract as ex
from app import fit, ingest
from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rd = _load("real_diff")
side = _load("real_diff_side")

NOW = "2026-12-03T08:00:00+00:00"
PROFILES = json.loads((ROOT / "config" / "real_diff_profiles.json").read_text())


def job(i, title="AI Engineer", city="Berlin", **kw):
    row = {
        "id": i,
        "company": f"Co{i}",
        "title": title,
        "city": city,
        "family": "ai-engineer",
        "seniority": None,
        "read": True,
        "too_short": False,
        "legacy": False,
        "first_seen": "2026-12-01T00:00:00+00:00",
        "last_seen": "2026-12-02T00:00:00+00:00",
        "required_skills": ["python"],
        "nice_skills": [],
        "required_groups": [],
        "german": None,
        "production": None,
        "degree": None,
        "degree_requirement": None,
        "degree_or_equivalent": False,
    }
    row.update(kw)
    return row


# --- which pull requests it runs for ------------------------------------------------


@pytest.mark.parametrize(
    "path,expected",
    [
        ("app/extract.py", {"reading"}),
        ("taxonomy/skills.json", {"reading"}),
        ("app/ingest.py", {"track"}),
        ("app/scope.py", {"track"}),
        ("app/fit.py", {"ranking"}),
        ("web/src/profile.js", {"ranking"}),
        ("scripts/real_diff.py", {"track", "ranking"}),
        ("app/queries.py", set()),
        ("README.md", set()),
    ],
)
def test_areas_follow_the_changed_files(path, expected):
    assert rd.areas([("modified", path)]) == expected


def test_a_pr_touching_none_of_the_areas_writes_nothing(tmp_path):
    changes = tmp_path / "changes.txt"
    changes.write_text("modified\tapp/queries.py\nadded\tdocs/x.md\n")
    out = tmp_path / "out"
    assert (
        rd.main(
            [
                "--changes",
                str(changes),
                "--base",
                ".",
                "--head",
                ".",
                "--store",
                str(tmp_path / "s"),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert not out.exists()


# --- the fixed sample ---------------------------------------------------------------


def test_sample_is_seeded_spread_over_cities_and_skips_unreadable_jobs():
    jobs = (
        [job(i, city="Berlin") for i in range(1, 41)]
        + [job(i, city="Munich") for i in range(41, 51)]
        + [job(51, read=False), job(52, too_short=True), job(53, legacy=True)]
    )
    a = rd.draw_sample(jobs, n=12)
    assert a == rd.draw_sample(jobs, n=12)
    assert [s["city"] for s in a].count("Munich") == 6 and [s["city"] for s in a].count(
        "Berlin"
    ) == 6
    assert not {s["id"] for s in a} & {51, 52, 53}
    # A small city runs out and the rest come from the others; never padded past what exists.
    assert sum(s["city"] == "Munich" for s in rd.draw_sample(jobs, n=40)) == 10
    assert len(rd.draw_sample(jobs, n=500)) == 50
    assert rd.draw_sample(jobs, n=12, seed=1) != a


def test_sample_key_ignores_order():
    assert rd.sample_key([{"id": 2}, {"id": 1}]) == rd.sample_key([{"id": 1}, {"id": 2}])


# --- one side -------------------------------------------------------------------------


def test_rule_side_reads_the_code_it_is_given():
    jobs = [
        job(1, "Data Scientist"),
        job(2, "Senior ML Engineer"),
        job(3, "AI Engineer", read=False),
    ]
    real = side.rule_side(jobs, PROFILES, NOW, ingest.family_of, fit)
    assert real["jobs"]["1"]["family"] == "data-scientist"
    assert real["jobs"]["2"]["seniority"] == "senior"
    # Best fit leaves out a job the model has not read, as the dashboard does.
    assert all(3 not in r["top"] for r in real["ranking"].values())
    changed = side.rule_side(jobs, PROFILES, NOW, lambda t: "ml-engineer", fit)
    assert changed["jobs"]["1"]["family"] == "ml-engineer"


class FakeClient:
    def __init__(self, inputs):
        self.inputs = inputs
        self.messages = self

    def create(self, **kwargs):
        text = kwargs["messages"][0]["content"]
        for marker, tool_input in self.inputs.items():
            if marker in text:
                if tool_input is None:
                    raise RuntimeError("overloaded")
                block = SimpleNamespace(type="tool_use", name=ex.TOOL["name"], input=tool_input)
                usage = SimpleNamespace(
                    input_tokens=1000,
                    output_tokens=100,
                    cache_read_input_tokens=0,
                    cache_creation_input_tokens=0,
                )
                return SimpleNamespace(stop_reason="tool_use", content=[block], usage=usage)
        raise AssertionError("unexpected posting")


def test_extract_side_reads_each_posting_and_keeps_a_failure_as_failed():
    tax = Taxonomy.load()
    client = FakeClient(
        {
            "first": {
                "skills": [{"skill_id": "python", "requirement": "required", "raw_text": "Python"}]
            },
            "second": None,
        }
    )
    postings = [
        {"id": 1, "title": "AI Engineer", "text": "the first posting needs Python"},
        {"id": 2, "title": "AI Engineer", "text": "the second posting"},
    ]
    out = side.extract_side(postings, ex, tax, client, "claude-haiku-5-5", workers=2)
    assert out["readings"]["1"]["skills"] == {"python": "required"}
    assert out["readings"]["1"]["usage"]["input_tokens"] == 1000
    assert out["readings"]["2"]["failed"].startswith("RuntimeError")
    assert out["version"] == ex.extractor_version(tax, "claude-haiku-5-5")


def test_profiles_name_only_skills_on_the_skill_list():
    known = set(Taxonomy.load().skills)
    for profile in PROFILES.values():
        assert set(profile["skills"]) <= known
        assert profile["seniority"] in ("junior", "mid", "senior")


# --- comparing and the comment ----------------------------------------------------------

NAMES = {"python": "Python", "langgraph": "LangGraph", "pytorch": "PyTorch", "docker": "Docker"}


def sides():
    before = {
        "jobs": {str(i): {"family": "data-scientist", "seniority": None} for i in range(1, 11)},
        "ranking": {"LLM engineer": {"top": [1, 2, 3], "matches": 4}},
    }
    after = json.loads(json.dumps(before))
    for i in range(1, 10):
        after["jobs"][str(i)]["family"] = "ml-engineer"
    after["jobs"]["10"]["seniority"] = "senior"
    after["ranking"]["LLM engineer"] = {"top": [1, 2, 9], "matches": 5}
    return before, after


def test_compare_counts_track_level_and_ranking_changes():
    before, after = sides()
    r = rd.compare(before, after)
    assert len(r["track"]) == 9 and r["level"] == [("10", None, "senior")]
    assert r["ranking"]["LLM engineer"]["entered"] == [9] and r["ranking"]["LLM engineer"][
        "left"
    ] == [3]


def test_comment_leads_with_counts_and_biggest_changes_in_plain_words():
    before, after = sides()
    r = rd.compare(before, after)
    text = rd.render_comment(
        r, {"track", "ranking"}, NAMES, "https://example/changes.md", sha="abcdef123"
    )
    assert text.startswith(rd.MARKER)
    assert "9 of 10 open jobs change career track" in text
    assert "9 jobs move from Data Scientist to ML Engineer" in text
    assert "1 job is shown as senior instead of no level" in text
    assert "1 new job in the Best fit top 10 for the LLM engineer profile" in text
    assert "[Every changed posting](https://example/changes.md)" in text
    assert "never blocks a merge" in text
    # The biggest change comes first, and no file or function name leaks into the comment.
    assert text.index("9 jobs move") < text.index("1 job is shown")
    assert ".py" not in text and "family_of" not in text


def test_comment_says_nothing_changed_in_one_line():
    before, _ = sides()
    r = rd.compare(before, json.loads(json.dumps(before)))
    text = rd.render_comment(r, {"track", "ranking"}, NAMES, "https://example/changes.md")
    body = [line for line in text.splitlines()[1:] if line.strip() and not line.startswith("###")]
    assert body == [
        "No change on real postings: same career track for all 10 open jobs, "
        "same level and same Best fit for the example profiles."
    ]


def reading(skills, **attrs):
    return {
        "skills": skills,
        "seniority": attrs.get("seniority"),
        "german": None,
        "degree": None,
        "production": None,
        "usage": {},
    }


def test_reading_changes_are_counted_per_skill_and_per_city():
    b = {
        str(i): reading({"python": "required", "pytorch": "required", "docker": "required"})
        for i in range(1, 7)
    }
    a = {
        str(i): reading({"pytorch": "required", "langgraph": "required", "docker": "nice_to_have"})
        for i in range(1, 4)
    }
    a.update({str(i): reading(b[str(i)]["skills"]) for i in range(4, 7)})
    a["6"] = {"failed": "RuntimeError: overloaded"}
    cities = {str(i): ("Berlin" if i <= 3 else "Munich") for i in range(1, 7)}
    r = rd.compare({"extraction": {"readings": b}}, {"extraction": {"readings": a}}, cities)
    assert r["reading"]["read"] == 5 and r["reading"]["failed"] == ["6"]
    assert set(r["reading"]["postings"]) == {"1", "2", "3"}
    text = rd.render_comment(r, {"reading"}, NAMES, None, cost_eur=0.034)
    assert "On 5 fixed real postings read again by the model: 3 are read differently." in text
    assert '3 postings lose "Python"' in text and '3 postings gain "LangGraph"' in text
    assert '"Docker" goes from required to nice-to-have on 3 postings' in text
    assert "Munich: top 10 unchanged." in text
    assert "Berlin:" in text and "drops out" in text
    assert "model cost of this run: €0.03" in text
    assert "1 sample postings could not be read" in text
    full = rd.render_changes(r, {"1": {"company": "Acme", "title": "AI Engineer"}}, NAMES)
    assert "[Acme — AI Engineer](https://hiringradar.app/jobs/1)" in full and "loses Python" in full


def test_city_line_names_the_biggest_moves():
    line = rd.city_line(
        "Munich", ["python", "docker", "pytorch"], ["python", "pytorch", "docker"], NAMES
    )
    assert line == 'Munich: "Docker" moves from 2nd to 3rd; "PyTorch" moves from 3rd to 2nd.'


def test_skipped_model_part_is_said_not_hidden():
    before, _ = sides()
    r = rd.compare(before, json.loads(json.dumps(before)))
    text = rd.render_comment(
        r, {"reading"}, NAMES, None, skipped_reading="The model part was skipped: no key."
    )
    assert "The model part was skipped" in text and "No change on real postings" not in text


def test_cost_is_priced_from_the_token_counts():
    x = {
        "model": "claude-haiku-5-5",
        "readings": {
            "1": {"usage": {"input_tokens": 1_000_000, "output_tokens": 0}},
            "2": {"failed": "x"},
        },
    }
    from app.reread_cost import Tokens, price_eur

    assert rd.cost_eur(x) == pytest.approx(
        price_eur(Tokens(1_000_000, 0, 0, 0), "claude-haiku-5-5")
    )


# --- end to end, both sides from this checkout, the site faked ------------------------------


def test_end_to_end_same_code_on_both_sides_says_nothing_changed(tmp_path, monkeypatch):
    jobs = [
        job(1, "Data Scientist"),
        job(2, "Senior ML Engineer", required_skills=["python", "pytorch"]),
    ]
    monkeypatch.setattr(rd, "fetch_open_jobs", lambda site, login: jobs)
    changes = tmp_path / "changes.txt"
    changes.write_text("modified\tapp/fit.py\n")
    out = tmp_path / "out"
    assert (
        rd.main(
            [
                "--changes",
                str(changes),
                "--base",
                str(ROOT),
                "--head",
                str(ROOT),
                "--store",
                str(tmp_path / "store"),
                "--out",
                str(out),
                "--link",
                "https://x",
            ]
        )
        == 0
    )
    assert "No change on real postings" in (out / "comment.md").read_text()
    assert (out / "changes.md").read_text().strip().endswith("Nothing changed.")


def test_end_to_end_reading_without_a_key_is_skipped_not_paid(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(rd, "fetch_open_jobs", lambda site, login: [job(1)])
    versions = iter(["x2-main", "x2-branch"])

    def fake_side(code, work, name, extract):
        assert extract is None, "no model reading without a key"
        return {"skill_names": {}, "extractor_version": next(versions), "jobs": {}, "ranking": {}}

    monkeypatch.setattr(rd, "run_side", fake_side)
    changes = tmp_path / "changes.txt"
    changes.write_text("modified\ttaxonomy/skills.json\n")
    assert (
        rd.main(
            [
                "--changes",
                str(changes),
                "--base",
                ".",
                "--head",
                ".",
                "--store",
                str(tmp_path / "store"),
                "--out",
                str(tmp_path / "out"),
            ]
        )
        == 0
    )
    assert "The model part was skipped" in (tmp_path / "out" / "comment.md").read_text()


def test_end_to_end_reading_pays_for_main_once_then_reads_it_from_the_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(rd, "fetch_open_jobs", lambda site, login: [job(1), job(2, city="Munich")])
    monkeypatch.setattr(
        rd,
        "fetch_postings",
        lambda site, login, sample: [
            {"id": s["id"], "title": "AI Engineer", "text": "t", "company": "Co", "city": s["city"]}
            for s in sample
        ],
    )
    calls = []

    def fake_side(code, work, name, extract):
        calls.append(name)
        version = "x2-main" if name.startswith("before") else "x2-branch"
        skills = {"python": "required"} if name.startswith("before") else {}
        r = {
            "skill_names": {"python": "Python"},
            "extractor_version": version,
            "jobs": {},
            "ranking": {},
        }
        if extract:
            r["extraction"] = {
                "version": version,
                "model": "claude-haiku-5-5",
                "readings": {"1": reading(skills), "2": reading(skills)},
            }
        return r

    monkeypatch.setattr(rd, "run_side", fake_side)
    changes = tmp_path / "changes.txt"
    changes.write_text("modified\tapp/extract.py\n")
    args = [
        "--changes",
        str(changes),
        "--base",
        ".",
        "--head",
        ".",
        "--store",
        str(tmp_path / "store"),
    ]
    assert rd.main(args + ["--out", str(tmp_path / "out1")]) == 0
    assert calls == ["before", "after", "before-read", "after-read"]
    sample = json.loads((tmp_path / "store" / "sample.json").read_text())
    assert {s["id"] for s in sample} == {1, 2}
    assert '2 postings lose "Python"' in (tmp_path / "out1" / "comment.md").read_text()
    calls.clear()
    assert rd.main(args + ["--out", str(tmp_path / "out2")]) == 0
    assert calls == ["before", "after", "after-read"]
    assert (tmp_path / "out1" / "comment.md").read_text() == (
        tmp_path / "out2" / "comment.md"
    ).read_text()
