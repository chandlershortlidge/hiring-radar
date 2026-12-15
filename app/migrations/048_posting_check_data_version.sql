-- 048: the kept-answers counter (047, HIR-801) also moves when a posting check is written
-- (045, HIR-739).
--
-- Why. The open rule (app/queries.py `open_clause`) reads posting_check: a job whose link was
-- found dead after its last sighting counts as closed. 045 and 047 were built at the same
-- time on separate branches, so 047's triggers do not cover posting_check. Without these, a
-- job closed by the daily link check would stay in the kept charts and counts until some
-- other job data changed. tests/test_kept_answers.py fails without them.
--
-- Nothing stored changes. To undo (stop the app first): DROP the three triggers below, then
--   DELETE FROM schema_migrations WHERE version = 48;

CREATE TRIGGER data_version_posting_check_insert AFTER INSERT ON posting_check
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_posting_check_update AFTER UPDATE ON posting_check
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
CREATE TRIGGER data_version_posting_check_delete AFTER DELETE ON posting_check
BEGIN
    UPDATE data_version SET n = n + 1 WHERE id = 1;
END;
