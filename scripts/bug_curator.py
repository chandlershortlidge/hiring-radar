"""The bug-memory curator (HIR-1043): one confirmed case in, one small playbook change out.

Case files (`bug-memory/cases/`) are a log. The bug hunter gets better only when their
lessons are distilled into short rules it reads, and only if each rule is shown to help.
This script is the curator's three steps; the reviewer and the bug hunter never write to
the bug memory.

    python3 scripts/bug_curator.py propose bug-memory/cases/<case>.md            # print the change
    python3 scripts/bug_curator.py propose bug-memory/cases/<case>.md --write    # make it
    uv run python scripts/bug_curator.py judge HIR-814 --with 'cur-814-r*' --without 'base-814-r*'
    python3 scripts/bug_curator.py digest --days 7

**propose** makes the smallest change that carries the case's lesson, never a rewrite
(the incremental-update idea of ACE, arXiv 2510.04618: small structured deltas, so detail
is not lost over time). Cases with the same `category` are the same pattern and share one
rule, `playbook/by-category/<category>.md`, which names every case behind it:

* `new`: no rule for the category yet; one is created from the case's signal.
* `add`: the rule exists; the case's id joins its list, one signal line and one "does not
  apply" line are appended, and when the bug merged after the day the rule was written
  (`since`), `escaped` goes up by one (a bug that got through despite the rule).
* `none`: the case is already in the rule.

Each rule keeps three counters: `fired` (reviews that loaded it), `accepted` (findings it
led to that were upheld) and `escaped`. Only `escaped` is set here; the other two come
from the review records, in a later ticket.

**judge** is the gate. It reads replay results the existing reviewer replay already
produces (`scripts/review_eval/run.py`, HIR-1040; no second replay): repeats of the same
cases with the proposed rule (`--with`, run from the curator's branch) and without it
(`--without`, run from main). With `--memory`, a replayed change never sees its own case
files, so the rule is tested without the answer beside it. The change is kept only when:

1. the rule's case is caught for the right reason (the grader says the review names that
   bug and stopped the merge for it) in at least `MIN_CATCH_SHARE` of the repeats;
2. the clean changes are not sent back for false defects more often than without it, over
   all repeats together (the report also scales this to the live mix of clean to buggy
   changes, so the reader sees what a rise would cost);
3. there are at least `MIN_REPEATS` graded repeats of each, so one lucky run cannot pass it.

A case that is not in the replay set (`scripts/review_eval/cases.json`) cannot be judged.

**digest** lists the playbook changes merged over the last days, with each rule's counters
and the commit that undoes it (`git revert <commit>`).

Calls no model. `propose --write` writes only under `bug-memory/playbook/`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEMORY = ROOT / "bug-memory"
COUNTERS = ("fired", "accepted", "escaped")
MIN_REPEATS = 3
MIN_CATCH_SHARE = 2 / 3


# --- reading -------------------------------------------------------------------------


def _split(text: str) -> tuple[list[str], list[str]]:
    """(front-matter lines, body lines) of a markdown file with `---` front matter."""
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    if not m:
        raise ValueError("no front matter")
    return m.group(1).splitlines(), m.group(2).splitlines()


def _fields(front: list[str]) -> dict[str, str]:
    out = {}
    for line in front:
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def _list(value: str) -> list[str]:
    return [x.strip().strip("'\"") for x in value.strip("[]").split(",") if x.strip()]


def _section(body: list[str], name: str) -> str:
    """A `## name` section of a case file, joined to one line."""
    text = "\n".join(body)
    m = re.search(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return " ".join(m.group(1).split()) if m else ""


def read_case(path: Path) -> dict:
    front, body = _split(path.read_text())
    f = _fields(front)
    return {
        "id": f["id"],
        "category": f["category"],
        "area": f.get("area", ""),
        "files": _list(f.get("files", "")),
        "date": path.name[:10],  # case files are named <merge-date>-<id>-<slug>.md
        "signal": _section(body, "Signal"),
        "not_for": _section(body, "Does not apply to"),
    }


def rule_path(category: str, memory: Path = MEMORY) -> Path:
    return memory / "playbook" / "by-category" / f"{category}.md"


def read_rule(path: Path) -> dict:
    f = _fields(_split(path.read_text())[0])
    return {
        "category": f.get("category", path.stem),
        "cases": _list(f.get("cases", "")),
        "areas": _list(f.get("areas", "")),
        "files": _list(f.get("files", "")),
        "since": f.get("since", ""),
        **{k: int(f.get(k, "0") or 0) for k in COUNTERS},
    }


# --- propose -------------------------------------------------------------------------


def _fmt(items: list[str]) -> str:
    return "[" + ", ".join(items) + "]"


def propose(case_path: Path, memory: Path = MEMORY, today: str | None = None) -> dict:
    """The smallest playbook change for one case: {"kind", "path", "text", "summary"}.
    `text` is the rule file as it would be after the change (None for `none`)."""
    case = read_case(case_path)
    path = rule_path(case["category"], memory)
    if not path.exists():
        text = "\n".join(
            [
                "---",
                f"category: {case['category']}",
                f"cases: {_fmt([case['id']])}",
                f"areas: {_fmt([case['area']] if case['area'] else [])}",
                f"files: {_fmt(case['files'])}",
                f"since: {today or date.today().isoformat()}",
                *(f"{k}: 0" for k in COUNTERS),
                "---",
                f"# {case['category']}",
                "",
                "One rule, distilled from the cases named above. Each line names its case.",
                "",
                "## Signals",
                f"- {case['id']}: {case['signal']}",
                "",
                "## Does not apply to",
                f"- {case['id']}: {case['not_for']}",
                "",
            ]
        )
        return {
            "kind": "new",
            "path": path,
            "text": text,
            "summary": f"{case['id']}: new rule {case['category']}",
        }
    rule = read_rule(path)
    if case["id"] in rule["cases"]:
        return {
            "kind": "none",
            "path": path,
            "text": None,
            "summary": f"{case['id']}: already in {case['category']}",
        }
    front, body = _split(path.read_text())
    # Only a bug merged strictly after the day the rule was written got through despite it.
    escaped = case["date"] > rule["since"] if rule["since"] else False
    changes = {
        "cases": _fmt(rule["cases"] + [case["id"]]),
        "areas": _fmt(rule["areas"] + [a for a in [case["area"]] if a and a not in rule["areas"]]),
        "files": _fmt(rule["files"] + [f for f in case["files"] if f not in rule["files"]]),
    }
    if escaped:
        changes["escaped"] = str(rule["escaped"] + 1)
    new_front = []
    for line in front:
        key = line.split(":", 1)[0].strip()
        new_front.append(f"{key}: {changes[key]}" if key in changes else line)
    new_body = _append_to(body, "## Signals", f"- {case['id']}: {case['signal']}")
    new_body = _append_to(new_body, "## Does not apply to", f"- {case['id']}: {case['not_for']}")
    text = "\n".join(["---", *new_front, "---", *new_body]) + "\n"
    return {
        "kind": "add",
        "path": path,
        "text": text,
        "summary": f"{case['id']}: added to {case['category']}"
        + (" (escaped +1)" if escaped else ""),
    }


def _append_to(body: list[str], heading: str, line: str) -> list[str]:
    """`body` with `line` added as the last bullet of the section under `heading`; the
    section is added at the end if the file lacks it. Nothing else moves."""
    if heading not in body:
        return [*body, "", heading, line]
    start = body.index(heading) + 1
    end = next((i for i in range(start, len(body)) if body[i].startswith("## ")), len(body))
    last = max((i for i in range(start, end) if body[i].startswith("- ")), default=start - 1)
    return [*body[: last + 1], line, *body[last + 1 :]]


# --- judge ---------------------------------------------------------------------------


def judge(ticket: str, with_runs: list[dict], without_runs: list[dict], ratio: float) -> dict:
    """Keep or reject a playbook change from replay runs in the shape of
    `scripts/review_eval/gap.read_run`: {"bugs": {ticket: outcome}, "controls": {pr:
    (sent_back, false_alarm)}}. Returns {"keep": bool, "reasons": [str], "figures": {...}}."""
    graded_with = [r for r in with_runs if ticket in r["bugs"]]
    caught = sum(r["bugs"][ticket] == "caught" for r in graded_with)

    def alarm_rate(runs: list[dict]) -> float | None:
        clean = sum(len(r["controls"]) for r in runs)
        alarms = sum(f for r in runs for _, f in r["controls"].values())
        return alarms / clean if clean else None

    fa_with, fa_without = alarm_rate(with_runs), alarm_rate(without_runs)
    reasons = []
    if len(graded_with) < MIN_REPEATS or len(without_runs) < MIN_REPEATS:
        reasons.append(
            f"too few repeats: {len(graded_with)} with the rule and {len(without_runs)} "
            f"without, {MIN_REPEATS} each needed"
        )
    elif caught / len(graded_with) < MIN_CATCH_SHARE:
        reasons.append(
            f"{ticket} caught in {caught} of {len(graded_with)} repeats with the rule, "
            f"at least {MIN_CATCH_SHARE:.0%} needed"
        )
    if fa_with is None or fa_without is None:
        reasons.append("no clean changes graded in one of the two versions")
    elif fa_with > fa_without:
        reasons.append(
            f"more false alarms on clean changes: {fa_with:.0%} with the rule against "
            f"{fa_without:.0%} without, about {(fa_with - fa_without) * ratio:.1f} more false "
            "send-backs per buggy change at the live mix"
        )
    return {
        "keep": not reasons,
        "reasons": reasons,
        "figures": {
            "repeats_with": len(graded_with),
            "repeats_without": len(without_runs),
            "caught_with": caught,
            "false_alarm_rate_with": fa_with,
            "false_alarm_rate_without": fa_without,
            "live_ratio": ratio,
        },
    }


def _judge_cli(ticket: str, with_glob: str, without_glob: str) -> dict:
    sys.path.insert(0, str(ROOT))
    from scripts.review_eval import gap
    from scripts.review_eval import run as ev

    cases = ev.load_cases(None)
    if not any(b["ticket"] == ticket for c in cases for b in c.get("bugs", [])):
        return {
            "keep": False,
            "reasons": [f"{ticket} is not in the replay set, so the rule cannot be tested"],
            "figures": {},
        }
    mix = json.loads(ev.LIVE.read_text())["mix"]
    ratio = (mix["merged"] - mix["buggy"]) / mix["buggy"]

    def runs(pattern: str) -> list[dict]:
        out = [gap.read_run(ev.RESULTS / name, cases) for name in ev.arm_runs(pattern)]
        return [r for r in out if r["bugs"] or r["controls"]]

    return judge(ticket, runs(with_glob), runs(without_glob), ratio)


# --- digest --------------------------------------------------------------------------


def digest(days: int, memory: Path = MEMORY, root: Path = ROOT) -> str:
    """The playbook changes merged on main over the last `days` days, newest first."""
    rel = memory.relative_to(root) / "playbook" / "by-category"
    log = subprocess.run(
        [
            "git",
            "log",
            f"--since={days} days ago",
            "--format=%h%x09%ad%x09%s",
            "--date=short",
            "--name-only",
            "--",
            str(rel),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    lines = [f"# Bug-memory playbook: changes in the last {days} days", ""]
    rows = []
    commit = None
    for line in log.splitlines():
        if "\t" in line:
            commit = line.split("\t")
        elif line.strip().endswith(".md") and commit:
            p = root / line.strip()
            r = read_rule(p) if p.exists() else None
            counters = ", ".join(f"{k} {r[k]}" for k in COUNTERS) if r else "rule since removed"
            cases = ", ".join(r["cases"]) if r else "–"
            rows.append(
                f"| {commit[1]} | {p.stem} | {commit[2]} | {cases} | {counters} | "
                f"`git revert {commit[0]}` |"
            )
    if not rows:
        return "\n".join([*lines, "No playbook changes merged.", ""])
    return "\n".join(
        [
            *lines,
            "| Merged | Rule | Change | Cases | Counters | To undo |",
            "| -- | -- | -- | -- | -- | -- |",
            *rows,
            "",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("propose", help="the smallest playbook change for one case file")
    p.add_argument("case", type=Path)
    p.add_argument("--write", action="store_true", help="write the change")
    j = sub.add_parser("judge", help="keep or reject a change from replay results")
    j.add_argument("ticket")
    j.add_argument("--with", dest="with_", required=True, help="results folders with the rule")
    j.add_argument("--without", required=True, help="results folders without it")
    d = sub.add_parser("digest", help="the playbook changes merged lately")
    d.add_argument("--days", type=int, default=7)
    a = ap.parse_args(argv)
    if a.cmd == "propose":
        change = propose(a.case)
        print(f"{change['kind']}: {change['summary']}")
        if a.write and change["text"] is not None:
            change["path"].parent.mkdir(parents=True, exist_ok=True)
            change["path"].write_text(change["text"])
            print(f"wrote {change['path']}")
        return 0
    if a.cmd == "judge":
        result = _judge_cli(a.ticket, a.with_, a.without)
        print(json.dumps(result, indent=2))
        return 0 if result["keep"] else 1
    sys.stdout.write(digest(a.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
