"""The kept answers of app/response_cache.py (HIR-705): worked out ahead of the first
visitor, handed back at once, and worked out again in the background, never in a
visitor's request, once the database or the clock has moved on."""

import threading
import time

from app.response_cache import ResponseCache, file_fingerprint


class Box:
    """A fake database: a version that changes when it is written, and a call count."""

    def __init__(self):
        self.version = 1
        self.calls = 0
        self.broken = False

    def compute(self, key):
        if self.broken:
            raise RuntimeError("database gone")
        self.calls += 1
        return f"{key}@{self.version}"


def make(box, **kw):
    later = []
    cache = ResponseCache(box.compute, lambda: box.version, spawn=later.append, **kw)
    return cache, later


def run(later):
    while later:
        later.pop(0)()


def test_warm_works_the_answer_out_before_the_first_request():
    box = Box()
    cache, later = make(box)
    cache.warm("k")
    assert box.calls == 0 and len(later) == 1  # in the background, not in the caller
    run(later)
    assert cache.get("k") == "k@1"
    assert cache.get("k") == "k@1"
    assert box.calls == 1


def test_warming_several_keys_works_them_out_one_after_another_on_one_thread():
    # HIR-707: side by side they would share the small server's processor and all come late.
    box, order, later = Box(), [], []

    def compute(key):
        order.append(key)
        return box.compute(key)

    cache = ResponseCache(compute, lambda: box.version, spawn=later.append)
    cache.warm("a", "b", "a", "c")
    assert len(later) == 1 and order == []
    run(later)
    assert order == ["a", "b", "c"]
    assert [cache.get(k) for k in "abc"] == ["a@1", "b@1", "c@1"] and box.calls == 3
    cache.warm("a", "b")  # already kept: nothing to do
    assert later == []


def test_a_cold_key_is_worked_out_in_the_request_once():
    box = Box()
    cache, later = make(box)
    assert cache.get("k") == "k@1"
    assert cache.get("k") == "k@1"
    assert box.calls == 1 and later == []


def test_after_a_write_the_stored_answer_is_served_once_and_refreshed_in_the_background():
    box = Box()
    cache, later = make(box)
    cache.get("k")
    box.version = 2
    assert cache.get("k") == "k@1"  # no visitor waits for the recompute
    assert box.calls == 1 and len(later) == 1
    assert cache.get("k") == "k@1"
    assert len(later) == 1  # one recompute at a time per key
    run(later)
    assert cache.get("k") == "k@2" and box.calls == 2
    assert later == []


def test_an_old_answer_is_refreshed_even_with_no_write():
    box, now = Box(), [0.0]
    cache, later = make(box, max_age=60, clock=lambda: now[0])
    cache.get("k")
    now[0] = 59
    cache.get("k")
    assert later == []
    now[0] = 61
    cache.get("k")
    run(later)
    assert box.calls == 2


def test_a_failed_refresh_keeps_the_stored_answer():
    box = Box()
    cache, later = make(box)
    cache.get("k")
    box.version = 2
    box.broken = True
    cache.get("k")
    run(later)  # prints a warning, raises nothing
    assert cache.get("k") == "k@1"


def test_a_write_during_the_work_leaves_the_answer_stale_not_fresh():
    box = Box()

    def compute(key):
        box.version = 2  # the poller writes while the answer is being worked out
        return "old"

    cache, later = make(Box())
    cache = ResponseCache(compute, lambda: box.version, spawn=later.append)
    cache.get("k")
    cache.get("k")
    assert len(later) == 1


def test_a_second_visitor_waits_for_the_first_answer_rather_than_starting_another():
    started, release, calls = threading.Event(), threading.Event(), []

    def compute(key):
        calls.append(key)
        started.set()
        release.wait(5)
        return "v"

    cache = ResponseCache(compute, lambda: 1)
    out = []
    first = threading.Thread(target=lambda: out.append(cache.get("k")))
    first.start()
    started.wait(5)
    second = threading.Thread(target=lambda: out.append(cache.get("k")))
    second.start()
    release.set()
    first.join(5)
    second.join(5)
    assert out == ["v", "v"] and calls == ["k"]


def test_file_fingerprint_moves_on_a_write_and_ignores_an_empty_log(tmp_path):
    path = tmp_path / "t.db"
    path.write_bytes(b"a")
    before = file_fingerprint(path)
    (tmp_path / "t.db-wal").write_bytes(b"")
    assert file_fingerprint(path) == before  # SQLite opening a connection is not a write
    (tmp_path / "t.db-wal").write_bytes(b"frame")
    assert file_fingerprint(path) != before


# --- exact answers with a memory cap (HIR-801) -----------------------------------------


def test_exact_mode_never_hands_back_an_answer_from_before_a_write():
    box = Box()
    cache, later = make(box, stale_ok=False)
    assert cache.get("k") == "k@1"
    box.version = 2
    assert cache.get("k") == "k@2"  # worked out again in the request, not later
    assert box.calls == 2 and later == []
    assert cache.get("k") == "k@2" and box.calls == 2


def test_exact_mode_works_an_old_answer_out_again_even_with_no_write():
    box, now = Box(), [0.0]
    cache, later = make(box, stale_ok=False, max_age=60, clock=lambda: now[0])
    cache.get("k")
    now[0] = 61
    cache.get("k")
    assert box.calls == 2 and later == []


def test_exact_mode_a_second_visitor_after_a_write_waits_for_the_first_recompute():
    version, started, release, calls = [1], threading.Event(), threading.Event(), []

    def compute(key):
        calls.append(version[0])
        if version[0] == 2:
            started.set()
            release.wait(5)
        return f"v{version[0]}"

    cache = ResponseCache(compute, lambda: version[0], stale_ok=False)
    assert cache.get("k") == "v1"
    version[0] = 2
    out = []
    first = threading.Thread(target=lambda: out.append(cache.get("k")))
    first.start()
    started.wait(5)
    second = threading.Thread(target=lambda: out.append(cache.get("k")))
    second.start()
    release.set()
    first.join(5)
    second.join(5)
    assert out == ["v2", "v2"] and calls == [1, 2]


def test_exact_mode_visitors_waiting_through_a_write_share_the_answer_not_one_recompute_each():
    # HIR-915: each takes 0.3 s in the bug report and the data changes once during it; five
    # visitors 10 ms apart then cost five recomputes one after another, the last waiting 1.5 s.
    version, calls, lock = [1], [], threading.Lock()

    def compute(key):
        with lock:
            calls.append(version[0])
        time.sleep(0.1)
        version[0] += 1  # a collection writes while the answer is being worked out
        time.sleep(0.1)
        return "v"

    cache = ResponseCache(compute, lambda: version[0], stale_ok=False)
    out, threads = [], []
    for _ in range(5):
        t = threading.Thread(target=lambda: out.append(cache.get("k")))
        t.start()
        threads.append(t)
        time.sleep(0.01)
    for t in threads:
        t.join(5)
    assert out == ["v"] * 5
    assert len(calls) <= 2


def test_exact_mode_a_visitor_who_came_after_a_write_is_not_handed_the_answer_from_before_it():
    version, started, release, second_waits = [1], threading.Event(), threading.Event(), []

    def compute(key):
        seen = version[0]
        if seen == 1:
            started.set()
            release.wait(5)
        return f"v{seen}"

    def fingerprint():
        if threading.current_thread().name == "second":
            second_waits.append(version[0])
            release.set()  # the second visitor is now waiting: let the first finish
        return version[0]

    cache = ResponseCache(compute, fingerprint, stale_ok=False)
    out = {}
    first = threading.Thread(target=lambda: out.update(first=cache.get("k")))
    first.start()
    started.wait(5)
    version[0] = 2  # written before the second visitor arrives
    second = threading.Thread(target=lambda: out.update(second=cache.get("k")), name="second")
    second.start()
    first.join(5)
    second.join(5)
    assert second_waits and out == {"first": "v1", "second": "v2"}


def test_past_the_memory_cap_the_answer_asked_for_least_recently_goes_first():
    cache = ResponseCache(
        lambda key: key * 10,
        lambda: 1,
        stale_ok=False,
        max_bytes=25,
        footprint=lambda key, value: len(value),
    )
    cache.get("a")  # 10 bytes
    cache.get("b")  # 20
    cache.get("a")  # asked again: now the most recent
    cache.get("c")  # 30 > 25: b goes, a stays
    calls = []
    cache._compute = lambda key: calls.append(key) or key * 10
    cache.get("a")
    cache.get("c")
    assert calls == []
    cache.get("b")
    assert calls == ["b"]


def test_one_answer_bigger_than_the_cap_is_still_kept():
    cache = ResponseCache(lambda key: "x" * 100, lambda: 1, max_bytes=10)
    assert cache.get("k") == "x" * 100
    assert "k" in cache._entries


def test_a_full_cache_of_small_answers_holds_about_the_cap_in_memory_not_12_times_it():
    # HIR-917: the cap counted only each answer's length. A job search for words nobody
    # uses answers in a few dozen bytes, yet the kept entry (its filters, the bookkeeping)
    # holds some 450, so a cache "full" at 2 MB really held about 28 MB.
    import gc
    import tracemalloc

    from app import queries as q

    cap = 2 * 1024 * 1024
    body = b'{"jobs":[],"total":0,"offset":0}'
    cache = ResponseCache(
        lambda key: bytes(bytearray(body)),  # a fresh object per answer, as the server's are
        lambda: ("v", int("1000000")),  # a fresh version per read, as the database's is
        stale_ok=False,
        max_bytes=cap,
    )
    gc.collect()
    tracemalloc.start()
    try:
        for i in range(60_000):
            cache.get(("jobs", q.Filters(text=f"zzword{i:06d}"), ("newest", 50, 0)))
        gc.collect()
        held, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(cache._entries) < 60_000  # the cap was reached and older answers dropped
    assert held <= cap * 1.1
    assert held >= cap * 0.5  # and the cap is not so cautious it keeps far fewer


def test_aget_returns_fresh_hit_without_dispatching_to_thread(monkeypatch):
    import asyncio

    box = Box()
    cache, _ = make(box, stale_ok=False)
    assert cache.get("k") == "k@1"
    dispatched = []
    real_to_thread = asyncio.to_thread

    async def spy(*a, **k):
        dispatched.append(1)
        return await real_to_thread(*a, **k)

    monkeypatch.setattr(asyncio, "to_thread", spy)
    assert asyncio.run(cache.aget("k")) == "k@1"
    assert dispatched == []
    box.version = 2
    assert asyncio.run(cache.aget("k")) == "k@2"
    assert dispatched == [1]
