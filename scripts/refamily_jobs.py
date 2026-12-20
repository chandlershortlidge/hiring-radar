"""Give every stored job the job family today's title rule gives it (HIR-536).

The family rule learned two things (HIR-536): customer-facing AI roles (solutions engineer
or architect, applied AI, field and deployed AI engineers, client-facing engineers) are
Forward Deployed Engineer, and roles that are not AI/ML work (DevOps, mobile, frontend,
data engineering, chip design, support, security, AI-trainer gigs) leave the AI families
for the software engineer track, which is collected but not shown. HIR-649 widened both:
hardware, power, thermal, verification, CAD, mechanical, IT, SEO, legal, DevSecOps, cloud
QA and growth-marketing titles leave the AI families, "Forward Deployed" alone is FDE, and
"Reasearch" is research. HIR-688 added IT operations, test/QA, Azure DevOps, browser,
SoC, quality-systems and identity-security titles, and sends "ML Ops" and AI
infrastructure reliability titles to ml-platform. HIR-701 added titles that open with
"Security Engineer" or tie security to a cloud platform, embedded Linux, SAP/ABAP, web-stack
full-stack and UI titles, data-lakehouse titles and paid expert panels. HIR-719 added
AI-trainer gigs ("PyTorch Expert", a title ending in "- PhD", "Software Engineer — Agentic
Coding"), a training course, "Product Engineer - AI Finance", "Data and Cloud Engineer",
"Qualitätsingenieur" and on-prem infrastructure titles. HIR-744 added the employer: an
AI-training gig platform's posting (DataAnnotation, Alignerr, Outlier, and Mercor unless the
job is on Mercor's own careers board) is software engineer whatever its title; "Systems
Administrator" titles leave the AI families and "Machine Learning Infrastructure" titles are
ML platform. HIR-938 added Begun's postings and Prolific's "AI Training" gigs, "Test Automation
Engineer", "Linux Compute Engineer" and programme-manager titles (software engineer), "Data
Scientist, Forward Deployed Engineering" (data scientist) and "ML & Optimization Engineer" (ML
engineer). HIR-999 added "AI Value Engineer", "Azure Engineer", "Engineer, AI-Powered Release" and
"AI Systems Engineer: Trusted Execution" (software engineer), and "ML Engineer — ... Data
Science" (ML engineer). HIR-1130 added application security engineers (unless the title names
AI before that), "Memory Systems Engineer" for accelerators, "AI Fabric Architect", architects
of "Infrastructure Deployment", "Engineer, E-commerce (AI-Native)", "Hardware Production" and
"Factory Test Infrastructure" (software engineer). HIR-1226 added "Paid Acquisition", "Learning
Architect", "Marketing Web Developer", "Technical Onboarding Engineer", "Produktverantwortlicher"
and "Freelance AI Trainer" titles (software engineer), and "AI Customer Engineer" (forward-deployed
engineer). New jobs get the rule when they are stored; this moves the jobs stored before it.

Does: for every stored job whose stored family differs from `app.ingest.stored_family` (its
title, and for a gig platform its employer and links), set the family to that. One line per job (id, title, old → new), then the count.
Without --apply everything is rolled back: the dry run writes nothing.

Does NOT: remove a stored job, change a title, its places or its skills, call a model, or
decide whether it may run: through the repair workflow (`.github/workflows/repair.yml`) it
may run at any count (AGENTS.md "What Chandler is asked", item 4).

Safe to run twice: the second run finds nothing.

To undo one job: `UPDATE job SET family = '<old>' WHERE id = <id>`, with the old family
from the run's output on the ticket; the fresh backup the workflow took before applying has
every row as it was.

    uv run python scripts/refamily_jobs.py            # dry run: the changes and the count
    uv run python scripts/refamily_jobs.py --apply
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db
from app.ingest import stored_family


def changes(conn: sqlite3.Connection) -> list[tuple[int, str, str | None, str]]:
    """(id, title, stored family, today's family) for every job whose family would change. Pure read."""
    out = []
    for r in conn.execute("SELECT id, title, company, family FROM job ORDER BY id").fetchall():
        new = stored_family(conn, r["id"], r["title"] or "", r["company"])
        if new != r["family"]:
            out.append((r["id"], r["title"] or "", r["family"], new))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the change (default: dry run)")
    args = ap.parse_args(argv)
    conn = db.connect(os.environ.get("HIRING_RADAR_DB", "data/hiring-radar.db"))
    db.migrate(conn)
    found = changes(conn)
    for job_id, title, old, new in found:
        print(f"{job_id} · {title!r}: {old} → {new}")
        conn.execute("UPDATE job SET family = ? WHERE id = ?", (new, job_id))
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(found)} job(s) moved to another family")
    else:
        conn.rollback()
        print(
            f"\ndry run: {len(found)} job(s) would move to another family, nothing written; re-run with --apply"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
