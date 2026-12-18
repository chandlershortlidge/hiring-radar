"""The gap report (HIR-1040): live review catches next to replay catches, on the same changes.

    uv run python scripts/review_eval/run.py gap --arm hunt=plan-2026-12-17 \\
        --arm old=plan-old-2026-12-17 --arm live-mode='live-*-r*'

Each `--arm name=pattern` is one version of the replay: every results folder whose name
matches the pattern is one repeat of it. The live reviews themselves are always the first
column, from live.json.

What it counts, per bug and per run (a "catch" is only one for the right reason):

* caught: the grader says the review names this bug, and the review's verdict stopped the
  merge for it.
* blocked, other reason: the verdict stopped the merge, but not for this bug.
* passed: the verdict was PASS.

On the clean changes it counts false alarms (sent back for a defect that is not real), and
scales them to the live mix of clean to buggy changes: six clean changes against fourteen
buggy ones is not what a reviewer sees live.

Repeats are compared per bug, pairing the two versions on the same bug: how many bugs one
version caught more often than the other, each way, and an exact sign test on those. A
difference the sign test cannot tell from chance is reported as noise.

Calls no model and changes nothing. Pure, apart from reading the results folders.
"""

from __future__ import annotations

import json
from math import comb
from pathlib import Path

from scripts.review_eval import run as ev

OUTCOMES = ("caught", "blocked_other", "passed", "unknown")


def bug_outcome(grade: dict, verdict: str | None) -> str:
    """One bug in one review: caught (right reason), blocked_other, passed or unknown."""
    if grade.get("grade") == "caught" and grade.get("stops_merge"):
        return "caught"
    v = grade.get("verdict") or verdict
    if v is None:
        return "blocked_other" if grade.get("stops_merge") else "unknown"
    return "passed" if v.upper() == "PASS" else "blocked_other"


def read_run(run_dir: Path, cases: list[dict]) -> dict:
    """{"bugs": {ticket: outcome}, "controls": {pr: (sent_back, false_alarm)}} for one run.
    A bug or control with no grade is left out, not counted as a miss."""
    out: dict = {"bugs": {}, "controls": {}}
    for c in cases:
        gf = run_dir / f"{c['pr']}.grade.json"
        if not gf.exists():
            continue
        grades = json.loads(gf.read_text())["grades"]
        rf = run_dir / f"{c['pr']}.review.md"
        verdict = ev.review_verdict(rf.read_text()) if rf.exists() else None
        if c["kind"] == "control":
            g = grades.get("control")
            if g:
                v = g.get("verdict") or verdict or "PASS"
                out["controls"][c["pr"]] = (v.upper() != "PASS", bool(g.get("false_alarm")))
            continue
        for b in c["bugs"]:
            if b["ticket"] in grades:
                out["bugs"][b["ticket"]] = bug_outcome(grades[b["ticket"]], verdict)
    return out


def live_run(live: dict[int, dict], cases: list[dict]) -> dict:
    """The live reviews in the shape of one run."""
    out: dict = {"bugs": {}, "controls": {}}
    for c in cases:
        lv = live.get(c["pr"])
        if not lv:
            continue
        v = lv.get("verdict")
        if c["kind"] == "control":
            out["controls"][c["pr"]] = (v not in (None, "PASS"), False)
            continue
        for b in c["bugs"]:
            out["bugs"][b["ticket"]] = (
                "caught"
                if lv.get("caught")
                else "unknown"
                if v is None
                else "passed"
                if v == "PASS"
                else "blocked_other"
            )
    return out


def sign_test(more: int, fewer: int) -> float:
    """Two-sided exact sign test: how likely a split this uneven is if neither version is
    better. Ties (bugs both caught equally often) are left out, as the test does."""
    n = more + fewer
    if n == 0:
        return 1.0
    k = min(more, fewer)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def catch_rates(runs: list[dict], tickets: list[str]) -> dict[str, float | None]:
    """Per bug, the share of runs that caught it for the right reason (None: never graded)."""
    rates = {}
    for t in tickets:
        seen = [r["bugs"][t] for r in runs if t in r["bugs"]]
        rates[t] = sum(o == "caught" for o in seen) / len(seen) if seen else None
    return rates


def paired(a: dict, b: dict) -> tuple[int, int, float]:
    """(bugs a caught more often, bugs b caught more often, sign-test p) on bugs both graded."""
    more = sum(1 for t in a if a[t] is not None and b.get(t) is not None and a[t] > b[t])
    fewer = sum(1 for t in a if a[t] is not None and b.get(t) is not None and a[t] < b[t])
    return more, fewer, sign_test(more, fewer)


def _mean_range(xs: list[float]) -> str:
    if not xs:
        return "–"
    m = sum(xs) / len(xs)
    txt = f"{m:.1f}".rstrip("0").rstrip(".")
    return txt if min(xs) == max(xs) else f"{txt} ({min(xs):g}–{max(xs):g})"


def _arm_row(name: str, runs: list[dict], n_bugs: int, ratio: float, pr_of: dict[str, int]) -> str:
    per = {o: [sum(v == o for v in r["bugs"].values()) for r in runs] for o in OUTCOMES}
    fa = [sum(f for _, f in r["controls"].values()) for r in runs]
    nc = [len(r["controls"]) for r in runs]
    # False send-backs per real catch at the live mix, once per version over all its runs
    # together: (false alarms per clean change × clean changes per buggy one) / (bugs
    # caught per buggy change). Both sides count per buggy change: `ratio` is per change,
    # and a change can hold several bugs. Not a mean of per-run costs: the runs that raise
    # the false alarms need not be the ones that catch something.
    changes = sum(len({pr_of[t] for t in r["bugs"]}) for r in runs)
    alarms, clean, catches = sum(fa), sum(nc), sum(per["caught"])
    if not clean or not (alarms or catches):
        cost = "–"
    elif not catches:
        cost = "no real catch"
    else:
        cost = f"{round(alarms / clean * ratio / (catches / changes), 1):g}"
    unk = sum(per["unknown"])
    return (
        f"| {name} | {len(runs)} | {_mean_range(per['caught'])} of {n_bugs} "
        f"| {_mean_range(per['blocked_other'])} | {_mean_range(per['passed'])}"
        + (f" (+{unk} with no verdict on record)" if unk else "")
        + f" | {_mean_range(fa)} of {nc[0] if nc else 0} | {cost} |"
    )


def report(
    arms: list[tuple[str, list[str]]], cases: list[dict], live: dict[int, dict], ratio_info: dict
) -> str:
    bug_cases = [c for c in cases if c["kind"] == "bug"]
    tickets = [b["ticket"] for c in bug_cases for b in c["bugs"]]
    pr_of = {b["ticket"]: c["pr"] for c in bug_cases for b in c["bugs"]}
    ratio = (ratio_info["merged"] - ratio_info["buggy"]) / ratio_info["buggy"]
    names = [name for name, _ in arms]
    if "live" in names or len(set(names)) != len(names):
        raise ValueError(
            "each --arm needs its own name, and not 'live': that column is the live reviews"
        )
    n_controls = sum(c["kind"] == "control" for c in cases)

    def whole(r: dict) -> bool:
        return len(r["bugs"]) == len(tickets) and len(r["controls"]) == n_controls

    # A results folder is a run only once something in it is graded: `prompts` makes the
    # folder before any review exists. A run graded in part still counts bug by bug (the
    # tables below leave ungraded bugs out), but not in the first table, whose counts are
    # "of all the bugs": there its missing bugs would read as misses.
    data = [("live", [live_run(live, cases)], "the live reviews")]
    table_runs = {"live": data[0][1]}
    modes, notes = {}, []
    for name, run_ids in arms:
        read = [(r, read_run(ev.RESULTS / r, cases)) for r in run_ids]
        graded = [(r, d) for r, d in read if d["bugs"] or d["controls"]]
        empty = [r for r, d in read if not (d["bugs"] or d["controls"])]
        part = [(r, d) for r, d in graded if not whole(d)]
        table_runs[name] = [d for _, d in graded if whole(d)]
        data.append(
            (name, [d for _, d in graded], ", ".join(r for r, _ in graded) or "no graded run")
        )
        if graded:
            modes[name] = run_mode(ev.RESULTS / graded[0][0])
        if part:
            notes.append(
                f"- {name}: graded in part, so left out of the table above and counted only on "
                "the bugs they graded in the tables below: "
                + ", ".join(
                    f"{r} ({len(d['bugs'])} of {len(tickets)} bugs, "
                    f"{len(d['controls'])} of {n_controls} clean changes)"
                    for r, d in part
                )
            )
        if empty:
            notes.append(f"- {name}: not graded yet, so not counted as runs: {', '.join(empty)}")

    lines = [
        f"Bugs: {len(tickets)} in {len(bug_cases)} changes. Clean changes: "
        f"{n_controls}. Live mix: {ratio:.0f} clean changes "
        f"per buggy one ({ratio_info['merged']} merged, {ratio_info['buggy']} known buggy).\n",
        "| Version | Runs | Caught, right reason | Blocked, other reason | Passed | False alarms "
        f"| False send-backs per real catch at {ratio:.0f}:1 |",
        "| -- | -- | -- | -- | -- | -- | -- |",
    ]
    for name, _, _ in data:
        lines.append(_arm_row(name, table_runs[name], len(tickets), ratio, pr_of))
    lines.append("\nWhere a version has several runs: the mean, then the lowest and highest.")
    for name, _, src in data[1:]:
        lines.append(f"- {name}: {src}")
    lines += notes

    rates = {name: catch_rates(runs, tickets) for name, runs, _ in data}

    def share(name: str, ts: list[str]) -> str:
        got = [rates[name][t] for t in ts if rates[name][t] is not None]
        return f"{sum(got):g} of {len(got)}" if got else "–"

    # By how the bug can be found (the case file's "detectable from the diff").
    cls = {t: ev.case_file(t)[0].get("detectable_from_diff", "unsure") for t in tickets}
    lines += [
        "\nBy how the bug can be found (caught for the right reason, mean over runs):\n",
        "| Visible in the diff | Bugs | " + " | ".join(n for n, _, _ in data) + " |",
        "| -- | -- |" + " -- |" * len(data),
    ]
    for k in ("yes", "unsure", "no"):
        ts = [t for t in tickets if cls[t] == k]
        lines.append(f"| {k} | {len(ts)} | " + " | ".join(share(n, ts) for n, _, _ in data) + " |")

    # By the round the live review passed in.
    first = [t for t in tickets if live.get(pr_of[t], {}).get("round", 1) == 1]
    later = [t for t in tickets if t not in first]
    lines += [
        "\nBy the round the live review ended in:\n",
        "| Live round | Bugs | " + " | ".join(n for n, _, _ in data) + " |",
        "| -- | -- |" + " -- |" * len(data),
        f"| first | {len(first)} | " + " | ".join(share(n, first) for n, _, _ in data) + " |",
        f"| after a send-back | {len(later)} | "
        + " | ".join(share(n, later) for n, _, _ in data)
        + " |",
    ]

    # Paired: each replay version against live, and the replay versions against each other.
    lines += [
        "\nPaired, bug by bug (how many bugs each side caught more often; exact sign test):\n",
        "| A | B | A more | B more | p | Reads as |",
        "| -- | -- | -- | -- | -- | -- |",
    ]
    names = [n for n, _, _ in data]
    pairs = [(n, "live") for n in names[1:]] + [
        (names[i], names[j]) for i in range(1, len(names)) for j in range(i + 1, len(names))
    ]
    for a, b in pairs:
        more, fewer, p = paired(rates[a], rates[b])
        lines.append(
            f"| {a} | {b} | {more} | {fewer} | {p:.2g} | {'a real difference' if p < 0.05 else 'noise'} |"
        )

    lines += ["\nThe six explanations for the gap (bug-memory plan):\n"] + explanations(
        data, rates, tickets, cls, first, live, modes
    )
    return "\n".join(lines)


NO_HUNT = (
    "no bug-hunting replay is graded yet, and these lines compare that one with the live reviews"
)


def explanations(data, rates, tickets, cls, first, live, modes) -> list[str]:
    """What this table can say about each explanation. Plain rules, so the same data
    always gives the same words."""
    live_mode = [n for n, m in modes.items() if m == "live"]
    hunt = [n for n, m in modes.items() if m != "live"]

    def caught(name, ts):
        got = [rates[name][t] for t in ts if rates[name][t] is not None]
        return sum(got), len(got)

    out = []
    # 1. Priming and base rate, and 6. harness differences: only a live-mode replay tests them.
    if live_mode and hunt:
        lm, hm = live_mode[0], hunt[0]
        more, fewer, p = paired(rates[hm], rates[lm])
        verdict = (
            f"supported: the same changes, replayed as live, were caught less often ({fewer} vs {more} bugs, p {p:.2g})"
            if p < 0.05 and more > fewer
            else f"not supported: replayed as live, catches did not fall beyond noise (p {p:.2g})"
        )
    elif live_mode:
        verdict = (
            "not tested yet: a live-mode replay is graded, but no bug-hunting replay is "
            "graded to compare it with"
        )
    else:
        verdict = "not tested yet: no replay in live mode is on record"
    out.append(f"1. Priming and base rate (the replay told it to hunt): {verdict}.")
    out.append(
        "2. Anchoring on the author's summary: not tested: every run, live and replay, read the pull request's body."
    )
    out.append(
        "3. Hindsight (replay from today's code): ruled out for the code, since every replay checks out the "
        "change as it stood before its merge; "
        + (
            "for the instructions, see the live-mode row (it uses the instructions of the day)."
            if live_mode
            else "for the instructions, not tested until a live-mode replay runs with the instructions of the day."
        )
    )

    def settle(ts):
        """Replay against live on these bugs: ruled out only when the replay caught more on
        enough bugs that chance is unlikely (sign test below 0.05)."""
        more, fewer, p = paired({t: rates[hunt[0]][t] for t in ts}, rates["live"])
        if p < 0.05 and more > fewer:
            return "ruled out as the main cause"
        return f"not settled (replay ahead on {more} bugs, live on {fewer}: too few to tell from chance, p {p:.2g})"

    if hunt and first and not caught(hunt[0], first)[1]:
        out.append(
            "4. Round effects after a send-back: not tested yet: the bug-hunting replay has graded "
            f"none of the {len(first)} bugs that ended live in the first round."
        )
    elif hunt and first:
        c, n = caught(hunt[0], first)
        lc, _ = caught("live", first)
        head = settle(first)
        out.append(
            f"4. Round effects after a send-back: {head}: {len(first)} of {len(tickets)} bugs ended live in "
            f"the first round, before any send-back; live caught {lc:g} of them, the replay {c:g} of {n}."
        )
    elif not hunt:
        out.append(f"4. Round effects after a send-back: not tested yet: {NO_HUNT}.")
    else:
        out.append("4. Round effects after a send-back: not tested: no live rounds on record.")
    yes = [t for t in tickets if cls[t] == "yes"]
    if hunt and yes and not caught(hunt[0], yes)[1]:
        out.append(
            "5. Bugs that need the running app: not tested yet: the bug-hunting replay has graded "
            f"none of the {len(yes)} bugs visible in the diff."
        )
    elif hunt and yes:
        c, n = caught(hunt[0], yes)
        lc, ln = caught("live", yes)
        cn, nn = caught(hunt[0], [t for t in tickets if cls[t] == "no"])
        head = settle(yes)
        out.append(
            f"5. Bugs that need the running app: {head}: of the {len(yes)} bugs visible in the diff, live "
            f"caught {lc:g} and the replay {c:g} of {n}; on the {nn} not visible in the diff the replay caught {cn:g}."
        )
    elif not hunt:
        out.append(f"5. Bugs that need the running app: not tested yet: {NO_HUNT}.")
    else:
        out.append(
            "5. Bugs that need the running app: not tested: no bug in this set is marked "
            "visible in the diff."
        )
    models = {lv.get("model") for lv in live.values()}
    out.append(
        f"6. Harness differences: the live reviews ran on {', '.join(sorted(m for m in models if m))}; "
        + (
            "the live-mode replay row isolates model and inputs."
            if live_mode
            else "effort, limits and large diffs are not tested until a live-mode replay runs."
        )
    )
    return out


def run_mode(run_dir: Path) -> str:
    """A run's mode from its run.json; runs from before HIR-1040 were all bug hunts."""
    f = run_dir / "run.json"
    return json.loads(f.read_text()).get("mode", "hunt") if f.exists() else "hunt"
