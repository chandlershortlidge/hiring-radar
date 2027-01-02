"""Tests for SEO foundations (HIR-1356): /robots.txt, /sitemap.xml, 404s, and HTML metadata."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, scope, seo
from app.api import create_app
from app.extract import Degree, Extraction, German, Mention, Production, Seniority
from app.ingest import ingest_one
from app.pipeline import store_extraction
from app.sources import Posting
from tests.test_api import TAX

ROOT = Path(__file__).resolve().parent.parent
WEB_INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
FORMAT_JS = (ROOT / "web" / "src" / "format.js").read_text(encoding="utf-8")
NOW = "2026-12-29T10:00:00Z"
OLD = "2026-10-01T10:00:00Z"
BODY = (
    " We build production LLM retrieval and evaluation systems in Python, SQL, and Docker."
    " Join our engineering team working on applied AI systems and model deployment."
) * 6


def _add_job(
    conn,
    *,
    company: str = "Acme AI",
    title: str = "AI Engineer",
    location: str = "Berlin, Germany",
    source: str = "greenhouse",
    sid: str | None = None,
    when: str = NOW,
    body: str = BODY,
    trust_title: bool = True,
    family_override: str | None = None,
    summary: str | None = None,
) -> int:
    p = Posting(
        source,
        sid or f"{company}-{title}-{location}-{when}",
        f"https://boards.greenhouse.io/acme/jobs/{abs(hash((company, title, location, when))) % 99999}",
        company,
        title,
        location,
        f"{title} at {company}.{body}",
    )
    jid = ingest_one(conn, p, when, require_city=False, trust_title=trust_title).job_id
    if family_override is not None:
        conn.execute("UPDATE job SET family = ? WHERE id = ?", (family_override, jid))
        conn.commit()
    ex = Extraction(
        seniority=Seniority("senior", "stated", title),
        german=German(None, None, None),
        degree=Degree(None, None, False, None),
        production=Production("required", "stated", "production"),
        mentions=[Mention("python", "required", "Python"), Mention("rag", "required", "retrieval")],
        extractor_version="x1",
        taxonomy_version=3,
    )
    text = conn.execute("SELECT description_text FROM job WHERE id=?", (jid,)).fetchone()[0]
    store_extraction(conn, jid, ex, "model", text)
    if summary:
        conn.execute(
            "INSERT OR REPLACE INTO job_facts (job_id, facts_version, model, read_at, summary, duties)"
            " VALUES (?, 'f1', 'test-model', ?, ?, '[]')",
            (jid, when, summary),
        )
        conn.commit()
    return jid


@pytest.fixture
def site(tmp_path, monkeypatch):
    db_path = tmp_path / "seo.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    open_id = _add_job(
        conn,
        company="Acme AI",
        title="Senior AI Engineer",
        location="Berlin, Germany",
        summary="Build retrieval pipelines and agent evaluation tooling for enterprise customers.",
    )
    sf_id = _add_job(
        conn,
        company="Beta Labs",
        title="ML Engineer",
        location="San Francisco, CA",
    )
    closed_id = _add_job(
        conn,
        company="Old Corp",
        title="Data Scientist",
        location="Munich, Germany",
        when=OLD,
    )
    xss_id = _add_job(
        conn,
        company='Bad "<Corp>" & Co',
        title="AI <script>alert(1)</script> Engineer",
        location="Berlin, Germany",
        sid="xss-job",
    )
    incubating_id = _add_job(
        conn,
        company="Stealth Co",
        title="Software Engineer",
        location="Berlin, Germany",
        sid="inc-swe",
        family_override="software-engineer",
    )
    conn.close()

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(WEB_INDEX, encoding="utf-8")
    monkeypatch.setattr("app.api.WEB_DIST", dist)
    monkeypatch.setattr("app.api.now_iso", lambda: NOW)

    app = create_app(db_path, TAX)
    with TestClient(app) as client:
        yield {
            "client": client,
            "open_id": open_id,
            "sf_id": sf_id,
            "closed_id": closed_id,
            "xss_id": xss_id,
            "incubating_id": incubating_id,
            "dist": dist,
            "db_path": db_path,
        }


def test_place_slugs_and_family_labels_match_frontend_format_js():
    places_block = re.search(r"const PLACES\s*=\s*\[(.*?)\];", FORMAT_JS, re.S).group(1)
    js_places = dict(re.findall(r'name:\s*"([^"]+)",\s*slug:\s*"([^"]+)"', places_block))
    for name, slug in js_places.items():
        assert seo.place_slug(name) == slug, (name, slug)
    for name in scope.live_places():
        assert name in js_places
        assert seo.place_slug(name) == js_places[name]

    fam_block = re.search(r"const FAMILY_LABELS\s*=\s*\{(.*?)\};", FORMAT_JS, re.S).group(1)
    js_labels = dict(
        (k1 or k2, v)
        for k1, k2, v in re.findall(r'(?:"([^"]+)"|([a-z]+))\s*:\s*"([^"]+)"', fam_block)
    )
    assert seo.FAMILY_LABELS == js_labels


def test_robots_txt_allows_public_and_points_to_sitemap(site):
    client = site["client"]
    for method in ("GET", "HEAD"):
        r = client.request(method, "/robots.txt")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/plain")
    body = client.get("/robots.txt").text
    assert "User-agent: *" in body
    assert "Allow: /" in body
    assert "Allow: /api/auth/state" in body
    assert "Disallow: /api/\n" not in body
    assert "Disallow: /account" in body
    assert "Disallow: /api/auth/" in body
    assert "Disallow: /api/me" in body
    assert "Sitemap: https://hiringradar.app/sitemap.xml" in body
    assert "admin" not in body.lower()


def test_api_responses_send_x_robots_tag_noindex_while_html_does_not(site):
    client = site["client"]
    for api_path in ("/api/stats", "/api/taxonomy", f"/api/jobs/{site['open_id']}", "/api/missing"):
        r = client.get(api_path)
        assert r.headers.get("x-robots-tag") == "noindex, nofollow", api_path

    for page_path in ("/", "/berlin", f"/jobs/{site['open_id']}", "/about-the-data"):
        r = client.get(page_path)
        assert r.status_code == 200
        assert "x-robots-tag" not in {k.lower() for k in r.headers}, page_path


def test_robots_txt_serves_static_file_when_present(site):
    (site["dist"] / "robots.txt").write_text("custom robots", encoding="utf-8")
    r = site["client"].get("/robots.txt")
    assert r.status_code == 200
    assert r.text == "custom robots"


def test_sitemap_xml_lists_live_markets_and_open_jobs_only(site):
    client = site["client"]
    r_head = client.head("/sitemap.xml")
    assert r_head.status_code == 200
    assert r_head.headers["content-type"].startswith("application/xml")

    r = client.get("/sitemap.xml")
    assert r.status_code == 200
    root = ET.fromstring(r.content)
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = {el.text for el in root.findall("s:url/s:loc", ns)}

    for expected in (
        "https://hiringradar.app/",
        "https://hiringradar.app/about-the-data",
        "https://hiringradar.app/connect",
        "https://hiringradar.app/impressum",
        "https://hiringradar.app/datenschutz",
        "https://hiringradar.app/berlin",
        "https://hiringradar.app/berlin/market",
        "https://hiringradar.app/berlin/ai-engineer",
        "https://hiringradar.app/berlin/ai-engineer/market",
        "https://hiringradar.app/all-germany",
        "https://hiringradar.app/all-germany/ai-engineer/market",
        "https://hiringradar.app/compare/berlin+san-francisco",
        f"https://hiringradar.app/jobs/{site['open_id']}",
        f"https://hiringradar.app/jobs/{site['sf_id']}",
    ):
        assert expected in locs, expected

    assert f"https://hiringradar.app/jobs/{site['closed_id']}" not in locs
    assert f"https://hiringradar.app/jobs/{site['incubating_id']}" not in locs
    assert "https://hiringradar.app/account" not in locs
    assert not any("software-engineer" in loc for loc in locs)
    assert not any("admin" in loc for loc in locs)


def test_per_route_metadata_and_canonicals(site):
    client = site["client"]
    cases = [
        ("/", "Hiring Radar — AI, ML & Data Job Market Skills", "https://hiringradar.app/"),
        ("/berlin", "Berlin AI & Data Jobs · Hiring Radar", "https://hiringradar.app/berlin"),
        (
            "/berlin/ai-engineer",
            "AI Engineer Jobs in Berlin · Hiring Radar",
            "https://hiringradar.app/berlin/ai-engineer",
        ),
        (
            "/berlin/market",
            "Skill demand · Berlin · Hiring Radar",
            "https://hiringradar.app/berlin/market",
        ),
        (
            "/berlin/ai-engineer/market",
            "AI Engineer Skill Demand in Berlin · Hiring Radar",
            "https://hiringradar.app/berlin/ai-engineer/market",
        ),
        (
            "/all-germany",
            "All of Germany AI & Data Jobs · Hiring Radar",
            "https://hiringradar.app/all-germany",
        ),
        (
            "/compare/san-francisco+berlin",
            "San Francisco vs Berlin AI & Data Skills · Hiring Radar",
            "https://hiringradar.app/compare/berlin+san-francisco",
        ),
        (
            "/about-the-data",
            "About the data · Hiring Radar",
            "https://hiringradar.app/about-the-data",
        ),
        ("/connect", "Connect MCP · Hiring Radar", "https://hiringradar.app/connect"),
        (
            f"/jobs/{site['open_id']}",
            "Acme AI · Senior AI Engineer · Hiring Radar",
            f"https://hiringradar.app/jobs/{site['open_id']}",
        ),
        (
            f"/berlin/jobs/{site['open_id']}",
            "Acme AI · Senior AI Engineer · Hiring Radar",
            f"https://hiringradar.app/jobs/{site['open_id']}",
        ),
    ]
    import html as _html

    for path, title, canonical in cases:
        r = client.get(path)
        assert r.status_code == 200, path
        assert f"<title>{_html.escape(title, quote=False)}</title>" in r.text, (path, title)
        assert f'<link rel="canonical" href="{canonical}" />' in r.text, (path, canonical)
        assert '<meta name="description" content="' in r.text, path
        assert '<meta property="og:title"' in r.text, path
        assert '<meta name="twitter:card" content="summary" />' in r.text, path
        assert '<meta name="robots"' not in r.text, path

    assert "3 open roles across 4 companies" in client.get("/").text
    assert "2 open AI, ML, and data jobs in Berlin" in client.get("/berlin").text
    assert "2 open AI Engineer postings in Berlin" in client.get("/berlin/ai-engineer/market").text


def test_account_and_closed_jobs_carry_noindex(site):
    client = site["client"]
    acc = client.get("/account")
    assert acc.status_code == 200
    assert '<meta name="robots" content="noindex, nofollow" />' in acc.text

    closed = client.get(f"/jobs/{site['closed_id']}")
    assert closed.status_code == 200
    assert '<meta name="robots" content="noindex, follow" />' in closed.text
    assert (
        f'<link rel="canonical" href="https://hiringradar.app/jobs/{site["closed_id"]}" />'
        in closed.text
    )


@pytest.mark.parametrize(
    "path",
    [
        "/no/such/page/here",
        "/atlantis",
        "/berlin/software-engineer",
        "/berlin/not-a-family",
        "/jobs/999999",
        "/jobs/99999999999999999999999",
        "/compare/berlin",
    ],
)
def test_unknown_and_missing_routes_return_404_noindex_html(site, path):
    r = site["client"].get(path)
    assert r.status_code == 404, path
    assert r.headers["content-type"].startswith("text/html")
    assert '<meta name="robots" content="noindex, follow" />' in r.text
    assert '<div id="root">' in r.text
    assert "ssr-snapshot" in r.text


def test_incubating_job_returns_404(site):
    r = site["client"].get(f"/jobs/{site['incubating_id']}")
    assert r.status_code == 404
    assert '<meta name="robots" content="noindex, follow" />' in r.text


def test_html_metadata_escapes_special_characters(site):
    r = site["client"].get(f"/jobs/{site['xss_id']}")
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in r.text
    assert "&quot;&lt;Corp&gt;&quot; &amp; Co" in r.text


def test_minimal_stub_index_passes_through_unchanged():
    meta = seo.PageMeta(title="T", description="D", canonical="https://hiringradar.app/")
    assert seo.inject_html("<html>home</html>", meta) == "<html>home</html>"


def test_incubating_place_is_rejected_and_excluded_from_sitemap(site, monkeypatch):
    monkeypatch.setitem(scope.PLACE_STATE, "Chicago", scope.INCUBATING)
    assert seo.parse_route("/chicago").kind == "not_found"
    xml_text = site["client"].get("/sitemap.xml").text
    assert "/chicago" not in xml_text
