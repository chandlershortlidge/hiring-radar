"""Inspect why open HIR-1144 jobs show no degree (read-only via the repair workflow).

Why: HIR-1144 tracks ~26 open jobs that appear to require a degree yet show no stored
degree (plus Dec 19 audit items #4624 missing degree and #4568 false or_equivalent=true).
Before changing `app/extract.py` or re-reading jobs, we need the live database's stored
degree columns, the latest `extraction_log.raw_output`, and whether `parse_degree` /
`_quoted` dropped the degree due to HTML markup/entities, smart quotes/punctuation,
paraphrasing, or the model returning null.

Does: opens the database read-only (`db.connect_readonly`, `mode=ro`), prints a detailed
diagnostic block for the 7 ticket jobs + 2 Dec 19 audit jobs, prints a compact one-line
summary for each of the 19 extra IDs from HIR-1144 Agent notes, and prints an overall
root-cause tally across all 28 IDs.

Does NOT: write to the database, call a model or external API, or delete any row. The
`--apply` switch exists only because `.github/workflows/repair.yml` requires one
(`scripts/repair_guard.py`); with `--apply` it prints `"read only: nothing was changed"`
and exits 0 without modifying anything.

    HIRING_RADAR_DB=/path/to/copy.db uv run python scripts/show_degree_hir1144.py
    uv run python scripts/show_degree_hir1144.py --db /path/to/copy.db
"""

import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.extract import (  # noqa: E402
    DEGREE_LEVELS,
    REQUIREMENT_LEVELS,
    _quoted,
    extraction_input,
    parse_degree,
)
from app.html_text import has_tag, html_to_text, looks_like_markup  # noqa: E402
from app.ingest import now_iso  # noqa: E402
from app.queries import open_clause  # noqa: E402

DETAIL_IDS = (4523, 4526, 3946, 3735, 3266, 3764, 2999, 4624, 4568)
EXTRA_IDS = (
    3868,
    3839,
    3819,
    3717,
    3660,
    3547,
    3277,
    2819,
    2682,
    2587,
    2010,
    1855,
    1839,
    1613,
    1382,
    893,
    826,
    739,
    620,
)
ALL_IDS = DETAIL_IDS + EXTRA_IDS

DEGREE_RE = re.compile(
    r"bachelor|master|ph\.?d|degree|studium|b\.?sc|m\.?sc|informatik|hochschul"
    r"|abschluss|equivalent|vergleichbar",
    re.IGNORECASE,
)
SMART_CHARS = ("’", "‘", "“", "”")
_PUNCT_TRANS = str.maketrans(
    {
        "’": "'",
        "‘": "'",
        "ʼ": "'",
        "′": "'",
        "`": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "«": '"',
        "»": '"',
        "″": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        "\u00a0": " ",
        "\u202f": " ",
        "\u200b": "",
        "\xad": "",
    }
)

SNIPPET_CONTEXT = 55
MAX_SNIPPETS = 5
MAX_SNIPPET_CHARS = 180
NO_CHANGE_MSG = "read only: nothing was changed"


def _open_ids(conn: sqlite3.Connection, now: str) -> set[int]:
    rule, params = open_clause(now)
    return {r[0] for r in conn.execute(f"SELECT j.id FROM job j WHERE {rule}", params)}


def _fetch_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, company, title, description_text, extracted_version, read_version,"
        " duplicate_of, degree, degree_requirement, degree_or_equivalent, degree_signal"
        " FROM job WHERE id = ?",
        (job_id,),
    ).fetchone()


def _fetch_logs(conn: sqlite3.Connection, job_id: int, limit: int = 2) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, extractor_version, taxonomy_version, model, created_at,"
        " raw_output, input_sha256"
        " FROM extraction_log WHERE job_id = ? ORDER BY id DESC LIMIT ?",
        (job_id, limit),
    ).fetchall()


def _job_state(row: sqlite3.Row, open_ids: set[int]) -> str:
    if row["duplicate_of"] is not None:
        return f"retired into #{row['duplicate_of']}"
    return "open" if row["id"] in open_ids else "closed"


def _parse_raw_output(raw_output: str | None) -> tuple[dict | None, str | None]:
    if raw_output is None or not str(raw_output).strip():
        return None, "missing raw_output"
    try:
        parsed = json.loads(raw_output)
    except (json.JSONDecodeError, TypeError) as exc:
        return None, f"malformed JSON ({exc.__class__.__name__})"
    if not isinstance(parsed, dict):
        return None, f"raw_output is {type(parsed).__name__}, not object"
    return parsed, None


def _has_html_or_entity(text: str | None) -> bool:
    if not text:
        return False
    return has_tag(text) or looks_like_markup(text) or html.unescape(text) != text


def _strip_html_diag(text: str) -> str:
    out = text
    for _ in range(2):
        nxt = html_to_text(out)
        if nxt == out:
            break
        out = nxt
    return out


def _norm_punct(text: str) -> str:
    return text.translate(_PUNCT_TRANS)


def _smart_chars_in(text: str | None) -> list[str]:
    if not text:
        return []
    return [ch for ch in SMART_CHARS if ch in text]


def _degree_snippets(text: str | None, limit: int = MAX_SNIPPETS) -> tuple[list[str], int]:
    flat = re.sub(r"\s+", " ", text or "").strip()
    if not flat:
        return [], 0
    spans: list[list[int]] = []
    for m in DEGREE_RE.finditer(flat):
        start = max(0, m.start() - SNIPPET_CONTEXT)
        end = min(len(flat), m.end() + SNIPPET_CONTEXT)
        if spans and start <= spans[-1][1] + 10:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    snippets: list[str] = []
    for start, end in spans[:limit]:
        piece = flat[start:end]
        if len(piece) > MAX_SNIPPET_CHARS:
            piece = piece[:MAX_SNIPPET_CHARS]
            end = start + MAX_SNIPPET_CHARS
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(flat) else ""
        snippets.append(f"{prefix}{piece}{suffix}")
    return snippets, len(spans)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _diagnose_job(row: sqlite3.Row | None, logs: list[sqlite3.Row]) -> dict:
    if row is None:
        return {"category": "missing_job", "hint": "job not in database"}

    desc = row["description_text"] or ""
    jd_text = extraction_input(row["title"], desc)
    latest = logs[0] if logs else None

    result: dict = {
        "category": "",
        "hint": "",
        "jd_text": jd_text,
        "raw_data": None,
        "raw_error": None,
        "live_parsed": None,
        "live_quote": None,
        "html_quote": None,
        "punct_quote": None,
        "both_quote": None,
        "sha_match": None,
    }

    if latest is not None:
        stored_sha = latest["input_sha256"]
        if stored_sha:
            result["sha_match"] = _sha256(jd_text) == stored_sha
        raw_data, raw_error = _parse_raw_output(latest["raw_output"])
        result["raw_data"] = raw_data
        result["raw_error"] = raw_error
        if raw_data is not None:
            raw_signal = raw_data.get("degree_signal")
            live_parsed = parse_degree(raw_data, jd_text)
            live_quote = _quoted(raw_signal, jd_text)
            result["live_parsed"] = live_parsed
            result["live_quote"] = live_quote

            if isinstance(raw_signal, str) and raw_signal.strip() and live_quote is None:
                clean_jd = extraction_input(row["title"], _strip_html_diag(desc))
                clean_sig = _strip_html_diag(raw_signal)
                result["html_quote"] = _quoted(clean_sig, clean_jd)
                result["punct_quote"] = _quoted(_norm_punct(raw_signal), _norm_punct(jd_text))
                result["both_quote"] = _quoted(_norm_punct(clean_sig), _norm_punct(clean_jd))

    if row["degree"] is not None:
        result["category"] = "already_has_degree"
        result["hint"] = (
            f"stored={row['degree']}/{row['degree_requirement']}"
            f" or_equiv={bool(row['degree_or_equivalent'])}"
        )
        return result

    if latest is None:
        result["category"] = "no_log"
        result["hint"] = "no extraction_log row"
        return result

    if result["raw_data"] is None:
        result["category"] = "bad_log_json"
        result["hint"] = result["raw_error"] or "unreadable raw_output"
        return result

    data = result["raw_data"]
    raw_level = data.get("degree")
    raw_req = data.get("degree_requirement")
    raw_signal = data.get("degree_signal")
    live_parsed = result["live_parsed"]

    if raw_level is None:
        result["category"] = "model_returned_null"
        result["hint"] = "model returned degree=null"
        return result

    if live_parsed is not None and live_parsed.level is not None:
        result["category"] = "reparse_passes_now"
        result["hint"] = "current parse_degree accepts logged raw_output while job.degree is NULL"
        return result

    if raw_level not in DEGREE_LEVELS or raw_req not in REQUIREMENT_LEVELS:
        result["category"] = "quote_check_dropped_other"
        result["hint"] = f"invalid/missing degree={raw_level!r} or degree_requirement={raw_req!r}"
        return result

    if not isinstance(raw_signal, str) or not raw_signal.strip():
        result["category"] = "quote_check_dropped_other"
        result["hint"] = "raw degree_signal is empty/null"
        return result

    has_html = _has_html_or_entity(jd_text) or _has_html_or_entity(raw_signal)
    if has_html and result["html_quote"] is not None:
        result["category"] = "quote_check_dropped_html"
        result["hint"] = "matches after HTML tag/entity stripping"
    elif result["punct_quote"] is not None:
        result["category"] = "quote_check_dropped_punctuation"
        result["hint"] = "matches after quote/apostrophe/punctuation normalization"
    elif has_html and result["both_quote"] is not None:
        result["category"] = "quote_check_dropped_html"
        result["hint"] = "matches after HTML stripping + punctuation normalization"
    else:
        result["category"] = "quote_check_dropped_other"
        suffix = " (input_sha256 mismatch)" if result["sha_match"] is False else ""
        result["hint"] = f"signal not found even after HTML+punct normalization{suffix}"
    return result


def _fmt_raw_degree(data: dict | None, error: str | None) -> str:
    if data is None:
        return f"ERROR ({error})"
    return (
        f"degree={data.get('degree')!r}"
        f" req={data.get('degree_requirement')!r}"
        f" or_equiv={data.get('degree_or_equivalent')!r}"
        f" signal={data.get('degree_signal')!r}"
    )


def _format_detail(
    jid: int, row: sqlite3.Row | None, logs: list[sqlite3.Row], diag: dict, open_ids: set[int]
) -> list[str]:
    if row is None:
        return [f"== #{jid}: missing_job (not in database)"]

    desc = row["description_text"] or ""
    state = _job_state(row, open_ids)
    smart = _smart_chars_in(desc)
    has_markup = looks_like_markup(desc)
    has_html_tag = has_tag(desc)
    has_entity = html.unescape(desc) != desc
    snippets, total_snippets = _degree_snippets(desc)

    lines = [
        f"== #{jid}: {row['company']} · {row['title']} [{state}] => {diag['category']}",
        f"  versions: extracted={row['extracted_version']!r} read={row['read_version']!r}",
        f"  stored: degree={row['degree']!r} req={row['degree_requirement']!r}"
        f" or_equiv={row['degree_or_equivalent']!r} signal={row['degree_signal']!r}",
        f"  text flags: len={len(desc)} html_tag={has_html_tag} markup={has_markup}"
        f" entity={has_entity} smart_quotes={smart or 'none'}",
    ]
    if snippets:
        note = (
            f" ({len(snippets)}/{total_snippets} shown)"
            if total_snippets > len(snippets)
            else f" ({total_snippets})"
        )
        lines.append(f"  degree snippets{note}:")
        for s in snippets:
            lines.append(f"    | {s}")
    else:
        lines.append("  degree snippets (0): (none matched)")

    if not logs:
        lines.append("  log: (none)")
    else:
        latest = logs[0]
        sha_note = ""
        if diag["sha_match"] is not None:
            sha_note = f" sha_match={diag['sha_match']}"
        lines.append(
            f"  log #{latest['id']} ({latest['created_at']} model={latest['model']}"
            f" ext={latest['extractor_version']!r} tax={latest['taxonomy_version']}{sha_note}):"
        )
        lines.append(f"    raw: {_fmt_raw_degree(diag['raw_data'], diag['raw_error'])}")
        if diag["raw_data"] is not None:
            lp = diag["live_parsed"]
            lines.append(
                f"    recheck: live_quote={'ok' if diag['live_quote'] else 'FAIL'}"
                f" parse_degree={lp.level!r}/{lp.requirement!r} or_equiv={lp.or_equivalent}"
            )
            if diag["live_quote"] is None and diag["raw_data"].get("degree_signal"):
                lines.append(
                    f"    diag hints: html={'ok' if diag['html_quote'] else 'no'}"
                    f" punct={'ok' if diag['punct_quote'] else 'no'}"
                    f" html+punct={'ok' if diag['both_quote'] else 'no'}"
                )
        if len(logs) > 1:
            prev = logs[1]
            prev_data, prev_err = _parse_raw_output(prev["raw_output"])
            lines.append(
                f"  prev log #{prev['id']} ({prev['created_at']} ext={prev['extractor_version']!r}):"
                f" {_fmt_raw_degree(prev_data, prev_err)}"
            )
    lines.append(f"  verdict: {diag['category']} — {diag['hint']}")
    return lines


def _format_compact(
    jid: int, row: sqlite3.Row | None, logs: list[sqlite3.Row], diag: dict, open_ids: set[int]
) -> str:
    if row is None:
        return f"- #{jid} [missing] missing_job"
    state = _job_state(row, open_ids)
    raw = diag["raw_data"]
    raw_deg = (
        f"{raw.get('degree')!r}"
        if isinstance(raw, dict)
        else (f"err:{diag['raw_error']}" if logs else "no_log")
    )
    title = (row["title"] or "")[:45]
    company = (row["company"] or "")[:24]
    return (
        f"- #{jid} [{state}] {diag['category']} · stored={row['degree']!r}"
        f" raw={raw_deg} · {company} · {title}"
    )


def report(conn: sqlite3.Connection, now: str) -> list[str]:
    open_ids = _open_ids(conn, now)
    tally: Counter[str] = Counter()
    lines = [
        f"HIR-1144 degree diagnostic (read-only, as of {now})",
        f"detailed ids ({len(DETAIL_IDS)}): {', '.join(map(str, DETAIL_IDS))}",
        f"extra ids ({len(EXTRA_IDS)}): {', '.join(map(str, EXTRA_IDS))}",
        "",
        "=== Detailed inspection ===",
    ]
    for jid in DETAIL_IDS:
        row = _fetch_job(conn, jid)
        logs = _fetch_logs(conn, jid, limit=2) if row is not None else []
        diag = _diagnose_job(row, logs)
        tally[diag["category"]] += 1
        lines.extend(_format_detail(jid, row, logs, diag, open_ids))
        lines.append("")

    lines.append(f"=== Extra IDs summary ({len(EXTRA_IDS)}) ===")
    for jid in EXTRA_IDS:
        row = _fetch_job(conn, jid)
        logs = _fetch_logs(conn, jid, limit=1) if row is not None else []
        diag = _diagnose_job(row, logs)
        tally[diag["category"]] += 1
        lines.append(_format_compact(jid, row, logs, diag, open_ids))

    lines.append("")
    lines.append(f"=== Root-cause tally (all {len(ALL_IDS)} IDs) ===")
    for category, count in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"  {category}: {count}")
    lines.append("")
    lines.append(NO_CHANGE_MSG)
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--db",
        default=os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"),
        help="path to SQLite database (default: $HIRING_RADAR_DB or data/hiring-radar.db)",
    )
    ap.add_argument("--apply", action="store_true", help="read-only no-op; see the docstring")
    args = ap.parse_args(argv)
    if args.apply:
        print(NO_CHANGE_MSG)
        return 0
    if not Path(args.db).exists():
        print(f"no database at {args.db}; nothing read")
        return 2
    conn = db.connect_readonly(args.db)
    try:
        for line in report(conn, now_iso()):
            print(line)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
