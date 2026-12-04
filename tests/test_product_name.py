"""The product is written "Hiring Radar" in everything a person or an assistant reads
(HIR-584, Chandler 3 Dec 2026). `hiring-radar` stays only as a technical identifier: the
repo, the domain, file names and paths, storage keys, the MCP server's id. The rendered
site is checked in web/src/visualDirection.test.jsx; this file checks the rest."""

import asyncio
import re
from pathlib import Path

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app import admin, db, discovery, mcp_output, mcp_server
from app.api import create_app
from tests.test_api import TAX
from tests.test_queries import NOW

ROOT = Path(__file__).resolve().parent.parent

# The lowercase name, except where it is the start of a longer identifier: a file or unit
# name (hiring-radar-backup, hiring-radar.db), a path or a URI (hiring-radar/, hiring-radar://).
# A sentence that ends on the name ("... in hiring-radar.") is still caught.
AS_A_NAME = re.compile(r"hiring-radar(?![-\w/]|\.\w|://)", re.I)

# Docs written for people. The decisions logs are a dated record and stay as written.
PROSE = [
    "README.md",
    "AGENTS.md",
    "deploy/README.md",
    *sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "docs").glob("*.md")),
]


def prose_uses(text: str) -> list[str]:
    """Lines where the lowercase name is used as a name: code blocks, inline code, URLs and
    link targets are identifiers and are skipped."""
    text = re.sub(r"```.*?```", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
    found = []
    for line in text.splitlines():
        s = re.sub(r"`[^`]*`", "", line)
        s = re.sub(r"\b(?:https?|gs)://\S+", "", s)
        s = re.sub(r"\]\([^)]*\)", "]", s)
        if AS_A_NAME.search(s):
            found.append(line.strip())
    return found


def test_the_check_catches_the_name_and_lets_identifiers_through():
    assert prose_uses("hiring-radar collects jobs.") == ["hiring-radar collects jobs."]
    assert prose_uses("It runs in hiring-radar.") == ["It runs in hiring-radar."]
    assert prose_uses("hiring-radar's server") == ["hiring-radar's server"]
    assert prose_uses("# hiring-radar") == ["# hiring-radar"]
    assert prose_uses("not by hiring-radar: read") == ["not by hiring-radar: read"]
    for ok in [
        "Hiring Radar collects jobs.",
        "the `hiring-radar` id",
        "```\nclaude mcp add hiring-radar\n```",
        "see https://github.com/x/hiring-radar/pull/1",
        "[PR](https://github.com/x/hiring-radar)",
        "the unit hiring-radar-poll.service",
        "data/hiring-radar.db",
        "hiring-radar://skills",
    ]:
        assert prose_uses(ok) == [], ok


def test_docs_for_people_write_the_name_as_hiring_radar():
    found = {path: uses for path in PROSE if (uses := prose_uses((ROOT / path).read_text()))}
    assert found == {}
    assert (ROOT / "README.md").read_text().startswith("# Hiring Radar\n")


def test_agents_md_states_the_rule():
    text = " ".join((ROOT / "AGENTS.md").read_text().split())
    assert "The product is written Hiring Radar" in text


def test_the_mcp_server_shows_people_the_name_and_keeps_its_id(tmp_path):
    """What a client reads on connecting: the id stays `hiring-radar` (clients and the site
    watch match on it); the title a person sees is "Hiring Radar"."""
    path = tmp_path / "t.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    app = create_app(path, TAX)

    async def run():
        async with app.router.lifespan_context(app):
            http = httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://test"
            )
            async with (
                http,
                Client(streamable_http_client("http://test/mcp", http_client=http)) as client,
            ):
                tools = (await client.list_tools()).tools
                resources = (await client.list_resources()).resources
                return client.server_info, tools, resources

    info, tools, resources = asyncio.run(run())
    assert (info.name, info.title) == ("hiring-radar", "Hiring Radar")
    assert info.description == discovery.DESCRIPTION
    readable = [
        info.description,
        mcp_server.INSTRUCTIONS,
        *(t.description for t in tools),
        *(r.description or "" for r in resources),
        *(r.name for r in resources),
    ]
    assert [s for s in readable if AS_A_NAME.search(s)] == []


def test_the_server_card_and_the_registry_entry_carry_the_same_title(tmp_path):
    card = asyncio.run(
        discovery.server_card(mcp_server.build_server(tmp_path / "t.db", TAX, lambda: NOW))
    )
    registry = (ROOT / "deploy" / "mcp-registry" / "server.json").read_text()
    assert card["title"] == "Hiring Radar"
    assert '"title": "Hiring Radar"' in registry


def test_other_pages_and_messages_people_read(tmp_path):
    assert "<title>Hiring Radar admin</title>" in admin.page([], [], NOW)
    assert create_app(tmp_path / "t.db", TAX).title == "Hiring Radar"
    for text in (mcp_output.BEGIN, mcp_output.EMPLOYER_NOTE):
        assert not AS_A_NAME.search(text)
