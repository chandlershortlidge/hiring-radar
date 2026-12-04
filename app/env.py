"""Where the keys come from: one loader for the command line and the scripts (HIR-299).

Earlier wins: the real environment, then this checkout's `.env`, then the main checkout's.
`.env` is gitignored, so a worktree made for a ticket starts without one; reading the main
checkout's file after the worktree's own is what lets every entry point there find the key
(HIR-127 did it for `python -m app`; HIR-299 for the eval and labelling scripts).

Kept free of other `app` imports so a stand-alone script can use it without pulling in the
extractor.
"""

from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def main_checkout_env(root: Path) -> Path | None:
    """The main checkout's `.env` when `root` is a git worktree, else None. In a worktree
    `.git` is a file naming its git directory, and that directory's `commondir` points at
    the main checkout's `.git`."""
    try:
        gitdir = root / (root / ".git").read_text().split("gitdir:", 1)[1].strip()
        common = (gitdir / (gitdir / "commondir").read_text().strip()).resolve()
    except (OSError, IndexError):
        return None                      # a normal checkout (`.git` is a directory), or no git at all
    return common.parent / ".env"


def load_env(root: Path | None = None) -> None:
    """Load this checkout's `.env`, then the main checkout's when this is a worktree. Neither
    overrides a variable that is already set. `root` defaults to this checkout, read at call
    time so a test can point it at a scratch worktree."""
    root = ROOT if root is None else root
    load_dotenv(root / ".env")
    if (shared := main_checkout_env(root)):
        load_dotenv(shared)
