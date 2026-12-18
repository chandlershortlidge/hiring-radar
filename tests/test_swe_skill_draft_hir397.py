import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import db, sample
from app.taxonomy import Taxonomy

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "swe_skill_draft_hir397.py"
_spec = importlib.util.spec_from_file_location("swe_skill_draft_hir397", SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

TAX = Taxonomy(
    {
        "version": 1,
        "skills": [
            {"id": "python", "display": "Python"},
            {"id": "postgresql", "display": "PostgreSQL", "aliases": ["postgres"]},
        ],
    }
)


def posting(job_id, city, company="Acme", title="Backend Engineer", text="We use Go."):
    return {"job_id": job_id, "city": city, "company": company, "title": title, "text": text}


class FakeClient:
    """Answers like the model: labellers by job title, the cluster call with given JSON."""

    def __init__(self, by_title, cluster=None, usage=(1000, 200)):
        self.by_title, self.cluster, self.calls = by_title, cluster, []
        self.usage = SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1])
        self.messages = self

    def create(self, model, max_tokens, system, messages):
        user = messages[0]["content"]
        self.calls.append((model, user))
        if "merge a list of skill names" in system[0]["text"]:
            text = json.dumps(self.cluster or {"skills": []})
        else:
            title = user.splitlines()[0]
            text = "```json\n" + json.dumps(self.by_title[title][model]) + "\n```"
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=self.usage)


def answer(*pairs):
    return {"skills": [{"name": n, "group": g} for n, g in pairs]}


def test_proposals_reads_a_fenced_answer_and_files_unknown_groups_under_other():
    text = '```json\n{"skills": [{"name": " Go ", "group": "Languages"}, {"name": "x", "group": "zz"}, {"name": ""}]}\n```'
    assert script.proposals(text) == [("Go", "languages"), ("x", "other")]


def test_key_ignores_case_dots_spaces_and_hyphens_but_keeps_plus_and_hash():
    assert script.key("Node.js") == script.key("nodejs") == "nodejs"
    assert script.key("C++") != script.key("C#") != script.key("C")


def test_pick_takes_per_city_without_drawing_a_posting_twice(monkeypatch):
    pools = {
        "Berlin": [posting(1, "Berlin", "A"), posting(2, "Berlin", "B")],
        # Job 2 names both cities: it was drawn for Berlin, so New York may not draw it again.
        "New York": [posting(2, "New York", "B"), posting(3, "New York", "C")],
    }
    monkeypatch.setattr(
        sample,
        "unread",
        lambda conn, fam, city: [
            {k: v for k, v in p.items() if k != "city"} | {"places": [city]} for p in pools[city]
        ],
    )
    picked, available = script.pick(None, per_city=2)
    assert [(p["job_id"], p["city"]) for p in picked] == [
        (1, "Berlin"),
        (2, "Berlin"),
        (3, "New York"),
    ]
    assert available == {"Berlin": 2, "New York": 1}


def test_clusters_keeps_every_term_once_whatever_the_model_answers():
    terms = [{"name": n, "group": "infra"} for n in ("AWS", "aws", "Docker", "K8s")]
    got = script.clusters(
        {
            "skills": [
                {"name": "AWS", "group": "infra", "members": [0, 1, 1, 99]},
                {"name": "Again", "group": "nonsense", "members": [1, 2]},  # 1 is taken already
                "not a dict",
            ]
        },
        terms,
    )
    assert [c["members"] for c in got] == [[0, 1], [2], [3]]
    assert got[1]["group"] == "infra"  # an unknown group falls back to the term's own


def test_main_with_apply_calls_no_model_and_touches_no_database(capsys):
    client = FakeClient({})
    assert script.main(["--apply"], client=client) == 0
    assert client.calls == [] and "nothing to do" in capsys.readouterr().out


def test_spend_stops_new_calls_at_the_cap():
    spend = script.Spend(cap=0.001)
    assert spend.may_call()
    spend.add("claude-opus-5-5", SimpleNamespace(input_tokens=1000, output_tokens=0))
    assert not spend.may_call() and spend.calls == 1


@pytest.fixture
def two_jobs(tmp_path, monkeypatch):
    p = tmp_path / "t.db"
    c = db.connect(p)
    db.migrate(c)
    c.close()
    monkeypatch.setenv("HIRING_RADAR_DB", str(p))
    monkeypatch.setattr(script.Taxonomy, "load", classmethod(lambda cls: TAX))
    pools = {
        "Berlin": [posting(1, "Berlin", "A", "Backend Engineer (Go)", "Go, Postgres, Docker.")],
        "New York": [posting(2, "New York", "B", "Full-Stack Developer", "Python, PostgreSQL.")],
    }
    monkeypatch.setattr(
        sample,
        "unread",
        lambda conn, fam, city: [
            {k: v for k, v in q.items() if k != "city"} | {"places": [city]} for q in pools[city]
        ],
    )


def test_main_labels_merges_and_reports_overlap_with_todays_list(two_jobs, capsys):
    a, b = script.LABELLERS["A"], script.LABELLERS["B"]
    client = FakeClient(
        {
            "Backend Engineer (Go)": {
                a: answer(("Go", "languages"), ("Postgres", "data"), ("Docker", "infra")),
                b: answer(("Golang", "languages"), ("PostgreSQL", "data")),
            },
            "Full-Stack Developer": {
                a: answer(("Python", "languages"), ("PostgreSQL", "data")),
                b: answer(("python", "languages")),
            },
        },
    )
    # The cluster call merges Go/Golang and Postgres/PostgreSQL; Python/python merge by letters.
    terms_order = None

    def cluster_by_name(terms):
        idx = {t["name"]: i for i, t in enumerate(terms)}
        return {
            "skills": [
                {"name": "Go", "group": "languages", "members": [idx["Go"], idx["Golang"]]},
                {
                    "name": "PostgreSQL",
                    "group": "data",
                    "members": [idx["PostgreSQL"], idx["Postgres"]],
                },
            ]
        }

    real_tally = script.tally

    def tally_and_plan(labels, postings):
        nonlocal terms_order
        terms_order = real_tally(labels, postings)
        client.cluster = cluster_by_name(terms_order)
        return terms_order

    script.tally = tally_and_plan
    try:
        assert script.main([], client=client) == 0
    finally:
        script.tally = real_tally
    out = capsys.readouterr().out
    assert len(client.calls) == 5  # 2 postings x 2 labellers + 1 cluster call
    assert "Berlin 1 of 1 unread; New York 1 of 1 unread" in out
    # PostgreSQL: both postings, one per city, named by both labellers in one, on today's list.
    assert "  2 (1/1) |  1 | PostgreSQL | postgresql | Postgres" in out
    rare = out.split("named by one posting only")[1]
    # Go/Golang merged, but one posting named it: counted with the rare ones, not listed.
    assert "| Go |" not in out and "Go" in rare and "Golang" not in rare
    assert "Docker" in rare and "Python" in rare and "python" not in rare
    assert "1 of the 4 match" not in out and "2 of the 4 match a skill on it" in out
    assert "read only" in out


def test_a_failed_labeller_call_is_reported_and_the_rest_still_runs(two_jobs, capsys):
    a, b = script.LABELLERS["A"], script.LABELLERS["B"]
    client = FakeClient(
        {
            "Backend Engineer (Go)": {
                a: answer(("Go", "languages")),
                b: answer(("Go", "languages")),
            },
            "Full-Stack Developer": {
                a: answer(("Go", "languages"))
            },  # b's answer missing: KeyError
        }
    )
    assert script.main([], client=client) == 0
    out = capsys.readouterr().out
    assert "Problems (1): job 2, labeller B: KeyError" in out
    assert "  2 (1/1) |  1 | Go | NEW |" in out


def test_no_labeller_is_the_extractor_model():
    assert script.EXTRACTOR_MODEL not in script.LABELLERS.values()
    assert len(set(script.LABELLERS.values())) == 2


def test_the_repair_workflow_would_send_it():
    sys.path.insert(0, str(ROOT / "scripts"))
    import repair_guard

    assert repair_guard.check(SCRIPT.name) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"skills": None},
        {"skills": "Go"},
        {"skills": [{"name": "Go", "group": "languages", "members": None}]},
        {"skills": [{"name": "Go", "group": "languages", "members": 0}]},
        {"skills": [{"name": "Go", "group": "languages", "members": [True]}]},
        ["not", "an", "object"],
    ],
)
def test_a_malformed_merge_answer_falls_back_to_one_skill_per_term(bad):
    terms = [{"name": n, "group": "infra"} for n in ("AWS", "Docker")]
    assert [c["members"] for c in script.clusters(bad, terms)] == [[0], [1]]


def test_a_malformed_merge_answer_still_prints_the_draft(two_jobs, capsys):
    a, b = script.LABELLERS["A"], script.LABELLERS["B"]
    client = FakeClient(
        {
            "Backend Engineer (Go)": {
                a: answer(("Go", "languages")),
                b: answer(("Golang", "languages")),
            },
            "Full-Stack Developer": {
                a: answer(("Go", "languages")),
                b: answer(("Docker", "infra")),
            },
        },
        cluster={"skills": [{"name": "Go", "group": "languages", "members": None}]},
    )
    assert script.main([], client=client) == 0
    out = capsys.readouterr().out
    assert "  2 (1/1) |  0 | Go | NEW |" in out
    rare = out.split("named by one posting only")[1]
    assert "Golang" in rare and "Docker" in rare
    assert "read only" in out


def test_a_null_skill_name_is_dropped_not_called_none():
    text = (
        '{"skills": [{"name": null, "group": "languages"}, {"name": "Go", "group": "languages"}]}'
    )
    assert script.proposals(text) == [("Go", "languages")]
