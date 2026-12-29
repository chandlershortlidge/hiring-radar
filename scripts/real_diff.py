"""What a pull request changes on real postings, said in plain words on the PR (HIR-365).

The dev eval (AGENTS.md "The eval gate") says whether the extractor got better or worse
against the hand-labelled test postings. It does not say what a visitor will see change,
and it does not cover the job-family rule or Best fit at all. This does: it runs main's
code and the pull request's code on the same real postings from the live site and writes
one comment, led by counts and the biggest changes, plus the full per-posting list.

Three areas, each set off by the files that decide it (`AREAS`):
  - track:   the job-family rule (which career track a title goes in);
  - ranking: Best fit and the level a job is shown at (the browser's copy of the same
             rules is kept equal to the Python one by tests/fixtures/fit_cases.json);
  - reading: the extractor, its prompt and the skill list.
Track and ranking are rules over what is already stored, so they cost nothing and run on
every open job. Reading needs the model: it reads a fixed sample of SAMPLE_SIZE postings,
drawn once (seeded, spread over the cities) and kept in the `pr-evidence` branch so every
run reads the same postings. Main's reading is cached per extractor version, so a pull
request pays only for its own side; when both sides are the same extractor version,
nothing is read at all.

Used by .github/workflows/real-diff.yml:

    python scripts/real_diff.py --changes changes.txt --base <main checkout> --head <PR checkout> \
        --store <pr-evidence>/real-diff --out out --link <url of the full list>

Writes out/comment.md (the PR comment), out/changes.md (every changed posting) and
out/summary.json, or nothing at all when the PR touches none of the areas.

Does NOT: block a merge (the workflow job may fail, say when the site is down, but it is
never a required check and is marked continue-on-error), replace or read the dev eval, use the Goldens, write to the
live site (GET requests only), or call a model without ANTHROPIC_API_KEY (the reading
part is then skipped and the comment says so).

Invariants: both sides get the same rows and the same `now`. The sample is stratified by
city and seeded; once stored it is never redrawn by a run. Everything between the fetch
and the comment (`areas`, `draw_sample`, `compare`, `render_comment`, `render_changes`)
is pure and is what the tests cover.
"""

import argparse
import base64
import hashlib
import json
import os
import random
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIDE = Path(__file__).resolve().parent / "real_diff_side.py"
PROFILES = ROOT / "config" / "real_diff_profiles.json"

MARKER = "<!-- real-diff -->"
SITE = "https://hiringradar.app"
SAMPLE_SIZE = 150
SAMPLE_SEED = 365
PAGE = 200
BIGGEST = 5  # how many of the biggest changes the comment leads with
CITY_MOVES = 2  # how many moves a city's line names

TOOL_FILES = (
    "scripts/real_diff.py",
    "scripts/real_diff_side.py",
    "config/real_diff_profiles.json",
    ".github/workflows/real-diff.yml",
)
AREAS = {
    "reading": ("app/extract.py", "taxonomy/skills.json"),
    "track": ("app/ingest.py", "app/scope.py"),
    "ranking": ("app/fit.py", "web/src/profile.js"),
}

TRACK_WORDS = {
    "ai-engineer": "AI Engineer",
    "ml-engineer": "ML Engineer",
    "data-scientist": "Data Scientist",
    "ml-platform": "ML Platform",
    "research": "Research",
    "forward-deployed-engineer": "Forward Deployed Engineer",
    "data-engineer": "Data Engineer",
    "software-engineer": "Software Engineer",
    "non-ai-other": "Non-AI (other)",
}
ATTRIBUTE_WORDS = {
    "seniority": "level",
    "german": "German",
    "degree": "degree",
    "production": "production experience",
}
VALUE_WORDS = {None: "not stated", "required": "required", "nice_to_have": "nice-to-have"}


# --- which areas a PR touches ------------------------------------------------------------


def areas(changes: list[tuple[str, str]]) -> set[str]:
    """The areas the changed files decide. A change to this tool itself runs the two free
    areas, so its own pull request shows it working without paying for model calls."""
    paths = {p.strip().removeprefix("./") for _, p in changes}
    found = {area for area, files in AREAS.items() if paths & set(files)}
    if paths & set(TOOL_FILES):
        found |= {"track", "ranking"}
    return found


def read_changes(path: str) -> list[tuple[str, str]]:
    rows = []
    for line in Path(path).read_text().splitlines():
        if "\t" in line:
            status, name = line.split("\t", 1)
            rows.append((status, name))
    return rows


# --- the fixed sample ----------------------------------------------------------------------


def draw_sample(jobs: list[dict], n: int = SAMPLE_SIZE, seed: int = SAMPLE_SEED) -> list[dict]:
    """Up to `n` read postings, spread evenly over the cities: each city in turn gives one
    until it runs out. Seeded, so the same jobs and seed give the same sample. Pure."""
    by_city: dict[str, list[int]] = {}
    for j in jobs:
        if j.get("read") and not j.get("too_short") and not j.get("legacy"):
            by_city.setdefault(j.get("city") or "Other", []).append(j["id"])
    rng = random.Random(seed)
    queues = {}
    for city in sorted(by_city):
        ids = sorted(by_city[city])
        rng.shuffle(ids)
        queues[city] = ids
    picked: list[dict] = []
    while len(picked) < n and any(queues.values()):
        for city in sorted(queues):
            if queues[city] and len(picked) < n:
                picked.append({"id": queues[city].pop(0), "city": city})
    return picked


def sample_key(sample: list[dict]) -> str:
    return hashlib.sha256(
        ",".join(str(s["id"]) for s in sorted(sample, key=lambda s: s["id"])).encode()
    ).hexdigest()[:10]


# --- comparing the two sides -------------------------------------------------------------------


def _flows(pairs) -> list[tuple[int, str, str]]:
    counts: dict[tuple, int] = {}
    for a, b in pairs:
        counts[(a, b)] = counts.get((a, b), 0) + 1
    return sorted(
        ((c, a, b) for (a, b), c in counts.items()), key=lambda t: (-t[0], str(t[1]), str(t[2]))
    )


def city_top(readings: dict, cities: dict[str, str], k: int = 10) -> dict[str, list[str]]:
    """Each city's top `k` skills over the sample, by how many postings require them."""
    counts: dict[str, dict[str, int]] = {}
    for pid, r in readings.items():
        if "failed" in r or pid not in cities:
            continue
        for sid, req in r["skills"].items():
            if req == "required":
                c = counts.setdefault(cities[pid], {})
                c[sid] = c.get(sid, 0) + 1
    return {
        city: [s for s, _ in sorted(c.items(), key=lambda t: (-t[1], t[0]))[:k]]
        for city, c in counts.items()
    }


def compare(before: dict, after: dict, sample_cities: dict[str, str] | None = None) -> dict:
    """Everything that differs between the two sides. Pure."""
    out: dict = {"jobs": len(after.get("jobs", {}))}
    common = [pid for pid in after.get("jobs", {}) if pid in before.get("jobs", {})]
    out["track"] = [
        (pid, before["jobs"][pid]["family"], after["jobs"][pid]["family"])
        for pid in common
        if before["jobs"][pid]["family"] != after["jobs"][pid]["family"]
    ]
    out["level"] = [
        (pid, before["jobs"][pid]["seniority"], after["jobs"][pid]["seniority"])
        for pid in common
        if before["jobs"][pid]["seniority"] != after["jobs"][pid]["seniority"]
    ]
    out["ranking"] = {}
    for name, a in after.get("ranking", {}).items():
        b = before.get("ranking", {}).get(name, {"top": [], "matches": 0})
        out["ranking"][name] = {
            "entered": [i for i in a["top"] if i not in b["top"]],
            "left": [i for i in b["top"] if i not in a["top"]],
            "reordered": a["top"] != b["top"],
            "matches": (b["matches"], a["matches"]),
        }
    bx, ax = before.get("extraction"), after.get("extraction")
    if bx and ax:
        out["reading"] = compare_readings(bx["readings"], ax["readings"], sample_cities or {})
    return out


def compare_readings(before: dict, after: dict, cities: dict[str, str]) -> dict:
    postings = {}
    for pid in sorted(set(before) & set(after), key=lambda p: int(p) if p.isdigit() else p):
        b, a = before[pid], after[pid]
        if "failed" in b or "failed" in a:
            continue
        lost = sorted(set(b["skills"]) - set(a["skills"]))
        gained = sorted(set(a["skills"]) - set(b["skills"]))
        flipped = sorted(
            (s, b["skills"][s], a["skills"][s])
            for s in set(a["skills"]) & set(b["skills"])
            if a["skills"][s] != b["skills"][s]
        )
        attrs = [(k, b.get(k), a.get(k)) for k in ATTRIBUTE_WORDS if b.get(k) != a.get(k)]
        if lost or gained or flipped or attrs:
            postings[pid] = {
                "lost": lost,
                "gained": gained,
                "flipped": flipped,
                "attributes": attrs,
            }
    tops_b, tops_a = city_top(before, cities), city_top(after, cities)
    return {
        "read": sum(
            1
            for pid in set(before) & set(after)
            if "failed" not in before[pid] and "failed" not in after[pid]
        ),
        "failed": sorted(
            pid
            for pid in set(before) | set(after)
            if "failed" in before.get(pid, {}) or "failed" in after.get(pid, {})
        ),
        "postings": postings,
        "cities": {
            c: (tops_b.get(c, []), tops_a.get(c, [])) for c in sorted(set(tops_b) | set(tops_a))
        },
    }


# --- words ---------------------------------------------------------------------------------


def track_words(family) -> str:
    return TRACK_WORDS.get(family, str(family))


def level_words(level) -> str:
    return level or "no level"


def _n(k: int) -> str:
    return f"{k:,}"


def _ordinal(i: int) -> str:
    return f"{i}{'th' if 10 <= i % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(i % 10, 'th')}"


def city_line(city: str, top_before: list[str], top_after: list[str], names: dict[str, str]) -> str:
    """'Berlin: top 10 unchanged.' or the biggest moves, in words."""
    if top_before == top_after:
        return f"{city}: top 10 unchanged."
    moves = []

    def place(top, s):
        return top.index(s) if s in top else len(top_before) + len(top_after)

    # Biggest move first; ties in the order the skills stand before the change, so the
    # line is the same on every run.
    for sid in sorted(
        set(top_before) | set(top_after),
        key=lambda s: (
            -abs(place(top_before, s) - place(top_after, s)),
            place(top_before, s),
            place(top_after, s),
            s,
        ),
    ):
        name = f'"{names.get(sid, sid)}"'
        if sid not in top_before:
            moves.append(f"{name} enters at {_ordinal(top_after.index(sid) + 1)}")
        elif sid not in top_after:
            moves.append(f"{name} drops out (was {_ordinal(top_before.index(sid) + 1)})")
        elif top_before.index(sid) != top_after.index(sid):
            moves.append(
                f"{name} moves from {_ordinal(top_before.index(sid) + 1)} to {_ordinal(top_after.index(sid) + 1)}"
            )
        if len(moves) == CITY_MOVES:
            break
    return f"{city}: " + "; ".join(moves) + "."


def biggest(result: dict, names: dict[str, str]) -> list[tuple[int, str]]:
    """Every change grouped the way a reader counts it, biggest first."""
    items: list[tuple[int, str]] = []
    for c, a, b in _flows((t[1], t[2]) for t in result.get("track", [])):
        items.append(
            (
                c,
                f"{c} {'job moves' if c == 1 else 'jobs move'} from {track_words(a)} to {track_words(b)}",
            )
        )
    for c, a, b in _flows((t[1], t[2]) for t in result.get("level", [])):
        items.append(
            (
                c,
                f"{c} {'job is' if c == 1 else 'jobs are'} shown as {level_words(b)} instead of {level_words(a)}",
            )
        )
    for name, r in result.get("ranking", {}).items():
        if r["entered"]:
            k = len(r["entered"])
            items.append(
                (
                    k,
                    f"{k} new {'job' if k == 1 else 'jobs'} in the Best fit top 10 for the {name} profile",
                )
            )
    reading = result.get("reading")
    if reading:
        lost: dict[str, int] = {}
        gained: dict[str, int] = {}
        for p in reading["postings"].values():
            for s in p["lost"]:
                lost[s] = lost.get(s, 0) + 1
            for s in p["gained"]:
                gained[s] = gained.get(s, 0) + 1
        for s, c in lost.items():
            items.append(
                (c, f'{c} {"posting loses" if c == 1 else "postings lose"} "{names.get(s, s)}"')
            )
        for s, c in gained.items():
            items.append(
                (c, f'{c} {"posting gains" if c == 1 else "postings gain"} "{names.get(s, s)}"')
            )
        for c, (s, a), (_, b) in _flows(
            ((f[0], f[1]), (f[0], f[2])) for p in reading["postings"].values() for f in p["flipped"]
        ):
            items.append(
                (
                    c,
                    f'"{names.get(s, s)}" goes from {VALUE_WORDS.get(a, a)} to {VALUE_WORDS.get(b, b)}'
                    f" on {c} {'posting' if c == 1 else 'postings'}",
                )
            )
        for c, (k, a), (_, b) in _flows(
            ((f[0], f[1]), (f[0], f[2]))
            for p in reading["postings"].values()
            for f in p["attributes"]
        ):
            words = ATTRIBUTE_WORDS[k]
            items.append(
                (
                    c,
                    f"{words} goes from {VALUE_WORDS.get(a, a)} to {VALUE_WORDS.get(b, b)}"
                    f" on {c} {'posting' if c == 1 else 'postings'}",
                )
            )
    return sorted(items, key=lambda t: (-t[0], t[1]))


def headline(result: dict, ran: set[str], skipped_reading: str | None) -> list[str]:
    parts = []
    if "track" in ran:
        parts.append(
            f"{_n(len(result['track']))} of {_n(result['jobs'])} open jobs change career track"
        )
    if "ranking" in ran:
        r = result["ranking"]
        moved = sum(len(v["entered"]) for v in r.values())
        parts.append(f"{_n(len(result['level']))} change the level they are shown at")
        parts.append(
            f"{moved} of {len(r) * 10} Best fit top-10 places go to another job ({len(r)} example profile{'' if len(r) == 1 else 's'})"
        )
    lines = []
    if parts:
        lines.append("On every open job: " + "; ".join(parts) + ".")
    reading = result.get("reading")
    if reading is not None:
        lines.append(
            f"On {reading['read']} fixed real postings read again by the model: "
            f"{len(reading['postings'])} are read differently."
        )
    if skipped_reading:
        lines.append(skipped_reading)
    return lines


def nothing_changed(result: dict) -> bool:
    r = result.get("reading")
    return (
        not result.get("track")
        and not result.get("level")
        and not any(
            v["entered"] or v["left"] or v["reordered"] or v["matches"][0] != v["matches"][1]
            for v in result.get("ranking", {}).values()
        )
        and (r is None or (not r["postings"] and not r["failed"]))
    )


def render_comment(
    result: dict,
    ran: set[str],
    names: dict[str, str],
    link: str | None,
    cost_eur: float | None = None,
    skipped_reading: str | None = None,
    sha: str = "",
) -> str:
    """The PR comment: counts first, then the biggest changes, the cities, the link. Pure."""
    at = f" (`{sha[:7]}`)" if sha else ""
    lines = [MARKER, f"### What this changes on real postings{at}", ""]
    if nothing_changed(result) and not skipped_reading:
        what = []
        if "track" in ran:
            what.append(f"same career track for all {_n(result['jobs'])} open jobs")
        if "ranking" in ran:
            what.append("same level and same Best fit for the example profiles")
        if result.get("reading") is not None:
            what.append(f"same reading of the {result['reading']['read']} fixed postings")
        lines.append("No change on real postings: " + ", ".join(what) + ".")
        return "\n".join(lines) + "\n"
    lines += headline(result, ran, skipped_reading)
    top = biggest(result, names)[:BIGGEST]
    if top:
        lines += ["", "**Biggest changes**", ""] + [f"- {text}" for _, text in top]
    reading = result.get("reading")
    if reading and reading["cities"]:
        lines += ["", "**Top 10 required skills by city, on the sample**", ""]
        lines += [f"- {city_line(c, b, a, names)}" for c, (b, a) in reading["cities"].items()]
    if reading and reading["postings"]:
        lines += [
            "",
            "Some of the reading changes are the model answering differently on a second read "
            "of the same posting, not this pull request.",
        ]
    if reading and reading["failed"]:
        lines += [
            "",
            f"{len(reading['failed'])} sample postings could not be read on one side and are left out.",
        ]
    for name, r in result.get("ranking", {}).items():
        b, a = r["matches"]
        if b != a:
            lines += ["", f"Jobs counted as a match for the {name} profile: {b} before, {a} after."]
    foot = []
    if link:
        foot.append(f"[Every changed posting]({link})")
    if cost_eur is not None:
        foot.append(f"model cost of this run: €{cost_eur:.2f}")
    foot.append("this comment only reports and never blocks a merge")
    lines += ["", "_" + "; ".join(foot) + "._"]
    return "\n".join(lines) + "\n"


def render_changes(
    result: dict, jobs: dict[str, dict], names: dict[str, str], site: str = SITE
) -> str:
    """The full list: every job whose track, level, Best fit place or reading changed. Pure."""

    def job(pid) -> str:
        j = jobs.get(str(pid), {})
        return f"[{j.get('company', '?')} — {j.get('title', '?')}]({site}/jobs/{pid})"

    def skill(s) -> str:
        return names.get(s, s)

    out = ["# What this pull request changes on real postings", ""]
    if result.get("track"):
        out += ["## Career track", "", "| Job | Before | After |", "|---|---|---|"]
        out += [
            f"| {job(p)} | {track_words(a)} | {track_words(b)} |" for p, a, b in result["track"]
        ] + [""]
    if result.get("level"):
        out += ["## Level shown", "", "| Job | Before | After |", "|---|---|---|"]
        out += [
            f"| {job(p)} | {level_words(a)} | {level_words(b)} |" for p, a, b in result["level"]
        ] + [""]
    for name, r in result.get("ranking", {}).items():
        if r["entered"] or r["left"] or r["reordered"]:
            out += [f"## Best fit, {name} profile", ""]
            out += [f"- now in the top 10: {job(p)}" for p in r["entered"]]
            out += [f"- no longer in the top 10: {job(p)}" for p in r["left"]]
            if r["reordered"] and not (r["entered"] or r["left"]):
                out.append("- same ten jobs, in a different order")
            out.append("")
    reading = result.get("reading")
    if reading and reading["postings"]:
        out += [
            "## Reading by the model (fixed sample)",
            "",
            "| Posting | What changed |",
            "|---|---|",
        ]
        for p, d in reading["postings"].items():
            bits = [f"loses {', '.join(skill(s) for s in d['lost'])}"] if d["lost"] else []
            bits += [f"gains {', '.join(skill(s) for s in d['gained'])}"] if d["gained"] else []
            bits += [
                f"{skill(s)}: {VALUE_WORDS.get(a, a)} → {VALUE_WORDS.get(b, b)}"
                for s, a, b in d["flipped"]
            ]
            bits += [
                f"{ATTRIBUTE_WORDS[k]}: {VALUE_WORDS.get(a, a)} → {VALUE_WORDS.get(b, b)}"
                for k, a, b in d["attributes"]
            ]
            out.append(f"| {job(p)} | {'; '.join(bits)} |")
        out.append("")
    if reading and reading["failed"]:
        out += (
            ["## Not compared (a reading failed)", ""]
            + [f"- {job(p)}" for p in reading["failed"]]
            + [""]
        )
    if len(out) == 2:
        out.append("Nothing changed.")
    return "\n".join(out) + "\n"


def cost_eur(*extractions) -> float:
    """What the readings this run paid for cost, priced from the provider's token counts."""
    sys.path.insert(0, str(ROOT))
    from app.reread_cost import Tokens, price_eur

    total = 0.0
    for x in extractions:
        for r in x["readings"].values():
            u = r.get("usage") or {}
            total += price_eur(
                Tokens(
                    u.get("input_tokens") or 0,
                    u.get("output_tokens") or 0,
                    u.get("cache_read_input_tokens") or 0,
                    u.get("cache_creation_input_tokens") or 0,
                ),
                x["model"],
            )
    return total


# --- I/O --------------------------------------------------------------------------------------


def _get(site: str, path: str, login: str):
    req = urllib.request.Request(
        site + path,
        headers={
            "Authorization": "Basic " + base64.b64encode(login.encode()).decode(),
            "User-Agent": "hiring-radar-real-diff",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def fetch_open_jobs(site: str, login: str) -> list[dict]:
    jobs, offset = [], 0
    while True:
        page = _get(site, f"/api/jobs?window=open&limit={PAGE}&offset={offset}", login)
        jobs += page["jobs"]
        offset += PAGE
        if offset >= page["total"] or not page["jobs"]:
            return jobs


def fetch_postings(site: str, login: str, sample: list[dict]) -> list[dict]:
    """The sample's titles and texts. A posting the site no longer shows is left out."""
    postings = []
    for s in sample:
        try:
            d = _get(site, f"/api/jobs/{s['id']}", login)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        postings.append(
            {
                "id": d["id"],
                "title": d.get("title"),
                "text": d.get("description_text") or "",
                "company": d.get("company"),
                "city": s["city"],
            }
        )
    return postings


def run_side(code: Path, work: Path, name: str, extract: Path | None) -> dict:
    out = work / f"{name}.json"
    cmd = [
        sys.executable,
        str(SIDE),
        "--code",
        str(code),
        "--jobs",
        str(work / "jobs.json"),
        "--profiles",
        str(PROFILES),
        "--out",
        str(out),
    ]
    if extract:
        cmd += ["--extract", str(extract)]
    subprocess.run(cmd, check=True)
    return json.loads(out.read_text())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--changes", required=True, help="one '<status>\\t<path>' line per changed file"
    )
    ap.add_argument("--base", required=True, help="checkout of main")
    ap.add_argument("--head", required=True, help="checkout of the pull request")
    ap.add_argument(
        "--store", required=True, help="the pr-evidence branch's real-diff folder (sample, cache)"
    )
    ap.add_argument("--out", required=True)
    ap.add_argument("--link", help="where the full list will be published")
    ap.add_argument("--sha", default="")
    ap.add_argument("--site", default=SITE)
    args = ap.parse_args(argv)

    ran = areas(read_changes(args.changes))
    if not ran:
        print("real-diff: this pull request touches none of the areas; nothing to compare")
        return 0
    login = os.environ.get("SITE_LOGIN", "")
    out, store = Path(args.out), Path(args.store)
    out.mkdir(parents=True, exist_ok=True)
    (store / "cache").mkdir(parents=True, exist_ok=True)
    work = out / "work"
    work.mkdir(exist_ok=True)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    jobs = fetch_open_jobs(args.site, login)
    (work / "jobs.json").write_text(json.dumps({"now": now, "jobs": jobs}))

    before = run_side(Path(args.base), work, "before", None)
    after = run_side(Path(args.head), work, "after", None)
    skipped, cities, spent = None, {}, None
    if "reading" in ran:
        if before["extractor_version"] == after["extractor_version"]:
            skipped = "The model reads postings exactly as before (same extractor version), so nothing was read again."
        elif not os.environ.get("ANTHROPIC_API_KEY"):
            skipped = (
                "The model part was skipped: GitHub has no model key for this check "
                "(the repository secret ANTHROPIC_API_KEY), so the sample was not read again."
            )
        else:
            sample_file = store / "sample.json"
            if not sample_file.exists():
                sample_file.write_text(json.dumps(draw_sample(jobs), indent=1))
            sample = json.loads(sample_file.read_text())
            postings = fetch_postings(args.site, login, sample)
            (work / "postings.json").write_text(json.dumps(postings))
            cities = {str(p["id"]): p["city"] for p in postings}
            cached = store / "cache" / f"{before['extractor_version']}-{sample_key(sample)}.json"
            paid = []
            if cached.exists():
                before["extraction"] = json.loads(cached.read_text())
            else:
                before["extraction"] = run_side(
                    Path(args.base), work, "before-read", work / "postings.json"
                )["extraction"]
                cached.write_text(json.dumps(before["extraction"]))
                paid.append(before["extraction"])
            after["extraction"] = run_side(
                Path(args.head), work, "after-read", work / "postings.json"
            )["extraction"]
            paid.append(after["extraction"])
            spent = cost_eur(*paid)
            for p in postings:
                jobs.append({"id": p["id"], "company": p["company"], "title": p["title"]})

    result = compare(before, after, cities)
    names = {**before["skill_names"], **after["skill_names"]}
    by_id = {str(j["id"]): j for j in jobs}
    (out / "comment.md").write_text(
        render_comment(result, ran, names, args.link, spent, skipped, args.sha)
    )
    (out / "changes.md").write_text(render_changes(result, by_id, names, args.site))
    (out / "summary.json").write_text(json.dumps(result, indent=1))
    print((out / "comment.md").read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
