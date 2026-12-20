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
again, and visitors asking the same while it is being worked out wait for that one and are
handed it, unless the database changed before they arrived: then they share one recompute
between them, never one each in turn (HIR-915). That is
the way every other filtered answer is kept (counts, skills, stats, job lists), so a
visitor never sees a number the uncached site would not show. `max_bytes` caps the memory
those answers take: past it, the answers asked for least recently are dropped first. What
counts against it is the memory an answer really holds (`footprint`): the answer, its key
(the filters it was asked with) and the cache's own bookkeeping, not the answer's length
alone. Counting the length alone let a process keep about 12 times the cap in small
answers, each a few dozen bytes long and holding some 450 (HIR-917).

Does NOT: decide which requests are worth keeping (app/api.py names them), write
anything, or keep more than one answer per key. A background recompute that fails
leaves the stored answer in place; the next request after it tries again.
"""

import asyncio
import dataclasses
import os
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Any

# How old a stored answer may get before it is worked out again, even with no change to
# the database: "open" jobs are counted against the clock, so the clock alone moves them.
MAX_AGE_SECONDS = 15 * 60

# What one kept answer costs beyond its key and its value (HIR-917): the entry's tuple, the
# time it was made, the database version it was made with, and its place in the ordered
# dict. Measured at about 200 bytes on CPython 3.12; rounded up, so the cap errs low.
ENTRY_OVERHEAD = 256


def _deep_size(obj: Any, seen: set[int]) -> int:
    """Bytes held by `obj` and what it contains, each object once. A dataclass field left
    at its default is not counted: that value is one shared object, not this key's own."""
    if id(obj) in seen:
        return 0
    seen.add(id(obj))
    n = sys.getsizeof(obj)
    if isinstance(obj, (tuple, list, set, frozenset)):
        n += sum(_deep_size(x, seen) for x in obj)
    elif isinstance(obj, dict):
        n += sum(_deep_size(k, seen) + _deep_size(v, seen) for k, v in obj.items())
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        if hasattr(obj, "__dict__"):
            n += sys.getsizeof(obj.__dict__)
        for field in dataclasses.fields(obj):
            value = getattr(obj, field.name)
            if value is not field.default:
                n += _deep_size(value, seen)
    return n


def footprint(key: Hashable, value: Any) -> int:
    """The memory one kept answer holds: its value, its key and the entry around them."""
    seen: set[int] = set()
    return _deep_size(key, seen) + _deep_size(value, seen) + ENTRY_OVERHEAD


def _start_thread(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True).start()


class _Inflight:
    """One answer being worked out: visitors asking for it meanwhile wait on `done`, then
    take `value` when the work finished (`ok`) and was fresh enough for them (HIR-915)."""

    def __init__(self, seq: int):
        self.done = threading.Event()
        self.seq = seq  # in the order claimed: a later number started after an earlier arrival
        self.made_with: Hashable = None
        self.ok = False
        self.value: Any = None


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
        footprint: Callable[[Hashable, Any], int] = footprint,
    ):
        self._compute = compute
        self._fingerprint = fingerprint
        self._max_age = max_age
        self._clock = clock
        self._spawn = spawn
        self._stale_ok = stale_ok
        self._max_bytes = max_bytes
        self._footprint = footprint
        self._bytes = 0
        self._lock = threading.Lock()
        # In the order last asked for, oldest first: what `max_bytes` drops first. Each entry
        # is (answer, database version, time made, the bytes it counts against `max_bytes`).
        self._entries: OrderedDict[Hashable, tuple[Any, Hashable, float, int]] = OrderedDict()
        self._inflight: dict[Hashable, _Inflight] = {}
        self._seq = 0

    def get_if_fresh(self, key: Hashable) -> tuple[bool, Any]:
        """Fast cache-hit check with `fingerprint()` read outside the lock. Returns
        `(True, value)` on a hit (spawning a background refresh if stale and `stale_ok`),
        or `(False, None)` when the caller should fall through to `get(key)`."""
        fp = self._fingerprint()
        refresh = None
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return False, None
            value, made_with, made_at, _cost = entry
            stale = made_with != fp or self._clock() - made_at > self._max_age
            if stale and not self._stale_ok:
                return False, None
            if stale:
                refresh = self._claim(key)
            self._entries.move_to_end(key)
        if refresh is not None:
            self._spawn(lambda: self._fill_quietly(key, refresh))
        return True, value

    async def aget(self, key: Hashable) -> Any:
        """Async read: returns fresh hits on the event loop without touching the threadpool,
        and offloads misses (or exact-mode refreshes) to a worker thread."""
        hit, value = self.get_if_fresh(key)
        if hit:
            return value
        return await asyncio.to_thread(self.get, key)

    def get(self, key: Hashable) -> Any:
        """The answer for `key`: the stored one when there is one, else worked out now."""
        arrived = None  # (claims made so far, database version) when this visitor first waited
        while True:
            refresh = None
            fp = self._fingerprint()
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    value, made_with, made_at, _cost = entry
                    stale = made_with != fp or self._clock() - made_at > self._max_age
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
                        waiting = self._new_inflight(key)
                        break
                    if arrived is None:
                        arrived = (self._seq, fp)
            if entry is not None:
                if refresh is not None:
                    self._spawn(lambda: self._fill_quietly(key, refresh))
                return value
            # Someone is already working it out: wait for theirs, and take it when it is as
            # new as the database was on arrival, so waiters share one answer rather than
            # each dropping it and working out their own in turn (HIR-915). If theirs failed,
            # or the database had moved on before this visitor came, the loop goes round:
            # the first waiter back claims a recompute and the rest wait for that one.
            waiting.done.wait()
            if waiting.ok and (waiting.seq > arrived[0] or waiting.made_with == arrived[1]):
                return waiting.value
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

    def _drop(self, key: Hashable) -> None:
        # Called with the lock held.
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._bytes -= entry[3]

    def _new_inflight(self, key: Hashable) -> _Inflight:
        # Called with the lock held.
        self._seq += 1
        work = self._inflight[key] = _Inflight(self._seq)
        return work

    def _claim(self, key: Hashable) -> _Inflight | None:
        # Called with the lock held: one recompute per key at a time. None when one is
        # already running.
        if key in self._inflight:
            return None
        return self._new_inflight(key)

    def _fill(self, key: Hashable, done: _Inflight) -> Any:
        # The fingerprint is read before the work starts: a write that lands during it
        # leaves the stored answer marked stale, never wrongly fresh.
        made_with = done.made_with = self._fingerprint()
        try:
            value = self._compute(key)
            done.value, done.ok = value, True
            with self._lock:
                self._drop(key)
                cost = self._footprint(key, value) if self._max_bytes is not None else 0
                self._entries[key] = (value, made_with, self._clock(), cost)
                if self._max_bytes is not None:
                    self._bytes += cost
                    while self._bytes > self._max_bytes and len(self._entries) > 1:
                        self._drop(next(iter(self._entries)))
            return value
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            done.done.set()

    def _fill_quietly(self, key: Hashable, done: _Inflight) -> None:
        try:
            self._fill(key, done)
        except Exception as e:  # noqa: BLE001 — the stored answer stays; the next request retries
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
