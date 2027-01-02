"""Search-engine metadata, /robots.txt, dynamic /sitemap.xml, and route parsing (HIR-1356).

Does:
- parse public site URLs using the same rules as `web/src/routes.js`, reading live
  places and tracks from `app/scope.py` at call time so incubating data stays hidden;
- detect unsafe traversal/malformed probe paths (`is_unsafe_path`) so HIR-931/HIR-971/
  HIR-983 security tests keep their existing 200 SPA fallback;
- build `/robots.txt` and dynamic `/sitemap.xml` over public, open jobs and live markets;
- build per-route `<title>`, `<meta name="description">`, `<link rel="canonical">`,
  Open Graph, Twitter Card, and `noindex` tags and inject them into `web/dist/index.html`.

Does NOT: modify `web/index.html` on disk, emit external script/link origins, or render
body snapshots (handled separately in HIR-1357) or JSON-LD (HIR-1358).
"""

from __future__ import annotations

import html
import re
import sqlite3
from dataclasses import dataclass
from itertools import combinations
from typing import Any
from urllib.parse import unquote

from app import discovery, queries as q, scope
from app.taxonomy import Taxonomy

SITE = discovery.SITE
SITE_NAME = "Hiring Radar"
ALL_GERMANY_SLUG = "all-germany"
ALL_GERMANY_NAME = "All of Germany"
GERMAN_PLACES = ("Berlin", "Hamburg", "Frankfurt", "Munich")
MAX_JOB_ID = (1 << 63) - 1
MAX_SITEMAP_URLS = 50_000
MAX_SITEMAP_JOBS = 40_000
MAX_COMPARE_SITEMAP_CITIES = 6
META_DESC_MAX = 160

# Display labels matching web/src/format.js FAMILY_LABELS (verified in tests/test_seo.py).
FAMILY_LABELS: dict[str, str] = {
    "ai-engineer": "AI Engineer",
    "ml-engineer": "ML Engineer",
    "forward-deployed-engineer": "Forward Deployed Engineer",
    "data-scientist": "Data Scientist",
    "data-engineer": "Data Engineer",
    "ml-platform": "ML Platform",
    "research": "Research",
}


def place_slug(name: str) -> str:
    """URL slug matching `web/src/format.js` PLACES (e.g. 'Remote (EU)' -> 'remote-eu')."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def family_label(family: str) -> str:
    return FAMILY_LABELS.get(family, family.replace("-", " ").title())


def live_place_map() -> dict[str, str]:
    """Slug -> place name for every live place (plus All of Germany when any German city is live)."""
    live = scope.live_places()
    mapping = {place_slug(name): name for name in live}
    if any(city in live for city in GERMAN_PLACES):
        mapping[ALL_GERMANY_SLUG] = ALL_GERMANY_NAME
    return mapping


def _canonical_compare_slugs(slugs: tuple[str, ...]) -> str:
    return "+".join(sorted(slugs))


def is_unsafe_path(raw_path: str, decoded_path: str) -> bool:
    """True for traversal, null-byte, double-slash, or overlong path probes (HIR-931/971/983)."""
    if "\x00" in decoded_path or "\x00" in raw_path or "%00" in raw_path.lower():
        return True
    if decoded_path.startswith("//") or raw_path.startswith("//"):
        return True
    if "%2f" in raw_path.lower():
        return True
    for candidate in (decoded_path, unquote(raw_path)):
        parts = candidate.split("/")
        if any(part == ".." for part in parts):
            return True
        if any(len(part) > 255 for part in parts):
            return True
    return False


@dataclass(frozen=True)
class ParsedRoute:
    kind: str
    path: str = "/"
    place_slug: str | None = None
    place_name: str | None = None
    family: str | None = None
    cities: tuple[str, ...] = ()
    city_slugs: tuple[str, ...] = ()
    job_id: int | None = None


def _parse_job_id(raw: str) -> int | None:
    if not (raw.isascii() and raw.isdigit()):
        return None
    jid = int(raw)
    return jid if 1 <= jid <= MAX_JOB_ID else None


def parse_route(path: str) -> ParsedRoute:
    """Parse a public dashboard URL path into a ParsedRoute (`kind='not_found'` if unknown)."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return ParsedRoute(kind="home", path="/")
    if parts == ["connect"]:
        return ParsedRoute(kind="connect", path="/connect")
    if parts == ["account"]:
        return ParsedRoute(kind="account", path="/account")
    if parts == ["about-the-data"]:
        return ParsedRoute(kind="about", path="/about-the-data")

    if len(parts) == 2 and parts[0] == "jobs":
        jid = _parse_job_id(parts[1])
        if jid is not None:
            return ParsedRoute(kind="job", path=f"/jobs/{jid}", job_id=jid)
        return ParsedRoute(kind="not_found", path=path)

    place_map = live_place_map()
    if len(parts) == 2 and parts[0] == "compare":
        raw_slugs = [s for s in parts[1].split("+") if s]
        seen: list[str] = []
        for s in raw_slugs:
            if s == ALL_GERMANY_SLUG or s not in place_map:
                return ParsedRoute(kind="not_found", path=path)
            if s not in seen:
                seen.append(s)
        if not (2 <= len(seen) <= 3):
            return ParsedRoute(kind="not_found", path=path)
        city_slugs = tuple(seen)
        cities = tuple(place_map[s] for s in city_slugs)
        return ParsedRoute(
            kind="compare",
            path=f"/compare/{'+'.join(city_slugs)}",
            cities=cities,
            city_slugs=city_slugs,
        )

    pslug = parts[0]
    if pslug not in place_map:
        return ParsedRoute(kind="not_found", path=path)

    pname = place_map[pslug]
    live_tracks = scope.live_tracks()
    rest = parts[1:]

    if not rest:
        return ParsedRoute(kind="city", path=f"/{pslug}", place_slug=pslug, place_name=pname)
    if rest == ["market"]:
        return ParsedRoute(
            kind="market", path=f"/{pslug}/market", place_slug=pslug, place_name=pname
        )
    if len(rest) == 1 and rest[0] in live_tracks:
        fam = rest[0]
        return ParsedRoute(
            kind="city",
            path=f"/{pslug}/{fam}",
            place_slug=pslug,
            place_name=pname,
            family=fam,
        )
    if len(rest) == 2 and rest[0] in live_tracks and rest[1] == "market":
        fam = rest[0]
        return ParsedRoute(
            kind="market",
            path=f"/{pslug}/{fam}/market",
            place_slug=pslug,
            place_name=pname,
            family=fam,
        )
    if len(rest) == 2 and rest[0] == "jobs":
        jid = _parse_job_id(rest[1])
        if jid is not None:
            return ParsedRoute(
                kind="city_job",
                path=f"/{pslug}/jobs/{jid}",
                place_slug=pslug,
                place_name=pname,
                job_id=jid,
            )
    if len(rest) == 3 and rest[0] in live_tracks and rest[1] == "jobs":
        fam = rest[0]
        jid = _parse_job_id(rest[2])
        if jid is not None:
            return ParsedRoute(
                kind="city_job",
                path=f"/{pslug}/{fam}/jobs/{jid}",
                place_slug=pslug,
                place_name=pname,
                family=fam,
                job_id=jid,
            )
    return ParsedRoute(kind="not_found", path=path)


def robots_txt() -> str:
    """Plain-text crawler policy allowing public pages and SPA read APIs (HIR-1371).

    Public `/api/*` reads must stay crawlable so Googlebot's Web Rendering Service can
    execute the React app without hitting blocked-fetch errors (`X-Robots-Tag: noindex`
    on `/api/*` responses keeps raw JSON endpoints out of search results).
    """
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Allow: /api/auth/state\n"
        "Disallow: /account\n"
        "Disallow: /api/auth/\n"
        "Disallow: /api/me\n"
        "\n"
        f"Sitemap: {SITE}/sitemap.xml\n"
    )


def _iso_day(value: str | None) -> str | None:
    if value and len(value) >= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value[:10]):
        return value[:10]
    return None


def _sitemap_entry(loc: str, lastmod: str | None = None) -> str:
    esc_loc = html.escape(loc, quote=False)
    if lastmod:
        return f"  <url><loc>{esc_loc}</loc><lastmod>{lastmod}</lastmod></url>"
    return f"  <url><loc>{esc_loc}</loc></url>"


def sitemap_xml(conn: sqlite3.Connection, now: str) -> bytes:
    """Build dynamic XML sitemap of canonical public pages, active markets, and open jobs."""
    st = q.stats(conn, now, skills_tracked=0)
    updated_day = _iso_day(st.get("last_updated"))
    by_city: dict[str, int] = st.get("open_by_city") or {}
    by_family_city: dict[str, dict[str, int]] = st.get("open_by_family_city") or {}

    live_places = scope.live_places()
    live_tracks = scope.live_tracks()
    german_live = [c for c in GERMAN_PLACES if c in live_places]

    entries: list[str] = []
    seen: set[str] = set()

    def add(path: str, lastmod: str | None = updated_day) -> None:
        if len(entries) >= MAX_SITEMAP_URLS:
            return
        url = SITE + path
        if url in seen:
            return
        seen.add(url)
        entries.append(_sitemap_entry(url, lastmod))

    for static_path in ("/", "/about-the-data", "/connect", "/impressum", "/datenschutz"):
        add(static_path)

    for place in live_places:
        slug = place_slug(place)
        add(f"/{slug}")
        add(f"/{slug}/market")
        for fam in live_tracks:
            if (by_family_city.get(fam) or {}).get(place, 0) > 0:
                add(f"/{slug}/{fam}")
                add(f"/{slug}/{fam}/market")

    if german_live:
        add(f"/{ALL_GERMANY_SLUG}")
        add(f"/{ALL_GERMANY_SLUG}/market")
        for fam in live_tracks:
            fam_cities = by_family_city.get(fam) or {}
            if sum(fam_cities.get(city, 0) for city in german_live) > 0:
                add(f"/{ALL_GERMANY_SLUG}/{fam}")
                add(f"/{ALL_GERMANY_SLUG}/{fam}/market")

    top_cities = sorted(
        (p for p in live_places if by_city.get(p, 0) > 0),
        key=lambda p: (-by_city.get(p, 0), p),
    )[:MAX_COMPARE_SITEMAP_CITIES]
    for a, b in combinations(top_cities, 2):
        pair = _canonical_compare_slugs((place_slug(a), place_slug(b)))
        add(f"/compare/{pair}")

    public_rule, public_params = q.public_clause()
    open_rule, open_params = q.open_clause(now)
    remaining = max(0, min(MAX_SITEMAP_JOBS, MAX_SITEMAP_URLS - len(entries)))
    if remaining:
        rows = conn.execute(
            f"SELECT j.id, j.last_seen FROM job j WHERE {public_rule} AND ({open_rule})"
            " ORDER BY j.first_seen DESC, j.id DESC LIMIT ?",
            public_params + open_params + [remaining],
        ).fetchall()
        for row in rows:
            add(f"/jobs/{row['id']}", _iso_day(row["last_seen"]))

    body = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
            *entries,
            "</urlset>",
            "",
        ]
    )
    return body.encode("utf-8")


@dataclass(frozen=True)
class PageMeta:
    title: str
    description: str
    canonical: str
    status_code: int = 200
    noindex: bool = False
    nofollow: bool = False
    og_type: str = "website"


def _clip(text: str, limit: int = META_DESC_MAX) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1].rsplit(" ", 1)[0]
    return (cut if len(cut) >= limit // 2 else clean[: limit - 1]).rstrip(".,;:") + "…"


def _place_open_count(stats_data: dict[str, Any], place_name: str, family: str | None) -> int:
    by_city = stats_data.get("open_by_city") or {}
    by_family_city = stats_data.get("open_by_family_city") or {}
    if place_name == ALL_GERMANY_NAME:
        german_live = [c for c in GERMAN_PLACES if c in scope.live_places()]
        if family:
            fam_map = by_family_city.get(family) or {}
            return sum(fam_map.get(c, 0) for c in german_live)
        return sum(by_city.get(c, 0) for c in german_live)
    if family:
        return (by_family_city.get(family) or {}).get(place_name, 0)
    return by_city.get(place_name, 0)


def _job_description(job: dict[str, Any], tax: Taxonomy) -> str:
    summary = ((job.get("facts") or {}).get("summary") or "").strip()
    if summary:
        return _clip(summary)
    places = ", ".join(job.get("places") or ([job["city"]] if job.get("city") else []))
    req_skills = []
    for s in job.get("skills") or []:
        if s.get("requirement") == "required":
            t = tax.skills.get(s.get("skill_id", ""))
            req_skills.append(t.display if t else s.get("display") or s.get("skill_id", ""))
    parts = [f"{job.get('title', 'Role')} at {job.get('company', 'Employer')}"]
    if places:
        parts.append(f"in {places}")
    line = " ".join(parts) + "."
    if req_skills:
        line += f" Required skills: {', '.join(req_skills[:5])}."
    return _clip(line)


def page_meta(
    conn: sqlite3.Connection,
    route: ParsedRoute,
    now: str,
    tax: Taxonomy,
    *,
    job: dict[str, Any] | None = None,
    job_loaded: bool = False,
    stats_data: dict[str, Any] | None = None,
) -> PageMeta:
    """Compute title, description, canonical URL, status code, and robots directive for a route."""
    if route.kind == "home":
        st = (
            stats_data
            if stats_data is not None
            else q.stats(conn, now, skills_tracked=len(tax.skills))
        )
        opened = st.get("open") or 0
        companies = st.get("companies") or 0
        desc = (
            f"Daily-refreshed AI, ML, FDE, and data job market analytics across Europe and the US"
            f" — {opened} open roles across {companies} companies, with extracted required and optional skills."
            if opened
            else "Daily-refreshed AI, ML, FDE, and data job postings and skill demand across Europe and the US."
        )
        return PageMeta(
            title=f"{SITE_NAME} — AI, ML & Data Job Market Skills",
            description=_clip(desc),
            canonical=f"{SITE}/",
        )

    if route.kind == "about":
        return PageMeta(
            title=f"About the data · {SITE_NAME}",
            description=(
                "How Hiring Radar collects AI and data postings from company boards and feeds, "
                "extracts required and nice-to-have skills against a fixed taxonomy, and computes match scores."
            ),
            canonical=f"{SITE}/about-the-data",
        )

    if route.kind == "connect":
        return PageMeta(
            title=f"Connect MCP · {SITE_NAME}",
            description=(
                "Connect ChatGPT, Claude, Gemini, Grok, or any MCP client to Hiring Radar's "
                "read-only AI and ML job-market data server."
            ),
            canonical=f"{SITE}/connect",
        )

    if route.kind == "account":
        return PageMeta(
            title=f"Account · {SITE_NAME}",
            description="Manage your Hiring Radar account, saved jobs, and browser profile.",
            canonical=f"{SITE}/account",
            noindex=True,
            nofollow=True,
        )

    if route.kind == "compare":
        names = " vs ".join(route.cities)
        canon_pair = _canonical_compare_slugs(route.city_slugs)
        return PageMeta(
            title=f"{names} AI & Data Skills · {SITE_NAME}",
            description=_clip(
                f"Compare required and nice-to-have AI, ML, and data engineering skills across "
                f"{names} from daily-refreshed job postings."
            ),
            canonical=f"{SITE}/compare/{canon_pair}",
        )

    if route.kind in ("city", "market") and route.place_name and route.place_slug:
        st = (
            stats_data
            if stats_data is not None
            else q.stats(conn, now, skills_tracked=len(tax.skills))
        )
        count = _place_open_count(st, route.place_name, route.family)
        count_prefix = f"{count} open " if count else ""
        posting_word = "posting" if count == 1 else "postings"
        job_word = "job" if count == 1 else "jobs"
        if route.kind == "market":
            if route.family:
                fam = family_label(route.family)
                title = f"{fam} Skill Demand in {route.place_name} · {SITE_NAME}"
                desc = (
                    f"Required and nice-to-have skills from {count_prefix}{fam} {posting_word} in "
                    f"{route.place_name}, refreshed daily."
                )
            else:
                title = f"Skill demand · {route.place_name} · {SITE_NAME}"
                desc = (
                    f"Most requested AI, ML, and data skills from {count_prefix}{posting_word} in "
                    f"{route.place_name}, refreshed daily."
                )
        else:
            if route.family:
                fam = family_label(route.family)
                title = f"{fam} Jobs in {route.place_name} · {SITE_NAME}"
                desc = (
                    f"Browse {count_prefix}{fam} {job_word} in {route.place_name}, refreshed daily "
                    "with extracted required and nice-to-have skills."
                )
            else:
                title = f"{route.place_name} AI & Data Jobs · {SITE_NAME}"
                desc = (
                    f"Browse {count_prefix}AI, ML, and data {job_word} in {route.place_name}, "
                    "refreshed daily with extracted required and nice-to-have skills."
                )
        return PageMeta(
            title=title,
            description=_clip(desc),
            canonical=f"{SITE}{route.path}",
        )

    if route.kind in ("job", "city_job") and route.job_id is not None:
        detail = job if job_loaded else q.job_detail(conn, route.job_id, now)
        if detail is None:
            return PageMeta(
                title=f"Job not found · {SITE_NAME}",
                description="This job posting could not be found on Hiring Radar.",
                canonical=f"{SITE}/",
                status_code=404,
                noindex=True,
            )
        is_closed = detail.get("status") != "open"
        return PageMeta(
            title=f"{detail.get('company', '')} · {detail.get('title', '')} · {SITE_NAME}",
            description=_job_description(detail, tax),
            canonical=f"{SITE}/jobs/{route.job_id}",
            status_code=200,
            noindex=is_closed,
            og_type="article",
        )

    return PageMeta(
        title=f"Page not found · {SITE_NAME}",
        description="The requested page could not be found on Hiring Radar.",
        canonical=f"{SITE}/",
        status_code=404,
        noindex=True,
    )


def _meta_tags(meta: PageMeta) -> str:
    esc_title = html.escape(meta.title, quote=True)
    esc_desc = html.escape(meta.description, quote=True)
    esc_canon = html.escape(meta.canonical, quote=True)
    esc_site = html.escape(SITE_NAME, quote=True)
    esc_type = html.escape(meta.og_type, quote=True)
    tags = [
        f'    <meta name="description" content="{esc_desc}" />',
        f'    <link rel="canonical" href="{esc_canon}" />',
    ]
    if meta.noindex:
        robots_val = "noindex, nofollow" if meta.nofollow else "noindex, follow"
        tags.append(f'    <meta name="robots" content="{robots_val}" />')
    tags.extend(
        [
            f'    <meta property="og:site_name" content="{esc_site}" />',
            f'    <meta property="og:type" content="{esc_type}" />',
            f'    <meta property="og:title" content="{esc_title}" />',
            f'    <meta property="og:description" content="{esc_desc}" />',
            f'    <meta property="og:url" content="{esc_canon}" />',
            '    <meta name="twitter:card" content="summary" />',
            f'    <meta name="twitter:title" content="{esc_title}" />',
            f'    <meta name="twitter:description" content="{esc_desc}" />',
        ]
    )
    return "\n".join(tags)


_TITLE_RE = re.compile(r"<title>.*?</title>", re.DOTALL | re.IGNORECASE)


def inject_html(
    template: str,
    meta: PageMeta,
    *,
    head_extra: str = "",
    body_html: str | None = None,
) -> str:
    """Inject metadata (and optional head JSON-LD / `#root` HTML) into the built `index.html`.

    Leaves minimal stub templates lacking `</head>` untouched so existing API unit tests
    using `"<html>home</html>"` continue to pass unchanged.
    """
    if "</head>" not in template:
        return template
    esc_title = html.escape(meta.title, quote=False)
    out = _TITLE_RE.sub(lambda _: f"<title>{esc_title}</title>", template, count=1)
    insertion = _meta_tags(meta)
    if head_extra:
        insertion = f"{insertion}\n{head_extra}"
    out = out.replace("</head>", f"{insertion}\n  </head>", 1)
    if body_html and '<div id="root"></div>' in out:
        out = out.replace('<div id="root"></div>', f'<div id="root">{body_html}</div>', 1)
    return out
