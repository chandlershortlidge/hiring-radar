---
name: inbox-scan
description: Read Chandler's LinkedIn and Indeed job-alert emails, check every relevant job against the board, have a second agent check the result, save each job as a hit or a miss, follow up the misses through /check-url, and archive the emails. Runs daily on Chandler's Mac from a scheduled task; use by hand when the person invokes /inbox-scan.
---

# /inbox-scan

The point (HIR-509): every job in an alert email is saved as a check, hit or miss, without
anyone pasting links, so the weekly hit rate shows how much of the market the poll misses.
The saving is done by `python -m app record-inbox`; this skill only decides what to give it.

It runs on Chandler's Mac, in the main checkout, because that's where the database copy,
the route to the server and the open web are. A morning the Mac is off is simply caught up
on the next run: the inbox itself is the to-do list, since an email is archived only once
all its jobs are saved.

**Never stop mid-run to ask.** Do the whole run, and put anything that needs Chandler in
the run's log comment (step 8).

## 0. Start

- Say which agent you are (HIR-483): `export HR_AGENT=inbox-scan/$(date +%F)` before any
  git command, so any commit the run makes carries that name.
- Main checkout, on `main`, pulled. No uncommitted changes: if there are any, stop and log
  why. A scheduled run that edits someone's work in progress is worse than a skipped day.
- The Gmail, Hiring Radar and Linear connectors must answer. If one doesn't, log which one
  and stop: a half run would save jobs from emails it then can't archive.

## 1. Find the emails

```
in:inbox (from:jobalerts-noreply@linkedin.com OR from:donotreply@jobalert.indeed.com)
```

with `search_threads`, `THREAD_VIEW_IDS_ONLY`, paging until no token is left. Everything in
the inbox from those two senders is unprocessed. Nothing found → log "no alert emails" and
stop.

## 2. Read every job card (reading agents)

**Never judge an email by its subject line.** A LinkedIn alert lists 2–6 jobs and an Indeed
digest 17–28. One thread can also hold several alert emails. Each email is about 25k tokens
of tracking links, so the reading is split across agents: **at most 12 threads per reading
agent**, all started in parallel, each with its own list of thread IDs and nothing else from
this session.

Each reading agent gets this task, unchanged apart from its thread list:

> Read-only. Open each Gmail thread with `get_thread` (PLAIN_TEXT) and read every job card in
> every message. For each job, take: company, title, city, and the job ID. That's the
> LinkedIn `/jobs/view/<id>/` number, or the Indeed `jk=` value; a sponsored Indeed card
> without a `jk` has no ID, so leave it out and count it. Keep a job **in scope** only if:
> - it's in a place the board covers (Berlin, Hamburg, Frankfurt, Munich, Remote (EU), San
>   Francisco, New York, Austin, Boston, London, Amsterdam, Seattle, Los Angeles, Chicago,
>   San Jose);
> - it's in one of these families: AI engineer, ML engineer, data scientist, ML platform,
>   research or applied scientist, forward-deployed engineer.
>
> Out of scope: internships, working-student roles, Azubi, dual study, theses, plain
> software engineering, data analyst or BI roles, sales "AI GTM Engineer" roles, design or
> other non-engineering roles, and other cities.
>
> For each in-scope job, look it up on the board with `search_jobs`, `window="all"`. Try the
> company, the title words, and the company name alone, and remember stored names can
> differ (STARK is "Skdse", Vinted "Vinteden", Voy "Voyfai"). It's a **hit** only for the
> same role in the same city: give the board's job id. Anything else is a **miss**, with the
> closest board job in a note.
>
> Return one table, one row per job ID, with columns: source (linkedin/indeed), job ID,
> company, title, city, in scope, hit/miss, board job id, note. Then one line: threads read,
> cards read, sponsored cards without an ID.

Merge the tables, removing duplicates by job ID. The same job often comes in several emails.

## 3. Second check (a fresh agent, before anything is saved)

Start **one** new agent that has seen none of the above. Give it the merged table, the full
thread list and the scope rules from step 2, and nothing else. Its task:

- re-check **every** hit and miss on the board, the same way;
- open a random sample of the threads, a fifth of them and at least 2, and list any
  in-scope job the table left out;
- return only its corrections, one line each, with the evidence (board job id or thread ID).

Apply the corrections and count them. This is the second check Chandler asked for (30 Nov).
It re-reads only a sample of the emails because reading is what costs. Don't argue with it:
a correction you think is wrong stays applied and goes in the log as "disputed".

## 4. Follow up the misses

For each miss, look for the company's own posting of that job: its careers page, or its
Greenhouse/Lever/Ashby/Personio/JOIN page. Use web search and the company's site. LinkedIn
and Indeed links can't be checked, so they don't count.

- **Found a company link:** put it in a file and run the **`/check-url` skill** on the whole
  batch, with `--source inbox --found-via linkedin` (or `indeed`), and follow that skill
  exactly: add missing boards, poll only those, re-check, and commit and open a pull request
  under its standing ticket. That check is the job's record, so **don't also save that job
  in step 5**. Otherwise it would count twice.
- **No company link found:** the job is saved in step 5 with `"no_company_link": true`.

## 5. Save every other job

Write one JSON list, one record per job left: every hit, and every miss that didn't go
through `/check-url`.

```json
{"source": "linkedin", "source_id": "4495066959", "company": "Google",
 "title": "AI Innovation Engineer, Google Cloud", "city": "Berlin",
 "result": "hit", "board_job_id": 2242}
{"source": "indeed", "source_id": "3c074024e903efb9", "company": "Clera",
 "title": "Robot Learning Engineer", "city": "Munich",
 "result": "miss", "no_company_link": true}
```

A miss with a known reason can carry `"reason"` (one of the check log's reasons, e.g.
`not_in_sources`) and `"detail"` instead of `no_company_link`.

```bash
uv run python -m app record-inbox --file <records.json>
```

It refuses the whole file if one record is malformed and saves nothing; fix the record and
run it again. A job already in the check log is skipped, so running it twice is safe. It
ends by sending the checks to the server, as `/check-url` does.

## 6. Archive the emails

Only now, and only threads whose every in-scope job is saved (step 5) or checked
(step 4): take each out of the inbox by removing its `INBOX` label. Archiving deletes
nothing. A thread with a job that failed to save stays in the inbox for the next run.

## 7. What not to do

- Don't fix the gaps the run finds (a company's board, a whole careers system). Each one
  gets a ticket of its own if it isn't there already.
- Don't touch any email that isn't from the two alert senders, and don't mark anything
  read, starred or deleted.
- Don't save a job the second check removed.

## 8. Log the run

One comment on the standing ticket **HIR-515** ("Inbox scan log"):

- emails read, job cards read, in scope, hits, misses;
- second-check corrections (and any disputed);
- misses sent through `/check-url` (with its pull request) and misses saved with no company
  link;
- jobs saved, and emails archived or left in the inbox, with why.

Anything Chandler must act on goes on its own line, starting with **Needs you:**. The
weekly hit-rate issue already shows him the spot check, so don't repeat it here.
