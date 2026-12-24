"""Plain-English Ship Digest posted twice a week to GitHub (HIR-1289, Rule 6).

Reads `merge/pr-*` git tags within `--since-days` (default 4), fetches PR labels, changed
files, and comments via `gh api` (extracting any `pr-evidence` / Playwright screenshot URLs),
groups PRs under `## Bug Fix`, `## UI`, and `## Internal`, and posts one plain-English
digest comment on the single rolling pinned GitHub Issue titled **Ship Digest** (creating,
labeling, and pinning it once if missing).

Zero LLM calls. Uses `gh api` (never `gh pr ...`). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_log import TAG_PREFIX, parse_tag_message  # noqa: E402

DIGEST_TITLE = "Ship Digest"
DIGEST_LABEL = "ship-digest"
DIGEST_LABEL_COLOR = "0e8a16"
DIGEST_DESCRIPTION = (
    "Rolling plain-English summary of recently merged pull requests, posted Mondays and "
    "Thursdays at 18:00 UTC by `.github/workflows/ship-digest.yml` (HIR-1289, Rule 6). "
    "Zero LLM calls."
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


_PIN_ISSUE_MUTATION = (
    "mutation($issueId: ID!) { pinIssue(input: { issueId: $issueId }) { issue { id number } } }"
)


def _gh_api_post(endpoint: str, payload: dict) -> dict:
    out = subprocess.run(
        ["gh", "api", "-X", "POST", endpoint, "--input", "-"],
        input=json.dumps(payload),
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out) if out.strip() else {}


def _ensure_label(repo: str, name: str = DIGEST_LABEL) -> None:
    try:
        _gh_api_post(
            f"repos/{repo}/labels",
            {
                "name": name,
                "color": DIGEST_LABEL_COLOR,
                "description": "Rolling Ship Digest issue",
            },
        )
    except subprocess.CalledProcessError as exc:
        detail = f"{exc.stderr or ''}\n{exc.stdout or ''}".lower()
        if "already_exists" in detail or "422" in detail:
            return
        raise


def _flatten_pages(pages) -> list[dict]:
    if isinstance(pages, list) and pages and isinstance(pages[0], dict):
        return pages
    items: list[dict] = []
    for page in pages or ():
        if isinstance(page, list):
            items.extend(item for item in page if isinstance(item, dict))
    return items


def _find_digest_issue(repo: str) -> dict | None:
    """Return the open non-PR GitHub Issue titled `Ship Digest`, or `None`."""
    endpoints = (
        f"repos/{repo}/issues?state=open&labels={DIGEST_LABEL}&per_page=100",
        f"repos/{repo}/issues?state=open&per_page=100",
    )
    for endpoint in endpoints:
        pages = _gh_api_json(endpoint, paginate=True)
        for item in _flatten_pages(pages):
            if "pull_request" in item:
                continue
            if item.get("title") == DIGEST_TITLE:
                return item
    return None


def _pin_issue(node_id: str) -> bool:
    """Pin `node_id` via GitHub GraphQL `pinIssue`, warning gracefully on failure."""
    try:
        out = subprocess.run(
            [
                "gh",
                "api",
                "graphql",
                "-f",
                f"query={_PIN_ISSUE_MUTATION}",
                "-f",
                f"issueId={node_id}",
            ],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        print(f"Warning: could not pin Ship Digest issue ({node_id}): {detail}", file=sys.stderr)
        return False
    if out.strip():
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            return True
        errors = data.get("errors") if isinstance(data, dict) else None
        if errors:
            print(
                f"Warning: could not pin Ship Digest issue ({node_id}): {errors}",
                file=sys.stderr,
            )
            return False
    return True


def _ensure_digest_issue(repo: str) -> int:
    existing = _find_digest_issue(repo)
    if existing and existing.get("number"):
        return int(existing["number"])
    _ensure_label(repo, DIGEST_LABEL)
    created = _gh_api_post(
        f"repos/{repo}/issues",
        {
            "title": DIGEST_TITLE,
            "body": DIGEST_DESCRIPTION,
            "labels": [DIGEST_LABEL],
        },
    )
    node_id = created.get("node_id")
    if node_id:
        _pin_issue(node_id)
    return int(created["number"])


def post_digest(repo: str, body: str) -> int:
    """Post `body` as a comment on the single rolling pinned GitHub Issue `Ship Digest`."""
    issue_num = _ensure_digest_issue(repo)
    _gh_api_post(f"repos/{repo}/issues/{issue_num}/comments", {"body": body})
    return issue_num


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, help="OWNER/REPO")
    ap.add_argument("--since-days", type=int, default=4, help="Window length in days (default: 4)")
    ap.add_argument("--dry-run", action="store_true", help="Print digest without posting to GitHub")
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
    issue_num = post_digest(args.repo, body)
    print(
        f"Posted digest with {len(entries)} PR(s) to GitHub issue #{issue_num} ('{DIGEST_TITLE}')."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
