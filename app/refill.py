"""Work out the answers first-time visitors land on before they ask (HIR-814).

The server keeps each answer once a visitor has asked for it (app/response_cache.py,
HIR-801), and drops it when the job data changes or after 15 minutes. So after each job
update, and for every city and job family nobody had opened yet, the first visitor waited
for a full calculation on a small shared-CPU server; on 14 Dec the site still broke at 40
visitors at once because most clicks were first-time questions.

Does: in one background thread per server process, at the lowest CPU priority, keep the
landing answers worked out: for every live city (and all cities) times every job family
(and all roles), at the page's default filters, the job list's first page, the filter
counts, the skill chart, what's rising and the profile drawer's suggestions, plus the
header's stats. It looks every `check` seconds. After the job data changed it waits until
the data has stopped changing for `settle` seconds (a poll writes for minutes), then works
out what is missing, one answer at a time. An answer within `lead` seconds of its age limit
is worked out again too, so a landing page never goes cold between job updates. While any
visitor read is under way in this process it pauses, and goes on once they are answered.
After a round that worked anything out it prints one line: how many, how long, and the
memory the kept answers take.

Does NOT: decide what is kept or for how long (app/response_cache.py), keep anything a
visitor could not ask for, or work out a filtered view (a level, German, a skill): those
are still worked out on the first click. Each server process keeps its own answers, so each
runs its own refill. HIRING_RADAR_REFILL=0 in the server's environment switches it off.
"""

import os
import sys
import threading
import time
from collections.abc import Callable, Hashable, Sequence

from app import queries as q

CHECK_SECONDS = 20.0  # how often the thread looks for work
SETTLE_SECONDS = 60.0  # the job data must have stood still this long before a round
LEAD_SECONDS = 3 * 60.0  # an answer this close to its age limit is worked out again
QUIET_SECONDS = 0.25  # while visitors are being answered, look again after this
GAP_SECONDS = 0.05  # between two answers, so the processor is never held for long
JOBS_FIRST_PAGE = ("newest", 20, 0)  # the job list a page opens on: sort, limit, offset


def landing_keys(places: Sequence[str], families: Sequence[str]) -> list[tuple]:
    """Pure: the kept-answer keys (app/api.py `answer`) a first-time visitor's page load
    asks for, most visited first. With no city (the home page and a family's own page) the
    page asks for the job list and its counts only; its skill charts are the every-city
    answers worked out at startup (app/api.py KEPT_SKILLS)."""
    keys: list[tuple] = [("stats", None, ())]
    for cities in ((), *((p,) for p in places)):
        for fams in ((), *((f,) for f in families)):
            f = q.Filters(cities=cities, families=fams)
            keys.append(("jobs", f, JOBS_FIRST_PAGE))
            keys.append(("counts", f, ()))
            if cities:
                keys.append(("skills", f, ()))
                # What's rising reads only city, family and requirement (app/api.py).
                keys.append(("rising", q.Filters(cities=cities, families=fams), ()))
                keys.append(("together", f, ()))
    return keys


def lower_priority() -> None:
    """Give the calling thread the lowest CPU priority. On Linux a thread has its own
    priority, so this leaves the visitors' threads alone; elsewhere (a Mac) it would lower
    the whole process, so it does nothing."""
    if sys.platform.startswith("linux"):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)
        except OSError:
            pass


_NEVER = object()


class Refill:
    """`cache` is the ResponseCache the landing answers are kept in; `busy()` is how many
    visitor reads are under way now."""

    def __init__(
        self,
        cache,
        keys: Sequence[Hashable],
        fingerprint: Callable[[], Hashable],
        busy: Callable[[], int],
        *,
        stop: threading.Event | None = None,
        clock: Callable[[], float] = time.monotonic,
        settle: float = SETTLE_SECONDS,
        lead: float = LEAD_SECONDS,
        cap_bytes: int | None = None,
        log: Callable[[str], None] = print,
    ):
        self._cache = cache
        self._keys = list(keys)
        self._fingerprint = fingerprint
        self._busy = busy
        self.stop = stop or threading.Event()
        self._clock = clock
        self._settle = settle
        self._lead = lead
        self._cap = cap_bytes
        self._log = log
        self._seen: Hashable = _NEVER
        self._seen_since = float("-inf")

    def step(self) -> bool:
        """One look: a round when the data has stood still long enough. True if it ran one
        to the end. The first look after startup does not wait."""
        fp = self._fingerprint()
        if fp != self._seen:
            settled = self._seen is _NEVER
            self._seen = fp
            self._seen_since = float("-inf") if settled else self._clock()
        if self._clock() - self._seen_since < self._settle:
            return False
        return self.round()

    def round(self) -> bool:
        """Work out every landing answer that is missing or due, one at a time, pausing
        while visitors are being answered. False when it stopped early: told to stop, or
        the data changed again (the next look waits for it to settle)."""
        started, made, seen = self._clock(), 0, self._fingerprint()
        for key in self._keys:
            while self._busy() > 0:
                if self.stop.wait(QUIET_SECONDS):
                    return False
            if self.stop.is_set() or self._fingerprint() != seen:
                return False
            if self._cache.refill(key, self._lead):
                made += 1
                if self.stop.wait(GAP_SECONDS):
                    return False
        if made:
            mb = self._cache.kept_bytes() / 1024 / 1024
            cap = f" of {self._cap / 1024 / 1024:.0f} MB allowed" if self._cap else ""
            self._log(
                f"kept answers refilled: {made} of {len(self._keys)} landing answers worked out"
                f" in {self._clock() - started:.0f} s; kept answers take {mb:.1f} MB{cap}"
            )
        return True

    def run(self, check: float = CHECK_SECONDS) -> None:
        """The thread's body: look every `check` seconds until told to stop."""
        lower_priority()
        while not self.stop.is_set():
            try:
                self.step()
            except Exception as e:  # noqa: BLE001 — a failed look must not end the thread
                from app import error_reports

                error_reports.report(e, "refilling kept answers")
            self.stop.wait(check)

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run, name="refill-kept-answers", daemon=True)
        t.start()
        return t
