-- 054: the kept-answers counter (047) moves when a cleanup takes a place off a job (HIR-653).
--
-- Why. Since HIR-653 every public read leaves out a job whose last place a cleanup took off,
-- and it tells those jobs by their row in job_place_removed. So the server's kept answers
-- (charts, counts, the job list) now read that table, and must be dropped when it changes,
-- like for every other table they read. tests/test_kept_answers.py checks this.
--
-- Nothing stored changes. The table is written only by a cleanup, a few rows at a time.
-- To undo (stop the app first): DROP the three triggers below, then
--   DELETE FROM schema_migrations WHERE version = 54;

CREATE TRIGGER data_version_job_place_removed_insert AFTER INSERT ON job_place_removed
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_place_removed_update AFTER UPDATE ON job_place_removed
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_job_place_removed_delete AFTER DELETE ON job_place_removed
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
