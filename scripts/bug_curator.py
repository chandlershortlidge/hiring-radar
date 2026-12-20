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

**pending** and **curate** are what the "Bug curator" workflow runs (HIR-1216), so a new
case file needs no step from anyone: `pending` names the case files added to main since
`AUTO_SINCE` that still need a pull request, and `curate` writes one case's rule change and,
when its bug is not yet in the replay set, the change that introduced it (from GitHub), so
the gate has something to replay. The workflow opens the pull request as a draft: it waits
for the judgment above. Every curator pull request adds to the same lines of the replay set,
so once one merges the others collide; `pending` also names those (`to_rebuild`), and the
workflow rebuilds each from main.

    python3 scripts/bug_curator.py pending --repo <owner/repo> --out open.tsv --rebuild-out rebuild.tsv
    python3 scripts/bug_curator.py curate <case> --repo <owner/repo> --body-out b.md --title-out t.txt

Calls no model. `propose --write` writes only under `bug-memory/playbook/`; `curate` also
writes `scripts/review_eval/cases.json`, its live record (`scripts/review_eval/live.json`)
and the list of files that change touched, which the tests read
(`tests/fixtures/review_eval_changed_files.json`).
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
CASES = MEMORY / "cases"
REPLAY = ROOT / "scripts" / "review_eval" / "cases.json"
# The files each replayed bug change touched, which the tests match the playbook against
# (tests/test_bug_curator.py); kept beside the replay set so the tests need no full history.
CHANGED = ROOT / "tests" / "fixtures" / "review_eval_changed_files.json"
# What each replayed change's live review decided, and the clean-to-buggy mix; live-mode
# replays and the gap report read it for every case in the replay set.
LIVE = REPLAY.parent / "live.json"
COUNTERS = ("fired", "accepted", "escaped")
# Case files added to main from this day on are curated by the "Bug curator" workflow
# (HIR-1216). The 18 cases before it were taken from the replay set's own answer keys and
# are left to a person, so the first run does not open 18 pull requests at once.
AUTO_SINCE = "2026-12-19"
BRANCH = "bug-memory/curate-"
# At most this many pull requests a run: a batch of case files (HIR-1221 adds about 50 at
# once) arrives as a few a run, not as a wall of pull requests in one minute.
MAX_PER_RUN = 5
# Layer 4 (HIR-1260): wait for a recurring pattern before promoting a bug note to a
# guardrail PR, unless the note explicitly marks itself `structural: yes` / `true`.
MIN_PATTERN_COUNT = 2
# Layer 4 (HIR-1260): every curator PR carries both labels so the factory can propose
# guardrails but never quietly rewrite or weaken its own rulebook unattended.
CURATOR_PR_LABELS = ("rule-change", "needs-chandler")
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


def _bool(value: str) -> bool:
    return value.strip().strip("'\"").lower() in {"yes", "true", "1"}


def read_case(path: Path) -> dict:
    front, body = _split(path.read_text())
    f = _fields(front)
    return {
        "id": f["id"],
        "category": f["category"],
        "area": f.get("area", ""),
        "files": _list(f.get("files", "")),
        "date": path.name[:10],  # case files are named <merge-date>-<id>-<slug>.md
        "introduced_in": f.get("introduced_in", "").strip("'\""),
        "structural": _bool(f.get("structural", "")),
        "signal": _section(body, "Signal"),
        "not_for": _section(body, "Does not apply to"),
        "what": _section(body, "What happened"),
        "cause": _section(body, "Root cause"),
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


# --- the replay set (HIR-1216) -------------------------------------------------------


def introduced_pr(case: dict) -> int | None:
    """The pull request a case says shipped its bug, or None when the case names none."""
    m = re.fullmatch(r"#?(\d+)", case["introduced_in"].strip())
    return int(m.group(1)) if m else None


def answer_key(case: dict) -> str:
    """What the grader checks a review against: the case's What happened and Root cause."""
    return " ".join(x for x in (case["what"], case["cause"]) if x)


def github_pr(n: int, repo: str, root: Path = ROOT) -> dict | None:
    """The facts the replay set keeps for a merged pull request, or None when it never
    merged. `base_sha` is main just before the merge: the merge commit's first parent, as
    for every case already in the set."""
    d = json.loads(
        subprocess.run(
            ["gh", "api", f"repos/{repo}/pulls/{n}"], capture_output=True, text=True, check=True
        ).stdout
    )
    if not d.get("merged_at"):
        return None
    merge = d["merge_commit_sha"]
    base = subprocess.run(
        ["git", "rev-parse", f"{merge}^1"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.strip()
    return {
        "title": d["title"],
        "merged_at": d["merged_at"],
        "merge_sha": merge,
        "base_sha": base,
        "head_sha": d["head"]["sha"],
    }


def replay_change(case_path: Path, fetch, replay: Path = REPLAY) -> dict:
    """The replay set with the case's bug in it: {"kind", "summary", "text"}. `fetch(pr)`
    gives a merged pull request's facts (`github_pr`), or None.

    * `present`: the bug is in the set already; nothing changes.
    * `bug`: its pull request is in the set; the bug joins it (a clean control that turns
      out to have shipped a bug becomes a bug case).
    * `case`: the pull request is added, after the last bug case, before the controls.
    * `cannot`: the case names no pull request, the pull request never merged, or the case
      says too little to grade against. `text` is None and the reason is in `summary`.
    """
    case = read_case(case_path)
    data = json.loads(replay.read_text())
    bugs = [b["ticket"] for c in data["cases"] for b in c.get("bugs", [])]
    if case["id"] in bugs:
        return {"kind": "present", "summary": f"{case['id']} is in the replay set", "text": None}
    pr = introduced_pr(case)
    if pr is None:
        return {
            "kind": "cannot",
            "summary": f"{case['id']} names no change that introduced it "
            f"(introduced_in: {case['introduced_in'] or 'empty'}), so it cannot be replayed",
            "text": None,
        }
    key = answer_key(case)
    if len(key) <= 40:
        return {
            "kind": "cannot",
            "summary": f"{case['id']}'s What happened and Root cause are too short to grade a "
            "review against",
            "text": None,
        }
    bug = {"ticket": case["id"], "answer_key": key, "december": False}
    entry = next((c for c in data["cases"] if c["pr"] == pr), None)
    if entry is not None:
        was = entry["kind"]
        entry["kind"] = "bug"
        entry["bugs"] = [*entry.get("bugs", []), bug]
        kind = "bug"
        summary = f"{case['id']} added to #{pr} in the replay set" + (
            " (it was a clean control; it is now a bug case)" if was == "control" else ""
        )
    else:
        facts = fetch(pr)
        if not facts:
            return {
                "kind": "cannot",
                "summary": f"#{pr}, which {case['id']} says introduced it, never merged",
                "text": None,
            }
        new = {"pr": pr, **facts, "kind": "bug", "bugs": [bug]}
        last_bug = max((i for i, c in enumerate(data["cases"]) if c["kind"] == "bug"), default=-1)
        data["cases"].insert(last_bug + 1, new)
        kind = "case"
        summary = f"#{pr} added to the replay set with {case['id']}"
    return {
        "kind": kind,
        "summary": summary,
        "text": json.dumps(data, indent=2, ensure_ascii=False) + "\n",
    }


def changed_files_change(entry: dict, root: Path = ROOT, fixture: Path = CHANGED) -> str | None:
    """The changed-files fixture with the replayed change's files added (`git diff
    base...head`, as the replay itself reads them), or None when it has them already."""
    data = json.loads(fixture.read_text())
    if str(entry["pr"]) in data:
        return None
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{entry['base_sha']}...{entry['head_sha']}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    data[str(entry["pr"])] = sorted(f for f in out.splitlines() if f)
    return json.dumps(data, indent=1, ensure_ascii=False) + "\n"


def live_change(replay_text: str, pr: int, entry_for, mix_for, live: Path = LIVE) -> str:
    """The live record with the replayed change `pr` in it, as `replay_text` (the replay set
    after `replay_change`) has it. Live-mode replays and the gap report read an entry for
    every case, so a new case gets one (`entry_for(case)`, its live review rebuilt from
    GitHub, as `run.py live-record` does); a clean control that turns out to have shipped a
    bug becomes a bug entry. The mix is worked out again (`mix_for(cases)`): one more buggy
    change, and the merge dates it may widen."""
    data = json.loads(live.read_text())
    cases = json.loads(replay_text)["cases"]
    case = next(c for c in cases if c["pr"] == pr)
    rec = data["cases"].get(str(pr))
    if rec is None:
        data["cases"][str(pr)] = entry_for(case)
    else:
        rec["kind"] = case["kind"]
        rec["caught"] = False if case["kind"] == "bug" else None
    data["mix"] = mix_for(cases)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _replay_tools():
    """The replay's own live-record helpers (scripts/review_eval/run.py), imported only
    when `curate` needs them."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.review_eval import run as ev

    return (lambda case: ev.live_record([case])[str(case["pr"])]), ev.live_mix


# --- the workflow (HIR-1216) ---------------------------------------------------------


def branch_for(case: dict) -> str:
    return BRANCH + case["id"].lower()


def title_for(case: dict, kind: str) -> str:
    """The curator pull request's title; `plan` reads the rule back from it."""
    return f"{case['id']}: bug-memory rule {case['category']} ({kind}, from the curator)"


TITLE_RULE = re.compile(r"bug-memory rule (\S+)")


def added_cases(root: Path = ROOT, since: str = AUTO_SINCE, ref: str = "HEAD") -> list[Path]:
    """Case files that reached `ref` since midnight UTC of `since` and are still there,
    oldest first."""
    out = subprocess.run(
        [
            "git",
            "log",
            "--reverse",
            # main's own line, so a case is dated by the day it reached main, not by the day
            # a branch commit wrote it; a bare date would mean that day at the current hour
            "--first-parent",
            "--diff-merges=first-parent",
            "--diff-filter=A",
            f"--since={since}T00:00:00Z",
            "--format=",
            "--name-only",
            ref,
            "--",
            str(CASES.relative_to(ROOT)),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    seen, paths = set(), []
    for line in out.splitlines():
        name = line.strip()
        if name.endswith(".md") and name not in seen and (root / name).exists():
            seen.add(name)
            paths.append(root / name)
    return paths


def pattern_counts(memory: Path = MEMORY, extra_cases: list[Path] | None = None) -> dict[str, int]:
    """Count distinct confirmed bug notes per category in `memory/cases/` (and any
    `extra_cases` passed in). Used by the Layer 4 pattern-threshold gate (HIR-1260)."""
    seen_ids: dict[str, set[str]] = {}
    case_dir = memory / "cases"
    paths: list[Path] = sorted(case_dir.glob("*.md")) if case_dir.exists() else []
    if extra_cases:
        paths.extend(extra_cases)
    for path in paths:
        if not path.exists():
            continue
        try:
            c = read_case(path)
        except (ValueError, KeyError):
            continue
        seen_ids.setdefault(c["category"], set()).add(c["id"])
    return {cat: len(ids) for cat, ids in seen_ids.items()}


def plan(
    cases: list[Path],
    prs: list[dict],
    memory: Path = MEMORY,
    limit: int = MAX_PER_RUN,
    min_pattern_count: int = MIN_PATTERN_COUNT,
) -> list[dict]:
    """For each case: {"case", "branch", "open": bool, "why"}. `prs` are the curator's
    pull requests in every state, as {"number", "branch", "state", "title"}.

    A case gets one pull request in its life: none is opened when one exists for its
    branch, open, merged or closed (a closed one is a rejected rule, and stays rejected).
    Nor when its case is already in its rule. Nor when its category has fewer than
    `min_pattern_count` confirmed notes in `memory/cases/` and the note lacks a
    `structural: yes` / `true` marker (HIR-1260 Layer 4 anti-linter-bloat gate). Nor while
    another open curator pull request changes the same rule file: both would write it, and
    the second would collide; it is opened on the first run after that one merges or
    closes. Nor past `limit` in one run."""
    by_branch = {p["branch"]: p for p in prs}
    busy = {}
    for p in prs:
        m = TITLE_RULE.search(p.get("title", ""))
        if p["state"] == "open" and m:
            busy.setdefault(m.group(1), p["number"])
    counts = pattern_counts(memory, extra_cases=cases)
    out = []
    for path in cases:
        case = read_case(path)
        branch = branch_for(case)
        row = {"case": path, "branch": branch, "open": False}
        count = counts.get(case["category"], 0)
        if branch in by_branch:
            p = by_branch[branch]
            row["why"] = f"has pull request #{p['number']} ({p['state']})"
        elif propose(path, memory)["kind"] == "none":
            row["why"] = f"already in the rule {case['category']}"
        elif not case.get("structural") and count < min_pattern_count:
            if count <= 1:
                row["why"] = "skipped: single occurrence, waiting for pattern"
            else:
                row["why"] = (
                    f"skipped: {count} of {min_pattern_count} occurrences, waiting for pattern"
                )
        elif case["category"] in busy:
            row["why"] = (
                f"waits for #{busy[case['category']]}, which changes the same rule "
                f"({case['category']})"
            )
        elif sum(r["open"] for r in out) >= limit:
            row["why"] = f"next run (at most {limit} a run)"
        else:
            row["open"] = True
            row["why"] = "to open"
            busy[case["category"]] = "this run"
        out.append(row)
    return out


# --- Layer 4 guardrails (HIR-1260) ---------------------------------------------------

_LINT_RE = re.compile(
    r"\b(?:"
    r"regex|re\.compile|re\.i|re\.ignorecase|case-insensitive|"
    r"import|circular|module[- ]boundary|missing-dependency|dependency|"
    r"transaction|begin immediate|sqlite|atomic|check-then-write|rate[_ -]limit|"
    r"contention|waits-on-itself|settimeout|not-registered|structural|static[- ]check|lint"
    r")\b",
    re.IGNORECASE,
)

_PROPERTY_FILE_TARGETS: tuple[tuple[str, str], ...] = (
    ("app/geo.py", "tests/test_geo_properties.py"),
    ("app/titles.py", "tests/test_titles_properties.py"),
    ("app/pay_text.py", "tests/test_pay_text_properties.py"),
    ("app/dedup.py", "tests/test_dedup_properties.py"),
    ("app/employer.py", "tests/test_employer_properties.py"),
    ("app/extract.py", "tests/test_extract_properties.py"),
    ("app/html_text.py", "tests/test_html_text_properties.py"),
    ("app/ingest.py", "tests/test_ingest_properties.py"),
    ("app/full_text.py", "tests/test_full_text_properties.py"),
    ("web/src/JobList", "web/src/JobList.property.test.js"),
    ("web/src/Profile", "web/src/profile.property.test.js"),
    ("web/src/profile", "web/src/profile.property.test.js"),
    ("web/src/cvSkills", "web/src/cvSkills.property.test.js"),
)

_PROPERTY_KEYWORD_TARGETS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"\b(?:geo|location|place|city|country)\b", re.IGNORECASE),
        "tests/test_geo_properties.py",
        "geo/location parsing edge case",
    ),
    (
        re.compile(r"\b(?:title|titles|role|keyword-misclassification)\b", re.IGNORECASE),
        "tests/test_titles_properties.py",
        "title classification edge case",
    ),
    (
        re.compile(r"\b(?:pay|salary|compensation)\b", re.IGNORECASE),
        "tests/test_pay_text_properties.py",
        "pay/salary parsing edge case",
    ),
    (
        re.compile(r"\b(?:dedup|duplicate|merge-pair)\b", re.IGNORECASE),
        "tests/test_dedup_properties.py",
        "deduplication invariant edge case",
    ),
    (
        re.compile(r"\b(?:parser|parse|extract|html)\b", re.IGNORECASE),
        "tests/test_extract_properties.py",
        "parser/extraction edge case",
    ),
    (
        re.compile(
            r"\b(?:state-machine|state machine|stale-selection|state-carried|empty-state)\b",
            re.IGNORECASE,
        ),
        "web/src/guardrailState.property.test.js",
        "UI/state-machine invariant edge case",
    ),
)


def recommend_guardrail_kind(case: dict) -> dict:
    """Classify a bug case onto the Inverse Trust Pyramid (HIR-1260 Layer 4).

    Deterministic, model-free classification:
    1. `guardrail_lint` (`scripts/guardrail_lint.py`) for structural/static/regex/import/
       transaction bug classes.
    2. `property_invariant` (`tests/test_*_properties.py` or `web/src/*.property.test.js`)
       for parser/geo/title/pay/dedup/state-machine edge-case classes.
    3. `prose_rule` (`AGENTS.md` / reviewer rule) ONLY as a last resort for genuine
       judgment calls.
    """
    text = " ".join(
        str(case.get(k, "") or "") for k in ("category", "area", "signal", "cause", "what")
    )
    files = list(case.get("files") or [])

    lint_match = _LINT_RE.search(text)
    if lint_match:
        return {
            "kind": "guardrail_lint",
            "target": "scripts/guardrail_lint.py",
            "reason": (
                f"Structural/static failure class ({lint_match.group(0).lower()}); "
                "enforce deterministically in `scripts/guardrail_lint.py` before adding prose."
            ),
        }

    for prefix, target in _PROPERTY_FILE_TARGETS:
        if any(f.startswith(prefix) for f in files):
            return {
                "kind": "property_invariant",
                "target": target,
                "reason": (
                    f"Touches `{prefix}` domain logic; encode as a property/invariant test in "
                    f"`{target}` rather than a prose rule."
                ),
            }

    for pattern, target, label in _PROPERTY_KEYWORD_TARGETS:
        if pattern.search(text):
            return {
                "kind": "property_invariant",
                "target": target,
                "reason": (
                    f"Looks like a {label}; encode as a property/invariant test in `{target}` "
                    "rather than a prose rule."
                ),
            }

    if case.get("structural"):
        return {
            "kind": "guardrail_lint",
            "target": "scripts/guardrail_lint.py",
            "reason": (
                "Marked `structural: yes`; prefer a deterministic check in "
                "`scripts/guardrail_lint.py`."
            ),
        }

    category = case.get("category", "unknown")
    return {
        "kind": "prose_rule",
        "target": f"AGENTS.md / bug-memory/playbook/by-category/{category}.md",
        "reason": (
            "No deterministic lint or property-test class matched; use a prose rule only as "
            "a last resort for a genuine judgment call."
        ),
    }


def apply_curator_labels(repo: str, pr_number: int) -> None:
    """Ensure every curator PR carries both `rule-change` and `needs-chandler` labels
    (HIR-1260 Layer 4) so the factory can propose guardrails without rewriting its own
    rulebook unattended."""
    cmd = ["gh", "api", "-X", "POST", f"repos/{repo}/issues/{pr_number}/labels"]
    for label in CURATOR_PR_LABELS:
        cmd.extend(["-f", f"labels[]={label}"])
    subprocess.run(cmd, capture_output=True, text=True, check=True)


def curator_prs(repo: str) -> list[dict]:
    """The curator's pull requests, every state, from GitHub."""
    out = subprocess.run(
        [
            "gh",
            "api",
            "--paginate",
            f"repos/{repo}/pulls?state=all&per_page=100",
            "--jq",
            f'.[] | select(.head.ref | startswith("{BRANCH}")) | '
            "{number, branch: .head.ref, state, title}",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    prs = [json.loads(line) for line in out.splitlines() if line.strip()]
    for p in prs:
        p["mergeable"] = None
        if p["state"] == "open":
            p["mergeable"] = json.loads(
                subprocess.run(
                    ["gh", "api", f"repos/{repo}/pulls/{p['number']}", "--jq", "{mergeable}"],
                    capture_output=True,
                    text=True,
                    check=True,
                ).stdout
            )["mergeable"]
    return prs


def to_rebuild(prs: list[dict], cases: Path = CASES) -> list[dict]:
    """The open curator pull requests GitHub says collide with main, each with its case file:
    {"case", "branch", "number"}.

    Every curator pull request adds its bug at the same place in the replay set and the
    changed-files fixture, so once one merges, each other open one collides (HIR-1216
    review). The curator's change is worked out from main alone, so the workflow rebuilds
    such a branch from main as it is now, and it merges cleanly again. A pull request whose
    case file has left main is not rebuilt; it is named in the run's log."""
    by_id = {}
    for path in sorted(cases.glob("*.md")):
        try:
            by_id[read_case(path)["id"].lower()] = path
        except (ValueError, KeyError):
            continue
    out = []
    for p in prs:
        if p["state"] != "open" or p.get("mergeable") is not False:
            continue
        case = by_id.get(p["branch"].removeprefix(BRANCH))
        if case is None:
            print(f"#{p['number']} collides with main but its case file is gone; not rebuilt")
            continue
        out.append({"case": case, "branch": p["branch"], "number": p["number"]})
    return out


def controls_in(replay: Path = REPLAY) -> list[dict]:
    return [c for c in json.loads(replay.read_text())["cases"] if c["kind"] == "control"]


def pr_body(case: dict, change: dict, replay: dict) -> str:
    """The curator pull request's description, with every section the paperwork check asks."""
    tid = case["id"]
    pr = introduced_pr(case)
    rec = recommend_guardrail_kind(case)
    if replay["kind"] == "cannot":
        replay_line = (
            f"The replay set is unchanged: {replay['summary']}. Until the bug is in it, this "
            "rule cannot be judged; add it by hand to `scripts/review_eval/cases.json`."
        )
    else:
        replay_line = f"The replay set: {replay['summary']}."
    controls = ",".join(str(c["pr"]) for c in controls_in(REPLAY))
    judge = (
        f"`uv run python scripts/review_eval/run.py all <run id> --agent bug-hunter --memory "
        f"--repeats 3 --cases {pr},{controls}` from this branch and again from main, then "
        f"`uv run python scripts/bug_curator.py judge {tid} --with '<branch runs>-r*' "
        f"--without '<main runs>-r*'`"
        if pr
        else f"`uv run python scripts/bug_curator.py judge {tid} ...` once the bug is in the replay set"
    )
    labels_str = ", ".join(f"`{lbl}`" for lbl in CURATOR_PR_LABELS)
    return f"""The bug-memory curator's change for {tid}, opened by the "Bug curator" workflow when its case file reached main (HIR-1216, HIR-1043, HIR-1260).

**The rule:** {change["summary"]} (`{change["path"].relative_to(ROOT)}`).
**Recommended guardrail (Inverse Trust Pyramid):** `{rec["kind"]}` -> `{rec["target"]}`. {rec["reason"]}
{replay_line}

**This pull request is a draft on purpose and strictly gated ({labels_str}).** A rule is kept only if a replay shows it helps: the bug caught for the right reason in at least two of three repeats, and no more false alarms on the clean changes than without it. Prefer promoting recurring classes into `scripts/guardrail_lint.py` or property tests (`tests/test_*_properties.py` / `web/src/*.property.test.js`) instead of prose rules whenever possible. Replays are paid model runs and need Chandler's yes, so nothing here runs them. To judge it: {judge}. Kept: mark it ready for review and it goes through review like any other. Rejected: close it with the reasons on {tid}; the workflow never opens a second one for the same case.

No model was called.

## Testing
None run here: one rule file under `bug-memory/playbook/` and, when shown above, one entry in the replay set and its live record, all written by `scripts/bug_curator.py`. The checks on this pull request read them.

## Risk
While a draft, none. Once merged, the bug hunter reads this rule on changes to the same files or area.

## How to revert
Close this pull request. Once merged, the weekly review scoreboard names the `git revert` that undoes it.

## Decisions taken
None.

## Decided for you
None.

## Needs Chandler
Labeled {labels_str} so the curator never modifies the rulebook unattended. Judging it needs a paid replay, above.

## Escalations
None.

## Follow-ups
None.
"""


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


def digest(days: int, memory: Path = MEMORY, root: Path = ROOT, heading: bool = True) -> str:
    """The playbook changes merged on main over the last `days` days, newest first.

    Read along main's own line (first parent), so a change is dated by the day it merged,
    not the day its commit was written: a curator pull request waits for its replay, often
    for days (HIR-1216). A change that arrived as a merge is undone with `git revert -m 1`."""
    rel = memory.relative_to(root) / "playbook" / "by-category"
    log = subprocess.run(
        [
            "git",
            "log",
            "--first-parent",
            "--diff-merges=first-parent",
            f"--since={days} days ago",
            "--format=%h%x09%cd%x09%s%x09%p",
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
    lines = [f"# Bug-memory playbook: changes in the last {days} days", ""] if heading else []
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
            merge = len(commit[3].split()) > 1
            undo = f"git revert -m 1 {commit[0]}" if merge else f"git revert {commit[0]}"
            rows.append(
                f"| {commit[1]} | {p.stem} | {commit[2]} | {cases} | {counters} | `{undo}` |"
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


def scoreboard_section(days: int = 7, memory: Path = MEMORY, root: Path = ROOT) -> str:
    """The digest as a section of the weekly review scoreboard (HIR-1216), shown even when
    nothing merged, so a quiet week reads as quiet and not as a missing report."""
    return "\n".join(
        [
            f"**Bug-memory rules merged in the last {days} days**: what the curator added to "
            "the rules the bug hunter reads, with each rule's counters (reviews that loaded it, "
            "findings it led to that were upheld, bugs of its kind that merged after it) and "
            "the command that undoes it.",
            "",
            digest(days, memory, root, heading=False).rstrip("\n"),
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
    n = sub.add_parser("pending", help="the new case files the workflow opens a pull request for")
    n.add_argument("--repo", required=True)
    n.add_argument("--case", type=Path, help="this case only, whenever it was added")
    n.add_argument(
        "--min-pattern-count",
        type=int,
        default=MIN_PATTERN_COUNT,
        help="minimum confirmed notes in a category before opening a PR (default: 2)",
    )
    n.add_argument(
        "--out",
        type=Path,
        required=True,
        help="one line per pull request to open: case path, tab, branch",
    )
    n.add_argument(
        "--rebuild-out",
        type=Path,
        required=True,
        help="one line per open pull request to rebuild: case path, tab, branch, tab, number",
    )
    c = sub.add_parser("curate", help="write one case's rule change and replay-set entry")
    c.add_argument("case", type=Path)
    c.add_argument("--repo", required=True)
    c.add_argument("--body-out", type=Path, required=True)
    c.add_argument("--title-out", type=Path, required=True)
    lp = sub.add_parser(
        "label-pr",
        help="apply the required rule-change and needs-chandler labels to a curator PR",
    )
    lp.add_argument("--repo", required=True)
    lp.add_argument("--pr", type=int, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "pending":
        cases = [a.case.resolve()] if a.case else added_cases()
        prs = curator_prs(a.repo)
        rows = plan(cases, prs, MEMORY, min_pattern_count=a.min_pattern_count)
        for r in rows:
            print(f"{r['case'].name}: {r['why']}")
        if not rows:
            print(f"no case file added to main since {AUTO_SINCE}")
        a.out.write_text("".join(f"{r['case']}\t{r['branch']}\n" for r in rows if r["open"]))
        rebuild = to_rebuild(prs)
        for r in rebuild:
            print(f"#{r['number']} collides with main: to rebuild from main")
        a.rebuild_out.write_text(
            "".join(f"{r['case']}\t{r['branch']}\t{r['number']}\n" for r in rebuild)
        )
        return 0
    if a.cmd == "label-pr":
        apply_curator_labels(a.repo, a.pr)
        return 0
    if a.cmd == "curate":
        # Every path passed as it is now, not as a default bound when the module loaded.
        case = read_case(a.case)
        change = propose(a.case, MEMORY)
        if change["text"] is None:
            print(f"{change['kind']}: {change['summary']}; nothing to open")
            return 1
        change["path"].parent.mkdir(parents=True, exist_ok=True)
        change["path"].write_text(change["text"])
        replay = replay_change(a.case, lambda pr: github_pr(pr, a.repo), REPLAY)
        if replay["text"] is not None:
            REPLAY.write_text(replay["text"])
            pr = introduced_pr(case)
            entry = next(c for c in json.loads(replay["text"])["cases"] if c["pr"] == pr)
            fixture = changed_files_change(entry, ROOT, CHANGED)
            if fixture is not None:
                CHANGED.write_text(fixture)
            entry_for, mix_for = _replay_tools()
            LIVE.write_text(live_change(replay["text"], pr, entry_for, mix_for, LIVE))
        print(f"{change['kind']}: {change['summary']}; replay set: {replay['summary']}")
        a.body_out.write_text(pr_body(case, change, replay))
        a.title_out.write_text(title_for(case, change["kind"]))
        return 0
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
