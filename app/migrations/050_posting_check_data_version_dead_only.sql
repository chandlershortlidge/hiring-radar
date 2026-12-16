-- 050: the kept-answers counter moves for a posting check only when it opens or closes a job
-- (HIR-880). Replaces the three triggers of 048.
--
-- Why. 048 moved the counter on every write to posting_check. The daily link check writes
-- one row a second for about an hour, nearly all of them "still live" or "refused", so the
-- site's kept answers lasted about a second all that time. Every kept answer reads only
-- posting_check.dead_at (the open rule and the job's "link found dead" date), so the counter
-- now moves only when dead_at changes: a link found dead, found dead again on a later day,
-- or found live again. tests/test_kept_answers.py checks both sides, and that no kept answer
-- reads another column of this table.
--
-- Nothing stored changes. To undo (stop the app first): DROP the three triggers below, run
-- the CREATE TRIGGER statements of 048 again, then DELETE FROM schema_migrations WHERE version = 50;

DROP TRIGGER data_version_posting_check_insert;
DROP TRIGGER data_version_posting_check_update;
DROP TRIGGER data_version_posting_check_delete;

CREATE TRIGGER data_version_posting_check_insert AFTER INSERT ON posting_check
WHEN NEW.dead_at IS NOT NULL
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_posting_check_update AFTER UPDATE ON posting_check
WHEN OLD.dead_at IS NOT NEW.dead_at OR OLD.job_id IS NOT NEW.job_id
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_posting_check_delete AFTER DELETE ON posting_check
WHEN OLD.dead_at IS NOT NULL
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
