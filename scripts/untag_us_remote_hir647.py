"""One-off: the HIR-647 cleanup, runnable through the repair workflow (which passes no options).

Runs `untag_non_eu_remote.py` (today's rule, which now reads US ties and a remote posting's
own city, HIR-647) with job 1842 named by hand: Together AI's "Forward Deployed Engineer,
Applied AI", which is San Francisco only ("The US base salary range…"), but whose only US
sign is dollar pay, which the rule does not read.

Does: everything `untag_non_eu_remote.py --ids 1842` does, nothing more. Does NOT delete a
job, touch its skills, or call a model. Undo: as `untag_non_eu_remote.py` says, per job.

    uv run python scripts/untag_us_remote_hir647.py            # dry run
    uv run python scripts/untag_us_remote_hir647.py --apply
"""

import importlib.util
import sys
from pathlib import Path

NAMED = "1842"

_spec = importlib.util.spec_from_file_location(
    "untag_non_eu_remote", Path(__file__).resolve().parent / "untag_non_eu_remote.py"
)
untag_non_eu_remote = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(untag_non_eu_remote)


def main() -> None:
    sys.argv = [sys.argv[0], "--ids", NAMED, *(["--apply"] if "--apply" in sys.argv else [])]
    untag_non_eu_remote.main()


if __name__ == "__main__":
    main()
