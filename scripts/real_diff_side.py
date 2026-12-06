"""One side of the real-postings comparison (HIR-365): what one version of the code makes
of real postings.

Called twice by scripts/real_diff.py, never by hand: once with `--code` pointing at a
checkout of main ("before") and once at the pull request's checkout ("after"). It puts
that checkout first on the import path, so `app` is that version's code, and writes what
it made of the postings to one JSON file. The comparing, the wording and the posting of
the comment are scripts/real_diff.py's.

Does, for every open job it is given (rows as the live site's /api/jobs returns them):
  - the career track the job-family rule puts the title in;
  - the level the job is shown at (its stored level, else the title's own word);
  - for each example profile, the top jobs Best fit ranks first, and how many jobs count
    as a match.
And, only with `--extract`, for each posting of the fixed sample: one reading by this
version's extractor (skills with their requirement, and the four per-job attributes),
plus the provider's token counts so the run's cost can be priced.

Does NOT: compare, word anything, fetch from the site, write to any database or post to
GitHub. It calls the model only with `--extract`, once per sample posting, and never in
tests (the client is injected).

Invariants: the code that decides each answer is the checkout's own, imported by name
(`app.ingest.family_of`, `app.fit`, `app.extract`, `app.taxonomy`), so the two sides
differ exactly where the two versions do. Both sides are given the same rows and the same
`now`, so a difference is never the data moving between runs. A reading that fails is
recorded as failed with its reason, never dropped or retried into a different answer.
"""

import argparse
import importlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# How many jobs of each profile's ranking are compared: the first screen of Best fit.
TOP_N = 10
# Model calls in flight at once while reading the sample.
WORKERS = 8


def load_code(code_dir: str):
    """Import this side's modules from `code_dir`. Returns (ingest, fit, extract, taxonomy)."""
    sys.path.insert(0, str(Path(code_dir).resolve()))
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    return tuple(
        importlib.import_module(f"app.{m}") for m in ("ingest", "fit", "extract", "taxonomy")
    )


def rule_side(jobs: list[dict], profiles: dict[str, dict], now: str, family_of, fit) -> dict:
    """The track and level of every job, and each profile's Best fit. Pure.

    Best fit is ranked as the assistant tools rank it: jobs first seen in the last month
    and seen listed in the last week, read by the model, best first."""
    per_job = {
        str(j["id"]): {"family": family_of(j.get("title") or ""), "seniority": fit.job_seniority(j)}
        for j in jobs
    }
    candidates = [j for j in fit.seen_lately(fit.recent_jobs(jobs, now), now) if j.get("read")]
    ranking = {}
    for name, profile in profiles.items():
        ranked = fit.rank_jobs(profile, candidates)
        ranking[name] = {
            "top": [j["id"] for j in ranked[:TOP_N]],
            "matches": sum(1 for j in candidates if fit.is_match(profile, j)),
        }
    return {"jobs": per_job, "ranking": ranking}


def reading(extraction) -> dict:
    """What a reading says about a posting, in plain JSON."""
    return {
        "skills": {m.skill_id: m.requirement for m in extraction.mentions},
        "seniority": extraction.seniority.level,
        "german": extraction.german.requirement,
        "degree": extraction.degree.level,
        "production": extraction.production.requirement,
        "usage": extraction.usage,
    }


def extract_side(
    postings: list[dict], extract, tax, client, model: str, workers: int = WORKERS
) -> dict:
    """Read every sample posting once with this side's extractor. Each posting is a dict
    with id, title and text. A failure is kept as {"failed": reason}."""

    def one(p):
        try:
            text = extract.extraction_input(p.get("title"), p["text"])
            return str(p["id"]), reading(extract.extract(text, tax, client, model))
        except Exception as e:  # one bad reading must not lose the other 149
            return str(p["id"]), {"failed": f"{type(e).__name__}: {e}"[:300]}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        readings = dict(pool.map(one, postings))
    return {"version": extract.extractor_version(tax, model), "model": model, "readings": readings}


def skill_names(tax) -> dict[str, str]:
    return {sid: s.display for sid, s in tax.skills.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--code", required=True, help="the checkout whose app/ decides the answers")
    ap.add_argument("--jobs", required=True, help="JSON: {now, jobs: [...]} from the live site")
    ap.add_argument("--profiles", required=True, help="JSON: {name: profile}")
    ap.add_argument("--extract", help="JSON: the sample postings [{id, title, text}] to read")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    ingest, fit, extract, taxonomy = load_code(args.code)
    tax = taxonomy.Taxonomy.load()
    model = extract.DEFAULT_MODEL
    data = json.loads(Path(args.jobs).read_text())
    out = {
        "skill_names": skill_names(tax),
        "extractor_version": extract.extractor_version(tax, model),
    }
    out.update(
        rule_side(
            data["jobs"],
            json.loads(Path(args.profiles).read_text()),
            data["now"],
            ingest.family_of,
            fit,
        )
    )
    if args.extract:
        postings = json.loads(Path(args.extract).read_text())
        out["extraction"] = extract_side(postings, extract, tax, extract.make_client(), model)
    Path(args.out).write_text(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
