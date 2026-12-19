"""The account tables of migration 039 (HIR-560): one account per email, and deleting an
account deletes every row that belongs to it — and nothing else.

Nothing writes these tables yet (sign-in is HIR-561), so the rows here are written by hand
in the shape that code will use: SHA-256 hex for tokens, the one stored time format.
"""

import hashlib
import sqlite3

import pytest

from app import db

T0 = "2026-12-06T09:00:00Z"
LATER = "2026-12-06T09:15:00Z"
MONTH = "2027-01-05T09:00:00Z"

ACCOUNT_TABLES = (
    "user",
    "user_identity",
    "session",
    "login_token",
    "user_profile",
    "user_saved_job",
)
UNDO = """
DROP TRIGGER user_delete_login_tokens; DROP TABLE user_saved_job; DROP TABLE user_profile;
DROP TABLE login_token; DROP TABLE session; DROP TABLE user_identity; DROP TABLE user;
DELETE FROM schema_migrations WHERE version = 39;
"""


def h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


def job(conn, n=1):
    """A stored job, written as a row: some tests here stop at an older schema, which today's
    ingest (it reads tables of later migrations) cannot write to."""
    return conn.execute(
        "INSERT INTO job (company, title, title_key, description_text, first_seen, last_seen)"
        " VALUES (?, 'AI Engineer', 'ai engineer', 'We build agents in Python.', ?, ?)",
        (f"Acme{n}", T0, T0),
    ).lastrowid


def account(conn, email, n=1):
    """One account with a row in every table that belongs to it."""
    uid = conn.execute(
        "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)", (email, T0, T0)
    ).lastrowid
    conn.execute("INSERT INTO user_identity VALUES (?, 'email', ?, ?)", (uid, email, T0))
    conn.execute("INSERT INTO user_identity VALUES (?, 'google', ?, ?)", (uid, f"sub-{n}", T0))
    conn.execute("INSERT INTO session VALUES (?, ?, ?, ?)", (h(f"s{n}"), uid, T0, MONTH))
    conn.execute(
        "INSERT INTO login_token VALUES (?, ?, ?, ?, NULL)", (h(f"l{n}"), email, T0, LATER)
    )
    conn.execute(
        "INSERT INTO user_profile VALUES (?, ?, ?)",
        (uid, '{"role": "AI engineer", "skills": ["python"]}', T0),
    )
    conn.execute("INSERT INTO user_saved_job VALUES (?, ?, ?)", (uid, job(conn, n), T0))
    conn.commit()
    return uid


def counts(conn):
    return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ACCOUNT_TABLES}


def test_deleting_an_account_deletes_every_row_it_owns_and_only_those(conn):
    gone = account(conn, "ada@example.com", 1)
    kept = account(conn, "bob@example.com", 2)
    assert counts(conn) == {
        "user": 2,
        "user_identity": 4,
        "session": 2,
        "login_token": 2,
        "user_profile": 2,
        "user_saved_job": 2,
    }
    conn.execute("DELETE FROM user WHERE id = ?", (gone,))
    conn.commit()
    assert counts(conn) == {t: (2 if t == "user_identity" else 1) for t in ACCOUNT_TABLES}
    for t in ("user_identity", "session", "user_profile", "user_saved_job"):
        assert {r[0] for r in conn.execute(f"SELECT user_id FROM {t}")} == {kept}
    assert [r[0] for r in conn.execute("SELECT email FROM login_token")] == ["bob@example.com"]
    # The saved job itself is a public job, not the account's: it stays.
    assert conn.execute("SELECT count(*) FROM job").fetchone()[0] == 2


def test_a_job_that_is_removed_leaves_no_saved_row_behind(conn):
    uid = account(conn, "ada@example.com")
    j = conn.execute("SELECT job_id FROM user_saved_job WHERE user_id = ?", (uid,)).fetchone()[0]
    conn.execute("DELETE FROM job WHERE id = ?", (j,))
    assert conn.execute("SELECT count(*) FROM user_saved_job").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM user").fetchone()[0] == 1


def test_a_saved_job_follows_its_copy_into_the_kept_job(conn):
    from app.repair import merge_jobs

    uid = account(conn, "ada@example.com")
    copy = conn.execute("SELECT job_id FROM user_saved_job").fetchone()[0]
    kept = job(conn, 9)
    merge_jobs(conn, kept, copy, retire=True)
    assert [tuple(r) for r in conn.execute("SELECT user_id, job_id FROM user_saved_job")] == [
        (uid, kept)
    ]


@pytest.mark.parametrize("second", ["ada@example.com", "ADA@example.com", " ada@example.com"])
def test_one_account_per_email(conn, second):
    account(conn, "ada@example.com")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)", (second, T0, T0)
        )


@pytest.mark.parametrize("email", ["Ada@example.com", "ada@example.com ", "", "no-at-sign"])
def test_an_email_is_stored_lower_cased_and_trimmed(conn, email):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO user (email, created_at, last_seen_at) VALUES (?, ?, ?)", (email, T0, T0)
        )


def test_one_google_account_cannot_belong_to_two_users(conn):
    account(conn, "ada@example.com", 1)
    other = account(conn, "bob@example.com", 2)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO user_identity VALUES (?, 'google', 'sub-1', ?)", (other, T0))


@pytest.mark.parametrize(
    "sql, params",
    [
        ("INSERT INTO session VALUES (?, 1, ?, ?)", ("raw-cookie-token", T0, MONTH)),
        ("INSERT INTO session VALUES (?, 1, ?, ?)", (h("x"), MONTH, T0)),
        (
            "INSERT INTO login_token VALUES (?, 'ada@example.com', ?, ?, NULL)",
            ("raw-link", T0, LATER),
        ),
        ("INSERT INTO user_identity VALUES (1, 'facebook', 'x', ?)", (T0,)),
        ("INSERT INTO user_profile VALUES (1, 'not json', ?)", (T0,)),
    ],
)
def test_the_schema_refuses_a_raw_token_a_backwards_expiry_an_unknown_provider_bad_json(
    conn, sql, params
):
    account(conn, "ada@example.com")
    conn.execute("DELETE FROM user_profile")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(sql, params)


def _schema(conn):
    return sorted(
        tuple(r)
        for r in conn.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        )
    )


def test_the_undo_in_the_migration_header_puts_the_schema_back(tmp_path):
    """The undo statements quoted at the top of 039 leave the schema exactly as 038 left it,
    so the migration can be applied again afterwards."""
    before = db.connect(tmp_path / "before.db")
    db.migrate(before, _dir_up_to(tmp_path / "to38", 38))
    # Up to 039 only: a later migration's own schema (041's index, HIR-712) is not 039's
    # to undo.
    up_to_39 = _dir_up_to(tmp_path / "to39", 39)
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, up_to_39)
    account(c, "ada@example.com")
    header = (db.MIGRATIONS_DIR / "039_accounts.sql").read_text()
    assert " ".join(UNDO.split()) in " ".join(l.lstrip("- ") for l in header.splitlines())
    c.executescript(UNDO)
    assert _schema(c) == _schema(before)
    assert db.migrate(c, up_to_39) == [39]


def test_040_lets_github_in_and_keeps_every_identity_and_the_cascade(tmp_path):
    """Migration 040 (HIR-657) rebuilds user_identity to allow 'github': the rows written
    before it survive, and deleting the account still deletes its identities."""
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, _dir_up_to(tmp_path / "to39", 39))
    uid = account(c, "ada@example.com")  # an emailed-link and a Google identity
    before = sorted(tuple(r) for r in c.execute("SELECT * FROM user_identity"))
    assert len(before) == 2
    assert db.migrate(c, _dir_up_to(tmp_path / "to40", 40)) == [40]
    assert sorted(tuple(r) for r in c.execute("SELECT * FROM user_identity")) == before
    c.execute("INSERT INTO user_identity VALUES (?, 'github', '4242', ?)", (uid, T0))
    with pytest.raises(sqlite3.IntegrityError):  # one GitHub account, one user
        c.execute("INSERT INTO user_identity VALUES (?, 'github', '4242', ?)", (uid, T0))
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    c.execute("DELETE FROM user WHERE id = ?", (uid,))
    assert c.execute("SELECT count(*) FROM user_identity").fetchone()[0] == 0


# --- 044: archived jobs (HIR-740) ----------------------------------------------------------

UNDO_44 = "DROP TABLE user_archived_job; DELETE FROM schema_migrations WHERE version = 44;"


def archive(conn, uid, job_id):
    conn.execute("INSERT INTO user_archived_job VALUES (?, ?, ?)", (uid, job_id, T0))


def test_an_archived_job_goes_with_its_account_and_with_its_job(conn):
    gone = account(conn, "ada@example.com", 1)
    kept = account(conn, "bob@example.com", 2)
    j1, j2 = job(conn, 5), job(conn, 6)
    for uid in (gone, kept):
        archive(conn, uid, j1)
        archive(conn, uid, j2)
    conn.execute("DELETE FROM user WHERE id = ?", (gone,))
    assert {r[0] for r in conn.execute("SELECT user_id FROM user_archived_job")} == {kept}
    conn.execute("DELETE FROM job WHERE id = ?", (j1,))
    assert [tuple(r) for r in conn.execute("SELECT user_id, job_id FROM user_archived_job")] == [
        (kept, j2)
    ]


def test_an_archived_job_follows_its_copy_into_the_kept_job(conn):
    from app.repair import merge_jobs

    uid = account(conn, "ada@example.com")
    copy = job(conn, 5)
    archive(conn, uid, copy)
    kept = job(conn, 9)
    merge_jobs(conn, kept, copy, retire=True)
    assert [tuple(r) for r in conn.execute("SELECT user_id, job_id FROM user_archived_job")] == [
        (uid, kept)
    ]


@pytest.mark.parametrize(
    "kept_has, kept_at, copy_has, copy_at, left",
    [
        # HIR-865's case: the kept job archived, its copy saved later. The save is the
        # latest click, so it stays and the archive goes.
        ("archived", T0, "saved", LATER, "saved"),
        ("saved", T0, "archived", LATER, "archived"),
        ("saved", LATER, "archived", T0, "saved"),
        ("archived", LATER, "saved", T0, "archived"),
        # The same second: the save stays, so the job is never lost from view.
        ("archived", T0, "saved", T0, "saved"),
        ("saved", T0, "archived", T0, "saved"),
    ],
)
def test_a_merge_never_leaves_a_job_both_saved_and_archived(
    conn, kept_has, kept_at, copy_has, copy_at, left
):
    """HIR-865: saved and archived rows move separately, so a person who saved one copy and
    archived the other ended with the kept job in both lists. The latest of the two stays,
    as when they click it on the site (archiving removes the save, saving the archive)."""
    from app.repair import merge_jobs

    uid = account(conn, "ada@example.com")
    other = account(conn, "bob@example.com", 2)
    conn.execute("DELETE FROM user_saved_job")
    kept, copy = job(conn, 5), job(conn, 9)
    table = {"saved": "user_saved_job", "archived": "user_archived_job"}
    conn.execute(f"INSERT INTO {table[kept_has]} VALUES (?, ?, ?)", (uid, kept, kept_at))
    conn.execute(f"INSERT INTO {table[copy_has]} VALUES (?, ?, ?)", (uid, copy, copy_at))
    # Someone else with only one of the two is left alone.
    conn.execute(f"INSERT INTO {table[copy_has]} VALUES (?, ?, ?)", (other, copy, copy_at))
    merge_jobs(conn, kept, copy, retire=True)
    rows = lambda t: [tuple(r) for r in conn.execute(f"SELECT user_id, job_id FROM {t}")]
    gone = "archived" if left == "saved" else "saved"
    assert (uid, kept) in rows(table[left])
    assert (uid, kept) not in rows(table[gone])
    assert (other, kept) in rows(table[copy_has])


@pytest.mark.parametrize(
    "twice, once, left",
    [
        # HIR-1171's case: archived 1 Dec, archived 3 Dec, saved 2 Dec. The archive is last.
        ("archived", "saved", "archived"),
        ("saved", "archived", "saved"),
    ],
)
def test_a_merge_keeps_the_latest_time_so_a_third_copy_is_judged_fairly(conn, twice, once, left):
    """HIR-1171: when the person had the same choice on both copies, the kept job held on to
    the older time and the later one was dropped. A third copy, joined after, was then
    compared with that stale time, and an archive made last could lose to an earlier save."""
    from app.repair import merge_jobs

    uid = account(conn, "ada@example.com")
    conn.execute("DELETE FROM user_saved_job")
    kept, second, third = job(conn, 5), job(conn, 6), job(conn, 7)
    table = {"saved": "user_saved_job", "archived": "user_archived_job"}
    conn.execute(
        f"INSERT INTO {table[twice]} VALUES (?, ?, ?)", (uid, kept, "2026-12-01T09:00:00Z")
    )
    conn.execute(
        f"INSERT INTO {table[twice]} VALUES (?, ?, ?)", (uid, second, "2026-12-03T09:00:00Z")
    )
    conn.execute(
        f"INSERT INTO {table[once]} VALUES (?, ?, ?)", (uid, third, "2026-12-02T09:00:00Z")
    )
    merge_jobs(conn, kept, second)
    stamp = "archived_at" if twice == "archived" else "saved_at"
    assert (
        conn.execute(f"SELECT {stamp} FROM {table[twice]} WHERE job_id = ?", (kept,)).fetchone()[0]
        == "2026-12-03T09:00:00Z"
    )
    merge_jobs(conn, kept, third)
    rows = lambda t: [tuple(r) for r in conn.execute(f"SELECT user_id, job_id FROM {t}")]
    assert rows(table[left]) == [(uid, kept)]
    assert rows(table[once if left == twice else twice]) == []


def test_the_undo_in_044s_header_puts_the_schema_back(tmp_path):
    before = db.connect(tmp_path / "before.db")
    db.migrate(before, _dir_up_to(tmp_path / "to43", 43))
    up_to_44 = _dir_up_to(tmp_path / "to44", 44)
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, up_to_44)
    archive(c, account(c, "ada@example.com"), job(c, 5))
    header = (db.MIGRATIONS_DIR / "044_user_archived_job.sql").read_text()
    assert UNDO_44 in " ".join(l.lstrip("- ") for l in header.splitlines())
    c.executescript(UNDO_44)
    assert _schema(c) == _schema(before)
    assert db.migrate(c, up_to_44) == [44]


# --- 046: the last search (HIR-793) ----------------------------------------------------------

UNDO_46 = "DROP TABLE user_last_search; DELETE FROM schema_migrations WHERE version = 46;"


def remember(conn, uid):
    conn.execute("INSERT INTO user_last_search VALUES (?, ?, ?)", (uid, '{"path": "/berlin"}', T0))


def test_a_last_search_goes_with_its_account_and_is_one_per_account(conn):
    gone = account(conn, "ada@example.com", 1)
    kept = account(conn, "bob@example.com", 2)
    remember(conn, gone)
    remember(conn, kept)
    with pytest.raises(sqlite3.IntegrityError):
        remember(conn, kept)
    with pytest.raises(sqlite3.IntegrityError):  # stored as JSON, or not at all
        conn.execute("INSERT INTO user_last_search VALUES (?, 'not json', ?)", (gone, T0))
    conn.execute("DELETE FROM user WHERE id = ?", (gone,))
    assert [r[0] for r in conn.execute("SELECT user_id FROM user_last_search")] == [kept]


def test_the_undo_in_046s_header_puts_the_schema_back(tmp_path):
    before = db.connect(tmp_path / "before.db")
    db.migrate(before, _dir_up_to(tmp_path / "to45", 45))
    up_to_46 = _dir_up_to(tmp_path / "to46", 46)
    c = db.connect(tmp_path / "t.db")
    db.migrate(c, up_to_46)
    remember(c, account(c, "ada@example.com"))
    header = (db.MIGRATIONS_DIR / "046_user_last_search.sql").read_text()
    assert UNDO_46 in " ".join(l.lstrip("- ") for l in header.splitlines())
    c.executescript(UNDO_46)
    assert _schema(c) == _schema(before)
    assert db.migrate(c, up_to_46) == [46]


def _dir_up_to(tmp_path, last):
    d = tmp_path / "migrations"
    d.mkdir(parents=True)
    for p in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if int(p.name[:3]) <= last:
            (d / p.name).write_text(p.read_text())
    return d
