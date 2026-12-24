"""Plain-English Ship Digest posted twice a week to Linear (HIR-1289, Rule 6).

Reads `merge/pr-*` git tags within `--since-days` (default 4), fetches PR labels, changed
files, and comments via `gh api` (extracting any `pr-evidence` / Playwright screenshot URLs),
groups PRs under `## Bug Fix`, `## UI`, and `## Internal`, and posts one plain-English
digest comment on the open Linear issue titled **Ship Digest** (creating it once if missing).

Zero LLM calls. Uses `gh api` (never `gh pr ...`). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_log import Linear, TAG_PREFIX, parse_tag_message  # noqa: E402

DIGEST_TITLE = "Ship Digest"
TEAM_ID = "536d7e60-8726-44aa-9e3a-b273910d72d5"
PROJECT_ID = "8d3f9ae9-c441-43ef-9714-3fbc2bbbebcf"
DIGEST_DESCRIPTION = (
    "Plain-English summary of recently merged pull requests, posted Mondays and Thursdays "
    "at 18:00 UTC by `.github/workflows/ship-digest.yml` (HIR-1289, Rule 6). Zero LLM calls."
)

CATEGORIES = ("Bug Fix", "UI", "Internal")
UI_PREFIXES = ("web/src/", "web/public/")
UI_EXACT = ("web/index.html",)

_FIX_TITLE_RE = re.compile(
    r"^(?:HIR-\d+\s*[:\-]\s*)?fix(?:\s*\([^)]*\))?(?:\s*[:\-]|\s+)", re.IGNORECASE
)
_HIR_PREFIX_RE = re.compile(r"^(?:HIR-\d+\s*[:\-]?\s*)+", re.IGNORECASE)
_CONVENTIONAL_PREFIX_RE = re.compile(
    r"^(?:feat|fix|chore|refactor|docs|test|tests|ci|perf|style|build)(?:\([^)]*\))?!?:\s*",
    re.IGNORECASE,
)
_PR_NUM_RE = re.compile(r"^#(\d+)\b")
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\((https://(?:[^\s()]|\([^\s()]*\))+)\)")
_URL_RE = re.compile(r"https://(?:[^\s()<>\"']|\([^\s()<>\"']*\))+")
_EVIDENCE_HINT_RE = re.compile(
    r"(pr-evidence|playwright|screenshot|\.(?:png|jpe?g|webp)(?:\?|$))", re.IGNORECASE
)
_TEST_FILE_RE = re.compile(r"(^|/)__tests__/|(^|/)tests/|\.(test|spec)\.[A-Za-z0-9]+$")


def classify_pr(title: str, files: list[str], labels: list[str] | tuple[str, ...]) -> str:
    """Classify a PR into `Bug Fix`, `UI`, or `Internal`."""
    label_set = {(lbl or "").strip().lower() for lbl in labels or ()}
    if "bug" in label_set or _FIX_TITLE_RE.search((title or "").strip()):
        return "Bug Fix"
    for f in files or ():
        norm = (f or "").strip()
        if norm.startswith("./"):
            norm = norm[2:]
        if _TEST_FILE_RE.search(norm):
            continue
        if norm in UI_EXACT or any(norm.startswith(p) for p in UI_PREFIXES):
            return "UI"
    return "Internal"


def extract_screenshot_urls(comments: list[dict]) -> list[str]:
    """Extract unique Playwright / `pr-evidence` image URLs from PR comments."""
    seen: set[str] = set()
    urls: list[str] = []
    for comment in comments or ():
        body = (comment.get("body") or "") if isinstance(comment, dict) else str(comment or "")
        for m in _MD_IMAGE_RE.finditer(body):
            url = m.group(1)
            if url not in seen:
                seen.add(url)
                urls.append(url)
        for m in _URL_RE.finditer(body):
            url = m.group(0).rstrip(".,;:")
            if _EVIDENCE_HINT_RE.search(url) and url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


def summarize_pr(pr: dict) -> str:
    """Format one clean plain-English user-facing sentence for a merged PR entry."""
    raw_title = (pr.get("title") or pr.get("change") or "").strip()
    cleaned = _HIR_PREFIX_RE.sub("", raw_title).strip()
    cleaned = _CONVENTIONAL_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.rstrip(".!? ").strip()
    if not cleaned:
        cleaned = raw_title.rstrip(".!? ").strip() or "Merged update"
    sentence = cleaned[0].upper() + cleaned[1:] + "."

    num = pr.get("number")
    url = pr.get("url")
    pr_ref = f"[#{num}]({url})" if num and url else (f"#{num}" if num else "")
    shots = pr.get("screenshots") or []
    shot_links = ", ".join(f"[screenshot]({u})" for u in shots[:3])

    extras = [x for x in (pr_ref, shot_links) if x]
    if extras:
        return f"- {sentence} ({', '.join(extras)})"
    return f"- {sentence}"


def render_digest(entries: list[dict], since_label: str) -> str:
    """Render the Ship Digest markdown grouped under Bug Fix, UI, and Internal."""
    grouped: dict[str, list[dict]] = {cat: [] for cat in CATEGORIES}
    for entry in entries or ():
        cat = entry.get("category") or classify_pr(
            entry.get("title", ""), entry.get("files", ()), entry.get("labels", ())
        )
        grouped.setdefault(cat, []).append(entry)

    lines = [f"# {DIGEST_TITLE} ({since_label})", ""]
    for cat in CATEGORIES:
        lines.append(f"## {cat}")
        lines.append("")
        items = grouped.get(cat) or []
        if not items:
            lines.append("_None in this window._")
        else:
            for item in items:
                lines.append(summarize_pr(item))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def tags_in_window(
    raw_refs: str,
    cutoff: datetime,
) -> list[dict]:
    """Parse `git for-each-ref` output (`<tag>\0<message>\x1e`) into PR records >= `cutoff`."""
    records = []
    for chunk in (raw_refs or "").split("\x1e"):
        chunk = chunk.strip()
        if not chunk or "\0" not in chunk:
            continue
        ref, msg = chunk.split("\0", 1)
        if not ref.startswith(TAG_PREFIX):
            continue
        parsed = parse_tag_message(msg)
        merged_dt = _parse_iso(parsed.get("merged", ""))
        if merged_dt is None or merged_dt < cutoff:
            continue
        pr_field = parsed.get("pr", "")
        m_num = _PR_NUM_RE.match(pr_field)
        if not m_num:
            try:
                pr_num = int(ref[len(TAG_PREFIX) :])
            except ValueError:
                continue
        else:
            pr_num = int(m_num.group(1))
        url = pr_field.split(None, 1)[1].strip() if " " in pr_field else ""
        records.append(
            {
                "number": pr_num,
                "url": url,
                "title": parsed.get("change", ""),
                "merged": parsed.get("merged", ""),
                "merged_dt": merged_dt,
            }
        )
    records.sort(key=lambda r: (r["merged_dt"], r["number"]))
    return records


def _git_merge_tags() -> str:
    return subprocess.run(
        [
            "git",
            "for-each-ref",
            "--format=%(refname:short)%00%(contents)%1e",
            f"refs/tags/{TAG_PREFIX}*",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _gh_api_json(endpoint: str, *, paginate: bool = False):
    cmd = ["gh", "api", endpoint]
    if paginate:
        cmd.append("--paginate")
    out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
    if not paginate:
        return json.loads(out)
    decoder = json.JSONDecoder()
    idx = 0
    items = []
    while idx < len(out):
        while idx < len(out) and out[idx].isspace():
            idx += 1
        if idx >= len(out):
            break
        obj, idx = decoder.raw_decode(out, idx)
        items.append(obj)
    return items


def _fetch_pr_details(repo: str, pr_num: int) -> dict:
    pr = _gh_api_json(f"repos/{repo}/pulls/{pr_num}")
    file_pages = _gh_api_json(f"repos/{repo}/pulls/{pr_num}/files?per_page=100", paginate=True)
    comment_pages = _gh_api_json(
        f"repos/{repo}/issues/{pr_num}/comments?per_page=100", paginate=True
    )
    files = [
        f["filename"]
        for page in file_pages
        if isinstance(page, list)
        for f in page
        if isinstance(f, dict) and f.get("filename")
    ]
    comments = [
        c for page in comment_pages if isinstance(page, list) for c in page if isinstance(c, dict)
    ]
    labels = [
        lbl["name"] for lbl in pr.get("labels") or () if isinstance(lbl, dict) and lbl.get("name")
    ]
    return {
        "number": pr_num,
        "title": pr.get("title") or "",
        "url": pr.get("html_url") or f"https://github.com/{repo}/pull/{pr_num}",
        "labels": labels,
        "files": files,
        "screenshots": extract_screenshot_urls(comments),
    }


def post_digest(body: str, key: str | None = None) -> None:
    """Post `body` as a comment on the open Linear issue titled `Ship Digest`."""
    api_key = key or os.environ.get("LINEAR_API_KEY")
    if not api_key:
        raise RuntimeError("LINEAR_API_KEY is not set")
    linear = Linear(api_key)
    issue_id = linear.issue_for(DIGEST_TITLE, DIGEST_DESCRIPTION)
    linear._comment(issue_id, body)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="OWNER/REPO")
    ap.add_argument("--since-days", type=int, default=4, help="Window length in days (default: 4)")
    ap.add_argument("--dry-run", action="store_true", help="Print digest without posting to Linear")
    args = ap.parse_args(argv)

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=args.since_days)
    since_label = f"last {args.since_days} days, ending {now.strftime('%Y-%m-%d')}"

    records = tags_in_window(_git_merge_tags(), cutoff)
    entries = []
    for rec in records:
        details = _fetch_pr_details(args.repo, rec["number"])
        title = details["title"] or rec["title"]
        entry = {
            **details,
            "title": title,
            "url": details["url"] or rec["url"],
            "category": classify_pr(title, details["files"], details["labels"]),
        }
        entries.append(entry)

    body = render_digest(entries, since_label)
    print(body)
    if args.dry_run:
        return 0
    post_digest(body)
    print(f"Posted digest with {len(entries)} PR(s) to Linear issue '{DIGEST_TITLE}'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
