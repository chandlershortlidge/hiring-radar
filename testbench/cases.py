"""Load the bench's cases: one folder per posting under testbench/cases/.

Does: read each folder's three files and check they hang together, so a half-added case
fails here with its name instead of as a confusing browser failure.
  - posting.txt   the posting's text, as the job board would show it
  - case.json     where it is posted (board, company, title, location), what the visitor
                  should see in plain words (`visitor_sees`) and as checkable values (`expect`);
                  `"closes": true` when the board stops listing the posting after the first
                  collection, so the second one leaves it closed (HIR-1240)
  - model.json    the recorded model answers for this posting: `record_skills` (the skill
                  reading) and `record_facts` (the summary-and-facts reading), each in the
                  exact shape the model's tool call has
Does NOT: talk to a board, a model or the database.

Invariants: a case's id is its folder name (and its posting's id on the fake board); every
case says what the visitor should see; a case expected to fail names the open ticket that
will fix it and which checks that bug makes fail today.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path

CASES_DIR = Path(__file__).resolve().parent / "cases"
BOARDS = ("greenhouse", "ashby", "lever")
EXPECT_KEYS = {
    "listed",
    "title",
    "company",
    "cities",
    "track",
    "salary",
    "seniority",
    "language",
    "required",
    "nice_to_have",
    "same_job_as",
    "separate_from",
}
# What the browser suite can find wrong with a job (web/e2e/bench/compare.js names the same).
CHECKS = {
    "listed",
    "read",
    "title",
    "company",
    "cities",
    "track",
    "salary",
    "seniority",
    "language",
    "required",
    "nice_to_have",
    "copies",
    "separate",
}
_TICKET = re.compile(r"^HIR-\d+$")


@dataclass(frozen=True)
class Case:
    id: str
    board: str  # "greenhouse:lumenlabs": the board system and the company's board on it
    company: str
    title: str
    location: str
    text: str
    visitor_sees: str
    expect: dict
    model: dict
    bug: str | None = None  # the ticket whose bug this case would have caught
    expected_to_fail: str | None = None  # the open ticket that will make this case pass
    wrong_today: tuple[str, ...] = ()  # the checks that ticket's bug makes fail, and no others
    remote: bool = False  # the board marks the posting as remote
    closes: bool = False  # the board lists it at the first collection only (HIR-1240)

    @property
    def system(self) -> str:
        return self.board.split(":", 1)[0]

    @property
    def token(self) -> str:
        return self.board.split(":", 1)[1]


class BadCase(ValueError):
    pass


def _load(folder: Path) -> Case:
    try:
        meta = json.loads((folder / "case.json").read_text())
        model = json.loads((folder / "model.json").read_text())
        text = (folder / "posting.txt").read_text().strip()
    except (OSError, json.JSONDecodeError) as e:
        raise BadCase(f"{folder.name}: {e}") from None
    system, _, token = str(meta.get("board", "")).partition(":")
    if system not in BOARDS or not token:
        raise BadCase(f"{folder.name}: board must be <{'|'.join(BOARDS)}>:<token>")
    if not str(meta.get("visitor_sees", "")).strip():
        raise BadCase(f"{folder.name}: visitor_sees is empty; say in plain words what is right")
    expect = meta.get("expect") or {}
    unknown = set(expect) - EXPECT_KEYS
    if unknown or "listed" not in expect:
        raise BadCase(f"{folder.name}: expect needs 'listed' and knows no {sorted(unknown)}")
    for key in ("bug", "expected_to_fail"):
        if meta.get(key) and not _TICKET.match(meta[key]):
            raise BadCase(f"{folder.name}: {key} must be a ticket id like HIR-922")
    if set(model) != {"record_skills", "record_facts"}:
        raise BadCase(f"{folder.name}: model.json needs record_skills and record_facts")
    wrong = tuple(meta.get("wrong_today") or ())
    if bool(meta.get("expected_to_fail")) != bool(wrong) or set(wrong) - CHECKS:
        raise BadCase(
            f"{folder.name}: a case expected to fail names its ticket and what is wrong today"
            f" (wrong_today, from {sorted(CHECKS)}); a case that should pass has neither"
        )
    return Case(
        id=folder.name,
        board=meta["board"],
        company=meta["company"],
        title=meta["title"],
        location=meta["location"],
        text=text,
        visitor_sees=meta["visitor_sees"].strip(),
        expect=expect,
        model=model,
        bug=meta.get("bug"),
        expected_to_fail=meta.get("expected_to_fail"),
        wrong_today=wrong,
        remote=bool(meta.get("remote")),
        closes=bool(meta.get("closes")),
    )


def load_cases(root: Path = CASES_DIR) -> list[Case]:
    cases = [_load(p) for p in sorted(root.iterdir()) if p.is_dir()]
    by_id = {c.id for c in cases}
    for c in cases:
        for key in ("same_job_as", "separate_from"):
            other = c.expect.get(key)
            if other and other not in by_id:
                raise BadCase(f"{c.id}: {key} names {other!r}, which is not a case")
    return cases
