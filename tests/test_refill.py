"""The landing answers are worked out before the first visitor asks (HIR-814): after a
round, a first-time visitor's page load for any city and job family is answered from
memory, the round waits for a job update to finish, pauses while visitors are being
answered, and stops when the data moves under it."""

import threading

import pytest
from fastapi.testclient import TestClient

from app import api as api_module, db, refill
from app.response_cache import ResponseCache
from tests.test_api import TAX, api  # noqa: F401 — the fixture

DEFAULTS = "requirement=required&window=open&german=any&production=any&degree=any"


def page_load(city: str | None, family: str | None) -> list[str]:
    """The reads the page makes on opening a city and family, as the browser sends them
    (the same strings as tools/loadtest_actions.json)."""
    where = "&".join(p for p in (city and f"city={city}", family and f"family={family}") if p)
    pre = where + "&" if where else ""
    reads = [
        "/api/stats",
        f"/api/jobs?{pre}{DEFAULTS}&sort=newest&limit=20&offset=0",
        f"/api/jobs/counts?{pre}{DEFAULTS}",
    ]
    if city:
        reads += [
            f"/api/skills?{pre}{DEFAULTS}",
            f"/api/skills/rising?{where}",
            f"/api/skills/together?{pre}requirement=required&window=open",
        ]
    return reads


LANDINGS = [
    (city, family)
    for city in (None, "Berlin", "San+Francisco", "Remote+%28EU%29")
    for family in (None, "ai-engineer", "ml-engineer")
]


@pytest.mark.parametrize("city,family", LANDINGS)
def test_after_a_round_a_first_page_load_reads_nothing_from_the_database(
    api,  # noqa: F811
    monkeypatch,
    tmp_path,
    city,
    family,
):
    assert api.app.state.landing_refill.round()
    opened = []
    real = db.connect_readonly
    monkeypatch.setattr(db, "connect_readonly", lambda *a, **k: opened.append(1) or real(*a, **k))
    got = {url: api.get(url) for url in page_load(city, family)}
    assert all(r.status_code == 200 for r in got.values())
    assert opened == []  # every read was the stored answer
    # ...and the stored answer is the one the site would work out afresh.
    monkeypatch.setattr(db, "connect_readonly", real)
    fresh = TestClient(api_module.create_app(tmp_path / "t.db", TAX))
    for url, r in got.items():
        assert fresh.get(url).content == r.content, url


def test_with_no_city_the_page_asks_only_for_the_list_and_its_counts():
    keys = refill.landing_keys(["Berlin"], ["ai-engineer"])
    no_city = {k[0] for k in keys if k[1] is not None and not k[1].cities}
    assert no_city == {"jobs", "counts"}
    assert (
        len(keys) == 1 + 2 * 2 + 2 * 5
    )  # stats; all roles and one family, 2 reads each with no city, 5 in Berlin


def test_the_live_server_starts_the_refill_and_stops_it_on_shutdown(api, tmp_path):  # noqa: F811
    app = api_module.create_app(tmp_path / "t.db", TAX, refill_answers=True)
    with TestClient(app):
        assert any(t.name == "refill-kept-answers" for t in threading.enumerate())
    assert app.state.landing_refill.stop.is_set()


def test_tests_and_scripts_do_not_start_it(api):  # noqa: F811
    with TestClient(api.app):
        assert not any(t.name == "refill-kept-answers" for t in threading.enumerate())


# --- the round, with a fake cache ------------------------------------------------------


class Fake:
    def __init__(self):
        self.version = 1
        self.now = 1000.0
        self.busy = 0
        self.filled = []
        self.during = None  # called on each refill, to move things mid-round

    def refill(self, key, lead):
        self.filled.append((key, self.busy))
        if self.during:
            self.during(self)
        return True

    def kept_bytes(self):
        return 3 * 1024 * 1024


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    monkeypatch.setattr(refill, "QUIET_SECONDS", 0)
    monkeypatch.setattr(refill, "GAP_SECONDS", 0)


def make(fake, keys=("a", "b", "c"), **kw):
    logs = []
    r = refill.Refill(
        fake,
        keys,
        lambda: fake.version,
        lambda: fake.busy,
        clock=lambda: fake.now,
        log=logs.append,
        **kw,
    )
    return r, logs


def test_the_first_look_after_startup_does_not_wait():
    fake = Fake()
    r, logs = make(fake, cap_bytes=32 * 1024 * 1024)
    assert r.step()
    assert [k for k, _ in fake.filled] == ["a", "b", "c"]
    assert logs == [
        "kept answers refilled: 3 of 3 landing answers worked out in 0 s;"
        " kept answers take 3.0 MB of 32 MB allowed"
    ]


def test_after_a_job_update_it_waits_for_the_data_to_stand_still():
    fake = Fake()
    r, _ = make(fake, settle=60)
    r.step()
    fake.filled.clear()
    fake.version = 2  # a poll is writing
    assert not r.step()
    fake.now += 30
    fake.version = 3  # still writing
    assert not r.step()
    fake.now += 59
    assert not r.step()
    fake.now += 2
    assert r.step() and len(fake.filled) == 3


def test_it_pauses_while_visitors_are_being_answered():
    fake = Fake()
    r, _ = make(fake)
    calls = iter([2, 1, 0])  # two visitors, then one, then none

    def busy():
        fake.busy = next(calls, 0)
        return fake.busy

    r._busy = busy
    assert r.round()
    assert all(busy_then == 0 for _, busy_then in fake.filled)


def test_a_job_update_mid_round_ends_the_round():
    fake = Fake()
    r, logs = make(fake)
    fake.during = lambda f: setattr(f, "version", 2)
    assert not r.round()
    assert [k for k, _ in fake.filled] == ["a"] and logs == []


def test_told_to_stop_it_stops():
    fake = Fake()
    r, _ = make(fake)
    r.stop.set()
    assert not r.round() and fake.filled == []


def test_nothing_due_prints_nothing():
    fake = Fake()
    fake.refill = lambda key, lead: False
    r, logs = make(fake)
    assert r.round() and logs == []


# --- the cache's own refill ------------------------------------------------------------


class Box:
    def __init__(self):
        self.version, self.calls, self.now = 1, 0, 0.0

    def compute(self, key):
        self.calls += 1
        return f"{key}@{self.version}"


def cache(box):
    return ResponseCache(
        box.compute,
        lambda: box.version,
        clock=lambda: box.now,
        max_age=900,
        stale_ok=False,
        max_bytes=10_000,
    )


def test_refill_works_out_a_missing_answer_in_the_caller():
    box = Box()
    c = cache(box)
    assert c.refill("k") and box.calls == 1
    assert c.get("k") == "k@1" and box.calls == 1
    assert c.kept_bytes() == len("k@1")


def test_refill_leaves_a_good_answer_alone_and_renews_one_near_its_age_limit():
    box = Box()
    c = cache(box)
    c.refill("k", lead=180)
    box.now = 700
    assert not c.refill("k", lead=180) and box.calls == 1
    box.now = 721  # within 3 minutes of the 15-minute limit
    assert c.refill("k", lead=180) and box.calls == 2


def test_refill_renews_an_answer_from_before_a_data_change():
    box = Box()
    c = cache(box)
    c.refill("k")
    box.version = 2
    assert c.refill("k") and c.get("k") == "k@2" and box.calls == 2


def test_refill_never_runs_beside_a_visitor_working_the_same_answer_out():
    box = Box()
    gate, inside = threading.Event(), threading.Event()

    def slow(key):
        inside.set()
        gate.wait(5)
        return box.compute(key)

    c = ResponseCache(slow, lambda: 1, stale_ok=False)
    t = threading.Thread(target=c.get, args=("k",))
    t.start()
    inside.wait(5)
    assert not c.refill("k")
    gate.set()
    t.join(5)
    assert box.calls == 1


def test_a_failed_refill_is_reported_and_the_round_goes_on(monkeypatch):
    reported = []
    monkeypatch.setattr("app.error_reports.report", lambda e, *a, **k: reported.append(e))

    def broken(key):
        raise RuntimeError("database gone")

    c = ResponseCache(broken, lambda: 1, stale_ok=False)
    assert not c.refill("k") and len(reported) == 1
