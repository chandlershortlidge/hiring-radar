"""Live sample: how much hidden text the posting cleaner drops, per job system (HIR-1181).

Fetches a sample of the enabled feeds in config/feeds.json, and on every piece of markup a
source turns into text runs two cleaners: this checkout's, and an older one (by default
main's, read with `git show`). Prints, per job system: postings read, postings that lost
hidden text and how many characters, and postings whose text differs between the two.

    uv run python scripts/hidden_text_sample.py                 # against origin/main
    uv run python scripts/hidden_text_sample.py --ref ff2bda85  # against another commit
    uv run python scripts/hidden_text_sample.py --page https://example.com/careers

Network only; touches no database. JSearch is left out: it sends plain text.
"""

import argparse
import collections
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import html_text as new  # noqa: E402
from app.sources import fetch_text, registry  # noqa: E402

SOURCES = ["arbeitnow", "arbeitsagentur", "ashby", "greenhouse", "join", "lever", "startup_jobs"]
CAPS = {"greenhouse": 50, "ashby": 40, "arbeitsagentur": 3}


def _old_cleaner(ref: str):
    code = subprocess.run(
        ["git", "show", f"{ref}:app/html_text.py"], capture_output=True, text=True, check=True
    ).stdout
    path = Path(tempfile.mkdtemp()) / "html_text_old.py"
    path.write_text(code)
    spec = importlib.util.spec_from_file_location("html_text_old", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="origin/main")
    ap.add_argument("--page", action="append", default=[], help="a careers page to add")
    ap.add_argument("--seed", type=int, default=1181)
    args = ap.parse_args()
    old = _old_cleaner(args.ref)
    stats = collections.defaultdict(collections.Counter)
    examples = collections.defaultdict(list)
    current = {"system": ""}

    def both(markup: str, keep_if_all_hidden: bool = True) -> str:
        s = stats[current["system"]]
        old_text, old_drop = old.html_to_text_counted(markup)
        new_text, new_drop = new.html_to_text_counted(markup, keep_if_all_hidden=keep_if_all_hidden)
        s["texts"] += 1
        s["old_posts_dropping"] += bool(old_drop.chars)
        s["old_chars_dropped"] += old_drop.chars
        s["new_posts_dropping"] += bool(new_drop.chars)
        s["new_chars_dropped"] += new_drop.chars
        if old_text != new_text:
            s["texts_that_differ"] += 1
            if len(examples[current["system"]]) < 3:
                examples[current["system"]].append({"old": old_text[:300], "new": new_text[:300]})
        return new_text

    for name in SOURCES:
        __import__(f"app.sources.{name}", fromlist=["x"]).html_to_text = both
    feeds = json.loads(Path("config/feeds.json").read_text())["feeds"]
    by_system = collections.defaultdict(list)
    for f in feeds:
        if f.get("enabled", True) and f["type"] in SOURCES:
            by_system[f["type"]].append(f)
    rnd = random.Random(args.seed)
    for system, fs in sorted(by_system.items()):
        current["system"] = system
        for f in rnd.sample(fs, min(CAPS.get(system, len(fs)), len(fs))):
            stats[system]["feeds"] += 1
            try:
                stats[system]["postings"] += len(registry.fetch(f))
            except Exception as e:  # one dead board must not end the sample
                stats[system]["feed_errors"] += 1
                print(f"feed error {system}: {e!r}"[:200], file=sys.stderr)
    current["system"] = "page by link"
    for url in args.page:
        try:
            both(fetch_text(url))
        except Exception as e:
            print(f"page error {url}: {e!r}"[:200], file=sys.stderr)
    print(json.dumps({"counts": stats, "examples": examples}, indent=1))


if __name__ == "__main__":
    main()
