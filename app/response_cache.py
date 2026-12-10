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

Does NOT: decide which requests are worth keeping (app/api.py names them), write
anything, or keep more than one answer per key. A background recompute that fails
leaves the stored answer in place; the next request after it tries again.
"""

import threading
import time
from collections.abc import Callable, Hashable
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
    ):
        self._compute = compute
        self._fingerprint = fingerprint
        self._max_age = max_age
        self._clock = clock
        self._spawn = spawn
        self._lock = threading.Lock()
        self._entries: dict[Hashable, tuple[Any, Hashable, float]] = {}
        self._inflight: dict[Hashable, threading.Event] = {}

    def get(self, key: Hashable) -> Any:
        """The answer for `key`: the stored one when there is one, else worked out now."""
        while True:
            refresh = None
            with self._lock:
                entry = self._entries.get(key)
                if entry is not None:
                    value, made_with, made_at = entry
                    if made_with != self._fingerprint() or self._clock() - made_at > self._max_age:
                        refresh = self._claim(key)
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
                self._entries[key] = (value, made_with, self._clock())
            return value
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            done.set()

    def _fill_quietly(self, key: Hashable, done: threading.Event) -> None:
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
