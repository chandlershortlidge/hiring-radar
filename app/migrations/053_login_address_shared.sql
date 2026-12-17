-- 053: the sign-in emails asked for from one visitor address, shared by every server
-- process (HIR-866).
--
-- Why. At most 20 sign-in emails an hour may be asked for from one visitor address
-- (app/accounts.py, IP_LINKS_PER_HOUR). The count lived in each server process's memory,
-- and the live site runs two (deploy/hiring-radar.service, HIR-801), so one address got
-- about 40. Kept here, both processes read the same count.
--
-- login_address: one row per sign-in email asked for. address_hash is a one-way hash of
--   the visitor address, never the address itself; at is when it was asked (the same
--   UTC stamp as login_token.created_at). Rows over an hour old are deleted by the next
--   sign-in request: the last hour is all the limit reads.
--
-- No job data; the dashboard never reads this table. To undo (stop the app first):
--   DROP TABLE login_address;
--   DELETE FROM schema_migrations WHERE version = 53;

CREATE TABLE login_address (
    address_hash TEXT NOT NULL,
    at           TEXT NOT NULL
);
CREATE INDEX login_address_hash_at ON login_address (address_hash, at);
