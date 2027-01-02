"""Tests for server-rendered semantic HTML snapshots inside #root (HIR-1357)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, queries as q
from app.api import create_app
from app.extract import Degree, Extraction, German, Mention, Production, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting
from tests.test_api import TAX

ROOT = Path(__file__).resolve().parent.parent
WEB_INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
NOW = "2026-12-29T10:00:00Z"
BODY = (
    " We build production LLM retrieval, evaluation, and Python backend systems using Docker"
    " and PostgreSQL. Work closely with applied research teams shipping reliable software."
) * 6


def _add_job(
    conn,
    *,
    company: str,
    title: str,
    location: str,
    sid: str,
    mentions: list[Mention],
    family_override: str | None = None,
    summary: str | None = None,
    duties: list[str] | None = None,
    salary: tuple[int, int, str, str] | None = None,
    body: str = BODY,
) -> int:
    p = Posting(
        "greenhouse",
        sid,
        f"https://boards.greenhouse.io/acme/jobs/{sid}",
        company,
        title,
        location,
        f"{title} at {company}.{body}",
    )
    jid = ingest_one(conn, p, NOW, require_city=False, trust_title=True).job_id
    if family_override is not None:
        conn.execute("UPDATE job SET family = ? WHERE id = ?", (family_override, jid))
        conn.commit()
    ex = Extraction(
        seniority=Seniority("senior", "stated", title),
        german=German("required", "stated", "German"),
        degree=Degree("master", "required", True, "MSc"),
        production=Production("required", "stated", "production"),
        mentions=mentions,
        extractor_version="x1",
        taxonomy_version=3,
    )
    text = conn.execute("SELECT description_text FROM job WHERE id=?", (jid,)).fetchone()[0]
    store_extraction(conn, jid, ex, "model", text)
    if summary or duties or salary:
        smin, smax, scur, sper = salary if salary else (None, None, None, None)
        conn.execute(
            "INSERT OR REPLACE INTO job_facts"
            " (job_id, facts_version, model, read_at, summary, duties, work_mode,"
            "  salary_min, salary_max, salary_currency, salary_period)"
            " VALUES (?, 'f1', 'test-model', ?, ?, ?, 'hybrid', ?, ?, ?, ?)",
            (jid, NOW, summary or "", json.dumps(duties or []), smin, smax, scur, sper),
        )
        conn.commit()
    return jid


@pytest.fixture
def site(tmp_path, monkeypatch):
    db_path = tmp_path / "ssr.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    berlin_id = _add_job(
        conn,
        company="Acme AI",
        title="Senior AI Engineer",
        location="Berlin, Germany",
        sid="berlin-1",
        mentions=[
            Mention("python", "required", "Python"),
            Mention("rag", "required", "retrieval"),
            Mention("docker", "nice_to_have", "Docker"),
        ],
        summary="Build retrieval pipelines and agent evaluation tooling.",
        duties=["Ship retrieval services", "Evaluate LLM quality"],
        salary=(90000, 115000, "EUR", "year"),
    )
    sf_id = _add_job(
        conn,
        company="Bay ML",
        title="ML Engineer",
        location="San Francisco, CA",
        sid="sf-1",
        mentions=[
            Mention("python", "required", "Python"),
            Mention("pytorch", "required", "PyTorch"),
        ],
    )
    xss_id = _add_job(
        conn,
        company='Evil <img src=x onerror="alert(1)">',
        title="AI <script>boom()</script> Engineer",
        location="Berlin, Germany",
        sid="xss-1",
        mentions=[Mention("python", "required", "Python")],
        body=(" <script>evil()</script> Build Python systems in production." * 12),
    )
    inc_id = _add_job(
        conn,
        company="Hidden Inc",
        title="Software Engineer",
        location="Berlin, Germany",
        sid="inc-1",
        mentions=[Mention("python", "required", "Python")],
        family_override="software-engineer",
    )
    conn.close()

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(WEB_INDEX, encoding="utf-8")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)

    with TestClient(create_app(db_path, TAX)) as client:
        yield {
            "client": client,
            "berlin_id": berlin_id,
            "sf_id": sf_id,
            "xss_id": xss_id,
            "inc_id": inc_id,
        }


def _snapshot(html_text: str) -> str:
    m = re.search(
        r'<div id="root">(<article class="ssr-snapshot">.*?</article>)</div>', html_text, re.S
    )
    assert m, "expected .ssr-snapshot inside #root"
    return m.group(1)


def test_home_snapshot_lists_live_markets_and_counts(site):
    snap = _snapshot(site["client"].get("/").text)
    assert "<h1>Find the right job based on your skills.</h1>" in snap
    assert "3 open roles across 3 companies" in snap
    assert 'href="/berlin"' in snap
    assert 'href="/san-francisco"' in snap
    assert 'href="/berlin/market"' in snap
    assert 'href="/about-the-data"' in snap
    assert 'href="/connect"' in snap
    assert "Hidden Inc" not in snap
    assert "software-engineer" not in snap


def test_city_and_family_snapshots_list_real_jobs_and_exclude_incubating(site):
    snap = _snapshot(site["client"].get("/berlin").text)
    assert "<h1>AI &amp; Data jobs in Berlin</h1>" in snap
    assert f'href="/jobs/{site["berlin_id"]}"' in snap
    assert "Senior AI Engineer" in snap
    assert "Acme AI" in snap
    assert "EUR 90,000–115,000 / year" in snap
    assert "Build retrieval pipelines and agent evaluation tooling." in snap
    assert "Hidden Inc" not in snap
    assert "software-engineer" not in snap

    fam_snap = _snapshot(site["client"].get("/berlin/ai-engineer").text)
    assert "<h1>AI Engineer jobs in Berlin</h1>" in fam_snap
    assert f'href="/jobs/{site["berlin_id"]}"' in fam_snap
    assert 'href="/berlin/ai-engineer/market"' in fam_snap


def test_market_and_compare_snapshots_render_skill_tables(site):
    market_snap = _snapshot(site["client"].get("/berlin/market").text)
    assert "<h1>AI &amp; Data skill demand in Berlin</h1>" in market_snap
    assert "<table>" in market_snap
    assert "<td>Python</td><td>100.0%</td><td>2</td>" in market_snap
    assert "<td>RAG</td><td>50.0%</td><td>1</td>" in market_snap

    fam_market = _snapshot(site["client"].get("/berlin/ai-engineer/market").text)
    assert "<h1>AI Engineer skill demand in Berlin</h1>" in fam_market
    assert "<td>Python</td>" in fam_market

    cmp_snap = _snapshot(site["client"].get("/compare/berlin+san-francisco").text)
    assert "<h1>Berlin vs San Francisco — skill demand comparison</h1>" in cmp_snap
    assert "<th>Berlin</th><th>San Francisco</th>" in cmp_snap
    assert "<td>Python</td><td>100.0%</td><td>100.0%</td>" in cmp_snap


def test_job_snapshot_shows_facts_skills_and_description(site):
    snap = _snapshot(site["client"].get(f"/jobs/{site['berlin_id']}").text)
    assert "<h1>Senior AI Engineer — Acme AI</h1>" in snap
    assert "<dd>Open</dd>" in snap
    assert "<dd>Berlin</dd>" in snap
    assert "<dd>Hybrid</dd>" in snap
    assert "<dd>EUR 90,000–115,000 / year</dd>" in snap
    assert "Opens on boards.greenhouse.io" in snap
    assert "Ship retrieval services" in snap
    assert "<h2>Required skills</h2>" in snap
    assert "<li>RAG</li>" in snap
    assert "<h2>Nice-to-have skills</h2>" in snap
    assert "<li>Docker</li>" in snap
    assert "<h2>Description</h2><pre>" in snap


def test_about_and_connect_snapshots(site):
    about_snap = _snapshot(site["client"].get("/about-the-data").text)
    assert "<h1>About the data</h1>" in about_snap
    assert f"list of {len(TAX.skills)} skills" in about_snap
    assert "github.com/chandlershortlidge/hiring-radar" in about_snap
    assert "https://creativecommons.org/licenses/by/4.0/" in about_snap
    assert "original job postings remain the property of their employers" in about_snap

    connect_snap = _snapshot(site["client"].get("/connect").text)
    assert "<h1>Connect MCP</h1>" in connect_snap
    assert "https://hiringradar.app/mcp" in connect_snap
    assert 'href="/llms.txt"' in connect_snap


def test_snapshots_escape_xss_and_omit_react_interactive_selectors(site):
    full_html = site["client"].get(f"/jobs/{site['xss_id']}").text
    snap = _snapshot(full_html)
    assert "<script>boom()</script>" not in snap
    assert "<script>evil()</script>" not in snap
    assert "<img src=x" not in snap
    assert "&lt;script&gt;boom()&lt;/script&gt;" in snap
    assert "&lt;script&gt;evil()&lt;/script&gt;" in snap

    for path in (
        "/",
        "/berlin",
        "/berlin/market",
        "/compare/berlin+san-francisco",
        f"/jobs/{site['berlin_id']}",
        "/about-the-data",
        "/connect",
    ):
        s = _snapshot(site["client"].get(path).text)
        for forbidden in (
            'id="job-title"',
            'id="about-title"',
            'id="connect-title"',
            'class="hero"',
            'class="qbar"',
            'class="jobs"',
            'class="chart"',
            'class="tabs"',
            'class="empty"',
            'class="posting"',
        ):
            assert forbidden not in s, (path, forbidden)


def test_page_cache_avoids_recomputing_repeat_requests(site, monkeypatch):
    calls = 0
    real = q.list_jobs

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(q, "list_jobs", counted)
    r1 = site["client"].get("/berlin")
    r2 = site["client"].get("/berlin/")
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.text == r2.text
    assert calls == 1
