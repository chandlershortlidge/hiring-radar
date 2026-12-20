"""Turn the panel's summary.json into the one comment HIR-417 asks for, and post it
(HIR-417 "Output of each run", Part 1; HIR-1016).

    uv run python -m evals.synthetic_panel.report --summary out/summary.json \
        [--previous prev/summary.json] [--evidence-base URL] [--answers-url URL] [--run-url URL]
        [--ticket HIR-417] [--print]

Does: per page, the SSR distribution and mean per model beside the direct 1–5 rating; how
far the two models agree; the spread of respondents' means, with a warning when a model's
answers sit on one point; before/after against the previous run's summary on the same
page; per-group means (collapsed); the themes with quotes and counts; spend, exact model
ids, refused settings, failed or empty answers; and the limits paragraph. With --print,
or without LINEAR_API_KEY, the comment is printed instead of posted (no key → exit 2).

Does NOT: call a model, or write anywhere but the one Linear comment.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from repair_report import Linear  # noqa: E402

from evals.synthetic_panel.models import CLAUDE, EMBED, GEMINI, Spend  # noqa: E402

NAMES = {CLAUDE: "Claude Sonnet 5.5", GEMINI: "Gemini 4 Hydrogen", EMBED: "embeddings"}
GROUPS = {"situation": "Situation", "role": "Role", "lives_in": "Lives in", "german": "German"}
CLUSTER = 0.8  # share of answers on one point that earns a warning

LIMITS = (
    "**Limits.** These numbers are relative only: good for comparing page versions and "
    "groups, not a forecast of real visitors, because no real survey has checked them yet. "
    "The anchor statements were written for this question and never tuned on real answers "
    "(the paper tuned its own on 57 surveys). The respondents come from an assumed mix of "
    "job seekers, not real people. The paper found gender, region and ethnicity effects were "
    "not reliably reproduced, so treat group differences as hints. A website is further from "
    "the models' training than the personal-care products the paper tested."
)


def pct(dist) -> str:
    return " / ".join(f"{round(p * 100)}%" for p in dist) if dist else "–"


def num(x, k=2, sign=False) -> str:
    if x is None:
        return "–"
    return f"{x:+.{k}f}" if sign else f"{x:.{k}f}"


def page_table(models: dict, keys: list[str]) -> list[str]:
    head = "| | " + " | ".join(NAMES[k] for k in keys) + " |"
    rows = [head, "|---|" + "---|" * len(keys)]

    def row(label, f):
        rows.append(f"| {label} | " + " | ".join(f(models.get(k, {})) for k in keys) + " |")

    row("Panel score, mean of 1–5 (SSR)", lambda m: f"**{num(m.get('mean'))}**")
    row("Panel score, share on 1 / 2 / 3 / 4 / 5", lambda m: pct(m.get("ssr")))
    row("Direct 1–5 rating, mean", lambda m: num(m.get("direct_mean")))
    row("Direct rating, share on 1 / 2 / 3 / 4 / 5", lambda m: pct(m.get("direct")))
    row(
        "How alike the two scorings are (KS similarity, 1 = same)",
        lambda m: num(m.get("ks_ssr_vs_direct")),
    )
    row(
        "Spread of respondents' means (sd; lowest–highest)",
        lambda m: (
            f"{num(m['spread']['sd'])}; {num(m['spread']['min'])}–{num(m['spread']['max'])}"
            if m.get("spread")
            else "–"
        ),
    )
    row(
        "Answers whose likeliest point is the same",
        lambda m: (
            f"{round(m['top_point_share'] * 100)}% on {m['top_point']}"
            if m.get("top_point")
            else "–"
        ),
    )
    row("Respondents scored", lambda m: str(m.get("respondents", 0)))
    return rows


def groups_block(models: dict, keys: list[str]) -> list[str]:
    """Each model's group mean beside its own head-count: Gemini can leave blanks that
    Claude does not, so one shared n would be wrong for one of them (HIR-1195)."""
    out = [
        ">>> Per group: panel score mean (direct rating mean in brackets), and how many "
        "respondents each model scored in that group",
        "",
    ]
    head = " | ".join(f"{NAMES[k]} | n" for k in keys)
    out.append("| Group | | " + head + " |")
    out.append("|---|---|" + "---|---|" * len(keys))
    segs = {k: models.get(k, {}).get("segments", {}) for k in keys}
    for attr, label in GROUPS.items():
        values: list[str] = []
        for k in keys:
            values += [v for v in segs[k].get(attr, {}) if v not in values]
        for value in sorted(values):
            cells = []
            for k in keys:
                g = segs[k].get(attr, {}).get(value, {})
                cells.append(
                    f"{num(g.get('mean'))} ({num(g.get('direct_mean'), 1)}) | {g.get('n', 0)}"
                )
            out.append(f"| {label} | {value} | " + " | ".join(cells) + " |")
    out += ["", ">>>"]
    return out


def before_after(key: str, now: dict, prev: dict | None, keys: list[str]) -> str:
    if not prev:
        return "**Before/after:** no earlier run of the panel, so nothing to compare yet."
    old = (prev.get("pages_result") or {}).get(key)
    if not old:
        return "**Before/after:** the earlier run did not rate this page."
    parts = []
    for k in keys:
        a, b = old["models"].get(k, {}), now["models"].get(k, {})
        if a.get("mean") is None or b.get("mean") is None:
            continue
        # Paired: the same respondents on both runs.
        ra, rb = a.get("respondent_means", {}), b.get("respondent_means", {})
        both = [i for i in rb if i in ra]
        paired = sum(rb[i] - ra[i] for i in both) / len(both) if both else None
        parts.append(
            f"{NAMES[k]} {num(a['mean'])} → {num(b['mean'])} ({num(b['mean'] - a['mean'], sign=True)}"
            + (
                f"; the same {len(both)} people moved {num(paired, sign=True)} on average"
                if paired is not None
                else ""
            )
            + ")"
        )
    when = (prev.get("started") or "")[:10]
    return f"**Before/after** (against the run of {when}): " + (
        "; ".join(parts) if parts else "no comparable scores."
    )


def utc(stamp: str | None) -> str:
    """ "2026-12-18T15:10:02Z" → "2026-12-18 15:10 UTC"."""
    if not stamp:
        return "an unknown time"
    return stamp[:10] + (f" {stamp[11:16]} UTC" if len(stamp) >= 16 else "")


def themes_block(t: dict | None, answered: int) -> list[str]:
    if not t:
        return ["**Themes:** not read (the run stopped before this step)."]
    if t.get("skipped"):
        return [f"**Themes:** not read ({t['skipped']})."]
    if t.get("error"):
        return [f"**Themes:** the reading failed ({t['error'][:120]})."]
    if not t.get("themes"):
        if t.get("cut"):
            return [
                "**Themes:** the reading's reply was cut off before its first complete theme, "
                "so none are shown."
            ]
        return ["**Themes:** the reading returned no usable themes."]
    kinds = {"like": "Like", "objection": "Objection", "confusion": "Confusion"}
    out = [f"**Themes** (from both models' answers; counts are respondents out of {answered})"]
    if t.get("cut"):
        out.append(
            f"The reading's reply was cut off: only the {len(t['themes'])} themes it finished "
            "are shown, and later ones are missing."
        )
    for th in t["themes"]:
        line = f"- **{kinds.get(th.get('kind'), 'Theme')}:** {th.get('theme')} — {th['count']} respondents"
        ma = th.get("most_among")
        if ma:
            line += f"; most among {GROUPS[ma['attr']].lower()} “{ma['value']}” ({round(ma['share'] * 100)}% of {ma['of']}, against {round(ma['base_share'] * 100)}% overall)"
        out.append(line)
        for q in th.get("quotes", []):
            out.append(f"  > “{q['text']}” ({q['id']})")
    return out


def spend_block(s: dict) -> list[str]:
    out = []
    usage = s.get("usage", {})
    bits = []
    for k, u in usage.items():
        tokens_in = u["input"] + u["cache_write"] + u["cache_read"]
        bits.append(
            f"{NAMES.get(k, k)} €{Spend.price_eur(k, u):.2f} ({u['calls']} calls, {tokens_in:,} tokens in, {u['output']:,} out)"
        )
    est = (s.get("estimate") or {}).get("total_eur")
    out.append(
        f"**Spend:** €{s.get('spend_eur', 0):.2f} of a €{s.get('cap_eur', 0):.0f} cap"
        + (f" (estimated beforehand at €{est:.2f})" if est is not None else "")
        + (": " + "; ".join(bits) if bits else "")
        + "."
    )
    ids = []
    for k, v in (s.get("settings") or {}).items():
        got = ", ".join(f"`{i}`" for i in v.get("model_ids") or []) or "none answered"
        ids.append(f"{NAMES[k]} asked as `{k}`, answered as {got}")
    ids.append(f"embeddings `{EMBED}`")
    out.append("**Exact models:** " + "; ".join(ids) + ".")
    refused = []
    for k, v in (s.get("settings") or {}).items():
        for setting, why in (v.get("refused") or {}).items():
            refused.append(f"{NAMES[k]} refused `{setting}` (“{why[:140]}”)")
    out.append(
        "**Settings:** temperature 0.5, top_p 0.9, two answers per person and page"
        + (
            ". Refused and left out: " + "; ".join(refused) + "."
            if refused
            else ", all accepted by both models."
        )
    )
    return out


def failures(pages: dict, keys: list[str]) -> str:
    bits = []
    for key, p in pages.items():
        for k in keys:
            m = p["models"].get(k, {})
            n = (
                m.get("failed_free", 0)
                + m.get("empty_free", 0)
                + m.get("failed_direct", 0)
                + m.get("unreadable_direct", 0)
            )
            if n:
                bits.append(
                    f"{key} / {NAMES[k]}: {m.get('failed_free', 0)} failed and {m.get('empty_free', 0)} empty answers "
                    f"of {m.get('answers', 0)}, {m.get('failed_direct', 0) + m.get('unreadable_direct', 0)} direct ratings missing or unreadable"
                )
    return "**Failed or empty answers:** " + ("; ".join(bits) + "." if bits else "none.")


def warnings(pages: dict, keys: list[str]) -> list[str]:
    out = []
    for key, p in pages.items():
        for k in keys:
            m = p["models"].get(k, {})
            if m.get("top_point_share", 0) >= CLUSTER:
                out.append(
                    f"⚠️ On the {key} page, {round(m['top_point_share'] * 100)}% of {NAMES[k]}'s answers sit "
                    f"closest to {m['top_point']}: its answers barely differ, so read its distribution as one "
                    "point, not a spread of opinion."
                )
    return out


STATUS = {
    "complete": None,
    "stopped-at-cap": "Partial run: it stopped asking when it reached its spending cap. The scores below cover only the answers given before that; the row “Respondents scored” says how many people each model and page rests on.",
    "over-cap": "The run did not start: its estimate was over the spending cap, so nothing was asked.",
    "probe-failed": "The run did not start: a model could not read the page image.",
}


# Statuses of a run that stopped before any answer was asked for: no answers.jsonl exists.
NOTHING_ASKED = ("probe-failed", "over-cap", "estimate")


def build(
    s: dict, prev: dict | None = None, evidence: str = "", run_url: str = "", answers_url: str = ""
) -> str:
    keys = [CLAUDE, GEMINI]
    head = f"**200-person panel, run of {utc(s.get('started'))}** (Part 1: the paper's method, {s.get('respondents')} respondents × 2 models × 2 answers each)"
    if run_url:
        head += f" · [workflow run]({run_url})"
    out = [head, ""]
    rs = s.get("rescore")
    if rs:
        out += [
            f"**Scored again on {utc(rs.get('at'))}** from the {rs.get('answers', 0):,} answers "
            f"that run {rs.get('from_run')} saved. No model was asked again; the scoring cost "
            + ("under €0.01" if rs.get("spend_eur", 0) < 0.01 else f"€{rs.get('spend_eur', 0):.2f}")
            + ". Spend and settings below are the original run's.",
            "",
        ]
    note = STATUS.get(s.get("status"))
    if note:
        out += [f"**{note}**", ""]
    if s.get("scoring_error"):
        out += [
            f"**No scores: {s['scoring_error']}.** The answers are saved: start the panel "
            "workflow in rescore mode with this run's id to score them without asking again.",
            "",
        ]
    pages = s.get("pages_result") or {}
    for key, meta in (s.get("pages") or {}).items():
        p = pages.get(key)
        shots = ""
        if evidence and meta.get("files"):
            shots = " · screenshots: " + " ".join(
                f"[{i + 1}]({evidence}/{f})" for i, f in enumerate(meta["files"])
            )
        cut = (
            f" · the models saw the top {meta['shown']:,} of {meta['height']:,} px"
            if meta.get("cut")
            else ""
        )
        out.append(f"### {meta.get('name', key)} ({meta.get('path', '')}){shots}{cut}")
        if not p:
            out += ["No scores for this page.", ""]
            continue
        out += page_table(p["models"], keys)
        out.append("")
        a = p.get("agreement")
        if a:
            out.append(
                f"**Do the two models agree?** Their 1–5 distributions are {num(a['ks_similarity'])} alike "
                f"(KS similarity, 1 = identical); Claude's mean is {num(a['mean_difference'], sign=True)} against "
                f"Gemini's; the same person's score on the two models correlates at r = {num(a['pearson_respondent_means'])}."
            )
        out.append(before_after(key, p, prev, keys))
        out.append("")
        out += groups_block(p["models"], keys)
        out.append("")
        answered = max((m.get("respondents", 0) for m in p["models"].values()), default=0)
        out += themes_block(p.get("themes"), answered)
        out.append("")
    out += warnings(pages, keys)
    out += spend_block(s)
    if pages:
        out.append(failures(pages, keys))
    answers_url = answers_url or (f"{evidence}/answers.jsonl" if evidence else "")
    # A run that stopped before asking anyone wrote no answers file (HIR-1195).
    if answers_url and s.get("status") not in NOTHING_ASKED:
        out.append(f"Every answer, with its scores: [answers.jsonl]({answers_url}).")
    out += ["", LIMITS]
    cut_pages = [m.get("name", k) for k, m in (s.get("pages") or {}).items() if m.get("cut")]
    if cut_pages:
        out.append(
            "The "
            + " and the ".join(cut_pages)
            + " were longer than the screenshots the models saw; "
            "their answers are about the top of the page only."
        )
    out.append(
        "Respondents r001–r006 carry the attributes of the six walk-through people (Lena, Arjun, "
        "Sophie, Kofi, Mia, Daniel), so a walk-through can be set beside that person's score."
    )
    return "\n".join(out) + "\n"


def main(argv=None, linear=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", required=True, type=Path)
    ap.add_argument("--previous", type=Path)
    ap.add_argument("--evidence-base", default="")
    ap.add_argument("--answers-url", default="")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--ticket", default="HIR-417")
    ap.add_argument("--print", action="store_true", dest="print_only")
    args = ap.parse_args(argv)
    s = json.loads(args.summary.read_text(encoding="utf-8"))
    prev = None
    if args.previous and args.previous.is_file():
        prev = json.loads(args.previous.read_text(encoding="utf-8"))
    body = build(s, prev, args.evidence_base.rstrip("/"), args.run_url, args.answers_url)
    if args.print_only:
        print(body)
        return 0
    if linear is None:
        key = os.environ.get("LINEAR_API_KEY")
        if not key:
            print(body)
            print("LINEAR_API_KEY is not set; the comment above was not posted", file=sys.stderr)
            return 2
        linear = Linear(key)
    linear.comment(args.ticket, body)
    print(f"posted the panel report on {args.ticket}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
