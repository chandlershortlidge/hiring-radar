-- 046: a signed-in person's last search (HIR-793): the city page they were last on and its
-- filters, so opening the site's main address on another device brings it back.
--
-- One row per person, stored whole as JSON like their profile (039's user_profile), gone with
-- the person (cascade from user). app/account_data.py checks its shape before it is written:
-- the page's address (city, role, tab), the query row's menus, the job list's sort, and the
-- browser's time of the search, which decides which copy is newer.
--
-- Per person only. Nothing that counts jobs reads this table.
--
-- To undo (stop the app first):
--   DROP TABLE user_last_search; DELETE FROM schema_migrations WHERE version = 46;

CREATE TABLE user_last_search (
    user_id     INTEGER PRIMARY KEY REFERENCES user (id) ON DELETE CASCADE,
    search_json TEXT NOT NULL CHECK (json_valid(search_json)),
    updated_at  TEXT NOT NULL
);
