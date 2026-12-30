"""Command line: `uv run python -m app <command>`.

  poll              fetch all enabled feeds, ingest, extract skills for new jobs; --only ashby:jupus polls one feed;
                    --launch CITY (a launch's first collection) reads only CITY's new jobs, after pricing them;
                    --region europe|us polls only that region's feeds (the VM's two daily runs, HIR-369).
                    Readings run as one Anthropic Message Batch — half price, waits for it to finish (HIR-222)
  extract           extract skills for any job still missing them (e.g. after a taxonomy bump); batches, as poll does
  read-pending      the one bulk read of a place or career track whose postings were stored unread
                    (read: later in app/scope.py): --city X and/or --family Y. Prints the job count and
                    the cost first; --dry-run stops there, a real run needs --cap EUR and stops above it.
                    Jobs keep the day they were first collected (HIR-396)
  sample            draw unread postings to build a skill list from: --family Y and/or --city X, --n 50,
                    spread across places and employers; --out FILE (default: prints JSON). No model call
  add-text          add one job from pasted text (reads stdin): --company --title --location --found-via
  add-screenshot    add one job from an image file (stage 1 vision → stage 2): same flags + path
  check             is this careers-page URL already in the DB? If not, why no feed stored it. --add ingests it;
                    every check is logged for the coverage line in `stats`. Takes many URLs, or --file urls.txt.
                    --city is the city the links were collected for (default Berlin): logged for a link
                    whose page gives no location (HIR-322).
                    Ends by copying the check log to the server, where misses are counted (HIR-294)
  receive-checks    the server's end of that copy: reads check records on stdin, stores the new ones
  record-inbox      save the jobs the inbox scan found in job-alert emails as checks, hit or miss, with
                    no company link needed (--file records.json, or - for stdin); sent to the server
                    like a check (HIR-509)
  batches           list the bulk readings (Message Batches) submitted but not yet collected; the next
                    poll or extract collects them before submitting anything new (HIR-577)
  stats             counts by city and source; share of jobs a feed has seen (legacy imports excluded);
                    checked URLs split by whether a feed can reach them now
  miss-reasons      why checked jobs were missed: count per reason, per city, per careers system;
                    --since/--until YYYY-MM-DD pick the range (HIR-290)
  discover-boards   web-search for Greenhouse/Lever/Ashby/JOIN boards we don't poll, check each live, report;
                    --add source:token appends to feeds.json, --reject source:token --reason R remembers a no;
                    --launch CITY applies the written board policy itself and adds what passes,
                    then runs backfill-places for that city
  backfill-places   credit stored jobs, open and closed, with every tracked city their location names
                    (a "Berlin, London" job stored before London was a city gains London). Only adds;
                    --city CITY limits it to one, --dry-run writes nothing. No model call (HIR-331)
  merge-duplicates  fold open jobs that copy an older open job into it (dry run unless --apply)
  repair-companies  fill in companies on jobs stored without one and merge the duplicates
                    that appear; a dry run by default, --apply writes (HIR-198)
  repair-titles     tidy every stored title the way a new job's is tidied (places, salaries,
                    "View role", requisition ids); a dry run by default, --apply writes (HIR-540)
  reread-cost       what a change to the extractor or the skill list would cost to merge:
                    the jobs it would re-read x what a reading has actually cost. Makes no
                    model call. Put its figure in the PR body (HIR-221). Opens the database
                    read-only and never applies migrations (HIR-265)
  caretaker         the morning check of every job source after the poll: logs what is broken, files
                    the day's fixes to the list of job sources as one Linear ticket (never edits
                    feeds.json itself) and re-runs a collection that failed, once (HIR-261);
                    `caretaker apply-fixes FILE|-` makes a filed ticket's fixes in feeds.json, for
                    the pull request that carries the ticket out; Mondays, posts the Monday summary to Linear
                    when LINEAR_API_KEY is set: what needs Chandler, what merged, what was
                    sent back and fixed, how often a worker asked a stronger agent, the lead
                    agent's week (read from its log on Linear), what broke on the live site
                    (read from the robot visitor's Linear tickets), then the job sources
                    (HIR-257, HIR-264, HIR-274, HIR-260)
                    Also files the ticket for company boards "Add a job" found missing (HIR-324)
  flags             why each job flagged "doesn't belong here" showed: every filter that was on
                    screen against what was stored and what the posting says, grouped by cause.
                    Makes no model call. --fixed ID [ID ...] closes flags whose cause is fixed,
                    which takes the "flagged" mark off their jobs (HIR-226)
  posting-check     open the posting link of every open job first seen over 7 days ago, once a day,
                    skipping one a company board or complete feed listed in the last 24 hours,
                    and close the job when the page is missing or says the posting is over; prints
                    the count per job site. The 09:00 Berlin timer runs it after the poll (HIR-739)
  migrate           apply pending migrations and exit

Database path: $HIRING_RADAR_DB, default ./data/hiring-radar.db.
"""

import argparse
import json
import os
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from app.env import load_env, main_checkout_env  # noqa: E402,F401  (main_checkout_env: tests)

# Earlier wins: the real environment, then this checkout's .env, then the main checkout's.
load_env(ROOT)

from app import add, db, geo, langsmith_live, run_cost, send_checks  # noqa: E402
from app.check import (
    assumed_city,
    check_url,
    checked_coverage,
    job_coverage,
    log_check,  # noqa: E402
    reach_breakdown,
)
from app.extract import make_client  # noqa: E402
from app.ingest import Screenshot, job_id_for_screenshot, now_iso  # noqa: E402
from app.labels import import_answers  # noqa: E402
from app.pipeline import extract_pending, held_line, unlogged_extractions  # noqa: E402
from app.poll import FEEDS_PATH, load_feeds, poll_feeds, region_line, select_feeds, select_region  # noqa: E402
from app.sources import Posting  # noqa: E402
from app.taxonomy import Taxonomy  # noqa: E402
from app.transcribe import DEFAULT_MODEL as VISION_MODEL, transcribe  # noqa: E402

DB_PATH = Path(os.environ.get("HIRING_RADAR_DB", ROOT / "data" / "hiring-radar.db"))


def open_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(DB_PATH)
    applied = db.migrate(conn)
    if applied:
        print(f"applied migrations: {applied}")
    return conn


def require_anthropic_key():
    """Stop with one clear line when the key is missing. Without this the SDK looks for a
    credentials file instead and every job fails on its own with an error that never
    names the key: 510 identical lines on one poll (HIR-127)."""
    if not os.environ.get("ANTHROPIC_API_KEY", "").strip():
        sys.exit("ANTHROPIC_API_KEY is not set: add it to .env (see .env.example)")


def run_extraction(
    conn,
    limit=None,
    job_ids=None,
    run_kind=langsmith_live.REREAD,
    batch=False,
    cost_kind=run_cost.REREAD,
    first_reads_only=False,
    wait_open_batches=True,
    trace_idle=True,
):
    """Extract pending jobs; `job_ids` narrows to those jobs. The add commands pass the one job
    they added, so adding a posting never triggers a full re-extract after a version bump.

    `run_kind` only names the run in LangSmith (HIR-160). `batch=True` submits the queue
    as one Anthropic Message Batch instead of one call per job (HIR-222) — the poll and a
    full re-read pass it; the add commands never do, since a person is waiting for that job.
    `cost_kind` is what the run is recorded as, with its cost, for the admin page, the
    over-cost alert and the Monday summary (app/run_cost.py, HIR-449)."""
    require_anthropic_key()
    tax = Taxonomy.load()
    started = now_iso()
    report = extract_pending(
        conn,
        tax,
        limit=limit,
        job_ids=job_ids,
        run_kind=run_kind,
        batch=batch,
        first_reads_only=first_reads_only,
        wait_open_batches=wait_open_batches,
        trace_idle=trace_idle,
    )
    run_cost.record(conn, cost_kind, report, started, batch)
    print(report.line())
    print(report.log_line(unlogged_extractions(conn)))
    if line := report.cost_line():
        print(line)
    if line := report.grounding_line():
        print(line)
    # The size of the run decides, not whether its jobs were named: a launch's first read
    # and read-pending name hundreds of jobs, and a hand-add's one job can never reach the
    # all-blank threshold (HIR-425).
    if report.all_blank:
        sys.exit(
            f"ERROR: extraction produced zero skills across all {report.attempted} jobs"
            " — the extractor is broken (prompt, schema, key or model), not the postings."
            " Nothing was dropped; the stored answers carry the current version and WILL NOT"
            " be retried until the extractor changes (HIR-193)."
        )
    read_facts(conn, job_ids=job_ids, batch=batch)
    return report


def read_facts(conn, job_ids=None, batch=False, limit=None):
    """The summary and facts the opened job shows (HIR-545), read after the skills: for the
    named jobs, or for every open job still without them. A separate reading, so a failure
    here never undoes or fails the skill reading before it."""
    from app import job_facts

    started = now_iso()
    try:
        report = job_facts.read_pending(conn, job_ids=job_ids, batch=batch, limit=limit)
    except Exception as e:  # noqa: BLE001 — the skills are stored; the facts retry next run
        print(f"facts: not read this run ({e})")
        return None
    run_cost.record(conn, run_cost.FACTS, report, started, batch)
    if report.attempted:
        print(report.line())
    return report


def cmd_read_facts(args):
    from app import job_facts

    conn = open_db()
    print(job_facts.cost_line(conn))
    if args.dry_run:
        print("dry run: nothing read")
        return
    require_anthropic_key()
    read_facts(conn, batch=not args.direct, limit=args.limit)


def current_version() -> str:
    from app.extract import DEFAULT_MODEL, extractor_version

    return extractor_version(Taxonomy.load(), DEFAULT_MODEL)


def print_held(conn):
    """One line for the jobs stored unread on purpose, kept apart from anything that
    failed to read; nothing when no place or track is set to read later (HIR-396)."""
    if line := held_line(conn, current_version()):
        print(line)


def cmd_import_labels(args):
    """Load each labeller's own answer from the run folders, so the panel's disagreement is
    data in the database and not only files on someone's disk (HIR-170)."""
    print(import_answers(open_db()).line())


def cmd_indexnow(args):
    """Submit canonical public open job and live market URLs to IndexNow (HIR-1358)."""
    from app import indexnow

    conn = open_db()
    try:
        urls = indexnow.urls_for_open_site(conn, now_iso(), limit=args.limit)
    finally:
        conn.close()
    res = indexnow.submit(urls, dry_run=args.dry_run)
    if res["skipped"]:
        print(f"indexnow: skipped ({res['reason']}; {len(urls)} URL(s) collected)")
    elif res["errors"]:
        print(
            f"indexnow: submitted {res['sent']}/{len(urls)} URL(s) with errors: {', '.join(res['errors'])}"
        )
    else:
        print(
            f"indexnow: submitted {res['sent']} URL(s) in {res['batches']} batch(es) ({res['statuses']})"
        )


def cmd_poll(args):
    if not args.no_extract:
        require_anthropic_key()  # before the fetch, so no job is stored that cannot then be read
    try:
        feeds = select_feeds(select_region(load_feeds(), args.region), args.only)
    except ValueError as e:
        sys.exit(str(e))
    if args.region:
        print(region_line(args.region, feeds))
    if args.launch and args.launch not in geo.ACTIVE_CITIES:
        sys.exit(f"{args.launch!r} is not collected; add it to geo.ACTIVE_CITIES first")
    conn = open_db()
    try:
        r = poll_feeds(conn, feeds)
    except Exception:
        # 8 Dec: the US poll crashed while storing and never reached the reading step, so a
        # day of postings showed "not read yet". What was stored before a crash is read
        # anyway; the crash itself is still raised (and reported) afterwards. Since HIR-838
        # a crash while storing one feed is reported and recorded inside poll_feeds, which
        # carries on (HIR-1084); this catches whatever else stops it.
        if not args.no_extract and not args.launch:
            print("poll: stopped by an error while storing; reading what was stored first")
            read_new_jobs(conn)
        raise
    print(f"TOTAL {r.line()}")
    print_held(conn)
    if args.no_extract:
        return
    if args.launch:  # a launch's first collection reads only the city's new jobs (HIR-380)
        launch_first_reading(conn, r.new_job_ids, args.launch)
        return
    if not args.only:
        fill_full_texts(conn)
    # New jobs first, as a small batch of their own: on 9 Dec the day's 40 new postings sat
    # in one batch with 2,800 re-reads and showed "not read yet" until all of it ended.
    read_new_jobs(conn)
    new_job_ids = getattr(r, "new_job_ids", None)
    if new_job_ids:
        from app import indexnow

        indexnow.notify_after_poll(conn, new_job_ids)
    # A poll of named boards reads only what has never been read; re-reads after a
    # version bump belong to the full daily poll (HIR-576) or batched re-read (HIR-1289).
    if args.first_reads_only:
        print("re-reads: deferred to batched re-read (--first-reads-only)")
        return
    if not args.only:
        from app.pipeline import pending_count

        # Only when a re-read is waiting. Without this the second pass held nothing but the
        # few postings that had just read blank, read them blank again, took "every job
        # blank" for a broken reader and ended the collection as failed (10 Dec, US).
        if pending_count(conn, current_version(), stale_only=True) == 0:
            print("re-reads: none waiting")
            return
        run_extraction(
            conn,
            run_kind=langsmith_live.POLL,
            batch=True,
            cost_kind=run_cost.POLL,
            first_reads_only=False,
        )


def fill_full_texts(conn):
    """Look for the full text of new jobs stored with a board's summary, before they are read
    (HIR-667). Off until config/full_text.json turns it on. A failure here must not keep the
    day's jobs from being read."""
    from datetime import datetime, timezone

    from app import full_text, poll

    try:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        full_text.daily(conn, poll.full_text_allowance(conn, month))
    except Exception as e:
        print(f"full texts: FAILED {type(e).__name__}: {str(e)[:200]}")


def read_new_jobs(conn, wait_open_batches=True, trace_idle=True):
    """Read every stored job that has never been read, and nothing else. `trace_idle=False`
    (the hourly catch-up) sends no LangSmith trace when there is nothing to read (HIR-1112)."""
    return run_extraction(
        conn,
        run_kind=langsmith_live.POLL,
        batch=True,
        cost_kind=run_cost.POLL,
        first_reads_only=True,
        wait_open_batches=wait_open_batches,
        trace_idle=trace_idle,
    )


# A job the public can see must not stay unread longer than this (cmd_catch_up).
UNREAD_ALARM_HOURS = 6


class JobsLeftUnread(RuntimeError):
    """Raised by the hourly catch-up so the failure reaches Sentry and becomes a ticket."""


def old_unread_jobs(conn, hours=UNREAD_ALARM_HOURS, now=None):
    """Ids of jobs that should have been read, never were, and were stored over `hours` ago."""
    from datetime import datetime, timedelta, timezone

    from app.pipeline import _pending_where

    where, params = _pending_where(
        current_version(),
        job_ids=None,
        place=None,
        family=None,
        include_held=False,
        stale_only=False,
        now=None,
        first_reads_only=True,
    )
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=hours)
    rows = conn.execute(
        f"SELECT j.id FROM job j WHERE {where} AND j.first_seen < ? ORDER BY j.id",
        [*params, cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")],
    ).fetchall()
    return [r[0] for r in rows]


class TestAlarm(RuntimeError):
    """Raised on purpose by `test-alarm`. Nothing is wrong."""


def cmd_test_alarm(args):
    """Prove the alarm path end to end: crash on purpose, so Sentry gets an error from the
    server and its alert emails Chandler and files a ticket. Run by the "Test alarm" workflow."""
    raise TestAlarm(
        "Test alarm, raised on purpose to prove server errors reach Sentry, email and Linear."
        " Nothing is wrong. Close this."
    )


def cmd_catch_up(args):
    """The hourly safety net (deploy/hiring-radar-catch-up.timer): read any job a poll
    stored and did not read, whatever stopped it, then fail loudly if a job has still been
    unread for over UNREAD_ALARM_HOURS. Normally there is nothing to read and it costs
    nothing. It never re-reads, and it is not started while a poll is running."""
    conn = open_db()
    read_new_jobs(conn, wait_open_batches=False, trace_idle=False)
    left = old_unread_jobs(conn)
    if left:
        raise JobsLeftUnread(
            f"{len(left)} job(s) stored over {UNREAD_ALARM_HOURS} hours ago are still not"
            f" read: ids {left[:20]}"
        )
    print("catch-up: no job has been waiting unread")


def launch_first_reading(conn, new_job_ids, city):
    from app import launch_read
    from app.extract import DEFAULT_MODEL, extractor_version

    plan = launch_read.plan(
        conn, new_job_ids, city, extractor_version(Taxonomy.load(), DEFAULT_MODEL)
    )
    print()
    for line in plan.lines():
        print(line)
    if plan.over_cap:
        sys.exit(2)
    if plan.to_read:
        run_extraction(
            conn,
            job_ids=plan.to_read,
            run_kind=langsmith_live.POLL,
            batch=True,
            cost_kind=run_cost.LAUNCH,
        )


def cmd_extract(args):
    conn = open_db()
    print_held(conn)
    stale_ids = None
    if args.stale_only:
        from app.pipeline import pending_jobs

        stale_rows = pending_jobs(conn, current_version(), stale_only=True)
        if not stale_rows:
            print("re-reads: none waiting")
            return
        stale_ids = [r["id"] for r in stale_rows]
    if args.cap is not None:
        from app import reread_cost as rc

        if stale_ids is not None:
            n_jobs = len(stale_ids)
        else:
            from app.pipeline import pending_count

            n_jobs = pending_count(conn, current_version(), stale_only=False)
        cost = rc.cost_of_reading(conn, n_jobs)
        print(
            f"Queued jobs to read: {cost.jobs} "
            f"(estimated €{cost.eur_total:.2f} at €{cost.eur_per_reading:.4f}/reading)."
        )
        for line in rc.report_lines(cost):
            print(line)
        if cost.eur_total > args.cap:
            print(
                f"REFUSED: estimated re-read cost €{cost.eur_total:.2f} exceeds cap €{args.cap:.2f}; "
                "no model call made."
            )
            sys.exit(2)
    run_extraction(
        conn,
        args.limit,
        job_ids=stale_ids,
        run_kind=langsmith_live.REREAD,
        batch=True,
        cost_kind=run_cost.REREAD,
    )


def cmd_read_pending(args):
    """The one bulk read of a place's or track's waiting jobs (HIR-396). The plan, its
    count and its cost come from app/read_pending.py; this prints it, stops on --dry-run or
    above the cap, and otherwise reads exactly those jobs as one batch."""
    from app import read_pending

    if not args.dry_run:
        if args.cap is None:
            sys.exit(
                "read-pending: a real run needs --cap EUR, the most it may spend; "
                "--dry-run prints the job count and the cost and reads nothing"
            )
        require_anthropic_key()
    conn = open_db()
    try:
        plan = read_pending.plan(conn, current_version(), args.city, args.family, args.cap)
    except ValueError as e:
        sys.exit(str(e))
    for line in plan.lines():
        print(line)
    if args.dry_run:
        print("dry run: nothing read")
        return
    if plan.over_cap:
        sys.exit(2)
    if (
        not plan.to_read
    ):  # nothing to read: no run, no trace (an empty list would read nothing, HIR-426)
        return
    run_extraction(
        conn,
        job_ids=plan.to_read,
        run_kind=langsmith_live.BACKFILL,
        batch=True,
        cost_kind=run_cost.BULK_READ,
    )
    print(
        "While this place or track is still set to read later in app/scope.py, postings "
        "collected from now on wait again; set it to read now so the daily collection reads them."
    )


def cmd_sample(args):
    """Unread postings for building a skill list (HIR-396). No model call, nothing written
    to the database."""
    from app import sample

    try:
        pool = sample.unread(open_db(), args.family, args.city)
    except ValueError as e:
        sys.exit(str(e))
    picked = sample.spread(pool, args.n, args.seed)
    out = json.dumps(
        {
            "family": args.family,
            "city": args.city,
            "seed": args.seed,
            "asked": args.n,
            "available": len(pool),
            "postings": picked,
        },
        indent=2,
        ensure_ascii=False,
    )
    summary = (
        f"sample: {len(picked)} of {len(pool)} unread postings, from "
        f"{len({p['company'] for p in picked})} employers"
    )
    if args.out:
        Path(args.out).write_text(out + "\n")
        print(f"{summary}, written to {args.out}")
    else:
        print(out)
        print(summary, file=sys.stderr)


def cmd_add_text(args):
    text = sys.stdin.read().strip()
    if not text:
        sys.exit("no text on stdin")
    conn = open_db()
    p = Posting(
        source="paste",
        source_job_id="",
        url=args.url or "",
        company=args.company,
        title=args.title,
        location_raw=args.location,
        description_text=text,
    )
    res = add.add_by_hand(conn, p, args.found_via)
    print(res.line())
    if res.is_new and not args.no_extract:
        run_extraction(
            conn, job_ids=[res.job_id], run_kind=langsmith_live.ADD, cost_kind=run_cost.ADD
        )


def cmd_add_screenshot(args):
    data = Path(args.path).read_bytes()
    require_anthropic_key()  # the transcription below is a model call too
    conn = open_db()
    import hashlib

    existing = job_id_for_screenshot(conn, hashlib.sha256(data).hexdigest())
    if existing:
        print(f"already added as job {existing}")
        return
    t = transcribe(data, make_client(), VISION_MODEL)
    p = Posting(
        source="screenshot",
        source_job_id="",
        url=args.url or "",
        company=args.company,
        title=args.title,
        location_raw=args.location,
        description_text=t.text,
    )
    # The image rides the same transaction as the job, so the two cannot come apart and
    # leave a job the next upload of this file would not recognise (HIR-210).
    res = add.add_by_hand(
        conn, p, args.found_via, screenshot=Screenshot(data, t.sha256, t.media_type)
    )
    print(res.line())
    if res.is_new and not args.no_extract:
        run_extraction(
            conn, job_ids=[res.job_id], run_kind=langsmith_live.ADD, cost_kind=run_cost.ADD
        )


def check_urls_from(args) -> list[str]:
    """URLs from the arguments plus --file (one per line, `-` = stdin; blanks and # lines skipped), deduplicated in order."""
    urls = list(args.url)
    if args.file:
        lines = (sys.stdin if args.file == "-" else open(args.file)).read().splitlines()
        urls += [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    return list(dict.fromkeys(urls))


def cmd_check(args):
    urls = check_urls_from(args)
    if not urls:
        sys.exit("no URLs given")
    if len(urls) > 1 and (args.title or args.location):  # --company is fine: one company's board
        sys.exit("--title/--location describe one posting; check that URL on its own")
    conn = open_db()
    feeds = load_feeds()
    for url in urls:
        if len(urls) > 1:
            print(f"== {url}")
        try:
            check_one(conn, url, feeds, args)
        except Exception as e:  # one dead page must not stop a batch
            print(f"error: {type(e).__name__}: {str(e)[:200]}")
    send_checks.after_check(conn, DB_PATH)


def cmd_receive_checks(args):
    try:
        records = json.loads(sys.stdin.read())["checks"]
        added, held = send_checks.receive(open_db(), records)
    except (ValueError, KeyError, TypeError) as e:
        sys.exit(f"receive-checks: {type(e).__name__}: {str(e)[:200]}")
    print(json.dumps({"added": added, "already_held": held}))


def cmd_record_inbox(args):
    """The inbox scan's save step (HIR-509): one check per job from the alert emails."""
    from app import inbox

    try:
        text = sys.stdin.read() if args.file == "-" else open(args.file).read()
        rows = inbox.parse(json.loads(text))
    except (ValueError, OSError) as e:
        sys.exit(f"record-inbox: nothing saved: {type(e).__name__}: {str(e)[:300]}")
    conn = open_db()
    saved, held = inbox.save(conn, rows, now_iso())
    print(f"{saved} saved, {held} already in the check log")
    send_checks.after_check(conn, DB_PATH)


def check_one(conn, url, feeds, args):
    r = check_url(conn, url, feeds, args.company, args.title, args.location)
    log_check(
        conn,
        r,
        args.found_via,
        now_iso(),
        run_for=args.city,
        source=getattr(args, "source", "manual"),
    )
    print(r.line())
    for n in r.notes:
        print(f"  note: {n}")
    if assumed_city(r, args.city):
        print(
            f"  note: no location on the page; city recorded as {args.city}, "
            f"the city this check is run for (--city)"
        )
    if not args.add or r.posting is None:
        return
    # Every add-by-link rule lives in app/add.py, so no caller can drift from another.
    d = add.decide(r)
    if d.action == add.EXISTS:
        print(f"add: skipped — already job {d.job_id}")
        return
    if d.action == add.NEEDS_COMPANY:
        print("add: refused — no company found on the page; pass --company")
        return
    if d.action == add.TOO_SHORT:
        print(
            f"add: refused — only {d.characters} characters of posting text; "
            f"paste it with add-text instead"
        )
        return
    res = add.add_by_hand(conn, r.posting, args.found_via, require_city=d.require_city)
    print(f"add: {res.line()}")
    if (res.is_new or res.refreshed) and not args.no_extract:
        run_extraction(
            conn, job_ids=[res.job_id], run_kind=langsmith_live.ADD, cost_kind=run_cost.ADD
        )


def cmd_stats(args):
    conn = open_db()
    print("jobs by city:")
    for r in conn.execute(
        "SELECT coalesce(city,'(none)') c, count(*) n FROM job GROUP BY c ORDER BY n DESC"
    ):
        print(f"  {r['c']:<16}{r['n']}")
    print("sightings by source:")
    for r in conn.execute(
        "SELECT source, count(*) n FROM job_source GROUP BY source ORDER BY n DESC"
    ):
        print(f"  {r['source']:<16}{r['n']}")
    seen, counted, legacy = job_coverage(conn)
    if counted:
        print(
            f"jobs a feed has seen: {seen}/{counted} ({seen / counted:.0%}); "
            f"{counted - seen} added by hand only (excludes {legacy} legacy imports)"
        )
    covered, checked = checked_coverage(conn)
    if checked:
        print(
            f"checked URLs (first check each): {checked}, feed already had {covered} ({covered / checked:.0%})"
        )
        for kind, n in reach_breakdown(conn, load_feeds()).items():
            print(f"  {kind:<22}{n}")
    pending = conn.execute("SELECT count(*) FROM proposed_skill WHERE status='pending'").fetchone()[
        0
    ]
    print(f"proposed skills pending review: {pending}")


def cmd_batches(args):
    from app.pipeline import open_batch_lines

    for line in open_batch_lines(open_db()):
        print(line)


def cmd_miss_reasons(args):
    from app import misses

    for line in misses.report_lines(
        misses.records(open_db(), args.since, args.until), args.since, args.until
    ):
        print(line)


def cmd_discover_boards(args):
    from datetime import date

    from app import discover
    from app.sources import brave

    if args.reject and not args.reason:
        sys.exit("--reject needs --reason")
    if args.add or args.reject:  # approval only: no search
        try:
            for b in args.add:
                added = discover.add_board(discover.parse_board(b))
                print(f"{b}: {'added to' if added else 'already in'} config/feeds.json")
            for b in args.reject:
                done = discover.reject_board(
                    discover.parse_board(b), args.reason, date.today().isoformat()
                )
                print(f"{b}: {'added to' if done else 'already in'} config/boards_rejected.json")
        except ValueError as e:
            sys.exit(str(e))
        return
    try:
        key = brave.api_key()
    except brave.MissingKey as e:
        sys.exit(str(e))
    config = json.loads(discover.CONFIG_PATH.read_text())
    try:
        r = discover.run(
            config,
            json.loads(FEEDS_PATH.read_text()),
            json.loads(discover.REJECTED_PATH.read_text()),
            lambda q: brave.fetch(q, key, config.get("count", 20)),
            city=args.launch,
        )
    except ValueError as e:
        sys.exit(str(e))
    for line in discover.report_lines(r):
        print(line)
    if not args.launch:
        return
    from app.geo import ACTIVE_CITIES

    if args.launch not in ACTIVE_CITIES:
        sys.exit(f"{args.launch!r} is not collected; add it to geo.ACTIVE_CITIES first")
    if args.launch not in geo.REGION_OF:
        sys.exit(
            f"{args.launch!r} has no region, so neither daily poll covers it; add it to geo.REGION_OF first"
        )
    decisions = discover.launch_decisions(r.candidates)
    price, readings = _measured_price_per_reading()
    cost, daily, breach = discover.launch_caps(decisions, price)
    applied = not breach and not args.dry_run
    if applied:
        for d in decisions:
            if d.verdict == "add":
                discover.add_board(d.board)
    print()
    for line in discover.launch_report_lines(
        args.launch, decisions, cost, daily, breach, applied, measured_readings=readings
    ):
        print(line)
    if breach:
        sys.exit(2)
    from app.geo import CITIES

    if args.launch in CITIES:  # the stored jobs whose posting already named it (HIR-331)
        from app.backfill_places import backfill, report_lines

        print()
        for line in report_lines(backfill(open_db(), city=args.launch, apply=applied), args.launch):
            print(line)


def _measured_price_per_reading() -> tuple[float | None, int]:
    """(euros per reading, readings it was averaged from), or (None, 0) when the database
    holds too few readings — or is missing or older than this code — so the launch falls
    back to the hand-made guess (HIR-225).

    The same figure `reread-cost` reports and the launch's first collection checks its cap
    against. Opened read-only, never migrated, like `reread-cost` (HIR-265)."""
    import sqlite3

    from app.reread_cost import cost_of_reading

    if not DB_PATH.exists():
        return None, 0
    conn = db.connect_readonly(DB_PATH)
    try:
        c = cost_of_reading(conn, 1)
    except sqlite3.OperationalError:
        return None, 0
    finally:
        conn.close()
    return (c.eur_per_reading, c.readings) if c.measured else (None, 0)


def cmd_backfill_places(args):
    from app.backfill_places import backfill, report_lines

    try:
        b = backfill(open_db(), city=args.city, apply=not args.dry_run)
    except ValueError as e:
        sys.exit(str(e))
    for line in report_lines(b, args.city):
        print(line)


def cmd_markup_postings(args):
    """Count the stored postings whose text is web-page markup, by where they came from
    (HIR-420). Reads only. The job page shows them as text already; the model read the
    markup, which is what the list is for."""
    from app.html_text import looks_like_markup

    conn = open_db()
    ids = [
        r["id"]
        for r in conn.execute("SELECT id, description_text FROM job ORDER BY id")
        if looks_like_markup(r["description_text"] or "")
    ]
    print(f"stored postings whose text is markup: {len(ids)}")
    by_source: dict[str, list[int]] = {}
    for job_id in ids:
        first = conn.execute(
            "SELECT source, url FROM job_source WHERE job_id = ? ORDER BY first_seen, id LIMIT 1",
            (job_id,),
        ).fetchone()
        name = (
            "(no source)"
            if first is None
            else " ".join(
                x
                for x in (first["source"], urllib.parse.urlsplit(first["url"] or "").hostname)
                if x
            )
        )
        by_source.setdefault(name, []).append(job_id)
    for name, jobs in sorted(by_source.items(), key=lambda kv: -len(kv[1])):
        print(
            f"  {name:<44}{len(jobs):>5}   job ids: {', '.join(map(str, jobs[:10]))}{' ...' if len(jobs) > 10 else ''}"
        )


def cmd_merge_duplicates(args):
    from app.ingest import now_iso
    from app.repair import LEAVE_ALONE, merge_open_duplicates

    conn = open_db()
    # The same hold-back list as scripts/merge_duplicates.py (HIR-1177): without it this
    # command folded the jobs a person had judged to be a different role.
    lines = merge_open_duplicates(conn, now_iso(), LEAVE_ALONE)
    for l in lines:
        print(l.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(lines)} duplicate job(s) merged into the job they copy")
    else:
        conn.rollback()
        print(
            f"\ndry run — {len(lines)} duplicate job(s) found, nothing written; re-run with --apply"
        )


def cmd_repair_titles(args):
    from app.repair import repair_titles

    conn = open_db()
    lines = repair_titles(conn)
    for l in lines:
        print(l.line())
    if args.apply:
        conn.commit()
        print(f"\napplied: {len(lines)} title(s) tidied")
    else:
        conn.rollback()
        print(
            f"\ndry run — {len(lines)} title(s) would change, nothing written; re-run with --apply"
        )


def cmd_repair_companies(args):
    from app.repair import repair_companies

    conn = open_db()
    lines = repair_companies(conn)
    if not lines:
        print("no jobs with a blank company — nothing to repair")
        return
    unresolved = [l for l in lines if l.company is None]
    for l in lines:
        if l.company is not None:
            print(l.line())
    if unresolved:
        print(f"\n{len(unresolved)} unresolved (left as they are; fix by hand):")
        for l in unresolved:
            print(f"  {l.line()}")
    if args.apply:
        conn.commit()
        merges = sum(1 for l in lines if l.merged_into is not None or l.absorbed is not None)
        print(f"\napplied: {len(lines) - len(unresolved)} repaired, {merges} duplicate(s) merged")
    else:
        conn.rollback()
        print("\ndry run — nothing written; re-run with --apply")


def cmd_reread_cost(args):
    """The figure that goes in a PR body when the diff touches the extractor or skill list.

    Reads the database only; it never calls the model, so asking the question is free.

    Opened read-only and never migrated (HIR-265). Every other command opens the database
    with `open_db`, which applies this checkout's pending migrations; this one is run from
    ticket branches against the live database, where that recorded a branch's unmerged
    migration as applied."""
    import sqlite3

    from app.reread_cost import report_lines, reread_cost
    from app.taxonomy import Taxonomy

    if not DB_PATH.exists():
        sys.exit(
            f"reread-cost: no database at {DB_PATH}. Nothing was created; point "
            "HIRING_RADAR_DB at the database to estimate for."
        )
    conn = db.connect_readonly(DB_PATH)
    try:
        # This checkout's own skill list: on a branch that only adds skills, the figure
        # counts only the jobs that would really be re-read (HIR-224).
        cost = reread_cost(conn, tax=Taxonomy.load())
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e) and "no such column" not in str(e):
            raise
        sys.exit(
            f"reread-cost: the database at {DB_PATH} is older than this code and lacks "
            f"something the estimate reads ({e}). Nothing was changed: reread-cost never "
            "updates a database. Bring it up to date with `python -m app migrate` from "
            "main, then ask again."
        )
    finally:
        conn.close()
    for line in report_lines(cost):
        print(line)


def cmd_caretaker_apply_fixes(args):
    """Make the fixes a caretaker ticket carries, in config/feeds.json (HIR-261). Run in
    the pull request that carries the ticket out, never on the server. All or nothing."""
    from app import caretaker

    if not args.file:
        sys.exit(
            "caretaker apply-fixes: name the file holding the ticket's text, or - for standard input"
        )
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
    try:
        fixes = caretaker.fixes_from_text(text)
        doc = caretaker.apply_fixes(json.loads(FEEDS_PATH.read_text()), text)
        caretaker.write_feeds(doc, FEEDS_PATH)
    except caretaker.Refused as e:
        sys.exit(f"caretaker apply-fixes: refused, nothing was written: {e}")
    for f in fixes:
        print(f"{f.action:>16}  {f.subject}: {f.detail}")
    print(
        f"{len(fixes)} fix{'es' if len(fixes) != 1 else ''} written to {FEEDS_PATH.name}; commit that one file"
    )


def cmd_caretaker(args):
    """The morning run (HIR-257), acting since HIR-261. Reads feeds.json and never writes
    it: the day's fixes are filed as a ticket, and `caretaker apply-fixes` makes them in
    the pull request that follows. A failed collection is re-run here, once."""
    if getattr(args, "action", None) == "apply-fixes":
        return cmd_caretaker_apply_fixes(args)
    import subprocess
    from datetime import datetime, timezone

    from app import caretaker_run
    from app.discover import REJECTED_PATH, rejected_boards
    from app.sources import brave

    conn = open_db()
    today = datetime.now(timezone.utc).date().isoformat()
    day = args.day or today
    # The same command, user, virtualenv and settings as the 07:00 collection
    # (deploy/hiring-radar-poll.service), so it needs no extra rights on the server. Only
    # for today: looking back at an earlier day, or a look that posts nothing, re-runs nothing.
    rerun = None
    if day == today and not args.no_post:
        rerun = lambda: subprocess.run(
            [sys.executable, "-m", "app", "poll", "--region", "europe"],  # noqa: E731
            check=False,
        )
    try:
        key = brave.api_key()
        search = lambda q: brave.fetch(q, key)  # noqa: E731
    except brave.MissingKey:
        search = None
    rejected = (
        rejected_boards(json.loads(REJECTED_PATH.read_text())) if REJECTED_PATH.exists() else set()
    )
    found = caretaker_run.morning(
        conn,
        day,
        json.loads(FEEDS_PATH.read_text()),
        rejected,
        search,
        backup_stamp=caretaker_run.BACKUP_STAMP,
        server_health=caretaker_run.read_server_health,
        look=args.no_post,  # no later real run reads what a look logs (HIR-1189)
    )
    for f in found:
        print(f"{f.action:>16}  {f.subject}: {f.detail}")
    if not found:
        print("every source worked")
    print_held(
        conn
    )  # not a finding: these are unread because their place or track says so (HIR-396)
    linear_key = os.environ.get("LINEAR_API_KEY", "").strip()
    post = (
        None
        if (args.no_post or not linear_key)
        else caretaker_run.linear_poster(
            linear_key, os.environ.get("LINEAR_TEAM_ID", caretaker_run.LINEAR_TEAM_ID)
        )
    )
    from functools import partial
    from app import launch_blockers, lead_log_week, merged_work, site_watch_week

    team = os.environ.get("LINEAR_TEAM_ID", caretaker_run.LINEAR_TEAM_ID)
    # The lead agent's week (HIR-274), read with the same key, after the pull requests.
    lead = lambda start, end, waiting: lead_log_week.week_text(  # noqa: E731
        start, end, waiting, linear_key, team, caretaker_run.post_json
    )
    history = (
        None
        if post is None
        else caretaker_run.linear_history(
            linear_key, os.environ.get("LINEAR_HIT_RATE_DOC", caretaker_run.HIT_RATE_DOC_ID)
        )
    )
    caretaker_run.report(
        conn,
        day,
        post,
        changes=partial(merged_work.week_text, lead=lead),
        rerun=rerun,
        history=history,
        site_watch=lambda start, end: site_watch_week.week_text(
            start, end, linear_key, team, caretaker_run.post_json
        ),
        # The Monday post's first section: how many launch blockers are left (HIR-921).
        launch_blockers=lambda: launch_blockers.week_text(
            linear_key, team, caretaker_run.post_json
        ),
        dry_run=args.no_post,  # a look that posts nothing logs nothing as sent (HIR-874)
    )


def cmd_posting_check(args):
    """The daily check of open jobs' posting links (HIR-739, app/posting_check.py)."""
    from app import posting_check

    result = posting_check.run(open_db(), now_iso(), limit=args.limit)
    print("\n".join(posting_check.report_lines(result)))


def cmd_flags(args):
    from app import flags

    conn = open_db()
    if args.fixed:
        print(
            f"closed {flags.mark_fixed(conn, args.fixed, now_iso())} of {len(args.fixed)} flags as fixed"
        )
        return
    print("\n".join(flags.report_lines(flags.open_flags(conn))))


def cmd_prune_telemetry(args):
    """Roll MCP calls older than 30 days up into daily rows, then delete them (HIR-750)."""
    from app import mcp_telemetry

    conn = open_db()
    r = mcp_telemetry.prune(conn, now_iso())
    print(
        f"mcp telemetry: {r.calls} call(s) rolled up into {r.groups} daily row(s) and deleted;"
        f" {r.sessions} old connection(s) deleted"
    )


def cmd_site_speed_sync(args):
    """Fetch daily per-page speed and uptime from Sentry EU into SQLite (HIR-789)."""
    from datetime import datetime, timezone

    from app import site_speed

    token = site_speed.env_token()
    if not token:
        print("site-speed-sync: SENTRY_AUTH_TOKEN is not set; skipping sync")
        return
    base_url = os.environ.get("SENTRY_BASE_URL", site_speed.SENTRY_BASE_URL).strip() or (
        site_speed.SENTRY_BASE_URL
    )
    org = os.environ.get("SENTRY_ORG", site_speed.SENTRY_ORG).strip() or site_speed.SENTRY_ORG
    conn = open_db()
    fetch_speed = lambda d: site_speed.fetch_speed_day(d, token, base_url=base_url, org=org)  # noqa: E731
    fetch_uptime = lambda d: site_speed.fetch_uptime_day(d, token, base_url=base_url, org=org)  # noqa: E731
    today = datetime.now(timezone.utc).date().isoformat()
    if args.day:
        res = site_speed.sync_day(conn, args.day, fetch_speed, fetch_uptime, force=True)
    elif args.backfill:
        res = site_speed.backfill(
            conn,
            today,
            fetch_speed,
            fetch_uptime,
            max_days=args.days,
            force=args.force,
        )
    else:
        res = site_speed.daily_sync(
            conn,
            today,
            fetch_speed,
            fetch_uptime,
            max_backfill_days=args.days,
        )
    print(res.line())
    for err in res.errors:
        print(f"  error: {err}")


def cmd_migrate(args):
    open_db()
    print("ok")


def cmd_serve(args):
    import secrets
    import uvicorn

    from app import access_log

    open_db().close()  # apply migrations before the first request
    # Share one ephemeral keyed-hash secret across uvicorn workers when none is configured
    # in /etc/hiring-radar.env (HIR-1169).
    if not os.environ.get("HIRING_RADAR_HASH_SECRET", "").strip():
        os.environ["HIRING_RADAR_HASH_SECRET"] = secrets.token_hex(32)
    # Several processes (HIR-801): one slow request no longer holds up every other visitor.
    # Each keeps its own answers in memory. --reload is for a developer and needs one.
    workers = 1 if args.reload else max(1, args.workers)
    print(f"hiring-radar on http://{args.host}:{args.port}  (db: {DB_PATH}, {workers} process(es))")
    uvicorn.run(
        "app.api:factory",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
        workers=workers,
        log_config=access_log.log_config(uvicorn.config.LOGGING_CONFIG),
    )


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m app",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("poll")
    p.add_argument("--no-extract", action="store_true")
    p.add_argument(
        "--only",
        action="append",
        default=[],
        metavar="LABEL",
        help="poll just this feed, by its log label (e.g. ashby:jupus); repeatable",
    )
    p.add_argument(
        "--region",
        choices=geo.REGIONS,
        default=None,
        help="poll only this region's feeds (the VM's two daily runs); default all feeds",
    )
    p.add_argument(
        "--launch",
        metavar="CITY",
        default=None,
        help="a city launch's first collection: read only the new jobs placed in CITY, "
        "priced first and stopped above the launch cap; older jobs are left unread",
    )
    p.add_argument(
        "--first-reads-only",
        action="store_true",
        help="read never-read jobs only; defer stale re-reads to batched re-read (HIR-1289)",
    )
    p.set_defaults(fn=cmd_poll)
    sub.add_parser(
        "catch-up", help="read any job a poll stored but did not read; fail if one stays unread"
    ).set_defaults(fn=cmd_catch_up)
    sub.add_parser(
        "test-alarm", help="crash on purpose, to prove a server error reaches Sentry and Linear"
    ).set_defaults(fn=cmd_test_alarm)
    p = sub.add_parser("extract")
    p.add_argument("--limit", type=int)
    p.add_argument(
        "--stale-only",
        action="store_true",
        help="exit cleanly without calling the model when no stale re-reads are waiting (HIR-1289)",
    )
    p.add_argument(
        "--cap",
        type=float,
        default=None,
        metavar="EUR",
        help="refuse to run if estimated reread-cost exceeds this EUR cap (HIR-1289)",
    )
    p.set_defaults(fn=cmd_extract)
    p = sub.add_parser(
        "read-facts", help="read the summary and facts of open jobs that have none yet"
    )
    p.add_argument("--limit", type=int, default=None, help="read at most this many jobs")
    p.add_argument("--direct", action="store_true", help="one call per job instead of one batch")
    p.add_argument(
        "--dry-run", action="store_true", help="print the job count and the cost, read nothing"
    )
    p.set_defaults(fn=cmd_read_facts)
    p = sub.add_parser(
        "read-pending", help="read every waiting job of a place or career track in one batch"
    )
    p.add_argument("--city", default=None, help='a collected place, e.g. "New York"')
    p.add_argument("--family", default=None, help="a career track, e.g. ai-engineer")
    p.add_argument(
        "--cap",
        type=float,
        default=None,
        metavar="EUR",
        help="the most this read may cost; above it nothing is read. Required unless --dry-run",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="print the job count and the cost, read nothing"
    )
    p.set_defaults(fn=cmd_read_pending)
    p = sub.add_parser(
        "sample", help="draw unread postings to build a skill list from; no model call"
    )
    p.add_argument("--family", default=None, help="a career track")
    p.add_argument("--city", default=None, help="a collected place")
    p.add_argument("--n", type=int, default=50, help="how many postings (default 50)")
    p.add_argument("--seed", type=int, default=0, help="same seed, same sample (default 0)")
    p.add_argument(
        "--out", default=None, metavar="FILE", help="write the JSON here instead of printing it"
    )
    p.set_defaults(fn=cmd_sample)
    p = sub.add_parser("add-text")
    p.add_argument("--company", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--location", default=None)
    p.add_argument("--url", default=None)
    p.add_argument(
        "--found-via",
        default="linkedin",
        choices=["linkedin", "indeed", "company_site", "referral", "other"],
    )
    p.add_argument("--no-extract", action="store_true")
    p.set_defaults(fn=cmd_add_text)
    p = sub.add_parser("add-screenshot")
    p.add_argument("path")
    p.add_argument("--company", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--location", default=None)
    p.add_argument("--url", default=None)
    p.add_argument(
        "--found-via",
        default="linkedin",
        choices=["linkedin", "indeed", "company_site", "referral", "other"],
    )
    p.add_argument("--no-extract", action="store_true")
    p.set_defaults(fn=cmd_add_screenshot)
    p = sub.add_parser("check")
    p.add_argument("url", nargs="*")
    p.add_argument("--file", default=None, help="more URLs, one per line; - reads stdin")
    p.add_argument("--company", default=None)
    p.add_argument("--title", default=None)
    p.add_argument("--location", default=None)
    p.add_argument(
        "--city",
        default="Berlin",
        choices=geo.ACTIVE_CITIES,
        help="the city these links were collected for: recorded for a link whose page "
        "gives no location (default: Berlin). Unlike --location it describes the "
        "whole batch and never changes the verdict",
    )
    p.add_argument(
        "--add", action="store_true", help="ingest the posting if not already stored (and extract)"
    )
    p.add_argument(
        "--found-via",
        default="company_site",
        choices=["linkedin", "indeed", "company_site", "referral", "other"],
    )
    p.add_argument(
        "--source",
        default="manual",
        choices=["manual", "inbox"],
        help="who checked these links: manual (by hand, the default) or inbox (an agent "
        "reading job-alert emails); the weekly hit rate is split by it",
    )
    p.add_argument("--no-extract", action="store_true")
    p.set_defaults(fn=cmd_check)
    sub.add_parser(
        "receive-checks", help="store check records sent from another machine (stdin, JSON)"
    ).set_defaults(fn=cmd_receive_checks)
    p = sub.add_parser("record-inbox", help="save the inbox scan's jobs as checks (JSON list)")
    p.add_argument("--file", required=True, help="the scan's records, a JSON list; - reads stdin")
    p.set_defaults(fn=cmd_record_inbox)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    sub.add_parser(
        "batches", help="bulk readings submitted but not yet collected (HIR-577)"
    ).set_defaults(fn=cmd_batches)
    p = sub.add_parser(
        "miss-reasons", help="why checked jobs were missed: count per reason, city, careers system"
    )
    p.add_argument(
        "--since",
        default=None,
        metavar="YYYY-MM-DD",
        help="first day counted (default: the first check)",
    )
    p.add_argument(
        "--until", default=None, metavar="YYYY-MM-DD", help="last day counted (default: today)"
    )
    p.set_defaults(fn=cmd_miss_reasons)
    p = sub.add_parser(
        "discover-boards", help="find company job boards we don't poll yet (Brave search)"
    )
    p.add_argument("--add", action="append", default=[], metavar="SOURCE:TOKEN")
    p.add_argument("--reject", action="append", default=[], metavar="SOURCE:TOKEN")
    p.add_argument("--reason", default=None)
    p.add_argument(
        "--launch",
        metavar="CITY",
        default=None,
        help="judge boards for this one city and add what the written policy allows "
        "(5+ roles there, employers only), then report; stops on a spending cap",
    )
    p.add_argument(
        "--dry-run", action="store_true", help="with --launch: decide and report, write nothing"
    )
    p.set_defaults(fn=cmd_discover_boards)
    p = sub.add_parser(
        "backfill-places",
        help="credit stored jobs, open and closed, with every tracked city their location names",
    )
    p.add_argument("--city", default=None, help="only this tracked city (default: all of them)")
    p.add_argument("--dry-run", action="store_true", help="count and show, write nothing")
    p.set_defaults(fn=cmd_backfill_places)
    p = sub.add_parser(
        "posting-check",
        help="open the posting link of each open job no board listed today; close the job when it is dead",
    )
    p.add_argument("--limit", type=int, default=None, help="check at most this many jobs")
    p.set_defaults(fn=cmd_posting_check)
    sub.add_parser(
        "markup-postings",
        help="count stored postings whose text is web-page markup, by source; reads only",
    ).set_defaults(fn=cmd_markup_postings)
    p = sub.add_parser(
        "merge-duplicates", help="fold open jobs that copy an older open job into it"
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="write the merges; without it, a dry run that changes nothing",
    )
    p.set_defaults(fn=cmd_merge_duplicates)
    p = sub.add_parser(
        "repair-titles",
        help="tidy stored titles the way new ones are tidied (dry run unless --apply)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="write the titles; without it, a dry run that changes nothing",
    )
    p.set_defaults(fn=cmd_repair_titles)

    p = sub.add_parser(
        "repair-companies", help="fill blank companies off each job's stored link, merge duplicates"
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="write the repairs; without it, a dry run that changes nothing",
    )
    p.set_defaults(fn=cmd_repair_companies)
    sub.add_parser(
        "prune-telemetry",
        help="roll MCP calls older than 30 days up into daily rows and delete them (HIR-750)",
    ).set_defaults(fn=cmd_prune_telemetry)
    p = sub.add_parser(
        "site-speed-sync",
        help="sync daily per-page latency and uptime from Sentry EU into SQLite (HIR-789)",
    )
    p.add_argument("--day", default=None, metavar="YYYY-MM-DD", help="sync one UTC day")
    p.add_argument(
        "--backfill",
        action="store_true",
        help="scan backwards for every day Sentry still holds",
    )
    p.add_argument(
        "--days",
        type=int,
        default=30,
        help="max days to scan during backfill (default 30)",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help="with --backfill: re-fetch days that already have Sentry rows",
    )
    p.set_defaults(fn=cmd_site_speed_sync)
    sub.add_parser(
        "reread-cost",
        help="what merging an extractor or skill-list change would spend on re-reading",
    ).set_defaults(fn=cmd_reread_cost)
    p = sub.add_parser(
        "caretaker",
        help="morning check of every job source; files its fixes as a ticket, "
        "re-runs a failed collection once (HIR-257, HIR-261). "
        "`caretaker apply-fixes FILE` makes a filed ticket's fixes in feeds.json",
    )
    p.add_argument(
        "action",
        nargs="?",
        choices=["apply-fixes"],
        default=None,
        help="apply-fixes: make the fixes in a caretaker ticket's text; without it, the morning check",
    )
    p.add_argument(
        "file",
        nargs="?",
        default=None,
        help="for apply-fixes: the file holding the ticket's text, or -",
    )
    p.add_argument(
        "--day", default=None, help="judge this day's poll (YYYY-MM-DD, UTC); default today"
    )
    p.add_argument(
        "--no-post",
        action="store_true",
        help="print the summaries, post nothing to Linear and re-run nothing",
    )
    p.set_defaults(fn=cmd_caretaker)
    p = sub.add_parser(
        "flags", help='why each job flagged "doesn\'t belong here" showed, grouped by cause'
    )
    p.add_argument(
        "--fixed",
        nargs="+",
        type=int,
        metavar="ID",
        default=[],
        help="close these flags: their cause is fixed (removes the mark from the job)",
    )
    p.set_defaults(fn=cmd_flags)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sub.add_parser(
        "import-labels",
        help="load each labeller's own answer from evals/labeling/<run>/raw into the database",
    ).set_defaults(fn=cmd_import_labels)
    p = sub.add_parser(
        "indexnow",
        help="submit canonical open public job and live market URLs to IndexNow (HIR-1358)",
    )
    p.add_argument("--dry-run", action="store_true", help="print URL count without submitting")
    p.add_argument("--limit", type=int, default=None, help="maximum number of URLs to submit")
    p.set_defaults(fn=cmd_indexnow)
    p = sub.add_parser("serve", help="run the dashboard API (and web/dist if built)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    p.add_argument("--reload", action="store_true")
    p.add_argument(
        "--workers",
        type=int,
        default=int(os.environ.get("HIRING_RADAR_WORKERS", 1)),
        help="server processes (default 1; the live server runs 2, deploy/hiring-radar.service)",
    )
    p.set_defaults(fn=cmd_serve)
    args = ap.parse_args(argv)
    # A command that crashes on the server (a poll, the catch-up) reports itself to Sentry,
    # which files the ticket. On 8 Dec a crashed poll was noticed only on the dashboard.
    from app import error_reports

    reporting = error_reports.start()
    error_reports.install_hooks()  # errors outside a request reach Sentry too (HIR-750)
    if args.cmd in ("poll", "catch-up", "test-alarm"):
        print(f"error reports: {'on' if reporting else 'off (no SENTRY_DSN)'}")
    args.fn(args)


if __name__ == "__main__":
    main()
