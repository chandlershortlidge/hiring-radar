-- 047: a counter that moves whenever the job data the site's numbers are worked out from
-- changes (HIR-801), so the answers the server keeps in memory are dropped then, and only then.
--
-- Why. The server keeps each chart, count, stats and job-list answer until the data behind it
-- changes (app/response_cache.py). It used to tell that from the database file itself, so
-- every write emptied every kept answer: a signed-in visitor saving a job, a sign-in, an AI
-- assistant's call being logged. In a launch spike that would empty them every few seconds.
-- Now the database keeps the count itself: a trigger on every table those answers read adds
-- one on each row written. Nothing else writes it.
--
-- Which tables: the ones the kept answers read. tests/test_kept_answers.py runs every kept
-- read with SQLite's own record of which tables it touched, and fails when one reads a table
-- without these triggers: a later change that makes the job list read a new table adds its
-- triggers in its own migration.
--
-- Nothing stored changes. A trigger adds one tiny write per row a poll or a re-read writes.
-- To undo (stop the app first): DROP TABLE data_version and the 18 triggers below, then
--   DELETE FROM schema_migrations WHERE version = 47;

CREATE TABLE data_version (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    n  INTEGER NOT NULL
);
INSERT INTO data_version (id, n) VALUES (1, 0);

CREATE TRIGGER data_version_job_insert AFTER INSERT ON job
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_update AFTER UPDATE ON job
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_delete AFTER DELETE ON job
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_skill_mention_insert AFTER INSERT ON skill_mention
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_skill_mention_update AFTER UPDATE ON skill_mention
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_skill_mention_delete AFTER DELETE ON skill_mention
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_place_insert AFTER INSERT ON job_place
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_place_update AFTER UPDATE ON job_place
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_place_delete AFTER DELETE ON job_place
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_source_insert AFTER INSERT ON job_source
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_source_update AFTER UPDATE ON job_source
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_source_delete AFTER DELETE ON job_source
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_facts_insert AFTER INSERT ON job_facts
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_facts_update AFTER UPDATE ON job_facts
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_facts_delete AFTER DELETE ON job_facts
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_flag_insert AFTER INSERT ON job_flag
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_flag_update AFTER UPDATE ON job_flag
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_flag_delete AFTER DELETE ON job_flag
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
