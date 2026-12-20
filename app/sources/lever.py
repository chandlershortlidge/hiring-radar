"""Lever postings: https://api.lever.co/v0/postings/<token>?mode=json

Public, no key. Ships `descriptionPlain` plus `lists` (bulleted sections with HTML content);
we join both so requirement bullets are not lost. Ids are UUIDs.

A posting carries `workplaceType` ("remote", "hybrid", "on-site", "unspecified") beside
its location. A remote one is passed to `geo.remote_location`, so "Germany" on a remote
posting reads as remote in Germany, not as no tracked city (HIR-325).
"""

from app.geo import remote_location
from app.html_text import html_to_text
from app.sources import Posting, fetch_json

SOURCE = "lever"


def board_url(token: str) -> str:
    return f"https://api.lever.co/v0/postings/{token}?mode=json"


def _text(j: dict) -> str:
    # Each piece is one section of the posting, so a wholly hidden one is dropped, not kept
    # by the cleaner's whole-page floor (HIR-1181).
    parts = [
        j.get("descriptionPlain")
        or html_to_text(j.get("description") or "", keep_if_all_hidden=False)
    ]
    for section in j.get("lists") or []:
        parts.append(section.get("text", ""))
        parts.append(html_to_text(section.get("content") or "", keep_if_all_hidden=False))
    if j.get("additionalPlain"):
        parts.append(j["additionalPlain"])
    return "\n".join(p for p in parts if p).strip()


def _location(j: dict) -> str | None:
    location = (j.get("categories") or {}).get("location")
    if str(j.get("workplaceType") or "").strip().lower() == "remote":
        return remote_location(location)
    return location


def parse(payload: list, company: str | None = None) -> list[Posting]:
    out = []
    for j in payload:
        text = _text(j)
        if not text or not j.get("text"):
            continue
        created = j.get("createdAt")
        out.append(
            Posting(
                source=SOURCE,
                source_job_id=str(j["id"]),
                url=j.get("hostedUrl", ""),
                company=company,
                title=j["text"].strip(),
                location_raw=_location(j),
                description_text=text,
                posted_at=_ms_to_iso(created) if created else None,
            )
        )
    return out


def _ms_to_iso(ms: int) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(token: str, company: str | None = None) -> list[Posting]:
    return parse(fetch_json(board_url(token)), company)
