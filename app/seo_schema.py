"""JSON-LD structured data for search engines (HIR-1358).

Does:
- emit `schema.org/WebSite` on the home page;
- emit `schema.org/Dataset` on `/about-the-data` and `/market` pages;
- emit `schema.org/BreadcrumbList` on city, market, and job pages;
- emit `schema.org/JobPosting` on canonical open `/jobs/{id}` pages only (omitted on
  closed jobs, missing jobs, and duplicate `/{place}[/{family}]/jobs/{id}` URLs).

Does NOT: call the network, expose incubating places/tracks, or emit unescaped `</script>`
sequences inside JSON-LD blocks.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app import seo

DIRECT_BOARD_SOURCES = frozenset({"greenhouse", "lever", "ashby"})
SALARY_UNITS = {"year": "YEAR", "month": "MONTH", "hour": "HOUR"}
REMOTE_EU = "Remote (EU)"
DATASET_LICENSE = "https://creativecommons.org/licenses/by/4.0/"

# 27 EU member states as Country objects for Remote (EU) applicantLocationRequirements
# (Google's JobPosting validator rejects AdministrativeArea and State).
EU_COUNTRIES: tuple[str, ...] = (
    "Austria",
    "Belgium",
    "Bulgaria",
    "Croatia",
    "Cyprus",
    "Czechia",
    "Denmark",
    "Estonia",
    "Finland",
    "France",
    "Germany",
    "Greece",
    "Hungary",
    "Ireland",
    "Italy",
    "Latvia",
    "Lithuania",
    "Luxembourg",
    "Malta",
    "Netherlands",
    "Poland",
    "Portugal",
    "Romania",
    "Slovakia",
    "Slovenia",
    "Spain",
    "Sweden",
)

# PostalAddress tuple per non-remote live city: (locality, region, country_code).
CITY_ADDRESS: dict[str, tuple[str, str, str]] = {
    "Berlin": ("Berlin", "BE", "DE"),
    "Hamburg": ("Hamburg", "HH", "DE"),
    "Frankfurt": ("Frankfurt am Main", "HE", "DE"),
    "Munich": ("Munich", "BY", "DE"),
    "San Francisco": ("San Francisco", "CA", "US"),
    "New York": ("New York", "NY", "US"),
    "Austin": ("Austin", "TX", "US"),
    "Boston": ("Boston", "MA", "US"),
    "Seattle": ("Seattle", "WA", "US"),
    "Los Angeles": ("Los Angeles", "CA", "US"),
    "Chicago": ("Chicago", "IL", "US"),
    "San Jose": ("San Jose", "CA", "US"),
    "London": ("London", "England", "GB"),
    "Amsterdam": ("Amsterdam", "North Holland", "NL"),
}


def jsonld_script(obj: dict[str, Any]) -> str:
    """Serialize a JSON-LD object safely inside an inline `<script type="application/ld+json">`."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    safe = (
        raw.replace("</", "<\\/")
        .replace("<!--", "\\u003c!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    return f'    <script type="application/ld+json">{safe}</script>'


def website_jsonld() -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": seo.SITE_NAME,
        "url": f"{seo.SITE}/",
        "description": (
            "Daily-refreshed AI, ML, FDE, and data engineering job market analytics "
            "and extracted skill demand across Europe and the US."
        ),
    }


def dataset_jsonld(
    meta: seo.PageMeta,
    *,
    place_name: str | None = None,
    family_label: str | None = None,
    date_modified: str | None = None,
) -> dict[str, Any]:
    name = f"{seo.SITE_NAME} — AI & Data Job Skills Dataset"
    if place_name and family_label:
        name = f"{family_label} Skill Demand in {place_name} — {seo.SITE_NAME}"
    elif place_name:
        name = f"AI & Data Skill Demand in {place_name} — {seo.SITE_NAME}"
    obj: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": name,
        "description": meta.description,
        "url": meta.canonical,
        "creator": {
            "@type": "Organization",
            "name": seo.SITE_NAME,
            "url": f"{seo.SITE}/",
        },
        "license": DATASET_LICENSE,
    }
    if date_modified:
        obj["dateModified"] = date_modified
    return obj


def breadcrumb_jsonld(items: list[tuple[str, str]]) -> dict[str, Any]:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": idx,
                "name": name,
                "item": url,
            }
            for idx, (name, url) in enumerate(items, start=1)
        ],
    }


def _iso_day(value: str | None) -> str | None:
    if value and len(value) >= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value[:10]):
        return value[:10]
    return None


def _date_posted(job: dict[str, Any]) -> str | None:
    posted_dates = [
        day for s in (job.get("sources") or []) if (day := _iso_day(s.get("posted_at"))) is not None
    ]
    if posted_dates:
        return min(posted_dates)
    return _iso_day(job.get("first_seen"))


def _base_salary(sal: dict[str, Any] | None) -> dict[str, Any] | None:
    if not sal:
        return None
    currency = sal.get("currency")
    unit = SALARY_UNITS.get(sal.get("period") or "")
    lo, hi = sal.get("min"), sal.get("max")
    if not currency or not unit or (lo is None and hi is None):
        return None
    value: dict[str, Any] = {"@type": "QuantitativeValue", "unitText": unit}
    if lo is not None and hi is not None:
        if lo == hi:
            value["value"] = hi
        else:
            value["minValue"] = lo
            value["maxValue"] = hi
    elif hi is not None:
        value["maxValue"] = hi
    else:
        value["minValue"] = lo
    return {
        "@type": "MonetaryAmount",
        "currency": currency,
        "value": value,
    }


def job_posting_jsonld(job: dict[str, Any] | None) -> dict[str, Any] | None:
    """Build `schema.org/JobPosting` for an open job, or None if ineligible/closed."""
    if not job or job.get("status") != "open":
        return None
    title = (job.get("title") or "").strip()
    company = (job.get("company") or "").strip()
    description = (job.get("description_text") or "").strip()
    date_posted = _date_posted(job)
    job_id = job.get("id")
    if not (title and company and description and date_posted and job_id is not None):
        return None

    sources = job.get("sources") or []
    direct_apply = any(s.get("source") in DIRECT_BOARD_SOURCES for s in sources)
    obj: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "JobPosting",
        "title": title,
        "description": description,
        "datePosted": date_posted,
        "hiringOrganization": {
            "@type": "Organization",
            "name": company,
        },
        "identifier": {
            "@type": "PropertyValue",
            "name": seo.SITE_NAME,
            "value": str(job_id),
        },
        "url": f"{seo.SITE}/jobs/{job_id}",
        "directApply": direct_apply,
    }

    places = job.get("places") or ([job["city"]] if job.get("city") else [])
    locations: list[dict[str, Any]] = []
    for place in places:
        addr = CITY_ADDRESS.get(place)
        if addr is None:
            continue
        locality, region, country = addr
        postal: dict[str, Any] = {
            "@type": "PostalAddress",
            "addressLocality": locality,
            "addressRegion": region,
            "addressCountry": country,
        }
        locations.append({"@type": "Place", "address": postal})

    is_remote_eu = REMOTE_EU in places
    if not locations and not is_remote_eu:
        return None

    if locations:
        obj["jobLocation"] = locations[0] if len(locations) == 1 else locations

    if is_remote_eu:
        obj["jobLocationType"] = "TELECOMMUTE"
        obj["applicantLocationRequirements"] = [
            {"@type": "Country", "name": country} for country in EU_COUNTRIES
        ]

    salary = _base_salary(job.get("salary"))
    if salary is not None:
        obj["baseSalary"] = salary

    return obj


def _breadcrumbs_for_route(
    route: seo.ParsedRoute, job: dict[str, Any] | None
) -> list[tuple[str, str]]:
    home = (seo.SITE_NAME, f"{seo.SITE}/")
    if route.kind == "city" and route.place_slug and route.place_name:
        items = [home, (route.place_name, f"{seo.SITE}/{route.place_slug}")]
        if route.family:
            items.append(
                (seo.family_label(route.family), f"{seo.SITE}/{route.place_slug}/{route.family}")
            )
        return items
    if route.kind == "market" and route.place_slug and route.place_name:
        items = [home, (route.place_name, f"{seo.SITE}/{route.place_slug}")]
        if route.family:
            items.append(
                (seo.family_label(route.family), f"{seo.SITE}/{route.place_slug}/{route.family}")
            )
        items.append(("Skill demand", f"{seo.SITE}{route.path}"))
        return items
    if route.kind in ("job", "city_job") and job is not None and route.job_id is not None:
        items = [home]
        places = job.get("places") or ([job["city"]] if job.get("city") else [])
        if places:
            items.append((places[0], f"{seo.SITE}/{seo.place_slug(places[0])}"))
        items.append(
            (job.get("title") or f"Job #{route.job_id}", f"{seo.SITE}/jobs/{route.job_id}")
        )
        return items
    return []


def head_jsonld(
    route: seo.ParsedRoute,
    meta: seo.PageMeta,
    *,
    job: dict[str, Any] | None = None,
    date_modified: str | None = None,
) -> str:
    """Return rendered `<script type="application/ld+json">` tags for `route`."""
    objects: list[dict[str, Any]] = []
    if route.kind == "home":
        objects.append(website_jsonld())
    elif route.kind == "about":
        objects.append(dataset_jsonld(meta, date_modified=date_modified))
    elif route.kind == "market":
        objects.append(
            dataset_jsonld(
                meta,
                place_name=route.place_name,
                family_label=seo.family_label(route.family) if route.family else None,
                date_modified=date_modified,
            )
        )
    elif route.kind == "job":
        posting = job_posting_jsonld(job)
        if posting is not None:
            objects.append(posting)

    crumbs = _breadcrumbs_for_route(route, job)
    if crumbs:
        objects.append(breadcrumb_jsonld(crumbs))

    return "\n".join(jsonld_script(obj) for obj in objects)
