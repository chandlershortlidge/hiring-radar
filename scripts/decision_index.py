"""Index and search the decisions log without loading all 195,000 tokens (HIR-1136, HIR-1250).

Reads `decisions/*.md` and `DECISIONS.md` dynamically (no committed index file, so
parallel PRs that each add a decision never collide). Any agent or `decider` runs:

    python3 scripts/decision_index.py search "remote eu germany" --limit 8
    python3 scripts/decision_index.py list

Pure indexing/scoring (`load_entries`, `search_entries`, `format_list`) plus a thin CLI.
Does NOT: modify any file, call any model, or talk to the network.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECISIONS_DIR = ROOT / "decisions"
LEGACY_LOG = ROOT / "DECISIONS.md"

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HEADING_RE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s+[—–-]\s+(.+)$")
_TICKET_RE = re.compile(r"\bHIR-\d+\b", re.IGNORECASE)
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "when",
        "with",
    }
)


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens with common stopwords removed."""
    return [t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 2 and t not in _STOPWORDS]


def _parse_legacy_log(path: Path) -> list[dict]:
    """Split legacy DECISIONS.md into individual `## YYYY-MM-DD — ...` entries with line ranges."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    starts: list[tuple[int, str, str]] = []
    for idx, line in enumerate(lines, start=1):
        m = _HEADING_RE.match(line)
        if m:
            starts.append((idx, m.group(1), line.strip()))
    entries: list[dict] = []
    for i, (start_line, date, heading) in enumerate(starts):
        end_line = (starts[i + 1][0] - 1) if i + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start_line - 1 : end_line]).strip()
        tickets = sorted({t.upper() for t in _TICKET_RE.findall(heading)})
        entries.append(
            {
                "source": "DECISIONS.md",
                "line_start": start_line,
                "line_end": end_line,
                "date": date,
                "tickets": tickets,
                "heading": heading.removeprefix("## ").strip(),
                "body": body,
            }
        )
    return entries


def load_entries(
    decisions_dir: Path | None = None,
    legacy_log: Path | None = None,
) -> list[dict]:
    """Load all decision entries from `decisions/*.md` and `DECISIONS.md`, newest first."""
    ddir = decisions_dir if decisions_dir is not None else DECISIONS_DIR
    llog = legacy_log if legacy_log is not None else LEGACY_LOG
    entries: list[dict] = []
    if ddir.exists():
        for path in sorted(ddir.glob("*.md")):
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                continue
            first = text.splitlines()[0].strip()
            m = _HEADING_RE.match(first)
            date = m.group(1) if m else path.name[:10]
            heading = first.removeprefix("## ").strip()
            tickets = sorted({t.upper() for t in _TICKET_RE.findall(first + " " + path.name)})
            entries.append(
                {
                    "source": f"decisions/{path.name}",
                    "line_start": 1,
                    "line_end": len(text.splitlines()),
                    "date": date,
                    "tickets": tickets,
                    "heading": heading,
                    "body": text,
                }
            )
    entries.extend(_parse_legacy_log(llog))
    entries.sort(key=lambda e: (e["date"], e["source"], e["line_start"]), reverse=True)
    return entries


def _snippet(body: str, query_tokens: set[str], max_chars: int = 240) -> str:
    """Return the first non-heading line matching a query token, or the opening summary."""
    lines = [ln.strip() for ln in body.splitlines()[1:] if ln.strip() and ln.strip() != "---"]
    for ln in lines:
        if query_tokens & set(tokenize(ln)):
            return ln[:max_chars] + ("…" if len(ln) > max_chars else "")
    fallback = " ".join(lines[:2])
    return fallback[:max_chars] + ("…" if len(fallback) > max_chars else "")


def search_entries(entries: list[dict], query: str, limit: int = 8) -> list[dict]:
    """Score entries against `query` (heading matches weighted 3x, exact ticket IDs 5x)."""
    q_tokens = set(tokenize(query))
    q_tickets = {t.upper() for t in _TICKET_RE.findall(query)}
    if not q_tokens and not q_tickets:
        return []
    scored: list[tuple[int, str, dict]] = []
    for entry in entries:
        h_tokens = set(tokenize(entry["heading"]))
        b_tokens = set(tokenize(entry["body"]))
        score = 0
        if q_tickets & set(entry["tickets"]):
            score += 5 * len(q_tickets & set(entry["tickets"]))
        score += 3 * len(q_tokens & h_tokens)
        score += len(q_tokens & (b_tokens - h_tokens))
        if score > 0:
            scored.append((score, entry["date"], entry))
    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    out: list[dict] = []
    for score, _date, entry in scored[:limit]:
        out.append(
            {
                "score": score,
                "source": entry["source"],
                "lines": f"{entry['line_start']}-{entry['line_end']}",
                "date": entry["date"],
                "tickets": entry["tickets"],
                "heading": entry["heading"],
                "snippet": _snippet(entry["body"], q_tokens),
            }
        )
    return out


def format_list(entries: list[dict]) -> str:
    """Compact one-line-per-decision index suitable for quick scanning."""
    lines = [f"- [{e['source']}:{e['line_start']}-{e['line_end']}] {e['heading']}" for e in entries]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="Print compact one-line index of all decisions")
    p_list.add_argument("--limit", type=int, default=0, help="Max entries (0 = all)")

    p_search = sub.add_parser("search", help="Search decisions by keyword or HIR-N ticket ID")
    p_search.add_argument("query", help="Keywords or ticket ID to search for")
    p_search.add_argument("--limit", type=int, default=8, help="Max matches to return")
    p_search.add_argument("--json", action="store_true", help="Emit JSON instead of markdown")

    args = parser.parse_args(argv)
    entries = load_entries()
    if args.cmd == "list":
        subset = entries[: args.limit] if args.limit > 0 else entries
        print(format_list(subset))
        return 0

    hits = search_entries(entries, args.query, limit=args.limit)
    if args.json:
        print(
            json.dumps({"query": args.query, "total_entries": len(entries), "hits": hits}, indent=2)
        )
        return 0
    if not hits:
        print(f"No decision matched {args.query!r} (searched {len(entries)} entries).")
        return 0
    for hit in hits:
        print(f"- ({hit['score']}) [{hit['source']}:{hit['lines']}] {hit['heading']}")
        if hit["snippet"]:
            print(f"  {hit['snippet']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
