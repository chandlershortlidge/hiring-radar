-- 039: optional accounts — who signed in, how, their sessions, emailed sign-in links, their
-- profile and their saved jobs (HIR-560; the decision is decisions/2026-12-06-hir-560-*).
--
-- Nothing reads or writes these tables yet: sign-in is HIR-561, the profile and saved jobs
-- HIR-562. A visitor who never signs in leaves no row anywhere.
--
-- Deleting a user deletes every row that belongs to them, by the database itself:
-- user_identity, session, user_profile and user_saved_job cascade from user, and the
-- trigger below removes the sign-in links sent to their email (login_token holds an email,
-- not a user id, because a link is sent before any account exists).
--
-- Tokens are never stored as given. session.id and login_token.token_hash hold the SHA-256
-- of the random token in the cookie or the link (hex), so a copy of the database (a backup)
-- cannot be used to sign in as anyone.
--
-- user_saved_job.job_id cascades from job like every other row tied to a job: a job the
-- pipeline drops is gone from saved lists too, and app/repair.py merge_jobs (which finds
-- every foreign key to job by itself) moves a saved job onto the job a copy is folded into.
--
-- All times in the one stored format, 2026-11-07T15:42:00Z (app/invariants.py checks it).
--
-- To undo, on a database where no account matters yet (stop the app first):
--   DROP TRIGGER user_delete_login_tokens; DROP TABLE user_saved_job; DROP TABLE user_profile;
--   DROP TABLE login_token; DROP TABLE session; DROP TABLE user_identity; DROP TABLE user;
--   DELETE FROM schema_migrations WHERE version = 39;
-- tests/test_accounts_schema.py runs exactly this and checks the schema is back as before.

CREATE TABLE user (
    id           INTEGER PRIMARY KEY,
    email        TEXT NOT NULL UNIQUE
                 CHECK (email = lower(trim(email)) AND email LIKE '_%@_%'),
    created_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

-- One person, several ways in: a Google account and an emailed link both land on one user.
-- provider_subject is Google's stable account id ("sub"), or the email for an emailed link.
CREATE TABLE user_identity (
    user_id          INTEGER NOT NULL REFERENCES user (id) ON DELETE CASCADE,
    provider         TEXT NOT NULL CHECK (provider IN ('google', 'email')),
    provider_subject TEXT NOT NULL CHECK (trim(provider_subject) != ''),
    created_at       TEXT NOT NULL,
    PRIMARY KEY (provider, provider_subject)
);
CREATE INDEX user_identity_user ON user_identity (user_id);

CREATE TABLE session (
    id         TEXT PRIMARY KEY CHECK (length(id) = 64),   -- sha256(cookie token), hex
    user_id    INTEGER NOT NULL REFERENCES user (id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL CHECK (expires_at > created_at)
);
CREATE INDEX session_user ON session (user_id);

-- An emailed sign-in link: valid 15 minutes, used once (used_at set on use).
CREATE TABLE login_token (
    token_hash TEXT PRIMARY KEY CHECK (length(token_hash) = 64),  -- sha256(link token), hex
    email      TEXT NOT NULL CHECK (email = lower(trim(email))),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL CHECK (expires_at > created_at),
    used_at    TEXT
);
CREATE INDEX login_token_email ON login_token (email);

-- The profile in the shape the browser keeps today (web/src/profile.js): role, seniority,
-- german, degree, production, skills. Stored whole, as JSON.
CREATE TABLE user_profile (
    user_id      INTEGER PRIMARY KEY REFERENCES user (id) ON DELETE CASCADE,
    profile_json TEXT NOT NULL CHECK (json_valid(profile_json)),
    updated_at   TEXT NOT NULL
);

CREATE TABLE user_saved_job (
    user_id  INTEGER NOT NULL REFERENCES user (id) ON DELETE CASCADE,
    job_id   INTEGER NOT NULL REFERENCES job (id) ON DELETE CASCADE,
    saved_at TEXT NOT NULL,
    PRIMARY KEY (user_id, job_id)
);
CREATE INDEX user_saved_job_job ON user_saved_job (job_id);

CREATE TRIGGER user_delete_login_tokens AFTER DELETE ON user
BEGIN
    DELETE FROM login_token WHERE email = OLD.email;
END;
