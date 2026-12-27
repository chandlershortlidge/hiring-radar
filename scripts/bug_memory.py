"""Which past bugs to read before hunting a change (HIR-1041).

The bug hunter (`.claude/agents/bug-hunter.md`) runs this first. It names the bug-memory
case files and playbook sections whose files, area or category match the files a change
touches, so the hunter reads the index and a few cases, never the whole folder. Plain
matching on paths and tags, no model and no semantic search (that waits until there are
about 50 cases).

    python3 scripts/bug_memory.py match --pr 812               # files from GitHub
    python3 scripts/bug_memory.py match --files web/src/App.jsx app/api.py
    python3 scripts/bug_memory.py match --files ... --exclude HIR-625,HIR-628

How a case is chosen, strongest first:

1. it lived in a file the change touches (`files` in its front matter);
2. it is in the part of the product (`area`) a touched file belongs to, by `AREAS` below.

At most `MAX_CASES` cases, ranked by shared files, then area, then the newest. A playbook
section (`bug-memory/playbook/by-area/<area>.md`, `by-category/<category>.md`) is named
when it exists for the change's areas or a chosen case's category, or when a rule's own
`areas` or `files` match the change (HIR-1043), at most `MAX_SECTIONS`. A rule that names
a case hidden with `--exclude` always comes first and is never cut: it is the rule a
replay is testing. When nothing matches, nothing is named and the hunter reviews exactly as
it did before this existed.

`--exclude` hides cases by id: the replay of a past change (`scripts/review_eval/run.py
--memory`) hides the change's own bugs, or the replay would be handed the answer. The
bundle also blanks those ids wherever they appear in what it hands over, a rule's text
included (HIR-1237).

Reads only the `bug-memory/` folder; writes nothing.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MEMORY = ROOT / "bug-memory"
INDEX = MEMORY / "INDEX.md"
MAX_CASES = 3
MAX_SECTIONS = 2

# Path prefix -> area, most specific first. The areas are the ones the case files use
# (bug-memory/README.md). A path that matches none has no area: only a shared file can
# then bring a case in.
AREAS = [
    ("web/src/profile.js", "ranking"),
    ("app/fit.py", "ranking"),
    ("web/", "web-ui"),
    ("app/mcp_", "mcp-tools"),
    ("app/extract.py", "extraction"),
    ("app/job_facts.py", "extraction"),
    ("app/seniority.py", "extraction"),
    ("app/titles.py", "extraction"),
    ("taxonomy/", "extraction"),
    ("app/queries.py", "search"),
    ("app/refill.py", "performance"),
    ("app/response_cache.py", "performance"),
    ("app/busy.py", "performance"),
    ("app/langsmith_", "observability"),
    ("app/sentry_hook.py", "observability"),
    ("deploy/", "observability"),
    ("scripts/merge_", "automation"),
    ("scripts/lead_", "automation"),
    (".github/workflows/", "automation"),
    ("app/invariants.py", "data-rules"),
]


def area_of(path: str) -> str | None:
    return next((area for prefix, area in AREAS if path.startswith(prefix)), None)


def _front(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def _list(value: str) -> list[str]:
    return [x.strip().strip("'\"") for x in value.strip("[]").split(",") if x.strip()]


def load_cases(folder: Path = MEMORY / "cases") -> list[dict]:
    cases = []
    for f in sorted(folder.glob("*.md")):
        meta = _front(f.read_text())
        if not meta.get("id"):
            continue
        cases.append(
            {
                "id": meta["id"],
                "area": meta.get("area", ""),
                "category": meta.get("category", ""),
                "files": _list(meta.get("files", "")),
                "path": f,
            }
        )
    return cases


def _is_demoted(path: Path) -> bool:
    return path.exists() and _front(path.read_text()).get("status", "").lower() == "demoted"


def _rule_key(ref: str) -> str | None:
    """Normalize a bug-memory playbook reference to 'by-category/<name>' or 'by-area/<name>'."""
    s = (
        ref.strip()
        .lower()
        .removeprefix("bug-memory/")
        .removeprefix("playbook/")
        .removesuffix(".md")
        .rstrip("/")
    )
    if re.fullmatch(r"(?:by-category|by-area)/[a-z0-9][a-z0-9_-]*", s):
        return s
    return None


def _load_prefer_reviewer():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "review_runs", Path(__file__).resolve().parent / "review_runs.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.prefer_reviewer


def match(files: list[str], exclude: set[str] = frozenset(), memory: Path = MEMORY) -> dict:
    """The cases and playbook sections to read for a change touching `files`.

    Returns {"cases": [{"id", "path", "why"}], "sections": [path]}; both empty when nothing
    matches. Demoted playbook rules (`status: demoted`) are excluded (HIR-1218).
    """
    touched = set(files)
    areas = {a for a in (area_of(f) for f in files) if a}
    scored = []
    for c in load_cases(memory / "cases"):
        if c["id"] in exclude:
            continue
        shared = sorted(touched & set(c["files"]))
        same_area = c["area"] in areas
        if not shared and not same_area:
            continue
        why = f"same file {', '.join(shared)}" if shared else f"same area ({c['area']})"
        # File names start with the merge date, so the path orders cases oldest first.
        scored.append(((len(shared), same_area, c["path"].name), c, why))
    scored.sort(key=lambda s: s[0], reverse=True)
    chosen = [
        {"id": c["id"], "path": c["path"], "why": why, "category": c["category"]}
        for _, c, why in scored[:MAX_CASES]
    ]
    # A rule comes in by its own files and areas first (HIR-1043): the most files shared
    # with the change, then a shared area. So it reaches a change whose cases are hidden
    # (the curator's gate replays a rule on the change its case came from, with that case
    # hidden), and a rule naming the changed file is not cut by rules that only come in
    # through another case's category.
    # A rule that names a hidden case is the rule a replay is testing (the gate replays the
    # change its case came from, with that change's cases hidden): when it matches the
    # change by file or area it comes first and is never cut, whatever other rules match
    # (sent back twice on #924). A change with more
    # hidden cases than MAX_SECTIONS names all of their rules. A live review hides
    # nothing, so this never applies there.
    pinned, own = [], []
    by_cat = memory / "playbook" / "by-category"
    for rule in sorted(by_cat.glob("*.md")) if by_cat.exists() else ():
        if _is_demoted(rule):
            continue
        meta = _front(rule.read_text())
        shared = len(touched & set(_list(meta.get("files", ""))))
        same_area = bool(areas & set(_list(meta.get("areas", ""))))
        if (shared or same_area) and exclude & set(_list(meta.get("cases", ""))):
            pinned.append(rule)
        elif shared or same_area:
            own.append(((shared, same_area), rule))
    own.sort(key=lambda r: r[0], reverse=True)  # stable: ties keep name order
    wanted = [rule for _, rule in own]
    wanted += [memory / "playbook" / "by-area" / f"{a}.md" for a in sorted(areas)]
    wanted += [memory / "playbook" / "by-category" / f"{c['category']}.md" for c in chosen]
    sections = []
    for p in wanted:
        if p.exists() and not _is_demoted(p) and p not in sections and p not in pinned:
            sections.append(p)
    return {
        "cases": [{k: c[k] for k in ("id", "path", "why")} for c in chosen],
        "sections": pinned + sections[: max(0, MAX_SECTIONS - len(pinned))],
    }


def count_rule_usage(records: list[dict]) -> dict[str, dict[str, int]]:
    """Per normalized playbook rule key, count `fired` and `accepted` per unique (pr, round)."""
    prefer_reviewer = _load_prefer_reviewer()
    recs = prefer_reviewer(records)
    reviewer_has_bm = {
        (r["pr"], r["round"])
        for r in recs
        if r.get("source") == "reviewer"
        and r.get("bug_memory") is not None
        and isinstance(r.get("pr"), int)
        and isinstance(r.get("round"), int)
    }
    counts: dict[str, dict[str, int]] = {}
    loaded_by_pr_round: dict[tuple[int, int], set[str]] = {}
    used_by_pr_round: dict[tuple[int, int], set[str]] = {}
    accepted_pr_rounds: set[tuple[int, int]] = set()
    for r in recs:
        pr_num = r.get("pr")
        rnd = r.get("round")
        bm = r.get("bug_memory") or {}
        use_bm = not (
            r.get("source") == "github"
            and isinstance(pr_num, int)
            and isinstance(rnd, int)
            and (pr_num, rnd) in reviewer_has_bm
        )
        loaded = {k for ref in bm.get("loaded") or () if (k := _rule_key(ref))} if use_bm else set()
        used = {k for ref in bm.get("used") or () if (k := _rule_key(ref))} if use_bm else set()
        if isinstance(pr_num, int) and isinstance(rnd, int):
            if loaded:
                loaded_by_pr_round.setdefault((pr_num, rnd), set()).update(loaded)
            if used:
                used_by_pr_round.setdefault((pr_num, rnd), set()).update(used)
        else:
            for k in loaded:
                counts.setdefault(k, {"fired": 0, "accepted": 0})["fired"] += 1
        if isinstance(pr_num, int):
            for m in r.get("previous_findings") or ():
                if str(m.get("outcome") or "").lower() != "accepted":
                    continue
                prev_round = (
                    m.get("round")
                    if isinstance(m.get("round"), int)
                    else (rnd - 1 if isinstance(rnd, int) else None)
                )
                if prev_round is not None:
                    accepted_pr_rounds.add((pr_num, prev_round))
    for loaded in loaded_by_pr_round.values():
        for k in loaded:
            counts.setdefault(k, {"fired": 0, "accepted": 0})["fired"] += 1
    for pr_num, prev_round in accepted_pr_rounds:
        for k in used_by_pr_round.get((pr_num, prev_round), ()):
            counts.setdefault(k, {"fired": 0, "accepted": 0})["accepted"] += 1
    return counts


def _update_front_matter(text: str, updates: dict[str, str]) -> str:
    m = re.match(r"---(\r?\n)(.*?)(\r?\n)---(\r?\n)", text, re.S)
    if not m:
        return text
    eol = m.group(1)
    lines = m.group(2).splitlines()
    seen: set[str] = set()
    new_lines: list[str] = []
    for line in lines:
        if not line.startswith((" ", "\t")) and ":" in line:
            key = line.split(":", 1)[0].strip()
            if key in updates:
                new_lines.append(f"{key}: {updates[key]}")
                seen.add(key)
                continue
        new_lines.append(line)
    for key, val in updates.items():
        if key not in seen:
            new_lines.append(f"{key}: {val}")
    return f"---{eol}{eol.join(new_lines)}{m.group(3)}---{m.group(4)}" + text[m.end() :]


MIN_FIRED_FOR_DEMOTION = 10
MAX_ACCEPT_RATE = 0.20


def update_counters(
    records: list[dict],
    memory: Path = MEMORY,
    *,
    write: bool = False,
    min_fired: int = MIN_FIRED_FOR_DEMOTION,
    max_accept_rate: float = MAX_ACCEPT_RATE,
) -> list[dict]:
    """Update `fired`, `accepted`, and `status: demoted` lines on playbook rules (HIR-1218)."""
    counts = count_rule_usage(records)
    changes: list[dict] = []
    playbook = memory / "playbook"
    for sub in ("by-category", "by-area"):
        folder = playbook / sub
        if not folder.exists():
            continue
        for rule in sorted(folder.glob("*.md")):
            key = f"{sub}/{rule.stem.lower()}"
            text = rule.read_text()
            meta = _front(text)
            if not meta:
                continue
            stat = counts.get(key)
            if not stat:
                continue
            fired = stat["fired"]
            accepted = stat["accepted"]
            old_fired = meta.get("fired")
            old_accepted = meta.get("accepted")
            old_status = meta.get("status", "").lower()
            should_demote = (
                fired > 0 and fired >= min_fired and (accepted / fired) < max_accept_rate
            )
            updates: dict[str, str] = {}
            if old_fired != str(fired):
                updates["fired"] = str(fired)
            if old_accepted != str(accepted):
                updates["accepted"] = str(accepted)
            reason = None
            if should_demote and old_status != "demoted":
                updates["status"] = "demoted"
                reason = f"fired {fired} times with {accepted} accepted (< {max_accept_rate:.0%})"
            if not updates:
                continue
            if write:
                rule.write_text(_update_front_matter(text, updates))
            changes.append(
                {
                    "path": rule,
                    "rule": key,
                    "fired": fired,
                    "accepted": accepted,
                    "demoted": should_demote and old_status != "demoted",
                    "reason": reason,
                }
            )
    return changes


def _load_records_from_dir(runs_dir: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(runs_dir.rglob("*.json"))]


def _load_records_from_ref(ref: str) -> list[dict]:
    names = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", ref, "runs/"],
        check=True,
        text=True,
        capture_output=True,
        cwd=ROOT,
    ).stdout.splitlines()
    out = []
    for name in names:
        if not name.endswith(".json"):
            continue
        raw = subprocess.run(
            ["git", "show", f"{ref}:{name}"],
            check=True,
            text=True,
            capture_output=True,
            cwd=ROOT,
        ).stdout
        out.append(json.loads(raw))
    return out


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def index_text(exclude: set[str] = frozenset(), memory: Path = MEMORY) -> str:
    """INDEX.md without the rows of the excluded cases."""
    keep = []
    for line in (memory / "INDEX.md").read_text().splitlines():
        cell = line.split("|")[1].strip() if line.startswith("|") else ""
        if cell in exclude:
            continue
        keep.append(line)
    return "\n".join(keep) + "\n"


def bundle(files: list[str], exclude: set[str] = frozenset(), memory: Path = MEMORY) -> str:
    """The matched material as one text, for a replay that cannot read this repository.
    Empty when nothing matches, so the replay's prompt is then the same as without it."""
    found = match(files, exclude, memory)
    if not found["cases"] and not found["sections"]:
        return ""
    parts = [f"### {_rel(memory / 'INDEX.md')}\n\n{index_text(exclude, memory)}"]
    for c in found["cases"]:
        parts.append(f"### {c['id']} ({c['why']})\n\n{c['path'].read_text()}")
    for p in found["sections"]:
        parts.append(f"### {_rel(p)}\n\n{p.read_text()}")
    return hide_ids("\n".join(parts), exclude)


HIDDEN = "(hidden case)"


def hide_ids(text: str, exclude: set[str]) -> str:
    """`text` with every hidden case's id blanked, in any case (HIR-1237).

    A rule names the cases it was written from, and the rule a replay tests is the one
    written from the replayed change's own case: handed over raw, it would give the replay
    its answer's ticket id. The rule's wording stays; only the id goes. `HIR-81` is not
    blanked inside `HIR-814`.
    """
    for cid in sorted(exclude, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(cid)}(?!\d)", HIDDEN, text, flags=re.I)
    return text


def render(found: dict) -> str:
    if not found["cases"] and not found["sections"]:
        return "No past bug matches this change: skip the bug memory and hunt as usual.\n"
    lines = [f"Read: {_rel(INDEX)}"]
    lines += [f"Open: {_rel(c['path'])}  ({c['id']}: {c['why']})" for c in found["cases"]]
    lines += [f"Open: {_rel(p)}  (playbook)" for p in found["sections"]]
    return "\n".join(lines) + "\n"


def pr_files(pr: int) -> list[str]:
    out = subprocess.run(
        ["gh", "api", f"repos/:owner/:repo/pulls/{pr}/files", "--paginate", "--jq", ".[].filename"],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("match", help="name the cases and playbook sections to read")
    src = m.add_mutually_exclusive_group(required=True)
    src.add_argument("--pr", type=int, help="read the changed files from GitHub")
    src.add_argument("--files", nargs="+", help="the changed files")
    m.add_argument("--exclude", default="", help="case ids to hide, comma-separated")
    m.add_argument("--json", action="store_true", help="print JSON instead of lines")

    u = sub.add_parser(
        "update-counters",
        help="count fired/accepted per playbook rule from review records and mark noisy rules demoted",
    )
    rsrc = u.add_mutually_exclusive_group()
    rsrc.add_argument("--runs-dir", type=Path, help="directory containing review-run JSON files")
    rsrc.add_argument("--ref", default="origin/review-runs", help="git ref of review-runs branch")
    u.add_argument("--memory", type=Path, default=MEMORY, help="bug-memory directory")
    u.add_argument("--min-fired", type=int, default=MIN_FIRED_FOR_DEMOTION)
    u.add_argument("--max-accept-rate", type=float, default=MAX_ACCEPT_RATE)
    u.add_argument("--write", action="store_true", help="write counter and status updates")

    a = ap.parse_args(argv)
    if a.cmd == "update-counters":
        records = (
            _load_records_from_dir(a.runs_dir) if a.runs_dir else _load_records_from_ref(a.ref)
        )
        changes = update_counters(
            records,
            a.memory,
            write=a.write,
            min_fired=a.min_fired,
            max_accept_rate=a.max_accept_rate,
        )
        if not changes:
            print("No playbook rule counters changed.")
        for ch in changes:
            extra = f" -> demoted ({ch['reason']})" if ch["demoted"] else ""
            print(f"{ch['rule']}: fired={ch['fired']} accepted={ch['accepted']}{extra}")
        return 0
    files = pr_files(a.pr) if a.pr else a.files
    exclude = {x.strip() for x in a.exclude.split(",") if x.strip()}
    found = match(files, exclude)
    if a.json:
        print(
            json.dumps(
                {
                    "cases": [{**c, "path": _rel(c["path"])} for c in found["cases"]],
                    "sections": [_rel(p) for p in found["sections"]],
                },
                indent=2,
            )
        )
    else:
        sys.stdout.write(render(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
