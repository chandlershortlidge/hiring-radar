"""Inspect stored German fields and extraction logs for HIR-888 jobs read-only.

Why: open jobs 1178 and 1680 (plus the Dec 19 audit sister pair 4624 and 4622) are stored
as "German not mentioned" (`job.german IS NULL`) despite requiring German. Before changing
`app/extract.py` or prompts, we need to see for each job what the live database stores,
whether `description_text` holds HTML/entities, what the latest two `extraction_log` rows
actually returned, and whether `parse_german` / `_quoted` dropped a valid quote.

Does: opens the database read-only (`db.connect_readonly`, SQLite `mode=ro`), prints job
metadata, stored German columns, HTML/entity check, German-mention snippets, the latest two
`extraction_log` rows, `parse_german` / `_quoted` comparisons against `extraction_input`,
plain `description_text`, and HTML-stripped text, and a root-cause classification.

Does NOT: write to the database, call any external API, or delete any rows. `--apply` is
accepted only because `.github/workflows/repair.yml` requires it (`scripts/repair_guard.py`)
and is a read-only no-op.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/show_german_hir888.py
    uv run python scripts/show_german_hir888.py --db /path/to/copy.db --ids 1178 1680
"""

import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.extract import (  # noqa: E402
    REQUIREMENT_LEVELS,
    _quoted,
    extraction_input,
    parse_german,
)
from app.html_text import (  # noqa: E402
    clean_posting_text,
    has_tag,
    html_to_text,
    looks_like_markup,
)
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402

TARGET_IDS = (1178, 1680, 4624, 4622)
GERMAN_RE = re.compile(
    r"german|deutsch|\b(?:c1|b2)\b|muttersprach|verhandlungssicher|\bfluent|flie[ßs]end",
    re.IGNORECASE,
)
_BLOCK_TAG_NAMES = (
    "br|p|div|li|ul|ol|h[1-6]|tr|td|th|table|tbody|thead|tfoot|section|article"
    "|header|footer|blockquote|pre|main|nav|aside|figure|figcaption|details|summary"
)
_INLINE_TAG_NAMES = (
    "span|strong|em|b|i|u|a|font|mark|small|ins|del|sub|sup|abbr|cite|q|kbd|samp|var|time|data"
)
_TD_TH_TAG_RE = re.compile(r"</?(?:td|th)\b[^<>\n]*>", re.IGNORECASE)
_BLOCK_TAG_RE = re.compile(rf"</?(?:{_BLOCK_TAG_NAMES})\b[^<>\n]*>", re.IGNORECASE)
_INLINE_TAG_RE = re.compile(rf"</?(?:{_INLINE_TAG_NAMES})\b[^<>\n]*>", re.IGNORECASE)
HTML_TAG_RE = re.compile(
    rf"</?(?:{_BLOCK_TAG_NAMES}|{_INLINE_TAG_NAMES})\b[^<>\n]*>",
    re.IGNORECASE,
)
HTML_ENTITY_RE = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[a-zA-Z][a-zA-Z0-9]+);")
CONTEXT_CHARS = 80
MERGE_GAP = 20
MAX_SNIPPETS = 8
MAX_HTML_SAMPLES = 6
LOG_LIMIT = 2
READ_ONLY_LINE = "read only: nothing was changed"


def _one_line(value: str | None) -> str:
    return " ".join(str(value).splitlines()) if value is not None else ""


def _open_ids(conn: sqlite3.Connection, now: str) -> set[int]:
    rule, params = open_clause(now)
    return {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {rule}", params)}


def _status(row: sqlite3.Row, open_ids: set[int]) -> str:
    if row["duplicate_of"] is not None:
        return f"retired into #{row['duplicate_of']}"
    return "open" if row["id"] in open_ids else "closed"


def _html_report(text: str) -> tuple[bool, str]:
    tags = HTML_TAG_RE.findall(text)
    entities = HTML_ENTITY_RE.findall(text)
    has_any = bool(tags or entities or has_tag(text) or looks_like_markup(text))
    if not has_any:
        return False, "no"
    parts = [
        f"tags={len(tags)}",
        f"entities={len(entities)}",
        f"has_tag={has_tag(text)}",
        f"looks_like_markup={looks_like_markup(text)}",
    ]
    samples = list(dict.fromkeys([*tags, *entities]))[:MAX_HTML_SAMPLES]
    if samples:
        parts.append(f"samples={samples}")
    return True, "yes (" + ", ".join(parts) + ")"


def strip_html_diagnostic(text: str) -> str:
    """Strip allowlisted HTML tags (no _SKIP deletion) and unescape entities once."""
    cleaned = _TD_TH_TAG_RE.sub(" ", text)
    did_parse = looks_like_markup(cleaned)
    cleaned = clean_posting_text(cleaned)
    if has_tag(cleaned):
        cleaned = html_to_text(cleaned)
        did_parse = True
    if not did_parse:
        cleaned = html.unescape(cleaned)
    block_stripped = _BLOCK_TAG_RE.sub(" ", cleaned)
    if block_stripped != cleaned:
        cleaned = re.sub(r"[ \t]+", " ", block_stripped).strip()
    cleaned = _INLINE_TAG_RE.sub("", cleaned)
    return cleaned


def german_snippets(text: str) -> tuple[list[str], int]:
    """Return merged context snippets matching GERMAN_RE and total match count."""
    matches = list(GERMAN_RE.finditer(text))
    if not matches:
        return [], 0
    spans: list[tuple[int, int]] = []
    for m in matches:
        start = max(0, m.start() - CONTEXT_CHARS)
        end = min(len(text), m.end() + CONTEXT_CHARS)
        if spans and start <= spans[-1][1] + MERGE_GAP:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
    out: list[str] = []
    for start, end in spans[:MAX_SNIPPETS]:
        chunk = " ".join(text[start:end].split())
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(text) else ""
        out.append(f"{prefix}{chunk}{suffix}")
    return out, len(spans)


def _parse_raw_output(raw: str | None) -> tuple[dict | None, str | None]:
    """Parse `extraction_log.raw_output` JSON; return `(data, error)`."""
    if raw is None or not str(raw).strip():
        return None, "missing/empty raw_output"
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        return None, f"malformed JSON: {exc}"
    if not isinstance(parsed, dict):
        return None, f"raw_output is {type(parsed).__name__}, expected JSON object"
    return parsed, None


def _fmt_german(g) -> str:
    if g.requirement is None:
        return "None (not mentioned)"
    return f"requirement={g.requirement!r}, basis={g.basis!r}, signal={g.signal!r}"


def classify_german(
    job_row: sqlite3.Row | None,
    latest_parsed: dict | None,
    has_log: bool,
    ext_in: str,
    stripped_ext_in: str,
    desc_has_html: bool,
    input_matches: bool | None = None,
) -> tuple[str, str]:
    """Classify why a job is or is not stored as requiring German."""
    if job_row is None:
        return "missing_job", "job row not in database"
    if job_row["german"] == "required":
        return "already_required", f"stored german='required' (basis={job_row['german_basis']!r})"
    if not has_log:
        return "no_log", "no extraction_log rows for this job"
    if latest_parsed is None:
        return (
            "invalid_log",
            "latest extraction_log raw_output is missing, malformed, or not a dict",
        )

    raw_req = latest_parsed.get("german")
    raw_basis = latest_parsed.get("german_basis")
    raw_signal = latest_parsed.get("german_signal")

    if input_matches is False:
        if raw_req in REQUIREMENT_LEVELS and raw_basis == "stated":
            if parse_german(latest_parsed, ext_in).requirement is not None:
                note = "old signal matches current extraction_input"
            elif (
                desc_has_html
                and parse_german(latest_parsed, stripped_ext_in).requirement is not None
            ):
                note = "old signal matches HTML-stripped current text"
            else:
                note = "old signal does not match current text"
            return (
                "input_changed_since_log",
                f"latest log input_sha256 differs from current extraction_input; "
                f"raw german={raw_req!r} ({note})",
            )
        return (
            "input_changed_since_log",
            f"latest log input_sha256 differs from current extraction_input; "
            f"raw german={raw_req!r}, basis={raw_basis!r}",
        )

    if raw_req not in REQUIREMENT_LEVELS:
        if job_row["german"] == "nice_to_have":
            return (
                "already_nice_to_have",
                f"stored german='nice_to_have'; latest log german={raw_req!r}",
            )
        return "model_returned_not_mentioned", f"latest log german={raw_req!r}"

    if raw_basis != "stated":
        return (
            "non_stated_basis",
            f"latest log german={raw_req!r} with german_basis={raw_basis!r} != 'stated'",
        )

    parsed_ext = parse_german(latest_parsed, ext_in)
    if parsed_ext.requirement is not None:
        if job_row["german"] == "nice_to_have" and parsed_ext.requirement == "nice_to_have":
            return "already_nice_to_have", "stored german='nice_to_have' matches latest log"
        return (
            "log_passes_but_not_stored",
            f"latest log parses as {parsed_ext.requirement!r} on current extraction_input, "
            f"but stored german={job_row['german']!r}",
        )

    if desc_has_html and parse_german(latest_parsed, stripped_ext_in).requirement is not None:
        return (
            "quote_check_dropped_html",
            "signal dropped on raw extraction_input, but matches after HTML/entity stripping",
        )

    if not isinstance(raw_signal, str) or not raw_signal.strip():
        return "quote_check_dropped_other", "german_signal is empty or non-string"
    return (
        "quote_check_dropped_other",
        "german_signal not found verbatim in raw or HTML-stripped text",
    )


def _fetch_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, company, title, description_text, extracted_version, read_version,"
        " duplicate_of, german, german_basis, german_signal"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def _fetch_logs(conn: sqlite3.Connection, job_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, created_at, extractor_version, model, raw_output, input_sha256"
        " FROM extraction_log"
        " WHERE job_id = ?"
        " ORDER BY id DESC"
        " LIMIT ?",
        (job_id, LOG_LIMIT),
    ).fetchall()


def inspect_job(conn: sqlite3.Connection, job_id: int, open_ids: set[int]) -> list[str]:
    row = _fetch_job(conn, job_id)
    if row is None:
        cause, detail = classify_german(None, None, False, "", "", False)
        return [
            f"== #{job_id}: not in the database",
            f"  root_cause: {cause} ({detail})",
        ]

    title = row["title"]
    desc = row["description_text"] or ""
    status = _status(row, open_ids)
    desc_has_html, html_summary = _html_report(desc)
    ext_in = extraction_input(title, desc)
    ext_sha = hashlib.sha256(ext_in.encode("utf-8")).hexdigest()
    stripped_desc = strip_html_diagnostic(desc)
    stripped_ext_in = extraction_input(title, stripped_desc)

    lines = [
        f"== #{row['id']}: {_one_line(row['company'])} · {_one_line(title)} [{status}]",
        f"  extracted_version: {row['extracted_version']!r} · read_version: {row['read_version']!r}",
        f"  stored german: {row['german']!r} · german_basis: {row['german_basis']!r}"
        f" · german_signal: {row['german_signal']!r}",
        f"  description_text has HTML/entities: {html_summary}",
    ]

    snippets, total_snippets = german_snippets(desc)
    if snippets:
        suffix = (
            f" ({len(snippets)} shown of {total_snippets})"
            if total_snippets > len(snippets)
            else ""
        )
        lines.append(f"  german snippets{suffix}:")
        for s in snippets:
            lines.append(f"    | {s}")
    else:
        lines.append("  german snippets: (none matched)")

    logs = _fetch_logs(conn, job_id)
    if not logs:
        lines.append("  extraction_log: (none)")
        cause, detail = classify_german(row, None, False, ext_in, stripped_ext_in, desc_has_html)
        lines.append(f"  root_cause: {cause} ({detail})")
        return lines

    latest_parsed: dict | None = None
    latest_input_matches: bool | None = None
    for idx, log in enumerate(logs):
        log_sha = log["input_sha256"]
        if not log_sha:
            input_matches = None
            sha_match = "(missing)"
        elif log_sha == ext_sha:
            input_matches = True
            sha_match = "matches current extraction_input"
        else:
            input_matches = False
            sha_match = f"MISMATCH (log={log_sha[:12]}… vs current={ext_sha[:12]}…)"
        if idx == 0:
            latest_input_matches = input_matches
        lines.append(
            f"  log #{log['id']} ({log['created_at']}) model={log['model']!r}"
            f" extractor_version={log['extractor_version']!r} input_sha256={sha_match}"
        )
        data, err = _parse_raw_output(log["raw_output"])
        if idx == 0:
            latest_parsed = data
        if err is not None:
            lines.append(f"    raw german: ({err})")
            continue
        assert data is not None
        raw_signal = data.get("german_signal")
        lines.append(
            f"    raw german: german={data.get('german')!r}"
            f" german_basis={data.get('german_basis')!r}"
            f" german_signal={raw_signal!r}"
        )
        if idx == 0:
            lines.append(
                f"    _quoted(extraction_input): {_quoted(raw_signal, ext_in)!r}"
                f" | _quoted(description_text): {_quoted(raw_signal, desc)!r}"
                f" | _quoted(stripped_text): {_quoted(raw_signal, stripped_desc)!r}"
            )
            lines.append(
                f"    parse_german(extraction_input): {_fmt_german(parse_german(data, ext_in))}"
            )
            lines.append(
                f"    parse_german(description_text): {_fmt_german(parse_german(data, desc))}"
            )
            lines.append(
                f"    parse_german(stripped_text):    {_fmt_german(parse_german(data, stripped_desc))}"
            )
            if stripped_ext_in != stripped_desc:
                lines.append(
                    f"    parse_german(stripped_ext_in):  {_fmt_german(parse_german(data, stripped_ext_in))}"
                )

    cause, detail = classify_german(
        row,
        latest_parsed,
        True,
        ext_in,
        stripped_ext_in,
        desc_has_html,
        input_matches=latest_input_matches,
    )
    lines.append(f"  root_cause: {cause} ({detail})")
    return lines


def report(conn: sqlite3.Connection, job_ids: tuple[int, ...] | list[int], now: str) -> list[str]:
    open_ids = _open_ids(conn, now)
    lines = [
        f"HIR-888 German diagnostic (read-only, as of {now})",
        f"target ids: {', '.join(map(str, job_ids))}",
        "",
    ]
    for job_id in job_ids:
        lines.extend(inspect_job(conn, job_id, open_ids))
        lines.append("")
    lines.append(READ_ONLY_LINE)
    return lines


def _parse_ids(args: argparse.Namespace) -> list[int]:
    if args.ids is not None:
        out: list[int] = []
        for token in args.ids:
            for part in token.split(","):
                part = part.strip()
                if part:
                    out.append(int(part))
        if not out:
            raise ValueError("no job ids given in --ids")
        return out
    if args.pos_ids:
        return list(args.pos_ids)
    return list(TARGET_IDS)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--db",
        default=None,
        help="path to SQLite database (default: $HIRING_RADAR_DB or data/hiring-radar.db)",
    )
    ap.add_argument(
        "--ids",
        nargs="+",
        default=None,
        help="job ids to inspect (space- or comma-separated; default: 1178 1680 4624 4622)",
    )
    ap.add_argument("pos_ids", nargs="*", type=int, help=argparse.SUPPRESS)
    ap.add_argument("--apply", action="store_true", help="read-only no-op; writes nothing")
    args = ap.parse_args(argv)
    if args.apply:
        print(READ_ONLY_LINE)
        return 0
    try:
        job_ids = _parse_ids(args)
    except ValueError as exc:
        print(f"invalid job id: {exc}")
        return 2
    path = args.db or os.environ.get("HIRING_RADAR_DB") or "data/hiring-radar.db"
    if not Path(path).exists():
        print(f"no database at {path}; nothing read")
        return 2
    conn = db.connect_readonly(path)
    try:
        for line in report(conn, job_ids, now_iso()):
            print(line)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
