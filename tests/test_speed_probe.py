"""Tests for the site-speed probe (scripts/speed_probe.js) and its workflow (HIR-980).

The probe runs under Node with a fake `playwright` module, so no browser and no network:
the fake page either works, fails at once (a site that can't be reached) or never answers.
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "scripts" / "speed_probe.js"
WORKFLOW = ROOT / ".github" / "workflows" / "speed-probe.yml"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# MODE: ok | unreachable | hang. Each `.rows .row` locator has 2 rows, so a visit opens 1 job.
FAKE_PLAYWRIGHT = r"""
const MODE = process.env.FAKE_MODE;
const never = () => new Promise(() => {});
function page() {
  let jobId = null;
  return {
    async goto() {
      if (MODE === 'unreachable') throw new Error('net::ERR_NAME_NOT_RESOLVED');
      if (MODE === 'hang') return never();
    },
    async waitForSelector() {},
    async waitForLoadState() {},
    async evaluate() { return { ttfb: 100, dcl: 200, load: 300, fcp: 150, jobsApi: 120 }; },
    locator() {
      return {
        async count() { return 2; },
        nth(i) { return { async getAttribute() { jobId = String(i); return jobId; }, async click() {} }; },
      };
    },
    async waitForResponse() { return { status: () => 200 }; },
    async waitForFunction() {},
  };
}
module.exports = {
  chromium: {
    async launch() {
      return { async newContext() { return { async newPage() { return page(); }, async close() {} }; }, async close() {} };
    },
  },
};
"""


@pytest.fixture
def fake_modules(tmp_path):
    d = tmp_path / "node_modules" / "playwright"
    d.mkdir(parents=True)
    (d / "index.js").write_text(FAKE_PLAYWRIGHT)
    return tmp_path / "node_modules"


def run_probe(fake_modules, mode, timeout=30, **env):
    e = {
        **os.environ,
        "NODE_PATH": str(fake_modules),
        "FAKE_MODE": mode,
        "CITIES": "berlin,london",
        "VISITS": "2",
        **env,
    }
    return subprocess.run(
        ["node", str(PROBE)], capture_output=True, text=True, env=e, timeout=timeout
    )


@needs_node
def test_a_run_with_measurements_passes(fake_modules):
    r = run_probe(fake_modules, "ok")
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert sum(x["kind"] == "page" for x in rows) == 4
    assert "0 visits failed." in r.stderr
    assert "No visit succeeded" not in r.stderr


@needs_node
def test_fails_when_no_visit_succeeded_and_still_prints_the_summary(fake_modules):
    r = run_probe(fake_modules, "unreachable")
    assert r.returncode == 1
    assert json.loads(r.stdout) == [
        {"city": c, "kind": "error", "error": "Error: net::ERR_NAME_NOT_RESOLVED"}
        for c in ["berlin", "london", "berlin", "london"]
    ]
    assert "City page: first job on screen" in r.stderr
    assert "4 visits failed." in r.stderr
    assert "No visit succeeded: nothing was measured." in r.stderr


@needs_node
def test_stops_a_visit_that_never_answers_and_prints_what_it_has(fake_modules):
    # The first visit starts inside the limit and hangs; past the limit plus the grace
    # (shortened here from a minute) the probe stops it and prints.
    t0 = time.monotonic()
    r = run_probe(fake_modules, "hang", MAX_MINUTES="0.001", GRACE_SECONDS="0.5")
    assert time.monotonic() - t0 < 20
    assert r.returncode == 1
    assert json.loads(r.stdout) == []
    assert "Stopped after" in r.stderr and "mid-visit" in r.stderr
    assert "No visit succeeded" in r.stderr


@needs_node
def test_starts_no_visit_after_the_time_limit(fake_modules):
    r = run_probe(fake_modules, "ok", MAX_MINUTES="0")
    assert r.returncode == 1
    assert json.loads(r.stdout) == []
    assert "Stopped after 0 minutes: 0 of 4 visits made." in r.stderr


@needs_node
def test_a_cancelled_run_prints_what_it_has(fake_modules):
    e = {**os.environ, "NODE_PATH": str(fake_modules), "FAKE_MODE": "hang"}
    p = subprocess.Popen(
        ["node", str(PROBE)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=e,
    )
    time.sleep(1.5)
    p.terminate()
    out, err = p.communicate(timeout=20)
    assert json.loads(out) == []
    assert "Stopped early (cancelled)" in err
    assert p.returncode == 1


def _workflow():
    return yaml.safe_load(WORKFLOW.read_text())


def test_a_newer_pull_request_run_cancels_the_older_one():
    c = _workflow()["concurrency"]
    assert "github.event.pull_request.number" in c["group"]
    # Runs started by hand get their own group (the run id) and are never cancelled.
    assert "github.run_id" in c["group"]
    assert c["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def test_the_workflow_prints_the_summary_before_failing():
    steps = _workflow()["jobs"]["probe"]["steps"]
    measure = next(s for s in steps if s.get("name") == "Measure")
    script = measure["run"]
    assert "|| rc=$?" in script
    assert script.index("cat summary.txt") < script.index('exit "$rc"')
    assert measure["timeout-minutes"] > 21  # above the probe's own 20 + 1 minute stop
