"""Load test for the live site: simulated visitors replay real visitor clicks (HIR-801).

Does: start simulated visitors in steps (5, 10, 20, ... at once). Each one repeats: pick a
click recorded in the persona walk-throughs (tools/loadtest_actions.json: the reads one
page load, filter click or opened job made), fire that click's requests together as a
browser does, then wait 2-5 s, as a person reading. Half the time the city and job family
in a click are swapped for another real one, so the test does not only ask questions the
server has already answered. The cities and families come from the site's own /api/stats,
so every request is one the site accepts (the first version swapped in a family that does
not exist and counted the refusals as errors).

A "busy, try again" answer (503) is retried once after the wait it names, as the page does
(web/src/api.js); a request counts as an error only if the retry fails too. How many
requests were answered busy is reported on its own.

Per step it reports: when it ran (UTC), requests per second, the share of failed requests,
and the time of a whole click (all its requests back) at the median, the slowest 5% and
the slowest one, plus each endpoint's median and slowest 5%. It stops early once the site
is clearly broken (slowest 5% of clicks over 20 s, or over 20% errors).

Does NOT: write anything (GET only), sign in, or decide whether a result is good enough:
the target is on the ticket.

    uv run python tools/loadtest.py out_dir                       # 5,10,20,40,80,100
    uv run python tools/loadtest.py out_dir --steps 100 --step-seconds 120
    uv run python tools/loadtest.py out_dir --base http://127.0.0.1:8000
"""

import argparse
import asyncio
import json
import random
import re
import time
from pathlib import Path
from urllib.parse import quote_plus

import httpx

ACTIONS = Path(__file__).with_name("loadtest_actions.json")
BASE = "https://hiringradar.app"
USER_AGENT = "hiring-radar-loadtest/2.0"
STOP_P95_MS = 20_000
STOP_ERROR_PCT = 20
RETRY_WAIT_MAX_S = 2.0  # the page's own cap on a "busy" wait


def load_actions(path: Path = ACTIONS) -> list[list[str]]:
    return json.loads(path.read_text())["actions"]


def vary(path: str, cities: list[str], families: list[str], rng: random.Random) -> str:
    """Half the time, swap every city and family in `path` for a random real one."""
    if rng.random() < 0.5:
        city = quote_plus(rng.choice(cities))
        path = re.sub(r"city=[^&]+", lambda _: "city=" + city, path)
        path = re.sub(r"family=[^&]+", lambda _: "family=" + rng.choice(families), path)
    return path


def endpoint(path: str) -> str:
    return re.sub(r"\d+", "N", path.split("?")[0])


def pct(xs: list[float], p: float) -> int | None:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * p))]) if xs else None


def summarize(users, t_start, t_end, requests, clicks, warmup_s=10.0) -> dict:
    """One step's row. `requests`: (start, endpoint, ms, status, was_busy); `clicks`:
    (start, ms, ok). The first `warmup_s` of the step are left out (visitors ramping in)."""
    win = [r for r in requests if r[0] >= t_start + warmup_s]
    acts = [a for a in clicks if a[0] >= t_start + warmup_s]
    errs = [r for r in win if r[3] != 200]
    span = max(1e-9, t_end - t_start - warmup_s)
    return dict(
        users=users,
        utc_start=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t_start)),
        utc_end=time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t_end)),
        req_per_s=round(len(win) / span, 1),
        requests=len(win),
        error_pct=round(100 * len(errs) / max(1, len(win)), 2),
        errors=sorted({str(e[3]) for e in errs}),
        busy_answers=sum(1 for r in win if r[4]),
        click_p50=pct([a[1] for a in acts], 0.5),
        click_p95=pct([a[1] for a in acts], 0.95),
        click_max=pct([a[1] for a in acts], 1.0),
        endpoints={
            k: dict(n=len(v), p50=pct(v, 0.5), p95=pct(v, 0.95))
            for k in sorted({r[1] for r in win})
            for v in [[r[2] for r in win if r[1] == k]]
        },
    )


async def fetch(client: httpx.AsyncClient, path: str) -> tuple[int | str, bool]:
    """GET `path`; on 503, wait as told (at most RETRY_WAIT_MAX_S) and try once more."""
    busy = False
    for attempt in range(2):
        try:
            r = await client.get(path)
            await r.aread()
        except Exception as e:  # noqa: BLE001 — a timeout or reset is the result, not a crash
            return type(e).__name__, busy
        if r.status_code != 503 or attempt:
            return r.status_code, busy
        busy = True
        try:
            wait = float(r.headers.get("retry-after", "1"))
        except ValueError:
            wait = 1.0
        await asyncio.sleep(min(RETRY_WAIT_MAX_S, max(0.0, wait)) * random.uniform(0.5, 1.0))
    return r.status_code, busy


async def visitor(client, stop, actions, cities, families, requests, clicks, rng):
    await asyncio.sleep(rng.random() * 5)
    while not stop.is_set():
        paths = [vary(p, cities, families, rng) for p in rng.choice(actions)]
        t0 = time.time()

        async def one(p):
            s = time.time()
            status, busy = await fetch(client, p)
            requests.append((s, endpoint(p), (time.time() - s) * 1000, status, busy))
            return status == 200

        oks = await asyncio.gather(*(one(p) for p in paths))
        clicks.append((t0, (time.time() - t0) * 1000, all(oks)))
        await asyncio.sleep(rng.uniform(2, 5))


async def run(base: str, out: Path, steps: list[int], step_s: int, seed: int | None) -> list[dict]:
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    actions = load_actions()
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(
        base_url=base, headers={"User-Agent": USER_AGENT}, timeout=60, limits=limits
    ) as client:
        stats = (await client.get("/api/stats")).json()
        cities = sorted(stats["open_by_city"])
        families = sorted(stats["open_by_family"])
        print(f"{len(actions)} recorded clicks; {len(cities)} cities, {len(families)} families")
        stop = asyncio.Event()
        tasks: list[asyncio.Task] = []
        summary, all_requests = [], []
        for users in steps:
            requests, clicks = [], []
            for t in tasks:  # earlier visitors report into this step from now on
                t.cancel()
            tasks = [
                asyncio.create_task(
                    visitor(client, stop, actions, cities, families, requests, clicks, rng)
                )
                for _ in range(users)
            ]
            t_start = time.time()
            await asyncio.sleep(step_s)
            row = summarize(users, t_start, time.time(), requests, clicks)
            all_requests += requests
            summary.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "endpoints"}), flush=True)
            (out / "summary.json").write_text(json.dumps(summary, indent=1))
            if (row["click_p95"] or 0) > STOP_P95_MS or row["error_pct"] > STOP_ERROR_PCT:
                print(f"site broken at {users} visitors; stopping", flush=True)
                break
        stop.set()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    (out / "requests.json").write_text(json.dumps(all_requests))
    return summary


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", type=Path, help="folder for summary.json and requests.json")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--steps", default="5,10,20,40,80,100", help="visitors at once, per step")
    ap.add_argument("--step-seconds", type=int, default=90)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args(argv)
    steps = [int(x) for x in a.steps.split(",")]
    asyncio.run(run(a.base.rstrip("/"), a.out, steps, a.step_seconds, a.seed))


if __name__ == "__main__":
    main()
