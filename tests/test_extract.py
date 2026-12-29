from pathlib import Path
from types import SimpleNamespace

import pytest

from app import extract as ex
from app import grounding
from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent

JD = """Requirements:
- 3+ years with Python and Large Language Models
- Experience with LangChain
Nice to have: Kubernetes, Rust
We use Snowflake internally."""


@pytest.fixture
def tax():
    return Taxonomy(
        {
            "version": 7,
            "skills": [
                {"id": "python", "display": "Python"},
                {"id": "llms", "display": "LLMs", "aliases": ["large language models"]},
                {"id": "langchain", "display": "LangChain"},
                {"id": "kubernetes", "display": "Kubernetes"},
                {"id": "react", "display": "React"},
                {"id": "react-agent-pattern", "display": "ReAct"},
            ],
        }
    )


def item(sid, raw, req="required"):
    return {"skill_id": sid, "requirement": req, "raw_text": raw}


# --- parse_skills -------------------------------------------------------------


def test_known_ids_pass_through_sorted(tax):
    m, p, r = ex.parse_skills([item("python", "Python"), item("langchain", "LangChain")], tax, JD)
    assert [x.skill_id for x in m] == ["langchain", "python"]
    assert p == [] and r == []


def test_display_name_or_alias_is_resolved_to_id(tax):
    m, _, _ = ex.parse_skills([item("LLMs", "Large Language Models")], tax, JD)
    assert m[0].skill_id == "llms"


def test_new_label_goes_to_proposed_not_mentions(tax):
    m, p, _ = ex.parse_skills([item("new:Rust", "Rust", "nice_to_have")], tax, JD)
    assert m == []
    assert p == [ex.Proposed("Rust", "nice_to_have", "Rust")]


def test_new_label_that_already_exists_becomes_a_mention(tax):
    m, p, _ = ex.parse_skills([item("new:Large Language Models", "Large Language Models")], tax, JD)
    assert [x.skill_id for x in m] == ["llms"] and p == []


def test_unknown_id_is_rejected(tax):
    m, _, r = ex.parse_skills([item("cobol", "Python")], tax, JD)
    assert m == [] and r[0]["reason"] == "unknown skill_id"


def test_raw_text_must_appear_in_jd(tax):
    m, _, r = ex.parse_skills([item("python", "Python 3.12 expertise")], tax, JD)
    assert m == [] and r[0]["reason"] == "raw_text not found in job text"


def test_ungrounded_reject_reason_is_the_one_grounding_counts(tax):
    # Regression (HIR-228): the grounding count matches rejects on this exact string.
    # If the extractor wrote a different wording, those rejects would stop counting
    # against the score and it would rise without the model improving.
    _, _, r = ex.parse_skills([item("python", "Python 3.12 expertise")], tax, JD)
    assert r[0]["reason"] == grounding.UNGROUNDED_REASON
    assert grounding.grounding(JD, [], [], r) == (0, 1)


def test_raw_text_match_ignores_whitespace_and_case(tax):
    m, _, _ = ex.parse_skills([item("python", "3+   YEARS with python")], tax, JD)
    assert len(m) == 1


def test_bad_requirement_is_rejected(tax):
    _, _, r = ex.parse_skills([item("python", "Python", "mandatory")], tax, JD)
    assert r[0]["reason"] == "bad requirement"


def test_duplicate_skill_keeps_one_and_required_wins(tax):
    m, _, _ = ex.parse_skills(
        [
            item("kubernetes", "Kubernetes", "nice_to_have"),
            item("kubernetes", "Kubernetes", "required"),
        ],
        tax,
        JD,
    )
    assert m == [ex.Mention("kubernetes", "required", "Kubernetes")]


def test_react_case_is_respected(tax):
    jd = "Know ReAct prompting and React."
    m, _, _ = ex.parse_skills([item("ReAct", "ReAct"), item("React", "React")], tax, jd)
    assert {x.skill_id for x in m} == {"react-agent-pattern", "react"}


def test_non_object_items_are_rejected(tax):
    _, _, r = ex.parse_skills(["python"], tax, JD)
    assert r[0]["reason"] == "not an object"


def test_required_already_set_is_never_downgraded_by_a_later_nice_to_have(tax):
    # The reverse of test_duplicate_skill_keeps_one_and_required_wins: once required is
    # recorded for a skill, a later nice_to_have report of the same skill must not
    # overwrite it.
    m, _, _ = ex.parse_skills(
        [
            item("kubernetes", "Kubernetes", "required"),
            item("kubernetes", "Kubernetes", "nice_to_have"),
        ],
        tax,
        JD,
    )
    assert m == [ex.Mention("kubernetes", "required", "Kubernetes")]


def test_duplicate_proposed_skill_keeps_the_required_one(tax):
    # The same "required wins" rule, on the proposed (unmapped) side rather than mentions.
    m, p, _ = ex.parse_skills(
        [item("new:Rust", "Rust", "nice_to_have"), item("new:Rust", "Rust", "required")], tax, JD
    )
    assert m == []
    assert p == [ex.Proposed("Rust", "required", "Rust")]


@pytest.mark.parametrize(
    "bad_item,reason",
    [
        ("not a dict", "not an object"),
        (item("python", "Python", "mandatory"), "bad requirement"),
        (item("python", "text nobody wrote"), "raw_text not found in job text"),
        (item("cobol", "Python"), "unknown skill_id"),  # not new:-prefixed and not resolvable
        (item("new:Unmapped Thing", "LangChain"), None),  # accepted into proposed, not rejected
    ],
)
def test_a_bad_or_unresolved_skill_does_not_stop_the_rest_of_the_list(tax, bad_item, reason):
    # Each `continue` in parse_skills must never become a `break`: one malformed or
    # unmapped item must not silently drop every skill listed after it -- the "job stored
    # with too few skills" class of bug.
    m, _, r = ex.parse_skills([bad_item, item("langchain", "LangChain")], tax, JD)
    assert "langchain" in [x.skill_id for x in m]
    if reason is not None:
        assert r[0]["reason"] == reason


# --- request + version -----------------------------------------------------------


def test_request_uses_auto_tool_choice_and_caches_system_prompt(tax):
    # Forced tool_choice ("tool"/"any") is rejected by current models, so the call asks
    # for the tool in the prompt and relies on `strict` for valid arguments instead.
    req = ex.build_request(tax, JD, "m")
    assert req["tool_choice"] == {"type": "auto"}
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "llms: LLMs [large language models]" in req["system"][0]["text"]
    assert JD in req["messages"][0]["content"]


def test_tool_is_strict_with_closed_schemas(tax):
    # `strict` requires additionalProperties: false plus `required` on every object.
    assert ex.TOOL["strict"] is True
    schema = ex.TOOL["input_schema"]
    assert schema["additionalProperties"] is False
    item = schema["properties"]["skills"]["items"]
    assert item["additionalProperties"] is False
    assert item["required"] == ["skill_id", "requirement", "raw_text", "alternative_group"]


def test_prompt_asks_for_the_tool_call(tax):
    # With tool_choice "auto" the model chooses, so the instruction has to be explicit.
    assert "record_skills" in ex.system_prompt(tax)


def test_extractor_version_changes_with_taxonomy_and_model(tax):
    v1 = ex.extractor_version(tax, "m1")
    assert v1 == ex.extractor_version(tax, "m1")
    assert v1 != ex.extractor_version(tax, "m2")
    bigger = Taxonomy({"version": 8, "skills": [{"id": "python", "display": "Python"}]})
    assert v1 != ex.extractor_version(bigger, "m1")


def test_extractor_version_at_rules_version_zero_matches_pre_change_formula(tax):
    """HIR-309: RULES_VERSION starts at 0 and is omitted from the hash so the stamp stays
    byte-identical until the first tidy-up rule bump (zero re-reads today)."""
    import hashlib

    assert ex.RULES_VERSION == 0
    base = ex.system_prompt(tax) + repr(ex.TOOL) + "m1" + ex.INPUT_FORMAT
    with_summary = (
        base
        + ex.SUMMARY_RULE
        + ex._ASK.pattern
        + ex._NOT_AN_ASK.pattern
        + ex._BULLET.pattern
        + str(ex.SUMMARY_MAX_CHARS)
    )
    assert (
        ex.extractor_version(tax, "m1")
        == f"x2-{hashlib.sha256(with_summary.encode()).hexdigest()[:10]}"
    )
    assert (
        ex.extractor_version(tax, "m1", summary_read=False)
        == f"x2-{hashlib.sha256(base.encode()).hexdigest()[:10]}"
    )


def test_extractor_version_changes_when_rules_version_bumps(tax, monkeypatch):
    """HIR-309: bumping RULES_VERSION produces distinct stamps for each version."""
    v0 = ex.extractor_version(tax, "m1")
    v0_no_summary = ex.extractor_version(tax, "m1", summary_read=False)
    monkeypatch.setattr(ex, "RULES_VERSION", 1)
    v1 = ex.extractor_version(tax, "m1")
    v1_no_summary = ex.extractor_version(tax, "m1", summary_read=False)
    monkeypatch.setattr(ex, "RULES_VERSION", 2)
    v2 = ex.extractor_version(tax, "m1")
    v2_no_summary = ex.extractor_version(tax, "m1", summary_read=False)
    assert len({v0, v1, v2}) == 3
    assert len({v0_no_summary, v1_no_summary, v2_no_summary}) == 3


# --- extract() with a fake client -------------------------------------------------


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.requests = []
        self.messages = self

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.response


def response(items=None, stop="tool_use", name="record_skills", n_blocks=1):
    blocks = [
        SimpleNamespace(type="tool_use", name=name, input={"skills": items or []})
        for _ in range(n_blocks)
    ]
    usage = SimpleNamespace(
        input_tokens=100,
        output_tokens=20,
        cache_read_input_tokens=80,
        cache_creation_input_tokens=0,
    )
    return SimpleNamespace(stop_reason=stop, content=blocks, usage=usage)


def test_extract_end_to_end_with_fake_client(tax):
    client = FakeClient(
        response([item("python", "Python"), item("new:Rust", "Rust", "nice_to_have")])
    )
    out = ex.extract(JD, tax, client, model="m")
    assert [m.skill_id for m in out.mentions] == ["python"]
    assert [p.label for p in out.proposed] == ["Rust"]
    assert out.taxonomy_version == 7
    assert out.extractor_version == ex.extractor_version(tax, "m")
    assert out.usage["cache_read_input_tokens"] == 80
    assert len(client.requests) == 1  # no retries


def test_extract_sends_the_actual_job_text_to_the_model(tax):
    # The request the fake client received must carry the real posting, not a stand-in --
    # a silent jd_text -> None on the way into build_request would still produce a
    # well-formed request and a well-formed (empty) response.
    client = FakeClient(response([item("python", "Python")]))
    ex.extract(JD, tax, client, model="m")
    assert JD in client.requests[0]["messages"][0]["content"]


def test_extract_carries_the_models_whole_tool_call_and_the_model_name(tax):
    """What HIR-170 logs: the tool call as it arrived, including the item validation threw away.

    'new:Rust' becomes a proposal and is not a mention, so raw_output is the only place the
    model's own wording survives — which is the point of keeping it."""
    items = [item("python", "Python"), item("new:Rust", "Rust", "nice_to_have")]
    out = ex.extract(JD, tax, FakeClient(response(items)), model="claude-test-1")
    assert out.model == "claude-test-1"
    assert out.raw_output == {"skills": items}
    assert len(out.raw_output["skills"]) == 2 and len(out.mentions) == 1


@pytest.mark.parametrize(
    "resp",
    [
        response(stop="max_tokens"),
        response(stop="refusal"),
        response(n_blocks=0),
        response(n_blocks=2),
        response(name="other"),
    ],
)
def test_extract_raises_on_anything_but_one_tool_call(tax, resp):
    with pytest.raises(ex.ExtractionError):
        ex.extract(JD, tax, FakeClient(resp), model="m")


def test_extract_raises_on_cutoff_even_with_a_real_partial_tool_call(tax):
    # The parametrized cases above all carry an empty tool call, which would still raise
    # EmptyExtractionError if the stop_reason check were removed entirely -- masking
    # whether that check does anything on its own. A partial call that already carries a
    # real skill only fails because of the stop_reason check, so this is the one that
    # actually proves that this specific rule is doing the work.
    resp = response(items=[item("python", "Python")], stop="max_tokens")
    with pytest.raises(ex.ExtractionError, match="stop_reason"):
        ex.extract(JD, tax, FakeClient(resp), model="m")


def test_extract_raises_on_partial_refusal(tax):
    # The refusal case in the parameterized test has an empty skill list
    # which the empty answer rule rejects it anyway,
    # so only this test depends on the refusal rule.
    resp = response(items=[item("python", "Python")], stop="refusal")
    with pytest.raises(ex.ExtractionError, match="stop_reason"):
        ex.extract(JD, tax, FakeClient(resp), model="m")


def test_extract_raises_when_the_model_answers_with_text_instead_of_calling_the_tool(tax):
    # The failure path "auto" introduces that forced tool_choice could not produce.
    text_only = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="Here are the skills: Python, LLMs.")],
        usage=None,
    )
    with pytest.raises(ex.ExtractionError):
        ex.extract(JD, tax, FakeClient(text_only), model="m")


def test_extract_raises_when_the_tool_call_carries_nothing(tax):
    # HIR-172: a well-formed but entirely empty call is a failed read, not a posting
    # without skills. Raising leaves the job unstamped and puts it in the failed= tally,
    # instead of storing a blank job that nothing downstream ever looks at again.
    with pytest.raises(ex.ExtractionError, match="carried nothing"):
        ex.extract(JD, tax, FakeClient(response([])), model="m")


def test_extract_keeps_zero_skills_when_an_attribute_was_found(tax):
    # The other half of HIR-172: zero skills is legitimate for a posting that still
    # states a seniority, so that stays a success and the job gets stamped.
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [],
            "seniority": "senior",
            "seniority_basis": "stated",
            "seniority_signal": "Senior AI Engineer",
        },
    )
    out = ex.extract(
        SEN_JD,
        tax,
        FakeClient(SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)),
        model="m",
    )
    assert out.mentions == [] and out.seniority.level == "senior"


@pytest.mark.parametrize(
    "items,attr",
    [
        ([item("new:Rust", "Rust", "nice_to_have")], "proposed"),
        ([item("cobol", "Python")], "rejected"),
    ],
)
def test_extract_keeps_a_call_that_found_only_proposed_or_rejected_skills(tax, items, attr):
    # Those are reads that produced something, so they are not the empty shape.
    out = ex.extract(JD, tax, FakeClient(response(items)), model="m")
    assert getattr(out, attr) and out.mentions == []


def test_prompt_contains_no_golden_specific_text(tax):
    # Guard for the AGENTS.md rule: no JD wording copied into the prompt.
    # The production phrases below are dev-Golden wording we deliberately did not copy
    # when the rules they illustrate went into the prompt (DECISIONS 2026-10-29).
    for phrase in (
        "Agentic Coding Patterns",
        "Golden",
        "full-stack competence",
        "Elasticsearch, pgvector",
        "structured operation",
        "production-quality agentic systems",
        "highly relevant",
        "production-oriented LLM workflows",
        "production-grade applications",
        # HIR-178: the appetite rule is illustrated in LABELING.md with the Goldens
        # that motivated it, but the prompt states it generically. These are the
        # dev/held-out JD phrases a first draft of rule 6 copied in by mistake.
        "dive deep into",
        "scikit-learn) and",
        "agentic ecosystems",
        "deepen this expertise",
        "love to hear from you",
        # HIR-541: the senior-only and "names it" rules are stated generically, not with
        # the wording of the postings that motivated them (golden_006, live jobs 2814, 2856).
        "Senior Level: Several years",
        "feature management",
        "tomography",
    ):
        assert phrase not in ex.PRINCIPLES


# --- the appetite rule (HIR-178) -------------------------------------------------

APPETITE_WORDS = (
    "eager to",
    "eagerness to",
    "interest in",
    "interested in",
    "keen to",
    "curious about",
    "excited by",
    "hungry to",
    "willing to learn",
    "ready to learn",
    "readiness to learn",
    "Interesse an",
    "Lust auf",
)


def test_appetite_words_are_named_in_the_prompt_and_the_guide():
    """The rule has to be the same in both places, or the Goldens and the extractor are
    judged by two rules (HIR-178, DECISIONS 2026-11-05)."""
    # Both files wrap prose, so a phrase can straddle a newline: compare on one line.
    flat = lambda s: " ".join(s.split())
    guide = flat((ROOT / "evals" / "LABELING.md").read_text())
    prompt = flat(ex.PRINCIPLES)
    for word in APPETITE_WORDS:
        assert word in prompt, f"{word!r} missing from the extractor prompt"
        assert word in guide, f"{word!r} missing from the labeling guide"


def test_appetite_rule_states_the_nice_to_have_direction():
    # Guards against the rule surviving as prose that no longer says which label it gives.
    assert "Wanting a skill is not having it" in ex.PRINCIPLES
    block = ex.PRINCIPLES.split("Wanting a skill is not having it")[1]
    assert '"nice_to_have" whatever the heading says' in block
    assert "raw_text must include the appetite phrase" in block


def test_guide_lists_the_appetite_rule_in_the_precedence_list():
    guide = (ROOT / "evals" / "LABELING.md").read_text()
    section = guide.split("## requirement:")[1].split("\n## ")[0]
    assert "Four rules, in order of precedence" in section
    assert "3. **Wanting a skill is not having it.**" in section
    assert "4. **A tool named only in the company's own tech stack is `nice_to_have`.**" in section


# --- the stack-section rule (HIR-389) --------------------------------------------

STACK_JD = """Requirements:
- Strong Python
- Experience with LangChain
Our tech stack: Python, Kubernetes, LLMs"""


def test_stack_rule_is_in_the_prompt_and_the_old_required_rule_is_gone():
    """The prompt and the guide must give stack-only tools the same label, or the answer
    keys and the extractor are judged by two rules (HIR-389)."""
    flat = " ".join(ex.PRINCIPLES.split())
    assert 'An unmarked entry in a tech-stack list is "required"' not in flat
    assert "company's own tools or stack" in flat
    block = flat.split("company's own tools or stack")[1]
    assert '"nice_to_have"' in block.split(".")[0] + block.split(".")[1]
    assert "that ask decides its label" in flat
    guide = " ".join((ROOT / "evals" / "LABELING.md").read_text().split())
    assert "unmarked item in a tech-stack list is `required`" not in guide


def test_stack_only_tools_are_stored_nice_to_have_and_a_tool_also_required_stays_required(tax):
    """A posting with a stack section: what the model reads as stack-only stays
    nice-to-have, and a tool both asked for and in the stack keeps its required label even
    when the model also reports the stack mention (one mention per skill, required wins)."""
    client = FakeClient(
        response(
            [
                item("python", "Strong Python"),
                item("python", "Python, Kubernetes", "nice_to_have"),
                item("langchain", "Experience with LangChain"),
                item("kubernetes", "Kubernetes", "nice_to_have"),
                item("llms", "LLMs", "nice_to_have"),
            ]
        )
    )
    out = ex.extract(STACK_JD, tax, client, model="m")
    got = {m.skill_id: m.requirement for m in out.mentions}
    assert got == {
        "python": "required",
        "langchain": "required",
        "kubernetes": "nice_to_have",
        "llms": "nice_to_have",
    }


# --- seniority -------------------------------------------------------------------

SEN_JD = (
    "Senior AI Engineer (m/w/d). Requirements: 5+ years building production ML systems. Python."
)


def test_seniority_stated_with_quoted_signal():
    s = ex.parse_seniority(
        {
            "seniority": "senior",
            "seniority_basis": "stated",
            "seniority_signal": "Senior AI Engineer",
        },
        SEN_JD,
    )
    assert s == ex.Seniority("senior", "stated", "Senior AI Engineer")


def test_seniority_inferred_keeps_level_even_if_signal_is_not_verbatim():
    s = ex.parse_seniority(
        {
            "seniority": "senior",
            "seniority_basis": "inferred",
            "seniority_signal": "five years experience",
        },
        SEN_JD,
    )
    assert s == ex.Seniority("senior", "inferred", None)


def test_seniority_stated_without_signal_is_dropped():
    s = ex.parse_seniority(
        {"seniority": "senior", "seniority_basis": "stated", "seniority_signal": None}, SEN_JD
    )
    assert s == ex.NO_SENIORITY


@pytest.mark.parametrize(
    "data",
    [
        {"seniority": None, "seniority_basis": None, "seniority_signal": None},
        {
            "seniority": "lead",
            "seniority_basis": "stated",
            "seniority_signal": "Senior AI Engineer",
        },
        {"seniority": "mid", "seniority_basis": None, "seniority_signal": None},
        {},
    ],
)
def test_seniority_invalid_or_absent_is_no_seniority(data):
    assert ex.parse_seniority(data, SEN_JD) == ex.NO_SENIORITY


def test_extract_carries_seniority(tax):
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [item("python", "Python")],
            "seniority": "senior",
            "seniority_basis": "stated",
            "seniority_signal": "Senior AI Engineer",
        },
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    out = ex.extract(SEN_JD, tax, FakeClient(resp), model="m")
    assert out.seniority.level == "senior" and [m.skill_id for m in out.mentions] == ["python"]


def test_tool_schema_requires_seniority_fields():
    assert {"seniority", "seniority_basis", "seniority_signal"} <= set(
        ex.TOOL["input_schema"]["required"]
    )
    levels = ex.TOOL["input_schema"]["properties"]["seniority"]["anyOf"]
    assert levels == [
        {"type": "string", "enum": ["intern", "junior", "mid", "senior"]},
        {"type": "null"},
    ]


def _schema_nodes(node):
    """Every dict in the schema tree, so a shape rule can be asserted over all of them."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _schema_nodes(v)
    elif isinstance(node, list):
        for v in node:
            yield from _schema_nodes(v)


def test_no_enum_sits_on_a_union_type():
    """The API 400s on an enum whose values do not all match a union `type`.

    A nullable enum has to be expressed as anyOf, so no node may carry both an `enum`
    and a list-valued `type`.
    """
    for node in _schema_nodes(ex.TOOL["input_schema"]):
        if "enum" in node:
            assert not isinstance(node.get("type"), list), node


# --- German and degree -------------------------------------------------------------

ATTR_JD = (
    "Requirements: M.Sc. in Computer Science or a related field, or equivalent practical experience. "
    "Fluent English; German is a plus. Python."
)


def test_german_stated_with_quote():
    g = ex.parse_german(
        {"german": "nice_to_have", "german_basis": "stated", "german_signal": "German is a plus"},
        ATTR_JD,
    )
    assert g == ex.German("nice_to_have", "stated", "German is a plus")


def test_german_stated_without_a_found_quote_is_not_mentioned():
    assert (
        ex.parse_german(
            {"german": "required", "german_basis": "stated", "german_signal": "fluent German"},
            ATTR_JD,
        )
        == ex.NO_GERMAN
    )
    assert (
        ex.parse_german(
            {"german": "required", "german_basis": "stated", "german_signal": None}, ATTR_JD
        )
        == ex.NO_GERMAN
    )


@pytest.mark.parametrize("signal", [None, "Deutschkenntnisse"])
def test_a_posting_written_in_german_is_not_evidence(signal):
    """HIR-535: the posting's language never makes German required. An "inferred" answer,
    with or without a quote, is not mentioned (jobs 2240, 135: German text, English asked)."""
    g = ex.parse_german(
        {"german": "required", "german_basis": "inferred", "german_signal": signal},
        "Wir suchen... Deutschkenntnisse ... Gute Englischkenntnisse",
    )
    assert g == ex.NO_GERMAN


def test_prompt_says_the_posting_language_is_not_evidence(tax):
    """HIR-535: the reader is told the posting's language is never evidence, and the tool
    schema no longer offers "inferred" as a basis for German."""
    prompt = ex.system_prompt(tax)
    assert "The language the posting is written in is never evidence" in prompt
    assert "posting itself is written in German" not in prompt
    props = ex.TOOL["input_schema"]["properties"]
    assert props["german_basis"]["anyOf"][0]["enum"] == ["stated"]


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"german": None, "german_basis": None, "german_signal": None},
        {"german": "mandatory", "german_basis": "stated", "german_signal": "German is a plus"},
        {"german": "required", "german_basis": None, "german_signal": "German is a plus"},
    ],
)
def test_german_invalid_or_absent(data):
    assert ex.parse_german(data, ATTR_JD) == ex.NO_GERMAN


def test_degree_with_or_equivalent():
    d = ex.parse_degree(
        {
            "degree": "master",
            "degree_requirement": "required",
            "degree_or_equivalent": True,
            "degree_signal": "M.Sc. in Computer Science or a related field, or equivalent practical experience",
        },
        ATTR_JD,
    )
    assert d == ex.Degree(
        "master",
        "required",
        True,
        "M.Sc. in Computer Science or a related field, or equivalent practical experience",
    )


def test_degree_needs_a_quoted_signal():
    assert (
        ex.parse_degree(
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": None,
            },
            ATTR_JD,
        )
        == ex.NO_DEGREE
    )
    assert (
        ex.parse_degree(
            {
                "degree": "master",
                "degree_requirement": "required",
                "degree_or_equivalent": False,
                "degree_signal": "PhD",
            },
            ATTR_JD,
        )
        == ex.NO_DEGREE
    )


@pytest.mark.parametrize(
    "data",
    [
        {},
        {
            "degree": None,
            "degree_requirement": None,
            "degree_or_equivalent": True,
            "degree_signal": "M.Sc.",
        },
        {
            "degree": "diploma",
            "degree_requirement": "required",
            "degree_or_equivalent": False,
            "degree_signal": "M.Sc.",
        },
        {
            "degree": "master",
            "degree_requirement": None,
            "degree_or_equivalent": False,
            "degree_signal": "M.Sc.",
        },
    ],
)
def test_degree_invalid_or_absent(data):
    assert ex.parse_degree(data, ATTR_JD) == ex.NO_DEGREE


def test_extract_carries_german_and_degree(tax):
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [item("python", "Python")],
            "seniority": None,
            "seniority_basis": None,
            "seniority_signal": None,
            "german": "nice_to_have",
            "german_basis": "stated",
            "german_signal": "German is a plus",
            "degree": "master",
            "degree_requirement": "required",
            "degree_or_equivalent": True,
            "degree_signal": "M.Sc. in Computer Science",
        },
    )
    out = ex.extract(
        ATTR_JD,
        tax,
        FakeClient(SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)),
        model="m",
    )
    assert out.german.requirement == "nice_to_have" and out.degree == ex.Degree(
        "master", "required", True, "M.Sc. in Computer Science"
    )


def test_tool_schema_requires_german_and_degree_fields():
    req = set(ex.TOOL["input_schema"]["required"])
    assert {
        "german",
        "german_basis",
        "german_signal",
        "degree",
        "degree_requirement",
        "degree_or_equivalent",
        "degree_signal",
    } <= req
    assert ex.TOOL["input_schema"]["properties"]["degree_or_equivalent"] == {"type": "boolean"}


# A requirement sentence and a responsibility sentence, so the fixture can show that only
# the first grounds a value. The quality-expectation phrasing is here for the same reason.
PROD_JD = (
    "You have shipped production systems and owned them end-to-end. "
    "You will deploy models to production and write production-grade code. "
    "Experience with production ML is a plus."
)


def test_production_required_with_quote():
    pr = ex.parse_production(
        {
            "production": "required",
            "production_basis": "stated",
            "production_signal": "You have shipped production systems",
        },
        PROD_JD,
    )
    assert pr == ex.Production("required", "stated", "You have shipped production systems")


def test_production_nice_to_have_with_quote():
    pr = ex.parse_production(
        {
            "production": "nice_to_have",
            "production_basis": "stated",
            "production_signal": "Experience with production ML is a plus",
        },
        PROD_JD,
    )
    assert pr == ex.Production("nice_to_have", "stated", "Experience with production ML is a plus")


def test_production_without_a_found_quote_is_not_mentioned():
    assert (
        ex.parse_production(
            {
                "production": "required",
                "production_basis": "stated",
                "production_signal": "five years in production",
            },
            PROD_JD,
        )
        == ex.NO_PRODUCTION
    )
    assert (
        ex.parse_production(
            {"production": "required", "production_basis": "stated", "production_signal": None},
            PROD_JD,
        )
        == ex.NO_PRODUCTION
    )


def test_production_has_no_inferred_basis():
    """Unlike German, nothing about the posting's form implies the demand: 'inferred' is invalid."""
    assert (
        ex.parse_production(
            {"production": "required", "production_basis": "inferred", "production_signal": None},
            PROD_JD,
        )
        == ex.NO_PRODUCTION
    )


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"production": None, "production_basis": None, "production_signal": None},
        {
            "production": "mandatory",
            "production_basis": "stated",
            "production_signal": "You have shipped production systems",
        },
        {
            "production": "required",
            "production_basis": None,
            "production_signal": "You have shipped production systems",
        },
    ],
)
def test_production_invalid_or_absent(data):
    assert ex.parse_production(data, PROD_JD) == ex.NO_PRODUCTION


def test_extract_carries_production(tax):
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [item("python", "Python")],
            "seniority": None,
            "seniority_basis": None,
            "seniority_signal": None,
            "german": None,
            "german_basis": None,
            "german_signal": None,
            "degree": None,
            "degree_requirement": None,
            "degree_or_equivalent": False,
            "degree_signal": None,
            "production": "required",
            "production_basis": "stated",
            "production_signal": "You have shipped production systems",
        },
    )
    out = ex.extract(
        PROD_JD,
        tax,
        FakeClient(SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)),
        model="m",
    )
    assert out.production == ex.Production(
        "required", "stated", "You have shipped production systems"
    )


def test_extraction_defaults_to_no_production(tax):
    """A tool call with no production keys at all must not invent a value."""
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [item("python", "Python")],
            "seniority": None,
            "seniority_basis": None,
            "seniority_signal": None,
            "german": None,
            "german_basis": None,
            "german_signal": None,
            "degree": None,
            "degree_requirement": None,
            "degree_or_equivalent": False,
            "degree_signal": None,
        },
    )
    out = ex.extract(
        PROD_JD,
        tax,
        FakeClient(SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)),
        model="m",
    )
    assert out.production == ex.NO_PRODUCTION


def test_tool_schema_requires_production_fields():
    req = set(ex.TOOL["input_schema"]["required"])
    assert {"production", "production_basis", "production_signal"} <= req
    # A nullable enum must be anyOf, and 'stated' is the only basis there is.
    assert ex.TOOL["input_schema"]["properties"]["production_basis"] == {
        "anyOf": [{"type": "string", "enum": ["stated"]}, {"type": "null"}]
    }


def test_prompt_describes_production_markers_and_excludes_responsibilities():
    """Per DECISIONS: describe the positive class, and keep responsibilities out of it."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert 'Markers for "required"' in block
    assert "are responsibilities, null" in block
    assert "write production-grade code" in block


def test_prompt_makes_the_verb_not_the_tense_the_production_test():
    """DECISIONS 2026-10-29: a present ability is the same demand as a past record."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert "The verb carries the demand, not the tense" in block
    assert "a present ability" in block
    # the quality-bar class is still excluded, and the verb is what separates them
    assert "Test the verb" in block


def test_prompt_excludes_a_demand_scoped_to_one_seniority_level():
    """DECISIONS 2026-10-29: golden_006 - a level-scoped demand is not job-wide."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert "scoped to one seniority level" in block
    assert "not a job-wide demand" in block


def test_prompt_counts_building_alone_as_a_production_demand():
    """DECISIONS 2026-10-29: build is a demand verb, and a hyphenated object is still
    production (golden_004, golden_012 were missed when the list stopped at ship/run)."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert "build / ship / operate / deploy / run" in block
    assert "Building alone is enough" in block
    assert "does not weaken" in block


def test_prompt_treats_knowing_about_production_as_a_knowledge_bar():
    """DECISIONS 2026-10-29: golden_006's unscoped MLOps-knowledge bullet is not a demand."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert "knowledge bar, not a demand to have done it" in block


def test_prompt_allows_soft_optional_phrasing_for_nice_to_have():
    """DECISIONS 2026-10-29: the category, not golden_011's wording."""
    block = ex.PRINCIPLES.split("demands production work of the candidate")[1]
    assert "soft phrasing" in block
    assert "relevant, welcome, helpful" in block


def test_prompt_keeps_degrees_and_languages_out_of_skills():
    # Rule 2 still excludes them from skills; the attribute blocks are additive.
    assert (
        "degrees, years of experience" in ex.PRINCIPLES
        and "Also report the degree" in ex.PRINCIPLES
    )


def test_extraction_input_puts_the_title_on_top():
    assert (
        ex.extraction_input("Senior AI Engineer", "We build agents.")
        == "Senior AI Engineer\n\nWe build agents."
    )


def test_extraction_input_leaves_text_that_already_opens_with_the_title():
    text = "AI Engineering - Workingstudent\ncognee · Berlin\n\nWe're looking for builders."
    assert ex.extraction_input("AI Engineering - Workingstudent", text) == text


def test_extraction_input_without_a_title_is_the_text():
    assert ex.extraction_input(None, "Python") == "Python"
    assert ex.extraction_input("  ", "Python") == "Python"


# --- alternative groups (HIR-251) ------------------------------------------------

GROUP_JD = """Requirements:
- Expertise in Python, Rust or Kubernetes, or a similar tool
- Experience with LangChain
Nice to have: React or ReAct"""


def grouped(sid, raw, group, req="required"):
    return {**item(sid, raw, req), "alternative_group": group}


def test_members_of_a_group_keep_its_number_and_a_lone_skill_has_none(tax):
    m, _, _ = ex.parse_skills(
        [
            grouped("python", "Python", 1),
            grouped("kubernetes", "Kubernetes", 1),
            grouped("langchain", "LangChain", None),
        ],
        tax,
        GROUP_JD,
    )
    assert {x.skill_id: x.alternative_group for x in m} == {
        "python": 1,
        "kubernetes": 1,
        "langchain": None,
    }


def test_an_item_without_the_field_is_a_lone_skill(tax):
    """Readings stored before groups existed carry no field; they re-parse unchanged."""
    m, _, _ = ex.parse_skills([item("python", "Python")], tax, GROUP_JD)
    assert m == [ex.Mention("python", "required", "Python", None)]


def test_groups_are_renumbered_from_one_in_the_models_order(tax):
    m, _, _ = ex.parse_skills(
        [
            grouped("python", "Python", 7),
            grouped("kubernetes", "Kubernetes", 7),
            grouped("react", "React", 3, "nice_to_have"),
            grouped("react-agent-pattern", "ReAct", 3, "nice_to_have"),
        ],
        tax,
        GROUP_JD,
    )
    assert {x.skill_id: x.alternative_group for x in m} == {
        "react": 1,
        "react-agent-pattern": 1,
        "python": 2,
        "kubernetes": 2,
    }


def test_a_group_left_with_one_member_loses_its_number(tax):
    """Rust is not in this taxonomy: it goes to the queue, and the group loses its number.
    Rust is still a real option, so Python is not required by itself (HIR-507)."""
    m, p, _ = ex.parse_skills(
        [grouped("python", "Python", 1), grouped("new:Rust", "Rust", 1)], tax, GROUP_JD
    )
    assert m == [ex.Mention("python", "nice_to_have", "Python", None)]
    assert [x.label for x in p] == ["Rust"]


HIR507_JD = """What you'll bring
- Hands-on experience building agentic workflows with AI coding agents (e.g., Claude Code,
  OpenCode, or similar), including platforms such as MLflow
- business intelligence tools (Looker, Tableau, Hex, or similar)
- n8n or Workato automations
- Python, LangChain or Haystack"""


@pytest.fixture
def tax507():
    return Taxonomy(
        {
            "version": 1,
            "skills": [
                {"id": "claude-code", "display": "Claude Code"},
                {"id": "tableau", "display": "Tableau"},
                {"id": "n8n", "display": "n8n"},
                {"id": "python", "display": "Python"},
                {"id": "langchain", "display": "LangChain"},
                {"id": "llamaindex", "display": "LlamaIndex"},
            ],
        }
    )


@pytest.mark.parametrize(
    "known, partner, raw",
    [
        # job 2721: the only coding agent on the skill list, beside OpenCode
        ("claude-code", "new:OpenCode", "Claude Code"),
        # job 2721: Tableau among Looker and Hex, neither on the list
        ("tableau", "new:Hex", "Tableau"),
        # job 2716: "n8n or Workato automations"
        ("n8n", "new:Workato", "n8n or Workato"),
    ],
)
def test_hir507_an_option_beside_off_list_options_is_not_required_alone(
    tax507, known, partner, raw
):
    m, p, _ = ex.parse_skills([grouped(known, raw, 1), grouped(partner, raw, 1)], tax507, HIR507_JD)
    assert m == [ex.Mention(known, "nice_to_have", raw, None)]
    assert len(p) == 1


def test_hir507_an_unknown_skill_id_partner_counts_as_an_off_list_option(tax507):
    """job 2633: Ollama sent as a bare id the list does not have, not as new:Ollama."""
    m, _, r = ex.parse_skills(
        [grouped("claude-code", "Claude Code", 1), grouped("opencode", "OpenCode", 1)],
        tax507,
        HIR507_JD,
    )
    assert m == [ex.Mention("claude-code", "nice_to_have", "Claude Code", None)]
    assert r[0]["reason"] == "unknown skill_id"


def test_hir507_two_listed_options_stay_a_required_group_beside_an_off_list_one(tax507):
    """job 2633's framework list: LangChain, LlamaIndex, Haystack … one group, still required."""
    jd = HIR507_JD + "\n- LangChain, LlamaIndex or Haystack"
    m, _, _ = ex.parse_skills(
        [
            grouped("langchain", "LangChain, LlamaIndex or Haystack", 1),
            grouped("llamaindex", "LangChain, LlamaIndex or Haystack", 1),
            grouped("new:Haystack", "LangChain, LlamaIndex or Haystack", 1),
        ],
        tax507,
        jd,
    )
    assert {x.skill_id: (x.requirement, x.alternative_group) for x in m} == {
        "langchain": ("required", 1),
        "llamaindex": ("required", 1),
    }


def test_hir507_an_off_list_option_in_another_group_changes_nothing(tax507):
    m, _, _ = ex.parse_skills(
        [
            grouped("python", "Python", None),
            grouped("tableau", "Tableau", 1),
            grouped("new:Hex", "Hex", 2),
        ],
        tax507,
        HIR507_JD,
    )
    assert {x.skill_id: x.requirement for x in m} == {"python": "required", "tableau": "required"}


def test_hir507_prompt_and_guide_say_an_example_is_never_required_by_itself():
    """The model and the answer keys must follow the same rule, or every example is a miss."""
    flat = lambda s: " ".join(s.replace("*", "").split())  # noqa: E731
    guide = flat((ROOT / "evals" / "LABELING.md").read_text())
    prompt = flat(ex.PRINCIPLES)
    assert "An example is never required by itself" in guide
    assert "An example is never required by itself" in prompt
    for marker in ('"such as"', '"z. B."', '"or similar"', '"oder vergleichbar"'):
        assert marker in guide and marker in prompt
    assert "new:OpenCode" in prompt


def test_a_rejected_partner_also_leaves_a_lone_member(tax):
    m, _, r = ex.parse_skills(
        [grouped("python", "Python", 1), grouped("kubernetes", "not in the text", 1)], tax, GROUP_JD
    )
    assert m == [ex.Mention("python", "required", "Python", None)] and len(r) == 1


@pytest.mark.parametrize("bad", [0, -1, True, "1", 1.5])
def test_a_malformed_group_number_counts_as_none(tax, bad):
    m, _, _ = ex.parse_skills(
        [grouped("python", "Python", bad), grouped("kubernetes", "Kubernetes", bad)], tax, GROUP_JD
    )
    assert {x.alternative_group for x in m} == {None}


def test_a_standalone_ask_beats_the_same_skill_as_an_option(tax):
    """Asked for on its own and again as one option: it is a requirement by itself."""
    m, _, _ = ex.parse_skills(
        [
            grouped("python", "Python", 1),
            grouped("kubernetes", "Kubernetes", 1),
            grouped("python", "Python", None),
        ],
        tax,
        GROUP_JD,
    )
    assert {x.skill_id: x.alternative_group for x in m} == {"python": None, "kubernetes": None}


def test_required_still_beats_nice_to_have_whatever_the_group(tax):
    m, _, _ = ex.parse_skills(
        [
            grouped("python", "Python", None, "nice_to_have"),
            grouped("python", "Python", 1),
            grouped("kubernetes", "Kubernetes", 1),
        ],
        tax,
        GROUP_JD,
    )
    assert {x.skill_id: (x.requirement, x.alternative_group) for x in m} == {
        "python": ("required", 1),
        "kubernetes": ("required", 1),
    }


def test_the_group_field_is_nullable_without_a_type_list():
    """Strict tool schemas reject a type list combined with other keywords; anyOf is the safe shape."""
    field = ex.TOOL["input_schema"]["properties"]["skills"]["items"]["properties"][
        "alternative_group"
    ]
    assert field["anyOf"] == [{"type": "integer"}, {"type": "null"}]


def test_prompt_states_that_or_similar_adds_no_skill(tax):
    assert '"or similar"' in ex.PRINCIPLES and "add no skill" in ex.PRINCIPLES


def test_prompt_says_grouping_never_drops_the_broad_skill(tax):
    """HIR-251 eval: "a broad skill ... null" read as "omit it" and cost 0.024 recall
    (cloud beside its provider examples). The rule must say the broad skill is still reported."""
    assert "Grouping never removes a skill" in ex.PRINCIPLES
    assert "is still\n   reported, with alternative_group null" in ex.PRINCIPLES


def test_prompt_names_slash_alternative_group_marker():
    """HIR-414: extraction rule 9 must match evals/LABELING.md on X/Y pairs."""
    flat = " ".join(ex.PRINCIPLES.split())
    assert "A slash between two skills of the same kind" in flat
    assert '"Terraform/CloudFormation"' in flat
    assert '"PyTorch/TensorFlow"' in flat
    assert '"CI/CD" is one skill' in flat
    assert '"Power BI/DAX"' in flat


def test_prompt_excludes_degree_fields_and_bare_orchestration():
    """HIR-148: degree fields are not standalone skills and bare infrastructure
    orchestration is not llm-orchestration."""
    flat = " ".join(ex.PRINCIPLES.split())
    assert "Academic fields listed inside a degree requirement" in flat
    assert "outside the degree clause" in flat
    assert 'bare "orchestration" or "workflow orchestration"' in flat
    assert "is not llm-orchestration" in flat


# --- the degree level (HIR-245, HIR-335) ---------------------------------------------


def test_degree_rule_is_the_lowest_level_in_both_prompt_and_guide():
    """The model and the answer keys must record the same level for "Bachelor's or
    Master's", or every two-level posting is a miss (HIR-335)."""
    flat = lambda s: " ".join(s.replace("*", "").split())
    guide = flat((ROOT / "evals" / "LABELING.md").read_text())
    prompt = flat(ex.PRINCIPLES)
    assert "degree is the lowest level named" in prompt
    assert "degree` is the lowest level named" in guide
    assert "highest level named" not in prompt
    for example in ("MS or PhD", "Master's degree (or above)"):
        assert example in prompt and example in guide


# --- the live reader is the one measured (HIR-409) -----------------------------------------


def _model_and_cap(env_model):
    """DEFAULT_MODEL and MAX_TOKENS as a fresh process sees them, so no reload leaks here."""
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "HIRING_RADAR_MODEL"}
    if env_model:
        env["HIRING_RADAR_MODEL"] = env_model
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.extract import DEFAULT_MODEL, MAX_TOKENS; print(DEFAULT_MODEL, MAX_TOKENS)",
        ],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).parent.parent,
    ).stdout.split()
    return out[0], int(out[1])


def test_the_live_reader_is_haiku_at_the_cap_it_was_measured_at():
    """HIR-383 released Haiku 5.5 at an 8192-token cap; a lower cap cuts its readings off."""
    assert _model_and_cap(None) == ("claude-haiku-5-5", 8192)


def test_going_back_is_one_setting():
    assert _model_and_cap("claude-sonnet-5-5")[0] == "claude-sonnet-5-5"


def test_the_live_rules_carry_round_3_verbatim_where_the_trial_put_them():
    """The sealed check (HIR-383) scored the rules with round 3 placed after the closing line.
    Rule 10 stays verbatim right after the closing line; HIR-634 (approved 2026-12-15, option 1)
    amended rule 11 from lowest number to midpoint to match app/seniority.py (HIR-537); HIR-1336
    inserted skill-boundary rules 10a and 10b between rule 10 and rule 11 so rule 11 keeps its
    final recency position."""
    trial = (
        Path(__file__).parent.parent / "evals/experiments/trials/hir-368-round-3.md"
    ).read_text()
    rule10, rule11_raw = trial.strip().split("\n11. ", 1)
    rule11 = ("11. " + rule11_raw).replace(
        '    A range or an open-ended count ("X–Y years", "X or more years", "X+ years") is read at\n'
        "    its lowest number.",
        '    Read a range ("X–Y years") at its midpoint: under 3 is junior, 3 to under 5 is mid,\n'
        '    5 or more is senior. A range from 0 or 1 to 10 or more years ("0 to 10+ years"), or\n'
        "    one whose sentence says it depends on the seniority level, welcomes every level and\n"
        '    decides nothing (null). An open-ended count ("X or more years", "X+ years") is read at\n'
        "    X (under 3 junior, 3 to under 5 mid, 5 or more senior).",
    )
    assert rule11 != "11. " + rule11_raw
    closing = "Do not reply with text.\n\n"
    assert closing in ex.PRINCIPLES
    tail = ex.PRINCIPLES.split(closing, 1)[1]
    assert tail.startswith(rule10 + "\n10a. ")
    assert tail.endswith("\n" + rule11 + "\n")
    between = tail[len(rule10) + 1 : -len(rule11) - 2]
    assert between.startswith("10a. ")
    assert "\n10b. " in between


# --- senior-only parts, and a skill counts only when named (HIR-541) -------------------


def _flat(s):
    return " ".join(s.replace("*", "").split())


def test_hir541_prompt_and_guide_make_a_senior_only_part_nice_to_have():
    """A skill only a senior must bring counts against a junior if stored as required. The
    model and the answer keys must follow the same rule, or the case is always a miss."""
    prompt = _flat(ex.PRINCIPLES)
    guide = _flat((ROOT / "evals" / "LABELING.md").read_text())
    block = prompt.split("scoped to a more senior level than the lowest level")[1]
    assert block.split(".")[0].endswith(
        'is "nice_to_have": a candidate at the lower level can be hired without it'
    )
    assert "also asked for without that scope, that ask decides its label" in block
    assert "A part scoped to a more senior level counts as optional" in guide
    assert "keeps that ask's label" in guide.split("scoped to a more senior level")[1]


def test_hir541_prompt_says_a_skill_counts_only_when_the_text_names_it():
    prompt = _flat(ex.PRINCIPLES)
    guide = _flat((ROOT / "evals" / "LABELING.md").read_text())
    rule3 = prompt.split("3. Map each skill")[1].split(" 4. ")[0]
    assert "Report a skill only when the text names it" in rule3
    for words in (
        "means something else in the posting",
        "stands for something else in the posting's field",
    ):
        assert words in rule3 and words in guide


def test_hir541_readiness_to_learn_in_place_of_experience_is_appetite():
    prompt = _flat(ex.PRINCIPLES)
    block = prompt.split("Wanting a skill is not having it")[1].split("Three limits")[0]
    assert '"knowledge of X or the readiness to learn it"' in block
    assert "readiness to learn it" in _flat((ROOT / "evals" / "LABELING.md").read_text())


def test_hir541_golden_006_senior_level_skills_are_nice_to_have():
    """Live job 24 (UNITY AG, all levels): RAG, fine-tuning and evaluation are asked only in
    the "Senior Level:" bullet. The answer key says nice-to-have and quotes the scope."""
    import json

    g = json.loads((ROOT / "evals" / "goldens" / "golden_006.json").read_text())
    by_id = {e["skill_id"]: e for e in g["expected"]}
    for sid in ("rag", "fine-tuning", "evaluation"):
        assert by_id[sid]["requirement"] == "nice_to_have", sid
        assert by_id[sid]["raw_text"].startswith("Senior Level:")
        assert by_id[sid]["raw_text"] in g["job_description"]
    # Asked of every level, so still required.
    assert by_id["llms"]["requirement"] == "required"
    assert [e["skill_id"] for e in g["expected"]] == sorted(by_id)


# --- separate tracks, pick one (HIR-468) ---------------------------------------------

TRACKS_JD = """Junior Engineer (React / Python / Data)
Choose one of our tracks.
Product track: React and LangChain.
AI track: Python and LLMs.
Data track: Rust.
Everyone: Kubernetes."""


def test_hir468_prompt_reads_separate_tracks_as_one_set_each():
    """A multi-track posting had every track's skills stored as required (Almedia junior
    engineer). The rule must name the case, give that posting as its example, keep the
    skills common to every track out of the sets, and not fire on a title alone."""
    flat = lambda s: " ".join(s.split())  # noqa: E731
    prompt = flat(ex.PRINCIPLES)
    assert "Separate tracks are sets too" in prompt
    assert "Junior Engineer (TypeScript / Python / DevOps / AI / Data)" in prompt
    assert "Each track's skills form one set" in prompt
    assert "A skill the posting asks of every track" in prompt and "is in no set" in prompt
    assert 'A track that names only one skill leaves that skill "nice_to_have"' in prompt
    assert "Several roles in a title are a hint, not the signal" in prompt


def test_hir468_a_two_track_reading_keeps_one_group_per_track(tax):
    """What the rule asks of the model survives parsing: one group per track, and the
    skill asked of every track in none. (Rust, the one-skill track, is off this test's
    skill list, so it is not reported here.)"""
    m, _, r = ex.parse_skills(
        [
            grouped("react", "React", 1),
            grouped("langchain", "LangChain", 1),
            grouped("python", "Python", 2),
            grouped("llms", "LLMs", 2),
            item("kubernetes", "Kubernetes", "required"),
        ],
        tax,
        TRACKS_JD,
    )
    assert r == []
    assert {x.skill_id: (x.requirement, x.alternative_group) for x in m} == {
        "react": ("required", 1),
        "langchain": ("required", 1),
        "python": ("required", 2),
        "llms": ("required", 2),
        "kubernetes": ("required", None),
    }


# --- quote normalization, enum unquoting, non-silent drops (HIR-1144, HIR-888) --------


@pytest.mark.parametrize(
    ("jd_text", "signal"),
    [
        (
            "Requirements: Bachelor\u2019s or Master\u2019s degree in Computer Science.",
            "Bachelor's or Master's degree in Computer Science",
        ),
        (
            "Requirements: Master\u2019s degree in a relevant technical field.",
            "Master's degree in a relevant technical field.",
        ),
        (
            "Requirements: Bachelor\u2018s, Master\u02bcs, or Engineer\u00b4s degree.",
            "Bachelor's, Master's, or Engineer's degree.",
        ),
        (
            "Experience with \u201cproduction LLM\u201d systems is required.",
            'Experience with "production LLM" systems is required.',
        ),
        (
            "Anforderungen: **Studium (B.Sc./M.Sc.)** in Informatik oder vergleichbar.",
            "Studium (B.Sc./M.Sc.) in Informatik",
        ),
    ],
)
def test_quoted_normalizes_typographic_quotes_and_markdown_bold(jd_text, signal):
    assert ex._quoted(signal, jd_text) == signal


def test_quoted_does_not_strip_single_asterisk_or_underscore():
    assert ex._quoted("Studium in Informatik", "Anforderungen: *Studium* in Informatik") is None
    assert ex._quoted("Computer Science", "Degree in Computer_Science.") is None


@pytest.mark.parametrize(
    "signal",
    ["", "   ", "**", "****", " ** ** ", "*****", "...", "—", "()"],
)
def test_quoted_rejects_empty_after_norm_and_non_alnum_signals(signal):
    assert ex._quoted(signal, "Build **ML** systems... — (B.Sc.) *") is None


def test_seniority_uses_quote_normalization():
    s = ex.parse_seniority(
        {
            "seniority": '"senior"',
            "seniority_basis": '"stated"',
            "seniority_signal": "Senior's track",
        },
        "Role: Senior\u2019s track in ML.",
    )
    assert s == ex.Seniority("senior", "stated", "Senior's track")


def test_enum_unquoting_in_german_degree_and_production():
    jd = (
        "Fluent German is required. Bachelor\u2019s or Master\u2019s degree in Computer Science "
        "or equivalent experience. You have shipped production systems."
    )
    g = ex.parse_german(
        {
            "german": '"required"',
            "german_basis": '"stated"',
            "german_signal": "Fluent German is required.",
        },
        jd,
    )
    assert g == ex.German("required", "stated", "Fluent German is required.")

    d = ex.parse_degree(
        {
            "degree": '"bachelor"',
            "degree_requirement": "'required'",
            "degree_or_equivalent": True,
            "degree_signal": "Bachelor's or Master's degree in Computer Science",
        },
        jd,
    )
    assert d == ex.Degree(
        "bachelor", "required", True, "Bachelor's or Master's degree in Computer Science"
    )

    p = ex.parse_production(
        {
            "production": '"required"',
            "production_basis": '"stated"',
            "production_signal": "You have shipped production systems.",
        },
        jd,
    )
    assert p == ex.Production("required", "stated", "You have shipped production systems.")


def test_required_german_and_degree_quote_failures_are_recorded():
    jd = "Build ML systems in Python."
    rejected: list[dict] = []

    g = ex.parse_german(
        {"german": "required", "german_basis": "stated", "german_signal": "Verhandlungssicher"},
        jd,
        rejected=rejected,
    )
    assert g == ex.NO_GERMAN

    d = ex.parse_degree(
        {
            "degree": "master",
            "degree_requirement": "required",
            "degree_or_equivalent": False,
            "degree_signal": "M.Sc. in Computer Science",
        },
        jd,
        rejected=rejected,
    )
    assert d == ex.NO_DEGREE

    # Non-required drops do not record quote_not_found rejects.
    assert (
        ex.parse_german(
            {"german": "nice_to_have", "german_basis": "stated", "german_signal": "missing"},
            jd,
            rejected=rejected,
        )
        == ex.NO_GERMAN
    )
    assert (
        ex.parse_degree(
            {
                "degree": "bachelor",
                "degree_requirement": "nice_to_have",
                "degree_signal": "missing",
            },
            jd,
            rejected=rejected,
        )
        == ex.NO_DEGREE
    )

    assert rejected == [
        {
            "item": {
                "field": "german",
                "value": "required",
                "basis": "stated",
                "raw_text": "Verhandlungssicher",
            },
            "reason": "german_quote_not_found",
        },
        {
            "item": {
                "field": "degree",
                "value": "master",
                "requirement": "required",
                "raw_text": "M.Sc. in Computer Science",
            },
            "reason": "degree_quote_not_found",
        },
    ]


def test_attr_quote_not_found_does_not_suppress_empty_extraction_error(tax):
    jd = "Build production systems in Python."
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [],
            "seniority": None,
            "seniority_basis": None,
            "seniority_signal": None,
            "german": '"required"',
            "german_basis": '"stated"',
            "german_signal": "   ",
            "degree": "bachelor",
            "degree_requirement": "required",
            "degree_or_equivalent": False,
            "degree_signal": "B.Sc. in Computer Science",
            "production": None,
            "production_basis": None,
            "production_signal": None,
        },
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    with pytest.raises(ex.EmptyExtractionError):
        ex.extraction_from_message(resp, tax, jd, model="m")


def test_quote_not_found_rejects_flow_into_store_extraction(tax, tmp_path):
    import json
    from app import db, pipeline

    jd = "Build production systems in Python."
    tool = SimpleNamespace(
        type="tool_use",
        name="record_skills",
        input={
            "skills": [item("python", "Python")],
            "seniority": None,
            "seniority_basis": None,
            "seniority_signal": None,
            "german": '"required"',
            "german_basis": '"stated"',
            "german_signal": "   ",
            "degree": "bachelor",
            "degree_requirement": "required",
            "degree_or_equivalent": False,
            "degree_signal": "B.Sc. in Computer Science",
            "production": None,
            "production_basis": None,
            "production_signal": None,
        },
    )
    resp = SimpleNamespace(stop_reason="tool_use", content=[tool], usage=None)
    extracted = ex.extraction_from_message(resp, tax, jd, model="m")
    assert [r["reason"] for r in extracted.rejected] == [
        "german_quote_not_found",
        "degree_quote_not_found",
    ]

    conn = db.connect(tmp_path / "test.db")
    try:
        db.migrate(conn)
        conn.execute(
            "INSERT INTO job (id, company, title, title_key, description_text,"
            " first_seen, last_seen) VALUES (1, 'Acme', 'AI Engineer', 'ai engineer', ?, "
            " '2026-12-20T00:00:00Z', '2026-12-20T00:00:00Z')",
            (jd,),
        )
        assert pipeline.store_extraction(conn, 1, extracted, model="m", input_text=jd)
        rows = conn.execute(
            "SELECT reason, skill_id, raw_text, item FROM extraction_reject"
            " WHERE job_id = 1 ORDER BY id"
        ).fetchall()
        assert len(rows) == 2
        assert rows[0]["reason"] == "german_quote_not_found"
        assert rows[0]["skill_id"] is None
        assert rows[0]["raw_text"] is None
        assert json.loads(rows[0]["item"])["field"] == "german"
        assert rows[1]["reason"] == "degree_quote_not_found"
        assert rows[1]["skill_id"] is None
        assert rows[1]["raw_text"] == "B.Sc. in Computer Science"
        assert json.loads(rows[1]["item"])["field"] == "degree"
    finally:
        conn.close()


def test_negative_and_preferred_cases_never_promoted_to_required():
    jd = (
        "German is not required. Fluent German or English is a plus. "
        "A Master's degree is preferred."
    )
    g1 = ex.parse_german(
        {
            "german": "nice_to_have",
            "german_basis": "stated",
            "german_signal": "German is not required",
        },
        jd,
    )
    g2 = ex.parse_german(
        {
            "german": "nice_to_have",
            "german_basis": "stated",
            "german_signal": "Fluent German or English is a plus",
        },
        jd,
    )
    d = ex.parse_degree(
        {
            "degree": "master",
            "degree_requirement": "nice_to_have",
            "degree_or_equivalent": False,
            "degree_signal": "A Master's degree is preferred.",
        },
        jd,
    )
    assert g1.requirement == "nice_to_have"
    assert g2.requirement == "nice_to_have"
    assert d.requirement == "nice_to_have"


# --- degree rules: current enrolment, preferred markers, field-of-study (HIR-571) ------


def test_hir571_prompt_covers_enrolment_preferred_and_field_of_study():
    from pathlib import Path

    flat = " ".join(ex.PRINCIPLES.split())
    guide = " ".join(
        (Path(__file__).resolve().parent.parent / "evals/LABELING.md").read_text().split()
    )
    for phrase in (
        "Current enrolment is not a completed degree requirement",
        "currently studying",
        "enrolled in",
        "currently studying or recently completed a degree",
        "different role",
        "bij voorkeur",
        "preferably",
        "oder vergleichbar",
        "non-degree qualification",
    ):
        assert phrase in flat, f"missing in PRINCIPLES: {phrase!r}"
        assert phrase in guide, f"missing in LABELING.md: {phrase!r}"


def test_hir571_golden_002_relabelled_to_null_degree():
    import json
    from pathlib import Path

    golden = json.loads(
        (Path(__file__).resolve().parent.parent / "evals/goldens/golden_002.json").read_text()
    )
    assert golden["degree"] is None
    assert golden["degree_requirement"] is None
    assert golden["degree_or_equivalent"] is False
    assert golden["degree_signal"] is None


# --- seniority midpoint rule in prompt, guide, and golden_057 (HIR-634) ---------------


def test_hir634_prompt_and_guide_use_midpoint_matching_seniority_py():
    import json
    from pathlib import Path

    from app import seniority

    flat = " ".join(ex.PRINCIPLES.split())
    guide = " ".join(
        (Path(__file__).resolve().parent.parent / "evals/LABELING.md").read_text().split()
    )
    assert "lowest number" not in flat
    assert "read a range at its midpoint" in flat
    assert "under 3 is junior, 3 to under 5 is mid, 5 or more is senior" in flat
    assert "0 to 10+ years" in flat
    assert "depends on the seniority level" in flat
    assert "midpoint" in guide
    assert "under 3 years" in guide
    assert "3 to under 5 years" in guide
    assert "5 or more years" in guide
    assert "depending on seniority level" in guide

    golden = json.loads(
        (Path(__file__).resolve().parent.parent / "evals/goldens/golden_057.json").read_text()
    )
    assert golden["seniority"] == "senior"
    assert golden["seniority_basis"] == "inferred"
    assert golden["seniority_signal"] == "3-7 years of experience"
    # Prompt/guide/golden agree with seniority.settle().
    settled, basis, _ = seniority.settle(
        "Machine Learning Engineer",
        "mid",
        "inferred",
        golden["seniority_signal"],
        golden["job_description"],
    )
    assert (settled, basis) == (golden["seniority"], golden["seniority_basis"])


# --- production rules: shipped, not just notebooks, im produktiven Einsatz (HIR-572) --


def test_hir572_prompt_and_guide_cover_shipped_notebooks_and_produktiven_einsatz():
    from pathlib import Path

    flat = " ".join(ex.PRINCIPLES.split())
    guide = " ".join(
        (Path(__file__).resolve().parent.parent / "evals/LABELING.md").read_text().split()
    )
    for phrase in (
        "you've shipped",
        "into production, not just notebooks",
        "im produktiven Einsatz",
        "Prompts… im produktiven Einsatz verbessert",
    ):
        assert phrase in flat, f"missing in PRINCIPLES: {phrase!r}"
        assert phrase in guide, f"missing in LABELING.md: {phrase!r}"
    for reverse in (
        "you will deploy models to production",
        "von der Idee bis zum produktiven Einsatz",
        "write production-grade code",
    ):
        assert reverse in flat, f"missing reverse rule in PRINCIPLES: {reverse!r}"
        assert reverse in guide, f"missing reverse rule in LABELING.md: {reverse!r}"
    assert "sichere, skalierbare Systeme bereitstellen" in guide
    assert "hands-on building the product" in guide
    for rule in (
        "Building alone is enough",
        "production-oriented",
        "appreciated",
        "of interest",
        "scoped to one seniority level in a posting open to several levels",
    ):
        assert rule in flat, f"missing existing rule in PRINCIPLES: {rule!r}"
        assert rule in guide, f"missing existing rule in LABELING.md: {rule!r}"


# --- Rule 2 YoE-skill clarification (HIR-334) ----------------------------------------


def test_hir334_rule2_extracts_skills_inside_yoe_clauses_but_excludes_titles():
    """HIR-334: Rule 2 clarifies that technical skills named inside years-of-experience
    clauses are still skills, while the year count and job titles stay excluded."""
    flat = " ".join(ex.PRINCIPLES.split())
    rule2 = flat.split("2. A skill is")[1].split("3. Map each skill")[0]
    assert "outside the degree clause." in rule2
    assert "technical skills named inside a years-of-experience requirement" in rule2
    assert '"4+ years of software engineering, machine learning, or applied AI experience"' in rule2
    assert '"7+ years of data science experience"' in rule2
    assert "report each skill named there" in rule2
    assert '"3+ years as a software engineer"' in rule2
    assert rule2.index("outside the degree clause.") < rule2.index(
        "technical skills named inside a years-of-experience requirement"
    )


# --- Skill boundaries and production precision (HIR-1336) ----------------------------


def test_hir1336_prompt_hillclimb_rules_and_extractor_version():
    """HIR-1336: production precision bullet and skill-boundary rules 10a/10b appear in
    system_prompt(Taxonomy.load()), Rule 11 stays at the end of PRINCIPLES, and
    extractor_version changes cleanly from x2-029b652215."""
    import re

    live_tax = Taxonomy.load()
    prompt = ex.system_prompt(live_tax)
    flat = " ".join(prompt.split())

    for phrase in (
        "Explicit production wording is required:",
        "Never infer production from building products without production wording",
        'German "produktiver Einsatz" meaning productive daily use of a tool',
        "10a. Three skill boundaries override broad-word matches (rule 10) and loose taxonomy aliases:",
        "Never report `ai-ml` for bare",
        "Never report `apis` for consuming, calling, ingesting from, or integrating",
        "`ai-developer-tooling`: requires explicit coding, software-development, or coding-agent scope",
        "10b. Do not drop `software-engineering` or `ai-deployment`",
        "Still exclude bare",
        'do NOT report `ai-deployment` for generic "building/implementing/operating production AI/ML systems" without a deploy/ship/productize verb',
    ):
        assert phrase in flat, f"missing in system_prompt: {phrase!r}"

    # Rule 11 (seniority) remains last in PRINCIPLES after rules 10a and 10b.
    assert ex.PRINCIPLES.index("10. A broad skill") < ex.PRINCIPLES.index("10a. Three skill")
    assert ex.PRINCIPLES.index("10a. Three skill") < ex.PRINCIPLES.index("10b. Do not drop")
    assert ex.PRINCIPLES.index("10b. Do not drop") < ex.PRINCIPLES.index("11. For seniority")
    assert ex.PRINCIPLES.rstrip().endswith(
        "X (under 3 junior, 3 to under 5 mid, 5 or more senior)."
    )

    version = ex.extractor_version(live_tax, ex.DEFAULT_MODEL)
    assert version != "x2-029b652215"
    assert re.fullmatch(r"x2-[0-9a-f]{10}", version), version
