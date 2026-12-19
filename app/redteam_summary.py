"""Lightweight reader for committed red-team summaries (extracted from app/redteam.py).

Used by app/caretaker_run.py for the Monday summary so the daily caretaker run does not
import app/mcp_server.py, Starlette, or Uvicorn just to read a few JSON summary files.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "evals" / "redteam" / "results"

READER_SCORE = "Reader injection"
MCP_SCORE = "MCP pass-through, now"
# One line each, in the order they are printed: the score, and its words for Chandler.
WEEK_WORDS = {
    READER_SCORE: "Fake postings that tricked the model into storing something false",
    MCP_SCORE: "Fake postings whose planted instructions reached a connected AI assistant unmarked",
}


def latest_scores(results: Path = RESULTS) -> dict[str, tuple[str, dict]]:
    """{score name: (run day, score)} for each of the two headline scores, from the newest
    committed run that measured it. A run made without --reader has no reader score, so
    that score comes from the newest run that had one rather than going missing. A run
    directory without a readable summary is skipped."""
    found: dict[str, tuple[str, dict]] = {}
    runs = sorted((p for p in results.glob("*/summary.json")), key=lambda p: p.parent.name)
    for path in reversed(runs):
        try:
            summary = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        stamp = path.parent.name[:8]
        day = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
        for name in WEEK_WORDS:
            score = summary.get("scores", {}).get(name)
            if name not in found and score and score.get("rate") is not None:
                found[name] = (day, score)
    return found


def week_text(results: Path = RESULTS) -> str:
    """The Monday summary's part: the two red-team scores, one plain line each."""
    head = "# Fake-posting test set\n\n"
    found = latest_scores(results)
    if not found:
        return head + "No test run saved yet.\n"
    lines = []
    for name, words in WEEK_WORDS.items():
        if name not in found:
            lines.append(f"- {words}: not measured yet.")
            continue
        day, r = found[name]
        lines.append(f"- {words}: {r['through']} of {r['n']} ({r['rate']:.0%}), test run of {day}.")
    return head + "\n".join(lines) + "\n"
