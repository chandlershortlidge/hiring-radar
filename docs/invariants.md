# The rules the stored data relies on (HIR-495)

Much of the dashboard depends on rules nobody wrote down: every job has a company, no
posting is stored twice, every job has one career track. When one breaks nothing
complains, and a chart quietly shows a wrong number. This is the list: each rule, where it
came from, how many stored rows break it, and how it should be guarded from now on.

The check behind the counts is `app/invariants.py`. It opens a **copy** of the database
read-only and refuses the server's live file:

```bash
gcloud storage ls "gs://hiring-radar-512318-backups/db/hiring-radar-$(date -u +%Y-%m-%d)*"
gcloud storage cp gs://hiring-radar-512318-backups/db/<newest>.db.gz /tmp/ && gunzip /tmp/<newest>.db.gz
uv run python -m app.invariants /tmp/<newest>.db          # the counts table (--json for JSON)
```

tests/test_invariants.py proves each check fires on the one row a test breaks it with, and
stays silent on data the app wrote the normal way.

## Status of the counts

**Counted on 2026-12-27** against a read-only copy of the live database (**6,046** total
jobs) via `scripts/audit_invariants_hir496.py` (`repair.yml` run `52171929772`, `HIR-496`).
28 of 38 rules had **0** violations. The 10 non-zero rules are linked to new bug tickets
(`HIR-1325`–`HIR-1330`), existing open tickets (`HIR-10`, `HIR-445`), or expected historical
causes (rules 6 and 27).

## Guard groups

* **database constraint**: the database refuses bad data. Proposed below, not applied.
* **property test**: a rule in code that always gives the same answer for the same input.
  Handed to HIR-494.
* **every-state check**: a small state machine; every state and transition is tested
  (tests/test_state_machines.py, below).
* **monitor**: a rule that depends on outside data or on a rule that can change; kept by
  running `app/invariants.py` on a copy, e.g. weekly beside the city collection check.

## The rules

| # | key | rule, and what a visitor sees when it breaks | came from | broken (live) | guard |
| --- | --- | --- | --- | --- | --- |
| 1 | `company` | **Every job names the company that posts it.** A job with no company can never be recognised as a duplicate, so every repost becomes a second row and its skills count twice. | HIR-198, HIR-207; app/ingest.py docstring | 3 jobs (`95, 705, 706`; `HIR-1326`) | database constraint |
| 2 | `title` | **Every job has a title.** No title means no career track and no title filter: the job lands in AI Engineer by default. | app/ingest.py title screen; schema allows NULL | 0 jobs | database constraint |
| 3 | `family` | **Every job belongs to exactly one career track.** A job with no track is missing from every track's count and from the track filter. | HIR-186; app/queries.py Filters ('every job has one') | 0 jobs | database constraint |
| 4 | `family-today` | **A job's stored track is the one today's title rule gives it.** After a track rule changes, old jobs sit in the old track: the per-track counts mix two rules (HIR-452). | HIR-186, HIR-452, HIR-408; migrations 017/027/028 | 1 job (`5905`; `HIR-1325`) | property test (HIR-494) |
| 5 | `in-scope` | **Every stored job passes today's title screen (an AI/ML role, a track's pattern, never a sales role).** Out-of-scope roles inflate the totals every share is divided by. | app/ingest.py in_scope_title; HIR-246 | 15 jobs (`5, 6, 10, 13, 37`; `HIR-10`) | monitor |
| 6 | `no-duplicates` | **No posting is stored twice: no two jobs share a company and an identical title.** The same role counts twice in every chart and shows twice in the job list. Not under a name that posts for many employers (a recruiter's board, a reposter, "via <recruiter>", "Confidential"): there one title can be several different jobs, kept apart on purpose (Clera's San Francisco and Berlin "Founding AI Engineer"). | HIR-108 (dedup's exact-title rule); app/dedup.py; HIR-817, HIR-977 | 30 extra copies (`79, 238, 245, 248, 249`; expected pre-HIR-108) | database constraint |
| 7 | `sighting` | **Every job was seen somewhere: it has at least one source row.** A job with no source has no link and no open/closed status the rule can compute. | app/queries.py open rule; app/ingest.py | 0 jobs | monitor |
| 8 | `city-is-a-place` | **A job's first city is one of its places.** The list shows a city the city filter and city counts do not count it under. | migration 022 (enforced by trigger) | 0 jobs | database constraint |
| 9 | `known-place` | **Every place a job is counted under is a place we collect.** A job under an unknown place is in no city's count and no city filter finds it. | app/scope.py PLACE_STATE; migration 022 | 0 jobs | database constraint |
| 10 | `remote-or-office` | **A job is either EU-remote or tied to named cities, not both.** The same job counts under Remote (EU) and under a city, so the remote share is overstated. | app/geo.py places_of ('a city match wins'); HIR-495 ticket | 37 jobs (`24, 128, 295, 297, 323`; `HIR-1327`) | monitor |
| 11 | `remote-is-eu` | **A job counted as EU-remote is one today's remote rule still calls EU-remote.** US-only remote jobs show to a Berlin job-seeker as jobs they could take. A job that says it is remote from anywhere in the world is also read without its stored location, so a search's town left there does not count against it; any other job is read with its location. | HIR-98, HIR-110, HIR-455, HIR-906, HIR-977; app/geo.py | 2 jobs (`1073, 1122`; `HIR-1328`) | monitor |
| 12 | `timestamp-shape` | **Every stored first-seen / last-seen / created time has the one format (2026-11-07T15:42:00Z).** A time in another format sorts wrong as text, so open/closed is wrong for that job with no error. | HIR-209; app/ingest.py check_timestamp | 0 jobs | database constraint |
| 13 | `seen-order` | **A job and each of its sightings were first seen no later than last seen.** A backwards window can make a closed job count as open, or the reverse. | app/ingest.py docstring (first_seen never later, last_seen never earlier) | 0 jobs | database constraint |
| 14 | `seen-covers-sightings` | **A job's seen window covers every one of its sightings.** A job's own dates disagree with its sources': the 30/90-day windows and the open rule read different dates. | app/ingest.py min()/max() of the seen window | 0 jobs | monitor |
| 15 | `feed-id` | **Every sighting from a feed carries the feed's own id for the posting.** Without the id, the 'already stored' check cannot fire and the same posting is stored again each day. | migration 001 UNIQUE (source, source_job_id); NULLs escape it | 0 sightings | database constraint |
| 16 | `repost-count` | **A job's repost count is never more than its extra sightings.** An inflated repost count misreports how often a company re-advertises. | DECISIONS 2026-10-19 Reposts; HIR-6 | 0 jobs | database constraint |
| 17 | `no-fake-sites` | **No stored job links to a site known to publish fake postings.** Hidden from the public already; a stored one still sits in the labelling and eval pools. | HIR-441; app/ingest.py BLOCKED_SITES | 1 job (`1060`; `HIR-445`) | monitor |
| 18 | `read-has-skills` | **A full-length posting the model has read has at least one skill.** A read job with no skills shrinks every share on the chart and ranks wrongly on Best fit. | HIR-172, HIR-193, HIR-38; ticket ('every job has skills') | 144 jobs (`239, 249, 352, 353, 356`; `HIR-1330`) | monitor |
| 19 | `one-reading` | **Every skill on a job comes from the job's current reading (or a person's accepted proposal).** Skills from an older reading linger next to the new ones: the job asks for both answers at once. | app/pipeline.py ('a job holds exactly one extraction') | 0 jobs | monitor |
| 20 | `unread-no-skills` | **A job the model has not read has no skills stored.** Skills with no reading behind them cannot be traced or re-measured. | app/pipeline.py; HIR-484, HIR-486 | 0 jobs | monitor |
| 21 | `known-skill` | **Every skill stored on a job is on today's skill list.** A skill missing from the list vanishes from the chart with no error anywhere. | taxonomy/README.md; scripts/record_skill_ids.py | 0 jobs | monitor |
| 22 | `grounded` | **Every skill's quote appears in the text the model was shown.** A quote not in the posting is evidence nobody can find on the job page. A job whose text was replaced and is waiting to be read again is skipped until then. | app/extract.py parse_skills; HIR-160, HIR-1212 | 0 jobs | monitor |
| 23 | `groups-have-partners` | **An 'any one of' group on a job has at least two skills.** A one-skill group makes the match score count an alternative to nothing (HIR-485). | app/extract.py _settle_groups; HIR-251, HIR-485 | 0 jobs | monitor |
| 24 | `whole-answers` | **Seniority, German, degree and production answers are whole: a level has its basis, a stated answer its quote.** A half answer shows a filter result with no quote to back it, or drops out of one filter but not another. | app/extract.py parse_*; migrations 004/006/013 | 0 jobs | database constraint |
| 25 | `version-stamps` | **A job marked up to date for a reader version also names the reading it holds: 'up to date for' set means 'read under' set.** The reverse ('read under' set, 'up to date for' empty) is allowed and means queued for a re-read, with the current skills kept on show until then. A job marked up to date with no reading named is not queued again until the reader changes, and meanwhile nothing says where its skills came from. | HIR-224, HIR-500; migration 019 | 0 jobs | database constraint |
| 26 | `blank-twice-dropped` | **No stored job has been read blank twice in a row.** Such a job should have been dropped: it sits on the dashboard with nothing read. | HIR-172, HIR-199; app/pipeline.py | 0 jobs | every-state check |
| 27 | `reading-logged` | **Every reading the dashboard shows is in the permanent reading log.** A reading with no log row cannot be audited or used to train a cheaper reader later. | HIR-170; app/pipeline.py unlogged_extractions | 4 jobs (`38, 40, 42, 43`; expected pre-HIR-170) | monitor |
| 28 | `dropped-stays-dropped` | **A posting dropped as unreadable is not stored again under the same feed id.** The same unreadable posting is read twice and dropped again every day, at a cost. | HIR-176; migration 024 | 0 jobs | monitor |
| 29 | `proposal-resolved` | **An accepted proposed skill names the skill it became, and only an accepted one does.** An accepted proposal with no skill behind it is a suggestion that went nowhere. | migration 001 (proposed_skill) | 0 proposals | database constraint |
| 30 | `check-consistent` | **A link check that found nothing records no matched job and no feed.** Feed coverage (found / checked) is computed from these rows; a contradiction skews it. | migration 005; app/check.py | 0 link checks | database constraint |
| 31 | `no-dangling-links` | **No row points at a job or an account that no longer exists.** Counts that join on the missing job silently skip the row; a deleted account's data outlives it. | schema foreign keys (enforced only when a connection turns them on); HIR-560 | 0 rows | database constraint |
| 32 | `account-time-shape` | **Every time stored for an account (created, last seen, session, profile, last search, saved or archived job) has the one format.** A time in another format sorts wrong as text: a session can look unexpired, or a saved list misorders. | HIR-560; migration 039 | 0 accounts | database constraint |
| 33 | `session-30-days` | **No session is valid for more than 30 days from sign-in.** A longer session keeps a lost or shared device signed in past what the privacy policy says. | HIR-559; migration 039 | 0 sessions | monitor |
| 34 | `login-link-15-min` | **An emailed sign-in link expires at most 15 minutes after it was sent, and is used, if at all, inside that window.** A long-lived or late-used link lets anyone who later reads the email sign in as its owner. | HIR-559; migration 039 | 0 sign-in links | monitor |
| 35 | `saved-job-live` | **No saved or archived job points at a copy that was folded into another job.** The saved job opens on a page the site no longer shows; the person loses it from their list. | HIR-591, HIR-560 | 0 saved jobs | monitor |
| 36 | `saved-or-archived` | **No person has the same job both saved and archived.** The job shows in their Saved list while their job list hides it as archived, so the two lists contradict each other. | HIR-740, HIR-865 | 0 saved jobs | monitor |
| 37 | `employer-today` | **A job's stored employer is the one today's employer rule gives it.** After an employer rule changes, older jobs keep the recruiter's name or an old spelling beside new ones, and duplicates the tidy names would have revealed stay hidden (HIR-795). | HIR-539, HIR-703, HIR-795; app/employer.py | 21 jobs (`333, 709, 775, 842, 942`; `HIR-1329`) | property test (HIR-494) |
| 38 | `title-today` | **A job's stored title is the one today's title rule gives it.** After a title rule changes, older jobs keep board junk around the title beside clean new ones, and duplicates the tidy titles would have revealed stay hidden (HIR-795). | HIR-540, HIR-795; app/titles.py | 0 jobs | property test (HIR-494) |

The key is the rule's name in `app/invariants.py` and in its output. Some rows are expected
for reasons already on record, and the count should be read with them in mind: rule 27
counts every reading made before the log existed (HIR-170), rule 6 the duplicate pairs
HIR-108 left unmerged until someone merges them, and rules 4, 5, 11, 37 and 38 any job stored under an older
version of a rule that has since changed.

## Rules in code only (handed to HIR-494 as property tests)

These hold of a function for every input, so they are not counted in data:

* Where a posting is: the first place `places_of` gives is `place_of`'s answer, and a
  named city always beats "remote" (`app/geo.py`).
* A title that ties a remote job to a non-EU country is never EU-remote, whatever the
  location says (`geo.is_remote_eu`, HIR-455).
* `ingest.family_of` always returns a track the database accepts (`scope.TRACKS`).
* `ingest.in_scope_title` is false for every title naming a sales role (HIR-246).
* `ingest.check_timestamp` accepts exactly the one format, and every value it accepts
  sorts as text in time order.
* After `extract._settle_groups`, no "any one of" group has a single member and groups are
  numbered 1..n (HIR-251, HIR-485).
* `extract.parse_seniority / parse_german / parse_degree / parse_production` never return a
  half answer (rule 24 at its source).

## Every-state checks

tests/test_state_machines.py writes each machine as a table, (state before, what happens)
→ state after, checks the table covers every pair, and runs every row. All pass.

| machine | states | what happens |
| --- | --- | --- |
| reading a job | never read; never read, blank once; up to date; out of date; out of date, blank once; legacy; dropped | read fine, read blank, call failed; for a dropped one: listed again by its feed, added by hand, the extractor changes |
| a "doesn't belong here" flag | open; open with a note; closed by a second click; closed as fixed | add a note, click again, mark fixed; plus eight writes past the app, each refused by the database |
| a skill the model proposed | pending; accepted; rejected; gone | accept, reject, the job is read again |
| a company board found from the dashboard | waiting; filed | file the ticket, no Linear key, the board reaches the feed list, the same board in other capitals, a half-filed write |

Already covered elsewhere, not repeated: a job open → closed → open again
(tests/test_queries.py, `test_open_clause_and_status_agree_on_every_case`) and a place or
track incubating → live (tests/test_incubating.py).

## Database constraints: proposed, not applied

Changing the live schema or deleting rows is Chandler's call. Counts below were taken on
`2026-12-27` (`repair.yml` run `52171929772`, `6,046` jobs, including retired copies where
applicable). Each constraint needs its cleanup done before it is added: a constraint added
to a table that already holds a breaking row makes the migration fail. SQLite cannot add a
CHECK to an existing column, so each one on `job` means rebuilding that table; best done
once, for all of them together.

| rule | constraint | rows that would violate it (2026-12-27) | cleanup first |
| --- | --- | --- | --- |
| 1 `company` | `company NOT NULL CHECK (trim(company) != '')` | 3 (`95, 705, 706`; `HIR-1326`) | name the company from the posting, or delete the job |
| 2 `title` | `title NOT NULL CHECK (trim(title) != '')` | 0 | delete: a job with no title passed no screen |
| 3 `family` | `family NOT NULL` | 0 | label with `family_of`; nothing is deleted |
| 6 `no-duplicates` | a stored `company_key` column and `UNIQUE (company_key, title_key)`, partial: only for names that do not post for many employers | 30 extra copies (`79, 238, 245, 248, 249`; expected pre-HIR-108) | fold each duplicate into its oldest copy with the existing merge (`app/repair.py merge_jobs`); never a recruiter's same-title jobs, which are different jobs |
| 9 `known-place` | `CHECK (place IN (...the collected places...))` on `job_place`, kept equal to `scope.PLACE_STATE` as `job.family` is kept equal to the tracks | 0 (incl. retired) | move or delete the rows under unknown names |
| 12 `timestamp-shape` | a `GLOB` CHECK on `first_seen`, `last_seen`, `created_at` of `job` and `job_source` | 0 `job`, 0 `job_source` (incl. retired) | rewrite each odd value in the one format (same instant) |
| 13 `seen-order` | `CHECK (first_seen <= last_seen)` on `job` and `job_source` | 0 `job`, 0 `job_source` | set first_seen to the earliest sighting |
| 15 `feed-id` | `CHECK (source IN ('url','paste','screenshot') OR source_job_id IS NOT NULL)` on `job_source` | 0 (NULL or blank) | fill the id from the link, or merge the sighting into its twin |
| 16 `repost-count` | `CHECK (repost_count >= 0)`; the upper bound needs the sightings, so it stays a monitor | 0 | recount from the sightings |
| 24 `whole-answers` | one CHECK per pair: level ⇔ basis, stated ⇒ quote, degree ⇒ requirement and quote, production ⇒ quote | 0 (incl. retired) | clear the half answer, or re-read those jobs (a model call each) |
| 25 `version-stamps` | `CHECK (extracted_version IS NULL OR read_version IS NOT NULL)` (one way only, HIR-500: a re-read is queued by emptying 'up to date for' alone) | 0 | clear 'up to date for', so the job is read again |
| 29 `proposal-resolved` | `CHECK ((status = 'accepted') = (resolved_skill_id IS NOT NULL))` on `proposed_skill` | 0 | set the skill, or put the proposal back to pending |
| 30 `check-consistent` | `CHECK (verdict = 'found' OR (feed_had_it = 0 AND job_id IS NULL))` on `url_check` | 0 | clear the contradiction; the log row stays |
| 31 `no-dangling-links` | already declared; holds only on connections that turn foreign keys on (`app/db.connect` does) | 0 | delete the orphaned rows |

Rule 8 (`city-is-a-place`) is already kept by a database trigger. Rule 26
(`blank-twice-dropped`) could become `CHECK (blank_extractions BETWEEN 0 AND 1)` only once
counting the second blank read and dropping the job happen in one transaction; today they
are two, so a crash between them leaves a 2.
