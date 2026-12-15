-- 049: the board's summary a job was stored with, kept when its full text replaces it (HIR-667).
--
-- Why. JobLeads, talents.vaia, trabajo and others hand us two paragraphs of their own instead
-- of the posting, and such a job is read into 0 to 2 skills. app/full_text.py finds another
-- publisher's copy of the full text and puts it in job.description_text. This table keeps what
-- was there before and where the new text came from, so any replacement can be checked and
-- undone, and so ingest still recognizes the board's summary when it is listed again.
--
-- One row per job, written once:
--   summary        the text the job was stored with;
--   source         the feed the full text came from ('jsearch'), source_job_id its id there;
--   publisher, url, company, title   as that copy gave them;
--   evidence       JSON: the share of the summary's details found in the text, and the rare ones;
--   undone_at      when a person put the summary back; the job is then never looked up again.
--
-- Nothing stored changes here. To undo one job: scripts/fill_full_texts.py --undo <id> --apply.
-- To undo all (stop the app first):
--   UPDATE job SET description_text = (SELECT summary FROM full_text f WHERE f.job_id = job.id),
--     extracted_version = NULL, blank_extractions = 0
--     WHERE id IN (SELECT job_id FROM full_text WHERE undone_at IS NULL);
--   DROP TABLE full_text; DELETE FROM schema_migrations WHERE version = 49;

CREATE TABLE full_text (
    job_id        INTEGER PRIMARY KEY REFERENCES job (id) ON DELETE CASCADE,
    summary       TEXT NOT NULL,
    source        TEXT NOT NULL,
    source_job_id TEXT,
    publisher     TEXT,
    url           TEXT,
    company       TEXT,
    title         TEXT,
    evidence      TEXT NOT NULL,
    replaced_at   TEXT NOT NULL,
    undone_at     TEXT
);
