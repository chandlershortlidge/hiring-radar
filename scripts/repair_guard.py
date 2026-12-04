"""Check a repair script before the repair workflow sends it to the server (HIR-574).

Called by .github/workflows/repair.yml on the runner, before anything reaches the server.

Does: refuse the request unless the name is a plain `scripts/<name>.py` that exists, has a
dry run (an `--apply` switch whose absence writes nothing), and contains no statement
that deletes stored jobs (`DELETE FROM job`, not `job_place` or another table). A script
that slips past this text check is still caught on the server: deploy/repair-on-vm.sh
applies it to a copy first and refuses it if the copy lost jobs.

Does NOT: run the script, or judge whether the repair is right. The dry run on the ticket
is where that is read.

Exit: 0 fine to send; 2 refused, with the reason on stdout.

    python3 scripts/repair_guard.py untag_non_eu_remote.py
"""

import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
NAME = re.compile(r"^[a-z0-9_]+\.py$")
# DELETE FROM job (quoted or not), but not job_place, job_source, ...
DELETES_JOBS = re.compile(
    r"""DELETE\s+FROM\s+\\?["'`]?job\\?["'`]?(?![A-Za-z0-9_])""", re.IGNORECASE
)
# The workflow's own helpers are not repairs.
NOT_REPAIRS = {"repair_guard.py", "repair_report.py"}


def check(name: str, scripts: Path = SCRIPTS) -> str | None:
    """None when the script may be sent; otherwise the reason it may not, in plain words."""
    if not NAME.match(name):
        return f"'{name}' is not a script name (lowercase letters, digits and _ ending in .py)"
    if name in NOT_REPAIRS:
        return f"{name} is part of the repair workflow, not a repair"
    path = scripts / name
    if not path.is_file() or path.is_symlink():
        return f"there is no scripts/{name} on main"
    text = path.read_text(encoding="utf-8")
    if m := DELETES_JOBS.search(text):
        return (
            f"scripts/{name} deletes stored jobs ({m.group(0)!r}); deleting jobs is "
            "Chandler's call, never this workflow's"
        )
    if "--apply" not in text:
        return f"scripts/{name} has no --apply switch, so it has no dry run to try first"
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: repair_guard.py <script.py>")
        return 2
    reason = check(argv[0])
    if reason:
        print(f"REFUSED: {reason}")
        return 2
    print(f"ok: scripts/{argv[0]} may be sent to the server")
    return 0


if __name__ == "__main__":
    sys.exit(main())
