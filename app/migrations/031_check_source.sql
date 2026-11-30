-- 031: who checked each job link (HIR-505).
--
-- 'manual' is Chandler pasting a link into /check-url; 'inbox' is an agent reading his
-- job-alert emails. The weekly hit rate is split by it, so the inbox agent's own share can
-- be read apart from his. Every check logged before this migration was made by hand, so
-- the default fills them in as 'manual'.

ALTER TABLE url_check ADD COLUMN check_source TEXT NOT NULL DEFAULT 'manual'
    CHECK (check_source IN ('manual', 'inbox'));
