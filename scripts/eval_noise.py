"""How much do readings of the *same* reader differ? Step 1 of HIR-992.

The score check compares a change's readings of the dev test postings with an earlier run
and stops the change on a drop past a fixed line (0.02 on a skill score, more than 2
postings flipping on a yes/no fact). Nobody had measured how much two runs of an
unchanged reader differ, so nobody knew whether those lines sit above or inside the noise.
This report measures it, from stored readings of one reader, and says:

- per score: its value in each reading, and the spread between readings;
- per yes/no fact (seniority, German, degree, production, production quote): how many
  postings the readings disagree on, and which ones;
- the smallest real drop the check could tell from noise with the postings it has, when it
  compares 3 readings of each side (the check's current shape);
- how many postings it would need to tell a 2-point (0.02) and a 1-point (0.01) drop from
  noise.

How the last two are worked out. Both sides read the same postings, so posting-to-posting
difficulty cancels and only the reader's own disagreement with itself is noise. For a
yes/no fact that noise comes straight from each posting: one right in a share p of its
readings adds p(1 - p) to the variance, and the variance of one reading's accuracy over n
postings is the sum of those over n². The skill scores pool every mention, so they are not
a sum over postings; their spread is taken from the readings themselves (the sample
standard deviation), which is rougher with few readings. Either way the spread of one
reading's score is `sd`, and the difference between two averages of k readings each has
spread sd * sqrt(2 / k). A drop is "seen" when it is bigger than 1.96 of those spreads (the
95% range step 2 of the ticket will use) in 80% of checks, which adds 0.84 more:
smallest drop = (1.96 + 0.84) * sd * sqrt(2 / k). The spread shrinks with the square root
of the number of postings, so seeing a drop D needs n * (smallest drop / D)² postings,
assuming new postings are as unstable as today's on average.

Usage:
    uv run python scripts/eval_noise.py <run_id|path> [<run_id|path> ...]
    uv run python scripts/eval_noise.py <run> --compare-readings 3   # the check's shape (default)

Every repeat of every run given is one reading. The runs must have measured the same
extractor (same instructions, skill list and model), under the same output cap, on the same
test postings; mixing two would charge a real change to noise, so the script refuses.

Does NOT: call the model, write anything, change a stop line, or read held-out runs.

Each run's stored yes/no scores must also come back when its readings are rescored against
today's answer keys, or a relabelled posting would be counted as the reader disagreeing
with itself; a run that fails that is refused too.
"""

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_table  # noqa: E402
from app.evaluation import ATTRIBUTE_METRICS, METRICS  # noqa: E402

# 95% two-sided (the range step 2 will use) and 80% chance of catching a real drop.
Z_SEEN = 1.96
Z_POWER = 0.8416
TARGET_DROPS = (0.02, 0.01)

# Scores judged on only some postings, and the reading's count of those postings (HIR-1197).
# Skill groups are scored only on postings whose key has reviewed groups (22 of 74 in
# December); sizing them by every posting overstated the labelling needed about 3.4 times.
SCORED_ON = {"group_f1": "group_n"}

# Plain names for the reader, in the order the table lists them.
PLAIN = {
    "precision": "skills found that are right (precision)",
    "recall": "skills in the key that were found (recall)",
    "f1": "skills overall (F1)",
    "requirement_accuracy": "must-have vs nice-to-have",
    "seniority_accuracy": "seniority",
    "german_accuracy": "German",
    "degree_accuracy": "degree",
    "production_accuracy": "production experience",
    "production_signal_agreement": "production quote",
    "grounding_accuracy": "quotes found in the posting",
    "group_f1": "skill groups (F1)",
    "rank_spearman": "skill ranking (correlation)",
    "top10_overlap": "top-ten skills shared",
}


# ---------------------------------------------------------------- pure statistics


def reading_values(summaries: list[dict]) -> dict[str, list[float]]:
    """{metric: [value per reading]} over every repeat of every run, None skipped."""
    out: dict[str, list[float]] = {m: [] for m in METRICS}
    for s in summaries:
        for r in s.get("runs") or []:
            for m in METRICS:
                if r.get(m) is not None:
                    out[m].append(r[m])
    return out


def postings_scored(summaries: list[dict], metric: str, n_postings: int) -> int:
    """How many postings a score was judged on: all of them, or for a score in SCORED_ON the
    largest count any reading recorded (a reading that failed on one posting scores one fewer,
    but the postings that carry the answer are still the larger number)."""
    key = SCORED_ON.get(metric)
    if key is None:
        return n_postings
    counts = [r[key] for s in summaries for r in s.get("runs") or [] if r.get(key) is not None]
    return max(counts) if counts else n_postings


def posting_variance(hits: list[bool | None]) -> float | None:
    """One posting's reading-to-reading variance on a yes/no fact, unbiased.

    p(1 - p) with the m / (m - 1) correction, so a posting right in 2 of 3 readings is not
    read as less noisy than it is. None with fewer than two scored readings.
    """
    scored = [h for h in hits if h is not None]
    m = len(scored)
    if m < 2:
        return None
    p = sum(scored) / m
    return p * (1 - p) * m / (m - 1)


def attribute_sd(by_golden: dict[str, list[bool | None]]) -> tuple[float | None, int]:
    """The spread of one reading's accuracy on a fact, from its postings' own variances.

    Returns (sd, n postings). sd is None when no posting has two scored readings.
    """
    variances = [v for hits in by_golden.values() if (v := posting_variance(hits)) is not None]
    n = len(variances)
    if not n:
        return None, 0
    return math.sqrt(sum(variances)) / n, n


def unstable(by_golden: dict[str, list[bool | None]]) -> list[tuple[str, int, int]]:
    """Postings whose readings disagree on a fact: (golden_id, right, scored), worst first."""
    out = []
    for gid, hits in by_golden.items():
        scored = [h for h in hits if h is not None]
        right = sum(scored)
        if 0 < right < len(scored):
            out.append((gid, right, len(scored)))
    return sorted(out, key=lambda t: (abs(t[1] / t[2] - 0.5), t[0]))


def smallest_drop(sd: float | None, k: int) -> float | None:
    """The smallest real drop a k-against-k comparison sees in 80% of checks at 95%."""
    if sd is None:
        return None
    return (Z_SEEN + Z_POWER) * sd * math.sqrt(2 / k)


def postings_needed(drop_now: float | None, n: int, target: float) -> int | None:
    """Postings needed for `target` to be the smallest drop seen, at today's instability.

    None when the readings never disagreed: there is no spread to size against, and a
    count worked out from zero would read as "one posting is enough".
    """
    if not drop_now or not n:  # no spread seen: nothing to size against
        return None
    return max(1, math.ceil(n * (drop_now / target) ** 2))


def noise_rows(
    summaries: list[dict],
    hits: dict[str, dict[str, list[bool | None]]],
    n_postings: int,
    k: int = 3,
) -> list[dict]:
    """One row per score: readings, spread, the smallest drop seen, postings needed.

    `hits` is {metric: {golden_id: [hit per reading]}} for the yes/no facts; those rows take
    their spread from the postings, every other row from the readings themselves.
    """
    values = reading_values(summaries)
    rows = []
    for m in METRICS:
        vals = values[m]
        row = {
            "metric": m,
            "readings": len(vals),
            "mean": statistics.fmean(vals) if vals else None,
            "min": min(vals) if vals else None,
            "max": max(vals) if vals else None,
            "reading_sd": statistics.stdev(vals) if len(vals) >= 2 else None,
        }
        if m in ATTRIBUTE_METRICS and m in hits:
            sd, n = attribute_sd(hits[m])
            row.update(
                sd=sd,
                n=n,
                sd_from="postings",
                unstable=unstable(hits[m]),
            )
        else:
            row.update(
                sd=row["reading_sd"],
                n=postings_scored(summaries, m, n_postings),
                sd_from="readings",
            )
        row["smallest_drop"] = smallest_drop(row["sd"], k)
        row["needed"] = {
            t: postings_needed(row["smallest_drop"], row["n"], t) for t in TARGET_DROPS
        }
        rows.append(row)
    return rows


# ---------------------------------------------------------------- report


def _f(x: float | None, digits: int = 3) -> str:
    return "—" if x is None else f"{x:.{digits}f}"


def _pts(x: float | None) -> str:
    """A score difference in points, where 1 point is 0.01."""
    return "—" if x is None else f"{x * 100:.1f}"


def _needed(x: int | None) -> str:
    return "—" if x is None else f"{x:,}"


def render(rows: list[dict], meta: dict, k: int) -> str:
    out = [
        "## How much identical readings differ (HIR-992 step 1)",
        "",
        f"- reader: extractor `{meta['extractor_version']}`, model `{meta['model']}`, "
        f"skill list v{meta['taxonomy_version']}",
        f"- {meta['readings']} readings of {meta['n_goldens']} test postings, from "
        + ", ".join(f"`{r}`" for r in meta["runs"]),
        f'- "smallest drop seen": the drop a check of {k} readings against {k} readings '
        "would catch 8 times in 10, at 95% confidence. 1 point = 0.01.",
        "",
        "| score | readings | low – high | spread of one reading (pts) | "
        f"smallest drop seen, {k} v {k} (pts) | postings judged | needed for 2 pts | needed for 1 pt |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        name = PLAIN.get(r["metric"], r["metric"])
        src = "" if r["sd_from"] == "readings" else " ¹"
        out.append(
            f"| {name} | {r['readings']} | {_f(r['min'])} – {_f(r['max'])} | "
            f"{_pts(r['sd'])}{src} | {_pts(r['smallest_drop'])} | {r['n']} | "
            f"{_needed(r['needed'][0.02])} | {_needed(r['needed'][0.01])} |"
        )
    out += [
        "",
        "¹ Yes/no facts: spread worked out from how often each posting's readings disagree, "
        "which is steadier than the spread of a handful of readings. Every other score: "
        "the spread of the readings themselves.",
        "",
        "### Postings whose readings disagree",
        "",
    ]
    any_unstable = False
    for r in rows:
        if "unstable" not in r:
            continue
        name = PLAIN.get(r["metric"], r["metric"])
        if r["unstable"]:
            any_unstable = True
            items = ", ".join(f"`{g}` ({a} of {b} right)" for g, a, b in r["unstable"])
            out.append(f"- **{name}** — {len(r['unstable'])} of {r['n']}: {items}")
        else:
            out.append(f"- **{name}** — none of {r['n']}")
    if not any_unstable:
        out.append("")
        out.append("Every posting got the same answer in every reading on every yes/no fact.")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- thin I/O


def merged_hits(
    per_run: list[dict[str, dict[str, list[bool | None]]]],
) -> dict[str, dict[str, list[bool | None]]]:
    """Every run's per-reading hits, concatenated: {metric: {golden_id: [hit per reading]}}."""
    out: dict[str, dict[str, list[bool | None]]] = {}
    for run_hits in per_run:
        for metric, by_golden in run_hits.items():
            for gid, hs in by_golden.items():
                out.setdefault(metric, {}).setdefault(gid, []).extend(hs)
    return out


def scored_against_todays_keys(
    run_dirs: list[Path], summaries: list[dict], goldens: dict[str, dict]
) -> list[dict[str, dict[str, list[bool | None]]]]:
    """Each run's per-reading hits, rescored against today's answer keys (HIR-1246).

    A test posting relabelled since a run was scored would show up as that reader
    disagreeing with itself. So each run's stored yes/no scores must come back exactly when
    its readings are rescored today (`eval_table.reproduces_stored`, the check the score
    check uses before it counts flips); a run that fails, or kept no per-posting readings to
    rescore, is refused.
    """
    per_run = []
    for d, s in zip(run_dirs, summaries):
        hits = eval_table.per_golden_hits(d, goldens)
        if not any(hits.values()):
            raise SystemExit(
                f"run {d.name} kept no per-posting readings, so it cannot be checked against "
                "today's answer keys; a relabelled posting would be counted as noise"
            )
        if not eval_table.reproduces_stored(s, hits):
            raise SystemExit(
                f"run {d.name} was scored against older answer keys: rescored today its "
                "yes/no scores come out different, so a relabelled posting would be counted "
                "as noise"
            )
        per_run.append(hits)
    return per_run


def load(args_runs: list[str]) -> tuple[list[Path], list[dict]]:
    paths = [eval_table.resolve_run(a) for a in args_runs]
    summaries = [json.loads(p.read_text()) for p in paths]
    for s in summaries:
        if (s.get("meta") or {}).get("split") != "dev":
            raise SystemExit("only dev runs: the held-out postings stay sealed (AGENTS.md)")
    versions = {(s.get("meta") or {}).get("extractor_version") for s in summaries}
    if len(versions) != 1:
        raise SystemExit(
            f"these runs measured different readers ({', '.join(sorted(map(str, versions)))}); "
            "a real change would be counted as noise"
        )
    # The extractor fingerprint does not encode the output cap (evals/experiments/README.md),
    # and a cut-off reading scores nothing: a 4096 and an 8192 run of one reader differ by
    # far more than noise (HIR-1197). A run that did not record its cap is its own value.
    caps = {(s.get("meta") or {}).get("max_tokens") for s in summaries}
    if len(caps) != 1:
        named = ", ".join(sorted("not recorded" if c is None else str(c) for c in caps))
        raise SystemExit(
            f"these runs used different output caps ({named}); "
            "readings cut off by the smaller cap would be counted as noise"
        )
    sets = {posting_set(p.parent, s) for p, s in zip(paths, summaries)}
    if len(sets) != 1:
        sizes = ", ".join(sorted({str(len(x)) for x in sets}))
        raise SystemExit(
            f"these runs read different sets of test postings (sizes {sizes}); "
            "their scores are not comparable reading to reading"
        )
    return [p.parent for p in paths], summaries


def posting_set(run_dir: Path, summary: dict) -> frozenset[str]:
    """The test postings a run read: the golden ids in its predictions, or, when it kept
    none, as many placeholders as it says it read (so a 20- and a 48-posting run differ)."""
    pred = run_dir / "predictions.jsonl"
    ids = set()
    if pred.is_file():
        for line in pred.read_text().splitlines():
            if line.strip():
                gid = json.loads(line).get("golden_id")
                if gid:
                    ids.add(gid)
    if ids:
        return frozenset(ids)
    n = (summary.get("meta") or {}).get("n_goldens") or 0
    return frozenset(f"#{i}" for i in range(n))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", help="run ids or paths of runs of one reader")
    ap.add_argument(
        "--compare-readings",
        type=int,
        default=3,
        help="readings on each side of the check being sized (default 3, today's check)",
    )
    args = ap.parse_args(argv)

    run_dirs, summaries = load(args.runs)
    goldens = eval_table.load_goldens()
    hits = merged_hits(scored_against_todays_keys(run_dirs, summaries, goldens))
    first = summaries[0]["meta"]
    meta = {
        "extractor_version": first.get("extractor_version"),
        "model": first.get("model"),
        "taxonomy_version": first.get("taxonomy_version"),
        "n_goldens": first.get("n_goldens"),
        "readings": sum(len(s.get("runs") or []) for s in summaries),
        "runs": [d.name for d in run_dirs],
    }
    rows = noise_rows(summaries, hits, first.get("n_goldens") or 0, args.compare_readings)
    print(render(rows, meta, args.compare_readings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
