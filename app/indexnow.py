"""Optional IndexNow notifications for fresh Bing / ChatGPT Search indexing (HIR-1358).

Does:
- read and validate `INDEXNOW_KEY` (8–128 ASCII alphanumeric or hyphen characters);
- collect canonical public URLs for newly ingested jobs and affected live markets,
  strictly excluding incubating places, tracks, and jobs;
- submit URL batches (up to 10,000 per POST) to `https://api.indexnow.org/indexnow`
  when `INDEXNOW_KEY` is configured;
- expose `notify_after_poll` as a best-effort wrapper so network errors never fail a poll.

Does NOT: send anything when `INDEXNOW_KEY` is unset, touch `deploy/*`, or leak non-public URLs.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from app import queries as q, scope, seo

ENDPOINT = "https://api.indexnow.org/indexnow"
HOST = "hiringradar.app"
MAX_URLS_PER_BATCH = 10_000
TIMEOUT_S = 15
KEY_RE = re.compile(r"^[A-Za-z0-9-]{8,128}$")


def configured_key(env: Mapping[str, str] | None = None) -> str | None:
    """Return the validated `INDEXNOW_KEY` from env, or None if unset or malformed."""
    source = os.environ if env is None else env
    raw = (source.get("INDEXNOW_KEY") or "").strip()
    if not raw or not KEY_RE.fullmatch(raw):
        return None
    return raw


def _dedupe(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def urls_for_jobs(conn: sqlite3.Connection, job_ids: list[int]) -> list[str]:
    """Canonical URLs for public `job_ids` plus their affected live city/role/market pages."""
    live_places = set(scope.live_places())
    live_tracks = set(scope.live_tracks())
    urls: list[str] = []
    public_ids: list[int] = []

    public_rule, public_params = q.public_clause()
    for raw_id in job_ids:
        jid = int(raw_id)
        row = conn.execute(
            f"SELECT j.family FROM job j WHERE j.id = ? AND {public_rule}",
            [jid] + public_params,
        ).fetchone()
        if not row:
            continue
        public_ids.append(jid)
        urls.append(f"{seo.SITE}/jobs/{jid}")
        family = row["family"] if row["family"] in live_tracks else None
        place_rows = conn.execute("SELECT place FROM job_place WHERE job_id = ?", (jid,)).fetchall()
        for pr in place_rows:
            place = pr["place"]
            if place not in live_places:
                continue
            slug = seo.place_slug(place)
            urls.append(f"{seo.SITE}/{slug}")
            urls.append(f"{seo.SITE}/{slug}/market")
            if family:
                urls.append(f"{seo.SITE}/{slug}/{family}")
                urls.append(f"{seo.SITE}/{slug}/{family}/market")

    if public_ids:
        urls.append(f"{seo.SITE}/")
    return _dedupe(urls)


def urls_for_open_site(
    conn: sqlite3.Connection, now: str, *, limit: int | None = None
) -> list[str]:
    """Canonical URLs across live static/market pages and open public jobs (for CLI runs)."""
    urls = [
        f"{seo.SITE}/",
        f"{seo.SITE}/about-the-data",
        f"{seo.SITE}/connect",
    ]
    st = q.stats(conn, now, skills_tracked=0)
    by_family_city: dict[str, dict[str, int]] = st.get("open_by_family_city") or {}
    for place in scope.live_places():
        slug = seo.place_slug(place)
        urls.append(f"{seo.SITE}/{slug}")
        urls.append(f"{seo.SITE}/{slug}/market")
        for fam in scope.live_tracks():
            if (by_family_city.get(fam) or {}).get(place, 0) > 0:
                urls.append(f"{seo.SITE}/{slug}/{fam}")
                urls.append(f"{seo.SITE}/{slug}/{fam}/market")

    public_rule, public_params = q.public_clause()
    open_rule, open_params = q.open_clause(now)
    job_limit = MAX_URLS_PER_BATCH if limit is None else max(0, limit)
    if job_limit:
        rows = conn.execute(
            f"SELECT j.id FROM job j WHERE {public_rule} AND ({open_rule})"
            " ORDER BY j.first_seen DESC, j.id DESC LIMIT ?",
            public_params + open_params + [job_limit],
        ).fetchall()
        for row in rows:
            urls.append(f"{seo.SITE}/jobs/{row['id']}")

    deduped = _dedupe(urls)
    return deduped[:limit] if limit is not None else deduped


def submit(
    urls: list[str],
    *,
    key: str | None = None,
    host: str = HOST,
    endpoint: str = ENDPOINT,
    opener=None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Submit URLs to IndexNow in batches of up to 10,000. Skips network if dry_run or no key."""
    resolved_key = (
        configured_key()
        if key is None
        else (key.strip() if KEY_RE.fullmatch(key.strip()) else None)
    )
    clean_urls = _dedupe(urls)
    if not resolved_key:
        return {
            "sent": 0,
            "batches": 0,
            "statuses": [],
            "errors": [],
            "skipped": True,
            "reason": "no_key",
        }
    if not clean_urls:
        return {
            "sent": 0,
            "batches": 0,
            "statuses": [],
            "errors": [],
            "skipped": True,
            "reason": "no_urls",
        }

    batches = [
        clean_urls[i : i + MAX_URLS_PER_BATCH]
        for i in range(0, len(clean_urls), MAX_URLS_PER_BATCH)
    ]
    if dry_run:
        return {
            "sent": len(clean_urls),
            "batches": len(batches),
            "statuses": [],
            "errors": [],
            "skipped": True,
            "reason": "dry_run",
        }

    open_fn = opener or urllib.request.urlopen
    key_location = f"https://{host}/{resolved_key}.txt"
    statuses: list[int] = []
    errors: list[str] = []
    sent = 0

    for batch in batches:
        payload = json.dumps(
            {
                "host": host,
                "key": resolved_key,
                "keyLocation": key_location,
                "urlList": batch,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with open_fn(req, timeout=TIMEOUT_S) as resp:
                status = getattr(resp, "status", 200)
                statuses.append(int(status))
                sent += len(batch)
        except urllib.error.HTTPError as e:
            statuses.append(int(e.code))
            errors.append(f"HTTP {e.code}")
        except Exception as e:  # noqa: BLE001 — callers handle best-effort reporting
            errors.append(f"{type(e).__name__}: {str(e)[:200]}")

    return {
        "sent": sent,
        "batches": len(batches),
        "statuses": statuses,
        "errors": errors,
        "skipped": False,
    }


def notify_after_poll(
    conn: sqlite3.Connection,
    job_ids: list[int],
    *,
    log=print,
    opener=None,
) -> dict[str, Any]:
    """Best-effort IndexNow ping after a poll. Never raises or slows polls when key is unset."""
    key = configured_key()
    if not key or not job_ids:
        return {"sent": 0, "batches": 0, "statuses": [], "errors": [], "skipped": True}
    try:
        urls = urls_for_jobs(conn, job_ids)
        result = submit(urls, key=key, opener=opener)
        if result["errors"]:
            log(f"indexnow: partial/failed ({', '.join(result['errors'])})")
        elif not result["skipped"]:
            log(f"indexnow: submitted {result['sent']} URL(s) ({result['statuses']})")
        return result
    except Exception as e:  # noqa: BLE001 — never fail a poll over IndexNow
        log(f"indexnow: FAILED {type(e).__name__}: {str(e)[:200]}")
        return {"sent": 0, "batches": 0, "statuses": [], "errors": [str(e)], "skipped": False}
