"""One-off repairs: jobs stored without a company (HIR-198), open jobs that are copies
of one another (HIR-538), and titles stored with a board's junk around them (HIR-540).

Does: for every job whose company is NULL or blank, re-fetch its stored link and read the
company off the page with the same rules the add-by-link path now uses (site name, title
tail, hostname); a dead link falls back to those same rules on the stored title and URL.
When the title tail supplied the company, the tail is stripped from the stored title too, the
job family is recomputed from the shorter title, and the job's extraction stamp is cleared so
it is read again under that title.
A repaired job is then matched against same-company rows with the normal dedup rules, and
a duplicate is folded into the older row (sources, skills, logs moved; the newer job row
deleted). Rows nothing could fix are reported and left untouched.

`merge_open_duplicates` runs today's dedup rules over the open jobs, oldest first, and
folds each copy into the oldest job it duplicates: what ingest would have done had those
rules been in place when the copy arrived. The copy is retired, not deleted (HIR-591): its
row stays, marked `duplicate_of` the kept job, with nothing left on it to show.

`repair_titles` gives every stored job, open or closed, the title ingest would store today
(`titles.stored_title`), with its title key and job family recomputed from it. The skill
reading is kept: the junk it drops (a place, a salary, "View role") names no skill.

Does NOT: call a model, touch jobs that already have a company (the company repair), or commit — the caller
decides (the CLI's default is a dry run that rolls everything back).

Invariants: `merge_jobs` keeps the row with the earlier first_seen (ties: the smaller id);
every table that references job.id is moved before the duplicate row is deleted, and the
list of those tables is read from the schema rather than written here, so a table added
later is moved too; the surviving row carries exactly one reading's skills, never two
unioned; no person is left with the kept job both saved and archived (the later of the
two stays, HIR-865); running the repair twice is a no-op, because a fixed row no longer has a blank
company.
"""

import sqlite3
from dataclasses import dataclass

from app import dedup, ingest, titles
from app.html_text import clean_posting_text
from app.queries import open_clause
from app.check import _PageParser, company_from_page, split_title_tail
from app.sources import fetch_text

# The tables holding one job's current reading. store_extraction replaces them wholesale, so
# a merge must drop the duplicate's rows rather than union two readings into them.
_READING_TABLES = ("skill_mention", "extraction_reject")


@dataclass
class RepairLine:
    job_id: int
    old_company: str | None
    company: str | None = None
    rule: str | None = None
    merged_into: int | None = None  # this row was folded into that older row
    absorbed: int | None = None  # that newer duplicate was folded into this row
    note: str = ""  # why unresolved, or where the fallback came from

    def line(self) -> str:
        if self.company is None:
            return f"{self.job_id} · unresolved — {self.note}"
        s = f"{self.job_id} · {self.old_company!r} → {self.company!r} ({self.rule})"
        if self.note:
            s += f" [{self.note}]"
        if self.merged_into is not None:
            s += f" · merged into #{self.merged_into}"
        if self.absorbed is not None:
            s += f" · absorbed duplicate #{self.absorbed}"
        return s


def tables_referencing_job(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(table, column) for every table with a foreign key to job.id, read from the schema.

    Discovered rather than listed by hand, so a table added later is moved by merge_jobs
    without anyone remembering this function exists (HIR-208). A table a hand-written list
    missed lost its rows silently: they cascade away with the duplicate job row, or are
    orphaned from their job where the key is ON DELETE SET NULL."""
    rows = conn.execute(
        'SELECT m.name AS tbl, f."from" AS col FROM sqlite_master m'
        " JOIN pragma_foreign_key_list(m.name) f"
        " WHERE m.type = 'table' AND lower(f.\"table\") = 'job'"
    ).fetchall()
    return sorted({(r["tbl"], r["col"]) for r in rows})


def merge_jobs(conn: sqlite3.Connection, keep: int, drop: int, *, retire: bool = False) -> None:
    """Fold the duplicate row `drop` into `keep`: drop the duplicate's reading, move every
    other reference, widen the seen window, delete the duplicate row.

    With retire=True the duplicate row is kept instead, marked `duplicate_of = keep`
    (HIR-591): it has no sources, places or skills left, and every open and public read
    skips it, so it is gone from the site without a job being deleted. Ingest still reads
    its text on behalf of `keep` so a relisted copy with matching text joins `keep`
    (HIR-1068), never on title alone (HIR-1178).

    Undo: only the backup brings a folded copy back whole. `UPDATE job SET duplicate_of = NULL
    WHERE id = <copy id>` shows the copy again but empty: its links and places stay on the kept
    job, its skill reading was dropped, and it is still marked as read, so no later run fills it
    in. To undo one fold, follow deploy/README.md "Undo one fold from the backup": it copies
    the copy's links, places and skill reading back out of the backup the repair workflow
    took just before applying (its time is in the workflow's comment on the ticket) and
    changes nothing else. Do not restore that whole backup to undo a fold: it also holds the
    accounts, so every sign-up, profile and saved job made since it was taken is lost for
    good, and accounts deleted since come back. (HIR-899)

    The kept row keeps its own reading whole and the duplicate's is dropped. Unioning the
    two left the job carrying skills from both while stamped as read once, so the chart
    counted skills neither reading alone found (HIR-208). Nothing paid for is lost: the
    reading itself stays on the record in extraction_log, which is moved, not deleted. A
    kept row with no reading of its own stays unstamped and is read again on the next run."""
    if not conn.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError(
            "foreign keys are off: merging a job would orphan the duplicate's "
            "rows instead of moving them. Open the database with app.db.connect."
        )
    for table in _READING_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE job_id=?", (drop,))
    _keep_latest_click(conn, keep, drop)
    for table, col in tables_referencing_job(conn):
        if table == "job_source":
            _move_sources(conn, keep, drop)
        else:
            # OR IGNORE, then delete what could not move: a row the kept job already has (one
            # screenshot per job) is dropped rather than moved, as it was before.
            conn.execute(f"UPDATE OR IGNORE {table} SET {col}=? WHERE {col}=?", (keep, drop))
        conn.execute(f"DELETE FROM {table} WHERE {col}=?", (drop,))
    _one_of_saved_or_archived(conn, keep)
    conn.execute(
        "UPDATE job SET first_seen = min(first_seen, (SELECT first_seen FROM job WHERE id=:drop)),"
        "               last_seen  = max(last_seen,  (SELECT last_seen  FROM job WHERE id=:drop))"
        " WHERE id=:keep",
        {"keep": keep, "drop": drop},
    )
    if retire:
        conn.execute("UPDATE job SET duplicate_of=? WHERE id=?", (keep, drop))
        return
    conn.execute("DELETE FROM job WHERE id=?", (drop,))


def _move_sources(conn: sqlite3.Connection, keep: int, drop: int) -> None:
    """Move `drop`'s `job_source` rows onto `keep`, bumping their ids only when `drop` has
    a row older than `keep`'s own first sighting so `keep`'s first sighting — the one
    `job.location_raw` came from — stays lowest by `id` (HIR-1180). Marks moved rows
    `folded = 1` so a folded copy's link never outranks `keep`'s own link in `apply_url`
    even after later re-sightings refresh its `last_seen` (HIR-1111)."""
    keep_min = conn.execute("SELECT MIN(id) FROM job_source WHERE job_id=?", (keep,)).fetchone()[0]
    drop_ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM job_source WHERE job_id=? ORDER BY id", (drop,)
        ).fetchall()
    ]
    if keep_min is None or not any(row_id < keep_min for row_id in drop_ids):
        conn.execute(
            "UPDATE OR IGNORE job_source SET job_id=?, folded=1 WHERE job_id=?", (keep, drop)
        )
        return
    for row_id in drop_ids:
        conn.execute(
            "UPDATE OR IGNORE job_source "
            "SET id = (SELECT COALESCE(MAX(id), 0) + 1 FROM job_source), job_id = ?, folded = 1 "
            "WHERE id = ?",
            (keep, row_id),
        )


_CLICK_TIMES = {"user_saved_job": "saved_at", "user_archived_job": "archived_at"}


def _keep_latest_click(conn: sqlite3.Connection, keep: int, drop: int) -> None:
    """A person who saved (or archived) both copies keeps the later time on the kept job
    (HIR-1171). The move below drops the copy's row as already there, which kept the older
    time, and a third copy joined later was then judged against that stale time."""
    tables = {t for t, _ in tables_referencing_job(conn)}
    for table, stamp in _CLICK_TIMES.items():
        if table not in tables:
            continue  # an older schema, before archived jobs (migration 044)
        conn.execute(
            f"UPDATE {table} AS k SET {stamp} = d.{stamp} FROM {table} AS d"
            f" WHERE k.job_id = :keep AND d.job_id = :drop AND d.user_id = k.user_id"
            f" AND d.{stamp} > k.{stamp}",
            {"keep": keep, "drop": drop},
        )


def _one_of_saved_or_archived(conn: sqlite3.Connection, job_id: int) -> None:
    """A person who saved one copy and archived the other now has the kept job in both lists
    (HIR-865). Keep the later of the two, as a click on the site would (archiving removes the
    save, saving removes the archive); the same second keeps the save. Times are all one
    ISO shape (app/invariants.py "account-time-shape"), so they compare as text."""
    tables = {t for t, _ in tables_referencing_job(conn)}
    if not {"user_saved_job", "user_archived_job"} <= tables:
        return  # an older schema, before archived jobs (migration 044)
    both = (
        " FROM user_saved_job s JOIN user_archived_job x"
        " ON x.user_id = s.user_id AND x.job_id = s.job_id WHERE s.job_id = :job"
    )
    conn.execute(
        "DELETE FROM user_saved_job WHERE job_id = :job AND user_id IN"
        f" (SELECT s.user_id{both} AND x.archived_at > s.saved_at)",
        {"job": job_id},
    )
    conn.execute(
        "DELETE FROM user_archived_job WHERE job_id = :job AND user_id IN"
        f" (SELECT x.user_id{both} AND x.archived_at <= s.saved_at)",
        {"job": job_id},
    )


def _resolve(
    url: str | None, stored_title: str, fetch_page
) -> tuple[str | None, str | None, str | None, str]:
    """(company, rule, new_title, note) for one blank-company job. The live page is the
    primary source; the stored title and URL answer when the page is dead or says nothing.
    new_title is set only when a title tail was used as the company."""
    note = ""
    if url:
        try:
            parser = _PageParser()
            parser.feed(fetch_page(url))
            parser.close()
            company, rule = company_from_page(url, parser)
            if company:
                new_title = None
                if rule == "title tail":
                    new_title, _ = split_title_tail(parser.title.strip())
                return company, rule, new_title, note
        except Exception as e:
            note = f"fetch failed: {type(e).__name__}: {str(e)[:80]}"
    # Dead or unhelpful page: the same rules over what is already stored.
    fallback = _PageParser()
    fallback.title = stored_title or ""
    company, rule = company_from_page(url or "", fallback)
    if company:
        new_title = split_title_tail(stored_title.strip())[0] if rule == "title tail" else None
        return company, f"stored {rule}", new_title, note
    return (
        None,
        None,
        None,
        note or "no company on the page, in the stored title, or in the hostname",
    )


def _merge_if_duplicate(
    conn: sqlite3.Connection,
    job_id: int,
    company: str,
    title: str,
    text: str,
    freelance: bool = False,
) -> tuple[int | None, int | None]:
    """(merged_into, absorbed) after folding this job with its duplicate, if it has one."""
    cands = [
        dedup.Candidate(
            r["id"], r["company"], r["title"], r["description_text"], freelance=bool(r["freelance"])
        )
        for r in conn.execute(
            "SELECT id, company, title, description_text, freelance FROM job"
            " WHERE id != ? AND company IS NOT NULL AND duplicate_of IS NULL",
            (job_id,),
        )
    ]
    m = dedup.find_match(company, title, text, cands, freelance=freelance)
    if m is None:
        return None, None
    rows = conn.execute(
        "SELECT id FROM job WHERE id IN (?,?) ORDER BY first_seen, id", (job_id, m.job_id)
    ).fetchall()
    keep, drop = rows[0]["id"], rows[1]["id"]
    merge_jobs(conn, keep, drop)
    return (keep, None) if drop == job_id else (None, drop)


def repair_companies(conn: sqlite3.Connection, fetch_page=fetch_text) -> list[RepairLine]:
    """Repair every blank-company job. Writes but never commits; the caller commits
    (--apply) or rolls back (the default dry run shows the same lines either way)."""
    rows = conn.execute(
        "SELECT id, company, title, description_text, freelance FROM job"
        " WHERE company IS NULL OR trim(company) = ''"
    ).fetchall()
    out: list[RepairLine] = []
    for r in rows:
        src = conn.execute(
            "SELECT url FROM job_source WHERE job_id=? AND url IS NOT NULL"
            " AND url != '' ORDER BY first_seen LIMIT 1",
            (r["id"],),
        ).fetchone()
        url = src["url"] if src else None
        company, rule, new_title, note = _resolve(url, r["title"] or "", fetch_page)
        if company is None:
            out.append(RepairLine(r["id"], r["company"], note=note))
            continue
        title = new_title or r["title"] or ""
        sets = "company=?, title=?, title_key=?"
        params: list[object] = [company, title, dedup.title_key(title)]
        if title != (r["title"] or ""):
            # The job family is a title rule, and the skills were read under the old title:
            # recompute the family and clear the stamp so the job is read again (HIR-208).
            # The old skills stay on the chart until that reading happens.
            sets += ", family=?, extracted_version=NULL"
            params.append(ingest.stored_family(conn, r["id"], title, company))
        params.append(r["id"])
        conn.execute(f"UPDATE job SET {sets} WHERE id=?", params)
        merged_into, absorbed = _merge_if_duplicate(
            conn, r["id"], company, title, r["description_text"], freelance=bool(r["freelance"])
        )
        out.append(RepairLine(r["id"], r["company"], company, rule, merged_into, absorbed, note))
    return out


@dataclass
class DuplicateLine:
    keep: int
    drop: int
    keep_label: str
    drop_label: str

    def line(self) -> str:
        return f"#{self.drop} {self.drop_label} → merged into #{self.keep} {self.keep_label}"


# Jobs the dry runs of 12 and 14 Dec would fold into a different role (HIR-591). Holding one back
# costs at most a duplicate that stays listed; folding a real role hides it. Only the pairs the
# duplicate rules cannot tell apart stay here: since HIR-776 the rules themselves refuse a pair
# whose titles differ in level, kind of role, or an added specialism, team or place (OpenAI's
# eight life-science specialisms, DoorDash, Celonis, Roku, Hudson River Trading, Cohere).
LEAVE_ALONE = frozenset(
    {
        # Dry run of 14 Dec: folds into a different role (HIR-591 comment)
        1246,  # Distyl London office posting -> the US (SF/NY) posting
        1247,  # Figma "The Code Area", design to code (London) -> AI Research team (US)
        1353,  # Mistral Europe Applied AI, customer-facing -> US Applied AI Engineering
        1680,  # Celonis AI & Cloud Integrations (remote) -> AI & SAP Integrations (Berlin etc.)
        2033,  # OpenAI FDE Life Sciences, New York requisition -> the London requisition
        2075,  # Applied London defence/government -> Munich automotive team
        2742,  # KPN call-centre routing team -> TDO team (thin text on 1703; held to be safe)
        # Dry run of 18 Dec (HIR-1090): folds into a different role
        4361,  # BJAK iOS Developer -> Android Developer - AI Finance Agent
    }
)


def merge_open_duplicates(
    conn: sqlite3.Connection, now: str, leave_alone: frozenset[int] = frozenset()
) -> list[DuplicateLine]:
    """Fold every open job that duplicates an older open job into it (HIR-538), and retire
    the copy rather than delete it (HIR-591): its row stays, marked as a duplicate of the
    kept job. Writes but never commits; the caller commits (--apply) or rolls back (the
    dry run).

    Oldest first, so each copy is compared only with the jobs kept before it and goes into
    the oldest of them: merge_jobs keeps the earlier first_seen, which is always the kept
    job here. Closed jobs are left alone: they are not shown, so a copy among them costs
    nothing, and folding them would rewrite history for no one.

    `leave_alone` names jobs a person judged to be a different role from the one the rules
    would fold them into: each is neither folded nor kept as a target, so it stays open and
    nothing is folded into it either."""
    oc, params = open_clause(now)
    rows = conn.execute(
        f"SELECT j.id, j.company, j.title, j.description_text, j.freelance FROM job j"
        f" WHERE {oc} AND j.company IS NOT NULL ORDER BY j.first_seen, j.id",
        params,
    ).fetchall()
    kept: list[dedup.Candidate] = []
    labels: dict[int, str] = {}
    out: list[DuplicateLine] = []
    for r in rows:
        if r["id"] in leave_alone:
            continue
        label = f"{r['company']} · {r['title']}"
        text = clean_posting_text(r["description_text"] or "")
        freelance = bool(r["freelance"])
        m = dedup.find_match(r["company"], r["title"] or "", text, kept, freelance=freelance)
        if m is None:
            kept.append(
                dedup.Candidate(r["id"], r["company"], r["title"] or "", text, freelance=freelance)
            )
            labels[r["id"]] = label
            continue
        merge_jobs(conn, m.job_id, r["id"], retire=True)
        out.append(DuplicateLine(m.job_id, r["id"], labels[m.job_id], label))
    return out


@dataclass
class TitleLine:
    job_id: int
    old: str
    new: str

    def line(self) -> str:
        return f"{self.job_id} · {self.old!r} → {self.new!r}"


def repair_titles(conn: sqlite3.Connection) -> list[TitleLine]:
    """Re-tidy every stored title under today's rule (HIR-540). Writes, never commits; running
    it twice changes nothing the second time, because a tidied title tidies to itself."""
    out = []
    rows = conn.execute(
        "SELECT id, title, location_raw, description_text, company FROM job"
        " WHERE title IS NOT NULL ORDER BY id"
    ).fetchall()
    # Each job's links, which the place rules read as ingest does (HIR-807).
    links: dict[int, list[str]] = {}
    for s in conn.execute(
        "SELECT job_id, url FROM job_source WHERE url IS NOT NULL ORDER BY id"
    ).fetchall():
        links.setdefault(s["job_id"], []).append(s["url"])
    for r in rows:
        new = titles.stored_title(
            r["location_raw"], r["title"], r["description_text"], r["company"], links.get(r["id"])
        )
        if new == r["title"]:
            continue
        conn.execute(
            "UPDATE job SET title=?, title_key=?, family=?, freelance=max(freelance, ?) WHERE id=?",
            (
                new,
                dedup.title_key(new),
                ingest.stored_family(conn, r["id"], new, r["company"]),
                int(titles.is_freelance_title(r["title"])),
                r["id"],
            ),
        )
        out.append(TitleLine(r["id"], r["title"], new))
    return out
