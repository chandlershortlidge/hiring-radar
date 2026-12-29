"""Build the score table a PR needs when it changes the extractor or the skill list.

AGENTS.md "The eval gate": any diff touching `app/extract.py` or `taxonomy/skills.json`
runs the dev eval, pastes this table into the PR body, and commits its own
`evals/results/<run_id>/` as the baseline for the next such change. This script exists so
that table is the same table every time — it finds the baseline itself and compares every
aggregate metric.

Two stop lines, because the metrics carry very different amounts of evidence (HIR-164,
DECISIONS 2026-11-04):

- the per-Golden attribute scores (seniority, German, degree, production, and since HIR-169
  the production quote) are gated on **Goldens that flipped right -> wrong**, more than 2
  stopping the merge. One Golden is 0.05 of a yes/no score on a 20-Golden set, so a
  fractional threshold could not tell one unlucky posting from a real regression.
- the skill scores pool hundreds of mentions a run and keep the **0.02** drop rule —
  except the two ranking scores (top-ten agreement, rank correlation), which are one number
  per run over the whole set, swing more than 0.02 between identical runs, and since
  HIR-184 are never judged on their drop (DECISIONS 2026-12-01).
- the top ten is gated on **skills lost** instead (HIR-135, DECISIONS 2026-12-15): a
  skill from the answer keys' top ten that the model's top ten holds in two or more fewer
  readings than the baseline stops the merge. The rule is `app.top_skills` (HIR-288);
  this script only feeds it each run's per-reading top tens, cut to the same number of
  readings on both sides.

When the two runs measured different skill lists, the table says so: part of the delta may
have arrived with a skill-list change merged from main rather than with this branch. The
eval runs once per change and is not repeated when another change merges first (HIR-184).

Flips are recomputed from each run's `predictions.jsonl` through the same
`app.evaluation.attribute_hits` the run scored with, over the Goldens both runs scored. If
rescoring no longer reproduces what a run recorded, its Goldens were relabelled since, the
runs are not comparable Golden by Golden, and the table says so and falls back to 0.02.

Usage:
    uv run python scripts/eval_table.py <run_id|path>        # the table for the PR body
    uv run python scripts/eval_table.py --version-check      # may this PR skip the eval?

The baseline is the newest dev run committed on **main** (`origin/main`) under
`evals/results/` that was made *before* the run being reported (run ids are
timestamp-prefixed, so newest is last in sort order), read from main's tree. A run main
gained after this one is never the baseline (HIR-1108): it may hold another change that
merged meanwhile, and measuring against it could stop a good change. A run on a pull request is therefore never compared with an earlier run of
the same pull request, which lives only on its branch (HIR-987: a second run measured against
the first read "nothing fell" although it was still worse than main). Uncommitted result
directories are ignored on purpose: the baseline has to be something the next branch will
also see. When main cannot be read at all, the newest committed dev run on the branch is
used and the table says so in words. Main's copy of the baseline is written to a temporary
folder that is removed before the script exits.

`--version-check` serves the gate's one exemption. It prints the branch's
`extractor_version` and the one the baseline run measured. When they are equal, the
committed baseline already scored this exact extractor — prompt, tool schema, model id and
taxonomy all identical — so a fresh run cannot produce new information and the PR may skip
it by quoting the output. When they differ, the eval runs.

Does NOT: call the model, run the eval, write anything that outlives the run, or read held-out runs (held-out is
release-only, AGENTS.md). Pure comparison plus a thin git/file reader.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_REF = "origin/main"

# AGENTS.md "Stop and ask": a *skill* metric down more than this against the last committed
# run stops the merge. The skill scores pool hundreds of mentions a run, so a fractional
# threshold means something on them.
STOP_DROP = 0.02

# AGENTS.md "The eval gate" (HIR-164, HIR-169): the per-Golden attribute scores are gated on
# Goldens that flipped right -> wrong instead, and more than this many stops the merge. On a
# 20-Golden dev set one Golden is 0.05 of a yes/no score, so STOP_DROP was smaller than the
# smallest move the measurement can make and every single flip fired it. A count says what
# happened and stays meaningful as the set grows. See DECISIONS 2026-11-04.
STOP_FLIPS = 2

# HIR-184, DECISIONS 2026-12-01: the two ranking scores are reported but never stop the
# merge. Each is one number per run over the whole set — one skill swapping places in the
# top ten is 0.033 of top10_overlap by itself — and top10_overlap ranged 0.700-0.833 across
# four runs of the same extractor on 5 Nov, six times the stop line.
RANK_METRICS = ("rank_spearman", "top10_overlap")

# HIR-135, DECISIONS 2026-12-15: the top-ten row is judged on skills that dropped out of
# the model's top ten (app.top_skills, HIR-288), never on its overlap number's drop.
TOP_TEN_METRIC = "top10_overlap"

# HIR-1289 (Rule 2): micro F1 gets a tighter noise band and a hard pinned floor below
# settled 105-golden dev F1 (x2-17f8a6bbf0: 0.960 3-repeat baseline, 0.956 5-repeat noise
# mean, range 0.946-0.960, SD 0.5 pts/reading) to prevent slow downward ratchet drift.
F1_METRIC = "f1"
F1_NOISE_BAND = 0.005
F1_FLOOR = 0.945

# Subtracting two means gives float noise in the last bits (0.90 - 0.88 lands at
# 0.020000000000000018), which would make a drop of exactly the stop line read as "more
# than" it. The scores have three meaningful decimals; this is far below that.
_EPS = 1e-9


def _is_regression(delta: float, threshold: float) -> bool:
    """A fall further than the stop line. Strictly greater, so a drop of exactly the
    threshold passes — AGENTS.md says "down more than 0.02"."""
    return -delta > threshold + _EPS


# ---------------------------------------------------------------- pure comparison


def compare(current: dict, baseline: dict | None) -> list[dict]:
    """One row per aggregate metric: its mean now, its mean in the baseline, the delta.

    Metric order follows `current`, then any metric only the baseline had (so a metric
    dropped from the suite still shows up rather than vanishing from the gate). A metric
    missing on either side gets `None` and no delta — never a delta against zero.
    """
    cur_agg = current.get("aggregate") or {}
    base_agg = (baseline or {}).get("aggregate") or {}

    names = list(cur_agg) + [m for m in base_agg if m not in cur_agg]
    rows = []
    for name in names:
        now = (cur_agg.get(name) or {}).get("mean")
        was = (base_agg.get(name) or {}).get("mean")
        delta = None if now is None or was is None else now - was
        rows.append({"metric": name, "current": now, "baseline": was, "delta": delta})
    return rows


# ---------------------------------------------------------------- flipped Goldens


def _majority(hits: list[bool | None]) -> bool | None:
    """Right in most of a run's scored repeats. None when they tie, or there are none.

    A tie is not evidence either way, so such a Golden is left out of both flip counts
    rather than guessed at. A None is a repeat that did not score this Golden (the
    production quote is scored only when the class was right, HIR-169) and is skipped.
    """
    yes = sum(1 for h in hits if h is True)
    no = sum(1 for h in hits if h is False)
    return None if yes == no else yes > no


def per_golden_hits(run_dir: Path, goldens: dict[str, dict]) -> dict[str, dict[str, list[bool]]]:
    """{metric: {golden_id: [hit per repeat]}} for one run's stored predictions.

    The list holds one entry per repeat, None where that repeat did not score the Golden,
    so position i is always repeat i — the production quote is scored in some repeats and
    not others, and dropping the gaps would shift later repeats onto the wrong index.
    A Golden no repeat scored on a metric is left out of that metric.

    Reads `predictions.jsonl` and scores it through `app.evaluation.attribute_hits`, the same
    function the run itself scored with, so the gate cannot grade attributes by its own rules.
    Goldens the run scored but we no longer have a label file for are skipped.
    """
    sys.path.insert(0, str(ROOT))
    from app.evaluation import ATTRIBUTE_METRICS, attribute_hits  # noqa: PLC0415

    out: dict[str, dict[str, list[bool]]] = {m: {} for m in ATTRIBUTE_METRICS}
    path = run_dir / "predictions.jsonl"
    if not path.is_file():
        return {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        g = goldens.get(row.get("golden_id"))
        if g is None:
            continue
        for metric, hit in attribute_hits(g, row).items():
            out[metric].setdefault(row["golden_id"], []).append(hit)
    return {
        m: {gid: v for gid, v in by_golden.items() if any(h is not None for h in v)}
        for m, by_golden in out.items()
    }


def reproduces_stored(summary: dict, hits: dict[str, dict[str, list[bool]]]) -> bool:
    """Does rescoring the stored predictions give back the accuracies the run recorded?

    Goldens get relabelled — attributes were added to the set after October's runs, and
    seniority labels were revised — so rescoring an old run against today's labels can
    silently produce numbers that run never saw. When that happens the two runs are not
    comparable Golden by Golden and the flip count would be fiction, so the gate says so and
    falls back to the delta rule instead of reporting it.

    Compares each repeat's accuracy per attribute against `summary["runs"][i]`.
    """
    runs = summary.get("runs") or []
    if not runs or not hits:
        return False
    for i, stored in enumerate(runs):
        for metric, by_golden in hits.items():
            scored = [v[i] for v in by_golden.values() if len(v) > i and v[i] is not None]
            mine = (sum(1 for x in scored if x) / len(scored)) if scored else None
            theirs = stored.get(metric)
            if mine is None or theirs is None:
                if mine is not None or theirs is not None:
                    return False
            elif abs(mine - theirs) > 1e-9:
                return False
    return True


def flip_counts(
    current_dir: Path,
    baseline_dir: Path,
    goldens: dict[str, dict],
    current_summary: dict,
    baseline_summary: dict,
) -> dict[str, dict] | None:
    """Per attribute: how many Goldens went right -> wrong, and how many wrong -> right.

    Only Goldens *both* runs scored are counted, so growing the dev set never reads as a
    regression. Returns None when the count cannot be trusted — predictions missing, or
    either run failing `reproduces_stored` — and the caller then falls back to STOP_DROP.
    """
    detail = flip_detail(current_dir, baseline_dir, goldens, current_summary, baseline_summary)
    if detail is None:
        return None
    return {m: {k: v for k, v in d.items() if k != "worse_ids"} for m, d in detail.items()}


def flip_detail(
    current_dir: Path,
    baseline_dir: Path,
    goldens: dict[str, dict],
    current_summary: dict,
    baseline_summary: dict,
) -> dict[str, dict] | None:
    """`flip_counts` plus, per attribute, which Goldens went right -> wrong (`worse_ids`,
    sorted). A second run confirms an attribute stop only on the same Goldens (HIR-1034)."""
    cur = per_golden_hits(current_dir, goldens)
    base = per_golden_hits(baseline_dir, goldens)
    if not cur or not base:
        return None
    if not (reproduces_stored(current_summary, cur) and reproduces_stored(baseline_summary, base)):
        return None

    out = {}
    for metric, cur_by_golden in cur.items():
        base_by_golden = base.get(metric) or {}
        worse_ids = []
        better = 0
        shared = sorted(cur_by_golden.keys() & base_by_golden.keys())
        for gid in shared:
            now = _majority(cur_by_golden[gid])
            was = _majority(base_by_golden[gid])
            if now is None or was is None or now == was:
                continue
            if was and not now:
                worse_ids.append(gid)
            else:
                better += 1
        out[metric] = {
            "worse": len(worse_ids),
            "better": better,
            "n": len(shared),
            "worse_ids": worse_ids,
        }
    return out


def annotate_flips(rows: list[dict], flips: dict[str, dict] | None) -> list[dict]:
    """Attach each attribute row's flip counts. Rows without one keep the delta rule."""
    for r in rows:
        if flips and r["metric"] in flips:
            r["flips"] = flips[r["metric"]]
    return rows


# ---------------------------------------------------------------- top-ten skills lost


def _readings_holding(tops: list[list[str]], skill: str) -> int:
    return sum(1 for top in tops if skill in top)


def top_ten_lost(current: dict, baseline: dict | None) -> dict | None:
    """Which answer-key top-ten skills dropped out of the model's top ten (HIR-135).

    Both runs are cut to the readings (repeats) they both have, so a run read three times
    is never counted against one read once (Chandler, HIR-135 comment of 5 Nov). The
    decision is `app.top_skills.find_skills_dropped_from_top_10_skills`; this only feeds it.

    Returns {"repeats": n, "lost": [...], "slipped": [...]}, each entry
    {"skill", "baseline", "current"} in readings; "slipped" are the skills whose count
    fell but not far enough to be lost, shown and never a stop. None when a run carries
    no per-reading top ten, so the check cannot be made.
    """
    sys.path.insert(0, str(ROOT))
    from app.top_skills import find_skills_dropped_from_top_10_skills  # noqa: PLC0415

    cur_runs = (current or {}).get("runs") or []
    base_runs = (baseline or {}).get("runs") or []
    n = min(len(cur_runs), len(base_runs))
    if n == 0:
        return None
    cur_runs, base_runs = cur_runs[:n], base_runs[:n]
    if any(r.get("pred_top") is None for r in cur_runs + base_runs):
        return None
    expected = cur_runs[0].get("gold_top")
    if not expected:
        return None

    new = [list(r["pred_top"]) for r in cur_runs]
    old = [list(r["pred_top"]) for r in base_runs]
    lost = find_skills_dropped_from_top_10_skills(expected, old, new)

    def entry(skill):
        return {
            "skill": skill,
            "baseline": _readings_holding(old, skill),
            "current": _readings_holding(new, skill),
        }

    fell = [entry(s) for s in expected if s not in lost]
    return {
        "repeats": n,
        "lost": [entry(s) for s in lost],
        "slipped": [e for e in fell if e["current"] < e["baseline"]],
    }


def annotate_top_ten(rows: list[dict], top_ten: dict | None) -> list[dict]:
    """Attach the skills-lost count to the top-ten row, the one place it is judged."""
    for r in rows:
        if r["metric"] == TOP_TEN_METRIC and top_ten is not None:
            r["top_ten"] = top_ten
    return rows


def _f1_stop_reason(
    row: dict,
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
    threshold: float = STOP_DROP,
) -> str | None:
    """Return the stop reason for an `f1` row, or None if it passes."""
    cur = row.get("current")
    delta = row.get("delta")
    if f1_floor is not None and cur is not None and cur < f1_floor - _EPS:
        return f"below floor {f1_floor:.3f}"
    band = f1_noise_band if f1_noise_band is not None else threshold
    if delta is not None and _is_regression(delta, band):
        return f"down past noise band {band:.3f}"
    return None


def regressions(
    rows: list[dict],
    threshold: float = STOP_DROP,
    flip_limit: int = STOP_FLIPS,
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
) -> list[dict]:
    """The rows that stop the merge.

    A row carrying flip counts (the per-Golden attributes) is judged on them: more than
    `flip_limit` Goldens going right -> wrong. The ranking scores (`RANK_METRICS`) never
    stop it on their drop; the top-ten row stops it when it carries a skill lost from the
    model's top ten (HIR-135). The `f1` row stops when it breaches the hard `f1_floor`
    OR drops past `f1_noise_band` (HIR-1289). Every other row keeps the delta rule, and
    so does an attribute row whose flips could not be counted.
    """
    bad = []
    for r in rows:
        if r["metric"] in RANK_METRICS:
            if (r.get("top_ten") or {}).get("lost"):
                bad.append(r)
            continue
        if r["metric"] == F1_METRIC:
            if _f1_stop_reason(
                r, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold
            ):
                bad.append(r)
            continue
        if r.get("flips") is not None:
            if r["flips"]["worse"] > flip_limit:
                bad.append(r)
        elif r["delta"] is not None and _is_regression(r["delta"], threshold):
            bad.append(r)
    return bad


def needs_confirmation(
    rows: list[dict],
    threshold: float = STOP_DROP,
    flip_limit: int = STOP_FLIPS,
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
) -> bool:
    """True when a second eval run must run: any stop-line hit OR any negative ΔF1 < 0.

    Closes the ratchet-drift loophole where repeated small dips inside the noise band
    could slowly erode F1 without triggering confirmation (HIR-1289).
    """
    if regressions(rows, threshold, flip_limit, f1_floor=f1_floor, f1_noise_band=f1_noise_band):
        return True
    for r in rows:
        if r["metric"] == F1_METRIC and r.get("delta") is not None and r["delta"] < -_EPS:
            return True
    return False


def check_target_metric(
    rows: list[dict],
    target_metric: str | None,
    second_rows: list[dict] | None = None,
) -> dict | None:
    """Verify a declared `target_metric` strictly improved (delta > 0, or positive mean across 2 runs)."""
    if not target_metric:
        return None
    r1 = next((r for r in rows if r["metric"] == target_metric), None)
    if r1 is None or r1.get("delta") is None:
        return {
            "metric": target_metric,
            "improved": False,
            "why": f"declared target metric `{target_metric}` has no delta in the first run",
        }
    d1 = r1["delta"]
    if second_rows is None:
        ok = d1 > _EPS
        return {
            "metric": target_metric,
            "improved": ok,
            "why": f"Δ={d1:+.3f}" + (" (improved)" if ok else " (did not improve)"),
        }
    r2 = next((r for r in second_rows if r["metric"] == target_metric), None)
    if r2 is None or r2.get("delta") is None:
        return {
            "metric": target_metric,
            "improved": False,
            "why": f"declared target metric `{target_metric}` has no delta in the second run",
        }
    d2 = r2["delta"]
    mean_d = (d1 + d2) / 2
    ok = mean_d > _EPS
    return {
        "metric": target_metric,
        "improved": ok,
        "why": (
            f"mean Δ={mean_d:+.3f} across both runs ({d1:+.3f}, {d2:+.3f})"
            + (" (improved)" if ok else " (did not improve)")
        ),
    }


# ---------------------------------------------------------------- a second run confirms a stop


def confirm(
    first_rows: list[dict],
    second_rows: list[dict],
    threshold: float = STOP_DROP,
    flip_limit: int = STOP_FLIPS,
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
    target_metric: str | None = None,
) -> list[dict]:
    """Which of the first run's stops (or F1 dips) the second run confirms (HIR-1034, HIR-1289).

    Both runs are compared with the same baseline (main's newest run made before the first
    of the two, HIR-1108), never with each other. One entry per row the first run stopped
    (plus `f1` if ΔF1 < 0 in run 1), in its order: {"metric", "confirmed", "why"}.

    - An attribute row judged on flips in both runs is confirmed only when more than
      `flip_limit` of the *same* Goldens went right -> wrong in both: identical requests
      read differently from run to run, so a different three each time is noise.
    - An `f1` stop or dip is confirmed when BOTH runs breach `f1_floor` / `f1_noise_band`,
      OR when the mean across both runs falls below `f1_floor` or drops past `f1_noise_band`.
    - Every other row (a skill score, the top-ten check, an attribute whose flips could
      not be counted in one run) is confirmed when the second run's row is past its own
      line too.
    - When `target_metric` is provided, requires positive mean delta across both runs.
    """
    second = {r["metric"]: r for r in second_rows}
    candidates = list(
        regressions(
            first_rows, threshold, flip_limit, f1_floor=f1_floor, f1_noise_band=f1_noise_band
        )
    )
    seen = {r["metric"] for r in candidates}
    if F1_METRIC not in seen:
        f1_r1 = next((r for r in first_rows if r["metric"] == F1_METRIC), None)
        if f1_r1 is not None and f1_r1.get("delta") is not None and f1_r1["delta"] < -_EPS:
            candidates.append(f1_r1)
            seen.add(F1_METRIC)

    out = []
    for r1 in candidates:
        metric = r1["metric"]
        r2 = second.get(metric)
        ids1 = (r1.get("flips") or {}).get("worse_ids")
        ids2 = ((r2 or {}).get("flips") or {}).get("worse_ids")
        if metric == F1_METRIC:
            reason1 = _f1_stop_reason(
                r1, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold
            )
            reason2 = (
                _f1_stop_reason(
                    r2, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold
                )
                if r2 is not None
                else None
            )
            if r2 is None:
                confirmed = bool(reason1)
                why = f"first run {_stop_name(r1)}; the second run has no such score"
            else:
                both_breach = bool(reason1) and bool(reason2)
                c1, c2 = r1.get("current"), r2.get("current")
                d1, d2 = r1.get("delta"), r2.get("delta")
                mean_cur = (c1 + c2) / 2 if c1 is not None and c2 is not None else None
                mean_delta = (d1 + d2) / 2 if d1 is not None and d2 is not None else None
                mean_reason = _f1_stop_reason(
                    {"metric": F1_METRIC, "current": mean_cur, "delta": mean_delta},
                    f1_floor=f1_floor,
                    f1_noise_band=f1_noise_band,
                    threshold=threshold,
                )
                confirmed = both_breach or bool(mean_reason)
                if both_breach:
                    why = f"past the line in both runs: first {_stop_name(r1)}, second {_stop_name(r2)}"
                elif mean_reason:
                    mean_cur_s = _fmt(mean_cur)
                    mean_d_s = "—" if mean_delta is None else f"{mean_delta:+.3f}"
                    why = (
                        f"mean across both runs is {mean_reason} "
                        f"(mean f1={mean_cur_s}, mean Δ={mean_d_s}; "
                        f"first {_row_state(r1)}, second {_row_state(r2)})"
                    )
                else:
                    why = (
                        f"not confirmed across both runs: first {_row_state(r1)}, "
                        f"second {_row_state(r2)}"
                    )
        elif ids1 is not None and ids2 is not None:
            same = sorted(set(ids1) & set(ids2))
            confirmed = len(same) > flip_limit
            listed = f": {', '.join(same)}" if same else ""
            why = (
                f"{len(same)} of the same Goldens worse in both runs{listed} "
                f"({len(ids1)} in the first, {len(ids2)} in the second); "
                f"more than {flip_limit} stops the change"
            )
        else:
            confirmed = r2 is not None and bool(
                regressions(
                    [r2], threshold, flip_limit, f1_floor=f1_floor, f1_noise_band=f1_noise_band
                )
            )
            first = _stop_name(r1)
            if r2 is None:
                why = f"first run {first}; the second run has no such score"
            elif confirmed:
                why = f"past the line in both runs: first {first}, second {_stop_name(r2)}"
            else:
                why = f"past the line in the first run only: first {first}, second {_row_state(r2)}"
        out.append({"metric": metric, "confirmed": confirmed, "why": why})

    if target_metric:
        tcheck = check_target_metric(first_rows, target_metric, second_rows)
        if tcheck and not tcheck["improved"]:
            existing_idx = next(
                (i for i, o in enumerate(out) if o["metric"] == target_metric), None
            )
            if existing_idx is None:
                out.append(
                    {
                        "metric": target_metric,
                        "confirmed": True,
                        "why": f"target metric did not improve: {tcheck['why']}",
                    }
                )
            elif not out[existing_idx]["confirmed"]:
                prior = out[existing_idx]["why"]
                out[existing_idx] = {
                    "metric": target_metric,
                    "confirmed": True,
                    "why": f"target metric did not improve: {tcheck['why']} (first run check: {prior})",
                }
    return out


def _row_state(r: dict) -> str:
    """How a row that is not past its line stood, for the not-confirmed line."""
    if r.get("flips") is not None:
        return f"{r['flips']['worse']} Goldens worse"
    if r["metric"] == TOP_TEN_METRIC and r.get("top_ten") is not None:
        return "no skill lost from the top ten"
    return "—" if r.get("delta") is None else f"{r['delta']:+.3f}"


def render_confirmation(
    first_run_id: str,
    second_run_id: str,
    outcome: list[dict],
    first_table: str,
    second_table: str,
) -> str:
    """The PR body section when a second run was made: the verdict first, in words, then
    both runs' tables (HIR-1034)."""
    out = [
        "## Eval (dev)",
        "",
        f"**The score check ran twice.** The first run (`{first_run_id}`) went past a stop "
        f"line, so the eval ran once more on the same code (`{second_run_id}`). A change is "
        "stopped only where both runs agree: for an attribute score, the same Goldens worse "
        "in both runs; for a skill score, past its line in both runs. Both runs are "
        "compared with main's newest run made before the first of the two; a later run on "
        "main is not used. (HIR-1034, HIR-1108.)",
        "",
    ]
    for o in outcome:
        mark = "**confirmed**" if o["confirmed"] else "not confirmed"
        out.append(f"- `{o['metric']}`: {mark}: {o['why']}.")
    out.append("")
    stops = [o["metric"] for o in outcome if o["confirmed"]]
    if stops:
        out += [
            f"**On the stop list, do not merge:** {', '.join(stops)}, confirmed by the second run.",
            "",
        ]
    else:
        out += [
            "**No stop was confirmed by the second run, so nothing stops this change.**",
            "",
        ]
    out += [
        f"### First run: `{first_run_id}`",
        "",
        first_table.strip("\n"),
        "",
        f"### Second run: `{second_run_id}`",
        "",
        second_table.strip("\n"),
        "",
    ]
    return "\n".join(out)


def _on_delta_rule(row: dict) -> bool:
    """Whether the row's Δ is judged against the stop line, and so may be marked ⚠."""
    return row.get("flips") is None and row["metric"] not in RANK_METRICS


def _fmt(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def _fmt_delta(x: float | None, threshold: float = STOP_DROP) -> str:
    if x is None:
        return "—"
    if abs(x) < 0.0005:
        return "±0.000"
    s = f"{x:+.3f}"
    return f"**{s}** ⚠" if _is_regression(x, threshold) else s


def _fmt_delta_plain(x: float | None) -> str:
    """A delta with no stop-line marking — for a row judged on flips, where a 0.05 move is
    one Golden and marking it would say the opposite of what this gate decided."""
    if x is None:
        return "—"
    return "±0.000" if abs(x) < 0.0005 else f"{x:+.3f}"


def _fmt_flips(flips: dict | None, flip_limit: int = STOP_FLIPS) -> str:
    if flips is None:
        return "—"
    worse, better = flips["worse"], flips["better"]
    cell = f"{worse} / {better}"
    return f"**{cell}** ⚠" if worse > flip_limit else cell


def render(
    rows: list[dict],
    current: dict,
    baseline: dict | None,
    threshold: float = STOP_DROP,
    flip_limit: int = STOP_FLIPS,
    baseline_source: str | None = None,
    heading: bool = True,
    verdict: bool = True,
    cutoff: str = "this one",
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
) -> str:
    """The markdown block that goes in the PR body, verbatim.

    `baseline_source` is "main" when the baseline was read from main, "branch" when main
    could not be read and the newest run on this checkout stood in; the table says which
    in words (HIR-987). `heading` and `verdict` are off when the table is one of two runs
    and `render_confirmation` gives the heading and the verdict (HIR-1034). `cutoff` names
    the run the baseline was made before, in words: "this one" for a single run, "the first
    of the two runs" for both tables of a confirmation (HIR-1108)."""
    cm = current.get("meta") or {}
    out = ["## Eval (dev)", ""] if heading else []

    if baseline is None:
        out += [
            "No committed dev run to compare against — this run becomes the first baseline.",
            "",
        ]
        head = "| metric | this run |\n|---|---|"
        body = [f"| {r['metric']} | {_fmt(r['current'])} |" for r in rows]
    else:
        bm = baseline.get("meta") or {}
        out += [
            f"- this run: `{cm.get('run_id', '?')}` — extractor `{cm.get('extractor_version', '?')}`, "
            f"skill list v{cm.get('taxonomy_version', '?')}, model `{cm.get('model', '?')}`",
            f"- baseline: `{bm.get('run_id', '?')}` — extractor `{bm.get('extractor_version', '?')}`, "
            f"skill list v{bm.get('taxonomy_version', '?')}, model `{bm.get('model', '?')}`",
            f"- {cm.get('n_goldens', '?')} goldens × {cm.get('repeats', '?')} repeats "
            f"(baseline: {bm.get('n_goldens', '?')} × {bm.get('repeats', '?')})",
            *_compared_with(bm.get("run_id", "?"), baseline_source, cutoff),
            "",
        ]
        head = (
            "| metric | baseline | this run | Δ | Goldens worse / better |\n|---|---|---|---|---|"
        )
        body = []
        for r in rows:
            if not _on_delta_rule(r):
                dcell = _fmt_delta_plain(r["delta"])
            elif r["metric"] == F1_METRIC:
                f1_bad = _f1_stop_reason(
                    r, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold
                )
                plain = _fmt_delta_plain(r["delta"])
                dcell = f"**{plain}** ⚠" if f1_bad else plain
            else:
                dcell = _fmt_delta(r["delta"], threshold)
            body.append(
                f"| {r['metric']} | {_fmt(r['baseline'])} | {_fmt(r['current'])} | "
                f"{dcell} | {_fmt_flips(r.get('flips'), flip_limit)} |"
            )

    out += [head, *body, ""]

    gated = [r for r in rows if r.get("flips") is not None]
    if baseline is not None:
        ranked = [r["metric"] for r in rows if r["metric"] in RANK_METRICS]
        if ranked:
            out += [
                f"{' and '.join(ranked)} {'is' if len(ranked) == 1 else 'are'} never "
                "judged on the drop: one number per run, and they swing more than the stop "
                "line between identical runs. (DECISIONS 2026-12-01, HIR-184.)",
                "",
            ]
        top_row = next((r for r in rows if r["metric"] == TOP_TEN_METRIC), None)
        if top_row is not None:
            out += [_top_ten_note(top_row.get("top_ten")), ""]
        cur_tax, base_tax = cm.get("taxonomy_version"), bm.get("taxonomy_version")
        if cur_tax is not None and base_tax is not None and cur_tax != base_tax:
            out += [
                f"**The skill list differs between the two runs** (v{base_tax} → "
                f"v{cur_tax}). If this branch did not change the skill list, part of "
                "every skill delta arrived with a skill-list change merged from main, "
                "not with this branch.",
                "",
            ]
        if gated:
            out += [
                f"Attribute scores are gated on flipped Goldens — more than {flip_limit} "
                f"going right → wrong stops the merge. The skill scores keep the "
                f"{threshold} rule. (DECISIONS 2026-11-04, HIR-164.)",
                "",
            ]
        else:
            out += [
                "Flipped Goldens could not be counted for the attribute scores, so every "
                f"metric here is on the {threshold} rule. Either a run is missing its "
                "`predictions.jsonl`, or rescoring the stored predictions no longer "
                "reproduces what a run recorded — which means the Goldens were "
                "relabelled since, and the two runs are not comparable Golden by Golden.",
                "",
            ]

    bad = regressions(rows, threshold, flip_limit, f1_floor=f1_floor, f1_noise_band=f1_noise_band)
    if not verdict:
        pass
    elif bad:
        names = ", ".join(
            _stop_name(r, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold)
            for r in bad
        )
        out += [f"**On the stop list, do not merge:** {names}. Needs Chandler.", ""]
    elif baseline is not None:
        out += [
            f"Nothing over the stop line: no attribute score lost more than {flip_limit} "
            f"Goldens, no gated skill score is down more than {threshold}, and "
            f"{_top_ten_closing(rows)}.",
            "",
        ]
    return "\n".join(out)


def _compared_with(run_id: str, source: str | None, cutoff: str = "this one") -> list[str]:
    """One line saying which run this was compared with and whether it is main's.

    `cutoff` is the run the baseline was made before, in words (HIR-1108)."""
    if source == "main":
        return [
            f"- compared with: `{run_id}`, main's newest score run made before {cutoff} (a "
            "later run on main is not used) — not an earlier run of this pull request"
        ]
    if source == "branch":
        return [
            f"- compared with: `{run_id}`, the newest score run this checkout could see made "
            f"before {cutoff}. "
            "**Main could not be read, so this may be an earlier run of this same pull "
            "request rather than main's; it does not clear the change against main.**"
        ]
    return []


def _top_ten_closing(rows: list[dict]) -> str:
    """The top-ten clause of the closing line: what the check found, not what it hoped
    (HIR-904). None lost, some slipped by one reading, or not checked at all."""
    top_row = next((r for r in rows if r["metric"] == TOP_TEN_METRIC), None)
    top_ten = (top_row or {}).get("top_ten")
    if top_ten is None:
        return "the top ten was not checked: a run has no per-reading top ten"
    if top_ten["repeats"] < 2:
        return (
            "the top ten was not checked: too few readings for a skill to fall by 2 "
            "(run 3 readings)"
        )
    if top_ten["slipped"]:
        n = len(top_ten["slipped"])
        return (
            f"no skill was lost from the model's top ten, though {n} "
            f"slipped by one reading (listed above)"
        )
    return "no skill dropped out of the model's top ten"


def _stop_name(
    r: dict,
    f1_floor: float | None = F1_FLOOR,
    f1_noise_band: float | None = F1_NOISE_BAND,
    threshold: float = STOP_DROP,
) -> str:
    if r.get("flips") is not None:
        return f"{r['metric']} ({r['flips']['worse']} Goldens worse)"
    if (r.get("top_ten") or {}).get("lost"):
        skills = ", ".join(e["skill"] for e in r["top_ten"]["lost"])
        return f"{r['metric']} (lost from the top ten: {skills})"
    if r["metric"] == F1_METRIC:
        reason = _f1_stop_reason(
            r, f1_floor=f1_floor, f1_noise_band=f1_noise_band, threshold=threshold
        )
        if reason and "floor" in reason:
            d = "" if r.get("delta") is None else f", Δ={r['delta']:+.3f}"
            return f"{r['metric']} ({_fmt(r.get('current'))}{d}, {reason})"
    if r.get("delta") is None:
        return f"{r['metric']} ({_fmt(r.get('current'))})"
    return f"{r['metric']} ({r['delta']:+.3f})"


def _readings(entries: list[dict], n: int) -> str:
    return ", ".join(f"`{e['skill']}` ({e['baseline']} → {e['current']} of {n})" for e in entries)


def _top_ten_note(top_ten: dict | None) -> str:
    """The line under the table that says what the top-ten check found (HIR-135)."""
    rule = (
        "The top ten is judged on skills lost: a skill from the answer keys' top ten that "
        "the model's top ten holds in 2 or more fewer readings than the baseline stops the "
        "merge. (DECISIONS 2026-12-15, HIR-135.)"
    )
    if top_ten is None:
        return (
            f"{rule} It could not be checked: a run has no per-reading top ten, so it "
            "does not stop this merge."
        )
    n = top_ten["repeats"]
    parts = [rule, f"Compared on {n} reading{'s' if n != 1 else ''} of each run."]
    if n < 2:
        parts.append("Too few readings for any skill to fall by 2, so it cannot stop this merge.")
    if top_ten["lost"]:
        parts.append(f"**Lost:** {_readings(top_ten['lost'], n)}.")
    else:
        parts.append("No skill lost.")
    if top_ten["slipped"]:
        parts.append(f"Slipped by one reading, not a stop: {_readings(top_ten['slipped'], n)}.")
    return " ".join(parts)


# ---------------------------------------------------------------- thin I/O


def committed_dev_summaries(root: Path = ROOT) -> list[Path]:
    """Committed dev `summary.json` paths, oldest run first. Git is the source of truth —
    a result directory sitting untracked in the working tree is not a baseline."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "evals/results/*_dev_*/summary.json"],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted((root / p for p in out.split("\0") if p), key=lambda p: p.parent.name)


def load_goldens(root: Path = ROOT) -> dict[str, dict]:
    """Every Golden label file, by id. Drafts are included: `run_eval` skips them, so a run
    never scored one, and a Golden absent from a run is simply never compared."""
    out = {}
    for path in sorted((root / "evals/goldens").glob("golden_*.json")):
        g = json.loads(path.read_text())
        out[g["id"]] = g
    return out


def _stamp(run_id: str) -> str:
    """The timestamp a run id starts with (`20261216T073456Z`)."""
    return run_id.split("_", 1)[0]


def made_before(run_id: str, before: str | None) -> bool:
    """Was `run_id` made before the run `before`? True for any run when `before` is None."""
    return before is None or _stamp(run_id) < _stamp(before)


def load_baseline_path(
    root: Path = ROOT,
    exclude_run_id: str | None = None,
    exclude_run_ids: set[str] = frozenset(),
    before: str | None = None,
) -> Path | None:
    """The newest committed dev run's `summary.json` path made before the run `before`,
    skipping the run being reported (and, on a confirming run, the pull request's other
    run)."""
    skip = {*exclude_run_ids, *([exclude_run_id] if exclude_run_id else [])}
    for path in reversed(committed_dev_summaries(root)):
        if path.parent.name in skip or not made_before(path.parent.name, before):
            continue
        return path
    return None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, capture_output=True)


def main_dev_run_ids(root: Path = ROOT, ref: str = MAIN_REF) -> list[str] | None:
    """Dev run ids committed on `ref` (main), oldest first; None when `ref` cannot be read.

    Read from `ref`'s tree, not the working tree: a pull request's own runs are committed
    on its branch and must never be its baseline (HIR-987)."""
    if _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        return None
    out = _git(root, "ls-tree", "-r", "-z", "--name-only", ref, "--", "evals/results")
    if out.returncode != 0:
        return None
    ids = []
    for p in out.stdout.decode().split("\0"):
        parts = p.split("/")
        if len(parts) == 4 and parts[3] == "summary.json" and "_dev_" in parts[2]:
            ids.append(parts[2])
    return sorted(ids)


def materialize_run(root: Path, ref: str, run_id: str, workdir: Path) -> Path:
    """Copy one run's summary and predictions out of `ref` into `workdir`, so the baseline
    is main's copy even when the branch is behind main or lacks the run. The caller owns
    `workdir` and removes it (HIR-1108). Returns the copied `summary.json` path."""
    out_dir = Path(workdir) / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("summary.json", "predictions.jsonl"):
        shown = _git(root, "show", f"{ref}:evals/results/{run_id}/{name}")
        if shown.returncode == 0:
            (out_dir / name).write_bytes(shown.stdout)
    return out_dir / "summary.json"


def choose_baseline(
    root: Path = ROOT,
    exclude_run_id: str | None = None,
    ref: str | None = None,
    exclude_run_ids: set[str] = frozenset(),
    *,
    before: str | None = None,
    workdir: Path,
) -> tuple[Path | None, str]:
    """The baseline's `summary.json` path and where it came from: "main" or "branch".

    Main's newest dev run made before the run `before` when main can be read (None if main
    has none); otherwise the newest such committed dev run on this checkout, which the table
    flags as not main's. A run made after `before` is never the baseline (HIR-1108). Main's
    copy is written under `workdir`, which the caller removes."""
    ref = ref or MAIN_REF
    skip = {*exclude_run_ids, *([exclude_run_id] if exclude_run_id else [])}
    ids = main_dev_run_ids(root, ref)
    if ids is None:
        return load_baseline_path(root, exclude_run_ids=skip, before=before), "branch"
    ids = [i for i in ids if i not in skip and made_before(i, before)]
    if not ids:
        return None, "main"
    return materialize_run(root, ref, ids[-1], workdir), "main"


def load_baseline(root: Path = ROOT, exclude_run_id: str | None = None) -> dict | None:
    """The newest committed dev run, skipping the run being reported (it may already be
    committed by the time the table is built)."""
    for path in reversed(committed_dev_summaries(root)):
        if exclude_run_id and path.parent.name == exclude_run_id:
            continue
        return json.loads(path.read_text())
    return None


def resolve_run(arg: str, root: Path = ROOT) -> Path:
    """A run id, a run directory, or a path straight to a summary.json."""
    cand = Path(arg)
    for p in (cand, cand / "summary.json", root / "evals/results" / arg / "summary.json"):
        if p.is_file():
            return p
    raise SystemExit(
        f"no summary.json for {arg!r} — give a run id under evals/results/ or a path to one"
    )


def version_check(root: Path = ROOT) -> tuple[str, dict | None, bool]:
    """The branch's extractor_version, the baseline run, and whether the baseline already
    measured this exact extractor."""
    sys.path.insert(0, str(root))
    from app.extract import DEFAULT_MODEL, extractor_version  # noqa: PLC0415
    from app.taxonomy import Taxonomy  # noqa: PLC0415

    current = extractor_version(Taxonomy.load(), DEFAULT_MODEL)
    baseline = load_baseline(root)
    measured = (
        baseline is not None and (baseline.get("meta") or {}).get("extractor_version") == current
    )
    return current, baseline, measured


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", nargs="?", help="run id or path of the dev run to report")
    ap.add_argument(
        "--version-check",
        action="store_true",
        help="print whether the committed baseline already measured this "
        "extractor (the gate's one exemption)",
    )
    ap.add_argument(
        "--threshold",
        type=float,
        default=STOP_DROP,
        help=f"the stop line for a skill-score drop (default {STOP_DROP})",
    )
    ap.add_argument(
        "--flip-limit",
        type=int,
        default=STOP_FLIPS,
        help=f"Goldens an attribute score may lose before the gate stops the "
        f"merge (default {STOP_FLIPS})",
    )
    ap.add_argument(
        "--f1-floor",
        type=float,
        default=F1_FLOOR,
        help=f"hard minimum dev F1 floor (default {F1_FLOOR})",
    )
    ap.add_argument(
        "--f1-noise-band",
        type=float,
        default=F1_NOISE_BAND,
        help=f"noise band for micro F1 drop (default {F1_NOISE_BAND})",
    )
    ap.add_argument(
        "--target-metric",
        default=None,
        help="declared target metric that must strictly improve (delta > 0)",
    )
    ap.add_argument(
        "--needs-confirm-out",
        default=None,
        help="optional file to write needs_confirm=true|false (for GITHUB_OUTPUT)",
    )
    ap.add_argument(
        "--confirms",
        metavar="FIRST_RUN",
        help="RUN is a second run made because FIRST_RUN went past a stop line: stop only "
        "where both runs agree (HIR-1034)",
    )
    args = ap.parse_args(argv)

    if args.version_check:
        current, baseline, measured = version_check()
        bm = (baseline or {}).get("meta") or {}
        print(f"branch extractor_version:   {current}")
        print(
            f"baseline extractor_version: {bm.get('extractor_version', '— (no committed dev run)')}"
            f"   (run {bm.get('run_id', '—')})"
        )
        print()
        if measured:
            print(
                "MATCH — the committed baseline scored this exact extractor (prompt, tool "
                "schema,\nmodel and skill list all unchanged). A fresh dev run cannot "
                "produce new\ninformation: quote these two lines in the PR body and skip "
                "the eval."
            )
        else:
            print(
                "DIFFERENT — this branch reads postings differently from the last measured\n"
                "extractor. The eval gate applies: run scripts/run_eval.py, paste the table,\n"
                "commit the result directory."
            )
        return 0

    if not args.run:
        ap.error("give a run id (or --version-check)")

    # Main's copy of the baseline lives here only while the table is built (HIR-1108).
    with tempfile.TemporaryDirectory(prefix="eval-baseline-") as workdir:
        return report(args, Path(workdir))


def report(args, workdir: Path) -> int:
    """Print the table (or the confirmation) for `args.run`; the gate's exit code."""
    f1_floor = getattr(args, "f1_floor", F1_FLOOR)
    f1_noise_band = getattr(args, "f1_noise_band", F1_NOISE_BAND)
    target_metric = getattr(args, "target_metric", None)
    needs_confirm_out = getattr(args, "needs_confirm_out", None)

    if not args.confirms:
        run_id, current, baseline, rows, source = assess(args.run, workdir=workdir)
        print(
            render(
                rows,
                current,
                baseline,
                args.threshold,
                args.flip_limit,
                source,
                f1_floor=f1_floor,
                f1_noise_band=f1_noise_band,
            )
        )
        bad = regressions(
            rows,
            args.threshold,
            args.flip_limit,
            f1_floor=f1_floor,
            f1_noise_band=f1_noise_band,
        )
        need = needs_confirmation(
            rows,
            args.threshold,
            args.flip_limit,
            f1_floor=f1_floor,
            f1_noise_band=f1_noise_band,
        )
        if target_metric:
            tcheck = check_target_metric(rows, target_metric)
            if tcheck and not tcheck["improved"]:
                print(
                    f"**Target metric not improved:** `{target_metric}` ({tcheck['why']}). "
                    "Needs Chandler."
                )
                bad = [*bad, {"metric": target_metric}]
                need = True
        if needs_confirm_out:
            with Path(needs_confirm_out).open("a", encoding="utf-8") as fh:
                fh.write(f"needs_confirm={'true' if need else 'false'}\n")
        return 1 if bad else 0

    # HIR-1034: the first run stopped the change; this second run confirms or clears it.
    # Both are measured against the same run: main's newest made before the earlier of the
    # two (HIR-1108), excluding each other.
    exclude = {Path(args.run).name, Path(args.confirms).name}
    before = min(run_id_of(args.run), run_id_of(args.confirms), key=_stamp)
    first_id, first, base1, first_rows, src1 = assess(
        args.confirms, exclude, before=before, workdir=workdir / "first"
    )
    second_id, second, base2, second_rows, src2 = assess(
        args.run, exclude, before=before, workdir=workdir / "second"
    )
    outcome = confirm(
        first_rows,
        second_rows,
        args.threshold,
        args.flip_limit,
        f1_floor=f1_floor,
        f1_noise_band=f1_noise_band,
        target_metric=target_metric,
    )
    tables = [
        render(
            r,
            c,
            b,
            args.threshold,
            args.flip_limit,
            src,
            heading=False,
            verdict=False,
            cutoff=CONFIRMATION_CUTOFF,
            f1_floor=f1_floor,
            f1_noise_band=f1_noise_band,
        )
        for r, c, b, src in ((first_rows, first, base1, src1), (second_rows, second, base2, src2))
    ]
    print(render_confirmation(first_id, second_id, outcome, *tables))
    return 1 if any(o["confirmed"] for o in outcome) else 0


# Both tables of a confirmation are measured against main's newest run made before the
# earlier of the two runs, and each says so (HIR-1108).
CONFIRMATION_CUTOFF = "the first of the two runs"


def run_id_of(arg: str) -> str:
    """The run id of a run given as an id or a path: its recorded id, else its folder."""
    summary = resolve_run(arg, ROOT)
    return (json.loads(summary.read_text()).get("meta") or {}).get("run_id") or summary.parent.name


def assess(arg: str, exclude: set[str] | None = None, *, before: str | None = None, workdir: Path):
    """One dev run against main's newest run made before it (or before `before`):
    (run_id, summary, baseline, rows, source).

    `exclude` holds run ids that must never be the baseline: the run itself, and on a
    confirming run the other run of the same pull request (HIR-987, HIR-1034). A run made
    after the one reported is never the baseline either (HIR-1108). Main's copy of the
    baseline is written under `workdir`."""
    summary = resolve_run(arg, ROOT)
    current = json.loads(summary.read_text())
    run_id = (current.get("meta") or {}).get("run_id") or summary.parent.name
    if (current.get("meta") or {}).get("split") != "dev":
        raise SystemExit(
            f"{run_id} is not a dev run — the gate is the dev split "
            "(held-out is release-only, AGENTS.md)"
        )

    baseline_path, source = choose_baseline(
        ROOT,
        exclude_run_ids={summary.parent.name, *(exclude or ())},
        before=before or run_id,
        workdir=workdir,
    )
    baseline = json.loads(baseline_path.read_text()) if baseline_path else None
    rows = compare(current, baseline)
    if baseline is not None:
        rows = annotate_flips(
            rows,
            flip_detail(summary.parent, baseline_path.parent, load_goldens(), current, baseline),
        )
        rows = annotate_top_ten(rows, top_ten_lost(current, baseline))
    return run_id, current, baseline, rows, source


if __name__ == "__main__":
    raise SystemExit(main())
