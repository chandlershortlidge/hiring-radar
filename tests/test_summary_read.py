"""A short board summary that asks the candidate for nothing shows the skills its work names,
all nice-to-have (HIR-920). Every other posting is read as before. The model is a stand-in
throughout: it answers from a list, and the tests look at what it was asked."""

from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app import db, extract as ex, pipeline, targeted_reread as tr
from app.ingest import ingest_one
from app.sources import Posting
from app.taxonomy import Taxonomy

TAX = Taxonomy(
    {
        "version": 1,
        "skills": [
            {"id": "python", "display": "Python"},
            {"id": "pytorch", "display": "PyTorch"},
            {"id": "agents", "display": "AI Agents", "aliases": ["agent frameworks"]},
            {"id": "cloud", "display": "Cloud"},
            {"id": "ai-ml", "display": "AI/ML"},
        ],
    }
)
# Job 2769's old text.
SUMMARY = (
    "Arm is building the foundational platform software for Physical AI systems. The Staff AI"
    " Engineer will design SDKs, frameworks and reference apps enabling AI agents to interact"
    " with devices across cloud and edge, using PyTorch ecosystems and popular agent"
    " frameworks."
)
BLANK = {"skills": [], "seniority": "senior", "seniority_basis": "stated"}
BLANK["seniority_signal"] = "Staff AI Engineer"
TITLE = "Staff AI Engineer"


def item(sid, raw, req="nice_to_have", group=None):
    return {"skill_id": sid, "requirement": req, "raw_text": raw, "alternative_group": group}


def message(data):
    block = SimpleNamespace(type="tool_use", name="record_skills", input=data)
    usage = SimpleNamespace(input_tokens=10, output_tokens=1)
    return SimpleNamespace(stop_reason="tool_use", content=[block], usage=usage)


def client(*answers):
    """Answers in order; `asked` holds every request."""
    queue, asked = list(answers), []

    def create(**request):
        asked.append(request)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return message(answer)

    return SimpleNamespace(messages=SimpleNamespace(create=create), asked=asked)


# --- which texts are summaries -----------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        SUMMARY,
        "You will translate business requirements into designs with Angular and TypeScript.",
        "You will build backend services, APIs or data pipelines as needed.",
        "Als AI Inference Engineer betreibst du LLM-Inferenzplattformen und integrierst Kubernetes.",
        "Je werkt met Python, test variabele uitkomsten en levert logging en monitoring.",
    ],
)
def test_a_short_text_that_asks_for_nothing_is_a_summary(text):
    assert ex.is_summary(text)


@pytest.mark.parametrize(
    "ask",
    [
        "Candidates need Python.",
        "Proficiency in Python is required.",
        "The role calls for 5+ years of software engineering.",
        "Experience with Python is a plus.",
        "You have shipped Python services.",
        "Must know Python.",
        "Strong Python skills.",
        "A bachelor's degree in computer science.",
        "Mind. 5 Jahre Softwareentwicklung.",
        "Kenntnisse in **Python** erforderlich.",
        "Fließendes Deutsch ist Voraussetzung.",
        "Du bringst Python mit.",
        "Sterke Python, cloud-ervaring en Engelse communicatie zijn vereist.",
        "Je hebt kennis van Python.",
    ],
)
def test_any_wording_of_an_ask_makes_it_an_ordinary_posting(ask):
    assert not ex.is_summary(f"You will work with PyTorch. {ask}")


def test_a_long_text_or_a_bullet_list_is_not_a_summary():
    assert not ex.is_summary(SUMMARY * 3)
    assert not ex.is_summary("Aufgaben:\n• Entwicklung agentischer Workflows")


# --- what is asked, and what is kept -------------------------------------------------


def test_a_blank_summary_shows_the_skills_its_work_names_as_nice_to_have():
    c = client(
        BLANK,
        {
            "skills": [
                item("pytorch", "PyTorch ecosystems", "required", 1),
                item("agents", "agent frameworks", "required", 1),
            ]
        },
    )
    got = ex.extract(SUMMARY, TAX, c, "m")
    assert [(m.skill_id, m.requirement, m.alternative_group) for m in got.mentions] == [
        ("agents", "nice_to_have", None),
        ("pytorch", "nice_to_have", None),
    ]
    assert got.extractor_version == ex.extractor_version(TAX, "m")
    assert got.usage["input_tokens"] == 20
    assert got.raw_output["skills"] == [] and len(got.raw_output["summary_read"]["skills"]) == 2
    # The first request is the ordinary one; the second adds the rule after the cached prompt.
    assert c.asked[0] == ex.build_request(TAX, SUMMARY, "m")
    assert c.asked[1]["system"][0] == c.asked[0]["system"][0]
    assert c.asked[1]["system"][1]["text"] == ex.SUMMARY_RULE


def test_a_quote_that_does_not_name_the_skill_is_refused():
    c = client(
        BLANK, {"skills": [item("ai-ml", "Physical AI systems"), item("pytorch", "PyTorch")]}
    )
    got = ex.extract(SUMMARY, TAX, c, "m")
    assert [m.skill_id for m in got.mentions] == ["pytorch"]
    assert [r["reason"] for r in got.rejected] == [ex.UNNAMED_REASON]


@pytest.mark.parametrize(
    "text,first",
    [
        # Asks for a skill: the asked one stays required, and the work is not read.
        (
            "Staff AI Engineer. You will work with PyTorch. Candidates need Python.",
            [item("python", "Python", "required")],
        ),
        ("Staff AI Engineer. You will work with PyTorch. Candidates need a degree.", []),
    ],
)
def test_every_other_reading_is_one_ordinary_call(text, first):
    data = {**BLANK, "skills": first}
    c = client(data)
    got = ex.extract(text, TAX, c, "m")
    assert c.asked == [ex.build_request(TAX, text, "m")]
    assert got == ex.extraction_from_message(message(data), TAX, text, "m")


def test_hir_993_summary_first_reading_is_one_call_and_all_nice_to_have():
    data = {**BLANK, "skills": [item("pytorch", "PyTorch", "required", 1)]}
    c = client(data)
    got = ex.extract(SUMMARY, TAX, c, "m")
    assert c.asked == [ex.build_request(TAX, SUMMARY, "m")]
    assert [(m.skill_id, m.requirement, m.alternative_group) for m in got.mentions] == [
        ("pytorch", "nice_to_have", None)
    ]


def test_an_empty_first_answer_is_still_a_failed_read_unless_the_work_names_a_skill():
    with pytest.raises(ex.EmptyExtractionError):
        ex.extract(SUMMARY, TAX, client({"skills": []}, {"skills": []}), "m")
    got = ex.extract(
        SUMMARY, TAX, client({"skills": []}, {"skills": [item("pytorch", "PyTorch")]}), "m"
    )
    assert [m.skill_id for m in got.mentions] == ["pytorch"]


@given(
    st.lists(
        st.builds(
            item,
            st.sampled_from([*TAX.skills, "new:Rust", "nonsense"]),
            st.sampled_from(["PyTorch", "cloud", "AI agents", "Physical AI", "made up"]),
            st.sampled_from(["required", "nice_to_have", "junk"]),
            st.sampled_from([None, 1, 2]),
        )
    )
)
def test_no_answer_to_the_second_question_is_ever_stored_as_required(items):
    mentions, proposed, _ = ex.parse_summary_skills(items, TAX, SUMMARY)
    assert all(x.requirement == "nice_to_have" for x in [*mentions, *proposed])
    assert all(m.alternative_group is None for m in mentions)


@given(
    st.lists(
        st.builds(
            item,
            st.sampled_from([*TAX.skills, "new:Rust", "nonsense"]),
            st.sampled_from(["PyTorch", "cloud", "AI agents", "Physical AI", "made up"]),
            st.sampled_from(["required", "nice_to_have", "junk"]),
            st.sampled_from([None, 1, 2]),
        ),
        min_size=1,
    )
)
def test_hir_993_no_first_reading_of_a_summary_is_stored_required_or_grouped(items):
    data = {**BLANK, "skills": items}
    got = ex.extraction_from_message(message(data), TAX, SUMMARY, "m")
    assert all(
        m.requirement == "nice_to_have" and m.alternative_group is None for m in got.mentions
    )


def test_hir_993_counter_case_with_ask_keeps_required():
    text = "Candidates need Python. " + SUMMARY
    data = {**BLANK, "skills": [item("python", "Python", "required")]}
    got = ex.extraction_from_message(message(data), TAX, text, "m")
    assert [(m.skill_id, m.requirement, m.alternative_group) for m in got.mentions] == [
        ("python", "required", None)
    ]


# --- stored jobs: the batch, and who is read again -------------------------------------


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    texts = [SUMMARY, SUMMARY + " You work in Python.", "Candidates need Python. " + SUMMARY]
    for i, t in enumerate(texts, 1):
        ingest_one(conn=c, p=Posting("arbeitnow", f"a{i}", "", f"Co{i}", TITLE, "Berlin", t))
    return c


def batch(c, answers):
    """A batch stand-in answering {job id: tool input}, with the real second question."""

    def call(requests, on_submit=None):
        call.ids = sorted(int(r["custom_id"]) for r in requests)
        return {
            str(i): SimpleNamespace(type="succeeded", message=message(answers[i])) for i in call.ids
        }

    call.resume = lambda *_: None
    call.summary_read = pipeline.default_summary_read_fn(c)
    return call


def run(conn, fn):
    return pipeline.extract_pending(
        conn, TAX, None, "m", batch=True, batch_fn=fn, log=lambda *_: None
    )


def stored(conn, job_id):
    return [
        tuple(r)
        for r in conn.execute(
            "SELECT skill_id, requirement FROM skill_mention WHERE job_id=?", (job_id,)
        )
    ]


def stamps(conn, job_id):
    return tuple(
        conn.execute(
            "SELECT extracted_version, read_version FROM job WHERE id=?", (job_id,)
        ).fetchone()
    )


READ = {**BLANK, "skills": [item("python", "Python", "required")]}


def test_only_blank_summaries_are_read_again_and_only_they_claim_a_new_reading(conn, monkeypatch):
    real = ex.extractor_version

    def before(tax, model, summary_read=True):
        return real(tax, model, False)

    for module in (ex, pipeline, tr):
        monkeypatch.setattr(module, "extractor_version", before)
    monkeypatch.setattr(pipeline, "wants_summary_read", lambda *_: False)
    run(conn, batch(client(), {1: BLANK, 2: READ, 3: BLANK}))
    monkeypatch.undo()
    old, new = real(TAX, "m", False), real(TAX, "m")
    assert old != new and stamps(conn, 1) == (old, old) and stored(conn, 1) == []

    fn = batch(client({"skills": [item("pytorch", "PyTorch", "required")]}), {1: BLANK})
    run(conn, fn)

    assert fn.ids == [1]
    assert stored(conn, 1) == [("pytorch", "nice_to_have")]
    assert stamps(conn, 1) == (new, new)
    # Job 2 has skills, job 3 asks for something: neither is read, and both still say so.
    assert stamps(conn, 2) == stamps(conn, 3) == (new, old)
    assert stored(conn, 2) == [("python", "nice_to_have")] and stored(conn, 3) == []


def test_a_failed_second_question_leaves_the_job_unread(conn):
    report = run(conn, batch(client(RuntimeError("down")), {1: BLANK, 2: READ, 3: BLANK}))
    assert [job_id for job_id, _ in report.failed] == [1]
    assert stamps(conn, 1) == (None, None)


# --- HIR-1062: singular/plural, duplicate order, and full-text lookup --------------------


@pytest.mark.parametrize(
    "skill_spec,quote,want",
    [
        ({"id": "cloud", "display": "Cloud"}, "privaten Clouds", True),
        ({"id": "agents", "display": "AI Agents"}, "AI agent", True),
        ({"id": "data-pipelines", "display": "Data Pipelines"}, "data pipeline", True),
        ({"id": "embeddings", "display": "Embeddings"}, "embedding", True),
        (
            {"id": "llms", "display": "LLMs", "aliases": ["large language models"]},
            "large language model",
            True,
        ),
        ({"id": "llms", "display": "LLMs"}, "LLM", True),
        ({"id": "apis", "display": "APIs"}, "REST API", True),
        ({"id": "ai-ml", "display": "AI/ML"}, "Physical AI systems", False),
        (
            {
                "id": "azure-data-lake-storage",
                "display": "Azure Data Lake Storage",
                "aliases": ["ADLS"],
            },
            "ADL",
            False,
        ),
        ({"id": "css", "display": "CSS"}, "CS fundamentals", False),
    ],
)
def test_hir_1062_names_matches_singular_and_plural_without_truncating(skill_spec, quote, want):
    tax = Taxonomy({"version": 1, "skills": [skill_spec]})
    assert ex._names(tax.skills[skill_spec["id"]], quote) is want


def test_hir_1062_duplicate_order_does_not_drop_a_valid_named_skill():
    text = "Build autonomous workflows using AI agents in production."
    bad = item("agents", "autonomous workflows")
    good = item("agents", "AI agents")
    m1, _, r1 = ex.parse_summary_skills([bad, good], TAX, text)
    m2, _, r2 = ex.parse_summary_skills([good, bad], TAX, text)
    assert [m.skill_id for m in m1] == ["agents"]
    assert [m.skill_id for m in m2] == ["agents"]
    assert m1 == m2
    assert r1 == r2 == []


def test_hir_1062_summary_with_four_nice_to_have_skills_stays_in_thin_jobs(tmp_path):
    from app import full_text

    c = db.connect(tmp_path / "ft.db")
    db.migrate(c)
    now = "2026-12-27T12:00:00Z"
    ingest_one(
        conn=c,
        p=Posting("arbeitnow", "s1", "https://example.com/1", "Arm", TITLE, "Berlin", SUMMARY),
        when=now,
    )
    c.execute("UPDATE job SET extracted_version = 'x2-v1', read_version = 'x2-v1' WHERE id = 1")
    for sid in ("python", "pytorch", "agents", "cloud"):
        c.execute(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,"
            " taxonomy_version, extractor_version) VALUES (1, ?, 'nice_to_have', ?, 15, 'x2-v1')",
            (sid, sid),
        )
    c.commit()
    assert [t.id for t in full_text.thin_jobs(c, now)] == [1]

    # A job with a required skill and > THIN_SKILLS total is still excluded.
    c.execute(
        "UPDATE skill_mention SET requirement = 'required' WHERE job_id = 1 AND skill_id = 'python'"
    )
    c.commit()
    assert full_text.thin_jobs(c, now) == []


@pytest.mark.parametrize(
    "raw_sid,quote,jd",
    [
        ("Python", "backend code", "We write backend code daily."),
        ("PYTHON", "backend code", "We write backend code daily."),
        ("AI Agents", "autonomous workflows", "Build autonomous workflows."),
        ("new:AI Agents", "autonomous workflows", "Build autonomous workflows."),
        ("AI/ML", "Physical AI systems", "Work on Physical AI systems."),
        ("agent frameworks", "autonomous workflows", "Build autonomous workflows."),
    ],
)
def test_hir_1062_non_canonical_skill_ids_still_require_naming_quote(raw_sid, quote, jd):
    m, p, r = ex.parse_summary_skills([item(raw_sid, quote)], TAX, jd)
    assert m == []
    assert p == []
    assert [x["reason"] for x in r] == [ex.UNNAMED_REASON]


def test_hir_1062_non_canonical_duplicate_order_and_rejection_dedup():
    text = "Build autonomous workflows using AI agents in production."
    bad_alias = item("AI Agents", "autonomous workflows")
    good = item("agents", "AI agents")
    m1, _, r1 = ex.parse_summary_skills([bad_alias, good], TAX, text)
    m2, _, r2 = ex.parse_summary_skills([good, bad_alias], TAX, text)
    assert m1 == m2
    assert [m.skill_id for m in m1] == ["agents"]
    assert m1[0].raw_text == "AI agents"
    assert r1 == r2 == []

    # Two grounded unnamed items for the same skill emit a single UNNAMED_REASON rejection.
    bad_dup = item("agents", "in production")
    m3, _, r3 = ex.parse_summary_skills([bad_alias, bad_dup], TAX, text)
    assert m3 == []
    assert [x["reason"] for x in r3] == [ex.UNNAMED_REASON]

    # An ungrounded unnamed item still reports its ungrounded rejection alongside a valid one.
    ungrounded = item("agents", "not present in text")
    m4, _, r4 = ex.parse_summary_skills([ungrounded, good], TAX, text)
    assert [m.skill_id for m in m4] == ["agents"]
    assert len(r4) == 1
    assert r4[0]["reason"] != ex.UNNAMED_REASON


@pytest.mark.parametrize(
    "skill_spec,quote,want",
    [
        ({"id": "make", "display": "Make"}, "This makes building easy.", False),
        ({"id": "rails", "display": "Rails"}, "guard rail system", False),
        ({"id": "kubernetes", "display": "Kubernetes"}, "kubernete", False),
        ({"id": "postgres", "display": "Postgres"}, "postgre", False),
        ({"id": "mlops", "display": "MLOps"}, "mlop", False),
        ({"id": "pandas", "display": "Pandas"}, "panda bear", False),
    ],
)
def test_hir_1062_name_variants_avoid_verb_and_non_plural_false_positives(skill_spec, quote, want):
    tax = Taxonomy({"version": 1, "skills": [skill_spec]})
    assert ex._names(tax.skills[skill_spec["id"]], quote) is want


def test_hir_993_repair_script_dry_run_apply_and_idempotent(tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    script = (
        Path(__file__).resolve().parent.parent / "scripts" / "summary_skills_nice_to_have_hir993.py"
    )
    spec = importlib.util.spec_from_file_location("summary_skills_nice_to_have_hir993", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    db_path = tmp_path / "hir993.db"
    c = db.connect(db_path)
    db.migrate(c)
    open_now = "2026-12-27T12:00:00Z"
    closed_old = "2026-09-01T12:00:00Z"
    # Job 1: open summary job with required + grouped mention.
    j1 = ingest_one(
        c,
        Posting(
            "arbeitnow",
            "s1",
            "https://example.com/1",
            "Arm1",
            TITLE,
            "Berlin",
            SUMMARY.replace("Arm ", "Arm1 "),
        ),
        when=open_now,
    ).job_id
    # Job 2: closed summary job with required mention.
    j2 = ingest_one(
        c,
        Posting(
            "arbeitnow",
            "s2",
            "https://example.com/2",
            "Arm2",
            TITLE,
            "Berlin",
            SUMMARY.replace("Arm ", "Arm2 "),
        ),
        when=closed_old,
    ).job_id
    # Job 3: non-summary job asking for Python (must stay untouched).
    j3 = ingest_one(
        c,
        Posting(
            "arbeitnow",
            "s3",
            "https://example.com/3",
            "Co3",
            TITLE,
            "Berlin",
            "Candidates need Python. " + SUMMARY,
        ),
        when=open_now,
    ).job_id
    # Job 4: retired summary copy (duplicate_of set; must stay untouched).
    j4 = ingest_one(
        c,
        Posting(
            "arbeitnow",
            "s4",
            "https://example.com/4",
            "Arm4",
            TITLE,
            "Berlin",
            SUMMARY.replace("Arm ", "Arm4 "),
        ),
        when=open_now,
    ).job_id
    assert len({j1, j2, j3, j4}) == 4
    with c:
        c.execute("UPDATE job SET duplicate_of = ? WHERE id = ?", (j1, j4))
        c.executemany(
            "INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text, alternative_group, taxonomy_version, extractor_version) "
            "VALUES (?, ?, ?, ?, ?, 15, 'x')",
            [
                (j1, "pytorch", "required", "PyTorch", 1),
                (j1, "cloud", "nice_to_have", "cloud", 1),
                (j2, "pytorch", "required", "PyTorch", None),
                (j3, "python", "required", "Python", None),
                (j4, "pytorch", "required", "PyTorch", 1),
            ],
        )
    monkeypatch.setenv("HIRING_RADAR_DB", str(db_path))

    # Dry run rolls back and leaves DB untouched.
    assert mod.main([]) == 0
    out = capsys.readouterr().out
    assert "dry run: 3 mention(s) across 2 job(s) would be updated" in out

    def rows(jid):
        return [
            tuple(r)
            for r in c.execute(
                "SELECT skill_id, requirement, alternative_group FROM skill_mention WHERE job_id = ? ORDER BY skill_id",
                (jid,),
            )
        ]

    assert rows(j1) == [("cloud", "nice_to_have", 1), ("pytorch", "required", 1)]
    assert rows(j2) == [("pytorch", "required", None)]
    assert rows(j3) == [("python", "required", None)]
    assert rows(j4) == [("pytorch", "required", 1)]

    # --apply updates open + closed summary jobs, leaves non-summary and retired jobs alone.
    assert mod.main(["--apply"]) == 0
    out = capsys.readouterr().out
    assert "applied: 3 mention(s) across 2 job(s) updated" in out
    assert rows(j1) == [("cloud", "nice_to_have", None), ("pytorch", "nice_to_have", None)]
    assert rows(j2) == [("pytorch", "nice_to_have", None)]
    assert rows(j3) == [("python", "required", None)]
    assert rows(j4) == [("pytorch", "required", 1)]

    # Second run is a no-op (idempotent).
    assert mod.main(["--apply"]) == 0
    assert "applied: 0 mention(s) across 0 job(s) updated" in capsys.readouterr().out
    c.close()
