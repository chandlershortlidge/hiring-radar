"""HIR-299: the command line and the four scripts that load `.env` find a key that exists
only in the main checkout's `.env` when run from a worktree.

Every test points the loader at a scratch git repo with a worktree, never at this checkout,
so no real key is read. Each variable a test may load is first set and then unset through
monkeypatch, so whatever the loader writes into os.environ is undone afterwards.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app import env

ROOT = Path(__file__).resolve().parent.parent
KEY = "ANTHROPIC_API_KEY"


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def worktree(tmp_path, monkeypatch):
    """A main checkout whose .env holds the key, and a fresh worktree with no .env. The
    shared loader's default root is pointed at the worktree, as if the code ran there."""
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "commit", "-q", "--allow-empty", "-m", "first")
    git(main, "worktree", "add", "-q", str(tmp_path / "ticket"))
    (main / ".env").write_text(f"{KEY}=from-main\n")
    monkeypatch.setenv(KEY, "placeholder")      # recorded, so the teardown restores the original
    monkeypatch.delenv(KEY)
    monkeypatch.setattr(env, "ROOT", tmp_path / "ticket")
    return tmp_path / "ticket"


def fresh(name, path):
    """Execute a script as a new module, so its import-time loading runs again."""
    spec = importlib.util.spec_from_file_location(f"hir299_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- the shared loader, and the order it keeps --------------------------------------

def test_a_key_only_in_the_main_checkouts_env_is_found(worktree):
    env.load_env()
    assert os.environ[KEY] == "from-main"


def test_the_worktrees_own_env_wins_over_the_main_checkouts(worktree):
    (worktree / ".env").write_text(f"{KEY}=from-worktree\n")
    env.load_env()
    assert os.environ[KEY] == "from-worktree"


def test_the_real_environment_wins_over_both_files(worktree, monkeypatch):
    (worktree / ".env").write_text(f"{KEY}=from-worktree\n")
    monkeypatch.setenv(KEY, "from-shell")
    env.load_env()
    assert os.environ[KEY] == "from-shell"


def test_the_main_checkout_reads_only_its_own_env(worktree):
    main = worktree.parent / "main"
    assert env.main_checkout_env(main) is None
    env.load_env(main)
    assert os.environ[KEY] == "from-main"


# --- each entry point uses it -------------------------------------------------------

def test_the_command_line_uses_the_shared_loader_on_its_own_checkout(worktree, monkeypatch):
    seen = []
    monkeypatch.setattr(env, "load_env", lambda root=None: seen.append(root))
    fresh("cli", ROOT / "app" / "__main__.py")
    assert seen == [ROOT]                       # its own checkout; the loader does the rest


def test_run_eval_finds_the_main_checkouts_key(worktree):
    fresh("run_eval", ROOT / "scripts" / "run_eval.py")
    assert os.environ[KEY] == "from-main"


def test_import_legacy_finds_the_main_checkouts_key(worktree):
    fresh("import_legacy", ROOT / "scripts" / "import_legacy.py")
    assert os.environ[KEY] == "from-main"


def test_agent_label_finds_the_main_checkouts_key(worktree, monkeypatch):
    mod = fresh("agent_label", ROOT / "scripts" / "agent_label.py")
    assert KEY not in os.environ                # nothing is loaded at import
    monkeypatch.delenv("HIRING_RADAR_DB", raising=False)
    mod.load_settings()
    assert os.environ[KEY] == "from-main"


def test_label_heldout_production_finds_the_main_checkouts_key(worktree, monkeypatch):
    mod = fresh("heldout", ROOT / "scripts" / "label_heldout_production.py")
    monkeypatch.setattr(sys, "path", list(sys.path))
    mod.load_keys()
    assert os.environ[KEY] == "from-main"
