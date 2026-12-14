"""An answer that is slow to work out and asked for the same way on every visit, kept in
memory so no visitor waits for it (HIR-705).

The profile drawer asks for the whole market's skill counts, every city and every job
ever collected, on every visit. Worked out afresh that took 7 to 20 seconds on the live
server, and the robot visitor, which waits 15, failed on it and rolled a deploy back.

Does: work the answer out ahead of the first visitor (`warm`, at startup, so the visitor
right after a deploy finds it ready); hand the stored answer back at once; once the
database has changed since it was worked out (`fingerprint`), or it is older than
`max_age`, hand the stored answer back once more and work out a new one in the
background. A visitor who arrives while the first answer is still being worked out waits
for that one rather than starting a second.

Two ways of keeping (HIR-801). The one above (`stale_ok=True`, the default) is for the
few answers worked out at startup. With `stale_ok=False` an answer from before the last
database change is never handed back: the first visitor after the change works it out
again, and visitors asking the same while it is being worked out wait for that one. That is
the way every other filtered answer is kept (counts, skills, stats, job lists), so a
visitor never sees a number the uncached site would not show. `max_bytes` caps the memory
those answers take: past it, the answers asked for least recently are dropped first.

Does NOT: decide which requests are worth keeping (app/api.py names them), write
anything, or keep more than one answer per key. A background recompute that fails
leaves the stored answer in place; the next request after it tries again.
"""

import os
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Any

# How old a stored answer may get before it is worked out again, even with no change to
# the database: "open" jobs are counted against the clock, so the clock alone moves them.
MAX_AGE_SECONDS = 15 * 60


def _start_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True).start()


class ResponseCache:
    def __init__(
        self,
        compute: Callable[[Hashable], Any],
        fingerprint: Callable[[], Hashable],
        *,
        max_age: float = MAX_AGE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        spawn: Callable[[Callable[[], None]], None] = _start_thread,
        stale_ok: bool = True,
        max_bytes: int | None = None,
        size: Callable[[Any], int] = len,
    ):
        self._compute = compute
        self._fingerprint = fingerprint
        self._max_age = max_age
        self._clock = clock
        self._spawn = spawn
        self._stale_ok = stale_ok
        self._max_bytes = max_bytes
        self._size = size
        self._bytes = 0
        self._lock = threading.Lock()
        # In the order last asked for, oldest first: what `max_bytes` drops first.
        self._entries: OrderedDict[Hashable, tuple[Any, Hashable, float]] = OrderedDict()
        self._inflight: dict[Hashable, threading.Event] = {}

    def get(self, key: Hashable) -> Any:
        """The answer for `key`: the stored one when there is one, else worked out now."""
        while True:
            refresh = None
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    value, made_with, made_at = entry
                    stale = (
                        made_with != self._fingerprint() or self._clock() - made_at > self._max_age
                    )
                    if stale and not self._stale_ok:
                        self._drop(key)
                        entry = None
                    elif stale:
                        refresh = self._claim(key)
                    if entry is not None:
                        self._entries.move_to_end(key)
                if entry is not None:
                    waiting = None
                else:
                    waiting = self._inflight.get(key)
                    if waiting is None:
                        waiting = self._inflight[key] = threading.Event()
                        break
            if entry is not None:
                if refresh is not None:
                    self._spawn(lambda: self._fill_quietly(key, refresh))
                return value
            # Someone is already working it out: wait for theirs. If theirs failed there is
            # still no entry, and the loop works it out here instead.
            waiting.wait()
        return self._fill(key, waiting)

    def warm(self, *keys: Hashable) -> None:
        """Work the answers for `keys` out in the background, so the first visitor finds
        them: one after another, in the order given, on one thread (HIR-707). Worked out
        side by side they would share the small server's processor and each come later.
        A visitor asking for a key still in the queue waits for it rather than starting it."""
        with self._lock:
            queued = [
                (key, done)
                for key in dict.fromkeys(keys)
                if key not in self._entries and (done := self._claim(key)) is not None
            ]
        if queued:
            self._spawn(lambda: [self._fill_quietly(key, done) for key, done in queued])

    def refill(self, key: Hashable, lead: float = 0.0) -> bool:
        """Work the answer for `key` out now, in the calling thread, unless the stored one is
        still good: made from the current data and more than `lead` seconds from its age
        limit (HIR-814). The stored answer, if any, stays in place and is handed out while
        the new one is worked out. True when an answer was worked out; False when none was
        needed, a visitor is already working it out, or working it out failed (reported, as
        a background refresh is)."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None:
                _, made_with, made_at = entry
                fresh = made_with == self._fingerprint()
                if fresh and self._clock() - made_at <= self._max_age - lead:
                    return False
            done = self._claim(key)
        if done is None:
            return False
        try:
            self._fill(key, done)
        except Exception as e:  # noqa: BLE001 — the next round tries again
            self._report(e)
            return False
        return True

    def kept_bytes(self) -> int:
        """The memory the stored answers take, as `size` counts it (0 with no `max_bytes`)."""
        return self._bytes

    def _drop(self, key: Hashable) -> None:
        # Called with the lock held.
        entry = self._entries.pop(key, None)
        if entry is not None and self._max_bytes is not None:
            self._bytes -= self._size(entry[0])

    def _claim(self, key: Hashable) -> threading.Event | None:
        # Called with the lock held: one recompute per key at a time. None when one is
        # already running.
        if key in self._inflight:
            return None
        done = self._inflight[key] = threading.Event()
        return done

    def _fill(self, key: Hashable, done: threading.Event) -> Any:
        # The fingerprint is read before the work starts: a write that lands during it
        # leaves the stored answer marked stale, never wrongly fresh.
        made_with = self._fingerprint()
        try:
            value = self._compute(key)
            with self._lock:
                self._drop(key)
                self._entries[key] = (value, made_with, self._clock())
                if self._max_bytes is not None:
                    self._bytes += self._size(value)
                    while self._bytes > self._max_bytes and len(self._entries) > 1:
                        self._drop(next(iter(self._entries)))
            return value
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            done.set()

    def _fill_quietly(self, key: Hashable, done: threading.Event) -> None:
        try:
            self._fill(key, done)
        except Exception as e:  # noqa: BLE001 — the stored answer stays; the next request retries
            self._report(e)

    @staticmethod
    def _report(e: Exception) -> None:
        print(f"warning: could not refresh a kept answer: {type(e).__name__}: {e}")
        # It was only printed, and the server's log keeps 14 days: Sentry too (HIR-750).
        from app import error_reports

        error_reports.report(e, "refreshing a kept answer", echo=False)


def file_fingerprint(db_path) -> Hashable:
    """What changes whenever the SQLite database at `db_path` is written: the main file's
    time and size, and the write-ahead log's while it holds anything. An empty log is
    left out, because SQLite creates and removes one as connections open and close."""
    out = []
    for path in (db_path, db_path.with_name(db_path.name + "-wal")):
        try:
            st = path.stat()
        except FileNotFoundError:
            out.append(None)
            continue
        out.append((st.st_mtime_ns, st.st_size) if st.st_size else None)
    return tuple(out)


_local = threading.local()


def data_version(db_path) -> Hashable:
    """The count the database itself moves on every write to the job data the kept answers
    are worked out from (migration 047, HIR-801): a visitor saving a job, a sign-in or a
    logged AI-assistant call leaves it alone, so they no longer empty the kept answers.

    Read on one read-only connection per thread, kept open: asked on every request, a new
    connection each time would cost more than the answer it guards. The file's identity is
    part of the key, so a database put back from a backup is read afresh. On a database
    without the counter (not migrated yet) it falls back to `file_fingerprint`."""
    path = os.fspath(db_path)
    try:
        ident = (path, os.stat(path).st_ino)
    except FileNotFoundError:
        return file_fingerprint(db_path)
    conns = getattr(_local, "conns", None)
    if conns is None:
        conns = _local.conns = {}
    try:
        conn = conns.get(ident)
        if conn is None:
            for key in [k for k in conns if k[0] == path]:
                conns.pop(key).close()
            uri = f"{Path(path).resolve().as_uri()}?mode=ro"
            conn = conns[ident] = sqlite3.connect(uri, uri=True)
        # fetchall, not fetchone: the statement must finish, or it would hold the connection
        # on one moment of the database and the count would stop moving.
        return ("v", conn.execute("SELECT n FROM data_version WHERE id = 1").fetchall()[0][0])
    except (sqlite3.Error, IndexError):
        bad = conns.pop(ident, None)
        if bad is not None:
            bad.close()
        return file_fingerprint(db_path)
