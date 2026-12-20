"""Test-wide guarantees.

Two of them. No test ever logs in to the server: `check` ends by copying the check log
there (app/send_checks.py, HIR-294), and on a Mac with gcloud a CLI test of `check` would
do it for real, so the switch is off for every test.

And no test ever reaches LangSmith. scripts/run_eval.py and app/__main__.py load `.env` at
import, and in a worktree the main checkout's `.env` after it (app/env.py, HIR-299), so a
developer's real LANGSMITH_API_KEY is in the environment while the suite runs, whichever of
the two files holds it, and app/langsmith_eval.enabled() would say yes — a mocked eval test
then uploads its fixture Goldens and opens an experiment in the real account. That
happened once while HIR-78 was being built. Unsetting the key before every test, after all
imports and so after both files were read, makes the
issue's "no test sends anything to LangSmith" an environment guarantee rather than
something each new test has to remember.

Property tests (HIR-333) get their inputs from Hypothesis, and the profile chosen here says
how. The default, "ci", is derandomized: a fixed seed, so every run and every pull request
tries the same 200 inputs per property and no PR goes red on a bug it did not cause. The
"sweep" profile is the by-hand search for new failures: 2000 random inputs per property,
different every run. Pick it with HYPOTHESIS_PROFILE=sweep (AGENTS.md "Running and
testing"). Neither sets a per-input deadline: a slow CI machine is not a failed property.
"""

import os

import pytest
from hypothesis import settings

settings.register_profile("ci", derandomize=True, max_examples=50, deadline=None)
settings.register_profile("nightly", derandomize=False, max_examples=500, deadline=None)
settings.register_profile("sweep", derandomize=False, max_examples=2000, deadline=None)
_fuzz_profile = (
    "nightly"
    if os.environ.get("HR_FUZZ_PROFILE") == "nightly"
    else os.environ.get("HYPOTHESIS_PROFILE", "ci")
)
settings.load_profile(_fuzz_profile)

LANGSMITH_VARS = (
    "LANGSMITH_API_KEY",
    "LANGSMITH_TRACING",
    "LANGCHAIN_API_KEY",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
)


@pytest.fixture(autouse=True)
def no_langsmith(monkeypatch):
    for var in LANGSMITH_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")


@pytest.fixture(autouse=True)
def own_full_text_dir(monkeypatch, tmp_path_factory):
    """The full-text searches' kept answers and request ledger (HIR-667), never the real ones."""
    monkeypatch.setenv("HIRING_RADAR_FULL_TEXT_DIR", str(tmp_path_factory.mktemp("full-text")))


@pytest.fixture(autouse=True)
def own_mcp_limit_dir(monkeypatch, tmp_path_factory):
    """The MCP rate limit's shared counts (HIR-933), never in the machine's /dev/shm."""
    monkeypatch.setenv("HIRING_RADAR_MCP_LIMIT_DIR", str(tmp_path_factory.mktemp("mcp-limit")))


@pytest.fixture(autouse=True)
def no_sending_checks(monkeypatch):
    monkeypatch.setenv("HIRING_RADAR_SEND_CHECKS", "0")


@pytest.fixture(autouse=True)
def own_langsmith_budget(monkeypatch, tmp_path_factory):
    """The month's LangSmith trace count (HIR-724), never the real one beside data/."""
    path = tmp_path_factory.mktemp("langsmith-budget") / "langsmith-traces.db"
    monkeypatch.setenv("LANGSMITH_BUDGET_FILE", str(path))
