## 2026-12-28 — Data Engineer is a seventh live career track across every city on the existing skill list (HIR-399)

Chandler, 20 Nov 2026 ("let's add data engineer now"), re-confirmed 25 Nov 2026: Data Engineer
goes live directly in every city on the existing skill list (SQL, Spark, Airflow, dbt,
warehouses, cloud) rather than incubating first. Gaps surface in the proposed-skill queue and
are reviewed as one batch a week after launch.

**Title pattern (`app/scope.py` `DATA_ENGINEER_PATTERN` and `app/ingest.py`).** Matched
case-insensitively on the job title:

- **In:** `data engineer` (including German `(m/w/d)` / gender-tag variants),
  `analytics engineer`, `ETL` / `ETL/ELT` engineer or developer / `ETL pipeline engineer`,
  `data pipeline engineer`, `data platform engineer`, and German `Dateningenieur`
  (`Dateningenieurin`, `Dateningenieure`, `Daten-Ingenieur`).
- **Out:** `data analyst`, `data scientist` (stays `data-scientist`), `BI analyst`, and
  sales titles (`sales_title`, HIR-246).

**Boundary with ML Platform and precedence against existing tracks.**

- **ML Platform vs Data Engineer:** pipelines and platforms for models (`MLOps`,
  `ML Platform`, `ML Infra`, `Machine Learning Platform/Infra`) stay `ml-platform`;
  pipelines and platforms for data (`Data Platform Engineer`, `Data Pipeline Engineer`,
  `ETL Engineer`, `Data Engineer`, `Analytics Engineer`) go to `data-engineer`.
- **Forward Deployed Engineer:** `forward-deployed-engineer` comes before `data-engineer`
  in `scope.TRACKS` and `_FDE_ROLE` runs before the `data-engineer` AI-word branch, so
  "Forward Deployed Data Engineer" stays `forward-deployed-engineer`.
- **Explicit AI/ML roles:** titles naming an explicit AI/ML role (`_AI_ROLE_NAMED`, e.g.
  "Senior Data Engineer* / Machine Learning Engineer*", "Machine Learning Scientist / Data
  Engineer", "Senior AI Engineer – Data & ETL Pipelines") keep their AI/ML track.
- **Data Engineer titles with AI words:** previously ejected into `non-ai-other` by
  `_NOT_AI_ROLE` (HIR-536, HIR-1298); `data engineer` and `analytics engineer` are removed
  from `_NOT_AI_ROLE` so titles like "Senior Data Engineer- Data & AI Platform (f/m/d)",
  "Data Engineer (m/w/d) Data Platforms & AI", and "AI-First Analytics Engineer" now land
  in `data-engineer`.
- **Software Engineer:** `data-engineer` sits ahead of `software-engineer` in `scope.TRACKS`
  so "Data Platform Engineer" and "Data Engineer BI / Softwareentwickler BI" go to
  `data-engineer` rather than `software-engineer`.
- **Non-AI trainer gigs and employer checks:** `gig_platform_posting`, `_PROGRAM_MANAGER`,
  `_NOT_AI_EVEN_IF_NAMED`, and remaining `_NOT_AI_ROLE` rules still run before `data-engineer`
  on AI-worded titles.

**The model does not decide the track.** Like HIR-408 (Forward Deployed Engineer), `app/extract.py`
has no `job_family` field: career track is decided purely from the job title (`app/ingest.py`).
Therefore `extractor_version` does not change, no existing open jobs are re-read, and the
eval gate is unaffected.

**Live DB audit counts (`audit_cities_de_52317174651.txt`, 2026-12-28).**

- `68` stored live jobs (`39` open, `29` closed) match the Data Engineer candidate pattern:
  - `non-ai-other`: `47` total (`26` open, `21` closed)
  - `software-engineer`: `9` total (`7` open, `2` closed)
  - `ml-engineer`: `5` total (`2` open, `3` closed)
  - `forward-deployed-engineer`: `3` total (`1` open, `2` closed)
  - `ml-platform`: `2` total (`2` open, `0` closed)
  - `ai-engineer`: `1` total (`1` open, `0` closed)
  - `data-scientist`: `1` total (`0` open, `1` closed)
- `dropped_posting`: `0` (schema has no title column; ingest title-filter drops are not
  persisted); `url_check(title_filter)`: `7` total, `0` DE matches.
- Migration `068_data_engineer.sql` widens `job.family`'s `CHECK` constraint (preserving
  `job_family` and `job_filter` from migration `067`). Existing stored jobs move via
  `scripts/refamily_jobs.py --apply` through `.github/workflows/repair.yml` post-deploy
  (no rows deleted; FDE, explicit ML/AI, and Data Scientist roles stay in their tracks).

**Collection & JSearch budget math (`config/feeds.json`).**

- No new company boards added; existing boards and country-wide feeds already carry these
  roles once `in_scope_title` accepts `DATA_ENGINEER_PATTERN`.
- Existing enabled JSearch feeds: `57` (`1 page/day` each → `1,767` requests per 31-day
  month, `1,710` per 30-day month).
- Added: `30` JSearch feeds (`2` per live place across all `15` live places:
  `"data engineer in <city>"` and `"analytics engineer in <city>"`, plus
  `"remote data engineer"` and `"remote analytics engineer"` for `Remote (EU)`).
- New monthly total: `87 × 31 = 2,697` requests/month (`2,610` per 30-day month), well
  below the `4,000`/month ceiling (`MONTHLY_CAP = 5,000` with 20% headroom; `1,303`
  requests/month below the 20% threshold, leaving `2,303` below the hard cap for
  `app/full_text.py` lookups).

**Post-merge steps & follow-up tickets to file upon merge.**

1. Run `scripts/refamily_jobs.py --apply` via `.github/workflows/repair.yml` to move stored
   Data Engineer jobs from `non-ai-other`, `software-engineer`, and `ml-platform` into
   `data-engineer`.
2. Run the launch check (labeller panel on 15 Data Engineer postings in Berlin & New York
   compared against the AI Engineer baseline); if clearly worse, flip `data-engineer` to
   `INCUBATING` in `app/scope.py`.
3. File follow-up ticket 1: review the proposed-skill queue for `data-engineer` as one
   batch, due 7 days after merge.
4. File follow-up ticket 2: 20 dev Goldens for `data-engineer` (Chandler's lane).

**To undo:** set `"data-engineer"` to `INCUBATING` in `app/scope.py` to hide it immediately;
to remove completely, revert `app/scope.py`, `app/ingest.py`, `web/src/format.js`,
`app/flags.py`, `app/mcp_server.py`, `scripts/real_diff.py`, and `config/feeds.json`, run
`scripts/refamily_jobs.py --apply`, and narrow `job.family`'s `CHECK` in a new migration.
