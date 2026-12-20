"""One-off (HIR-185): take `ai-deployment` off the eight jobs that carry it only through the
bare word "deployment".

Run through the repair workflow (`.github/workflows/repair.yml`, HIR-574).

The 2026-11-01 rule (HIR-101) says bare "deployment" is ordinary software delivery, not
getting a model into use; decisions/2026-12-18-hir-185 says it holds for what the model
extracts too. On 5 Nov 2026 eight stored mentions broke it, each the job's only
`ai-deployment` mention (a job holds one mention per skill), so the skill drops from 36 jobs
to 28 on those figures.

Does: for each job in WRONG, remove its `ai-deployment` mention only while its quote is
still exactly the one listed; otherwise the line says "skipped" and why. Prints every
removed row in full, so it can be put back. Ends with the number of jobs carrying
`ai-deployment` before and after.

Does NOT: touch any other skill, job or mention, remove a job, or call a model.

Safe to run twice: the second run skips every job.

Undo, per removed line: `INSERT INTO skill_mention (job_id, skill_id, requirement, raw_text,
taxonomy_version, extractor_version, alternative_group) VALUES (...)` with the printed values.

    uv run python scripts/remove_bare_deployment_hir185.py            # dry run
    uv run python scripts/remove_bare_deployment_hir185.py --apply
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db  # noqa: E402

SKILL = "ai-deployment"
# job id -> the stored quote, as listed on HIR-185.
WRONG = {
    18: "deployment",
    114: "Deployment-Patterns",
    125: "Deployment",
    126: "deployment",
    211: "Deployment",
    213: "including evaluation, deployment, and production support",
    329: "deployment at scale",
    420: "deployment, serving and inference",
}


def jobs_with_skill(conn) -> int:
    return conn.execute(
        "SELECT COUNT(DISTINCT job_id) FROM skill_mention WHERE skill_id = ?", (SKILL,)
    ).fetchone()[0]


def remove(conn) -> list[str]:
    """Remove the wrong mentions; one line per job in WRONG. Does not commit."""
    lines = []
    for job_id, quote in WRONG.items():
        r = conn.execute(
            "SELECT id, requirement, raw_text, taxonomy_version, extractor_version,"
            " alternative_group FROM skill_mention WHERE job_id = ? AND skill_id = ?",
            (job_id, SKILL),
        ).fetchone()
        if r is None:
            lines.append(f"{job_id} · skipped: no {SKILL} mention stored")
            continue
        if r["raw_text"] != quote:
            lines.append(f"{job_id} · skipped: its quote is {r['raw_text']!r}, not {quote!r}")
            continue
        conn.execute("DELETE FROM skill_mention WHERE id = ?", (r["id"],))
        lines.append(
            f"{job_id} · removed · {r['requirement']} · {r['raw_text']!r}"
            f" · taxonomy {r['taxonomy_version']} · extractor {r['extractor_version']}"
            f" · group {r['alternative_group']}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    before = jobs_with_skill(conn)
    lines = remove(conn)
    after = jobs_with_skill(conn)
    if args.apply:
        conn.commit()
    else:
        conn.rollback()
    prefix = "" if args.apply else "[dry run] "
    for line in lines:
        print(prefix + line)
    print(f"{prefix}{SKILL}: {before} jobs before, {after} after")
    return 0


if __name__ == "__main__":
    sys.exit(main())
