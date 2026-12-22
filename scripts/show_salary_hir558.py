"""Print the stored salary of six US jobs beside the pay lines of their postings (HIR-558).

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574) without apply:
the workflow runs it on a copy of the live database and posts what it prints on the
ticket. It is a repair script only in name, because that workflow is the one read-only
way into the live data from a session with no server access.

Does: for jobs 1138, 614, 605, 1621, 597 and 428 (or the ids given), print the job's
company, title and city, the salary its facts row holds (min, max, currency, period, the
quote it was read from, and which reading wrote it), and every line of the posting, as
the site shows it, that holds a money figure.

Does NOT: write anything, with or without --apply (which is accepted only because the
workflow requires a dry-run switch, and changes nothing), call a model, or judge the
figures: comparing them with the posting is the ticket's job.

Safe to run any number of times. Nothing to undo.

    uv run python scripts/show_salary_hir558.py
    uv run python scripts/show_salary_hir558.py 597 428
"""

import argparse
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402
from app.html_text import clean_posting_text  # noqa: E402

JOBS = (1138, 614, 605, 1621, 597, 428)
# A money figure: a currency sign or code beside digits, or digits with a k ("180k").
MONEY = re.compile(
    r"[$€£]\s?\d[\d.,]*(?:\s?[kK]\b)?"
    r"|\b(?:USD|EUR|GBP)\s?\d[\d.,]*(?:\s?[kK]\b)?"
    r"|\d[\d.,]*(?:\s?[kK])?\s?(?:[$€£]|\b(?:USD|EUR|GBP)\b)"
    r"|\b\d{2,3}(?:[.,]\d)?\s?[kK]\b"
)
LINE_MAX = 400
LABEL_MAX = 40


def _clip(line: str, matches: list[re.Match]) -> str:
    """Keep at most LINE_MAX characters of `line`, always including the matched figure(s)."""
    if len(line) <= LINE_MAX:
        return line
    first_start = matches[0].start()
    last_end = matches[-1].end()
    span_end = last_end if last_end - first_start <= LINE_MAX - 2 else matches[0].end()
    if span_end <= LINE_MAX - 1:
        return line[: LINE_MAX - 1] + "…"
    budget = LINE_MAX - 2
    start = max(0, min(first_start - (budget - (span_end - first_start)) // 2, len(line) - budget))
    end = min(len(line), start + budget)
    if end < span_end:
        start = max(0, span_end - budget)
        end = span_end
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(line) else ""
    return prefix + line[start:end] + suffix


def _is_label(line: str) -> bool:
    """True when `line` is a short standalone heading/level label (e.g. 'I4', 'Annual Salary:')."""
    return (
        bool(line)
        and len(line) <= LABEL_MAX
        and not MONEY.search(line)
        and not line.endswith((".", "!", "?"))
    )


def pay_lines(text: str) -> list[str]:
    """The posting's lines that hold a money figure, each cut to LINE_MAX characters around
    the matched figure(s), prefixed with any short standalone label on the line above."""
    raw_lines = [" ".join(line.split()) for line in clean_posting_text(text or "").splitlines()]
    non_empty = [line for line in raw_lines if line]
    out = []
    for i, line in enumerate(non_empty):
        matches = list(MONEY.finditer(line))
        if not matches:
            continue
        clipped = _clip(line, matches)
        if i > 0 and _is_label(non_empty[i - 1]):
            label = non_empty[i - 1]
            sep = " " if label.endswith(":") else ": "
            joined = f"{label}{sep}{clipped}"
            clipped = joined if len(joined) <= LINE_MAX else clipped
        out.append(clipped)
    return out


def report(conn, job_id: int) -> list[str]:
    job = conn.execute(
        "SELECT company, title, city, description_text FROM job WHERE id = ?", (job_id,)
    ).fetchone()
    if job is None:
        return [f"job {job_id}: no such job"]
    lines = [f"job {job_id}: {job['title']} at {job['company']} ({job['city'] or 'no city'})"]
    f = conn.execute(
        "SELECT salary_min, salary_max, salary_currency, salary_period, salary_signal,"
        " model, facts_version, read_at FROM job_facts WHERE job_id = ?",
        (job_id,),
    ).fetchone()
    if f is None:
        lines.append("  stored salary: no facts reading yet")
    elif f["salary_min"] is None and f["salary_max"] is None:
        lines.append(f"  stored salary: none (read by {f['model']} at {f['read_at']})")
    else:
        lines.append(
            f"  stored salary: {f['salary_min']} - {f['salary_max']} {f['salary_currency']}"
            f" per {f['salary_period']} (read by {f['model']} at {f['read_at']},"
            f" version {f['facts_version']})"
        )
        lines.append(f"  quote: {f['salary_signal']!r}")
    found = pay_lines(job["description_text"])
    lines.append(f"  posting lines with money: {len(found)}")
    lines += [f"    | {line}" for line in found]
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", type=int, help="job ids (default: the ticket's six)")
    ap.add_argument("--apply", action="store_true", help="accepted and ignored: writes nothing")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    for job_id in args.ids or JOBS:
        print("\n".join(report(conn, job_id)))
        print()
    conn.rollback()
    print("read only: nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
