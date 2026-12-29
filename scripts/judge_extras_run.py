"""Judge extra (false-positive) skills on an existing eval run without re-running extraction.

Loads an existing `predictions.jsonl` (e.g. under `evals/experiments/<run_id>/`), calls
`app.extras_judge.judge_golden` using the exact same request schema and `tally` logic as
`scripts/run_eval.py`, and writes `extras_judge.json` and `extras_judge.md` to `--out-dir`.

Does NOT: re-run extraction, mutate `predictions.jsonl` or `summary.json`, change scores,
or edit Goldens. Respects a `--max-eur` spending cap (default €10.00).

Usage:
    uv run python scripts/judge_extras_run.py evals/experiments/<run_id>
    uv run python scripts/judge_extras_run.py evals/experiments/<run_id> --out-dir /tmp/judge --max-eur 5.0
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.env import load_env  # noqa: E402

load_env()

from app import extras_judge, reread_cost  # noqa: E402
from app.extract import make_client  # noqa: E402

DEFAULT_MAX_EUR = 10.0
DEFAULT_GOLDENS_DIR = ROOT / "evals" / "goldens"

# Plain-words labels alongside exact app.extras_judge verdict keys for markdown reporting.
VERDICT_LABELS: dict[str, str] = {
    "gold_missed_it": "label_missed (`gold_missed_it`)",
    "model_wrong": "extractor_wrong (`model_wrong`)",
    "unclear": "ambiguous (`unclear`)",
    "error": "error (`error`)",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _usage_to_tokens(usage: object) -> reread_cost.Tokens | None:
    """Convert an Anthropic SDK usage object or dict into `reread_cost.Tokens`."""
    if usage is None:
        return None
    if isinstance(usage, dict):
        vals = [usage.get(k) for k in reread_cost.USAGE_KEYS]
    else:
        vals = [getattr(usage, k, None) for k in reread_cost.USAGE_KEYS]
    if not any(vals):
        return None
    return reread_cost.Tokens(*(float(v or 0) for v in vals))


class _MeteredMessages:
    def __init__(self, inner_messages, model: str, tracker: _BudgetTracker) -> None:
        self._inner = inner_messages
        self._model = model
        self._tracker = tracker

    def create(self, **kwargs):
        response = self._inner.create(**kwargs)
        model = kwargs.get("model") or self._model
        tokens = _usage_to_tokens(getattr(response, "usage", None))
        if tokens is not None:
            self._tracker.record(tokens, model)
        return response


class _MeteredClient:
    """Transparent wrapper around an Anthropic client that meters token cost per call."""

    def __init__(self, inner, model: str, tracker: _BudgetTracker) -> None:
        self.messages = _MeteredMessages(inner.messages, model, tracker)


@dataclass
class _BudgetTracker:
    tokens: reread_cost.Tokens = reread_cost.Tokens()
    cost_eur: float = 0.0
    calls: int = 0
    last_call_eur: float = 0.0

    def record(self, tokens: reread_cost.Tokens, model: str) -> None:
        call_eur = reread_cost.price_eur(tokens, model, batch=False)
        self.tokens = self.tokens + tokens
        self.cost_eur += call_eur
        self.last_call_eur = call_eur
        self.calls += 1


def load_goldens_map(goldens_dir: Path = DEFAULT_GOLDENS_DIR) -> dict[str, dict]:
    """Load all non-draft `golden_*.json` files indexed by golden id."""
    out: dict[str, dict] = {}
    for p in sorted(goldens_dir.glob("golden_*.json")):
        g = json.loads(p.read_text(encoding="utf-8"))
        if g.get("draft"):
            continue
        out[g["id"]] = g
    return out


def resolve_run_paths(target: Path) -> tuple[Path, Path, dict]:
    """Resolve `(run_dir, predictions_path, summary_meta)` from a run dir or predictions.jsonl."""
    target = target.resolve()
    if target.is_file():
        predictions_path = target
        run_dir = target.parent
    elif target.is_dir():
        run_dir = target
        predictions_path = target / "predictions.jsonl"
    else:
        raise FileNotFoundError(f"eval run path not found: {target}")
    if not predictions_path.is_file():
        raise FileNotFoundError(f"predictions.jsonl not found at {predictions_path}")
    summary_path = run_dir / "summary.json"
    meta: dict = {}
    if summary_path.is_file():
        try:
            meta = json.loads(summary_path.read_text(encoding="utf-8")).get("meta") or {}
        except (ValueError, OSError):
            meta = {}
    return run_dir, predictions_path, meta


def collect_extras_by_golden(
    predictions_path: Path,
    *,
    scope: str = "run1",
) -> list[dict]:
    """Collect extras per golden from `predictions.jsonl`.

    `scope == "run1"` matches `scripts/run_eval.py`'s `judge_extras`: only rows with `run == 1`.
    `scope == "all-runs"` deduplicates every `(golden_id, fp_skill_id)` across all repeats,
    keeping the first non-empty quote found for each skill.
    """
    if scope not in ("run1", "all-runs"):
        raise ValueError(f"unsupported scope: {scope!r}")

    rows = [
        json.loads(line)
        for line in predictions_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if scope == "run1":
        run_numbers = sorted({r.get("run", 1) for r in rows})
        first_run = run_numbers[0] if run_numbers else 1
        out: list[dict] = []
        for row in rows:
            if row.get("run", 1) != first_run:
                continue
            fps = list(row.get("fp") or [])
            if not fps:
                continue
            mentions = row.get("mentions") or []
            quotes = {m["skill_id"]: m.get("raw_text") for m in mentions if "skill_id" in m}
            extras = [{"skill_id": sid, "raw_text": quotes.get(sid)} for sid in fps]
            out.append({"golden_id": row["golden_id"], "extras": extras})
        return out

    # all-runs: union & deduplicate fp skill_ids per golden across repeats, preserving first order.
    order: list[str] = []
    seen_goldens: set[str] = set()
    quotes_by_golden: dict[str, dict[str, str | None]] = defaultdict(dict)
    counts_by_golden: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        gid = row["golden_id"]
        fps = list(row.get("fp") or [])
        if not fps:
            continue
        if gid not in seen_goldens:
            seen_goldens.add(gid)
            order.append(gid)
        mentions = row.get("mentions") or []
        row_quotes = {m["skill_id"]: m.get("raw_text") for m in mentions if "skill_id" in m}
        for sid in fps:
            counts_by_golden[gid][sid] += 1
            if sid not in quotes_by_golden[gid] or not quotes_by_golden[gid][sid]:
                quotes_by_golden[gid][sid] = row_quotes.get(sid)
    return [
        {
            "golden_id": gid,
            "extras": [
                {
                    "skill_id": sid,
                    "raw_text": quotes_by_golden[gid].get(sid),
                    "repeat_count": counts_by_golden[gid][sid],
                }
                for sid in sorted(counts_by_golden[gid])
            ],
        }
        for gid in order
    ]


def _md_cell(text: str | None) -> str:
    return (text or "").replace("\r", " ").replace("\n", " ").replace("|", "\\|").strip()


def build_report_data(
    *,
    run_id: str,
    run_dir: Path,
    meta: dict,
    judge_model: str,
    scope: str,
    max_eur: float,
    tracker: _BudgetTracker,
    budget_capped: bool,
    per_golden: list[dict],
    skipped_goldens: list[dict],
    missing_goldens: list[str],
) -> dict:
    """Assemble the structured JSON payload for `extras_judge.json`."""
    all_verdicts = [
        extras_judge.Verdict(item["skill_id"], item["verdict"], item["reason"])
        for entry in per_golden
        for item in entry["verdicts"]
    ]
    counts = extras_judge.tally(all_verdicts)

    by_skill_map: dict[str, dict] = {}
    for entry in per_golden:
        gid = entry["golden_id"]
        for item in entry["verdicts"]:
            sid = item["skill_id"]
            bucket = by_skill_map.setdefault(
                sid,
                {
                    "skill_id": sid,
                    "total": 0,
                    "gold_missed_it": 0,
                    "model_wrong": 0,
                    "unclear": 0,
                    "error": 0,
                    "goldens": [],
                },
            )
            bucket["total"] += 1
            v = item["verdict"]
            bucket[v] = bucket.get(v, 0) + 1
            bucket["goldens"].append(
                {
                    "golden_id": gid,
                    "verdict": v,
                    "raw_text": item.get("raw_text"),
                    "reason": item.get("reason", ""),
                }
            )

    by_skill = sorted(
        by_skill_map.values(),
        key=lambda row: (-row["gold_missed_it"], -row["total"], row["skill_id"]),
    )

    return {
        "meta": {
            "run_id": run_id,
            "run_dir": str(run_dir),
            "judged_at": _utc_now(),
            "split": meta.get("split"),
            "extractor_model": meta.get("model"),
            "extractor_version": meta.get("extractor_version"),
            "taxonomy_version": meta.get("taxonomy_version"),
            "judge_model": judge_model,
            "scope": scope,
            "max_eur": max_eur,
            "budget_capped": budget_capped,
            "calls": tracker.calls,
            "cost_eur": round(tracker.cost_eur, 6),
            "tokens": {
                "input_tokens": int(tracker.tokens.input),
                "output_tokens": int(tracker.tokens.output),
                "cache_read_input_tokens": int(tracker.tokens.cache_read),
                "cache_creation_input_tokens": int(tracker.tokens.cache_write),
            },
            "goldens_judged": len(per_golden),
            "extras_judged": len(all_verdicts),
            "goldens_skipped_budget": len(skipped_goldens),
            "missing_goldens": missing_goldens,
        },
        "tally": counts,
        "by_skill": by_skill,
        "goldens": per_golden,
        "skipped_goldens": skipped_goldens,
    }


def render_markdown(report: dict) -> str:
    """Render `extras_judge.md` with tally, skill breakdown, and per-golden quotes/reasons."""
    m = report["meta"]
    counts = report["tally"]
    total = m["extras_judged"]

    lines = [
        f"# Extras judge: `{m['run_id']}`",
        "",
        f"- judge model: `{m['judge_model']}`, scope: `{m['scope']}`",
        f"- extractor: `{m.get('extractor_version') or 'unknown'}` ({m.get('extractor_model') or 'unknown'}), split: `{m.get('split') or 'unknown'}`",
        f"- judged: {m['goldens_judged']} goldens, {total} extras ({m['calls']} API calls)",
        f"- cost: €{m['cost_eur']:.4f} / €{m['max_eur']:.2f} cap"
        + (" (**STOPPED AT BUDGET CAP**)" if m["budget_capped"] else ""),
        "",
        "## Verdict breakdown",
        "",
        "| verdict | count | share |",
        "|---|---:|---:|",
    ]
    for key in (*extras_judge.VERDICTS, "error"):
        n = counts.get(key, 0)
        pct = f"{(100.0 * n / total):.1f}%" if total else "0.0%"
        lines.append(f"| {VERDICT_LABELS[key]} | {n} | {pct} |")

    if m["goldens_skipped_budget"]:
        skipped_ids = ", ".join(s["golden_id"] for s in report["skipped_goldens"])
        lines += [
            "",
            f"> Skipped {m['goldens_skipped_budget']} golden(s) after hitting `--max-eur` cap: {skipped_ids}",
        ]
    if m["missing_goldens"]:
        lines += [
            "",
            f"> Missing golden files (not judged): {', '.join(m['missing_goldens'])}",
        ]

    missed_rows = [
        (entry["golden_id"], item)
        for entry in report["goldens"]
        for item in entry["verdicts"]
        if item["verdict"] == "gold_missed_it"
    ]
    lines += ["", "## Potential label misses (`gold_missed_it`)", ""]
    if missed_rows:
        lines += [
            "| golden | skill | quote | reason |",
            "|---|---|---|---|",
        ]
        for gid, item in missed_rows:
            lines.append(
                f"| `{gid}` | `{item['skill_id']}` | {_md_cell(item.get('raw_text') or '(no quote)')} | {_md_cell(item.get('reason'))} |"
            )
    else:
        lines.append("None.")

    lines += ["", "## Breakdown by skill", ""]
    if report["by_skill"]:
        lines += [
            "| skill | total | label_missed (`gold_missed_it`) | extractor_wrong (`model_wrong`) | ambiguous (`unclear`) | error | goldens |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for row in report["by_skill"]:
            glist = ", ".join(f"`{g['golden_id']}` ({g['verdict']})" for g in row["goldens"])
            lines.append(
                f"| `{row['skill_id']}` | {row['total']} | {row['gold_missed_it']} | "
                f"{row['model_wrong']} | {row['unclear']} | {row['error']} | {glist} |"
            )
    else:
        lines.append("No extras to judge.")

    lines += ["", "## Per-golden verdicts", ""]
    if report["goldens"]:
        for entry in report["goldens"]:
            lines += [
                f"### `{entry['golden_id']}`",
                "",
                "| skill | verdict | quote | reason |",
                "|---|---|---|---|",
            ]
            for item in entry["verdicts"]:
                lines.append(
                    f"| `{item['skill_id']}` | `{item['verdict']}` | "
                    f"{_md_cell(item.get('raw_text') or '(no quote)')} | {_md_cell(item.get('reason'))} |"
                )
            lines.append("")
    else:
        lines.append("No goldens judged.")

    return "\n".join(lines).rstrip() + "\n"


def judge_run(
    target: Path,
    *,
    out_dir: Path | None = None,
    model: str | None = None,
    max_eur: float = DEFAULT_MAX_EUR,
    scope: str = "run1",
    goldens_dir: Path = DEFAULT_GOLDENS_DIR,
    client=None,
) -> dict:
    """Judge extras from an existing eval run and write `extras_judge.{json,md}`."""
    if max_eur < 0:
        raise ValueError(f"--max-eur must be non-negative (got {max_eur})")

    run_dir, predictions_path, meta = resolve_run_paths(target)
    run_id = meta.get("run_id") or run_dir.name
    judge_model = model or extras_judge.DEFAULT_JUDGE_MODEL
    goldens_map = load_goldens_map(goldens_dir)
    items = collect_extras_by_golden(predictions_path, scope=scope)

    raw_client = client if client is not None else make_client()
    tracker = _BudgetTracker()
    metered = _MeteredClient(raw_client, judge_model, tracker)

    per_golden: list[dict] = []
    skipped_goldens: list[dict] = []
    missing_goldens: list[str] = []
    budget_capped = False

    for entry in items:
        gid = entry["golden_id"]
        extras = entry["extras"]
        g = goldens_map.get(gid)
        if g is None:
            missing_goldens.append(gid)
            continue

        if max_eur == 0 or tracker.cost_eur >= max_eur:
            budget_capped = True
            skipped_goldens.append(
                {
                    "golden_id": gid,
                    "extras": [e["skill_id"] for e in extras],
                }
            )
            continue

        gold_ids = sorted(x["skill_id"] for x in g["expected"])
        judge_extras_input = [
            {"skill_id": e["skill_id"], "raw_text": e.get("raw_text")} for e in extras
        ]
        verdicts = extras_judge.judge_golden(
            g["job_description"],
            gold_ids,
            judge_extras_input,
            metered,
            judge_model,
        )
        quote_by_skill = {e["skill_id"]: e.get("raw_text") for e in extras}
        repeat_by_skill = {e["skill_id"]: e["repeat_count"] for e in extras if "repeat_count" in e}
        verdict_dicts = []
        for v in verdicts:
            d = {
                "skill_id": v.skill_id,
                "verdict": v.verdict,
                "reason": v.reason,
                "raw_text": quote_by_skill.get(v.skill_id),
            }
            if v.skill_id in repeat_by_skill:
                d["repeat_count"] = repeat_by_skill[v.skill_id]
            verdict_dicts.append(d)

        per_golden.append(
            {
                "golden_id": gid,
                "gold_ids": gold_ids,
                "verdicts": verdict_dicts,
            }
        )
        print(
            f"  judged {len(extras)} extras on {gid} (running cost €{tracker.cost_eur:.4f})",
            flush=True,
        )

    report = build_report_data(
        run_id=run_id,
        run_dir=run_dir,
        meta=meta,
        judge_model=judge_model,
        scope=scope,
        max_eur=max_eur,
        tracker=tracker,
        budget_capped=budget_capped,
        per_golden=per_golden,
        skipped_goldens=skipped_goldens,
        missing_goldens=missing_goldens,
    )

    dest = (out_dir or run_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "extras_judge.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (dest / "extras_judge.md").write_text(render_markdown(report), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "run_dir",
        type=Path,
        help="path to an eval run directory (containing predictions.jsonl) or predictions.jsonl itself",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="directory for extras_judge.json and extras_judge.md (defaults to run_dir)",
    )
    ap.add_argument(
        "--model",
        default=None,
        help=f"judge model (default: {extras_judge.DEFAULT_JUDGE_MODEL})",
    )
    ap.add_argument(
        "--max-eur",
        type=float,
        default=DEFAULT_MAX_EUR,
        help=f"safety spend cap in euros; stops judging further goldens once reached (default: {DEFAULT_MAX_EUR})",
    )
    ap.add_argument(
        "--scope",
        choices=("run1", "all-runs"),
        default="run1",
        help="which repeats' extras to judge: run1 (matches scripts/run_eval.py) or deduplicated all-runs",
    )
    ap.add_argument(
        "--goldens-dir",
        type=Path,
        default=DEFAULT_GOLDENS_DIR,
        help="directory holding golden_*.json files (default: evals/goldens)",
    )
    args = ap.parse_args(argv)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")

    report = judge_run(
        args.run_dir,
        out_dir=args.out_dir,
        model=args.model,
        max_eur=args.max_eur,
        scope=args.scope,
        goldens_dir=args.goldens_dir,
    )
    dest = (
        args.out_dir or (args.run_dir.parent if args.run_dir.is_file() else args.run_dir)
    ).resolve()
    print(f"extras judge tally: {report['tally']}")
    print(f"cost: €{report['meta']['cost_eur']:.4f} ({report['meta']['calls']} calls)")
    print(f"wrote {dest / 'extras_judge.json'} and {dest / 'extras_judge.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
