"""Tests for JSON-LD structured data (HIR-1358): WebSite, Dataset, BreadcrumbList, JobPosting."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, scope, seo_schema
from app.api import create_app
from app.extract import Degree, Extraction, German, Mention, Production, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting
from tests.test_api import TAX

ROOT = Path(__file__).resolve().parent.parent
WEB_INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
NOW = "2026-12-29T10:00:00Z"
OLD = "2026-10-01T10:00:00Z"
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
    source: str,
    sid: str,
    when: str = NOW,
    salary: tuple[int | None, int | None, str, str] | None = None,
    body: str = BODY,
    posted_at: str | None = None,
) -> int:
    p = Posting(
        source,
        sid,
        f"https://example.com/jobs/{sid}",
        company,
        title,
        location,
        f"{title} at {company}.{body}",
        posted_at=posted_at,
    )
    jid = ingest_one(conn, p, when, require_city=False, trust_title=True).job_id
    ex = Extraction(
        seniority=Seniority("senior", "stated", title),
        german=German(None, None, None),
        degree=Degree(None, None, False, None),
        production=Production("required", "stated", "production"),
        mentions=[Mention("python", "required", "Python")],
        extractor_version="x1",
        taxonomy_version=3,
    )
    text = conn.execute("SELECT description_text FROM job WHERE id=?", (jid,)).fetchone()[0]
    store_extraction(conn, jid, ex, "model", text)
    if salary is not None:
        smin, smax, scur, sper = salary
        conn.execute(
            "INSERT OR REPLACE INTO job_facts"
            " (job_id, facts_version, model, read_at, summary, duties,"
            "  salary_min, salary_max, salary_currency, salary_period)"
            " VALUES (?, 'f1', 'test-model', ?, 'Role summary.', '[]', ?, ?, ?, ?)",
            (jid, when, smin, smax, scur, sper),
        )
        conn.commit()
    return jid


def _jsonld_blocks(html_text: str) -> list[dict]:
    raw_blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html_text, re.S)
    return [json.loads(b) for b in raw_blocks]


@pytest.fixture
def site(tmp_path, monkeypatch):
    db_path = tmp_path / "schema.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    berlin_id = _add_job(
        conn,
        company="Acme AI",
        title="Senior AI Engineer",
        location="Berlin, Germany",
        source="greenhouse",
        sid="gh-1",
        salary=(90000, 120000, "EUR", "year"),
        posted_at="2026-12-20T09:00:00Z",
    )
    remote_id = _add_job(
        conn,
        company="Euro Cloud",
        title="ML Engineer",
        location="Remote (EU)",
        source="arbeitnow",
        sid="ab-1",
        salary=(100000, 100000, "EUR", "year"),
    )
    closed_id = _add_job(
        conn,
        company="Old Corp",
        title="Data Scientist",
        location="Munich, Germany",
        source="greenhouse",
        sid="gh-old",
        when=OLD,
    )
    xss_id = _add_job(
        conn,
        company="Safe Corp",
        title="AI Engineer",
        location="Berlin, Germany",
        source="ashby",
        sid="ash-xss",
        body=(" Build Python systems </script><script>alert(1)</script> <!-- comment --> " * 10),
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
            "remote_id": remote_id,
            "closed_id": closed_id,
            "xss_id": xss_id,
        }


def test_every_non_remote_live_city_has_postal_address():
    missing = [
        p
        for p in scope.live_places()
        if p != seo_schema.REMOTE_EU and p not in seo_schema.CITY_ADDRESS
    ]
    assert missing == []
    for city, (locality, region, country) in seo_schema.CITY_ADDRESS.items():
        assert locality and region and country, f"incomplete address for {city}"


def test_home_market_and_about_emit_website_dataset_and_breadcrumbs(site):
    home = _jsonld_blocks(site["client"].get("/").text)
    assert [b["@type"] for b in home] == ["WebSite"]
    assert home[0]["url"] == "https://hiringradar.app/"

    about = _jsonld_blocks(site["client"].get("/about-the-data").text)
    assert [b["@type"] for b in about] == ["Dataset"]
    assert about[0]["dateModified"] == "2026-12-29"
    assert about[0]["license"] == seo_schema.DATASET_LICENSE

    market = _jsonld_blocks(site["client"].get("/berlin/ai-engineer/market").text)
    assert [b["@type"] for b in market] == ["Dataset", "BreadcrumbList"]
    assert "AI Engineer Skill Demand in Berlin" in market[0]["name"]
    assert market[0]["dateModified"] == "2026-12-29"
    assert market[0]["license"] == seo_schema.DATASET_LICENSE
    assert len(market[1]["itemListElement"]) == 4


def test_canonical_open_job_emits_valid_job_posting_jsonld(site):
    blocks = _jsonld_blocks(site["client"].get(f"/jobs/{site['berlin_id']}").text)
    by_type = {b["@type"]: b for b in blocks}
    assert "JobPosting" in by_type and "BreadcrumbList" in by_type

    jp = by_type["JobPosting"]
    assert jp["title"] == "Senior AI Engineer"
    assert jp["hiringOrganization"]["name"] == "Acme AI"
    assert jp["datePosted"] == "2026-12-20"
    assert jp["directApply"] is True
    assert jp["url"] == f"https://hiringradar.app/jobs/{site['berlin_id']}"
    assert jp["jobLocation"]["address"] == {
        "@type": "PostalAddress",
        "addressLocality": "Berlin",
        "addressRegion": "BE",
        "addressCountry": "DE",
    }
    assert jp["baseSalary"] == {
        "@type": "MonetaryAmount",
        "currency": "EUR",
        "value": {
            "@type": "QuantitativeValue",
            "unitText": "YEAR",
            "minValue": 90000,
            "maxValue": 120000,
        },
    }


def test_remote_eu_job_sets_telecommute_and_equal_salary_value(site):
    blocks = _jsonld_blocks(site["client"].get(f"/jobs/{site['remote_id']}").text)
    jp = next(b for b in blocks if b["@type"] == "JobPosting")
    assert jp["directApply"] is False
    assert jp["jobLocationType"] == "TELECOMMUTE"
    reqs = jp["applicantLocationRequirements"]
    assert isinstance(reqs, list)
    assert len(reqs) == 27
    assert all(r.get("@type") == "Country" and bool(r.get("name")) for r in reqs)
    names = {r["name"] for r in reqs}
    assert "Germany" in names and "France" in names
    assert all(r.get("@type") not in ("AdministrativeArea", "State") for r in reqs)
    assert jp["baseSalary"]["value"] == {
        "@type": "QuantitativeValue",
        "unitText": "YEAR",
        "value": 100000,
    }


def test_closed_and_duplicate_city_job_urls_omit_job_posting(site):
    closed_blocks = _jsonld_blocks(site["client"].get(f"/jobs/{site['closed_id']}").text)
    assert not any(b["@type"] == "JobPosting" for b in closed_blocks)

    dup_blocks = _jsonld_blocks(site["client"].get(f"/berlin/jobs/{site['berlin_id']}").text)
    assert not any(b["@type"] == "JobPosting" for b in dup_blocks)
    assert any(b["@type"] == "BreadcrumbList" for b in dup_blocks)


def test_jsonld_escapes_script_closing_tag_and_html_comment(site):
    html_text = site["client"].get(f"/jobs/{site['xss_id']}").text
    assert "</script><script>alert(1)</script>" not in html_text
    assert "<!-- comment -->" not in html_text
    blocks = _jsonld_blocks(html_text)
    jp = next(b for b in blocks if b["@type"] == "JobPosting")
    assert "</script>" in jp["description"]


def test_placeless_job_omits_job_posting_jsonld():
    job = {
        "id": 999,
        "status": "open",
        "title": "AI Engineer",
        "company": "Acme AI",
        "description_text": "Build production ML systems.",
        "first_seen": NOW,
        "sources": [],
        "places": [],
        "city": None,
    }
    assert seo_schema.job_posting_jsonld(job) is None


def test_job_posting_jsonld_satisfies_google_validator_rules(site):
    allowed_units = {"HOUR", "DAY", "WEEK", "MONTH", "YEAR"}
    for job_id in (site["berlin_id"], site["remote_id"]):
        blocks = _jsonld_blocks(site["client"].get(f"/jobs/{job_id}").text)
        jp = next(b for b in blocks if b["@type"] == "JobPosting")

        assert jp["title"]
        assert jp["description"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", jp["datePosted"])
        assert jp["hiringOrganization"]["name"]

        has_location = "jobLocation" in jp
        is_remote = jp.get("jobLocationType") == "TELECOMMUTE"
        assert has_location or is_remote

        if has_location:
            locs = jp["jobLocation"] if isinstance(jp["jobLocation"], list) else [jp["jobLocation"]]
            for loc in locs:
                addr = loc["address"]
                assert addr["addressLocality"]
                assert addr["addressRegion"]
                assert addr["addressCountry"]

        if is_remote:
            reqs = jp["applicantLocationRequirements"]
            reqs_list = reqs if isinstance(reqs, list) else [reqs]
            assert reqs_list
            assert all(r["@type"] == "Country" and r["name"] for r in reqs_list)

        if "baseSalary" in jp:
            assert jp["baseSalary"]["value"]["unitText"] in allowed_units
