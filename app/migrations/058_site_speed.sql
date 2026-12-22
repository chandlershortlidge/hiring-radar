-- 058: site speed per page by day, speed markers, and daily uptime (HIR-789).
-- Stores only dates, page addresses, sampled request counts, latency percentiles (ms),
-- markers, and uptime aggregates. Nothing about visitors is stored.

CREATE TABLE IF NOT EXISTS site_speed_day (
    day              TEXT    NOT NULL,  -- YYYY-MM-DD (UTC)
    address          TEXT    NOT NULL,  -- route pattern, e.g. /api/skills, /{path}
    sampled_requests INTEGER NOT NULL,
    p50_ms           REAL    NOT NULL,
    p95_ms           REAL    NOT NULL,
    p99_ms           REAL,              -- stored for history; not shown on /admin
    source           TEXT    NOT NULL DEFAULT 'sentry',  -- 'sentry' or 'seed'
    PRIMARY KEY (day, address)
);

CREATE INDEX IF NOT EXISTS idx_site_speed_day_address ON site_speed_day (address, day);

CREATE TABLE IF NOT EXISTS site_speed_marker (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    day   TEXT NOT NULL,  -- YYYY-MM-DD (UTC)
    label TEXT NOT NULL,
    UNIQUE (day, label)
);

CREATE TABLE IF NOT EXISTS site_uptime_day (
    day          TEXT PRIMARY KEY,          -- YYYY-MM-DD (UTC)
    pass_share   REAL    NOT NULL,          -- 0.0 to 1.0
    outage_count INTEGER NOT NULL DEFAULT 0,
    down_minutes REAL    NOT NULL DEFAULT 0,
    outage_notes TEXT                       -- optional JSON summary of outage timestamps/durations
);

CREATE TABLE IF NOT EXISTS site_speed_sync_state (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    backfill_completed_at TEXT              -- YYYY-MM-DD (UTC) when initial backfill finished cleanly
);

INSERT OR IGNORE INTO site_speed_sync_state (id, backfill_completed_at) VALUES (1, NULL);

-- Seed the first marker: the 13 Dec 2026 memory upgrade.
INSERT OR IGNORE INTO site_speed_marker (day, label)
VALUES ('2026-12-13', 'Server memory doubled, 13 Dec 2026');

-- Seed the captured 13 Dec baseline ("before" week: 2026-12-06..2026-12-12) and
-- 20 Dec week-after ("after" week: 2026-12-14..2026-12-20) so before/after history is
-- preserved even if Sentry has dropped those days. Live Sentry backfill replaces 'seed'
-- rows with per-day 'sentry' rows whenever Sentry still holds a day.
WITH
  before_days(i, day) AS (
    VALUES
      (0, '2026-12-06'), (1, '2026-12-07'), (2, '2026-12-08'), (3, '2026-12-09'),
      (4, '2026-12-10'), (5, '2026-12-11'), (6, '2026-12-12')
  ),
  before_rows(address, total, p50_ms, p95_ms) AS (
    VALUES
      ('/api/skills',         11710,  442.0, 10014.0),
      ('/api/jobs/{job_id}',   7410,   11.0,   766.0),
      ('/api/jobs/counts',     5675, 1919.0, 36251.0),
      ('/{path}',              4920,   14.0,  3991.0),
      ('/api/jobs',            4450,  617.0,  8011.0),
      ('/api/stats',           2465, 1590.0, 35226.0),
      ('/api/taxonomy',        2410,   23.0,  1252.0),
      ('/api/skills/rising',   2385,  297.0, 11174.0),
      ('/api/auth/state',      2365,   88.0,  3254.0),
      ('/api/skills/related',  2095,  554.0, 14149.0)
  )
INSERT OR IGNORE INTO site_speed_day (day, address, sampled_requests, p50_ms, p95_ms, p99_ms, source)
SELECT
  d.day,
  r.address,
  (r.total / 7) + CASE WHEN d.i < (r.total % 7) THEN 1 ELSE 0 END,
  r.p50_ms,
  r.p95_ms,
  NULL,
  'seed'
FROM before_days d
CROSS JOIN before_rows r;

WITH
  after_days(i, day) AS (
    VALUES
      (0, '2026-12-14'), (1, '2026-12-15'), (2, '2026-12-16'), (3, '2026-12-17'),
      (4, '2026-12-18'), (5, '2026-12-19'), (6, '2026-12-20')
  ),
  after_rows(address, total, p50_ms, p95_ms) AS (
    VALUES
      ('/api/skills',        120840,  8.0,  247.0),
      ('/api/jobs/places',    93240,  6.0,   76.0),
      ('/{path}',             67715,  4.0,   29.0),
      ('/api/jobs/counts',    64210,  7.0, 1435.0),
      ('/api/jobs/{job_id}',  51960,  8.0,   61.0),
      ('/api/jobs',           45760,  6.0,  480.0),
      ('/api/stats',          38120, 11.0,  969.0),
      ('/api/taxonomy',       37885, 13.0,   32.0),
      ('/api/skills/related', 36975,  6.0,  489.0),
      ('/api/auth/state',     36305, 16.0,   43.0),
      ('/api/skills/rising',  33495,  7.0,  305.0)
  )
INSERT OR IGNORE INTO site_speed_day (day, address, sampled_requests, p50_ms, p95_ms, p99_ms, source)
SELECT
  d.day,
  r.address,
  (r.total / 7) + CASE WHEN d.i < (r.total % 7) THEN 1 ELSE 0 END,
  r.p50_ms,
  r.p95_ms,
  NULL,
  'seed'
FROM after_days d
CROSS JOIN after_rows r;
