"""Review runs: one permanent record per live review, and a daily summary (HIR-1037).

AGENTS.md says the reviewer decides; this module only writes down what happened, so a bug
that got through can be traced to the review that passed it. It never changes a verdict,
a label or a merge, and it calls no model.

Where the records live: the `review-runs` branch of this repository, one small JSON file
per run under `runs/<day>/`, never edited. The repository is public, so the files and the
daily summary (`summary/<day>.md`, `summary/latest.md`) can be read without logging in to
the server. A file that already exists is never overwritten: a second write of the same run
is reported as `exists` and changes nothing.

One verdict usually gets two records, one from each source below. Both are kept; whatever
reads them uses the reviewer's own when there is one (`prefer_reviewer`, HIR-1044).

A record comes from one of two places (`source`):

- `reviewer`: the reviewer wrote it when it finished, with what it was actually given
  (`inputs_seen`), its model, effort and tokens (`from-reviewer`, HIR-1044).
- `github`: built afterwards from what GitHub shows (labels, the "Review: sent back"
  comment, the pull request's files). It cannot know what the reviewer was given, so
  `inputs_seen` says so. This is what gives every run a record from day one.

`role` is `reviewer` today. The reviewer is to be split into a bug hunter and a script check
(HIR-1036): any lowercase word is accepted, so a second role needs no change here.

    python3 scripts/review_runs.py from-github --repo O/R --pr 790 --label review-passed \\
        --at 2026-12-17T20:30:00Z --remote https://x-access-token:$TOKEN@github.com/O/R.git
    python3 scripts/review_runs.py summary --day 2026-12-17 --remote ...
    python3 scripts/review_runs.py from-reviewer --file /tmp/review-790.json   # the reviewer
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRANCH = "review-runs"
BOT = [
    "-c",
    "user.name=github-actions[bot]",
    "-c",
    "user.email=41898283+github-actions[bot]@users.noreply.github.com",
]
VERDICTS = ("pass", "sent_back", "needs_chandler", "held")
LABEL_VERDICT = {
    "review-passed": "pass",
    "sent-back": "sent_back",
    "needs-chandler": "needs_chandler",
}
SENT_BACK_HEADER = "**Review: sent back**"
NEEDS_CHANDLER_HEADER = "**Review: needs Chandler**"
REQUIRED = ("id", "pr", "round", "role", "verdict", "ended_at", "source", "inputs_seen", "findings")
UNKNOWN_INPUTS = ["unknown: recorded from GitHub, not by the reviewer"]
# How the next round judged a finding sent back (HIR-1158): fixed by the author, or pushed
# back with a reason. One neither fixed nor argued is not marked: it is sent back again.
OUTCOMES = ("accepted", "rejected")
# What the reviewer reads, by record field: its instructions (with the bug hunter's) and the
# bug memory. The version is the last commit that changed them in the checkout it ran in.
VERSION_PATHS = {
    "prompt_version": (".claude/agents/reviewer.md", ".claude/agents/bug-hunter.md"),
    "playbook_version": ("bug-memory",),
}


class BadRecord(ValueError):
    pass


def validate(rec: dict) -> dict:
    """Raise BadRecord unless `rec` has what a record needs; return it unchanged."""
    for key in REQUIRED:
        if key not in rec or rec[key] in (None, ""):
            if key == "findings" and rec.get(key) == []:
                continue
            raise BadRecord(f"record lacks '{key}'")
    if not re.fullmatch(r"[a-z][a-z_]*", str(rec["role"])):
        raise BadRecord(f"role must be a lowercase word, got {rec['role']!r}")
    if rec["verdict"] not in VERDICTS:
        raise BadRecord(f"verdict must be one of {VERDICTS}, got {rec['verdict']!r}")
    if rec["source"] not in ("reviewer", "github"):
        raise BadRecord(f"source must be reviewer or github, got {rec['source']!r}")
    if not isinstance(rec["pr"], int) or not isinstance(rec["round"], int) or rec["round"] < 1:
        raise BadRecord("pr and round must be whole numbers, round from 1")
    if not isinstance(rec["inputs_seen"], list) or not rec["inputs_seen"]:
        raise BadRecord("inputs_seen must be a list: what the reviewer was given")
    for f in rec["findings"]:
        if not f.get("claim"):
            raise BadRecord("every finding needs a claim")
    marks = rec.get("previous_findings") or []
    if marks and rec["round"] < 2:
        raise BadRecord("a first round has no earlier findings to mark")
    for m in marks:
        if not m.get("claim"):
            raise BadRecord("every marked earlier finding needs its claim")
        if m.get("outcome") not in OUTCOMES:
            raise BadRecord(
                f"an earlier finding is marked one of {OUTCOMES}, got {m.get('outcome')!r}"
            )
        if m["outcome"] == "rejected" and not m.get("reason"):
            raise BadRecord("a rejected earlier finding needs the author's reason")
    return rec


def _stamp(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def record_path(rec: dict) -> str:
    """runs/<day>/pr<N>-r<round>-<role>-<verdict>-<HHMMSS>.json, from the run's end time."""
    end = _stamp(rec["ended_at"])
    return f"runs/{end:%Y-%m-%d}/pr{rec['pr']}-r{rec['round']}-{rec['role']}-{rec['verdict']}-{end:%H%M%S}.json"


def make_record(**kw) -> dict:
    """A full record: the named fields plus null for everything not known."""
    rec = {
        "pr": None,
        "round": None,
        "started_at": None,
        "ended_at": None,
        "role": "reviewer",
        "model": None,
        "effort": None,
        "limits": None,
        "prompt_version": None,
        "playbook_version": None,
        "inputs_seen": None,
        "base_commit": None,
        "diff_loc": None,
        "files": [],
        "verdict": None,
        "label": None,
        "label_refused": None,
        "duration_s": None,
        "tokens": None,
        "findings": [],
        "bug_memory": None,
        "previous_findings": [],
        "source": "reviewer",
    }
    rec.update(kw)
    if rec["started_at"] and rec["ended_at"] and rec["duration_s"] is None:
        rec["duration_s"] = int(
            (_stamp(rec["ended_at"]) - _stamp(rec["started_at"])).total_seconds()
        )
    rec["id"] = Path(record_path(rec)).stem
    return validate(rec)


def same_verdict(rec: dict) -> tuple:
    """What makes two records describe one verdict: the pull request, round, role and verdict."""
    return (rec["pr"], rec["round"], rec["role"], rec["verdict"])


def prefer_reviewer(recs: list) -> list:
    """Drop a GitHub-built record when the reviewer recorded the same verdict itself (HIR-1044).

    The workflow records every verdict from what GitHub shows; the reviewer records the same
    verdict with what it was really given. Both files stay on the branch; readers use this.
    """
    own = {same_verdict(r) for r in recs if r.get("source") == "reviewer"}
    return [r for r in recs if r.get("source") == "reviewer" or same_verdict(r) not in own]


def neighbours(day: str) -> list:
    """The day before, the day and the day after: where the two records of one verdict can be."""
    d = datetime.strptime(day, "%Y-%m-%d")
    return [f"{d + timedelta(days=n):%Y-%m-%d}" for n in (-1, 0, 1)]


PAIR_WINDOW_S = 7200  # reviewer record matches a github record at most 2 hours earlier
GITHUB_DEDUP_S = 300  # label + comment events for one verdict fire seconds apart


def _dedup_github(recs: list) -> list:
    """Collapse duplicate github records for the same (pr, round, verdict) fired within 5 minutes."""
    kept: list[tuple[dict, datetime]] = []  # (best_rec, anchor_time)
    out = []
    for r in sorted(recs, key=lambda x: _stamp(x["ended_at"])):
        if r.get("source") != "github":
            out.append(r)
            continue
        ts = _stamp(r["ended_at"])
        key = (r["pr"], r["round"], r["verdict"])
        matched = False
        for i, (best, anchor) in enumerate(kept):
            if (best["pr"], best["round"], best["verdict"]) == key and (
                ts - anchor
            ).total_seconds() <= GITHUB_DEDUP_S:
                # Later timestamp wins (comment fired after label beats stale fallback); tie-break by role/findings.
                best_rank = (
                    _stamp(best["ended_at"]),
                    best["role"] == "bug_hunter",
                    bool(best["findings"]),
                )
                cand_rank = (ts, r["role"] == "bug_hunter", bool(r["findings"]))
                kept[i] = (r if cand_rank > best_rank else best, anchor)
                matched = True
                break
        if not matched:
            kept.append((r, ts))
    return out + [dict(best, _anchor=anchor) for best, anchor in kept]


def for_day(day: str, recs: list) -> list:
    """The records that count on `day`, from records that may span the days around it.

    A verdict's two records (GitHub's at the label's time, the reviewer's shortly after,
    even past midnight) count once on the day of the earlier record (HIR-1044). Separate
    reviewer repeats of the same round on different days stay on their own day, and a
    github record is only dropped when a reviewer record actually pairs with it (HIR-1198).
    """
    deduped = _dedup_github(recs)
    github_items = [r for r in deduped if r.get("source") == "github"]
    reviewer_items = sorted(
        (r for r in deduped if r.get("source") == "reviewer"),
        key=lambda x: _stamp(x["ended_at"]),
    )
    used_github: set[int] = set()
    assigned_time: dict[int, datetime] = {}
    # Pass 1: pair preceding github records (delta >= 0) first so an earlier unpaired
    # reviewer can never steal a future github record from its real owner.
    for idx, r in enumerate(reviewer_items):
        when = _stamp(r["ended_at"])
        best_g, best_delta = None, None
        for gi, g in enumerate(github_items):
            if gi in used_github or same_verdict(g) != same_verdict(r):
                continue
            delta = (when - g["_anchor"]).total_seconds()
            if 0 <= delta <= PAIR_WINDOW_S and (best_delta is None or delta < best_delta):
                best_g, best_delta = gi, delta
        if best_g is not None:
            used_github.add(best_g)
            assigned_time[idx] = github_items[best_g]["_anchor"]
    # Pass 2: allow small negative clock/event skew (-300s <= delta < 0) only for unpaired reviewers.
    for idx, r in enumerate(reviewer_items):
        if idx in assigned_time:
            continue
        when = _stamp(r["ended_at"])
        best_g, best_abs = None, None
        for gi, g in enumerate(github_items):
            if gi in used_github or same_verdict(g) != same_verdict(r):
                continue
            delta = (when - g["_anchor"]).total_seconds()
            if -300 <= delta < 0 and (best_abs is None or abs(delta) < best_abs):
                best_g, best_abs = gi, abs(delta)
        if best_g is not None:
            used_github.add(best_g)
            assigned_time[idx] = min(github_items[best_g]["_anchor"], when)
        else:
            assigned_time[idx] = when
    out = []
    for idx, r in enumerate(reviewer_items):
        if assigned_time[idx].strftime("%Y-%m-%d") == day:
            out.append(r)
    for gi, g in enumerate(github_items):
        if gi not in used_github and g["_anchor"].strftime("%Y-%m-%d") == day:
            out.append({k: v for k, v in g.items() if k != "_anchor"})
    return out


# --- storage: a branch of this repository -------------------------------------------------


def git(*args, cwd=None, check=True):
    return subprocess.run(
        ["git", *BOT, *args], cwd=cwd, check=check, text=True, capture_output=True
    )


def _checkout(remote: str, tmp: str) -> bool:
    """Clone the branch into tmp. False when it does not exist yet."""
    r = git("clone", "-q", "--depth", "1", "--branch", BRANCH, remote, tmp, check=False)
    return r.returncode == 0


def _start_branch(remote: str, tmp: str) -> None:
    git("init", "-q", "-b", BRANCH, tmp)
    git("remote", "add", "origin", remote, cwd=tmp)
    (Path(tmp) / "README.md").write_text(
        "Records of live review runs (HIR-1037). One JSON file per run under `runs/`, never "
        "edited. `summary/latest.md` is the daily summary. Written by "
        "`scripts/review_runs.py`; see its docstring.\n"
    )
    git("add", "-A", cwd=tmp)
    git("commit", "-qm", "Start the review-runs branch (HIR-1037)", cwd=tmp)


def append(remote: str, rec: dict, tries: int = 6, sleep=time.sleep) -> str:
    """Store one record. Returns `written` or `exists`; never overwrites a file.

    Several pull requests can write at once. A push that loses that race is refused by git,
    so nothing is overwritten: pause a second, clone the branch again and try once more.
    """
    validate(rec)
    path = record_path(rec)
    for attempt in range(tries):
        if attempt:
            sleep(1)
        with tempfile.TemporaryDirectory() as tmp:
            if not _checkout(remote, tmp):
                _start_branch(remote, tmp)
            target = Path(tmp) / path
            if target.exists():
                return "exists"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
            git("add", "-A", cwd=tmp)
            git("commit", "-qm", f"Review run: {rec['id']}", cwd=tmp)
            if git("push", "-q", "origin", BRANCH, cwd=tmp, check=False).returncode == 0:
                return "written"
    raise RuntimeError(f"could not push the record for {rec['id']} after {tries} tries")


def read_day(remote: str, day: str) -> list:
    with tempfile.TemporaryDirectory() as tmp:
        if not _checkout(remote, tmp):
            return []
        folder = Path(tmp) / "runs" / day
        return (
            [json.loads(p.read_text()) for p in sorted(folder.glob("*.json"))]
            if folder.exists()
            else []
        )


# --- the daily summary --------------------------------------------------------------------


def summarize(day: str, recs: list) -> str:
    """The summary of `day`. `recs` may hold the days around it too (see `for_day`)."""
    recs = for_day(day, recs)
    n = len(recs)
    count = lambda v: sum(1 for r in recs if r["verdict"] == v)  # noqa: E731
    durs = [r["duration_s"] for r in recs if r.get("duration_s") is not None]
    avg = (
        f"{sum(durs) / len(durs) / 60:.1f} minutes (of {len(durs)} runs that recorded a length)"
        if durs
        else "not recorded"
    )
    by_source = {s: sum(1 for r in recs if r["source"] == s) for s in ("reviewer", "github")}
    lines = [
        f"# Review runs, {day}",
        "",
        f"- Runs: {n}",
        f"- Passed: {count('pass')}",
        f"- Sent back: {count('sent_back')}",
        f"- Sent to Chandler: {count('needs_chandler')}",
        *([] if not count("held") else [f"- Held: {count('held')}"]),
        f"- Average length: {avg}",
        f"- Written by the reviewer: {by_source['reviewer']}; rebuilt from GitHub: {by_source['github']}",
    ]
    if recs:
        lines += [
            "",
            "| Pull request | Round | Role | Verdict | Findings |",
            "| -- | -- | -- | -- | -- |",
        ]
        lines += [
            f"| #{r['pr']} | {r['round']} | {r['role']} | {r['verdict']} | {len(r['findings'])} |"
            for r in sorted(recs, key=lambda r: r["ended_at"])
        ]
    return "\n".join(lines) + "\n"


def write_summary(remote: str, day: str, tries: int = 3) -> str:
    """Write summary/<day>.md and summary/latest.md. These are derived, so they may be replaced."""
    for _ in range(tries):
        with tempfile.TemporaryDirectory() as tmp:
            if not _checkout(remote, tmp):
                return "no-branch"
            recs = [
                json.loads(p.read_text())
                for d in neighbours(day)
                for p in sorted((Path(tmp) / "runs" / d).glob("*.json"))
            ]
            text = summarize(day, recs)
            (Path(tmp) / "summary").mkdir(exist_ok=True)
            (Path(tmp) / "summary" / f"{day}.md").write_text(text)
            (Path(tmp) / "summary" / "latest.md").write_text(text)
            git("add", "-A", cwd=tmp)
            if not git("status", "--porcelain", cwd=tmp).stdout.strip():
                return "unchanged"
            git("commit", "-qm", f"Review runs summary {day}", cwd=tmp)
            if git("push", "-q", "origin", BRANCH, cwd=tmp, check=False).returncode == 0:
                return "written"
    raise RuntimeError("could not push the summary")


# --- a record built from what GitHub shows ------------------------------------------------

FINDING = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*\S)")
TOP_FINDING = re.compile(r"^(?:[-*]|\d+[.)])\s+(.*\S)")
WHERE = re.compile(r"`?([\w./-]+\.[A-Za-z]{1,5})(?::(\d+))?`?")
NON_FINDING_HEADING = re.compile(
    r"^(?:(?:checks|cases checked|checked(?:\s+and\s+(?:fine|found\s+sound))?|not confirmed|"
    r"unconfirmed doubts?|ticket\s+[\"']?done when|[\"']?done when|"
    r"rule changes|not a fix|bug memory|attribution|_attribution)\b|summary\s*:?$)",
    re.I,
)
TESTS_RUN_LINE = re.compile(r"^\s*(?:\*\*)?tests run\s*:", re.I)
TESTS_RUN_INLINE = re.compile(r"^\s*(?:\*\*)?tests run\s*:(?:\*\*)?\s*(.*)", re.I)
DETAIL_BULLET = re.compile(
    r"^(?:inputs?|what happens|what should happen|where|reproduction(?: run)?|repro(?:\s+\d+)?|"
    r"why it matters|why it is new|cause|how often|test|regression test|also verified|"
    r"fix(?: \(plain words\))?)(?:\s*\([^)]*\))?\s*:",
    re.I,
)
DEFECT_BOLD = re.compile(
    r"^\s*(?:[-*]\s+)?\*\*((?:defect(?:\s+\d+)?\s*:|\d+\.\s+).+?)\*\*(?:\s|[:.,;—-]|$)",
    re.I,
)
DEFECT_BOLD_LABEL_ONLY = re.compile(
    r"^\s*(?:[-*]\s+)?\*\*(defect(?:\s+\d+)?\s*:)\*\*\s*(.*\S)",
    re.I,
)
DEFECT_HEADING_MD = re.compile(
    r"^\s*#{2,4}\s+((?:defect(?:\s+\d+)?\s*:|\d+[.)]\s+).+)",
    re.I,
)
ANY_MD_HEADING = re.compile(r"^\s*#{2,4}\s+(.*\S)")
INPUT_MARKER = re.compile(
    r"^\s*(?:[-*]\s+)?\*\*(?:inputs?|where|repro(?:\s+\d+)?|what happens)(?:\s*\([^)]*\))?[:.]\*\*",
    re.I,
)
ANY_BOLD_LEAD = re.compile(
    r"^\s*(?:[-*]\s+|(?:\*\*defects?\s*:\*\*\s*|defects?\s*:\s*))?\*\*(.+?)\*\*(?:\s|[:.,;—-]|$)",
    re.I,
)
DEFECTS_COUNT_LINE = re.compile(r"^\s*(?:\*\*)?defects?\s*:", re.I)
NON_DEFECT_BOLD_LEAD = re.compile(
    r"^(?:(?:review|bug hunt|fix(?:es)?|inputs?|what|where|reproduction|"
    r"repro(?:\s+\d+)?|why|cause|checked|cases checked|checks|not confirmed|"
    r"unconfirmed|rule changes|tests run|test|regression test|also verified|"
    r"bug memory|done when|ticket|note|defects?|how often)\b|summary\s*:?$)",
    re.I,
)


def _plain(line: str) -> str:
    return line.strip().strip("*#_ ").strip()


def _finding(claim: str) -> dict:
    claim = claim.strip()
    w = WHERE.search(claim)
    return {
        "file": w.group(1) if w and "/" in w.group(1) else None,
        "line": int(w.group(2)) if w and w.group(2) and "/" in w.group(1) else None,
        "category": None,
        "severity": None,
        "claim": claim,
        "outcome": None,
    }


def _is_fix_heading(line: str) -> bool:
    """'Fixes:', 'Fix:', '### Fix required', '**Fix (the check that failed ...)**' and similar."""
    text = _plain(line)
    if not re.match(r"fix(es)?\b", text, re.I) or FINDING.match(line):
        return False
    stripped = line.strip()
    # Inline '**Fix:** give the rule ...' is prose after a bold defect, not a list heading.
    if re.match(r"^\*\*fix(?:es)?\s*(?:\([^)]*\))?\s*:\*\*\s*\S", stripped, re.I):
        return False
    return (
        text.endswith(":")
        or stripped.startswith("#")
        or (stripped.startswith("**") and stripped.endswith("**"))
    )


def _ends_list(line: str) -> bool:
    """A line that is not a list item and starts something else: 'Rule changes:', 'Done when', bold headings."""
    stripped = line.strip()
    return (
        bool(stripped)
        and not FINDING.match(line)
        and (stripped.endswith(":") or stripped.startswith(("**", "#", "_")))
    )


def _is_non_finding_section(line: str) -> bool:
    stripped = line.strip()
    if not stripped or FINDING.match(line):
        return False
    plain = _plain(stripped)
    if stripped.startswith(("**", "#", "_")) or stripped.endswith(":") or ":" in plain[:25]:
        return bool(NON_FINDING_HEADING.match(plain))
    return False


def _is_footer_only(rest: list[str]) -> bool:
    non_blank = [ln.strip() for ln in rest if ln.strip()]
    if not non_blank:
        return True
    return all(
        ln == "---"
        or _plain(ln).startswith(("Generated by", "Generated with", "Attribution:"))
        or (ln.startswith("_") and "attribution" in ln.lower())
        for ln in non_blank
    )


def _before_non_finding_sections(lines: list[str]) -> list[str]:
    out = []
    tests_state: str | None = None  # None | "after_header" | "in_list"
    for idx, line in enumerate(lines):
        plain = _plain(line)
        if tests_state == "after_header":
            if not line.strip():
                continue
            if FINDING.match(line) or line.startswith((" ", "\t")):
                tests_state = "in_list"
                continue
            tests_state = None
        elif tests_state == "in_list":
            if FINDING.match(line) or line.startswith((" ", "\t")):
                continue
            tests_state = None
            if not line.strip():
                continue
        if (line.strip() == "---" and _is_footer_only(lines[idx + 1 :])) or (
            plain.startswith("Generated by") and line.strip().startswith("_")
        ):
            break
        if _is_non_finding_section(line):
            break
        tm = TESTS_RUN_INLINE.match(line)
        if tm:
            inline_text = tm.group(1).strip().strip("*").strip()
            tests_state = "in_list" if inline_text else "after_header"
            continue
        out.append(line)
    return out


def _explicit_defects(lines: list[str]) -> list:
    explicit = []
    for i, line in enumerate(lines):
        md = DEFECT_HEADING_MD.match(line)
        if md:
            body_title = re.sub(r"^\d+[.)]\s+", "", md.group(1)).strip()
            if not re.fullmatch(r"fix(?:es)?(?:\s+required)?\s*:?", body_title, re.I):
                explicit.append(_finding(md.group(1)))
            continue
        lo = DEFECT_BOLD_LABEL_ONLY.match(line)
        if lo:
            explicit.append(_finding(f"{lo.group(1)} {lo.group(2)}"))
            continue
        m = DEFECT_BOLD.match(line)
        if m:
            explicit.append(_finding(m.group(1)))
            continue
        hm = ANY_MD_HEADING.match(line)
        if hm:
            title = hm.group(1).strip()
            if NON_FINDING_HEADING.match(title) or re.match(r"fix(?:es)?\b", title, re.I):
                continue
            next_non_blank = next((ln for ln in lines[i + 1 :] if ln.strip()), "")
            if INPUT_MARKER.match(next_non_blank):
                explicit.append(_finding(title))
    return explicit


def findings_from_comment(body: str) -> list:
    """The defect findings in a 'sent back' or 'needs Chandler' comment, never checklist lines.

    Handles explicit defect headings ('### Defect:', '### 1.', '**Defect: ...**', '**1. ...**'),
    standalone Fixes / Fix required lists, bold defect paragraphs under 'Defects:' (or directly
    after the verdict header), and fallback top-level lists before non-finding sections.
    """
    lines = _before_non_finding_sections(body.splitlines())

    # 1. Explicit defect headings (checked before standalone **Fix:** so per-defect fix lists never shadow defects).
    explicit = _explicit_defects(lines)
    if explicit:
        return explicit

    # 2. Standalone Fixes: / ### Fix required / **Fix (...)** followed by a top-level list.
    fix_idx = next((i + 1 for i, line in enumerate(lines) if _is_fix_heading(line)), None)
    if fix_idx is not None:
        out, seen_item = [], False
        for line in lines[fix_idx:]:
            m = TOP_FINDING.match(line)
            if m:
                seen_item = True
                out.append(_finding(m.group(1)))
            elif seen_item and line.startswith((" ", "\t")):
                continue
            elif seen_item and _ends_list(line):
                break
            elif not seen_item and line.strip() and not line.strip().startswith("#"):
                break
        if out:
            return out

    # 3. Bold defect lead sentence (from 'Defects:' line onward if present, else after verdict line).
    defects_idx = next((i for i, line in enumerate(lines) if DEFECTS_COUNT_LINE.match(line)), 0)
    leads = []
    for line in lines[defects_idx:]:
        m = ANY_BOLD_LEAD.match(line)
        if m and not NON_DEFECT_BOLD_LEAD.match(_plain(m.group(1))):
            leads.append(_finding(m.group(1)))
    if leads:
        return leads

    # 4. Fallback: first top-level list before non-finding sections, ignoring Input/Where/etc. details.
    out, seen_item = [], False
    for line in lines:
        m = TOP_FINDING.match(line)
        if m:
            text = m.group(1)
            if DETAIL_BULLET.match(_plain(text)):
                continue
            seen_item = True
            out.append(_finding(text))
        elif seen_item and line.startswith((" ", "\t")):
            continue
        elif seen_item and _ends_list(line):
            break
    return out


def send_back_comments(comments: list) -> list:
    return sorted(
        (c for c in comments if c["body"].lstrip().startswith(SENT_BACK_HEADER)),
        key=lambda c: c["created_at"],
    )


def needs_chandler_comments(comments: list) -> list:
    return sorted(
        (c for c in comments if c["body"].lstrip().startswith(NEEDS_CHANDLER_HEADER)),
        key=lambda c: c["created_at"],
    )


def role_from_comment(body: str) -> str:
    """Return 'bug_hunter' for bug-hunt comments, else 'reviewer' (HIR-1198)."""
    head = body.lstrip()
    if head.startswith(
        ("**Bug hunt:", SENT_BACK_HEADER + " (bug hunt", NEEDS_CHANDLER_HEADER + " (bug hunt")
    ):
        return "bug_hunter"
    return "reviewer"


# --- what the bug hunter read from the bug memory (HIR-1041) -------------------------------

HUNT_HEADERS = (
    "**Bug hunt:",
    SENT_BACK_HEADER + " (bug hunt",
    NEEDS_CHANDLER_HEADER + " (bug hunt",
)
MEMORY_LINE = re.compile(r"^[\s*_`>-]*Bug memory[*_`]*:[*_`]*\s*(.*?)[\s*_`]*$", re.I)
# What may follow the hunter's closing memory line: the comment footer (HIR-1041 send-back 2).
FOOTER_LINE = re.compile(r"^\s*(?:-{3,}|[_*]*Generated (?:by|with)\b.*)\s*$", re.I)
# Only what can be loaded: a case id, or a playbook section (HIR-1041 send-back). Any other
# word on the line is the hunter's reason, not an id.
CASE_ID = re.compile(
    r"\bHIR-\d+\b|(?:bug-memory/)?(?:playbook/)?by-(?:area|category)/[\w-]+(?:\.md)?"
)


def _ids(text: str) -> list:
    return [m.group(0) for m in CASE_ID.finditer(text)]


def parse_bug_memory(body: str) -> dict | None:
    """The hunter's 'Bug memory:' line as {"loaded": [...], "used": [...]}.

    `Bug memory: loaded HIR-625, HIR-628, by-area/web-ui; used HIR-625` names what it read
    and what shaped a check; `Bug memory: none matched` is a change that matched no case
    (both lists empty). None when the comment has no such line: a hunt from before HIR-1041,
    so nobody knows.

    Only the line the comment closes with counts (step 6 of the hunter's instructions):
    blank lines and the `---` / "Generated by" footer may follow it, nothing else. A
    `Bug memory:` line quoted earlier, as an example in a defect, is not the hunter's own.
    """
    lines = [ln for ln in body.splitlines() if ln.strip() and not FOOTER_LINE.match(ln)]
    m = MEMORY_LINE.match(lines[-1]) if lines else None
    if not m:
        return None
    line = re.sub(r"\([^)]*\)", "", m.group(1))  # a reason in brackets is not an id
    loaded = re.search(r"\bloaded\b[:\s]*(.*?)(?:;|$)", line, re.I)
    used = re.search(r"\bused\b[:\s]*(.*?)(?:;|$)", line, re.I)
    return {
        "loaded": _ids(loaded.group(1)) if loaded else [],
        "used": _ids(used.group(1)) if used else [],
    }


def bug_memory_from_comments(comments: list, at: str | None = None) -> dict | None:
    """The bug memory line of the newest bug-hunt comment at or before `at` (all when None)."""
    hunts = sorted(
        (
            c
            for c in comments
            if c["body"].lstrip().startswith(HUNT_HEADERS) and (at is None or c["created_at"] <= at)
        ),
        key=lambda c: c["created_at"],
    )
    return parse_bug_memory(hunts[-1]["body"]) if hunts else None


def from_github(pr: dict, files: list, comments: list, label: str, at: str) -> dict:
    """One record for a verdict on a pull request at time `at`.

    `pr`, `files` and `comments` are what the GitHub API returns for the pull request, its
    changed files and its comments. A send-back is recorded from its "Review: sent back"
    comment, and `at` is that comment's time: the `sent-back` label stays on between rounds,
    so a second send-back adds no label and only its comment shows it happened. A pass or a
    needs-Chandler is recorded from its label (or its "Review: needs Chandler" comment).
    Round = the send-back comments up to `at` (this one included, for a send-back), plus
    one when this verdict is not a send-back.
    """
    verdict = LABEL_VERDICT[label]
    sent = [c for c in send_back_comments(comments) if c["created_at"] <= at]
    role = "reviewer"
    if verdict == "sent_back":
        if not sent:
            raise BadRecord(f"no 'Review: sent back' comment at or before {at}")
        rnd = len(sent)
        findings = findings_from_comment(sent[-1]["body"])
        role = role_from_comment(sent[-1]["body"])
    elif verdict == "needs_chandler":
        rnd = len(sent) + 1
        nc = [c for c in needs_chandler_comments(comments) if c["created_at"] <= at]
        if nc and (not sent or nc[-1]["created_at"] >= sent[-1]["created_at"]):
            findings = findings_from_comment(nc[-1]["body"])
            role = role_from_comment(nc[-1]["body"])
        elif sent:
            findings = findings_from_comment(sent[-1]["body"])
            role = role_from_comment(sent[-1]["body"])
        else:
            findings = []
    else:
        rnd, findings = len(sent) + 1, []
    return make_record(
        pr=pr["number"],
        round=rnd,
        ended_at=at,
        role=role,
        verdict=verdict,
        label=label,
        source="github",
        inputs_seen=list(UNKNOWN_INPUTS),
        base_commit=pr["base"]["sha"],
        diff_loc=sum(f["additions"] + f["deletions"] for f in files),
        files=[f["filename"] for f in files],
        findings=findings,
        bug_memory=bug_memory_from_comments(comments, at),
    )


# --- a record the reviewer writes itself (HIR-1044) ---------------------------------------

REVIEWER_VERDICT = {
    "pass": "pass",
    "merged": "pass",
    "merging": "pass",
    "sent_back": "sent_back",
    "sent back": "sent_back",
    "needs_chandler": "needs_chandler",
    "needs chandler": "needs_chandler",
    "held": "held",
}
FINDING_KEYS = ("file", "line", "category", "severity", "claim", "outcome")


def checkout_versions(cwd: str | None = None) -> dict:
    """{field: commit} for each of VERSION_PATHS: the last commit in this checkout that
    changed those files, 12 characters; None where git cannot tell (HIR-1158)."""
    cwd = cwd or str(Path(__file__).resolve().parent.parent)
    out = {}
    for field, paths in VERSION_PATHS.items():
        r = git("log", "-1", "--format=%h", "--abbrev=12", "--", *paths, cwd=cwd, check=False)
        out[field] = (r.stdout.strip() or None) if r.returncode == 0 else None
    return out


def from_reviewer(
    report: dict,
    pr: dict,
    files: list,
    now: str,
    comments: list | None = None,
    versions: dict | None = None,
) -> dict:
    """The reviewer's own record of one review.

    `report` is what the reviewer wrote when it finished: `pr`, `round`, `verdict` (its
    reply word, MERGED / SENT BACK / HELD / ...), `started_at`, `model`, `effort`, `tokens`,
    `inputs_seen` (what it was actually given) and `findings` (each with `claim`, and
    `file` and `line` when it has them). `label_refused` names the verdict label the
    session refused to add: the verdict is then that label's, not the reply word, and
    `label` is null because no label was added. `bug_memory` is what the bug hunter read
    (HIR-1041); when the report leaves it out it is read from the hunt comment in
    `comments`, the pull request's comments. `pr` and `files` are what GitHub returns for the
    pull request and its changed files; `now` is the end time when the report gives none.

    `prompt_version` and `playbook_version` are the commits of the reviewer's instructions
    and of the bug memory it read; when the report leaves them out they come from
    `versions` (`checkout_versions`). `previous_findings`, from round 2 on, marks each
    finding of the round before as `accepted` (fixed) or `rejected` (pushed back, with the
    author's `reason`) (HIR-1158). Records are never edited, so the mark lives here and
    whatever reads the records joins it to the earlier finding by its claim.
    """
    refused = report.get("label_refused")
    if refused:
        # The label could not be added, so the reply word is NEEDS CHANDLER whatever the
        # review decided. The verdict is the one the review posted: the label it tried.
        verdict = LABEL_VERDICT.get(str(refused).strip().lower())
        if not verdict:
            raise BadRecord(f"unknown refused label {refused!r}")
    else:
        verdict = REVIEWER_VERDICT.get(str(report.get("verdict", "")).strip().lower())
    if not verdict:
        raise BadRecord(f"unknown verdict {report.get('verdict')!r}")
    if report.get("pr") != pr["number"]:
        raise BadRecord(f"report is for #{report.get('pr')}, GitHub returned #{pr['number']}")
    findings = [{k: f.get(k) for k in FINDING_KEYS} for f in report.get("findings") or []]
    rnd = report.get("round")
    marks = [
        {
            "round": rnd - 1 if isinstance(rnd, int) else None,
            "claim": m.get("claim"),
            "outcome": str(m.get("outcome") or "").strip().lower() or None,
            "reason": m.get("reason"),
        }
        for m in report.get("previous_findings") or []
    ]
    versions = versions or {}
    label_by_verdict = {v: k for k, v in LABEL_VERDICT.items()}
    return make_record(
        pr=pr["number"],
        round=rnd,
        started_at=report.get("started_at"),
        ended_at=report.get("ended_at") or now,
        role=report.get("role") or "reviewer",
        model=report.get("model"),
        effort=report.get("effort"),
        tokens=report.get("tokens"),
        verdict=verdict,
        label=None if refused else label_by_verdict.get(verdict),
        label_refused=str(refused).strip().lower() if refused else None,
        source="reviewer",
        inputs_seen=report.get("inputs_seen"),
        base_commit=pr["base"]["sha"],
        diff_loc=sum(f["additions"] + f["deletions"] for f in files),
        files=[f["filename"] for f in files],
        findings=findings,
        bug_memory=report.get("bug_memory")
        or bug_memory_from_comments(comments or [], report.get("ended_at") or now),
        prompt_version=report.get("prompt_version") or versions.get("prompt_version"),
        playbook_version=report.get("playbook_version") or versions.get("playbook_version"),
        previous_findings=marks,
    )


def _gh(path: str, pages: bool = False):
    """GitHub API through `gh api`. A list comes back as one list, whatever the page count."""
    cmd = ["gh", "api", path] + (["--paginate", "--slurp"] if pages else [])
    out = json.loads(subprocess.run(cmd, check=True, text=True, capture_output=True).stdout)
    return [x for page in out for x in page] if pages else out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("from-github", help="record the verdict a label put on a pull request")
    g.add_argument("--repo", required=True)
    g.add_argument("--pr", type=int, required=True)
    g.add_argument("--label", required=True, choices=sorted(LABEL_VERDICT))
    g.add_argument(
        "--at",
        required=True,
        help="when the label was added, or the send-back comment posted, 2026-12-17T20:30:00Z",
    )
    g.add_argument("--remote", required=True)
    s = sub.add_parser("summary", help="write the daily summary to the branch")
    s.add_argument("--day", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    s.add_argument("--remote", required=True)
    r = sub.add_parser("from-reviewer", help="store the record the reviewer wrote when it finished")
    r.add_argument("--file", required=True, help="the reviewer's report, JSON")
    r.add_argument("--repo", help="owner/name; default: this checkout's GitHub repository")
    r.add_argument("--remote", help="where to push; default: this checkout's origin")
    a = ap.parse_args(argv)
    if a.cmd == "from-reviewer":
        report = json.loads(Path(a.file).read_text())
        repo = a.repo or _gh("repos/:owner/:repo")["full_name"]
        remote = a.remote or git("remote", "get-url", "origin").stdout.strip()
        pr = _gh(f"repos/{repo}/pulls/{report.get('pr')}")
        files = _gh(f"repos/{repo}/pulls/{report.get('pr')}/files", pages=True)
        comments = _gh(f"repos/{repo}/issues/{report.get('pr')}/comments", pages=True)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rec = from_reviewer(report, pr, files, now, comments, checkout_versions())
        print(append(remote, rec))
    elif a.cmd == "from-github":
        pr = _gh(f"repos/{a.repo}/pulls/{a.pr}")
        files = _gh(f"repos/{a.repo}/pulls/{a.pr}/files", pages=True)
        comments = _gh(f"repos/{a.repo}/issues/{a.pr}/comments", pages=True)
        print(append(a.remote, from_github(pr, files, comments, a.label, a.at)))
    else:
        print(write_summary(a.remote, a.day))
    return 0


if __name__ == "__main__":
    sys.exit(main())
