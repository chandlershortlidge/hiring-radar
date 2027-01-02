"""Server-rendered semantic HTML snapshots inside `#root` for non-JS crawlers (HIR-1357).

Does:
- render compact, XSS-escaped semantic HTML wrapped in `<article class="ssr-snapshot">`
  for public routes (`/`, `/{place}`, `/{place}/{family}`, `/{place}[/{family}]/market`,
  `/compare/{a}+{b}`, `/jobs/{id}`, `/about-the-data`, `/connect`, `/account`, 404s);
- expose real job listings, skill-demand tables, city comparisons, and methodology text
  to crawlers that do not execute JavaScript (`OAI-SearchBot`, `Claude-SearchBot`,
  `PerplexityBot`, `ChatGPT-User`);
- exclude incubating places and tracks via `app/queries.py` and `app/scope.py`.

Does NOT: emit React interactive IDs or classes (`#job-title`, `#about-title`,
`#connect-title`, `.hero`, `.qbar`, `.jobs`, `.chart`, `.tabs`, `.empty`, `.posting`),
so Playwright specs and React's `createRoot` mount never collide with the snapshot.
"""

from __future__ import annotations

import html
import sqlite3
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from app import queries as q, scope, seo
from app.taxonomy import Taxonomy

TOP_MARKET_SKILLS = 25
TOP_COMPARE_SKILLS = 20
TOP_LIST_JOBS = 20
MAX_JOB_TEXT_CHARS = 8_000


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _skill_name(tax: Taxonomy, skill_id: str, fallback: str | None = None) -> str:
    entry = tax.skills.get(skill_id)
    if entry is not None:
        return entry.display
    return fallback or skill_id


def _cities_for_place(place_slug: str, place_name: str) -> tuple[str, ...]:
    if place_slug == seo.ALL_GERMANY_SLUG:
        return tuple(c for c in seo.GERMAN_PLACES if c in scope.live_places())
    return (place_name,)


def _iso_day(value: str | None) -> str:
    if value and len(value) >= 10:
        return value[:10]
    return ""


def _format_salary(sal: dict[str, Any] | None) -> str | None:
    if not sal or not sal.get("currency") or not sal.get("period"):
        return None
    cur = sal["currency"]
    period = sal["period"]
    lo, hi = sal.get("min"), sal.get("max")
    if lo is not None and hi is not None:
        if lo == hi:
            return f"{cur} {lo:,} / {period}"
        return f"{cur} {lo:,}–{hi:,} / {period}"
    if hi is not None:
        return f"Up to {cur} {hi:,} / {period}"
    if lo is not None:
        return f"From {cur} {lo:,} / {period}"
    return None


def _safe_http_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return None


def _wrap(inner: str) -> str:
    return f'<article class="ssr-snapshot">{inner}</article>'


def render_home(conn: sqlite3.Connection, now: str, tax: Taxonomy) -> str:
    st = q.stats(conn, now, skills_tracked=len(tax.skills))
    opened = st.get("open") or 0
    companies = st.get("companies") or 0
    by_city: dict[str, int] = st.get("open_by_city") or {}
    updated = _iso_day(st.get("last_updated"))

    parts = [
        "<h1>Find the right job based on your skills.</h1>",
        "<p>Job feed refreshed daily, with AI, ML, FDE, and data roles across Europe and the US.</p>",
    ]
    if opened:
        updated_note = f" Updated {_esc(updated)}." if updated else ""
        parts.append(
            f"<p>{opened} open roles across {companies} companies, tracking {len(tax.skills)} skills.{updated_note}</p>"
        )

    live_places = scope.live_places()
    if live_places:
        items = []
        for place in live_places:
            slug = seo.place_slug(place)
            n = by_city.get(place, 0)
            count_note = f" ({n} open)" if n else ""
            items.append(
                f'<li><a href="/{_esc(slug)}">{_esc(place)}</a>{count_note}'
                f' · <a href="/{_esc(slug)}/market">Skill demand</a></li>'
            )
        parts.append("<h2>Markets</h2>")
        parts.append(f'<nav aria-label="Markets"><ul>{"".join(items)}</ul></nav>')

    live_tracks = scope.live_tracks()
    if live_tracks and live_places:
        default_slug = seo.place_slug(live_places[0])
        track_items = [
            f'<li><a href="/{_esc(default_slug)}/{_esc(fam)}">{_esc(seo.family_label(fam))}</a></li>'
            for fam in live_tracks
        ]
        parts.append(f"<h2>Role tracks ({_esc(live_places[0])})</h2>")
        parts.append(f'<nav aria-label="Role tracks"><ul>{"".join(track_items)}</ul></nav>')

    parts.append(
        '<nav aria-label="Resources"><p>'
        '<a href="/about-the-data">About the data</a> · '
        '<a href="/connect">Connect MCP</a>'
        "</p></nav>"
    )
    return _wrap("".join(parts))


def render_city_jobs(
    conn: sqlite3.Connection, route: seo.ParsedRoute, now: str, tax: Taxonomy
) -> str:
    place_slug = route.place_slug or ""
    place_name = route.place_name or ""
    cities = _cities_for_place(place_slug, place_name)
    families = (route.family,) if route.family else ()
    filters = q.Filters(cities=cities, families=families, window="open")
    result = q.list_jobs(conn, filters, now, sort="newest", limit=TOP_LIST_JOBS, offset=0)
    total = result.get("total") or 0
    jobs = result.get("jobs") or []

    fam_text = seo.family_label(route.family) if route.family else "AI & Data"
    heading = f"{fam_text} jobs in {place_name}"
    market_href = (
        f"/{place_slug}/{route.family}/market" if route.family else f"/{place_slug}/market"
    )
    job_word = "job" if total == 1 else "jobs"

    parts = [
        f"<h1>{_esc(heading)}</h1>",
        f"<p>{total} currently open {job_word} in {_esc(place_name)}.</p>",
        f'<nav aria-label="Views"><p><a href="{_esc(market_href)}">Skill demand</a> · '
        '<a href="/">All markets</a></p></nav>',
    ]

    track_links = [
        f'<a href="/{_esc(place_slug)}/{_esc(fam)}">{_esc(seo.family_label(fam))}</a>'
        for fam in scope.live_tracks()
    ]
    if track_links:
        parts.append(
            f'<nav aria-label="Role tracks"><p>{" · ".join(track_links)} · '
            f'<a href="/{_esc(place_slug)}">All jobs</a></p></nav>'
        )

    if jobs:
        rows = []
        for j in jobs:
            title = j.get("title") or "Role"
            company = j.get("company") or "Employer"
            places = ", ".join(j.get("places") or ([j["city"]] if j.get("city") else []))
            meta_bits = [company]
            if places:
                meta_bits.append(places)
            if j.get("seniority"):
                meta_bits.append(str(j["seniority"]).title())
            sal = _format_salary(j.get("salary"))
            if sal:
                meta_bits.append(sal)
            req = [_skill_name(tax, sid) for sid in (j.get("required_skills") or [])[:6]]
            skill_line = f"<p>Required skills: {_esc(', '.join(req))}.</p>" if req else ""
            summary = (j.get("summary") or "").strip()
            sum_line = f"<p>{_esc(summary)}</p>" if summary else ""
            rows.append(
                f'<li><a href="/jobs/{j["id"]}">{_esc(title)}</a> — {_esc(" · ".join(meta_bits))}'
                f"{sum_line}{skill_line}</li>"
            )
        parts.append(f"<ul>{''.join(rows)}</ul>")
    else:
        parts.append("<p>No currently open jobs match this market right now.</p>")

    return _wrap("".join(parts))


def _load_skills(
    conn: sqlite3.Connection,
    filters: q.Filters,
    now: str,
    *,
    with_places: bool,
    with_city_totals: bool,
    cached_skills: Callable[[q.Filters], dict[str, Any] | None] | None,
) -> dict[str, Any]:
    if cached_skills is not None:
        hit = cached_skills(filters)
        if hit is not None:
            return hit
    return q.skill_frequency(
        conn, filters, now, with_places=with_places, with_city_totals=with_city_totals
    )


def render_market(
    conn: sqlite3.Connection,
    route: seo.ParsedRoute,
    now: str,
    tax: Taxonomy,
    *,
    cached_skills: Callable[[q.Filters], dict[str, Any] | None] | None = None,
) -> str:
    place_slug = route.place_slug or ""
    place_name = route.place_name or ""
    cities = _cities_for_place(place_slug, place_name)
    families = (route.family,) if route.family else ()
    filters = q.Filters(cities=cities, families=families, requirement="required", window="open")
    freq = _load_skills(
        conn,
        filters,
        now,
        with_places=False,
        with_city_totals=False,
        cached_skills=cached_skills,
    )
    total = freq.get("total") or 0
    skills = (freq.get("skills") or [])[:TOP_MARKET_SKILLS]

    role_label = seo.family_label(route.family) if route.family else "AI & Data"
    jobs_href = f"/{place_slug}/{route.family}" if route.family else f"/{place_slug}"
    posting_word = "posting" if total == 1 else "postings"

    parts = [
        f"<h1>{_esc(role_label)} skill demand in {_esc(place_name)}</h1>",
        f"<p>Share of {total} open, analyzed {posting_word} in {_esc(place_name)} listing each skill as required.</p>",
        f'<nav aria-label="Views"><p><a href="{_esc(jobs_href)}">Browse open jobs</a> · '
        '<a href="/about-the-data">About the data</a> · <a href="/">All markets</a></p></nav>',
    ]
    if skills:
        rows = [
            f"<tr><td>{_esc(_skill_name(tax, s['skill_id'], s.get('display')))}</td>"
            f"<td>{s['pct']:.1f}%</td><td>{s['count']}</td></tr>"
            for s in skills
        ]
        parts.append(
            "<table><thead><tr><th>Skill</th><th>Share of jobs</th><th>Jobs</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    else:
        parts.append("<p>No analyzed postings available for this market yet.</p>")
    return _wrap("".join(parts))


def render_compare(
    conn: sqlite3.Connection,
    route: seo.ParsedRoute,
    now: str,
    tax: Taxonomy,
    *,
    cached_skills: Callable[[q.Filters], dict[str, Any] | None] | None = None,
) -> str:
    cities = route.cities
    names = " vs ".join(cities)
    # Use the every-city default filter so cached startup skill counts can be reused.
    filters = q.Filters(requirement="required", window="open")
    freq = _load_skills(
        conn,
        filters,
        now,
        with_places=True,
        with_city_totals=True,
        cached_skills=cached_skills,
    )
    city_totals: dict[str, int] = freq.get("city_totals") or {}
    all_skills = freq.get("skills") or []

    # Rank skills by their highest share across the compared cities.
    ranked = sorted(
        all_skills,
        key=lambda s: max(
            ((s.get("by_city") or {}).get(c, 0) / city_totals[c] if city_totals.get(c) else 0.0)
            for c in cities
        ),
        reverse=True,
    )[:TOP_COMPARE_SKILLS]

    totals_note = ", ".join(f"{c}: {city_totals.get(c, 0)}" for c in cities)
    parts = [
        f"<h1>{_esc(names)} — skill demand comparison</h1>",
        f"<p>Required skill share across currently open, analyzed postings ({_esc(totals_note)}).</p>",
        '<nav aria-label="Views"><p><a href="/">All markets</a> · '
        '<a href="/about-the-data">About the data</a></p></nav>',
    ]
    if ranked:
        headers = "".join(f"<th>{_esc(c)}</th>" for c in cities)
        body_rows = []
        for s in ranked:
            by_city = s.get("by_city") or {}
            cells = []
            for c in cities:
                denom = city_totals.get(c, 0)
                pct = round((by_city.get(c, 0) / denom) * 100, 1) if denom else 0.0
                cells.append(f"<td>{pct:.1f}%</td>")
            body_rows.append(
                f"<tr><td>{_esc(_skill_name(tax, s['skill_id'], s.get('display')))}</td>"
                f"{''.join(cells)}</tr>"
            )
        parts.append(
            f"<table><thead><tr><th>Skill</th>{headers}</tr></thead>"
            f"<tbody>{''.join(body_rows)}</tbody></table>"
        )
    else:
        parts.append("<p>No analyzed postings available to compare yet.</p>")
    return _wrap("".join(parts))


def render_job(
    conn: sqlite3.Connection,
    job_id: int,
    now: str,
    tax: Taxonomy,
    *,
    job: dict[str, Any] | None = None,
    job_loaded: bool = False,
) -> str:
    detail = job if job_loaded else q.job_detail(conn, job_id, now)
    if detail is None:
        return _wrap(
            f"<h1>Job not found</h1><p>There is no job #{job_id}.</p>"
            '<p><a href="/">Back to Hiring Radar</a></p>'
        )

    title = detail.get("title") or "Role"
    company = detail.get("company") or "Employer"
    status = "Open" if detail.get("status") == "open" else "Closed"
    places = detail.get("places") or ([detail["city"]] if detail.get("city") else [])
    facts = detail.get("facts") or {}

    meta_pairs: list[tuple[str, str]] = [("Status", status)]
    if places:
        meta_pairs.append(("Locations", ", ".join(places)))
    if detail.get("family"):
        meta_pairs.append(("Role track", seo.family_label(detail["family"])))
    if detail.get("seniority"):
        meta_pairs.append(("Seniority", str(detail["seniority"]).title()))
    if facts.get("work_mode"):
        meta_pairs.append(("Work mode", str(facts["work_mode"]).replace("_", "-").title()))
    sal = _format_salary(detail.get("salary"))
    if sal:
        meta_pairs.append(("Salary", sal))
    if detail.get("german"):
        g = "German required" if detail["german"] == "required" else "German a plus"
        meta_pairs.append(("Language", g))
    if detail.get("degree"):
        req = (
            "preferred"
            if detail.get("degree_requirement") == "nice_to_have"
            else ("or equivalent experience" if detail.get("degree_or_equivalent") else "required")
        )
        meta_pairs.append(("Degree", f"{detail['degree'].title()} {req}"))
    if detail.get("production"):
        p = "Required" if detail["production"] == "required" else "Nice to have"
        meta_pairs.append(("Production experience", p))
    if detail.get("first_seen"):
        meta_pairs.append(("First seen", _iso_day(detail["first_seen"])))

    dl_items = [f"<dt>{_esc(k)}</dt><dd>{_esc(v)}</dd>" for k, v in meta_pairs]
    apply_url = _safe_http_url(detail.get("apply_url"))
    if apply_url:
        host = urlparse(apply_url).hostname or apply_url
        dl_items.append(
            f'<dt>Original posting</dt><dd><a href="{_esc(apply_url)}" rel="nofollow noopener noreferrer">'
            f"Opens on {_esc(host)}</a></dd>"
        )

    parts = [
        f"<h1>{_esc(title)} — {_esc(company)}</h1>",
        f"<dl>{''.join(dl_items)}</dl>",
    ]
    if places:
        first_slug = seo.place_slug(places[0])
        parts.append(
            f'<nav aria-label="Breadcrumb"><p><a href="/">Hiring Radar</a> · '
            f'<a href="/{_esc(first_slug)}">{_esc(places[0])}</a></p></nav>'
        )

    if facts.get("summary"):
        parts.append(f"<h2>Summary</h2><p>{_esc(facts['summary'])}</p>")
    duties = facts.get("duties") or []
    if duties:
        duty_li = "".join(f"<li>{_esc(d)}</li>" for d in duties)
        parts.append(f"<h2>Key duties</h2><ul>{duty_li}</ul>")

    skills = detail.get("skills") or []
    required = [
        _skill_name(tax, s["skill_id"], s.get("display"))
        for s in skills
        if s.get("requirement") == "required"
    ]
    nice = [
        _skill_name(tax, s["skill_id"], s.get("display"))
        for s in skills
        if s.get("requirement") != "required"
    ]
    if required:
        parts.append(
            f"<h2>Required skills</h2><ul>{''.join(f'<li>{_esc(n)}</li>' for n in required)}</ul>"
        )
    if nice:
        parts.append(
            f"<h2>Nice-to-have skills</h2><ul>{''.join(f'<li>{_esc(n)}</li>' for n in nice)}</ul>"
        )

    desc = (detail.get("description_text") or "").strip()
    if desc:
        if len(desc) > MAX_JOB_TEXT_CHARS:
            desc = desc[:MAX_JOB_TEXT_CHARS].rstrip() + "…"
        parts.append(f"<h2>Description</h2><pre>{_esc(desc)}</pre>")

    return _wrap("".join(parts))


def render_about(tax: Taxonomy) -> str:
    return _wrap(
        "<h1>About the data</h1>"
        "<h2>Where the jobs come from</h2>"
        "<p>Hiring Radar collects AI and data job postings from company job boards "
        "(such as Greenhouse, Ashby, and Lever) and from public job feeds. It checks them "
        "every day, adds new postings, and marks a job closed when its posting is taken down.</p>"
        "<h2>How a posting becomes a list of skills</h2>"
        f"<p>A language model reads each posting and picks the skills it asks for from one fixed "
        f"list of {len(tax.skills)} skills, marking each as required or nice-to-have and keeping "
        "the supporting sentence from the posting.</p>"
        "<p>Every change to the model or its instructions is measured against a hand-labeled "
        "benchmark set before going live.</p>"
        "<h2>How the match works</h2>"
        "<p>The match percentage is the share of a job's required skills present in your profile. "
        "Your profile stays in your browser (or your account if you sign in), and the match is "
        "calculated client-side.</p>"
        "<h2>Open source</h2>"
        "<p>The skill list, model instructions, and accuracy checks are public on "
        '<a href="https://github.com/chandlershortlidge/hiring-radar" target="_blank" '
        'rel="noopener noreferrer">GitHub</a>.</p>'
        "<p>Aggregated skill-demand statistics are licensed under "
        '<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" '
        'rel="noopener noreferrer">CC BY 4.0</a>; original job postings remain '
        "the property of their employers.</p>"
    )


def render_connect() -> str:
    return _wrap(
        "<h1>Connect MCP</h1>"
        "<p>Hiring Radar's read-only job market data is available to any assistant that supports "
        "MCP (Model Context Protocol), including ChatGPT, Claude, Gemini, and Grok.</p>"
        f"<p>Endpoint: <code>{_esc(seo.SITE)}/mcp</code> (Streamable HTTP, no sign-in, rate limited).</p>"
        '<p><a href="/llms.txt">llms.txt</a> · <a href="/mcp/server-card">MCP Server Card</a> · '
        '<a href="/">Hiring Radar</a></p>'
    )


def render_body(
    conn: sqlite3.Connection,
    route: seo.ParsedRoute,
    now: str,
    tax: Taxonomy,
    *,
    job: dict[str, Any] | None = None,
    job_loaded: bool = False,
    cached_skills: Callable[[q.Filters], dict[str, Any] | None] | None = None,
) -> str:
    """Return compact semantic HTML for `#root` matching the parsed route."""
    if route.kind == "home":
        return render_home(conn, now, tax)
    if route.kind == "city":
        return render_city_jobs(conn, route, now, tax)
    if route.kind == "market":
        return render_market(conn, route, now, tax, cached_skills=cached_skills)
    if route.kind == "compare":
        return render_compare(conn, route, now, tax, cached_skills=cached_skills)
    if route.kind in ("job", "city_job") and route.job_id is not None:
        return render_job(conn, route.job_id, now, tax, job=job, job_loaded=job_loaded)
    if route.kind == "about":
        return render_about(tax)
    if route.kind == "connect":
        return render_connect()
    if route.kind == "account":
        return _wrap(
            "<h1>Account</h1><p>Sign in to sync your profile and saved jobs.</p>"
            '<p><a href="/">Back to Hiring Radar</a></p>'
        )
    return _wrap(
        "<h1>Page not found</h1><p>The requested page could not be found on Hiring Radar.</p>"
        '<p><a href="/">Back to Hiring Radar</a></p>'
    )
