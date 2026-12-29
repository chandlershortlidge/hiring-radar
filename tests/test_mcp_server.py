"""The MCP server (HIR-338). The pattern for the next tool: a test that calls the tool
directly, a parity test against the dashboard's own endpoint, and a schema test that the
tool accepts exactly the API's values. The end-to-end test at the bottom goes through a
real MCP client over HTTP and covers every tool at once."""

import asyncio
import json
import re
import sqlite3
import threading
import time
import types
import typing
from pathlib import Path

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server.mcpserver.exceptions import ToolError

from app import db, geo, mcp_output, mcp_server, mcp_usage, queries as q
from app.api import create_app
from app.geo import CITIES, REMOTE_EU
from app.extract import Extraction, Mention, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting
from app.taxonomy import Taxonomy
from tests.test_api import TAX
from tests.test_queries import NOW, add, ts

# Jobs chosen so every filter the tests use keeps some and drops some.
JOBS = [
    ("Acme", "AI Engineer", "Berlin", ts(1), [("python", "required"), ("rag", "required")], "mid"),
    (
        "Beta",
        "AI Engineer",
        "Berlin",
        ts(2),
        [("python", "required"), ("rag", "nice_to_have")],
        "senior",
    ),
    ("Gamma", "ML Engineer", "Berlin", ts(2), [("rag", "required"), ("aws", "required")], "junior"),
    ("Delta", "AI Engineer", "San Francisco", ts(0), [("rag", "required")], "mid"),
    ("Old", "AI Engineer", "Berlin", ts(200), [("rag", "required")], "mid"),  # long closed
]


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    for company, title, city, when, skills, seniority in JOBS:
        add(c, company, title, city, "greenhouse", when, skills, seniority)
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)
    return path


@pytest.fixture
def server(db_path):
    return mcp_server.build_server(db_path, TAX, lambda: NOW)


def plain(value):
    """`value` with the untrusted marker taken off every company name and title (HIR-1048),
    so a test can compare the names themselves. tests/test_mcp_output.py checks the marker."""
    if isinstance(value, str):
        prefix, suffix = f"{mcp_output.NAME_BEGIN} ", f" {mcp_output.NAME_END}"
        if value.startswith(prefix) and value.endswith(suffix):
            return value[len(prefix) : -len(suffix)]
        return value
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value


def call(server, tool: str, **args):
    """Call a tool the way the MCP server does, minus the transport; company names and
    titles come back without their untrusted marker (`plain`)."""
    result = asyncio.run(server.call_tool(tool, args))
    if result.structured_content is not None:
        result.structured_content = plain(result.structured_content)
    return result


def search(server, **args) -> dict:
    return call(server, "search_jobs", **args).structured_content


# --- search_jobs ---------------------------------------------------------------------


def test_search_jobs_filters_and_shape(server):
    r = search(server, skills=["RAG"], city=["Berlin"], family=["ai-engineer"])
    assert r["total"] == 1 and [j["company"] for j in r["jobs"]] == ["Acme"]
    job = r["jobs"][0]
    assert job["places"] == ["Berlin"] and job["status"] == "open" and job["seniority"] == "mid"
    assert job["required_skills"] == ["python", "rag"] and job["nice_to_have_skills"] == []
    assert job["first_seen"] == ts(1)[:10] and job["degree"] is None
    # "all" also counts a skill that is only nice-to-have; "30d"/"all" reach closed jobs.
    assert search(server, skills=["rag"], city=["Berlin"], requirement="all")["total"] == 3
    assert search(server, skills=["rag"], window="all")["total"] == 4
    assert {j["status"] for j in search(server, window="all")["jobs"]} == {"open", "closed"}


def test_search_jobs_accepts_skill_names_and_aliases(server):
    by_id = search(server, skills=["rag"])
    assert (
        search(server, skills=["Retrieval Augmented Generation"])
        == by_id
        == search(server, skills=["RAG"])
    )


def test_search_jobs_rejects_what_the_api_rejects(server):
    with pytest.raises(ToolError, match=r"unknown skill 'ragg'; did you mean rag"):
        call(server, "search_jobs", skills=["ragg"])
    with pytest.raises(ToolError, match="limit"):
        call(server, "search_jobs", limit=51)
    with pytest.raises(ToolError):  # not one of the schema's values
        call(server, "search_jobs", seniority=["principal"])


def test_search_jobs_refuses_a_text_of_only_symbols(server):
    """HIR-840: "&" has no word to find; ignoring it would silently list every job."""
    for text in ("&", " / - "):
        with pytest.raises(ToolError, match="text must name at least one word"):
            call(server, "search_jobs", text=text)
    assert (
        search(server, text="rag & python")["total"] == search(server, text="rag python")["total"]
    )
    assert search(server, text="")["total"] == search(server)["total"]  # blank: no text filter


def test_a_very_long_text_is_refused_at_once_with_a_clear_error(server):
    """HIR-1009: the full-text search slows down with every word (80,000 words took 40s on
    the bench, a 3 MB text never finished), so one request could tie up the server. A text
    past MAX_TEXT is refused before any search; one at the limit is still searched."""
    long_text = "word " * (mcp_server.MAX_TEXT // 5 + 1)
    for tool in ("search_jobs", "search_postings"):
        started = time.monotonic()
        with pytest.raises(
            ToolError, match=f"text must be at most {mcp_server.MAX_TEXT} characters"
        ):
            call(server, tool, text=long_text)
        assert time.monotonic() - started < 1
    at_limit = ("rag " * (mcp_server.MAX_TEXT // 4))[: mcp_server.MAX_TEXT]
    assert len(at_limit) == mcp_server.MAX_TEXT
    assert not call(server, "search_jobs", text=at_limit).is_error
    assert "text_too_long" in mcp_usage.ERROR_CODES


def test_search_jobs_pages(server):
    first, second = search(server, limit=2), search(server, limit=2, offset=2)
    assert first["total"] == second["total"] == 4
    assert {j["id"] for j in first["jobs"]}.isdisjoint(j["id"] for j in second["jobs"])


@pytest.mark.parametrize(
    "args, params",
    [
        ({}, {}),
        ({"skills": ["rag"], "city": ["Berlin"]}, {"skill": "rag", "city": "Berlin"}),
        (
            {"skills": ["rag", "python"], "requirement": "all"},
            {"skill": ["rag", "python"], "requirement": "all"},
        ),
        (
            {"seniority": ["mid", "senior"], "sort": "company"},
            {"seniority": ["mid", "senior"], "sort": "company"},
        ),
        ({"family": ["ml-engineer"], "window": "all"}, {"family": "ml-engineer", "window": "all"}),
        (
            {"german": "not_required", "degree": "open", "production": "any"},
            {"german": "not_required", "degree": "open", "production": "any"},
        ),
        ({"company_or_title": "acm", "text": "posting"}, {"q": "acm", "text": "posting"}),
        ({"limit": 2, "offset": 1, "window": "all"}, {"limit": 2, "offset": 1, "window": "all"}),
    ],
)
def test_search_jobs_matches_the_dashboard_job_list(db_path, server, args, params):
    """Same filters → the same jobs in the same order, and the same total, as /api/jobs."""
    api = TestClient(create_app(db_path, TAX)).get("/api/jobs", params=params).json()
    tool = search(server, **args)
    assert tool["total"] == api["total"]
    assert [j["id"] for j in tool["jobs"]] == [j["id"] for j in api["jobs"]]
    for t, a in zip(tool["jobs"], api["jobs"]):
        assert (t["required_skills"], t["nice_to_have_skills"], t["status"]) == (
            a["required_skills"],
            a["nice_skills"],
            a["status"],
        )


# --- search_postings ------------------------------------------------------------------
# Each JOBS posting's text names its company, title and skills ("Acme AI Engineer wants
# python, rag ..."), so a skill id doubles as a word to search for.


def postings(server, **args) -> dict:
    return call(server, "search_postings", **args).structured_content


def test_search_postings_counts_matches_per_city_and_career_track(server):
    r = postings(server, text="rag")
    assert r["total"] == 4  # Old mentions rag too, but is closed
    assert r["by_city"] == {"Berlin": 3, "San Francisco": 1}
    assert r["by_family"] == {"ai-engineer": 3, "ml-engineer": 1}
    assert list(r["by_city"]) == ["Berlin", "San Francisco"]  # largest first
    assert {j["company"] for j in r["jobs"]} == {"Acme", "Beta", "Gamma", "Delta"}
    assert r["jobs"][0].keys() == search(server)["jobs"][0].keys()  # the same shape as search_jobs
    # Every word must appear; window "all" reaches closed jobs.
    assert postings(server, text="rag python")["total"] == 2
    # A symbol on its own is not a word to find (HIR-840): "rag & python" found nothing.
    assert postings(server, text="rag & python")["total"] == 2
    assert postings(server, text="rag /")["total"] == 4
    assert postings(server, text="RAG", window="all")["total"] == 5


def test_search_postings_counts_only_the_chosen_places(db_path, server):
    """A job posted for several places counts in each; a city filter keeps only those."""
    c = db.connect(db_path)
    c.execute("INSERT INTO job_place (job_id, place) VALUES (?, 'Munich')", (acme_id(server),))
    c.commit()
    c.close()
    everywhere = postings(server, text="python")
    assert everywhere["total"] == 2 and everywhere["by_city"] == {"Berlin": 2, "Munich": 1}
    assert postings(server, text="python", city=["Munich"])["by_city"] == {"Munich": 1}
    assert postings(server, text="python", city=["Berlin"])["by_city"] == {"Berlin": 2}


def test_search_postings_with_limit_zero_returns_only_the_counts(server):
    r = postings(server, text="rag", limit=0)
    assert r["total"] == 4 and r["jobs"] == [] and r["by_city"]["Berlin"] == 3


def test_search_postings_finds_nothing_for_a_word_no_posting_has(server):
    assert postings(server, text="kubernetes") == {
        "total": 0,
        "by_city": {},
        "by_family": {},
        "offset": 0,
        "jobs": [],
    }


def test_search_postings_rejects_what_search_jobs_rejects_and_an_empty_text(server):
    for text in ("", "   ", '""', "&", " / - "):
        with pytest.raises(ToolError, match="text must name at least one word"):
            call(server, "search_postings", text=text)
    with pytest.raises(ToolError, match=r"unknown skill 'ragg'"):
        call(server, "search_postings", text="rag", skills=["ragg"])
    with pytest.raises(ToolError, match="limit"):
        call(server, "search_postings", text="rag", limit=51)
    with pytest.raises(ToolError, match="offset"):
        call(server, "search_postings", text="rag", offset=-1)
    with pytest.raises(ToolError):  # not one of the schema's values
        call(server, "search_postings", text="rag", seniority=["principal"])


@pytest.mark.parametrize(
    "args",
    [
        {"text": "rag"},
        {"text": "rag", "city": ["Berlin"], "family": ["ai-engineer"]},
        {"text": "rag", "skills": ["python"], "requirement": "all", "sort": "company"},
        {"text": "posting body", "window": "all", "seniority": ["mid"], "company_or_title": "a"},
        {"text": "rag", "limit": 2, "offset": 1, "window": "all"},
    ],
)
def test_search_postings_lists_what_search_jobs_lists(server, args):
    """The same filters give the same total and the same jobs, in the same order, as
    search_jobs with the same text, so the counts and the list cannot disagree."""
    tool, jobs = postings(server, **args), search(server, **args)
    assert tool["total"] == jobs["total"] and tool["jobs"] == jobs["jobs"]
    assert sum(tool["by_family"].values()) == tool["total"]  # every JOBS posting has a track


def test_search_postings_accepts_exactly_the_search_jobs_values(server):
    hints = typing.get_type_hints(server._tool_manager.get_tool("search_postings").fn)
    jobs = typing.get_type_hints(server._tool_manager.get_tool("search_jobs").fn)
    assert hints == jobs | {"text": str}
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "search_postings")
    assert tool.input_schema["required"] == ["text"] and tool.annotations.read_only_hint is True


# --- get_job ------------------------------------------------------------------------


def acme_id(server) -> int:
    """The id of the first job in JOBS (Acme: python and rag required, mid, Berlin)."""
    return search(server, company_or_title="Acme")["jobs"][0]["id"]


def test_get_job_returns_the_job_and_its_skills(server):
    job = call(server, "get_job", job_id=acme_id(server)).structured_content
    assert (job["company"], job["title"], job["places"]) == ("Acme", "AI Engineer", ["Berlin"])
    assert (job["status"], job["seniority"], job["first_seen"]) == ("open", "mid", ts(1)[:10])
    assert job["required_skills"] == ["python", "rag"] and job["nice_to_have_skills"] == []
    assert job["degree"] is None


def test_get_job_matches_the_dashboard_job_page(db_path, server):
    """Same job → the same details as GET /api/jobs/{id}."""
    job_id = acme_id(server)
    api = TestClient(create_app(db_path, TAX)).get(f"/api/jobs/{job_id}").json()
    tool = call(server, "get_job", job_id=job_id).structured_content
    assert (tool["company"], tool["title"], tool["status"]) == (
        api["company"],
        api["title"],
        api["status"],
    )
    assert tool["required_skills"] == [
        s["skill_id"] for s in api["skills"] if s["requirement"] == "required"
    ]
    assert tool["nice_to_have_skills"] == [
        s["skill_id"] for s in api["skills"] if s["requirement"] == "nice_to_have"
    ]


def test_get_job_rejects_an_id_that_does_not_exist(server):
    with pytest.raises(ToolError, match="no job with id 99999"):
        call(server, "get_job", job_id=99999)


# Groups of alternatives (HIR-485). Babel asks for Python, and AWS or Docker (the posting's
# "AWS or Azure", with ids the test skill list has). Lyceum's whole ask is one group, as
# job 2063's "vLLM, SGLang, ... or GPU, cloud and Linux" was read.
GROUPED = {
    "Babel": [("python", None), ("aws", 1), ("docker", 1)],
    "Lyceum": [("rag", 1), ("llms", 1), ("aws", 1)],
}


@pytest.fixture
def grouped_server(db_path):
    c = db.connect(db_path)
    for company, mentions in GROUPED.items():
        job_id = add(c, company, "AI Engineer", "Berlin", "greenhouse", ts(1), [], "mid")
        store_extraction(
            c,
            job_id,
            Extraction(
                seniority=Seniority("mid", "stated", "mid"),
                mentions=[Mention(sid, "required", sid, group) for sid, group in mentions]
                + [Mention("llms", "nice_to_have", "llms")] * (company == "Babel"),
                proposed=[],
                extractor_version="t",
                taxonomy_version=3,
            ),
        )
    c.close()
    return mcp_server.build_server(db_path, TAX, lambda: NOW)


def job_of(server, company: str) -> dict:
    job_id = search(server, company_or_title=company)["jobs"][0]["id"]
    return call(server, "get_job", job_id=job_id).structured_content | {"id": job_id}


def test_get_job_writes_a_group_of_alternatives_as_one_requirement(grouped_server):
    babel, lyceum = job_of(grouped_server, "Babel"), job_of(grouped_server, "Lyceum")
    assert babel["required_skills"] == ["python", ["aws", "docker"]]
    assert lyceum["required_skills"] == [["aws", "llms", "rag"]]
    assert babel["nice_to_have_skills"] == ["llms"]
    # A job with no group is still a plain list of ids.
    assert job_of(grouped_server, "Acme")["required_skills"] == ["python", "rag"]
    # search_jobs writes the same job the same way.
    listed = {j["company"]: j for j in search(grouped_server, window="all")["jobs"]}
    for company in ("Babel", "Lyceum", "Acme"):
        assert (
            listed[company]["required_skills"] == job_of(grouped_server, company)["required_skills"]
        )


@pytest.mark.parametrize("company", ["Babel", "Lyceum", "Acme"])
def test_get_job_counts_requirements_as_match_profile_does(grouped_server, company):
    """The requirements get_job lists are match_profile's total for the job, with or
    without a group."""
    job = job_of(grouped_server, company)
    ranked = call(grouped_server, "match_profile", skills=["python"], limit=50).structured_content[
        "jobs"
    ]
    total = next(j["total"] for j in ranked if j["id"] == job["id"])
    assert len(job["required_skills"]) == total
    assert total == {"Babel": 2, "Lyceum": 1, "Acme": 2}[company]


# Nice-to-have groups (HIR-487): Cobalt requires Python and would like Docker, and AWS or
# Azure ("nice to have: AWS or Azure"). Its required list has no group.
@pytest.fixture
def nice_grouped_server(db_path):
    c = db.connect(db_path)
    job_id = add(c, "Cobalt", "AI Engineer", "Berlin", "greenhouse", ts(1), [], "mid")
    store_extraction(
        c,
        job_id,
        Extraction(
            seniority=Seniority("mid", "stated", "mid"),
            mentions=[
                Mention("python", "required", "python"),
                Mention("docker", "nice_to_have", "docker"),
                Mention("aws", "nice_to_have", "aws", 1),
                Mention("azure", "nice_to_have", "azure", 1),
            ],
            proposed=[],
            extractor_version="t",
            taxonomy_version=3,
        ),
    )
    c.close()
    return mcp_server.build_server(db_path, TAX, lambda: NOW)


def test_a_nice_to_have_group_is_one_item_in_every_job_tool(nice_grouped_server):
    server = nice_grouped_server
    cobalt = job_of(server, "Cobalt")
    assert cobalt["nice_to_have_skills"] == ["docker", ["aws", "azure"]]
    assert cobalt["required_skills"] == ["python"]
    listed = search(server, company_or_title="Cobalt")["jobs"][0]
    assert listed["nice_to_have_skills"] == ["docker", ["aws", "azure"]]
    found = call(server, "search_postings", text="Cobalt").structured_content["jobs"]
    assert [j["nice_to_have_skills"] for j in found] == [["docker", ["aws", "azure"]]]
    # A job with no nice-to-have group keeps a plain list of ids, in all three tools.
    assert job_of(server, "Beta")["nice_to_have_skills"] == ["rag"]
    assert search(server, company_or_title="Beta")["jobs"][0]["nice_to_have_skills"] == ["rag"]
    assert call(server, "search_postings", text="Beta").structured_content["jobs"][0][
        "nice_to_have_skills"
    ] == ["rag"]
    # The score is untouched: a nice-to-have group never counts as a requirement.
    ranked = call(server, "match_profile", skills=["python"], limit=50).structured_content["jobs"]
    assert next(j for j in ranked if j["company"] == "Cobalt")["total"] == 1


# A snake_case name read as a tool: one with a tool verb in front (get_, search_, ...), or
# any snake_case name where the text uses it as a tool: "use X", "call X", "as X", "than X",
# "X tool", "X(", "X's". Field names in a list ("required_skills and
# nice_to_have_skills") are none of these, so they are not taken for tools (HIR-1109: the
# verb prefix alone missed "Use top_skills for ...", and three of the seven real tools,
# related_skills, rising_skills and skill_demand, have no such verb).
_SNAKE = r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+"
_TOOL_NAME = re.compile(
    rf"\b(?:get|search|list|match|find|fetch|read)_[a-z_]+\b"
    rf"|\b(?:use|call|try|see|as|as in|than|via)\s+({_SNAKE})\b"
    rf"|\b({_SNAKE})(?=\(|'s\b|\s+tool\b)",
    re.IGNORECASE,
)


def tool_names_in(text: str) -> set[str]:
    """The snake_case names a description uses as tool names."""
    return {next((g for g in m.groups() if g), m.group(0)) for m in _TOOL_NAME.finditer(text)}


def test_tool_names_in_reads_a_name_used_as_a_tool_and_not_a_field():
    # HIR-1109: a name with no tool verb in front is still a tool name when the text calls it.
    assert tool_names_in("Use top_skills for the ranking.") == {"top_skills"}
    assert tool_names_in("the same filters as skill_demnd, with") == {"skill_demnd"}
    assert tool_names_in('Example: top_skills(city=["Berlin"])') == {"top_skills"}
    assert tool_names_in("never count toward top_skills's score") == {"top_skills"}
    assert tool_names_in("call get_taxonomy first") == {"get_taxonomy"}
    assert tool_names_in("the top_skills tool ranks them") == {"top_skills"}
    # Field names listed or defined are not tool names.
    assert tool_names_in("url, required_skills and nice_to_have_skills, german") == set()
    assert tool_names_in("- salary_n and median_salary_mid: as above") == set()
    assert tool_names_in("how many of the selected_count jobs list it") == set()


def test_descriptions_only_name_tools_the_server_offers(server):
    # HIR-864: match_profile told assistants to call get_taxonomy, a dashboard route that
    # is not a tool here, so following it earned an "unknown tool" refusal. Any name a
    # tool or resource description uses as a tool must be a registered tool.
    tools = asyncio.run(server.list_tools())
    resources = asyncio.run(server.list_resources())
    offered = {t.name for t in tools}
    texts = [t.description or "" for t in tools] + [r.description or "" for r in resources]
    named = set().union(*(tool_names_in(text) for text in texts))
    assert named, "the pattern should find tool names in the descriptions"
    # Tools with no verb in front are recognised too, not only get_/search_/match_.
    assert {"skill_demand", "search_jobs", "get_job", "match_profile"} <= named
    assert named <= offered, f"descriptions name tools the server lacks: {named - offered}"
    match = next(t for t in tools if t.name == "match_profile").description
    assert mcp_server.SKILLS_URI in match


# Every snake_case name the descriptions use that is neither a tool nor a tool's input: the
# fields of the answers and their status words. Written out, so a new name in a description
# has to be put here or be a real tool (HIR-1212: the pattern above missed 8 of 31 tool
# mentions, such as "like top_skills;" and "top_skills is one snapshot").
NOT_TOOLS = {
    "base_pct", "by_city", "by_family", "current_count", "current_share",
    "description_text", "few_jobs", "few_skills_listed", "first_seen", "gated_by",
    "last_seen", "median_salary_mid", "missing_required", "new_city",
    "nice_to_have_skills", "not_enough_data", "not_read_yet", "not_required", "open_jobs",
    "previous_count", "previous_share", "rank_score", "ready_from", "required_skills",
    "salary_n", "selected_count", "skill_id", "window_days",
}  # fmt: skip


def _inputs(schema) -> set[str]:
    """Every property name anywhere in a tool's input schema."""
    if isinstance(schema, dict):
        own = (
            set(schema.get("properties", {}))
            if isinstance(schema.get("properties"), dict)
            else set()
        )
        return own.union(*(_inputs(v) for v in schema.values()))
    if isinstance(schema, list):
        return set().union(*(_inputs(v) for v in schema))
    return set()


def test_every_snake_case_name_in_a_description_is_a_tool_an_input_or_a_known_field(server):
    tools = asyncio.run(server.list_tools())
    resources = asyncio.run(server.list_resources())
    offered = {t.name for t in tools}
    inputs = set().union(*(_inputs(t.input_schema) for t in tools))
    texts = [t.description or "" for t in tools] + [r.description or "" for r in resources]
    known = offered | inputs | NOT_TOOLS

    def unknown(text: str) -> set[str]:
        return set(re.findall(rf"\b{_SNAKE}\b", text)) - known

    used = set().union(*(re.findall(rf"\b{_SNAKE}\b", text) for text in texts))
    missing = set().union(*(unknown(text) for text in texts))
    assert not missing, f"not a tool here; a field? add it to NOT_TOOLS: {sorted(missing)}"
    assert NOT_TOOLS <= used - offered - inputs, "NOT_TOOLS lists a name no longer used"
    # Every real tool mention, whatever sentence it sits in, is caught once misnamed.
    mentions = 0
    for text in texts:
        for m in re.finditer(rf"\b{_SNAKE}\b", text):
            if m.group(0) in offered:
                mentions += 1
                assert unknown(text[: m.start()] + "top_skills" + text[m.end() :]), m.group(0)
    assert mentions >= 31


def test_the_job_tools_describe_nice_to_have_groups(server):
    tools = {t.name: t.description for t in asyncio.run(server.list_tools())}
    for name in ("get_job", "search_jobs", "search_postings"):
        assert "nice_to_have_skills" in tools[name]
        assert ["aws" in tools[name], "group of alternatives" in tools[name]] == [True, True]
    for name in ("get_job", "search_jobs"):
        assert "nice_to_have_skills is written the same way" in tools[name]
    assert "required_skills and nice_to_have_skills write a group" in tools["search_postings"]


# --- skill_demand ------------------------------------------------------------------------


def demand(server, **args) -> dict:
    return call(server, "skill_demand", **args).structured_content


def counts(result: dict) -> dict:
    """{skill id: number of jobs asking for it}, from a skill_demand result."""
    return {s["skill_id"]: s["count"] for s in result["skills"]}


def test_skill_demand_counts_the_skills_of_one_city(server):
    r = demand(server, city=["Berlin"])
    assert r["total"] == 3
    assert counts(r) == {"python": 2, "rag": 2, "aws": 1}


@pytest.mark.parametrize(
    "args, params",
    [
        ({}, {}),
        ({"city": ["Berlin"]}, {"city": "Berlin"}),
        ({"seniority": ["mid", "senior"]}, {"seniority": ["mid", "senior"]}),
        ({"family": ["ml-engineer"], "window": "all"}, {"family": "ml-engineer", "window": "all"}),
        ({"requirement": "all"}, {"requirement": "all"}),
    ],
)
def test_skill_demand_matches_the_dashboard_skill_list(db_path, server, args, params):
    """Same filters -> the same total and the same count per skill as /api/skills."""
    api = TestClient(create_app(db_path, TAX)).get("/api/skills", params=params).json()
    tool = demand(server, **args)
    assert tool["total"] == api["total"]
    assert [(s["skill_id"], s["count"], s["pct"]) for s in tool["skills"]] == [
        (s["skill_id"], s["count"], s["pct"]) for s in api["skills"]
    ]


def test_skill_demand_rejects_what_the_api_rejects(server):
    with pytest.raises(ToolError):  # not one of the schema's values
        call(server, "skill_demand", seniority=["principal"])
    with pytest.raises(ToolError):
        call(server, "skill_demand", window="forever")


def test_skill_demand_accepts_exactly_the_api_values(server):
    """The schema a model sees offers the values the dashboard's API accepts, no more, no fewer."""
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "skill_demand")
    props = tool.input_schema["properties"]
    hints = typing.get_type_hints(server._tool_manager.get_tool("skill_demand").fn)
    expected = {
        "city": {*CITIES, REMOTE_EU},
        "seniority": set(q.SENIORITIES),
        "family": set(q.FAMILIES),
        "requirement": set(q.REQUIREMENTS),
        "window": set(q.WINDOWS),
        "german": set(q.GERMAN_FILTERS),
        "degree": set(q.DEGREE_FILTERS),
        "production": set(q.PRODUCTION_FILTERS),
    }
    for name, values in expected.items():
        assert _enum(hints[name]) == values, name
        assert name in props, name
    assert tool.annotations.read_only_hint is True


def test_skill_demand_counts_nice_to_have_skills_when_asked_for_all(server):
    assert counts(demand(server, city=["Berlin"], requirement="all")) == {
        "python": 2,
        "rag": 3,
        "aws": 1,
    }


def test_skill_demand_includes_closed_jobs_when_the_window_is_all(server):
    assert demand(server)["total"] == 4
    assert demand(server, window="all")["total"] == 5


def test_skill_demand_returns_only_the_most_asked_for_skills_up_to_the_cap(server, monkeypatch):
    monkeypatch.setattr(mcp_server, "MAX_SKILLS_TO_RETURN", 2)
    r = demand(server, city=["Berlin"])
    assert [s["skill_id"] for s in r["skills"]] == ["python", "rag"]  # aws (1 job) is cut
    assert r["total"] == 3  # still every matching job, not just the jobs behind the two skills


def test_skill_demand_leaves_out_the_split_by_city(server):
    assert all("by_city" not in s for s in demand(server)["skills"])


def test_skill_demand_is_empty_when_nothing_matches(server):
    r = demand(server, city=["Berlin"], seniority=["junior"], family=["ai-engineer"])
    assert r["total"] == 0 and r["skills"] == []


# --- related_skills ----------------------------------------------------------------------
# The test data has too few jobs for any skill to reach queries.MIN_CO_JOBS, so the tests
# that need rows lower it to 1, and lift queries.BASELINE_CEILING, which a handful of jobs
# crosses easily; the tool and the dashboard read the same constants.


def related(server, **args) -> dict:
    return call(server, "related_skills", **args).structured_content


@pytest.fixture
def every_row(monkeypatch):
    monkeypatch.setattr(q, "MIN_CO_JOBS", 1)
    monkeypatch.setattr(q, "BASELINE_CEILING", 1.0)


def test_related_skills_lists_what_the_jobs_with_a_skill_also_list(server, every_row):
    r = related(server, skills=["rag"], city=["Berlin"])
    # Berlin's three open jobs all list rag (Beta only as nice-to-have, so not by default).
    assert (r["total"], r["selected_count"]) == (3, 2)
    rows = {s["skill_id"]: s for s in r["skills"]}
    assert set(rows) == {"python", "aws"}  # rag itself is left out
    assert (rows["python"]["count"], rows["python"]["pct"], rows["python"]["base_pct"]) == (
        1,
        50.0,
        66.7,
    )
    assert rows["aws"]["lift"] == 1.5  # (1/2) / (1/3)


def test_related_skills_ands_several_skills(server, every_row):
    r = related(server, skills=["rag", "python"], city=["Berlin"])
    assert r["selected_count"] == 1 and r["skills"] == []  # only Acme; it lists nothing else


@pytest.mark.parametrize(
    "args, params",
    [
        ({"skills": ["rag"]}, {"skill": "rag"}),
        ({"skills": ["rag"], "city": ["Berlin"]}, {"skill": "rag", "city": "Berlin"}),
        (
            {"skills": ["python", "rag"], "requirement": "all"},
            {"skill": ["python", "rag"], "requirement": "all"},
        ),
        (
            {"skills": ["rag"], "seniority": ["mid", "junior"], "window": "all"},
            {"skill": "rag", "seniority": ["mid", "junior"], "window": "all"},
        ),
        (
            {
                "skills": ["rag"],
                "family": ["ai-engineer"],
                "german": "none",
                "degree": "open",
                "production": "any",
            },
            {
                "skill": "rag",
                "family": "ai-engineer",
                "german": "none",
                "degree": "open",
                "production": "any",
            },
        ),
    ],
)
def test_related_skills_matches_the_dashboard_related_panel(
    db_path, server, every_row, args, params
):
    """Same skills and filters -> the same numbers as /api/skills/related."""
    api = TestClient(create_app(db_path, TAX)).get("/api/skills/related", params=params).json()
    tool = related(server, **args)
    assert (tool["total"], tool["selected_count"]) == (api["total"], api["selected_count"])
    keys = ("skill_id", "count", "pct", "base_pct", "lift")
    assert [tuple(s[k] for k in keys) for s in tool["skills"]] == [
        tuple(s[k] for k in keys) for s in api["skills"]
    ]


def test_related_skills_matches_the_dashboard_with_the_real_cutoff(db_path, server):
    """Without the lowered cut-off every row here is too rare: both answer with none."""
    api = (
        TestClient(create_app(db_path, TAX))
        .get("/api/skills/related", params={"skill": "rag"})
        .json()
    )
    tool = related(server, skills=["rag"])
    assert tool == {"selected_count": api["selected_count"], "total": api["total"], "skills": []}
    assert tool["selected_count"] > 0


def test_related_skills_accepts_skill_names_and_aliases(server, every_row):
    by_id = related(server, skills=["rag"])
    assert (
        related(server, skills=["Retrieval Augmented Generation"])
        == by_id
        == related(server, skills=["RAG"])
    )
    assert by_id["skills"]  # not two empty answers


def test_related_skills_suggests_ids_for_an_unknown_skill(server):
    with pytest.raises(ToolError, match=r"unknown skill 'pythn'; did you mean python"):
        call(server, "related_skills", skills=["pythn"])


def test_a_misspelled_full_name_is_matched_against_display_names_and_aliases(server):
    """HIR-442: models send the full name, so a typo in it must still find the skill."""
    with pytest.raises(
        ToolError, match=r"unknown skill 'retrieval augmented generaton'; did you mean rag\b"
    ):
        call(server, "related_skills", skills=["retrieval augmented generaton"])
    with pytest.raises(ToolError, match=r"did you mean rag\b"):
        call(server, "search_jobs", skills=["Retreival-Augmented Generation"])


def test_suggestions_are_ids_and_name_a_skill_once():
    """A skill whose id, name and alias all come close is suggested once, by its id."""
    tax = Taxonomy(
        {
            "version": 1,
            "skills": [
                {
                    "id": "rag",
                    "display": "RAG",
                    "aliases": ["retrieval augmented generation", "retrieval-augmented generation"],
                },
                {"id": "python", "display": "Python"},
            ],
        }
    )
    with pytest.raises(ToolError) as e:
        call(
            mcp_server.build_server(Path("unused.db"), tax, lambda: NOW),
            "related_skills",
            skills=["retrieval augmented generatio"],
        )
    assert str(e.value).endswith("did you mean rag?")


def test_related_skills_needs_at_least_one_skill(server):
    with pytest.raises(ToolError, match="at least one skill"):
        call(server, "related_skills", skills=[])
    with pytest.raises(ToolError, match="at least one skill"):
        call(server, "related_skills", skills="")
    with pytest.raises(ToolError):  # missing: the schema requires it
        call(server, "related_skills", city=["Berlin"])
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "related_skills")
    assert "skills" in tool.input_schema["required"]


def test_single_string_list_filters_are_coerced_across_tools(server):
    # HIR-1270: assistants frequently pass scalar strings where a list filter is expected.
    assert call(server, "related_skills", skills="rag", city="Berlin") == call(
        server, "related_skills", skills=["rag"], city=["Berlin"]
    )
    assert call(
        server, "search_jobs", skills="rag", city="Berlin", seniority="senior", family="ai-engineer"
    ) == call(
        server,
        "search_jobs",
        skills=["rag"],
        city=["Berlin"],
        seniority=["senior"],
        family=["ai-engineer"],
    )
    assert call(server, "skill_demand", city="Berlin", family="ai-engineer") == call(
        server, "skill_demand", city=["Berlin"], family=["ai-engineer"]
    )
    assert call(server, "rising_skills", city="Berlin", family="ai-engineer") == call(
        server, "rising_skills", city=["Berlin"], family=["ai-engineer"]
    )
    assert call(server, "match_profile", skills="python", city="Berlin") == call(
        server, "match_profile", skills=["python"], city=["Berlin"]
    )
    assert call(server, "search_postings", text="python", skills="rag", city="Berlin") == call(
        server, "search_postings", text="python", skills=["rag"], city=["Berlin"]
    )


def test_related_skills_rejects_what_the_api_rejects(server):
    with pytest.raises(ToolError):
        call(server, "related_skills", skills=["rag"], seniority=["principal"])
    with pytest.raises(ToolError):
        call(server, "related_skills", skills=["rag"], window="forever")


def test_related_skills_accepts_exactly_the_api_values(server):
    """The schema a model sees offers the values the dashboard's API accepts, no more, no fewer."""
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "related_skills")
    props = tool.input_schema["properties"]
    hints = typing.get_type_hints(server._tool_manager.get_tool("related_skills").fn)
    expected = {
        "city": {*CITIES, REMOTE_EU},
        "seniority": set(q.SENIORITIES),
        "family": set(q.FAMILIES),
        "requirement": set(q.REQUIREMENTS),
        "window": set(q.WINDOWS),
        "german": set(q.GERMAN_FILTERS),
        "degree": set(q.DEGREE_FILTERS),
        "production": set(q.PRODUCTION_FILTERS),
    }
    for name, values in expected.items():
        assert _enum(hints[name]) == values, name
        assert name in props, name
    assert tool.annotations.read_only_hint is True


def test_related_skills_description_states_the_real_cutoffs(server):
    """The tool's description names the top-10 and 5-job rules in words; they must stay true."""
    doc = next(
        t for t in asyncio.run(server.list_tools()) if t.name == "related_skills"
    ).description
    assert f"up to {q.RELATED_LIMIT} other skills" in doc
    assert f"fewer than {q.MIN_CO_JOBS} of the selected jobs" in doc


# --- salary (HIR-557) -------------------------------------------------------------------
# San Francisco jobs that state pay, from the stored facts the opened job's Salary box
# shows; Berlin jobs that do not. Six SF jobs require rag, so rag has a median (5 or more
# yearly-dollar salaries); python is on two, too few for one.

SALARY_JOBS = [
    # company, city, skills, (min, max, currency, period) or None
    ("Anthropic", "San Francisco", ["rag", "python"], (280_000, 320_000, "USD", "year")),
    ("Scale", "San Francisco", ["rag", "python"], (180_000, 225_000, "USD", "year")),
    ("DoorDash", "San Francisco", ["rag"], (130_600, 192_000, "USD", "year")),
    ("Chime", "San Francisco", ["rag"], (133_000, 185_000, "USD", "year")),
    ("Hourly", "San Francisco", ["rag"], (90, 120, "USD", "hour")),  # not in the median
    ("Quiet", "San Francisco", ["rag"], None),  # states no pay
    ("Steady", "San Francisco", ["rag"], (150_000, 150_000, "USD", "year")),
    ("Lima", "San Francisco", ["rag"], (100_000, 140_000, "USD", "year")),
    ("BerlinCo", "Berlin", ["rag", "python"], None),
    ("Pounds", "London", ["rag"], (90_000, 110_000, "GBP", "year")),  # not in the median
]


@pytest.fixture
def salary_db(tmp_path, monkeypatch):
    path = tmp_path / "salary.db"
    c = db.connect(path)
    db.migrate(c)
    for days, (company, city, skills, pay) in enumerate(SALARY_JOBS):
        job_id = add(
            c,
            company,
            "AI Engineer",
            city,
            "greenhouse",
            ts(days),
            [(s, "required") for s in skills],
            "mid",
        )
        smin, smax, cur, period = pay or (None, None, None, None)
        c.execute(
            "INSERT INTO job_facts (job_id, facts_version, model, read_at, salary_min, salary_max,"
            " salary_currency, salary_period) VALUES (?, 'f1-test', 'm', ?, ?, ?, ?, ?)",
            (job_id, NOW, smin, smax, cur, period),
        )
    # Every job is still being advertised today: open, whatever day it was first seen.
    c.execute("UPDATE job SET last_seen=?", (ts(0),))
    c.execute("UPDATE job_source SET last_seen=?", (ts(0),))
    c.commit()
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)
    return path


@pytest.fixture
def salary_server(salary_db):
    return mcp_server.build_server(salary_db, TAX, lambda: NOW)


def test_search_jobs_sorts_by_salary_highest_first_and_no_pay_last(salary_server):
    r = search(salary_server, city=["San Francisco"], sort="salary")
    assert [j["company"] for j in r["jobs"]] == [
        "Anthropic",
        "Scale",
        "DoorDash",
        "Chime",
        "Steady",
        "Lima",
        "Hourly",
        "Quiet",
    ]
    assert r["jobs"][0]["salary"] == {
        "min": 280_000,
        "max": 320_000,
        "currency": "USD",
        "period": "year",
    }
    assert r["jobs"][-1]["salary"] is None


def test_a_berlin_job_shows_no_salary(salary_server):
    r = search(salary_server, city=["Berlin"])
    assert r["total"] == 1 and r["jobs"][0]["salary"] is None


def test_min_salary_keeps_jobs_whose_max_reaches_it(salary_server):
    r = search(salary_server, city=["San Francisco"], min_salary=190_000, sort="salary")
    assert [j["company"] for j in r["jobs"]] == ["Anthropic", "Scale", "DoorDash"]
    with pytest.raises(ToolError, match="min_salary"):
        call(salary_server, "search_jobs", min_salary=-1)
    assert postings(salary_server, text="posting", min_salary=190_000, limit=0)["total"] == 3


def test_search_jobs_salary_sort_matches_the_dashboard_job_list(salary_db, salary_server):
    api = (
        TestClient(create_app(salary_db, TAX))
        .get("/api/jobs", params={"sort": "salary", "window": "all"})
        .json()
    )
    tool = search(salary_server, sort="salary", window="all")
    assert [j["id"] for j in tool["jobs"]] == [j["id"] for j in api["jobs"]]
    assert [j["salary"] for j in tool["jobs"]] == [j["salary"] for j in api["jobs"]]


def test_get_job_and_match_profile_carry_the_salary(salary_server):
    job_id = search(salary_server, company_or_title="Scale")["jobs"][0]["id"]
    job = call(salary_server, "get_job", job_id=job_id).structured_content
    assert job["salary"] == {"min": 180_000, "max": 225_000, "currency": "USD", "period": "year"}
    quiet = search(salary_server, company_or_title="Quiet")["jobs"][0]["id"]
    assert call(salary_server, "get_job", job_id=quiet).structured_content["salary"] is None
    by = {j["company"]: j for j in match(salary_server, skills=["rag"], limit=50)["jobs"]}
    assert by["Chime"]["salary"]["max"] == 185_000 and by["BerlinCo"]["salary"] is None


def test_skill_demand_gives_the_median_salary_of_yearly_dollar_jobs(salary_server):
    sf = {s["skill_id"]: s for s in demand(salary_server, city=["San Francisco"])["skills"]}
    # Midpoints of the six yearly-dollar SF rag jobs: 300k, 202.5k, 161.3k, 159k, 150k, 120k.
    assert sf["rag"]["salary_n"] == 6 and sf["rag"]["median_salary_mid"] == 160_150
    # Two jobs state pay: counted, but too few for a median.
    assert sf["python"]["salary_n"] == 2 and sf["python"]["median_salary_mid"] is None
    berlin = demand(salary_server, city=["Berlin"])["skills"]
    assert all(s["salary_n"] == 0 and s["median_salary_mid"] is None for s in berlin)
    # Pounds and per-hour pay never join the dollar median.
    assert demand(salary_server, city=["London"])["skills"][0]["salary_n"] == 0


def test_related_skills_gives_the_median_salary_of_the_jobs_it_counts(salary_server, every_row):
    r = related(salary_server, skills=["python"], city=["San Francisco"])
    rag = next(s for s in r["skills"] if s["skill_id"] == "rag")
    assert rag["count"] == 2 and rag["salary_n"] == 2 and rag["median_salary_mid"] is None


def test_salary_descriptions_state_the_real_cutoff_and_what_pay_means(salary_server):
    docs = {
        t.name: " ".join(t.description.split()) for t in asyncio.run(salary_server.list_tools())
    }
    assert f"null when salary_n is below {q.MIN_SALARY_JOBS}," in docs["skill_demand"]
    assert f"null when salary_n is below {q.MIN_SALARY_JOBS}." in docs["related_skills"]
    for name in ("search_jobs", "get_job", "skill_demand"):
        assert "base pay" in docs[name] and "level" in docs[name]


# --- rising_skills -----------------------------------------------------------------------
# The two-period market of tests/test_rising_skills.py, at its clock, so the comparison has
# enough jobs behind it to answer "ok". The calculation itself is tested there.

from tests import test_rising_skills as rs  # noqa: E402


@pytest.fixture
def rising_db(tmp_path, monkeypatch):
    path = tmp_path / "rising.db"
    c = db.connect(path)
    db.migrate(c)
    rs.market(c)
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: rs.NOW)
    return path


@pytest.fixture
def rising_server(rising_db):
    return mcp_server.build_server(rising_db, rs.TAX, lambda: rs.NOW, rs.ADDED)


def rising(server, **args) -> dict:
    return call(server, "rising_skills", **args).structured_content


def test_rising_skills_lists_risers_and_fallers(rising_server):
    r = rising(rising_server, city=["Berlin"], family=["ai-engineer"])
    assert (r["status"], r["reason"], r["window_days"]) == ("ok", None, q.RISING_DAYS)
    assert r["current"]["open_jobs"] == r["previous"]["open_jobs"] == 30
    assert r["risers"] == [
        {
            "skill_id": "agents",
            "current_count": 8,
            "previous_count": 0,
            "current_share": 26.7,
            "previous_share": 0.0,
            "change": 26.7,
        }
    ]
    assert [s["skill_id"] for s in r["fallers"]] == ["docker"]


@pytest.mark.parametrize(
    "args, params",
    [
        ({}, {}),
        (
            {"city": ["Berlin"], "family": ["ai-engineer"]},
            {"city": "Berlin", "family": "ai-engineer"},
        ),
        ({"city": ["Berlin"], "requirement": "all"}, {"city": "Berlin", "requirement": "all"}),
        ({"city": ["San Francisco"]}, {"city": "San Francisco"}),  # no jobs there: few_jobs
        (
            {"city": ["Berlin", "Munich"]},
            {"city": ["Berlin", "Munich"]},
        ),  # Munich too new: new_city
    ],
)
def test_rising_skills_matches_the_dashboard_rising_panel(rising_db, rising_server, args, params):
    """Same filters -> the same answer as /api/skills/rising, less the display names it adds."""
    api = (
        TestClient(create_app(rising_db, rs.TAX, skill_added=rs.ADDED))
        .get("/api/skills/rising", params=params)
        .json()
    )
    for row in api["risers"] + api["fallers"]:
        row.pop("display")
    assert rising(rising_server, **args) == api


def test_rising_skills_with_no_city_leaves_out_a_new_place_as_the_dashboard_does(
    rising_db, rising_server, monkeypatch
):
    """HIR-442: one place launched too recently is left out and named; the rest still answer."""
    monkeypatch.setitem(geo.COLLECTING_SINCE, "San Jose", q._days_ago(rs.NOW, 10)[:10])
    r = rising(rising_server)
    assert r["status"] == "ok" and "Berlin" in r["places"]["included"]
    assert [w["place"] for w in r["places"]["excluded"]] == ["San Jose"]
    api = (
        TestClient(create_app(rising_db, rs.TAX, skill_added=rs.ADDED))
        .get("/api/skills/rising")
        .json()
    )
    for row in api["risers"] + api["fallers"]:
        row.pop("display")
    assert r == api


def test_rising_skills_says_when_there_is_not_enough_data_yet(db_path, server):
    """At the test clock Berlin's collection has not begun: not enough data, with the day it will be."""
    r = rising(server, city=["Berlin"])
    assert (r["status"], r["reason"], r["risers"], r["fallers"]) == (
        "not_enough_data",
        "new_city",
        [],
        [],
    )
    assert r["ready_from"] == "2026-12-13"  # 18 Oct + 2 x 28 days
    api = (
        TestClient(create_app(db_path, TAX, skill_added={}))
        .get("/api/skills/rising", params={"city": "Berlin"})
        .json()
    )
    assert r == api


def test_rising_skills_reads_the_api_skill_added_dates_by_default(rising_db):
    """Without injected dates the server reads the recorded ones, as create_app does."""
    tool = mcp_server.build_server(rising_db, rs.TAX, lambda: rs.NOW)
    api = (
        TestClient(create_app(rising_db, rs.TAX))
        .get("/api/skills/rising", params={"city": "Berlin"})
        .json()
    )
    for row in api["risers"] + api["fallers"]:
        row.pop("display")
    assert rising(tool, city=["Berlin"]) == api


def test_rising_skills_rejects_what_the_api_rejects(rising_server):
    with pytest.raises(ToolError):
        call(rising_server, "rising_skills", family=["plumber"])
    with pytest.raises(ToolError):
        call(rising_server, "rising_skills", requirement="sometimes")
    with pytest.raises(ToolError):
        call(rising_server, "rising_skills", city=["Paris"])  # a place we do not offer


def test_rising_skills_offers_only_the_three_filters_it_reads(rising_server):
    """Only city, family and requirement, with exactly the API's values: an ignored filter
    would let a model believe it had narrowed the answer."""
    tool = next(t for t in asyncio.run(rising_server.list_tools()) if t.name == "rising_skills")
    assert set(tool.input_schema["properties"]) == {"city", "family", "requirement"}
    hints = typing.get_type_hints(rising_server._tool_manager.get_tool("rising_skills").fn)
    expected = {
        "city": {*CITIES, REMOTE_EU},
        "family": set(q.FAMILIES),
        "requirement": set(q.REQUIREMENTS),
    }
    for name, values in expected.items():
        assert _enum(hints[name]) == values, name
    assert tool.annotations.read_only_hint is True


def test_rising_skills_description_states_the_real_thresholds(rising_server):
    """The description names the period length, the row cap and the smallest move in words."""
    doc = next(
        t for t in asyncio.run(rising_server.list_tools()) if t.name == "rising_skills"
    ).description
    assert f"last {q.RISING_DAYS} days" in doc and f"{q.RISING_DAYS} days before" in doc
    assert f"up to {q.RISING_LIMIT} skills each" in doc
    assert f"at least {q.RISING_MIN_CHANGE:g} point" in doc


def _enum(arg) -> set:
    """The values a tool argument's type allows: Literal, list[Literal], or either | None."""
    out = set()
    for t in (
        typing.get_args(arg)
        if typing.get_origin(arg) in (typing.Union, types.UnionType)
        else (arg,)
    ):
        if typing.get_origin(t) is list:
            t = typing.get_args(t)[0]
        if typing.get_origin(t) is typing.Literal:
            out |= set(typing.get_args(t))
    return out


def test_search_jobs_accepts_exactly_the_api_values(server):
    """The schema a model sees offers the values the dashboard's API accepts, no more, no fewer."""
    tool = asyncio.run(server.list_tools())[0]
    props = tool.input_schema["properties"]
    hints = typing.get_type_hints(server._tool_manager.get_tool("search_jobs").fn)
    expected = {
        "city": {*CITIES, REMOTE_EU},
        "seniority": set(q.SENIORITIES),
        "family": set(q.FAMILIES),
        "requirement": set(q.REQUIREMENTS),
        "window": set(q.WINDOWS),
        "german": set(q.GERMAN_FILTERS),
        "degree": set(q.DEGREE_FILTERS),
        "production": set(q.PRODUCTION_FILTERS),
        "sort": set(q.SORTS),
    }
    for name, values in expected.items():
        assert _enum(hints[name]) == values, name
        assert name in props, name
    # Every place a job can be in is a city the tool offers.
    assert set(q._PLACE_ORDER) == expected["city"]
    assert tool.annotations.read_only_hint is True


# --- match_profile -----------------------------------------------------------------------
# The fit rules themselves are checked against the browser's in tests/test_fit_cases.py;
# these check the tool around them: which jobs it ranks, the order, and what it returns.

MATCH_JOBS = [  # company, title, city, when, skills, seniority
    (
        "Alpha",
        "AI Engineer",
        "Berlin",
        ts(1),
        [("python", "required"), ("rag", "required"), ("llms", "required"), ("docker", "required")],
        "mid",
    ),
    (
        "German",
        "AI Engineer",
        "Berlin",
        ts(2),
        [("python", "required"), ("rag", "required")],
        "mid",
    ),
    (
        "Senior",
        "Senior AI Engineer",
        "Berlin",
        ts(3),
        [("python", "required"), ("rag", "required"), ("aws", "required"), ("docker", "required")],
        None,
    ),
    (
        "Nice",
        "AI Engineer",
        "Berlin",
        ts(4),
        [("python", "required"), ("rag", "required"), ("llms", "nice_to_have")],
        None,
    ),
    ("Plain", "AI Engineer", "Berlin", ts(5), [("python", "required"), ("rag", "required")], None),
    (
        "Munich",
        "ML Engineer",
        "Munich",
        ts(6),
        [
            ("python", "required"),
            ("aws", "required"),
            ("docker", "required"),
            ("rust-lang", "required"),
            ("rag", "required"),
        ],
        None,
    ),
    ("Unknown", "AI Engineer", "Berlin", ts(7), [("python", "nice_to_have")], None),
    ("Stale", "AI Engineer", "Berlin", ts(31), [("python", "required"), ("rag", "required")], None),
]
MID = {"skills": ["Python", "RAG", "llms"], "seniority": "mid"}


@pytest.fixture
def match_db(tmp_path, monkeypatch):
    path = tmp_path / "match.db"
    c = db.connect(path)
    db.migrate(c)
    for company, title, city, when, skills, seniority in MATCH_JOBS:
        add(c, company, title, city, "greenhouse", when, skills, seniority)
    c.execute(
        "UPDATE job SET german='required', german_basis='stated', german_signal='Deutsch' WHERE company='German'"
    )
    # Every job is still being advertised today, so all of them, Stale too, are open.
    c.execute("UPDATE job SET last_seen=?", (ts(0),))
    c.execute("UPDATE job_source SET last_seen=?", (ts(0),))
    c.commit()
    c.close()
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)
    return path


@pytest.fixture
def match_server(match_db):
    return mcp_server.build_server(match_db, TAX, lambda: NOW)


def match(server, **args) -> dict:
    return call(server, "match_profile", **args).structured_content


def companies_of(r) -> list[str]:
    return [j["company"] for j in r["jobs"]]


def test_match_profile_ranks_by_the_match_percentage_as_the_site_does(match_server):
    r = match(match_server, **MID)
    # The site's Best match order (HIR-916): by the percentage the badge prints, ties newest
    # first, and a failed hard ask does not move a job. German, Nice and Plain: 2 of 2,
    # 100%, newest first, German first although German is required. Alpha 3 of 4, 75%.
    # Senior 2 of 4, 50%, though the title names another level. Munich 2 of 5, 40%.
    # Unknown lists no required skill: last. Stale, first seen 31 days ago, is 2 of 2 too:
    # ranked like any open job, as the site's Best match has no age limit (HIR-1066).
    assert companies_of(r) == [
        "German",
        "Nice",
        "Plain",
        "Stale",
        "Alpha",
        "Senior",
        "Munich",
        "Unknown",
    ]
    assert r["ranked"] == 8
    assert "Stale" in [j["company"] for j in search(match_server)["jobs"]]
    alpha = r["jobs"][4]
    assert (alpha["covered"], alpha["total"], alpha["score"]) == (3, 4, 0.75)
    assert alpha["missing_required"] == ["docker"] and alpha["gated_by"] == []
    assert (
        alpha["rank_score"] == pytest.approx(0.3006, abs=1e-4)
        and alpha["few_skills_listed"] is False
    )
    assert (
        alpha["places"] == ["Berlin"] and alpha["first_seen"] == ts(1)[:10] and alpha["url"] is None
    )
    by = {j["company"]: j for j in r["jobs"]}
    assert by["Plain"]["few_skills_listed"] is True and by["Plain"]["score"] == 1
    assert by["Unknown"]["score"] is None and by["Unknown"]["total"] == 0
    assert by["German"]["gated_by"] == ["german"] and by["Senior"]["gated_by"] == ["seniority"]


def test_match_profile_profile_fields_lift_the_gates(match_server):
    r = match(match_server, skills=["python", "rag", "llms"], german=True)
    assert all(j["gated_by"] == [] for j in r["jobs"])  # no level given: no seniority gate
    assert companies_of(r)[:5] == ["German", "Nice", "Plain", "Stale", "Alpha"]


def test_match_profile_lists_missing_skills_most_asked_for_first(match_server):
    munich = next(j for j in match(match_server, **MID)["jobs"] if j["company"] == "Munich")
    # Of the open jobs, 3 require docker, 2 aws and 1 rust-lang: the order is that, not
    # the order the posting listed them in.
    assert munich["missing_required"] == ["docker", "aws", "rust-lang"]


def test_match_profile_since_and_filters_narrow_what_is_ranked(match_server):
    assert companies_of(match(match_server, **MID, since=ts(2)[:10])) == ["German", "Alpha"]
    assert companies_of(match(match_server, **MID, city=["Munich"])) == ["Munich"]
    assert "Munich" not in companies_of(match(match_server, **MID, family=["ai-engineer"]))
    # A date before every job changes nothing; one after Stale's first day leaves it out.
    assert match(match_server, **MID, since=ts(60)[:10]) == match(match_server, **MID)
    assert "Stale" not in companies_of(match(match_server, **MID, since=ts(30)[:10]))
    assert len(match(match_server, **MID, limit=2)["jobs"]) == 2


def test_match_profile_only_prepares_recent_rows_and_scores_each_once(match_server, monkeypatch):
    rows, scored = [], []
    prepare, score = mcp_server.q._list_rows, mcp_server.fit.fit

    def record_rows(conn, page, *args):
        rows.extend(j["id"] for j in page)
        return prepare(conn, page, *args)

    def record_fit(profile, job, demand):
        scored.append(job["id"])
        return score(profile, job, demand)

    monkeypatch.setattr(mcp_server.q, "_list_rows", record_rows)
    monkeypatch.setattr(mcp_server.fit, "fit", record_fit)
    monkeypatch.setattr(mcp_server, "FIT_PAGE", 1)
    result = match(match_server, **MID, since=ts(2)[:10])
    assert companies_of(result) == ["German", "Alpha"]
    assert sorted(rows) == sorted(scored) == sorted(j["id"] for j in result["jobs"])


def test_match_profile_reads_past_one_page_of_jobs(match_server, monkeypatch):
    whole = match(match_server, **MID)
    monkeypatch.setattr(mcp_server, "FIT_PAGE", 2)
    assert match(match_server, **MID) == whole


def test_match_profile_order_matches_the_dashboard_best_fit(match_db, match_server):
    """The dashboard's Best match: /api/jobs newest first, every job it returns (no age
    limit since HIR-604, HIR-1066), ordered by web/src/profile.js orderByMatch. app/fit.py gives profile.js's answers (tests/test_fit_cases.py), so
    running it over /api/jobs is the dashboard's ranking."""
    from app import fit

    for city in ([], ["Berlin"], ["Munich"]):
        api = (
            TestClient(create_app(match_db, TAX))
            .get("/api/jobs", params={"city": city, "sort": "newest", "limit": 200})
            .json()
        )
        profile = {
            "skills": ["python", "rag", "llms"],
            "seniority": "mid",
            "german": False,
            "production": False,
            "degree": "",
        }
        dashboard = [j["id"] for j in fit.rank_jobs(profile, api["jobs"])]
        assert [j["id"] for j in match(match_server, **MID, city=city or None)["jobs"]] == dashboard


def test_match_profile_ranks_an_open_job_not_seen_for_over_a_week(match_db, match_server):
    """HIR-739: a hand-added or search-only job stays open 30 days after we last saw it
    unless its posting is found gone, and match_profile ranks every open job, as the
    dashboard counts them (HIR-569's 7-day rule is removed)."""
    c = db.connect(match_db)
    unseen_8 = add(
        c,
        "Unseen8",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(10),
        [("python", "required"), ("rag", "required")],
    )
    unseen_6 = add(
        c,
        "Unseen6",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(10),
        [("python", "required"), ("rag", "required")],
    )
    for job_id, days in ((unseen_8, 8), (unseen_6, 6)):
        c.execute("UPDATE job SET last_seen=? WHERE id=?", (ts(days), job_id))
        c.execute("UPDATE job_source SET last_seen=? WHERE job_id=?", (ts(days), job_id))
    c.commit()
    c.close()
    ranked = companies_of(match(match_server, **MID, limit=50))
    assert "Unseen6" in ranked and "Unseen8" in ranked
    listed = {
        j["company"]: j["status"] for j in search(match_server, window="open", limit=50)["jobs"]
    }
    assert listed["Unseen8"] == listed["Unseen6"] == "open"


def test_match_profile_rejects_bad_input(match_server):
    for bad in (
        {"skills": []},
        {"skills": ["telepathy"]},
        {"skills": ["python"], "since": "yesterday"},
        {"skills": ["python"], "limit": 0},
        {"skills": ["python"], "limit": 51},
        {"skills": ["python"], "degree": "diploma"},
        {"skills": ["python"], "seniority": "lead"},
        {"skills": ["python"], "city": ["Paris"]},
    ):
        with pytest.raises(ToolError):
            call(match_server, "match_profile", **bad)


def test_match_profile_offers_the_dashboard_profile_values(match_server):
    from app import fit

    hints = typing.get_type_hints(match_server._tool_manager.get_tool("match_profile").fn)
    assert _enum(hints["seniority"]) == set(q.SENIORITIES)
    # The profile's degrees, with "none" for the dashboard's empty string.
    assert _enum(hints["degree"]) == {"none", *(d for d in fit.DEGREE_RANK if d)}
    assert _enum(hints["city"]) == {*CITIES, REMOTE_EU} and _enum(hints["family"]) == set(
        q.FAMILIES
    )
    tool = next(t for t in asyncio.run(match_server.list_tools()) if t.name == "match_profile")
    assert tool.annotations.read_only_hint is True
    for gate in fit.GATES:
        assert f'"{gate}"' in tool.description, gate
    assert f"fewer than {fit.SKILLS_FLOOR} required skills" in tool.description


# --- a posting not read yet (HIR-484) ---------------------------------------------------
# Ingest stores a posting first and the model reads it later; in between it has no skills
# and no requirements, which must never look like a read posting that asks for nothing.


def add_unread(path, company="Fresh", city="Berlin", when=None) -> int:
    """A posting ingest stored and the model has not read: a job with no reading at all."""
    c = db.connect(path)
    p = Posting(
        "greenhouse",
        f"greenhouse-{company}",
        "",
        company,
        "AI Engineer",
        city,
        f"{company} AI Engineer. Fließend Deutsch, production experience, python, rag." * 20,
    )
    job_id = ingest_one(c, p, when or ts(0), require_city=False, trust_title=True).job_id
    c.commit()
    c.close()
    return job_id


def test_search_jobs_and_search_postings_mark_a_posting_not_read_yet(db_path, server):
    fresh = add_unread(db_path)
    jobs = {j["id"]: j for j in search(server, city=["Berlin"])["jobs"]}
    assert jobs[fresh]["read"] is False and jobs[fresh]["required_skills"] == []
    assert all(j["read"] is True for i, j in jobs.items() if i != fresh)
    # The same mark where a German filter keeps it: unknown, not "German not mentioned".
    assert {j["id"]: j["read"] for j in search(server, german="none")["jobs"]}[fresh] is False
    found = {j["id"]: j for j in postings(server, text="Fresh")["jobs"]}
    assert found[fresh]["read"] is False


def test_get_job_marks_a_posting_not_read_yet(db_path, server):
    fresh = add_unread(db_path)
    job = call(server, "get_job", job_id=fresh).structured_content
    assert job["read"] is False and job["required_skills"] == [] and job["german"] is None
    assert call(server, "get_job", job_id=acme_id(server)).structured_content["read"] is True


def test_match_profile_leaves_out_a_posting_not_read_yet_and_counts_it(match_db, match_server):
    before = match(match_server, **MID)
    fresh = add_unread(match_db)
    r = match(match_server, **MID)
    # Never ranked, so never among the jobs nothing gates; counted instead.
    assert fresh not in [j["id"] for j in r["jobs"]]
    assert (r["ranked"], r["not_read_yet"]) == (before["ranked"], 1) and before["not_read_yet"] == 0
    assert r["jobs"] == before["jobs"]
    # Counted only when the filters keep it.
    assert match(match_server, **MID, city=["Munich"])["not_read_yet"] == 0
    assert match(match_server, **MID, since=ts(0)[:10])["not_read_yet"] == 1


def test_every_tool_that_returns_jobs_says_what_happens_to_a_posting_not_read_yet(server):
    tools = {t.name: t.description for t in asyncio.run(server.list_tools())}
    for name in ("search_jobs", "search_postings", "get_job"):
        assert "read is false" in tools[name] and "has not read yet" in tools[name], name
    assert "not_read_yet" in tools["match_profile"] and "left" in tools["match_profile"]


def test_match_profile_hydrates_only_top_limit_and_caches_snapshot(
    match_db, match_server, monkeypatch
):
    """HIR-1297: match_profile scans candidates in one lean pass, hydrates only top `limit`,
    reuses the cached snapshot across profiles/since/city-order, and invalidates on writes."""
    candidates_calls = 0
    freq_calls = 0
    hydrated_batches = []
    real_candidates = mcp_server.q.match_candidates
    real_freq = mcp_server.q.skill_frequency
    real_list_rows = mcp_server.q._list_rows

    def count_candidates(*args, **kwargs):
        nonlocal candidates_calls
        candidates_calls += 1
        return real_candidates(*args, **kwargs)

    def count_freq(*args, **kwargs):
        nonlocal freq_calls
        freq_calls += 1
        return real_freq(*args, **kwargs)

    def record_rows(conn, rows, *args, **kwargs):
        hydrated_batches.append([r["id"] for r in rows])
        return real_list_rows(conn, rows, *args, **kwargs)

    def fail_list_jobs(*args, **kwargs):
        raise AssertionError("match_profile should not paginate through q.list_jobs")

    monkeypatch.setattr(mcp_server.q, "match_candidates", count_candidates)
    monkeypatch.setattr(mcp_server.q, "skill_frequency", count_freq)
    monkeypatch.setattr(mcp_server.q, "_list_rows", record_rows)
    monkeypatch.setattr(mcp_server.q, "list_jobs", fail_list_jobs)

    # First call: 1 candidate scan + 1 skill_frequency scan, hydrates only limit=2 rows.
    first = match(match_server, **MID, limit=2)
    assert len(first["jobs"]) == 2
    assert first["ranked"] > 2
    assert (candidates_calls, freq_calls) == (1, 1)
    assert len(hydrated_batches) == 1 and len(hydrated_batches[0]) == 2

    # Second call with different profile and `since`: hits snapshot cache (0 new full scans).
    second = match(match_server, skills=["python"], since=ts(2)[:10], limit=5)
    assert (candidates_calls, freq_calls) == (1, 1)
    assert len(second["jobs"]) == 2

    # Multi-city filter in opposite order shares one cache entry.
    a = match(match_server, **MID, city=["Berlin", "Munich"])
    b = match(match_server, **MID, city=["Munich", "Berlin"])
    assert a == b
    assert (candidates_calls, freq_calls) == (2, 2)

    # Writing a new job advances data_version and immediately invalidates the snapshot cache.
    c = db.connect(match_db)
    fresh_id = add(
        c,
        "BrandNew",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(0),
        [("python", "required"), ("rag", "required"), ("llms", "required"), ("docker", "required")],
    )
    c.close()
    after = match(match_server, **MID, limit=50)
    assert fresh_id in [j["id"] for j in after["jobs"]]
    assert (candidates_calls, freq_calls) == (3, 3)


def test_match_profile_preserves_single_city_pay_band(match_db, match_server):
    """HIR-1297 + HIR-1288: hydrating top results passes active_cities so single-city
    match_profile returns the city's pay band, matching list_jobs."""
    c = db.connect(match_db)
    jid = add(
        c,
        "PayBandCo",
        "AI Engineer",
        "Berlin",
        "paste",
        ts(0),
        [("python", "required"), ("rag", "required"), ("llms", "required"), ("docker", "required")],
    )
    c.execute("INSERT OR IGNORE INTO job_place (job_id, place) VALUES (?, ?)", (jid, "Munich"))
    c.execute(
        "INSERT INTO job_facts (job_id, facts_version, model, read_at,"
        " salary_min, salary_max, salary_currency, salary_period)"
        " VALUES (?, 'f1', 'm', ?, 100000, 120000, 'EUR', 'year')",
        (jid, ts(0)),
    )
    c.execute(
        "INSERT INTO job_pay_band (job_id, place, zone_label, salary_min, salary_max,"
        " salary_currency, salary_period, salary_signal, active)"
        " VALUES (?, 'Munich', 'Munich', 130000, 150000, 'EUR', 'year', 'Munich: €130k-€150k', 1)",
        (jid,),
    )
    c.commit()
    c.close()

    munich_only = next(
        j for j in match(match_server, **MID, city=["Munich"], limit=50)["jobs"] if j["id"] == jid
    )
    unfiltered = next(j for j in match(match_server, **MID, limit=50)["jobs"] if j["id"] == jid)
    assert munich_only["salary"] == {
        "min": 130000,
        "max": 150000,
        "currency": "EUR",
        "period": "year",
    }
    assert unfiltered["salary"] == {
        "min": 100000,
        "max": 120000,
        "currency": "EUR",
        "period": "year",
    }


# --- the database is read-only to the tools (HIR-501) ----------------------------------


def test_the_tools_connection_refuses_a_write(db_path):
    with mcp_server.open_db(db_path) as c:
        before = c.execute("SELECT count(*) FROM job").fetchone()[0]
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            c.execute("INSERT INTO schema_migrations (version) VALUES (999)")
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            c.execute("DELETE FROM job")
    with mcp_server.open_db(db_path) as c:
        assert c.execute("SELECT count(*) FROM job").fetchone()[0] == before > 0


def test_the_tools_connection_can_be_closed_on_another_thread(db_path):
    """A tool's connection is opened and closed on different threadpool threads."""
    cm = mcp_server.open_db(db_path)
    cm.__enter__()
    errors = []

    def close():
        try:
            cm.__exit__(None, None, None)
        except Exception as e:  # noqa: BLE001 - surfaced to the test thread below
            errors.append(e)

    t = threading.Thread(target=close)
    t.start()
    t.join()
    assert errors == []


def test_a_tool_reads_rows_a_second_writing_connection_has_just_written(db_path, server):
    """As on the server, where the collector keeps a writing connection open on the same
    database (in WAL mode) while the tools read."""
    writer = db.connect(db_path)
    try:
        assert writer.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        before = {j["company"] for j in search(server, city=["Berlin"])["jobs"]}
        add(
            writer,
            "Writer",
            "AI Engineer",
            "Berlin",
            "greenhouse",
            ts(1),
            [("python", "required")],
            "mid",
        )
        after = {j["company"] for j in search(server, city=["Berlin"])["jobs"]}
        assert after == before | {"Writer"}
    finally:
        writer.close()


# --- the skill list (a resource)-----------------------------------------------------


def test_the_skill_list_is_a_resource_with_every_skill(server):
    """One resource, read without arguments: every skill with its id, name, spellings and
    parents, and nothing else (no `reviewed`, which is our own bookkeeping)."""
    (res,) = asyncio.run(server.list_resources())
    assert (str(res.uri), res.name, res.mime_type) == (
        mcp_server.SKILLS_URI,
        "skills",
        "application/json",
    )
    for tool in ("search_jobs", "skill_demand", "related_skills", "parents"):
        assert tool in res.description, tool
    (content,) = asyncio.run(server.read_resource(mcp_server.SKILLS_URI))
    body = json.loads(content.content)
    assert body["version"] == TAX.version
    assert [s["id"] for s in body["skills"]] == sorted(TAX.skills)
    for s in body["skills"]:
        t = TAX.skills[s["id"]]
        assert s == {
            "id": t.id,
            "display": t.display,
            "aliases": list(t.aliases),
            "parents": list(t.parents),
        }


def test_the_skill_list_matches_the_dashboard_taxonomy(db_path, server):
    """Same list as /api/taxonomy, which the dashboard's skill picker reads."""
    (content,) = asyncio.run(server.read_resource(mcp_server.SKILLS_URI))
    api = TestClient(create_app(db_path, TAX)).get("/api/taxonomy").json()
    assert json.loads(content.content) == api


def test_no_skill_tree_tool(server):
    """The dashboard's radial chart is not offered: its coordinates are noise to a model,
    and the hierarchy is in the skill list's parents (HIR-434)."""
    assert "skill_tree" not in {t.name for t in asyncio.run(server.list_tools())}


# --- the server over HTTP ------------------------------------------------------------


def test_an_mcp_client_calls_search_jobs_over_http(db_path):
    """End to end: a real MCP client, over Streamable HTTP, through the whole FastAPI app
    (route, rate limit, lifespan), with no network."""
    app = create_app(db_path, TAX)

    async def run():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://hiring-radar.test"
            )
            url = "http://hiring-radar.test/mcp"
            async with http, Client(streamable_http_client(url, http_client=http)) as client:
                names = [t.name for t in (await client.list_tools()).tools]
                result = await client.call_tool(
                    "search_jobs",
                    {"skills": ["rag"], "city": ["Berlin"], "family": ["ai-engineer"]},
                )
                resources = [str(r.uri) for r in (await client.list_resources()).resources]
                skills = await client.read_resource(mcp_server.SKILLS_URI)
                return names, result, resources, skills

    names, result, resources, skills = asyncio.run(run())
    assert names == [
        "search_jobs",
        "search_postings",
        "get_job",
        "skill_demand",
        "related_skills",
        "rising_skills",
        "match_profile",
    ]
    assert not result.is_error
    assert [j["company"] for j in result.structured_content["jobs"]] == [
        f"{mcp_output.NAME_BEGIN} Acme {mcp_output.NAME_END}"
    ]
    assert resources == [mcp_server.SKILLS_URI]
    (content,) = skills.contents
    assert [s["id"] for s in json.loads(content.text)["skills"]] == sorted(TAX.skills)


def test_an_older_mcp_client_keeps_one_connection_through_the_rate_limit(db_path):
    """A real MCP client on the handshake protocol (before 2026-07-28), through the whole app:
    it is handed a session id on `initialize`, sends it back on every later request, and so
    all its requests land in one bucket. Its listening stream is refused and it works anyway."""
    app = create_app(db_path, TAX)
    (route,) = [r for r in app.router.routes if getattr(r, "path", None) == "/mcp"]

    async def run():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://hiring-radar.test"
            )
            url = "http://hiring-radar.test/mcp"
            async with (
                http,
                Client(streamable_http_client(url, http_client=http), mode="legacy") as client,
            ):
                await client.list_tools()
                return await client.call_tool(
                    "search_jobs", {"skills": ["rag"], "city": ["Berlin"]}
                )

    result = asyncio.run(run())
    assert not result.is_error
    with sqlite3.connect(route.app.sessions.shared.path) as c:  # the count both processes read
        rows = c.execute("SELECT kind, tokens FROM bucket").fetchall()
    ((tokens,),) = [(n,) for kind, n in rows if kind == "connection"]  # one, however many requests
    assert tokens <= mcp_server.BURST - 4  # initialize, initialized, list_tools, call_tool
    assert [kind for kind, _ in rows].count("new_connections") == 1


# The rate limit (HIR-444): per connection (MCP session), with a ceiling per address and a
# cap on new connections per address.


def limiter(t=None, **numbers):
    """A RateLimit over an app that answers 200, a clock to move by hand, and `hit(ip, session,
    version, method)` -> (status, the response's headers as a dict). Pass `t` to share one
    clock between two limiters, and `shared=` to count in a shared file."""
    t = t if t is not None else [0.0]

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/plain")],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    limit = mcp_server.RateLimit(app, clock=lambda: t[0], **numbers)

    def hit(
        ip,
        session=None,
        version=None,
        method="POST",
        body=b'{"jsonrpc": "2.0", "id": 7, "method": "ping"}',
    ):
        sent = []

        async def send(m):
            sent.append(m)

        async def receive():
            return {"type": "http.request", "body": body}

        headers = [(b"mcp-session-id", session.encode())] if session else []
        headers += [(b"mcp-protocol-version", version.encode())] if version else []
        asyncio.run(
            limit(
                {"type": "http", "method": method, "client": (ip, 1), "headers": headers},
                receive,
                send,
            )
        )
        hit.body = b"".join(m.get("body", b"") for m in sent[1:])
        return sent[0]["status"], {k.decode(): v.decode() for k, v in sent[0]["headers"]}

    return limit, t, hit


def connect(hit, ip="1.1.1.1"):
    """Open a connection the way a client's first request does: no session id. -> the id handed out."""
    status, headers = hit(ip)
    assert status == 200
    return headers["mcp-session-id"]


def test_rate_limit_gives_each_connection_from_one_address_its_own_bucket():
    """Two users of one assistant arrive from the same address: one running out of
    requests does not slow the other."""
    _, t, hit = limiter(burst=3, rate=1.0)
    a, b = connect(hit), connect(hit)  # opening a connection takes one of its 3
    assert a != b
    assert [hit("1.1.1.1", a)[0] for _ in range(3)] == [200, 200, 429]
    assert [hit("1.1.1.1", b)[0] for _ in range(2)] == [200, 200]
    status, headers = hit("1.1.1.1", a)
    assert status == 429 and headers["retry-after"] == "1"
    t[0] += 1.0  # one second refills one request
    assert hit("1.1.1.1", a)[0] == 200


def test_rate_limit_follows_a_connection_across_addresses():
    """A vendor sends one user's requests from several of its addresses: the bucket is the connection's."""
    _, _, hit = limiter(burst=2, rate=1.0)
    a = connect(hit, "1.1.1.1")
    assert [hit("2.2.2.2", a)[0], hit("3.3.3.3", a)[0]] == [200, 429]


def test_rate_limit_hands_a_session_id_to_a_request_without_one_only():
    _, _, hit = limiter()
    a = connect(hit)
    assert mcp_server._SESSION_ID.fullmatch(a)
    status, headers = hit("1.1.1.1", a)
    assert status == 200 and "mcp-session-id" not in headers


def test_rate_limit_ceiling_per_address_answers_429_whatever_the_connection():
    _, t, hit = limiter(ip_burst=4, ip_rate=1.0)
    a, b = connect(hit), connect(hit)  # 2 of the address's 4
    assert [hit("1.1.1.1", a)[0], hit("1.1.1.1", b)[0]] == [200, 200]
    status, headers = hit("1.1.1.1", a)
    assert status == 429 and headers["retry-after"] == "1"
    assert hit("1.1.1.1")[0] == 429  # and no new connection either
    assert hit("2.2.2.2", a)[0] == 200  # another address has its own ceiling
    t[0] += 1.0
    assert hit("1.1.1.1", b)[0] == 200


def test_rate_limit_caps_new_connections_per_address():
    """Opening a fresh connection for every request does not step around the limit."""
    _, t, hit = limiter(new_burst=2, new_rate=1.0)
    a = connect(hit)
    connect(hit)
    status, headers = hit("1.1.1.1")
    assert status == 429 and headers["retry-after"] == "1" and "mcp-session-id" not in headers
    assert hit("1.1.1.1", a)[0] == 200  # a connection already open carries on
    assert hit("2.2.2.2")[0] == 200  # another address opens its own
    t[0] += 1.0
    assert hit("1.1.1.1")[0] == 200


def test_rate_limit_counts_an_unknown_session_id_as_a_new_connection():
    """After a deploy the table is empty: a client's old id is taken on, at the price of one
    new connection. A made-up id that is not in our form gets a fresh one instead."""
    limit, _, hit = limiter(burst=2, rate=1.0, new_burst=2, new_rate=1.0)
    old = "0123456789abcdef0123456789abcdef"
    status, headers = hit("1.1.1.1", old)
    assert status == 200 and "mcp-session-id" not in headers and old in limit.sessions
    assert [hit("1.1.1.1", old)[0] for _ in range(2)] == [200, 429]  # its own bucket from here on
    status, headers = hit("1.1.1.1", "x" * 5000)
    assert status == 200 and "x" * 5000 not in limit.sessions
    assert mcp_server._SESSION_ID.fullmatch(headers["mcp-session-id"])
    assert hit("1.1.1.1", "fedcba9876543210fedcba9876543210")[0] == 429  # the third new connection


def test_rate_limit_a_hammering_connection_does_not_use_up_its_address():
    """The point of HIR-444: one busy user must not throttle the others on the same address."""
    _, _, hit = limiter(burst=2, rate=1.0, ip_burst=10, ip_rate=1.0)
    a, b = connect(hit), connect(hit)
    assert [hit("1.1.1.1", a)[0] for _ in range(50)] == [200] + [429] * 49
    assert hit("1.1.1.1", b)[0] == 200


def test_rate_limit_holds_the_sessionless_protocol_version_to_the_address_ceiling():
    """A 2026-07-28 request has no handshake and no session id: nothing to key a connection on."""
    limit, _, hit = limiter(new_burst=1, ip_burst=3, ip_rate=1.0)
    results = [hit("1.1.1.1", version="2026-07-28") for _ in range(4)]
    assert [status for status, _ in results] == [200, 200, 200, 429]
    assert all("mcp-session-id" not in headers for _, headers in results)
    assert not limit.sessions.buckets and not limit.new_sessions.buckets


def full_table(monkeypatch, cap=5):
    """Buckets(burst 3, 1 a second) with a cap of `cap` visitors and a clock to move by hand;
    'hammer' has used its whole allowance and `cap - 1` others one request each, so the
    table is full and no visitor in it is idle."""
    monkeypatch.setattr(mcp_server, "_MAX_VISITORS", cap)
    t = [0.0]
    b = mcp_server.Buckets(3, 1.0, lambda: t[0])
    for _ in range(3):
        assert b.take("hammer") == 0
    assert b.take("hammer") > 0
    for i in range(cap - 1):
        t[0] += 0.01
        assert b.take(f"v{i}") == 0
    return b, t


def test_a_full_visitor_table_keeps_a_refused_visitor_refused(monkeypatch):
    # HIR-863: a new visitor at the cap used to wipe the table when nobody was idle,
    # handing a refused visitor a full allowance.
    b, _ = full_table(monkeypatch)
    assert b.take("newcomer") == 0
    assert "hammer" in b
    assert b.take("hammer") > 0


def test_a_full_visitor_table_forgets_only_the_oldest_when_nobody_is_idle(monkeypatch):
    b, _ = full_table(monkeypatch)
    assert b.take("newcomer") == 0
    assert "v0" not in b
    assert all(k in b for k in ("hammer", "v1", "v2", "v3", "newcomer"))


def test_a_full_visitor_table_forgets_idle_visitors_first(monkeypatch):
    b, t = full_table(monkeypatch)
    t[0] += 2.5  # the others are full again; hammer has 2.5 of its 3 back
    assert b.take("newcomer") == 0
    assert set(b.buckets) == {"hammer", "newcomer"}


def test_a_visitor_table_of_only_refused_visitors_grows_rather_than_forget_one(monkeypatch):
    monkeypatch.setattr(mcp_server, "_MAX_VISITORS", 2)
    b = mcp_server.Buckets(1, 1.0, lambda: 0.0)
    assert b.take("a") == 0 and b.take("b") == 0  # both now at 0: refused
    assert b.take("c") == 0
    assert all(k in b for k in "abc")
    assert b.take("a") > 0


def test_rate_limit_answers_405_to_a_listening_stream():
    """A client holding a session id may open a GET stream; the stateless server has nothing to push."""
    _, _, hit = limiter()
    status, headers = hit("1.1.1.1", connect(hit), method="GET")
    assert status == 405 and headers["allow"] == "POST"


# One count for every server process (HIR-933): the live site runs two, and with the
# buckets in each one's memory a visitor got about twice the allowance.


def two_copies(tmp_path, **numbers):
    """Two RateLimits, each with its own connection to one shared file, as the two server
    processes have; one clock. -> (copy A's hit, copy B's hit, the clock)."""
    t = [1_000_000.0]
    path = tmp_path / "radar-mcp-limit.db"
    _, _, a = limiter(t, shared=mcp_server.SharedCounts(path), **numbers)
    _, _, b = limiter(t, shared=mcp_server.SharedCounts(path), **numbers)
    return a, b, t


def test_two_server_copies_refuse_new_connections_at_the_stated_limit_not_double(tmp_path):
    """The ticket's test: requests alternate between the copies, as the live site's do, and
    the 61st new connection a minute from one address is refused, not the 121st."""
    a, b, _ = two_copies(tmp_path, new_burst=60, new_rate=1.0)
    statuses = [(a if i % 2 else b)("1.1.1.1")[0] for i in range(120)]
    assert statuses == [200] * 60 + [429] * 60


def test_two_server_copies_share_one_connections_allowance(tmp_path):
    a, b, t = two_copies(tmp_path, burst=4, rate=1.0)
    s = connect(a)  # one of its 4
    assert [b("1.1.1.1", s)[0], a("1.1.1.1", s)[0], b("1.1.1.1", s)[0]] == [200] * 3
    assert a("1.1.1.1", s)[0] == 429 and b("1.1.1.1", s)[0] == 429
    t[0] += 1.0
    assert b("1.1.1.1", s)[0] == 200


def test_a_connection_opened_on_one_copy_is_known_to_the_other(tmp_path):
    """A connection's later requests that land on the other process are not charged as new
    connections: with two new connections allowed, three requests on one connection pass."""
    a, b, _ = two_copies(tmp_path, new_burst=1, new_rate=0.001)
    s = connect(a)
    assert [b("1.1.1.1", s)[0] for _ in range(3)] == [200] * 3
    assert b("1.1.1.1")[0] == 429  # and the address's one new connection is spent on both


def test_the_shared_file_keeps_no_visitor_address(tmp_path):
    a, _, _ = two_copies(tmp_path)
    connect(a, "203.0.113.7")
    raw = (tmp_path / "radar-mcp-limit.db").read_bytes()
    raw += (tmp_path / "radar-mcp-limit.db-wal").read_bytes()
    assert b"203.0.113.7" not in raw


def test_a_wall_clock_set_back_does_not_drain_a_shared_allowance(tmp_path):
    a, _, t = two_copies(tmp_path, burst=3, rate=1.0)
    s = connect(a)
    t[0] -= 3600
    assert [a("1.1.1.1", s)[0] for _ in range(3)] == [200, 200, 429]


def test_the_rate_limit_counts_in_its_own_memory_when_the_shared_file_is_unusable(tmp_path, capsys):
    """A file that cannot be opened must not take the assistant down: the limit still
    holds, per process, and the log says why."""
    _, _, hit = limiter(new_burst=2, new_rate=0.001, shared=mcp_server.SharedCounts(tmp_path))
    assert [hit("1.1.1.1")[0] for _ in range(3)] == [200, 200, 429]
    assert "shared counts unusable" in capsys.readouterr().err


def test_after_a_brief_lock_the_rate_limit_returns_to_the_shared_count(tmp_path, capsys):
    """A brief SQLite lock makes a process fall back to its own memory safely, and once the
    lock clears it returns to the shared count by itself without a restart (HIR-1170)."""
    t = [1_000_000.0]
    path = tmp_path / "radar-mcp-limit.db"
    _, _, a = limiter(
        t, shared=mcp_server.SharedCounts(path, timeout=0.05), new_burst=4, new_rate=0.001
    )
    _, _, b = limiter(
        t, shared=mcp_server.SharedCounts(path, timeout=0.05), new_burst=4, new_rate=0.001
    )
    # Copy A creates the shared file and spends 1 of the 4 shared new-connection tokens.
    assert a("1.1.1.1")[0] == 200

    # Hold a write lock past copy B's timeout: B falls back to in-memory counting safely.
    locker = sqlite3.connect(path, isolation_level=None)
    locker.execute("BEGIN IMMEDIATE")
    try:
        assert b("1.1.1.1")[0] == 200
    finally:
        locker.execute("ROLLBACK")
        locker.close()
    assert "shared counts unusable" in capsys.readouterr().err

    # Once the lock clears and the retry pause passes, B returns to the shared count:
    # only the 3 remaining shared tokens are left across A and B combined.
    t[0] += mcp_server._SHARED_RETRY_S
    assert [b("1.1.1.1")[0], a("1.1.1.1")[0], b("1.1.1.1")[0]] == [200, 200, 200]
    assert b("1.1.1.1")[0] == 429
    assert a("1.1.1.1")[0] == 429


def test_a_persistent_write_lock_logs_once_and_keeps_fallback_sessions_recognized(tmp_path, capsys):
    """While a WAL-mode shared file stays write-locked across retry intervals, fallback logs
    only once on stderr and sessions created during fallback are not mischarged as new
    connections (HIR-1170)."""
    t = [1_000_000.0]
    path = tmp_path / "radar-mcp-limit.db"
    _, _, a = limiter(
        t, shared=mcp_server.SharedCounts(path, timeout=0.05), new_burst=2, new_rate=0.001
    )
    _, _, b = limiter(
        t, shared=mcp_server.SharedCounts(path, timeout=0.05), new_burst=2, new_rate=0.001
    )
    # Copy A creates the WAL-mode shared file before the lock begins.
    assert a("2.2.2.2")[0] == 200

    locker = sqlite3.connect(path, isolation_level=None)
    locker.execute("BEGIN IMMEDIATE")
    try:
        s1 = connect(b, "1.1.1.1")
        t[0] += mcp_server._SHARED_RETRY_S
        assert b("1.1.1.1", s1)[0] == 200
        t[0] += mcp_server._SHARED_RETRY_S
        assert b("1.1.1.1", s1)[0] == 200
    finally:
        locker.execute("ROLLBACK")
        locker.close()

    assert capsys.readouterr().err.count("shared counts unusable") == 1

    # Once the lock clears, the next write recovers the shared file and persists s1 there.
    t[0] += mcp_server._SHARED_RETRY_S
    assert b("1.1.1.1", s1)[0] == 200
    assert a("1.1.1.1", s1)[0] == 200


def test_the_served_rate_limit_counts_in_one_shared_file_per_database(db_path, tmp_path):
    app = create_app(db_path, TAX)
    (route,) = [r for r in app.router.routes if getattr(r, "path", None) == "/mcp"]
    shared = route.app.sessions.shared
    assert shared is route.app.addresses.shared is route.app.new_sessions.shared
    # The file a second process over the same database opens.
    assert shared.path == str(mcp_server.SharedCounts.path_for(db_path))
    assert mcp_server.SharedCounts.path_for(tmp_path / "other.db") != Path(shared.path)


def test_the_shared_file_lives_in_memory_not_on_disk(tmp_path):
    """The privacy policy: a visitor's address is used only briefly in memory to limit
    requests. On the server the file is on the RAM disk; without one, the temp folder."""
    ram = tmp_path / "shm"
    ram.mkdir()
    assert mcp_server.SharedCounts.path_for("x.db", ram).parent == ram
    assert mcp_server.SharedCounts.path_for("x.db", tmp_path / "none").parent == Path(
        mcp_server.tempfile.gettempdir()
    )


def test_shared_counts_uses_keyed_hmac_and_owner_only_permissions(tmp_path, monkeypatch):
    """SharedCounts stores keyed HMAC-SHA256 digests (never unkeyed SHA-256) and creates
    its SQLite file with 0o600 owner-only permissions (HIR-1169)."""
    import hashlib
    import stat

    ip = "203.0.113.7"
    unkeyed_prefixed = hashlib.sha256(f"hiring-radar mcp limit:{ip}".encode()).hexdigest()
    unkeyed_bare = hashlib.sha256(ip.encode()).hexdigest()

    monkeypatch.delenv("HIRING_RADAR_HASH_SECRET", raising=False)
    p1 = tmp_path / "limit-1.db"
    sc1 = mcp_server.SharedCounts(p1)
    sc1.take("address", ip, 10, 1.0, 1_000_000.0)
    sc1._close()

    assert stat.S_IMODE(p1.stat().st_mode) == 0o600
    c1 = sqlite3.connect(p1)
    who_ephemeral = c1.execute("SELECT who FROM bucket").fetchone()[0]
    c1.close()
    assert who_ephemeral != unkeyed_prefixed
    assert who_ephemeral != unkeyed_bare

    sc_a = mcp_server.SharedCounts(tmp_path / "a.db", secret="key-a")
    sc_b = mcp_server.SharedCounts(tmp_path / "b.db", secret="key-b")
    assert sc_a._name(ip) != sc_b._name(ip)

    monkeypatch.setenv("HIRING_RADAR_HASH_SECRET", "env-key-1")
    h1 = mcp_server.SharedCounts(tmp_path / "e1.db")._name(ip)
    monkeypatch.setenv("HIRING_RADAR_HASH_SECRET", "env-key-2")
    h2 = mcp_server.SharedCounts(tmp_path / "e2.db")._name(ip)
    assert h1 != h2


def test_shared_counts_prunes_rows_older_than_one_hour_across_restarts(tmp_path):
    """5 restarts of 900 writes each spaced across >1h leaves 0 rows older than 1 hour
    in SharedCounts, even though no single process reaches 1,000 writes (HIR-1169)."""
    path = tmp_path / "radar-mcp-limit.db"
    now = 1_000_000.0
    for restart in range(5):
        sc = mcp_server.SharedCounts(path, secret="test-secret")
        for i in range(900):
            now += 1.5  # 900 * 1.5s = 1350s per restart; 5 restarts = 6750s (> 1 hour)
            sc.take("address", f"198.51.{restart}.{i}", 300, 5.0, now)
        sc._close()

    c = sqlite3.connect(path)
    stale = c.execute(
        "SELECT count(*) FROM bucket WHERE at <= ?", (now - mcp_server._SHARED_FORGET_S,)
    ).fetchone()[0]
    recent = c.execute(
        "SELECT count(*) FROM bucket WHERE at > ?", (now - mcp_server._SHARED_FORGET_S,)
    ).fetchone()[0]
    c.close()
    assert stale == 0
    assert recent > 0


def test_shared_counts_concurrent_take_and_prune_are_thread_safe(tmp_path):
    """Concurrent take() (event loop thread) and prune() (worker thread) on one
    SharedCounts instance must not collide on the shared SQLite connection or trigger
    fallback (HIR-1169)."""
    import threading

    path = tmp_path / "radar-mcp-limit.db"
    sc = mcp_server.SharedCounts(path, secret="test-secret")
    buckets = mcp_server.Buckets(300, 5.0, lambda: 1_000_000.0, shared=sc, kind="address")
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def writer():
        try:
            barrier.wait()
            for i in range(500):
                buckets.take(f"198.51.100.{i % 250}")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    def pruner():
        try:
            barrier.wait()
            for i in range(500):
                sc.prune(1_000_000.0 + i)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    t1 = threading.Thread(target=writer)
    t2 = threading.Thread(target=pruner)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    sc._close()

    assert errors == []
    assert sc.in_fallback is False


# The refusal (HIR-218): a JSON-RPC error the client hands its model, saying which limit,
# its numbers and how long to wait.


def refusal(hit, *args, **kwargs):
    status, headers = hit(*args, **kwargs)
    assert status == 429 and headers["content-type"] == "application/json"
    return headers, json.loads(hit.body)


def test_refusal_over_a_connections_allowance_says_which_limit_and_how_long_to_wait():
    _, t, hit = limiter(burst=2, rate=0.5)
    a = connect(hit)
    hit("1.1.1.1", a)
    t[0] += 0.5  # a quarter of a request back: 1.5 s to wait
    headers, msg = refusal(hit, "1.1.1.1", a)
    assert headers["retry-after"] == "2"
    assert msg["jsonrpc"] == "2.0" and msg["id"] == 7  # the refused request's own id
    assert msg["error"]["code"] == mcp_server.RATE_LIMITED
    assert msg["error"]["data"] == {"retry_after": 2, "limit": "connection"}
    assert msg["error"]["message"] == (
        "Hiring Radar's request limit for this connection is used up: up to 2 "
        "requests at once, then about 30 a minute. Try again in 2 seconds."
    )


def test_refusal_names_the_address_ceiling_and_says_it_is_shared():
    _, _, hit = limiter(ip_burst=2, ip_rate=1.0)
    a = connect(hit)
    hit("1.1.1.1", a)
    headers, msg = refusal(hit, "1.1.1.1", a)
    assert headers["retry-after"] == "1" and msg["error"]["data"] == {
        "retry_after": 1,
        "limit": "address",
    }
    assert (
        "network address is used up: up to 2 requests at once, then about 60 a minute, shared by everyone"
        in msg["error"]["message"]
    )
    assert msg["error"]["message"].endswith("Try again in 1 second.")
    _, msg = refusal(
        hit, "1.1.1.1", version="2026-07-28"
    )  # the protocol with no connections meets it too
    assert msg["error"]["data"]["limit"] == "address"


def test_refusal_of_a_new_connection_says_to_keep_the_open_one():
    _, _, hit = limiter(new_burst=1, new_rate=1.0)
    connect(hit)
    headers, msg = refusal(hit, "1.1.1.1")
    assert "mcp-session-id" not in headers
    assert msg["error"]["data"]["limit"] == "new_connections"
    assert "Keep using the connection already open" in msg["error"]["message"]


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'[{"jsonrpc": "2.0", "id": 1, "method": "ping"}]',
        b'{"jsonrpc": "2.0", "id": true}',
        b'{"jsonrpc": "2.0", "method": "x"}',
        b'{"id": 1, "pad": "' + b"x" * 70_000 + b'"}',
    ],
    ids=["not-json", "batch", "bool-id", "notification", "too-large"],
)
def test_refusal_answers_a_null_id_when_the_request_has_no_usable_one(body):
    """A batch, a body that is not JSON, a notification or a body too large to read: id null,
    which JSON-RPC allows when the id cannot be read."""
    _, _, hit = limiter(burst=1)
    a = connect(hit)
    _, msg = refusal(hit, "1.1.1.1", a, body=body)
    assert msg["id"] is None and msg["error"]["data"]["limit"] == "connection"


def test_a_real_mcp_client_over_its_limit_gets_the_message_not_a_server_error(db_path):
    """End to end, the MCP library's own client through the whole app: the tool call over
    the limit fails with our sentence, which is what the person's assistant reads."""
    app = create_app(db_path, TAX)
    (route,) = [r for r in app.router.routes if getattr(r, "path", None) == "/mcp"]
    route.app.sessions.burst = 4  # initialize, initialized, tools/list, one tool call
    route.app.sessions.clock = lambda: 1000.0  # freeze refill so slow runners stay over limit

    async def run():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://hiring-radar.test"
            )
            url = "http://hiring-radar.test/mcp"
            async with (
                http,
                Client(streamable_http_client(url, http_client=http), mode="legacy") as client,
            ):
                first = await client.call_tool("search_jobs", {"city": ["Berlin"]})
                try:
                    await client.call_tool("search_jobs", {"city": ["Berlin"]})
                except Exception as e:  # noqa: BLE001 - whatever the library raises
                    return first, e
                return first, None

    first, refused = asyncio.run(run())
    assert not first.is_error
    assert refused is not None and "request limit for this connection is used up" in str(refused)
    assert "Try again in" in str(refused)


def test_the_app_serves_mcp_behind_the_rate_limit(db_path):
    """/mcp on the dashboard's app goes through the rate limit: `initialize`, which has no
    session id yet, is answered with one; that connection over its allowance gets 429 while a
    second connection from the same address is still served."""
    app = create_app(db_path, TAX)
    (route,) = [r for r in app.router.routes if getattr(r, "path", None) == "/mcp"]
    assert isinstance(route.app, mcp_server.RateLimit)
    route.app.sessions.burst = 2
    route.app.sessions.clock = lambda: 1000.0  # freeze refill so slow runners stay over limit
    initialize = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1"},
        },
    }
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}
    headers = {
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": "2025-06-18",
    }
    with TestClient(app) as c:

        def connect_and_ping():
            hello = c.post("/mcp", json=initialize, headers=headers)
            assert hello.status_code == 200 and hello.json()["result"]["serverInfo"]
            mine = {**headers, "mcp-session-id": hello.headers["mcp-session-id"]}
            return [c.post("/mcp", json=ping, headers=mine) for _ in range(2)]

        first, second = connect_and_ping()
        assert (
            first.status_code == 200
            and second.status_code == 429
            and second.headers["retry-after"] == "1"
        )
        assert connect_and_ping()[0].status_code == 200
