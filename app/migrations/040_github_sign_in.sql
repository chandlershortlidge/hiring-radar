-- 040: allow GitHub as a way to sign in, next to Google and the emailed link (HIR-657).
-- SQLite cannot alter a CHECK constraint, so user_identity is rebuilt with the same columns,
-- rows, key and index. Nothing references user_identity by foreign key; its own reference
-- to user (ON DELETE CASCADE) is kept.
--
-- provider_subject for 'github' is GitHub's numeric user id, which stays the same when the
-- person renames their GitHub account or changes its email.
--
-- To undo, once no GitHub sign-in is stored (stop the app first):
--   DELETE FROM user_identity WHERE provider = 'github';
--   then the same rebuild with CHECK (provider IN ('google', 'email')), and
--   DELETE FROM schema_migrations WHERE version = 40;

CREATE TABLE user_identity_new (
    user_id          INTEGER NOT NULL REFERENCES user (id) ON DELETE CASCADE,
    provider         TEXT NOT NULL CHECK (provider IN ('google', 'github', 'email')),
    provider_subject TEXT NOT NULL CHECK (trim(provider_subject) != ''),
    created_at       TEXT NOT NULL,
    PRIMARY KEY (provider, provider_subject)
);
INSERT INTO user_identity_new (user_id, provider, provider_subject, created_at)
    SELECT user_id, provider, provider_subject, created_at FROM user_identity;
DROP TABLE user_identity;
ALTER TABLE user_identity_new RENAME TO user_identity;
CREATE INDEX user_identity_user ON user_identity (user_id);
