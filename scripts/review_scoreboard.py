"""The review scoreboard: how many bugs get past review, once a week (HIR-1042, ticket 7 of
the bug-memory plan).

Run by .github/workflows/review-scoreboard.yml every Monday. It posts one comment on the
open Linear ticket **Review scoreboard** (created once if missing, like "Merge log"). By hand:

    python3 scripts/review_scoreboard.py --print                       # show, post nothing
    python3 scripts/review_scoreboard.py --linear-json info.json --print
    python3 scripts/review_scoreboard.py --post                        # needs LINEAR_API_KEY

What it counts, from records only (no model is called, nothing is changed):

- Changes: every pull request merged into main (first-parent history; a merge commit or a
  squash "Title (#N)"), grouped by the week it merged. Changed lines leave out tests and
  notes, as the bug trace does (`bug_trace.is_test_file`, `is_paperwork`).
- Bugs that got through: the bug-memory case files and drafts whose `introduced_in` names a
  pull request. A bug ticket with no change linked to it is not counted.
- When a bug was found: its Linear ticket's creation time. A bug whose ticket could not be
  read is counted in "found so far" only, and the comment says how many.
- A group of changes is judged 30 and 60 days after its last day. Before that its figure is
  shown, marked provisional: bugs surface late.
- Area: from the folders a change touched (`area_of`), line by line; a bug's area from the
  first product file it lived in. Kind: the change's ticket label (Bug, Feature,
  Improvement).
- Versions: the reviewer's instructions in force when a change merged (the last edit to
  `.claude/agents/reviewer.md` or `bug-hunter.md` before it), and the bug memory's (the
  last edit under `bug-memory/` before it), or "not read by the reviewer" while the
  reviewer's instructions do not mention it. The area and kind tables are split by these
  versions too, and every table marks a group provisional by the same rule (HIR-1204).
- Weeks: 11 by default, the fewest for which a Monday run still has one week judged at 60
  days (HIR-1204).
- Findings accepted: from the review records (`review-runs` branch, HIR-1037), by each
  finding's `outcome`, or the mark the next round's record gives it (`previous_findings`,
  HIR-1158). While no finding has either, the comment says so instead of a number.
- The live gap: live catch rate against each replay of the same bugs (HIR-1040), from
  `scripts/review_eval/live.json` and its results folders.
- Live steps owed: open Linear tickets carrying the `live-step-owed` label, and how many
  have carried it for more than three days, with their IDs (HIR-1093, HIR-1238).

Does NOT: alert, or change any rule because of a number.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
from bug_trace import TICKET, is_paperwork, is_test_file, pr_of_subject  # noqa: E402
from review_runs import prefer_reviewer  # noqa: E402

TITLE = "Review scoreboard"
DESCRIPTION = (
    "One comment a week, written by GitHub every Monday (HIR-1042): how many bugs get past "
    "review per 100 merged changes and per 1,000 changed lines, how many of the reviewer's "
    "findings were accepted, live review against the replay, and how many open tickets carry "
    "`live-step-owed` (HIR-1238). Numbers only: nothing here alerts or changes a rule. Made by "
    "`scripts/review_scoreboard.py`."
)
REVIEWER_PATHS = (".claude/agents/reviewer.md", ".claude/agents/bug-hunter.md")
MEMORY_PATH = "bug-memory"
NOT_READ = "not read by the reviewer"
RUNS_REF = "refs/remotes/origin/review-runs"
WINDOWS = (30, 60)
# The fewest weeks for which a Monday run still has one week judged at the longest window:
# the oldest week's Sunday is 7 * (weeks - 1) - 6 days old on a Monday (HIR-1204).
WEEKS = (WINDOWS[-1] + 6 + 6) // 7 + 1
KNOWN_SHARE = 0.8  # kinds are shown once this share of the changes' tickets was read
ACCEPTED = ("accepted", "fixed")
MERGE_BRANCH = re.compile(r"^Merge pull request #\d+ from (\S+)")
KINDS = (("Bug", "bug fix"), ("Feature", "feature"), ("Improvement", "improvement"))
LIVE_STEP_LABEL = "live-step-owed"
LIVE_STEP_OLD_DAYS = 3
CLOSED_STATES = ("completed", "canceled")


# --- reading the records ------------------------------------------------------------------


def area_of(path):
    """The part of the project a file belongs to, in words."""
    if path.startswith("web/"):
        return "web page"
    if path.startswith("app/"):
        return "site and data code"
    if path.startswith((".claude/", "AGENTS.md", "CLAUDE.md")):
        return "agent rules"
    if path.startswith(("scripts/", "tools/", ".github/", ".githooks/")):
        return "automation"
    if path.startswith("deploy/"):
        return "server and deploy"
    if path.startswith(("taxonomy/", "config/")):
        return "skill list and settings"
    return "other"


def counted(path):
    return not is_test_file(path) and not is_paperwork(path)


def numstat_path(raw):
    """'a/{x => y}/z' or 'x => y' to the new name."""
    if "=>" not in raw:
        return raw
    m = re.match(r"^(.*)\{.* => (.*)\}(.*)$", raw)
    if m:
        return (m.group(1) + m.group(2) + m.group(3)).replace("//", "/")
    return raw.split("=> ", 1)[1]


def parse_log(text):
    """Changes from `git log --first-parent --diff-merges=first-parent --numstat` output in
    the format '@@<sha>\\0<subject>\\0<date>'. Newest first, as git gives them."""
    out, cur = [], None
    for line in text.splitlines():
        if line.startswith("@@"):
            sha, subject, when = line[2:].split("\0")
            pr = pr_of_subject(subject)
            cur = None
            if pr is None:
                continue
            branch = MERGE_BRANCH.match(subject)
            t = TICKET.search(branch.group(1) if branch else subject)
            cur = {
                "pr": pr,
                "sha": sha,
                "merged": when,
                "ticket": f"HIR-{t.group(1)}" if t else None,
                "lines": defaultdict(int),
            }
            out.append(cur)
        elif cur is not None and "\t" in line:
            add, dele, path = line.split("\t", 2)
            path = numstat_path(path)
            if add != "-" and counted(path):
                cur["lines"][area_of(path)] += int(add) + int(dele)
    return out


def front_matter(text):
    """The `key: value` lines between the first two '---' lines."""
    parts = text.split("---", 2)
    out = {}
    if len(parts) < 3:
        return out
    for line in parts[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def read_bugs(root):
    """[{id, pr, files}] for every case or draft whose introducing change is named."""
    out = []
    for folder in ("cases", "drafts"):
        for p in sorted((Path(root) / MEMORY_PATH / folder).glob("*.md")):
            fm = front_matter(p.read_text())
            m = re.fullmatch(r'"?#(\d+)"?', fm.get("introduced_in", ""))
            if not fm.get("id") or not m:
                continue
            files = [f.strip() for f in fm.get("files", "").strip("[]").split(",") if f.strip()]
            out.append({"id": fm["id"], "pr": int(m.group(1)), "files": files, "path": str(p)})
    return out


def bug_area(bug):
    product = [f for f in bug["files"] if counted(f)] or bug["files"]
    return area_of(product[0]) if product else "other"


def kind_of(ticket, linear):
    if not ticket:
        return "no ticket"
    info = linear.get(ticket)
    if info is None:
        return "not known"
    labels = set(info.get("labels") or [])
    return next((word for label, word in KINDS if label in labels), "other")


def _parse_datetime(ts):
    """Parse an ISO-8601 date or timestamp into a UTC datetime, or None."""
    if not ts:
        return None
    s = str(ts).strip()
    if not s:
        return None
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _label_names(raw):
    """Lowercased label names from a list or Linear connection dict."""
    items = raw.get("nodes") if isinstance(raw, dict) else raw
    if not items:
        return set()
    out = set()
    for lbl in items:
        name = lbl.get("name") if isinstance(lbl, dict) else lbl
        if name:
            cleaned = str(name).strip().lower()
            if cleaned:
                out.add(cleaned)
    return out


def _is_closed_state(info):
    """True when the issue's state marks it completed or canceled."""
    state = info.get("state")
    state_type = info.get("state_type") or info.get("stateType")
    if isinstance(state, dict):
        state_type = state_type or state.get("type")
        state_name = state.get("name")
    else:
        state_name = state
    if state_type and str(state_type).strip().lower() in (*CLOSED_STATES, "cancelled"):
        return True
    if state_name and str(state_name).strip().lower() in (
        *CLOSED_STATES,
        "cancelled",
        "done",
        "duplicate",
    ):
        return True
    return False


def _label_added_at(history, label=LIVE_STEP_LABEL):
    """Newest ISO timestamp in Linear history where `label` was added, or None."""
    nodes = history.get("nodes") if isinstance(history, dict) else history
    if not nodes:
        return None
    target = label.lower()
    found = []
    for entry in nodes:
        if not isinstance(entry, dict):
            continue
        added = entry.get("addedLabels") or entry.get("added_labels") or []
        if target in _label_names(added):
            ts = entry.get("createdAt") or entry.get("created")
            if ts and _parse_datetime(ts) is not None:
                found.append(str(ts))
    return max(found, key=_parse_datetime) if found else None


def _owed_since(ticket, info, merged_by_ticket):
    """When `live-step-owed` started being owed for `ticket`: explicit timestamp, newest
    history entry adding the label, merge time, updatedAt, or createdAt."""
    return (
        info.get("owed_since")
        or info.get("owedSince")
        or _label_added_at(info.get("history"))
        or merged_by_ticket.get(ticket)
        or info.get("updatedAt")
        or info.get("updated")
        or info.get("createdAt")
        or info.get("created")
    )


def _ticket_sort_key(ticket):
    m = re.search(r"\d+", str(ticket))
    return (int(m.group(0)) if m else -1, str(ticket))


def live_steps_owed(issues, today, changes=None):
    """Return `(all_open, older_than_3_days)` sorted numerically for open tickets carrying
    `live-step-owed` (HIR-1238)."""
    merged_by_ticket = {}
    for c in changes or []:
        if not isinstance(c, dict) or not c.get("ticket") or not c.get("merged"):
            continue
        tid = c["ticket"]
        prev = merged_by_ticket.get(tid)
        if prev is None or _parse_datetime(c["merged"]) > _parse_datetime(prev):
            merged_by_ticket[tid] = c["merged"]

    if isinstance(issues, dict):
        items = issues.items()
    else:
        items = (
            (node.get("identifier") or node.get("id"), node)
            for node in (issues or [])
            if isinstance(node, dict) and (node.get("identifier") or node.get("id"))
        )

    owed, old = [], []
    seen = set()
    for tid, info in items:
        if not tid or tid in seen or not isinstance(info, dict):
            continue
        seen.add(tid)
        if _is_closed_state(info):
            continue
        if LIVE_STEP_LABEL not in _label_names(info.get("labels")):
            continue
        owed.append(tid)
        since_dt = _parse_datetime(_owed_since(tid, info, merged_by_ticket))
        if since_dt is not None and (today - since_dt.date()).days > LIVE_STEP_OLD_DAYS:
            old.append(tid)

    return sorted(owed, key=_ticket_sort_key), sorted(old, key=_ticket_sort_key)


def live_steps_line(issues, today, changes=None):
    """One line: how many open tickets carry `live-step-owed`, and how many are >3 days old,
    with their IDs (HIR-1238)."""
    if issues is None:
        return "cannot be computed on this run (it needs the Linear key)."
    owed, old = live_steps_owed(issues, today, changes)
    noun = "1 open ticket carries" if len(owed) == 1 else f"{len(owed)} open tickets carry"
    line = f"{noun} `{LIVE_STEP_LABEL}`, {len(old)} older than {LIVE_STEP_OLD_DAYS} days"
    if old:
        line += f": {', '.join(old)}"
    return line + "."


def version_at(index, timeline, none="none yet"):
    """The newest commit in `timeline` (newest first, [(position, label)]) strictly older
    than the change at first-parent `position` `index` (a larger position is older)."""
    return next((label for pos, label in timeline if pos > index), none)


# --- the numbers --------------------------------------------------------------------------


def monday(iso):
    d = datetime.fromisoformat(iso).astimezone(timezone.utc).date()
    return d - timedelta(days=d.weekday())


def judged(week, today, window=WINDOWS[-1]):
    """True once `window` days have passed since the last day (Sunday) of the week starting
    on Monday `week`. The one age rule every table uses (HIR-1204)."""
    return (today - (week + timedelta(days=6))).days >= window


def per(n, d, scale):
    return f"{scale * n / d:.1f}" if d else "–"


def found_days(bug, merged, linear):
    created = (linear.get(bug["id"]) or {}).get("created")
    if not created:
        return None
    a = datetime.fromisoformat(created.replace("Z", "+00:00"))
    b = datetime.fromisoformat(merged)
    return max(0, (a - b).days)


def cohort_table(changes, bugs, linear, today):
    by_pr = {c["pr"]: c for c in changes}
    weeks = defaultdict(list)
    for c in changes:
        weeks[monday(c["merged"])].append(c)
    lines = [
        "| Week merged | Changes | Bugs found within 30 days | Within 60 days | Found so far |",
        "| -- | -- | -- | -- | -- |",
    ]
    undated = 0
    for wk in sorted(weeks, reverse=True):
        cs = weeks[wk]
        prs = {c["pr"] for c in cs}
        mine = [b for b in bugs if b["pr"] in prs]
        cells = []
        days = [found_days(b, by_pr[b["pr"]]["merged"], linear) for b in mine]
        missing = days.count(None)
        for w in WINDOWS:
            n = sum(1 for d in days if d is not None and d <= w)
            txt = f"{n} ({per(n, len(cs), 100)} per 100)"
            if missing:
                txt = f"cannot tell: {missing} bug(s) with no found date"
            cells.append(txt if judged(wk, today, w) else f"provisional: {txt}")
        undated += missing
        so_far = f"{len(mine)} ({per(len(mine), len(cs), 100)} per 100)"
        lines.append(f"| {wk:%d %b %Y} | {len(cs)} | {cells[0]} | {cells[1]} | {so_far} |")
    if undated:
        lines.append(
            f"\n{undated} bug(s) have no found date (their ticket could not be read): they are "
            'counted in "found so far", and their week\'s 30- and 60-day figures say so.'
        )
    return "\n".join(lines)


def mark(cs, today):
    """' (provisional)' unless every change's week is judged at the longest window."""
    return "" if all(judged(monday(c["merged"]), today) for c in cs) else " (provisional)"


def by_version(changes, version_of):
    """{version: [changes]}, newest version first."""
    groups = defaultdict(list)
    for c in changes:
        groups[version_of(c)].append(c)
    order = sorted(groups, key=lambda v: max(c["merged"] for c in groups[v]), reverse=True)
    return {v: groups[v] for v in order}


def split_table(changes, bugs, key, header, today, version_of=None):
    """Bugs per 100 changes and per 1,000 lines, one row per value of `key(change)`, newest
    first; with `version_of`, one block of rows per version (HIR-1204)."""
    blocks = by_version(changes, version_of) if version_of else {None: changes}
    lead = "| Reviewer instructions / bug memory " if version_of else ""
    lines = [
        f"{lead}| {header} | Changes | Changed lines | Bugs so far | Per 100 changes "
        "| Per 1,000 lines |",
        ("| -- " if version_of else "") + "| -- | -- | -- | -- | -- | -- |",
    ]
    for v, block in blocks.items():
        groups = defaultdict(list)
        for c in block:
            groups[key(c)].append(c)
        vcell = f"| {v}{mark(block, today)} " if version_of else ""
        for k in sorted(groups, key=lambda k: max(c["merged"] for c in groups[k]), reverse=True):
            cs = groups[k]
            prs = {c["pr"] for c in cs}
            n = sum(1 for b in bugs if b["pr"] in prs)
            loc = sum(sum(c["lines"].values()) for c in cs)
            kcell = f"{k}{mark(cs, today)}" if not version_of else k
            lines.append(
                f"{vcell}| {kcell} | {len(cs)} | {loc} | {n} | {per(n, len(cs), 100)} "
                f"| {per(n, loc, 1000)} |"
            )
    return "\n".join(lines)


def area_table(changes, bugs, today, version_of):
    """Bugs per 1,000 changed lines by area, one block of rows per version (HIR-1204)."""
    lines = [
        "| Reviewer instructions / bug memory | Area | Changed lines | Bugs so far "
        "| Per 1,000 lines |",
        "| -- | -- | -- | -- | -- |",
    ]
    for v, block in by_version(changes, version_of).items():
        prs = {c["pr"] for c in block}
        loc, n = defaultdict(int), defaultdict(int)
        for c in block:
            for a, k in c["lines"].items():
                loc[a] += k
        for b in bugs:
            if b["pr"] in prs:
                n[bug_area(b)] += 1
        for a in sorted(set(loc) | set(n), key=lambda a: -loc[a]):
            lines.append(
                f"| {v}{mark(block, today)} | {a} | {loc[a]} | {n[a]} | {per(n[a], loc[a], 1000)} |"
            )
    return "\n".join(lines)


def _claim_key(text):
    """A claim compared loosely: case, markup and spacing ignored."""
    return " ".join(re.sub(r"[`*_]", "", str(text or "")).lower().split())


def _version(r):
    return (r.get("prompt_version") or "not recorded", r.get("playbook_version") or "not recorded")


def findings_section(records):
    recs = prefer_reviewer(records)
    # A finding's outcome is written by the next round's record, as `previous_findings`
    # (HIR-1158): records are never edited. Join each mark to the finding it judges by
    # pull request, round, role and claim; a mark whose finding cannot be found still counts,
    # under the version of the round it judges (or "not recorded" when that round has no
    # record), so no judgement is lost.
    marks = defaultdict(list)
    for r in recs:
        for m in r.get("previous_findings") or []:
            rnd = m.get("round") or r["round"] - 1
            marks[(r["pr"], rnd, r.get("role") or "reviewer")].append(m)
    groups = defaultdict(list)
    for r in recs:
        key = (r["pr"], r["round"], r.get("role") or "reviewer")
        left = marks.pop(key, [])
        for f in r.get("findings") or []:
            hit = next(
                (
                    m
                    for m in left
                    if not f.get("outcome") and _claim_key(m["claim"]) == _claim_key(f["claim"])
                ),
                None,
            )
            if hit:
                left.remove(hit)
                f = dict(f, outcome=hit["outcome"])
            groups[_version(r)].append(f)
        groups[_version(r)].extend({"claim": m["claim"], "outcome": m["outcome"]} for m in left)
    for left in marks.values():
        groups[_version({})].extend({"claim": m["claim"], "outcome": m["outcome"]} for m in left)
    total = sum(len(f) for f in groups.values())
    judged = sum(1 for fs in groups.values() for f in fs if f.get("outcome"))
    if not recs:
        return "Cannot be computed yet: there are no review records."
    head = f"{len(recs)} review records, {total} findings."
    if not judged:
        return (
            f"{head} Cannot be computed yet: no finding records whether it was accepted "
            "(its `outcome` is empty in every record), so no share is shown."
        )
    lines = [
        head,
        "",
        "| Reviewer instructions | Bug memory | Findings | Judged | Accepted | Share accepted |",
        "| -- | -- | -- | -- | -- | -- |",
    ]
    for (pv, mv), fs in sorted(groups.items()):
        j = [f for f in fs if f.get("outcome")]
        a = sum(1 for f in j if str(f["outcome"]).lower() in ACCEPTED)
        share = f"{100 * a / len(j):.0f}%" if j else "cannot tell: none judged"
        lines.append(f"| {pv} | {mv} | {len(fs)} | {len(j)} | {a} | {share} |")
    return "\n".join(lines)


def gap_section(cases, live, runs):
    """`runs`: [(name, version, run dict as gap.read_run gives)]."""
    from scripts.review_eval import gap

    bug_cases = [c for c in cases if c["kind"] == "bug"]
    tickets = [b["ticket"] for c in bug_cases for b in c["bugs"]]
    if not tickets or not live:
        return "Cannot be computed yet: there is no replay report."
    live_rates = gap.catch_rates([gap.live_run(live, cases)], tickets)
    lines = [
        "| Replay | Its reviewer instructions | Bugs graded in both | Live caught | Replay caught | Gap |",
        "| -- | -- | -- | -- | -- | -- |",
    ]
    for name, version, run in runs:
        rr = gap.catch_rates([run], tickets)
        both = [t for t in tickets if rr[t] is not None and live_rates[t] is not None]
        if not both:
            continue
        lv = sum(live_rates[t] for t in both)
        rp = sum(rr[t] for t in both)
        lines.append(
            f"| {name} | {version} | {len(both)} | {lv:g} | {rp:g} "
            f"| {100 * (rp - lv) / len(both):+.0f} points |"
        )
    if len(lines) == 2:
        return "Cannot be computed yet: no replay has graded a bug the live record also has."
    return "\n".join(lines) + (
        "\n\nThe live reviews here are the ones that passed the known bugs before records began "
        "(17 Dec 2026); their reviewer version was not recorded."
    )


def render(
    repo,
    ref_sha,
    today,
    changes,
    bugs,
    linear,
    records,
    gap_text,
    version_of,
    live_owed=None,
):
    base = f"https://github.com/{repo}"
    with_ticket = [c for c in changes if c.get("ticket")]
    known = sum(1 for c in with_ticket if c["ticket"] in linear)
    linear_known = with_ticket and known >= KNOWN_SHARE * len(with_ticket)
    kind_text = (
        split_table(
            changes,
            bugs,
            lambda c: kind_of(c["ticket"], linear),
            "Kind of change",
            today,
            version_of,
        )
        if linear_known
        else f"Cannot be computed on this run: the labels of only {known} of the "
        f"{len(with_ticket)} changes' tickets could be read (it needs the Linear key)."
    )
    owed_source = live_owed if live_owed is not None else (linear if linear else None)
    waiting = []
    if not bugs:
        waiting.append("bugs linked to the change that introduced them")
    if "Cannot be computed" in findings_section(records):
        waiting.append(
            "the reviewer recording whether each finding was accepted (findings accepted)"
        )
    if all(r.get("prompt_version") is None for r in records):
        waiting.append(
            "the reviewer recording its instructions' version in each review record "
            "(so the findings can be split by version)"
        )
    first = min((c["merged"] for c in changes), default="")[:10]
    out = [
        f"**Review scoreboard, week of {today - timedelta(days=today.weekday()):%d %b %Y}**",
        f"Computed {today:%d %b %Y} from main at `{ref_sha[:7]}`: {len(changes)} merged "
        f"changes since {first}, {len(bugs)} bugs linked to the change that introduced them.",
        "",
        "**How many bugs get through**, by the week the change merged. A week is judged 30 and "
        "60 days after its last day; before that it is marked provisional, because bugs "
        "surface late.",
        "",
        cohort_table(changes, bugs, linear, today),
        "",
        "**By the version of the reviewer's instructions and of the bug memory** in force when "
        "the change merged. The instructions change most days, so a version is named by the "
        "week of its last edit before the change merged.",
        "",
        split_table(changes, bugs, version_of, "Reviewer instructions / bug memory", today),
        "",
        "**Bugs per 1,000 changed lines, by area** (tests and notes left out), for each "
        "version as above.",
        "",
        area_table(changes, bugs, today, version_of),
        "",
        "**By kind of change** (the ticket's label), for each version as above.",
        "",
        kind_text,
        "",
        "**How many bugs review stops** (findings accepted, as a share of all findings).",
        "",
        findings_section(records),
        "",
        "**The live gap**: live review against the replay, on the same known bugs.",
        "",
        gap_text,
        "",
        f"**Live steps owed**: {live_steps_line(owed_source, today, changes)}",
        "",
        "**Waiting on**: " + ("; ".join(waiting) + "." if waiting else "nothing."),
        "",
        "**Computed from**: "
        f"[merges on main]({base}/commits/main) · "
        f"[bug memory cases]({base}/tree/main/bug-memory/cases) and "
        f"[drafts]({base}/tree/main/bug-memory/drafts) · "
        f"[review records]({base}/tree/review-runs/runs) · "
        f"[replay report]({base}/tree/main/scripts/review_eval) · "
        f"[this script]({base}/blob/{ref_sha}/scripts/review_scoreboard.py)",
    ]
    return "\n".join(out) + "\n"


# --- git and Linear -----------------------------------------------------------------------


def git(*args, check=True):
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=check, capture_output=True, text=True
    ).stdout


def week_label(sha, when):
    return f"edited week of {monday(when):%d %b}"


def timeline(ref, positions, paths, label=week_label):
    out = []
    for line in git("log", "--first-parent", "--format=%H %cI", ref, "--", *paths).splitlines():
        sha, when = line.split()
        if sha in positions:
            out.append((positions[sha], label(sha, when)))
    return out


def reads_memory(sha):
    return any(MEMORY_PATH in git("show", f"{sha}:{p}", check=False) for p in REVIEWER_PATHS)


def versions(ref):
    """A function from a change to 'reviewer version / memory version'."""
    order = git("rev-list", "--first-parent", ref).split()
    pos = {sha: i for i, sha in enumerate(order)}
    rev = timeline(ref, pos, REVIEWER_PATHS)
    uses = [
        (p, reads_memory(order[p])) for p, _ in timeline(ref, pos, REVIEWER_PATHS, lambda s, w: s)
    ]
    mem = timeline(ref, pos, [MEMORY_PATH])

    def of(change):
        i = pos[change["sha"]]
        in_use = next((u for p, u in uses if p > i), False)
        memory = version_at(i, mem, "no bug memory yet") if in_use else NOT_READ
        return f"{version_at(i, rev, 'no reviewer instructions yet')} / {memory}"

    return of


def read_records(ref=RUNS_REF):
    names = git("ls-tree", "-r", "--name-only", ref, "--", "runs", check=False).split()
    return [json.loads(git("show", f"{ref}:{n}")) for n in names if n.endswith(".json")]


def replay_runs():
    from scripts.review_eval import gap
    from scripts.review_eval import run as ev

    cases = ev.load_cases(None)
    live = ev.live_cases() if ev.LIVE.exists() else {}
    runs = []
    for d in sorted(p for p in ev.RESULTS.iterdir() if p.is_dir()) if ev.RESULTS.exists() else []:
        meta = d / "run.json"
        version = (
            json.loads(meta.read_text()).get("reviewer", "not recorded")
            if meta.exists()
            else "not recorded"
        )
        runs.append((d.name, version, gap.read_run(d, cases)))
    return cases, live, runs


def linear_info(key, tickets, post=None):
    """{ticket: {created, labels}} for the given HIR-n tickets, 100 per query."""
    from merge_log import TEAM_ID, Linear

    lin = Linear(key, post=post)
    nums = sorted({int(t.split("-")[1]) for t in tickets})
    out = {}
    for i in range(0, len(nums), 100):
        d = lin.q(
            """query($team: ID!, $n: [Float!]) { issues(first: 100, filter: {team: {id: {eq: $team}},
            number: {in: $n}}) { nodes { identifier createdAt labels { nodes { name } } } } }""",
            team=TEAM_ID,
            n=nums[i : i + 100],
        )
        for node in d["issues"]["nodes"]:
            out[node["identifier"]] = {
                "created": node["createdAt"],
                "labels": [x["name"] for x in node["labels"]["nodes"]],
            }
    return out


def live_step_issues(key, post=None):
    """Open team issues carrying `live-step-owed`, with when the label was added (HIR-1238)."""
    from merge_log import TEAM_ID, Linear

    lin = Linear(key, post=post)
    out = {}
    after = None
    while True:
        d = lin.q(
            """query($team: ID!, $label: String!, $after: String) {
            issues(first: 20, after: $after, filter: {
                team: {id: {eq: $team}},
                labels: {some: {name: {eq: $label}}},
                state: {type: {nin: ["completed", "canceled"]}}
            }) {
                pageInfo { hasNextPage endCursor }
                nodes {
                    identifier
                    createdAt
                    updatedAt
                    state { name type }
                    labels(first: 20) { nodes { name } }
                    history(first: 50) {
                        nodes { createdAt addedLabels { name } }
                    }
                }
            } }""",
            team=TEAM_ID,
            label=LIVE_STEP_LABEL,
            after=after,
        )
        conn = d["issues"]
        for node in conn["nodes"]:
            out[node["identifier"]] = {
                "created": node.get("createdAt"),
                "updated": node.get("updatedAt"),
                "state": node.get("state"),
                "labels": [x["name"] for x in (node.get("labels") or {}).get("nodes") or []],
                "owed_since": _label_added_at(node.get("history")),
            }
        page = conn.get("pageInfo") or {}
        if not page.get("hasNextPage") or not page.get("endCursor"):
            break
        after = page["endCursor"]
    return out


def curator_digest(days=7):
    """The bug-memory curator's digest (HIR-1216): the rules merged in the last week, their
    counters and the command that undoes each; says so when none merged."""
    import bug_curator

    return bug_curator.scoreboard_section(days)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default="chandlershortlidge/hiring-radar")
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--weeks", type=int, default=WEEKS, help="how many weeks of merges to count")
    ap.add_argument("--linear-json", help="ticket facts from a file instead of Linear")
    ap.add_argument("--today", help="YYYY-MM-DD; default: today (UTC)")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--print", action="store_true", help="show the comment, post nothing")
    mode.add_argument("--post", action="store_true", help="post it on the Linear ticket")
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.today) if a.today else datetime.now(timezone.utc).date()
    since = today - timedelta(days=today.weekday()) - timedelta(weeks=a.weeks - 1)
    log = git(
        "log",
        "--first-parent",
        "--diff-merges=first-parent",
        "--numstat",
        "--format=@@%H%x00%s%x00%cI",
        # A bare date means that date at the current time of day, so ask from midnight UTC
        # a day early; the week filter below makes the exact cut (HIR-1204).
        f"--since={(since - timedelta(days=1)).isoformat()}T00:00:00Z",
        a.ref,
    )
    changes = [c for c in parse_log(log) if monday(c["merged"]) >= since]
    prs = {c["pr"] for c in changes}
    bugs = [b for b in read_bugs(ROOT) if b["pr"] in prs]
    key = os.environ.get("LINEAR_API_KEY")
    if a.linear_json:
        linear = json.loads(Path(a.linear_json).read_text())
        live_owed = linear
    elif key:
        tickets = {c["ticket"] for c in changes if c["ticket"]} | {b["id"] for b in bugs}
        linear = linear_info(key, tickets)
        live_owed = live_step_issues(key)
    else:
        linear = {}
        live_owed = None
    cases, live, runs = replay_runs()
    body = render(
        a.repo,
        git("rev-parse", a.ref).strip(),
        today,
        changes,
        bugs,
        linear,
        read_records(),
        gap_section(cases, live, runs),
        versions(a.ref),
        live_owed=live_owed,
    )
    body += "\n" + curator_digest()
    if a.print:
        print(body)
        return 0
    if not key:
        print("LINEAR_API_KEY is not set: nothing posted", file=sys.stderr)
        return 2
    from merge_log import Linear

    lin = Linear(key)
    lin._comment(lin.issue_for(TITLE, DESCRIPTION), body)
    print(f"posted on the '{TITLE}' ticket")
    return 0


if __name__ == "__main__":
    sys.exit(main())
