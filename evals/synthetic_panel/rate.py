"""Run the 200-person panel on the page screenshots and write summary.json (HIR-417 Part 1,
HIR-1016). Started by .github/workflows/synthetic-panel.yml; never on a schedule.

    uv run python -m evals.synthetic_panel.rate --shots <dir> --out <dir> [--mode estimate]
    uv run python -m evals.synthetic_panel.rate --mode rescore --answers <answers.jsonl> \
        --from-summary <summary.json> --from-run <run id> --out <dir>

Does, in order:
  1. a probe: one small call per model with a page image, to check it accepts images and
     to find any setting it refuses (temperature, top_p, two answers per call, thinking
     level), which is dropped and recorded. A model offered two answers per call is asked
     for two here, so a refusal is known before the estimate (HIR-1151);
  2. the estimate: the services' own token counts for one respondent's prompt on each page,
     times the calls the run makes with the settings the probe left (two answers per call
     refused → one call per answer), plus embeddings and theme reading. Over the cap → stop
     before any answer is asked for. `--mode estimate` stops here;
  3. every respondent × page × model: two free-text answers to "How likely are you to use
     this site in your job search?" and one direct 1–5 rating, temperature 0.5, top_p 0.9;
  4. embeds every free-text answer and the 30 anchors with text-embedding-3-small and scores
     each answer by SSR (ssr.py);
  5. averages per page, model and segment, and the comparisons (SSR vs direct, model vs
     model, the spread of respondents' means);
  6. reads the reasons for themes (Claude), keeping only quotes found word for word in the
     answers, and counting respondents from the ids the reading names.
A hard spending cap is checked before every call: if it is reached, the run stops asking,
keeps what it has and says so in summary.json (status "stopped-at-cap"). The scoring in
step 4 has its own small budget (SCORE_CAP_EUR), so the answers collected before the cap
are still scored; the theme reading, which draws on the answers' budget, is skipped then
(HIR-1151).

`--mode rescore` scores an earlier run's saved answers again: embeddings only, no model is
asked anything, no themes. It writes a summary.json that keeps the earlier run's own
fields (its spend, settings, status) and adds `rescore` (when, from which run, its cost).

Writes: <out>/answers.jsonl (every answer, with its error if any) and <out>/summary.json.
Does NOT: write to the site or the database, or post anything (report.py does that).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from evals.synthetic_panel import ssr
from evals.synthetic_panel.models import (
    CLAUDE,
    EMBED,
    GEMINI,
    Claude,
    Embedder,
    Gemini,
    OverBudget,
    Spend,
)
from evals.synthetic_panel.panel import describe

HERE = Path(__file__).resolve().parent

SURVEY = (
    "You are taking part in a product research survey about a website for finding AI and "
    "data jobs. Answer as this person would."
)
QUESTION = "How likely are you to use this site in your job search? Answer in your own words."
DIRECT = "How likely are you to use this site in your job search? Answer with a single number from 1 to 5."
SAMPLES = 2
FREE_MAX_TOKENS = 600
DIRECT_MAX_TOKENS = 512
SEGMENTS = ("situation", "role", "lives_in", "german", "age", "gender", "citizenship", "seniority")

# What the estimate assumes for output, since only input can be counted ahead. Measured on
# run 50323123190 (HIR-1151): Claude wrote 529,874 output tokens over 800 free-text answers
# and 400 direct ratings (the ratings come with a reason, not a bare number); Gemini
# 523,690 over about 1,085 calls, thinking included.
EST_CLAUDE_FREE_OUT = 550
EST_CLAUDE_DIRECT_OUT = 225
EST_GEMINI_OUT_PER_CALL = 480  # text and thinking, both billed as output
EST_EMBED_TOKENS = 150
# The scoring's own budget, apart from the answers' cap: embeddings cost cents (HIR-1151).
SCORE_CAP_EUR = 0.50
EST_THEMES_IN_PER_ANSWER = 160
EST_THEMES_OUT = 6000


def load_json(name: str):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def system_prompt(r: dict) -> str:
    return describe(r) + "\n\n" + SURVEY


def parse_direct(text: str) -> int | None:
    t = text.strip()
    m = re.match(r"^\**([1-5])\b", t) or re.search(r"\b([1-5])\b", t)
    return int(m.group(1)) if m else None


def load_shots(shots: Path, concepts: list[dict]) -> dict:
    meta = json.loads((shots / "shots.json").read_text(encoding="utf-8"))
    out = {}
    for c in concepts:
        m = meta[c["key"]]
        pngs = [(shots / f).read_bytes() for f in m["files"]]
        out[c["key"]] = {"pngs": pngs, **m}
    return out


def probe(models: list, png: bytes) -> dict:
    """One small call per model with an image; the answer shows it read the picture."""
    out = {}
    for m in models:
        # Ask for two answers where the model is offered two per call, so a refusal of that
        # setting shows up here and the estimate can price the extra calls (HIR-1151).
        n = SAMPLES if "candidates" in getattr(m, "settings", {}) else 1
        try:
            text = m.generate(
                "You are a careful reader.",
                [png],
                "This is a screenshot of a web page.",
                "In one short sentence: what is the largest heading on this page?",
                n,
                200,
            )[0]
            out[m.name] = {"ok": bool(text), "answer": text[:200]}
        except (
            Exception
        ) as e:  # recorded, then the run stops: a model that can't see the page can't rate it
            out[m.name] = {"ok": False, "error": str(e)[:300]}
    return out


def estimate(models: dict, respondents: list[dict], concepts: list[dict], shots: dict) -> dict:
    """Euros for the whole run from the services' own input-token counts."""
    n = len(respondents)
    r0 = respondents[0]
    lines = []
    total = 0.0
    answers = 0
    for c in concepts:
        pngs = shots[c["key"]]["pngs"]
        for key, m in models.items():
            tin = m.count(system_prompt(r0), pngs, c["description"], QUESTION)
            if key == CLAUDE:
                # first call writes the cached page, the second sample and the direct rating read it
                calls = n * (SAMPLES + 1)
                u = {
                    "cache_write": int(tin * n),
                    "cache_read": int(tin * n * SAMPLES),
                    "output": n * (SAMPLES * EST_CLAUDE_FREE_OUT + EST_CLAUDE_DIRECT_OUT),
                }
            else:
                # one call for both samples and one for the direct rating; one call per
                # answer if the probe found two answers per call refused
                per_person = 2 if "candidates" in getattr(m, "settings", {}) else SAMPLES + 1
                calls = n * per_person
                u = {"input": tin * calls, "output": calls * EST_GEMINI_OUT_PER_CALL}
            eur = Spend.price_eur(key, u)
            total += eur
            answers += n * SAMPLES
            lines.append(
                {
                    "page": c["key"],
                    "model": key,
                    "prompt_tokens": tin,
                    "calls": calls,
                    "eur": round(eur, 2),
                }
            )
    emb = Spend.price_eur(EMBED, {"input": answers * EST_EMBED_TOKENS})
    themes = Spend.price_eur(
        CLAUDE,
        {
            "input": answers * EST_THEMES_IN_PER_ANSWER,
            "output": EST_THEMES_OUT * len(concepts),
        },
    )
    total += emb + themes
    return {
        "lines": lines,
        "embeddings_eur": round(emb, 3),
        "themes_eur": round(themes, 2),
        "total_eur": round(total, 2),
    }


def ask_all(
    models: dict, respondents, concepts, shots, out: Path, workers: int, log=print
) -> tuple[list[dict], str]:
    """Every answer, written to answers.jsonl as it comes. Returns (records, status)."""
    records: list[dict] = []
    lock = threading.Lock()
    stop = threading.Event()
    f = (out / "answers.jsonl").open("w", encoding="utf-8")

    def keep(rec):
        with lock:
            records.append(rec)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()

    def one(c, key, m, r):
        if stop.is_set():
            return
        base = {"page": c["key"], "model": key, "respondent": r["id"]}
        pngs = shots[c["key"]]["pngs"]
        sys_p = system_prompt(r)
        for kind, q, n, mx in (
            ("free", QUESTION, SAMPLES, FREE_MAX_TOKENS),
            ("direct", DIRECT, 1, DIRECT_MAX_TOKENS),
        ):
            try:
                if hasattr(m, "generate_detailed"):
                    pairs = m.generate_detailed(sys_p, pngs, c["description"], q, n, mx)
                else:
                    pairs = [(t, None) for t in m.generate(sys_p, pngs, c["description"], q, n, mx)]
                for i, (t, reason) in enumerate(pairs):
                    keep(
                        {
                            **base,
                            "kind": kind,
                            "sample": i + 1,
                            "text": t,
                            "finish_reason": reason,
                            "error": None,
                        }
                    )
            except OverBudget:
                stop.set()
                raise
            except Exception as e:
                for i in range(n):
                    keep(
                        {
                            **base,
                            "kind": kind,
                            "sample": i + 1,
                            "text": "",
                            "finish_reason": None,
                            "error": str(e)[:300],
                        }
                    )

    status = "complete"
    try:
        for c in concepts:
            for key, m in models.items():
                started = time.time()
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = [pool.submit(one, c, key, m, r) for r in respondents]
                    for fu in as_completed(futs):
                        try:
                            fu.result()
                        except OverBudget:
                            status = "stopped-at-cap"
                log(f"{c['key']} / {key}: done in {time.time() - started:.0f}s")
                if status != "complete":
                    return records, status
    finally:
        f.close()
    return records, status


def score(records: list[dict], embedder: Embedder, anchors: list[list[str]]) -> None:
    """Adds `dist` (SSR over 1..5) to every non-empty free-text answer, in place."""
    free = [r for r in records if r["kind"] == "free" and r["text"]]
    flat = [a for s in anchors for a in s]
    vecs = embedder.embed(flat + [r["text"] for r in free])
    avecs = [vecs[i * 5 : i * 5 + 5] for i in range(len(anchors))]
    for r, v in zip(free, vecs[len(flat) :], strict=True):
        r["dist"] = ssr.answer_distribution(v, avecs)


def results(records, respondents, concepts, embedder, anchors) -> tuple[dict | None, str | None]:
    """Score the free-text answers and aggregate them. Returns (pages, None), or (None, why)
    when the scoring failed: its budget ran out, or the service refused (a quota or a key).
    Never raises, so the answers already paid for are always saved and posted (HIR-1195)."""
    try:
        score(records, embedder, anchors)
        return aggregate(records, respondents, concepts, [CLAUDE, GEMINI]), None
    except OverBudget:
        return None, "the scoring reached its own budget"
    except Exception as e:  # noqa: BLE001 - recorded and posted; the answers are kept
        return None, f"the scoring failed ({type(e).__name__}: {str(e)[:200]})"


def rescore(args) -> int:
    """Score an earlier run's saved answers again; asks no model (HIR-1151)."""
    old = json.loads(args.from_summary.read_text(encoding="utf-8"))
    records = [
        json.loads(line)
        for line in args.answers.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    for r in records:
        r.pop("dist", None)  # scored afresh, never mixed with an older scoring
    respondents = load_json("respondents.json")
    if old.get("respondents"):
        respondents = respondents[: old["respondents"]]
    concepts = [c for c in load_json("concepts.json") if c["key"] in (old.get("pages") or {})]
    score_spend = Spend(args.score_cap_eur)
    pages, error = results(
        records, respondents, concepts, Embedder(score_spend), load_json("anchors.json")
    )
    summary = {k: v for k, v in old.items() if k not in ("pages_result", "scoring_error")}
    summary["rescore"] = {
        "from_run": str(args.from_run),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "spend_eur": round(score_spend.eur(), 4),
        "usage": score_spend.usage,
        "answers": len(records),
    }
    if pages is None:
        summary["scoring_error"] = error
    else:
        summary["pages_result"] = pages
        for c in concepts:
            pages[c["key"]]["themes"] = {"skipped": "a re-scoring asks no model"}
    (args.out / "summary.json").write_text(
        json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    with (args.out / "answers.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"rescored {len(records)} answers of run {args.from_run}; spent €{score_spend.eur():.4f}")
    return 0 if pages is not None else 1


def _r(x, k=3):
    return None if x is None else round(x, k)


def aggregate(records, respondents, concepts, model_keys) -> dict:
    people = {r["id"]: r for r in respondents}
    out = {}
    for c in concepts:
        page = {"models": {}}
        per_resp_means = {}
        for key in model_keys:
            rows = [r for r in records if r["page"] == c["key"] and r["model"] == key]
            free = [r for r in rows if r["kind"] == "free"]
            direct = [r for r in rows if r["kind"] == "direct"]
            by_resp: dict[str, list] = {}
            for r in free:
                if "dist" in r:
                    by_resp.setdefault(r["respondent"], []).append(r["dist"])
            resp_dist = {rid: ssr.average(ds) for rid, ds in by_resp.items()}
            ratings = {r["respondent"]: parse_direct(r["text"]) for r in direct if r["text"]}
            ratings = {k: v for k, v in ratings.items() if v is not None}
            m = {
                "answers": len(free),
                "failed_free": sum(1 for r in free if r["error"]),
                "empty_free": sum(1 for r in free if not r["error"] and not r["text"]),
                "failed_direct": sum(1 for r in direct if r["error"]),
                "unreadable_direct": sum(
                    1 for r in direct if not r["error"] and parse_direct(r["text"]) is None
                ),
                "respondents": len(resp_dist),
            }
            free_reasons: dict[str, int] = {}
            direct_reasons: dict[str, int] = {}
            for r in free:
                reason = r.get("finish_reason")
                if reason:
                    free_reasons[reason] = free_reasons.get(reason, 0) + 1
            for r in direct:
                reason = r.get("finish_reason")
                if reason:
                    direct_reasons[reason] = direct_reasons.get(reason, 0) + 1
            if free_reasons or direct_reasons:
                m["finish_reasons"] = {
                    "free": dict(sorted(free_reasons.items())),
                    "direct": dict(sorted(direct_reasons.items())),
                }
            if resp_dist:
                dist = ssr.average(list(resp_dist.values()))
                means = {rid: ssr.mean(d) for rid, d in resp_dist.items()}
                per_resp_means[key] = means
                top, share = ssr.top_point_share([r["dist"] for r in free if "dist" in r])
                m.update(
                    {
                        "ssr": [_r(p) for p in dist],
                        "mean": _r(ssr.mean(dist)),
                        "spread": {k: _r(v) for k, v in ssr.spread(list(means.values())).items()},
                        "top_point": top,
                        "top_point_share": _r(share),
                        "respondent_means": {k: _r(v) for k, v in sorted(means.items())},
                    }
                )
            if ratings:
                dd = ssr.counts_distribution(list(ratings.values()))
                m["direct"] = [_r(p) for p in dd]
                m["direct_mean"] = _r(ssr.mean(dd))
                if "ssr" in m:
                    m["ks_ssr_vs_direct"] = _r(ssr.ks_similarity(m["ssr"], dd))
            segs = {}
            for attr in SEGMENTS:
                vals = {}
                for rid, d in resp_dist.items():
                    v = people[rid][attr]
                    vals.setdefault(v, {"dists": [], "direct": []})["dists"].append(d)
                for rid, rating in ratings.items():
                    v = people[rid][attr]
                    vals.setdefault(v, {"dists": [], "direct": []})["direct"].append(rating)
                segs[attr] = {
                    v: {
                        "n": len(g["dists"]),
                        "mean": _r(ssr.mean(ssr.average(g["dists"]))) if g["dists"] else None,
                        "direct_mean": _r(sum(g["direct"]) / len(g["direct"]))
                        if g["direct"]
                        else None,
                    }
                    for v, g in sorted(vals.items())
                }
            m["segments"] = segs
            page["models"][key] = m
        if len(per_resp_means) == 2:
            a, b = (per_resp_means[k] for k in model_keys)
            both = sorted(set(a) & set(b))
            ma, mb = page["models"][model_keys[0]], page["models"][model_keys[1]]
            page["agreement"] = {
                "pearson_respondent_means": _r(
                    ssr.pearson([a[i] for i in both], [b[i] for i in both])
                ),
                "ks_similarity": _r(ssr.ks_similarity(ma["ssr"], mb["ssr"])),
                "mean_difference": _r(ma["mean"] - mb["mean"]),
                "paired_respondents": len(both),
            }
        out[c["key"]] = page
    return out


THEMES_PROMPT = """Below are free-text answers from a simulated survey panel. Each respondent saw the {name} of a website for finding AI and data jobs ("{description}") and was asked: "How likely are you to use this site in your job search?" Each line starts with the respondent's id and their segment (situation; role; where they live; German level).

Read them and list the recurring themes: what people liked, what they objected to, and what confused them. At most 10 themes, the most common first. For each theme give:
- "kind": "like", "objection" or "confusion"
- "theme": one short plain sentence
- "respondents": the ids of every respondent who raised it
- "quotes": two or three quotes, each {{"id": respondent id, "text": words copied exactly from that respondent's answer, 5 to 30 words}}

Reply with only a JSON list of these objects.

Answers:
{answers}
"""


def themes(reader: Claude, records, respondents, concept) -> dict:
    people = {r["id"]: r for r in respondents}
    rows = [r for r in records if r["page"] == concept["key"] and r["kind"] == "free" and r["text"]]
    by_resp: dict[str, list[str]] = {}
    for r in rows:
        by_resp.setdefault(r["respondent"], []).append(r["text"])
    lines = []
    for rid in sorted(by_resp):
        p = people[rid]
        seg = f"{p['situation']}; {p['role']}; {p['lives_in']}; German {p['german']}"
        for t in by_resp[rid]:
            lines.append(f"[{rid} | {seg}] " + " ".join(t.split()))
    prompt = THEMES_PROMPT.format(
        name=concept["name"].lower(), description=concept["description"], answers="\n".join(lines)
    )
    try:
        raw = reader.text(prompt, 8000)
    except OverBudget:
        raise
    except Exception as e:
        return {"error": str(e)[:300], "themes": []}
    items, cut = theme_items(raw)
    out = {"themes": check_themes(items, by_resp, people), "error": None}
    if cut:
        out["cut"] = True  # the reply ended mid-list; only its complete themes are kept
    return out


def _norm(s: str) -> str:
    return " ".join(s.replace("’", "'").replace("“", '"').replace("”", '"').split()).lower()


def theme_items(raw: str) -> tuple[list, bool]:
    """The theme objects in the reading's reply, and whether the list was cut off.

    A whole JSON list is read as it is. A reply that stops mid-list (it ran into its token
    limit) keeps every object that closed before the cut, and says it was cut (HIR-1195).
    """
    start = raw.find("[")
    if start < 0:
        return [], False
    end = raw.rfind("]")
    if end > start:
        try:
            items = json.loads(raw[start : end + 1])
            return (items if isinstance(items, list) else []), False
        except json.JSONDecodeError:
            pass
    dec = json.JSONDecoder()
    items, i = [], start + 1
    while True:
        while i < len(raw) and raw[i] in " \t\r\n,":
            i += 1
        if i < len(raw) and raw[i] == "]":
            # The list closed: nothing was cut, whatever follows it (a remark with its own
            # bracket, or a trailing comma, is why the whole reply would not parse).
            return items, False
        if i >= len(raw) or raw[i] != "{":
            break
        try:
            obj, i = dec.raw_decode(raw, i)
        except json.JSONDecodeError:
            break
        items.append(obj)
    return items, True


def check_themes(items: list, by_resp: dict[str, list[str]], people: dict) -> list[dict]:
    """Keep only respondent ids that answered, and quotes found word for word in their answers."""
    if isinstance(items, str):  # a raw reply
        items, _ = theme_items(items)
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        ids = sorted({i for i in it.get("respondents") or [] if i in by_resp})
        quotes = []
        for q in it.get("quotes") or []:
            if not isinstance(q, dict):
                continue
            qid, text = q.get("id"), (q.get("text") or "").strip()
            if qid in by_resp and text and any(_norm(text) in _norm(a) for a in by_resp[qid]):
                quotes.append({"id": qid, "text": text})
        if not ids:
            continue
        out.append(
            {
                "kind": it.get("kind"),
                "theme": it.get("theme"),
                "count": len(ids),
                "respondents": ids,
                "quotes": quotes[:3],
                "most_among": most_among(ids, people, len(by_resp)),
            }
        )
    return sorted(out, key=lambda t: -t["count"])


def most_among(ids: list[str], people: dict, answered: int) -> dict | None:
    """The segment value (of the four HIR-417 names, with 10+ members) where the theme is
    most over-represented, as {attr, value, share, base_share}."""
    best = None
    pool = [p for p in people.values()]
    raised = set(ids)
    base = len(ids) / answered if answered else 0
    for attr in ("situation", "role", "lives_in", "german"):
        groups: dict[str, list[str]] = {}
        for p in pool:
            groups.setdefault(p[attr], []).append(p["id"])
        for v, members in groups.items():
            if len(members) < 10:
                continue
            share = sum(1 for i in members if i in raised) / len(members)
            if best is None or share > best["share"]:
                best = {"attr": attr, "value": v, "share": round(share, 2), "of": len(members)}
    if best and base and best["share"] >= 1.5 * base:
        best["base_share"] = round(base, 2)
        return best
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--mode", choices=["run", "estimate", "rescore"], default="run")
    ap.add_argument("--cap-eur", type=float, default=20.0)
    ap.add_argument("--score-cap-eur", type=float, default=SCORE_CAP_EUR)
    ap.add_argument("--answers", type=Path, help="rescore: the earlier run's answers.jsonl")
    ap.add_argument("--from-summary", type=Path, help="rescore: the earlier run's summary.json")
    ap.add_argument("--from-run", default="", help="rescore: the earlier run's id")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--respondents", type=int, default=0, help="first N only (a smoke run)")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.mode == "rescore":
        if not (args.answers and args.from_summary):
            ap.error("--mode rescore needs --answers and --from-summary")
        return rescore(args)
    if not args.shots:
        ap.error("--shots is needed unless --mode rescore")

    respondents = load_json("respondents.json")
    if args.respondents:
        respondents = respondents[: args.respondents]
    anchors = load_json("anchors.json")
    concepts = load_json("concepts.json")
    shots = load_shots(args.shots, concepts)

    spend = Spend(args.cap_eur)
    score_spend = Spend(args.score_cap_eur)  # the scoring's own budget (HIR-1151)
    claude, gemini, embedder = Claude(spend), Gemini(spend), Embedder(score_spend)
    models = {CLAUDE: claude, GEMINI: gemini}
    summary: dict = {
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": args.mode,
        "respondents": len(respondents),
        "samples": SAMPLES,
        "question": QUESTION,
        "direct_question": DIRECT,
        "cap_eur": args.cap_eur,
        "score_cap_eur": args.score_cap_eur,
        "pages": {
            c["key"]: {k: v for k, v in c.items()}
            | {k: v for k, v in shots[c["key"]].items() if k != "pngs"}
            for c in concepts
        },
    }

    def finish(status: str, code: int) -> int:
        summary["status"] = status
        summary["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        summary["settings"] = {
            k: {"used": dict(m.settings), "refused": m.refused, "model_ids": sorted(m.model_ids)}
            for k, m in models.items()
        }
        summary["spend_eur"] = round(spend.eur() + score_spend.eur(), 2)
        summary["usage"] = {**spend.usage, **score_spend.usage}
        (args.out / "summary.json").write_text(
            json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"status {status}; spent €{summary['spend_eur']:.2f}")
        return code

    first_png = shots[concepts[0]["key"]]["pngs"][0]
    summary["probe"] = probe([claude, gemini], first_png)
    bad = [k for k, v in summary["probe"].items() if not v["ok"]]
    if bad:
        print(f"::error::{', '.join(bad)} did not read the page image: {summary['probe']}")
        return finish("probe-failed", 1)

    summary["estimate"] = estimate(models, respondents, concepts, shots)
    print(
        f"estimate: €{summary['estimate']['total_eur']:.2f} for the run (cap €{args.cap_eur:.2f})"
    )
    if summary["estimate"]["total_eur"] + spend.eur() > args.cap_eur:
        print(f"::error::The estimate is over the €{args.cap_eur:.0f} cap; nothing was asked.")
        return finish("over-cap", 1)
    if args.mode == "estimate":
        return finish("estimate", 0)

    records, status = ask_all(models, respondents, concepts, shots, args.out, args.workers)
    # Scored whether or not the answers' cap was reached: scoring has its own budget.
    summary["pages_result"], error = results(records, respondents, concepts, embedder, anchors)
    if summary["pages_result"] is None:
        summary["scoring_error"] = error
    else:
        for c in concepts:
            page = summary["pages_result"][c["key"]]
            if status != "complete":
                page["themes"] = {"skipped": "the run reached its spending cap before this step"}
                continue
            try:
                page["themes"] = themes(claude, records, respondents, c)
            except OverBudget:
                status = "stopped-at-cap"
                page["themes"] = {"skipped": "the run reached its spending cap before this step"}
    # The answers file holds the scores too, for anyone reading them later.
    with (args.out / "answers.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    ok = status == "complete" and not summary.get("scoring_error")
    return finish(status, 0 if ok else 1)


if __name__ == "__main__":
    sys.exit(main())
