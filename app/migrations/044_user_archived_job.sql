-- 044: a signed-in person's archived jobs (HIR-740): the jobs they cleared out of their list.
--
-- Stored exactly like their saved jobs (039's user_saved_job): one row per person and job,
-- gone with the person (cascade from user) and with the job (cascade from job), and moved
-- onto the kept job when a copy is folded into another (app/repair.py merge_jobs finds every
-- foreign key to job by itself). A job is never both saved and archived: app/account_data.py
-- removes the one row when it writes the other.
--
-- Per person only. Nothing that counts jobs (the chart, the list's server count, the MCP)
-- reads this table.
--
-- To undo (stop the app first):
--   DROP TABLE user_archived_job; DELETE FROM schema_migrations WHERE version = 44;

CREATE TABLE user_archived_job (
    user_id     INTEGER NOT NULL REFERENCES user (id) ON DELETE CASCADE,
    job_id      INTEGER NOT NULL REFERENCES job (id) ON DELETE CASCADE,
    archived_at TEXT NOT NULL,
    PRIMARY KEY (user_id, job_id)
);
CREATE INDEX user_archived_job_job ON user_archived_job (job_id);
