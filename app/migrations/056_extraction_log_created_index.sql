-- 056: covering index on extraction_log for run_cost.per_model and admin.model_reading
-- (HIR-1266). Avoids scanning past large raw_output blobs on disk and temp B-tree sorts
-- when aggregating token usage over recent readings.
CREATE INDEX extraction_log_created_model_usage ON extraction_log (created_at, model, usage);
