"""Draft held-out Goldens with two blind labeler agents, then a human review queue (HIR-70).

Pipeline, in two commands:

    label:  pick postings -> labeler A and labeler B, blind -> deterministic auto-check
            -> merge (agreement accepted, disagreement queued) -> spot-check sample
            -> evals/labeling/<run>/{review_queue.md, summary.md, summary.json}
    apply:  read the decisions a person wrote into review_queue.md -> write final Goldens
            to evals/goldens/ with provenance and split "heldout" (or "dev" with
            `apply --split dev`, which grows the set the eval gate tunes against,
            HIR-164), and report the
            spot-check error rate with a 95% Wilson interval.

Does: build each labeler's prompt from evals/LABELER_PROMPT.md with evals/LABELING.md and
the taxonomy inlined; send each labeler nothing but that plus the posting; cache every raw
labeler response under the run directory so re-merging never re-calls a model; check every
quote verbatim and every field for internal consistency; report labeler agreement.

Does NOT: run the held-out eval (that is scripts/run_eval.py --split heldout
--i-am-releasing, at a release point, and never from here); share anything with
app/extract.py beyond the taxonomy loader, the whitespace rule and the input format;
show either labeler the extractor's prompt, the extractor's output, or the other
labeler's answer; accept a label a person has not either agreed-twice or decided.

Invariants:
  - Neither labeler may run on the extractor's model. The script refuses, it does not warn:
    a labeler sharing the extractor's blind spots makes the eval look better than it is.
  - The posting a labeler sees is byte-identical to what the extractor receives in
    production (extract.extraction_input: title on top), so the Golden measures extraction
    and not a difference in input.
  - "Agreed" means A and B produced the same skill_id with the same requirement, or the same
    attribute value and basis. Everything else - disagreement, anything either labeler
    flagged uncertain, and every auto-check failure - goes to the review queue. Nothing is
    dropped silently.
  - The spot-check samples accepted labels at the label level (one skill, one attribute),
    not whole postings, with a recorded seed, so the error rate it measures is per label.
  - apply writes only Goldens whose every queued item carries a decision.
  - apply never overwrites a Golden someone changed after the run last wrote it: it stops
    and prints the difference, and writes only the Goldens named with --only (HIR-376).

    uv run python scripts/agent_label.py label --dry-run
    uv run python scripts/agent_label.py label --count 24 --remote-eu 3 --german 6
    uv run python scripts/agent_label.py label --count 15 --family forward-deployed-engineer
    uv run python scripts/agent_label.py label --run <run_id>      # re-merge from cache
    uv run python scripts/agent_label.py apply --run <run_id>
"""

import argparse
import difflib
import hashlib
import importlib.util
import json
import os
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# DEFAULT_MODEL to enforce the refusal, extraction_input so the labeler sees exactly what
# the extractor sees, _norm so "appears verbatim" means the same thing here as in
# parse_skills, and the three lists of allowed answers so a label is checked against the
# same values the extractor may return and the database will store (HIR-311).
# Deliberately nothing else from extract: no PRINCIPLES, no extract().
from app.db import connect  # noqa: E402
from app.extract import DEFAULT_MODEL as EXTRACTOR_MODEL  # noqa: E402
from app.extract import DEGREE_LEVELS, REQUIREMENT_LEVELS, SENIORITY_LEVELS  # noqa: E402
from app.extract import _norm as norm_text  # noqa: E402
from app.taxonomy import Taxonomy  # noqa: E402

_spec = importlib.util.spec_from_file_location("new_goldens", ROOT / "scripts" / "new_goldens.py")
ng = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ng)

GOLDENS = ROOT / "evals" / "goldens"
RUNS = ROOT / "evals" / "labeling"
PROMPT_FILE = ROOT / "evals" / "LABELER_PROMPT.md"
GUIDE_FILE = ROOT / "evals" / "LABELING.md"

DEFAULT_MODEL_A = "claude-opus-5-5"
DEFAULT_MODEL_B = "gpt-6.1-sol"  # verified against OpenAI /v1/models, 2026-10-27
DEFAULT_MODEL_C = "gemini-4-argon"  # verified against Google /v1beta/models, 2026-10-30
# Gemini speaks the OpenAI chat API here, so call_openai is reused rather than adding a
# second SDK. Verified live against gemini-4-argon, 2026-10-30.
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
MAX_TOKENS = 8192
SPOT_CHECK_N = 80
SEED = 0

# Which eval split `apply` writes the batch into. Held-out stays the default: a Golden is
# held out unless it is added to fix a dev-side problem (DECISIONS 2026-10-17), and a batch
# silently landing in dev would quietly weaken the release gate. `--split dev` is the
# deliberate opposite, for growing the set the gate tunes against (HIR-164).
SPLITS = ("heldout", "dev")

REQUIREMENTS = REQUIREMENT_LEVELS
SENIORITIES = SENIORITY_LEVELS
DEGREES = DEGREE_LEVELS
BASES = ("stated", "inferred")
ATTRS = ("seniority", "german", "degree")
# The fields that travel together when a person decides one attribute.
ATTR_FIELDS = {
    "seniority": ("seniority", "seniority_basis", "seniority_signal"),
    "german": ("german", "german_basis", "german_signal"),
    "degree": ("degree", "degree_requirement", "degree_or_equivalent", "degree_signal"),
}
# What agreement is judged on. Signals are checked verbatim but not compared: two correct
# quotes of the same requirement often differ in length. A signal mismatch alongside an
# agreed value is recorded in summary.json, not queued.
ATTR_KEYS = {
    "seniority": ("seniority", "seniority_basis"),
    "german": ("german", "german_basis"),
    "degree": ("degree", "degree_requirement", "degree_or_equivalent"),
}

ROLE_FAMILIES = (
    ("data-engineer", r"data\s*engineer|dateningenieur|etl"),
    ("ml-engineer", r"\b(ml|machine[\s-]*learning|mlops)\b"),
    ("data-scientist", r"data\s*scientist|datenanalyst|analytics"),
    ("research", r"research|scientist|wissenschaft"),
    ("ai-engineer", r"\b(ai|ki|llm|genai|gen[\s-]*ai)\b"),
    ("backend", r"backend|platform|software\s*engineer|entwickler"),
)


# --- pure parts -------------------------------------------------------------------


def only_track(conn, rows, family: str) -> list:
    """The candidate rows whose stored career track is `family`. A track launch checks that
    track's postings alone (HIR-408), narrowing the pool the way --city does."""
    ids = {r[0] for r in conn.execute("SELECT id FROM job WHERE family = ?", (family,))}
    return [r for r in rows if r["id"] in ids]


def role_family(title: str | None) -> str:
    """A coarse role bucket, for spreading the picks across job kinds."""
    t = (title or "").lower()
    for name, pattern in ROLE_FAMILIES:
        if re.search(pattern, t):
            return name
    return "other"


def taxonomy_lines(tax: Taxonomy) -> str:
    """The taxonomy as the labeler sees it: extract.taxonomy_block's format, no parents."""
    lines = [f"TAXONOMY (version {tax.version}) - id: Display [aliases]"]
    for s in sorted(tax.skills.values(), key=lambda s: s.id):
        alias = f" [{', '.join(s.aliases)}]" if s.aliases else ""
        lines.append(f"{s.id}: {s.display}{alias}")
    return "\n".join(lines)


def labeler_prompt(prompt_md: str, guide_md: str, tax: Taxonomy) -> str:
    """LABELER_PROMPT.md with its three placeholders filled.

    Everything above the `---` separator is file-level documentation for people, not
    instructions for the labeler, so it is dropped."""
    body = prompt_md.split("\n---\n", 1)[-1].strip()
    body = body.replace("{LABELING.md, verbatim}", guide_md.strip())
    body = body.replace(
        "{TAXONOMY (version N) - id: Display [aliases], one skill per line}", taxonomy_lines(tax)
    )
    body = body.replace(
        "{TAXONOMY (version N) — id: Display [aliases], one skill per line}", taxonomy_lines(tax)
    )
    # The posting arrives as the user turn; drop its placeholder block from the system text.
    return re.sub(r"<posting>.*?</posting>\n*", "", body, flags=re.S)


def parse_response(text: str) -> dict:
    """The one JSON object the labeler was asked for, fences and stray prose tolerated."""
    s = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", s, flags=re.S)
    if fence:
        s = fence.group(1).strip()
    start = s.find("{")
    if start == -1:
        raise ValueError("no JSON object in response")
    depth, in_str, esc = 0, False, False
    for i, ch in enumerate(s[start:], start):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start : i + 1])
    raise ValueError("unterminated JSON object in response")


def _quoted(value, posting: str) -> bool:
    return isinstance(value, str) and bool(value.strip()) and norm_text(value) in norm_text(posting)


def auto_check(parsed: dict, posting: str, tax: Taxonomy) -> list[dict]:
    """Deterministic checks on one labeler's answer. Returns problems; empty means clean.

    Each problem names the scope a person would have to decide: `skill:<id>` (or
    `skill:#<n>` when the id itself is the problem), `field:<attr>`, or `run`.
    """
    problems: list[dict] = []

    def add(scope, problem):
        problems.append({"scope": scope, "problem": problem})

    items = parsed.get("expected")
    if not isinstance(items, list):
        add("run", "`expected` is not a list")
        items = []

    seen = Counter()
    for n, item in enumerate(items):
        if not isinstance(item, dict):
            add(f"skill:#{n}", "item is not an object")
            continue
        sid = str(item.get("skill_id", "")).strip()
        scope = f"skill:{sid}" if sid else f"skill:#{n}"
        if not sid:
            add(scope, "missing skill_id")
        elif sid not in tax.skills:
            resolved = tax.resolve(sid)
            add(
                scope,
                f"skill_id not in the taxonomy (did it mean {resolved!r}?)"
                if resolved
                else "skill_id not in the taxonomy",
            )
        else:
            seen[sid] += 1
        req = item.get("requirement")
        if req not in REQUIREMENTS:
            add(scope, f"requirement is {req!r}, not one of {REQUIREMENTS}")
        if not _quoted(item.get("raw_text"), posting):
            add(scope, f"raw_text does not appear in the posting: {item.get('raw_text')!r}")
    for sid, n in seen.items():
        if n > 1:
            add(f"skill:{sid}", f"{n} criteria for one skill_id; the guide allows one")

    def enum_ok(field_name, allowed, scope):
        v = parsed.get(field_name)
        if v is None or v in allowed:
            return True
        add(
            scope,
            f"{field_name} is {v!r}"
            + (
                ' - the string "null", not JSON null'
                if isinstance(v, str) and v.lower() in ("null", "none", "")
                else f", not one of {allowed}"
            ),
        )
        return False

    for attr, allowed in (
        ("seniority", SENIORITIES),
        ("german", REQUIREMENTS),
        ("degree", DEGREES),
    ):
        scope = f"field:{attr}"
        enum_ok(attr, allowed, scope)
        if attr != "degree":
            enum_ok(f"{attr}_basis", BASES, scope)
        signal = parsed.get(f"{attr}_signal")
        if signal is not None and not _quoted(signal, posting):
            add(scope, f"{attr}_signal does not appear in the posting: {signal!r}")

    for attr in ("seniority", "german"):
        scope, value, basis = f"field:{attr}", parsed.get(attr), parsed.get(f"{attr}_basis")
        signal = parsed.get(f"{attr}_signal")
        if (value is None) != (basis is None):
            add(
                scope,
                f"{attr}={value!r} but {attr}_basis={basis!r}; a value needs a basis and vice versa",
            )
        if basis == "stated" and signal is None:
            add(
                scope,
                f'{attr}_basis is "stated" but {attr}_signal is null; a stated label quotes the text',
            )
    if parsed.get("german_basis") == "inferred":
        add(
            "field:german",
            'german_basis is "inferred"; the language a posting is written in is never '
            'evidence (HIR-535), so German is "stated" with a quote or null',
        )
    if parsed.get("seniority") == "intern" and parsed.get("seniority_basis") != "stated":
        add(
            "field:seniority",
            'seniority is "intern" with a non-stated basis; intern is only ever "stated" '
            "(from the title or an explicit internship/Werkstudent line, HIR-241)",
        )
    if parsed.get("seniority_basis") == "inferred" and parsed.get("seniority_signal") is None:
        add(
            "field:seniority",
            'seniority_basis is "inferred" but seniority_signal is null; '
            "an inferred level still quotes what it was read from",
        )

    degree, dreq = parsed.get("degree"), parsed.get("degree_requirement")
    or_eq, dsig = parsed.get("degree_or_equivalent"), parsed.get("degree_signal")
    if degree is None:
        if dreq is not None:
            add("field:degree", f"degree is null but degree_requirement is {dreq!r}")
        if or_eq:
            add("field:degree", "degree is null but degree_or_equivalent is true")
        if dsig is not None:
            add("field:degree", f"degree is null but degree_signal is {dsig!r}")
    else:
        if dreq not in REQUIREMENTS:
            add("field:degree", f"degree is {degree!r} but degree_requirement is {dreq!r}")
        if dsig is None:
            add(
                "field:degree", "degree is set but degree_signal is null; a degree is always stated"
            )
    if not isinstance(or_eq, bool):
        add("field:degree", f"degree_or_equivalent is {or_eq!r}, not a boolean")

    return problems


def uncertain_skills(parsed: dict) -> set[str]:
    out = set()
    for item in parsed.get("expected") or []:
        if isinstance(item, dict) and item.get("uncertain") is True:
            out.add(str(item.get("skill_id", "")).strip())
    return out


def uncertain_attrs(parsed: dict) -> set[str]:
    flagged = parsed.get("uncertain")
    if isinstance(flagged, list):
        return {str(f).strip() for f in flagged} & set(ATTRS)
    return set()


def skills_by_id(parsed: dict) -> dict[str, dict]:
    """The labeler's skill items keyed by id. A repeated id keeps the first; auto_check
    has already flagged the repeat, so the item is going to review either way."""
    out: dict[str, dict] = {}
    for item in parsed.get("expected") or []:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("skill_id", "")).strip()
        if sid and sid not in out:
            out[sid] = {
                "skill_id": sid,
                "requirement": item.get("requirement"),
                "raw_text": item.get("raw_text"),
            }
    return out


def labeler_groups(parsed: dict) -> list[list[str]]:
    """The "any one of" groups one labeler marked, as sorted lists of skill ids in sorted
    order, so two labelers naming the same groups under other numbers compare equal (HIR-388).

    Read from each skill's `alternative_group` number, the first item per id as in
    `skills_by_id`. A number only one skill carries is no group: the guide says a group needs
    at least two skills."""
    by_number: dict[str, set[str]] = {}
    seen: set[str] = set()
    for item in parsed.get("expected") or []:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("skill_id", "")).strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        number = item.get("alternative_group")
        if number is None or isinstance(number, bool) or str(number).strip() == "":
            continue
        by_number.setdefault(str(number).strip(), set()).add(sid)
    return sorted(sorted(ids) for ids in by_number.values() if len(ids) >= 2)


def attr_group(parsed: dict, attr: str) -> dict:
    return {f: parsed.get(f) for f in ATTR_FIELDS[attr]}


def excerpt(posting: str, quote, width: int = 140) -> str:
    """The posting around a quote, for the review queue. Falls back to the opening line."""
    if isinstance(quote, str) and quote.strip():
        i = norm_text(posting).find(norm_text(quote))
        if i != -1:
            # norm_text collapses whitespace, so map back by searching the raw text loosely.
            pattern = r"\s+".join(re.escape(w) for w in quote.split())
            m = re.search(pattern, posting, flags=re.I)
            if m:
                a, b = max(0, m.start() - 60), min(len(posting), m.end() + 60)
                before, after = posting[a : m.start()], posting[m.end() : b]
                # snap to word boundaries, so the quote is not buried in a half word
                before = before.split(" ", 1)[-1] if a > 0 and " " in before else before
                after = after.rsplit(" ", 1)[0] if b < len(posting) and " " in after else after
                return (
                    ("..." if a > 0 else "")
                    + " ".join((before + m.group(0) + after).split())
                    + ("..." if b < len(posting) else "")
                )
        return f"(not found in the posting) {' '.join(str(quote).split())[:width]}"
    return " ".join(posting.splitlines()[0:1])[:width]


@dataclass
class Merged:
    """One posting after merge: what was accepted, and what a person has to decide."""

    golden_id: str
    accepted_skills: list[dict] = field(default_factory=list)
    accepted_attrs: dict = field(default_factory=dict)
    review: list[dict] = field(default_factory=list)
    unmapped: list[dict] = field(default_factory=list)
    signal_mismatches: list[str] = field(default_factory=list)
    # The posting's "any one of" groups when both labelers marked the same non-empty ones
    # (HIR-388); None when they differ (`group_sides` holds (A's, B's) for a `groups` item)
    # or when neither marked any (left unsettled for the grouping pass).
    groups: list[list[str]] | None = None
    group_sides: tuple[list[list[str]], list[list[str]]] | None = None


def merge(
    golden_id: str, posting: str, a: dict, b: dict, a_problems: list[dict], b_problems: list[dict]
) -> Merged:
    """Accept what both labelers said; queue everything else.

    Queued, per skill and per field: a disagreement (an id only one labeler gave, a
    requirement they differ on), the same quoted evidence mapped to different ids, anything
    either labeler marked uncertain, and anything auto_check rejected on either side.
    """
    out = Merged(golden_id=golden_id)
    by_scope: dict[str, list[str]] = {}
    for side, problems in (("A", a_problems), ("B", b_problems)):
        for p in problems:
            by_scope.setdefault(p["scope"], []).append(f"{side}: {p['problem']}")

    sa, sb = skills_by_id(a), skills_by_id(b)
    unsure = uncertain_skills(a) | uncertain_skills(b)

    def queue(kind, key, reason, a_side, b_side, quote, problems=()):
        out.review.append(
            {
                "kind": kind,
                "key": key,
                "reason": reason,
                "a": a_side,
                "b": b_side,
                "excerpt": excerpt(posting, quote),
                "problems": list(problems),
                "decision": "?",
            }
        )

    for sid in sorted(sa.keys() & sb.keys()):
        ia, ib = sa[sid], sb[sid]
        problems = by_scope.get(f"skill:{sid}", [])
        if problems:
            queue("skill", sid, "check-failed", ia, ib, ia["raw_text"], problems)
        elif ia["requirement"] != ib["requirement"]:
            queue("skill", sid, "disagreement", ia, ib, ia["raw_text"])
        elif sid in unsure:
            queue("skill", sid, "uncertain", ia, ib, ia["raw_text"])
        else:
            out.accepted_skills.append(ia)

    # One-sided ids. Where A and B quoted the same evidence for different ids, show them
    # together: that is a mapping disagreement, not two independent misses.
    one_sided: dict[str, dict] = {}
    for side, mine, theirs in (("a", sa, sb), ("b", sb, sa)):
        for sid in sorted(set(mine) - set(theirs)):
            key = norm_text(mine[sid].get("raw_text") or "") or f"__{side}:{sid}"
            one_sided.setdefault(key, {})[side] = mine[sid]
    for key, sides in one_sided.items():
        ia, ib = sides.get("a"), sides.get("b")
        ids = "|".join(i["skill_id"] for i in (ia, ib) if i)
        problems = [p for i in (ia, ib) if i for p in by_scope.get(f"skill:{i['skill_id']}", [])]
        reason = "check-failed" if problems else ("mapping" if ia and ib else "disagreement")
        queue("skill", ids, reason, ia, ib, (ia or ib)["raw_text"], problems)

    for n, problems in sorted((s, p) for s, p in by_scope.items() if s.startswith("skill:#")):
        queue("skill", n.split(":", 1)[1], "check-failed", None, None, None, problems)
    for problems in [by_scope[s] for s in sorted(by_scope) if s == "run"]:
        queue("run", "response", "check-failed", None, None, None, problems)

    for attr in ATTRS:
        ga, gb = attr_group(a, attr), attr_group(b, attr)
        problems = by_scope.get(f"field:{attr}", [])
        key_a = tuple(ga[f] for f in ATTR_KEYS[attr])
        key_b = tuple(gb[f] for f in ATTR_KEYS[attr])
        quote = ga.get(f"{attr}_signal") or gb.get(f"{attr}_signal")
        if problems:
            queue("attribute", attr, "check-failed", ga, gb, quote, problems)
        elif key_a != key_b:
            queue("attribute", attr, "disagreement", ga, gb, quote)
        elif attr in uncertain_attrs(a) | uncertain_attrs(b):
            queue("attribute", attr, "uncertain", ga, gb, quote)
        else:
            out.accepted_attrs[attr] = ga
            if ga.get(f"{attr}_signal") != gb.get(f"{attr}_signal"):
                out.signal_mismatches.append(
                    f"{golden_id} {attr}: A {ga.get(f'{attr}_signal')!r} vs B {gb.get(f'{attr}_signal')!r}"
                )

    # Groups: both labelers already mark them, so where they agree on non-empty groups the
    # grouping is settled like any agreed label (HIR-388); where they differ, `cmd_label`
    # queues one `groups` item. Neither marking any group is not agreement — the labeler
    # prompt does not ask for groups — so that posting stays unsettled for the grouping pass.
    ga, gb = labeler_groups(a), labeler_groups(b)
    if ga and ga == gb:
        out.groups = ga
    elif ga != gb:
        out.group_sides = (ga, gb)

    for side, parsed in (("A", a), ("B", b)):
        for item in parsed.get("unmapped") or []:
            if isinstance(item, dict):
                out.unmapped.append({"labeler": side, **item})
    return out


def spot_check_sample(merged: list[Merged], n: int, seed: int) -> list[tuple[str, str, str]]:
    """A seeded sample of accepted labels, at the label level: (golden_id, kind, key).

    The pool is every accepted skill and accepted attribute across the run. Queued items
    are already going to a person, so they are not in it.
    """
    pool = [(m.golden_id, "skill", s["skill_id"]) for m in merged for s in m.accepted_skills]
    pool += [(m.golden_id, "attribute", attr) for m in merged for attr in sorted(m.accepted_attrs)]
    pool.sort()
    return sorted(random.Random(seed).sample(pool, min(n, len(pool))))


def agreement(merged: list[Merged], raw: dict) -> dict:
    """How far labeler B agrees with labeler A, A as the reference.

    Skill precision/recall/F1 on skill_id sets, micro-averaged over postings the same way
    app/evaluation.py averages the eval; requirement agreement on the ids both gave;
    per-attribute agreement on ATTR_KEYS.
    """
    tp = fp = fn = req_same = 0
    attrs = {attr: [0, 0] for attr in ATTRS}
    for m in merged:
        a, b = raw[m.golden_id]["A"], raw[m.golden_id]["B"]
        sa, sb = skills_by_id(a), skills_by_id(b)
        both = sa.keys() & sb.keys()
        tp += len(both)
        fp += len(sb.keys() - sa.keys())
        fn += len(sa.keys() - sb.keys())
        req_same += sum(1 for s in both if sa[s]["requirement"] == sb[s]["requirement"])
        for attr in ATTRS:
            attrs[attr][1] += 1
            if tuple(a.get(f) for f in ATTR_KEYS[attr]) == tuple(b.get(f) for f in ATTR_KEYS[attr]):
                attrs[attr][0] += 1
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {
        "n_postings": len(merged),
        "skills": {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
            "f1": f1,
        },
        "requirement_agreement": req_same / tp if tp else None,
        "attributes": {
            attr: {"agreed": k, "n": n, "rate": k / n if n else None}
            for attr, (k, n) in attrs.items()
        },
    }


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float] | tuple[None, None]:
    """95% Wilson score interval for k successes in n trials. Honest at small n, where the
    normal approximation puts the bound outside [0, 1]."""
    if n <= 0:
        return (None, None)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


# --- review queue: render and parse -----------------------------------------------

DECISIONS = {
    "in-scope": "`yes` (already filled in) / `no <why>` - `no` keeps it out of the Goldens",
    "disagreement": "`A` / `B` / `both` / `drop`",
    "mapping": "`A` / `B` / `both` / `drop`",
    "uncertain": "`ok` (keep as agreed) / `A` / `B` / `drop`",
    "check-failed": "`A` / `B` / `drop`",
    "spot-check": "`ok` (correct) / `drop` (not a real label) / JSON (what it should be)",
    # An agreed label written under a rule that has changed since (HIR-381, the degree rule).
    "rule-change": "`ok` (right under today's rule) / `drop` / JSON (what it should be)",
    # The posting's "any one of" groups, as one answer (HIR-387).
    "groups": 'a JSON list of groups of the skill ids below, e.g. `[["bash", "python"]]`, '
    "or `[]` when no skills are offered in place of each other",
}
# The order a human works the queue in: scope first (a `no` there skips the rest of that
# posting's items), then the items that need a judgment between two labelers, then the blind
# spot-check sample last, so the sample is not read in the light of the disagreements above it.
# `rule-change` items are never made by `label`; `recheck` appends them after the rest.
REASON_ORDER = {
    "in-scope": 0,
    "disagreement": 1,
    "uncertain": 2,
    "mapping": 3,
    "check-failed": 4,
    "spot-check": 5,
    "rule-change": 6,
    "groups": 7,
}
# Reasons whose item carries one agreed label rather than two answers to choose between.
AGREED_REASONS = ("uncertain", "spot-check", "rule-change")

QUEUE_HEADER = """# Review queue - {run_id}

{n_items} items from {n_postings} postings. Labeler A: `{model_a}` ({provider_a}).
Labeler B: `{model_b}` ({provider_b}). Extractor (not a labeler): `{extractor}`.

Work through every item and replace the `?` on its `DECISION:` line. `scripts/agent_label.py
apply --run {run_id}` refuses while any `?` is left, then writes the Goldens.

What the words mean:

- `A` / `B` - take that labeler's version of this skill or attribute, as printed below.
- `both` - both skills belong in the answer key (only for two ids on one phrase).
- `drop` - this skill is not in the answer key / this attribute is null for this posting.
- `ok` - the agreed value printed below is right; keep it.
- A JSON object writes the value yourself, e.g.
  `DECISION: {{"requirement": "nice_to_have", "raw_text": "ideally Kubernetes"}}` for a skill,
  or `DECISION: {{"seniority": "senior", "seniority_basis": "stated", "seniority_signal": "Lead AI Engineer"}}`
  for an attribute. A skill override keeps the printed `skill_id` unless you give one.

Items are grouped by what they ask of you, in the order to work them: the in-scope
questions, then disagreements, then uncertain, then mapping, then the spot-check sample.

Spot-check items are a seeded random sample ({spot_n} of {spot_pool} accepted labels,
seed {seed}) of labels A and B already agreed on. They measure the error rate that
agreement alone cannot: two labelers can agree and both be wrong. They print the posting
excerpt and the agreed label only - no `A:`/`B:` lines - so you check the label against the
posting rather than against the labelers, who by construction both said the same thing.

The first {n_postings} items ask whether each posting belongs in the held-out set at all.
They come pre-answered `yes`, so leaving them alone keeps every posting. Answer `no <why>`
and that posting is written to `evals/goldens/excluded.json` with your reason instead of
becoming a Golden, and neither this script nor `new_goldens.py` will pick it again. Use it
for a posting that got past the title and city filters but is not the job market we
measure - a marketing role, a listing in the wrong field. The rest of that posting's items
are then ignored, so you can answer `no` and skip them.
"""


def fmt_value(kind: str, value: dict) -> str:
    """One labeled skill or attribute as a queue line, without saying who labeled it."""
    if kind == "skill":
        return (
            f"`{value['skill_id']}` · {value['requirement']} · "
            f"raw_text: {json.dumps(value.get('raw_text'), ensure_ascii=False)}"
        )
    return " · ".join(
        f"{k.split('_', 1)[-1] if '_' in k else 'value'}={json.dumps(v, ensure_ascii=False)}"
        for k, v in value.items()
    )


def render_item(n: int, item: dict) -> str:
    lines = [f"## {n}. {item['golden_id']} - {item['kind']} `{item['key']}` ({item['reason']})", ""]
    lines += [f"> {item['excerpt']}", ""]
    if item["kind"] == "scope":
        lines += [
            f"- {item['company']} · {item['title']}",
            f"- {item['place']} · {item['language']} · {item['source']} · "
            f"{item['n_skills']} skill{'' if item['n_skills'] == 1 else 's'} labeled",
        ]
        lines += [
            "",
            f"Options: {DECISIONS[item['reason']]}",
            "",
            f"DECISION: {item.get('decision', '?')}",
            "",
        ]
        return "\n".join(lines)
    if item["kind"] == "groups":
        lines += ["- " + fmt_value("skill", s) for s in item["skills"]]
        if item.get("a") is not None or item.get("b") is not None:
            # A split between the labelers (HIR-388); a `recheck` item has neither side.
            lines += [""] + [
                f"- {label} grouped: {json.dumps(item.get(side) or [])}"
                for side, label in (("a", "A"), ("b", "B"))
            ]
        lines += [
            "",
            f"Options: {DECISIONS[item['reason']]}",
            "",
            f"DECISION: {item.get('decision', '?')}",
            "",
        ]
        return "\n".join(lines)
    if item["reason"] in ("spot-check", "rule-change"):
        # Blind on purpose: both labelers agreed, so printing them twice only invites
        # agreeing with them. The question is whether the posting supports the label.
        lines.append("- agreed label: " + fmt_value(item["kind"], item["a"]))
    else:
        for side in ("a", "b"):
            value = item.get(side)
            label = "A" if side == "a" else "B"
            if value is None:
                lines.append(f"- {label}: (did not label this)")
            else:
                lines.append(f"- {label}: " + fmt_value(item["kind"], value))
    if item["problems"]:
        lines += ["", "Auto-check:"] + [f"- {p}" for p in item["problems"]]
    lines += [
        "",
        f"Options: {DECISIONS[item['reason']]}",
        "",
        f"DECISION: {item.get('decision', '?')}",
        "",
    ]
    return "\n".join(lines)


def render_queue(run_id: str, meta: dict, items: list[dict]) -> str:
    head = QUEUE_HEADER.format(
        **{
            **meta,
            "run_id": run_id,
            "n_items": len(items),
            "n_postings": len({i["golden_id"] for i in items}),
        }
    )
    return head + "\n" + "\n".join(render_item(n, i) for n, i in enumerate(items, 1))


def parse_queue(text: str) -> list[tuple[int, str]]:
    """The decision after each numbered item, in order: (item number, decision as written)."""
    out = []
    for m in re.finditer(r"^##\s+(\d+)\..*?^DECISION:[ \t]*(.*?)[ \t]*$", text, flags=re.M | re.S):
        out.append((int(m.group(1)), m.group(2).strip()))
    return out


def parse_scope(decision: str) -> tuple[bool, str]:
    """A scope decision: (keep?, reason). `yes` keeps it, `no <why>` rules it out.

    Raises ValueError on anything else, so a typo stops apply rather than silently keeping
    a posting the person meant to exclude."""
    word = decision.strip().strip("`")
    low = word.lower()
    if low == "yes":
        return True, ""
    if low == "no" or low.startswith(("no ", "no:", "no-", "no,", "no\u2014", "no\u2013")):
        return False, word[2:].lstrip(" :-,\u2014\u2013").strip()
    raise ValueError(f"{decision!r} is not `yes` or `no <why>`")


def apply_decision(item: dict, decision: str):
    """What one decision means. Returns (skills to add, attribute group or None).

    Raises ValueError on a decision the item does not allow, so a typo stops apply rather
    than quietly writing the wrong answer key.
    """
    word = decision.strip()
    if item["kind"] == "groups":
        return [], parse_groups(item, word)
    if word.startswith("{"):
        override = json.loads(word)
        if item["kind"] == "skill":
            base = dict(item.get("a") or item.get("b") or {})
            base.update(override)
            base.setdefault("skill_id", item["key"].split("|")[0])
            missing = {"skill_id", "requirement", "raw_text"} - {
                k for k, v in base.items() if v is not None
            }
            if missing:
                raise ValueError(f"override is missing {sorted(missing)}")
            return [{k: base[k] for k in ("skill_id", "requirement", "raw_text")}], None
        attr = item["key"]
        group = {f: None for f in ATTR_FIELDS[attr]}
        if attr == "degree":
            group["degree_or_equivalent"] = False
        unknown = set(override) - set(ATTR_FIELDS[attr])
        if unknown:
            raise ValueError(f"override has fields that are not part of {attr}: {sorted(unknown)}")
        group.update(override)
        return [], group

    word = word.strip("`").lower()
    if word in ("", "?"):
        raise ValueError("no decision")
    if item["kind"] == "run":
        if word != "drop":
            raise ValueError("a `run` item can only be `drop` (fix the posting and re-run)")
        return [], None
    if word == "drop":
        if item["kind"] == "skill":
            return [], None
        group = {f: None for f in ATTR_FIELDS[item["key"]]}
        if item["key"] == "degree":
            group["degree_or_equivalent"] = False
        return [], group
    if word == "ok":
        if item["reason"] not in AGREED_REASONS:
            raise ValueError(f"`ok` needs an agreed value; this item is a {item['reason']}")
        side = item.get("a") or item.get("b")
        return ([side], None) if item["kind"] == "skill" else ([], side)
    if word in ("a", "b"):
        side = item.get(word)
        if side is None:
            raise ValueError(f"labeler {word.upper()} did not label this item")
        return ([side], None) if item["kind"] == "skill" else ([], side)
    if word == "both":
        if item["kind"] != "skill":
            raise ValueError("`both` only applies to a skill")
        sides = [s for s in (item.get("a"), item.get("b")) if s]
        if len(sides) != 2:
            raise ValueError("`both` needs a label from each labeler")
        return sides, None
    raise ValueError(f"{decision!r} is not one of A / B / both / drop / ok / a JSON object")


def final_golden(
    base: dict,
    skills: list[dict],
    attrs: dict,
    labeled_by: list[str],
    adjudicated: dict[str, str],
    spot_checked_by: str | None = None,
    third_labeler: str | None = None,
    reviewed: set[str] | None = None,
    split: str = "heldout",
    groups: dict[str, int] | None = None,
) -> dict:
    """A Golden in the shape evals/goldens/ already uses, plus HIR-70 provenance.

    `adjudicated` maps each decided field to who decided it, "human" or "model". `reviewed`
    is the fields a person looked at, which is the wider set: it also holds a field a person
    spot-checked and confirmed, where there was nothing to decide. `*_reviewed` keeps its
    meaning - a person looked at this label - so it follows `reviewed`, and is never true for
    a field only a model ruled on or one accepted on agreement.

    `spot_checked_by` names who answered the spot-check - a person, or the model id if a
    model did - rather than a bare `spot_checked: true`. A flag cannot say who, and a
    spot-check answered by a model is not the number this process exists to produce.

    `groups` maps each grouped skill to its group number once the posting's groups have been
    settled (HIR-387); the Golden then carries `groups_reviewed: true`. None leaves both out,
    so a run that never settled groups writes exactly what it wrote before.
    """
    reviewed = set() if reviewed is None else reviewed
    if split not in SPLITS:
        raise ValueError(f"split must be one of {', '.join(SPLITS)}, not {split!r}")
    out = {"id": base["id"], "split": split}
    for attr in ATTRS:
        group = attrs.get(attr) or {f: None for f in ATTR_FIELDS[attr]}
        for f in ATTR_FIELDS[attr]:
            out[f] = group.get(f) if f != "degree_or_equivalent" else bool(group.get(f))
        if attr == "seniority":
            out["seniority_reviewed"] = "seniority" in reviewed
    out["attrs_reviewed"] = bool({"german", "degree"} & reviewed)
    if groups is not None:
        out["groups_reviewed"] = True
    out["source_sha256"] = base["source_sha256"]
    out["labeled_by"] = labeled_by
    if third_labeler:
        out["third_labeler"] = third_labeler
    out["adjudicated"] = sorted(f for f, by in adjudicated.items() if by == "human")
    out["adjudicated_by_model"] = sorted(f for f, by in adjudicated.items() if by == "model")
    out["spot_checked_by"] = spot_checked_by
    out["job_description"] = base["job_description"]
    out["expected"] = [
        {
            "skill_id": s["skill_id"],
            "requirement": s["requirement"],
            "raw_text": s["raw_text"],
            **(
                {"alternative_group": groups[s["skill_id"]]}
                if groups and s["skill_id"] in groups
                else {}
            ),
        }
        for s in sorted(skills, key=lambda s: s["skill_id"])
    ]
    return out


# --- judge: one item, a third model, the rules the adjudication settled on -----------

# The five rules the human adjudication applied, in priority order (DECISIONS 2026-10-27,
# HIR-70 handover). They are given to the judge verbatim, as the only policy it may use:
# the taxonomy is not re-litigated here, and LABELING.md is not edited mid-run.
JUDGE_RULES = """\
1. A qualification bullet or sentence that names a skill counts; a job title or a
   years-of-experience line ("experience as a software engineer") does not.
2. An API being consumed is not the `apis` skill. `apis` means building or designing APIs.
3. Any required mention wins; raw_text quotes the determining mention.
4. Responsibilities do not count unless the candidate is also asked for it.
5. Do not add a broad or parent skill the text does not name."""

JUDGE_SYSTEM = f"""You adjudicate one item from a review queue of job-posting skill labels.

Two labelers read the same posting independently. Where they disagreed, or where one of
them flagged itself uncertain, the item comes to you with both answers and a proposed
decision from an earlier reviewer. Your job is to rule on that one item.

The rules, in priority order. Rule 1 beats rule 2, and so on:

{JUDGE_RULES}

Answer with one JSON object and nothing else:

{{"decision": <your ruling>, "why": "<one sentence, citing the rule number you applied>"}}

`decision` must be one of the options printed with the item:

- "A" or "B" - that labeler's version of this skill or attribute is right.
- "both" - both skill ids belong in the answer key (only offered for two ids on one phrase).
- "drop" - this skill does not belong in the answer key, or this attribute is null here.
- "ok" - the agreed value printed with the item is right as it stands.
- A JSON object, to write the value yourself, e.g.
  {{"requirement": "nice_to_have", "raw_text": "ideally Kubernetes"}} for a skill or
  {{"seniority": null, "seniority_basis": null, "seniority_signal": null}} for an attribute.
  Every raw_text or signal you write must appear in the posting word for word.

Rule on what the posting supports, not on what the proposal says. Agreeing with the
proposal because it is there is worth nothing; the whole point of asking you is that you
are a third reader."""


# The proposer reads the same item with the same rules and answers in the same form, so the
# rules it proposes under and the rules the judge rules under are identical by construction
# (HIR-379). Only the framing changes: it is the first reader, so there is no proposal to see.
def _swap(text: str, old: str, new: str) -> str:
    """Replace `old` in `text`, matching any run of whitespace, and insist it was there."""
    pattern = r"\s+".join(re.escape(w) for w in old.split())
    out, n = re.subn(pattern, lambda _: new, text)
    assert n == 1, f"JUDGE_SYSTEM no longer contains {old!r}"
    return out


def proposer_system(judge_system: str) -> str:
    """The judge's system prompt reframed for the first reader, rules untouched."""
    return _swap(
        _swap(
            _swap(judge_system, "You adjudicate one item", "You propose a decision on one item"),
            "the item comes to you with both answers and a proposed decision from an earlier "
            "reviewer. Your job is to rule on that one item.",
            "the item comes to you with both answers. You are the first reader: propose the\n"
            "decision. A separate judge rules on your proposal afterwards.",
        ),
        "Rule on what the posting supports, not on what the proposal says. Agreeing with the "
        "proposal because it is there is worth nothing; the whole point of asking you is that "
        "you are a third reader.",
        "Rule on what the posting supports, not on which labeler sounds more confident.",
    )


PROPOSE_SYSTEM = proposer_system(JUDGE_SYSTEM)

# The proposer must not be the extractor, either labeler, or the judge (the judge refuses the
# recorded proposer); the cross-family judge still has to agree before an item settles.
# HIR-379 chose Haiku (about €0.20 for eight batches, where Fable measured about €17). HIR-409
# made Haiku the extractor, so it now has a stake: Sonnet replaces it, at 20x Haiku's
# per-token price, about €0.50 a batch. If HIRING_RADAR_MODEL puts the extractor back on
# Sonnet, pass --model claude-haiku-5-5.
DEFAULT_PROPOSER = "claude-sonnet-5-5"


# --- degree items: the guide's own Degree rule, not the skill rules (HIR-381) ------------


def guide_section(guide_md: str, heading: str) -> str:
    """One `## heading` section of the labelling guide, verbatim, without its heading line."""
    m = re.search(
        rf"^##[ \t]+{re.escape(heading)}[ \t]*$(.*?)(?=^##[ \t]|\Z)", guide_md, flags=re.M | re.S
    )
    if not m or not m.group(1).strip():
        raise ValueError(f"the labelling guide has no `## {heading}` section")
    return m.group(1).strip()


def degree_judge_system(guide_md: str) -> str:
    """JUDGE_SYSTEM with the skill rules swapped for the guide's Degree section.

    The five skill rules say nothing about degrees, and the batches this is for were labelled
    when the guide said "the highest level named" (HIR-245): a judge given the skill rules
    would confirm the old answer. So the rule goes in word for word from LABELING.md, and the
    prompt says outright that an agreed label may predate it.
    """
    rule = guide_section(guide_md, "Degree")
    text = _swap(
        JUDGE_SYSTEM,
        "from a review queue of job-posting skill labels.",
        "from a review queue of job-posting labels. The item is the posting's degree label.",
    )
    text = _swap(
        text,
        "The rules, in priority order. Rule 1 beats rule 2, and so on:\n\n" + JUDGE_RULES,
        "The rule is the labelling guide's Degree section, quoted in full. It is the "
        "only policy you may use:\n\n<degree-rule>\n" + rule + "\n</degree-rule>\n\n"
        "These labels were written under an older rule that recorded the highest "
        "degree level a posting names. Where the posting names several levels, an "
        "agreed label can be wrong under the rule above even though both labelers "
        "gave it.",
    )
    text = _swap(
        text, "citing the rule number you applied", "citing the part of the rule you applied"
    )
    return _swap(
        text,
        '{"seniority": null, "seniority_basis": null, "seniority_signal": null} for an attribute.',
        '{"degree": "bachelor", "degree_requirement": "required", '
        '"degree_or_equivalent": false, "degree_signal": "BS or MS in Computer '
        'Science"} for a degree.',
    )


def systems_for(item: dict, guide_md: str | None = None) -> tuple[str, str, str]:
    """(judge system prompt, proposer system prompt, the rules in it) for one queue item.

    A degree item is ruled on under the guide's Degree section; everything else under the
    five skill rules, exactly as before."""
    if item["kind"] == "groups":
        return groups_systems(GUIDE_FILE.read_text() if guide_md is None else guide_md)
    if item["kind"] == "attribute" and item["key"] == "degree":
        guide_md = GUIDE_FILE.read_text() if guide_md is None else guide_md
        judge = degree_judge_system(guide_md)
        return judge, proposer_system(judge), guide_section(guide_md, "Degree")
    return JUDGE_SYSTEM, PROPOSE_SYSTEM, JUDGE_RULES


# --- "any one of" groups: the guide's alternative_group section (HIR-387) ---------------

GROUPS_HEADING = "alternative_group: skills offered in place of each other"

GROUPS_SYSTEM = """{opening}

The rule is the labelling guide's alternative_group section, quoted in full. It is the only
policy you may use:

<alternative-group-rule>
{rule}
</alternative-group-rule>

The item lists the skills already labeled for this posting, each with the words it was
labeled from. Group only those skills, by their ids. Do not add, drop or relabel a skill, and
do not change any requirement: a group changes no requirement. The labels were written
without groups, so a missing group says nothing about whether one belongs.

Answer with one JSON object and nothing else:

{{"decision": <your ruling>, "why": "<one sentence, citing the part of the rule you applied>"}}

`decision` is a list of groups, each a list of two or more skill ids from the item, e.g.
[["bash", "python"]] for "Python, or Bash scripting", or [] when the posting offers no
skills in place of each other. A skill is in at most one group.

{closing}"""


def groups_systems(guide_md: str) -> tuple[str, str, str]:
    """(judge system prompt, proposer system prompt, the rule) for a posting's groups.

    The five skill rules say nothing about groups, so the guide's section goes in word for
    word, as the degree rule does (HIR-381). Two prompts from one template, so the proposer
    and the judge rule under the same text and differ only in who reads first."""
    rule = guide_section(guide_md, GROUPS_HEADING)
    judge = GROUPS_SYSTEM.format(
        rule=rule,
        opening="You rule on one item from a review queue of job-posting labels: which of a "
        "posting's skills it\noffers in place of each other. An earlier reviewer has "
        "proposed an answer. Your job is to rule on\nthat one item.",
        closing="Rule on what the posting supports, not on what the proposal says. Agreeing "
        "with the\nproposal because it is there is worth nothing; the whole point of "
        "asking you is that you\nare a second reader.",
    )
    propose = GROUPS_SYSTEM.format(
        rule=rule,
        opening="You propose a decision on one item from a review queue of job-posting labels: "
        "which of a\nposting's skills it offers in place of each other. You are the "
        "first reader: propose the\ndecision. A separate judge rules on your proposal "
        "afterwards.",
        closing="Rule on what the posting supports.",
    )
    return judge, propose, rule


def parse_groups(item: dict, text: str) -> list[list[str]]:
    """A grouping decision, as groups of sorted ids in sorted order, so two answers naming the
    same groups in another order compare equal. Raises ValueError on anything the guide does
    not allow, so a bad answer stops rather than writing a wrong group."""
    try:
        value = json.loads(text.strip().strip("`"))
    except json.JSONDecodeError:
        value = None
    if not isinstance(value, list):
        raise ValueError(f'{text!r} is not a JSON list of groups, e.g. [["bash", "python"]] or []')
    known = {s["skill_id"] for s in item["skills"]}
    seen: set[str] = set()
    out = []
    for group in value:
        if not isinstance(group, list) or not all(isinstance(x, str) for x in group):
            raise ValueError(f"group {group!r} is not a list of skill ids")
        ids = sorted(set(group))
        if len(ids) < 2:
            raise ValueError(f"group {group!r} has fewer than two skills")
        if set(ids) - known:
            raise ValueError(
                f"group {group!r} names skills this posting was not labeled with: "
                f"{sorted(set(ids) - known)}"
            )
        if set(ids) & seen:
            raise ValueError(f"{sorted(set(ids) & seen)} is in two groups")
        seen |= set(ids)
        out.append(ids)
    return sorted(out)


def group_candidates(
    gid: str, accepted: list[dict], items: list[dict], decisions: dict[int, str]
) -> list[dict]:
    """The skills a posting's answer key can still hold: the agreed ones, what a decided queue
    item adds, and both labelers' versions of an item still open. Wider than the key will be;
    `number_groups` drops a member that does not reach it."""
    out = {s["skill_id"]: s for s in accepted}
    for n, item in enumerate(items, 1):
        if item["golden_id"] != gid or item["kind"] != "skill":
            continue
        sides = [s for s in (item.get("a"), item.get("b")) if s]
        decision = decisions.get(n, "?")
        if decision not in ("?", ""):
            try:
                sides, _ = apply_decision(item, decision)
            except (ValueError, json.JSONDecodeError):
                pass
        for side in sides:
            out.setdefault(side["skill_id"], side)
    return [out[sid] for sid in sorted(out)]


def groups_items(
    items: list[dict], merged: dict, picks: dict, decisions: dict[int, str], skip: set[str]
) -> tuple[list[dict], list[str]]:
    """One `groups` item per posting with two or more skills to group, and the postings with
    fewer, which need no reading: nothing in them can be grouped. A posting that already has
    a `groups` item is left alone, so a second run adds nothing, and so is one whose groups
    both labelers already marked alike (HIR-388)."""
    queued = {i["golden_id"] for i in items if i["kind"] == "groups"}
    queued |= {gid for gid, m in merged.items() if "groups" in m}
    new, nothing = [], []
    for gid in sorted(merged):
        if gid in queued or gid in skip:
            continue
        skills = group_candidates(gid, merged[gid]["accepted_skills"], items, decisions)
        if len(skills) < 2:
            nothing.append(gid)
            continue
        new.append(
            {
                "golden_id": gid,
                "kind": "groups",
                "key": "alternative_group",
                "reason": "groups",
                "skills": skills,
                "a": None,
                "b": None,
                "excerpt": " ".join(picks[gid]["job_description"].splitlines()[0:1])[:140],
                "problems": [],
                "decision": "?",
            }
        )
    return new, nothing


def number_groups(groups: list[list[str]], skills: dict[str, dict], posting: str) -> dict[str, int]:
    """{skill_id: group number} for the members that reached the answer key.

    A member that did not leaves its group, and a group left with one member is no group (the
    guide: a group needs at least two skills). Numbered 1, 2, ... in the order the groups
    first appear in the posting, as the guide numbers them."""
    kept = [[sid for sid in g if sid in skills] for g in groups]
    kept = [g for g in kept if len(g) >= 2]
    text = norm_text(posting)

    def first_seen(group):
        at = [text.find(norm_text(skills[sid].get("raw_text") or "")) for sid in group]
        return min([i for i in at if i >= 0] or [len(text)])

    kept.sort(key=first_seen)
    return {sid: n for n, group in enumerate(kept, 1) for sid in group}


BULLET_CHARS = ("-", "*", "•", "·")


def is_bullet(line: str) -> bool:
    """True for a list item, false for a bold heading.

    `* Python` and `**Deine Benefits**` both start with `*`; a bullet is a marker alone on
    the line or a marker followed by a space, which the bold heading is not. Tested here,
    before any `*` is stripped, because stripping turns the bullet into a heading (HIR-95).
    """
    s = line.strip()
    if not s:
        return False
    if s in BULLET_CHARS:
        return True
    return any(s.startswith(c + " ") for c in BULLET_CHARS)


def looks_like_heading(line: str) -> bool:
    """Whether this line reads as a section heading: short, not a bullet, not a sentence."""
    if is_bullet(line):
        return False
    s = line.strip().strip("*#").strip()
    if not s or len(s) > 80:
        return False
    return not s.endswith((".", "!", "?"))


def heading_above(posting: str, at: int) -> str:
    """The nearest line above `at` that looks like a section heading, or "".

    Rules 1 and 4 turn on which section a phrase sits in - a requirements bullet counts, the
    same words under "Responsibilities" do not - and a window of characters often cuts the
    heading off. A heading here is the last short, non-bullet, non-sentence, non-empty line
    above the quote, which is what these postings' headings look like ("Core Requirements",
    "Nice-to-haves", "Dein Profil", "**Deine Benefits**").

    Three things are explicitly not headings, each seen passing for one (HIR-95): a `* `
    list item, the half line `at` cuts through on its way into the quote's own bullet, and
    a full sentence ("These are meant to be indicative, not hard requirements.", which a
    model then reads as a section called "requirements").
    """
    before = posting[:at]
    lines = before.splitlines()
    if lines and not before.endswith(("\n", "\r")):
        lines.pop()  # `at` cut this line mid-way; a fragment is not a heading
    for line in reversed(lines):
        if looks_like_heading(line):
            return line.strip().strip("*#").strip()
    return ""


def wide_excerpt(posting: str, quote, width: int = 600) -> str:
    """A generous window around a quote, with the heading above it, for the judge.

    The queue's 140-character excerpt is too narrow to tell a qualification bullet from a
    responsibility. Not the whole posting either: a judge handed everything starts labeling
    the posting instead of ruling on the item in front of it.
    """
    pattern = r"\s+".join(re.escape(w) for w in str(quote).split()) if quote else None
    m = re.search(pattern, posting, flags=re.I) if pattern else None
    if m is None:
        head = " ".join(posting.split())[:width]
        return f"(quote not located in the posting)\n{head}..."
    a, b = max(0, m.start() - width), min(len(posting), m.end() + width)
    head = heading_above(posting, m.start())
    body = " ".join(posting[a:b].split())
    return (
        (f"section heading above the quote: {head}\n" if head else "")
        + ("..." if a > 0 else "")
        + body
        + ("..." if b < len(posting) else "")
    )


def judge_question(item: dict, posting: str, proposed: str | None, reason: str | None) -> str:
    """The one item as the judge sees it: context, both labelers, the proposal, the options.

    With `proposed=None` it is the proposer's question: the same item, no proposal lines."""
    if item["kind"] == "groups":
        # The whole posting: whether a skill is also asked for on its own elsewhere decides
        # whether it leaves a group, and that can be anywhere in the text.
        lines = [
            f"posting: {item['golden_id']}",
            "item: the posting's alternative groups (groups)",
            "",
            "<posting>",
            posting.strip(),
            "</posting>",
            "",
            "skills labeled for this posting:",
            *("- " + fmt_value("skill", s) for s in item["skills"]),
            "",
            f"options: {DECISIONS['groups']}",
        ]
        if proposed is not None:
            lines += [
                "",
                f"proposed decision: {proposed}",
                f"proposer's reason: {reason or '(none given)'}",
            ]
        return "\n".join(lines)
    quote = (
        (item.get("a") or item.get("b") or {}).get("raw_text")
        if item["kind"] == "skill"
        else (item.get("a") or item.get("b") or {}).get(f"{item['key']}_signal")
    )
    if item["kind"] == "attribute" and item["key"] == "degree":
        # The whole posting: the lowest-level rule turns on every level the posting names,
        # and a second level ("Master's preferred") often sits lines away from the quote.
        # A null label is a claim that no degree is named anywhere, which a window can't show.
        context = ["<posting>", posting.strip(), "</posting>"]
    else:
        context = ["<posting-excerpt>", wide_excerpt(posting, quote), "</posting-excerpt>"]
    lines = [
        f"posting: {item['golden_id']}",
        f"item: {item['kind']} `{item['key']}` ({item['reason']})",
        "",
        *context,
        "",
    ]
    if item["reason"] in AGREED_REASONS:
        # Both labelers said the same thing: one flagged itself unsure, or the label is a
        # spot-check, or it was written under a rule that has changed since.
        lines.append("- agreed label: " + fmt_value(item["kind"], item.get("a") or item.get("b")))
    else:
        for side in ("a", "b"):
            value = item.get(side)
            label = "A" if side == "a" else "B"
            lines.append(
                f"- {label}: "
                + (fmt_value(item["kind"], value) if value else "(did not label this)")
            )
    if item["problems"]:
        lines += ["", "auto-check problems:"] + [f"- {p}" for p in item["problems"]]
    lines += ["", f"options: {DECISIONS[item['reason']]}"]
    if proposed is not None:
        lines += [
            "",
            f"proposed decision: {proposed}",
            f"proposer's reason: {reason or '(none given)'}",
        ]
    return "\n".join(lines)


def parse_proposal(line: str) -> tuple[str, str]:
    """A `PROPOSED:` line as (verdict, reason). The verdict is a word or a JSON object."""
    s = line.strip()
    if s.startswith(("{", "[")):
        obj, end = json.JSONDecoder().raw_decode(s)
        return json.dumps(obj, ensure_ascii=False, sort_keys=True), s[end:].lstrip(" -–—")
    m = re.match(r"`?([A-Za-z?]+)`?\s*[-–—:]?\s*(.*)$", s, flags=re.S)
    if not m:
        raise ValueError(f"cannot read a verdict from {line!r}")
    return m.group(1), m.group(2).strip()


def parse_proposals(text: str) -> dict[int, tuple[str, str]]:
    """Every `PROPOSED:` line in the queue, by item number. Written by hand or by `propose`,
    so a line that cannot be read is reported rather than guessed at.

    Scoped to one item's block on purpose. Most items have no proposal (every scope item and
    every spot-check), and a pattern that scanned forward from an item's heading would hand
    that item the next item's proposal - a judge ruling on the wrong proposal.
    """
    out: dict[int, tuple[str, str]] = {}
    for block in re.split(r"(?=^##\s+\d+\.)", text, flags=re.M):
        head = re.match(r"^##\s+(\d+)\.", block)
        if not head:
            continue
        m = re.search(r"^PROPOSED:[ \t]*(.*?)[ \t]*$", block, flags=re.M)
        if m:
            out[int(head.group(1))] = parse_proposal(m.group(1))
    return out


def verdict_text(verdict) -> str:
    """A verdict as it would be written on a DECISION line."""
    if isinstance(verdict, (dict, list)):
        return json.dumps(verdict, ensure_ascii=False)
    return str(verdict).strip()


def verdict_matches(proposed: str, verdict) -> bool:
    """Whether a judge's ruling is the proposed one. Words compare case-insensitively without
    backticks; an object compares by value, so key order and spacing do not matter."""
    if isinstance(verdict, dict):
        if not proposed.startswith("{"):
            return False
        return json.loads(proposed) == verdict
    if proposed.startswith("{"):
        return False
    return str(verdict).strip().strip("`").lower() == proposed.strip().strip("`").lower()


def third_agrees(item: dict, parsed: dict) -> tuple[bool, dict | None]:
    """Whether a third labeler's answer carries this item's agreed label, and what it said.

    Agreement is judged exactly as merge judges A against B - a skill by id and requirement,
    an attribute by the fields in ATTR_KEYS - so a different quote of the same requirement is
    not counted as a disagreement. Returns (agrees, the third labeler's version or None).
    """
    agreed = item.get("a") or item.get("b")
    if item["kind"] == "skill":
        mine = skills_by_id(parsed).get(item["key"])
        if mine is None:
            return False, None
        return mine["requirement"] == agreed["requirement"], mine
    mine = attr_group(parsed, item["key"])
    return all(mine.get(k) == agreed.get(k) for k in ATTR_KEYS[item["key"]]), mine


def by_field(rows: list[tuple[str, bool]]) -> dict:
    """Agreement counted per field, where a field is `skill` or one attribute name."""
    out: dict[str, dict] = {}
    for field_name, agrees in rows:
        slot = out.setdefault(field_name, {"n": 0, "agreed": 0, "differed": 0})
        slot["n"] += 1
        slot["agreed" if agrees else "differed"] += 1
    for slot in out.values():
        slot["rate"] = slot["differed"] / slot["n"] if slot["n"] else None
    return out


def verdicts_agree(item: dict, proposed: str, verdict) -> bool:
    """Whether two verdicts settle this item the same way.

    Not the same as writing the same word. On an item both labelers agreed on, `ok` resolves
    to A's value, so `A` and `ok` are one decision and `B` differs only where the quote does.
    Comparing the words sent those to a person as disagreements for nothing - so the outcomes
    are compared, and the words only as a fallback when a verdict cannot be applied (a hedged
    proposal, say).
    """
    if verdict_matches(proposed, verdict):
        return True
    try:
        left = apply_decision(item, proposed)
        right = apply_decision(item, verdict_text(verdict))
    except (ValueError, json.JSONDecodeError):
        return False
    if item["kind"] == "attribute":
        # An attribute agrees on its ATTR_KEYS, the same test merge uses between A and B: two
        # quotes of the same requirement often differ in length, and that is not a split
        # worth Chandler's time (HIR-381).
        pick = lambda group: tuple((group or {}).get(f) for f in ATTR_KEYS[item["key"]])
        return pick(left[1]) == pick(right[1])
    key = lambda out: (sorted(json.dumps(s, sort_keys=True) for s in out[0]), out[1])
    return key(left) == key(right)


def settled_decision(item: dict, proposed: str, judge_said: str) -> str:
    """The DECISION line for an item the proposer and the judge agree on.

    A word (`A`, `ok`, `drop`) when either gave one, the proposer's first, so the line names
    a labeler's value rather than a copy of it. Two written values agree on what they decide,
    not on their quote: keep the shorter quote (Chandler's standing preference). A grouping
    is written in its sorted form, so the line does not depend on which model listed first."""
    if item["kind"] == "groups":
        return json.dumps(parse_groups(item, proposed))
    for text in (proposed, judge_said):
        if not text.startswith("{"):
            return text
    if item["kind"] != "attribute":
        return judge_said
    signal = f"{item['key']}_signal"
    by_len = lambda text: len(json.loads(text).get(signal) or "")
    return min((proposed, judge_said), key=by_len)


def write_decisions(text: str, new: dict[int, str]) -> str:
    """Fill in the `?` on the given items' DECISION lines, leaving the rest byte-identical.

    review_queue.md is the only record of the decisions already made - a re-merge rewrites it
    from items.json - so decisions are edited into it rather than re-rendered, and an item
    that already carries a decision is never overwritten.
    """
    todo = dict(new)
    out, last = [], 0
    for m in re.finditer(r"^##\s+(\d+)\..*?^DECISION:[ \t]*(.*?)[ \t]*$", text, flags=re.M | re.S):
        n = int(m.group(1))
        if n not in todo:
            continue
        if m.group(2).strip() not in ("?", ""):
            raise ValueError(f"item {n} already says {m.group(2)!r}; refusing to overwrite it")
        out += [text[last : m.start(2)], todo.pop(n)]
        last = m.end(2)
    if todo:
        raise ValueError(f"items not found in the queue: {sorted(todo)}")
    out.append(text[last:])
    return "".join(out)


def write_proposals(text: str, new: dict[int, tuple[str, str]]) -> str:
    """Put a `PROPOSED:` line above the given items' DECISION lines, the rest byte-identical.

    Refuses an item that already carries a proposal or a decision: a proposal is only ever
    added to an open item, never rewritten under one a person or the judge already read.
    """
    todo = dict(new)
    out, last = [], 0
    pattern = r"^##\s+(\d+)\.(.*?)^(DECISION:[ \t]*(.*?)[ \t]*)$"
    for m in re.finditer(pattern, text, flags=re.M | re.S):
        n = int(m.group(1))
        if n not in todo:
            continue
        if m.group(4).strip() not in ("?", ""):
            raise ValueError(f"item {n} already says {m.group(4)!r}; refusing to propose over it")
        if re.search(r"^PROPOSED:", m.group(2), flags=re.M):
            raise ValueError(f"item {n} already carries a PROPOSED line; refusing to add another")
        verdict, why = todo.pop(n)
        why = " ".join((why or "").split())
        line = f"PROPOSED: {verdict}" + (f" - {why}" if why else "")
        out += [text[last : m.start(3)], line, "\n\n"]
        last = m.start(3)
    if todo:
        raise ValueError(f"items not found in the queue: {sorted(todo)}")
    out.append(text[last:])
    return "".join(out)


def skipped_key(item: dict, keys) -> bool:
    """An attribute item left for a person whatever the models say (`--skip-key`)."""
    return bool(keys) and item["kind"] == "attribute" and item["key"] in keys


def model_target(item: dict, only_keys) -> bool:
    """Whether `propose` and `judge` read this item, before its decision is looked at.

    Without `--key`: every item that asks for a judgment, as before - not the scope questions
    and not the spot-check sample, which is a person's to answer. With `--key
    alternative_group`: each posting's `groups` item (HIR-387). With `--key degree`: only
    that attribute's items, and its spot-check items too, because those labels were agreed
    under a rule that has changed since (HIR-381). A `rule-change` item exists only to be
    re-read, so it is always a target.
    """
    if item["kind"] == "scope":
        return False
    if only_keys:
        return item["kind"] in ("attribute", "groups") and item["key"] in only_keys
    return item["reason"] != "spot-check"


def reset_decisions(text: str, numbers) -> str:
    """Put the given items' DECISION lines back to `?`, so a person has to answer them."""
    want = set(numbers)
    out, last = [], 0
    for m in re.finditer(r"^##\s+(\d+)\..*?^DECISION:[ \t]*(.*?)[ \t]*$", text, flags=re.M | re.S):
        if int(m.group(1)) not in want:
            continue
        out += [text[last : m.start(2)], "?"]
        last = m.end(2)
    out.append(text[last:])
    return "".join(out)


def human_sample_pick(pool: list[int], n: int, seed: int) -> list[int]:
    """The labels a person checks by hand, seeded so the sample is reproducible from the
    record rather than from whoever ran it."""
    pool = sorted(pool)
    if n >= len(pool):
        return pool
    return sorted(random.Random(seed).sample(pool, n))


def out_of_scope_goldens(items: list[dict], decisions: dict[int, str]) -> set[str]:
    """The postings ruled out of scope. Their other items never reach a Golden, so neither the
    judge nor the third labeler should spend a call on them."""
    out = set()
    for n, item in enumerate(items, 1):
        if item["kind"] != "scope":
            continue
        try:
            keep, _ = parse_scope(decisions.get(n, "yes"))
        except ValueError:
            continue
        if not keep:
            out.add(item["golden_id"])
    return out


# --- picking ----------------------------------------------------------------------


def describe(row) -> dict:
    sources = sorted(set((row["sources"] or "").split(","))) if row["sources"] else []
    return {
        "job_id": row["id"],
        "company": row["company"],
        "title": row["title"],
        "place": row["city"] or "?",
        "seniority": row["seniority"] or "none",
        "language": "de" if ng.is_german(row["description_text"]) else "en",
        "source": sources[0] if sources else "?",
        "sources": sources,
        "role": role_family(row["title"]),
    }


def pick(rows, count: int, seed: int, quotas: dict, unmet: list | None = None) -> list:
    """Pick `count` postings spread across seniority, language, source, role and place.

    Quotas first (`remote_eu`, `german`, `source:<name>`, `seniority:<level>`), then fill the
    rest by taking one posting at a time from each stratum in turn, so the picks spread
    instead of clumping on whatever the newest feed happened to return. Seeded, so the same
    database and seed pick the same postings.

    A quota the corpus cannot meet is appended to `unmet` rather than silently under-filled:
    a picks list that quietly misses its spread is the kind of thing that only shows up as a
    surprising eval number weeks later.
    """
    rng = random.Random(seed)
    info = {r["id"]: describe(r) for r in rows}
    pool = sorted(rows, key=lambda r: r["id"])
    rng.shuffle(pool)
    picked, taken = [], set()

    def take(key, matching, n):
        wanted = n
        for r in matching:
            if len(picked) >= count or n <= 0:
                break
            if r["id"] in taken:
                continue
            picked.append(r)
            taken.add(r["id"])
            n -= 1
        if n > 0 and unmet is not None:
            unmet.append(f"{key}: asked for {wanted}, the corpus has {wanted - n}")

    for key, n in sorted(quotas.items()):
        if n <= 0:
            continue
        if key == "remote_eu":
            take(key, [r for r in pool if (r["city"] or "").lower().startswith("remote")], n)
        elif key == "german":
            take(key, [r for r in pool if info[r["id"]]["language"] == "de"], n)
        elif key.startswith("source:"):
            take(key, [r for r in pool if key.split(":", 1)[1] in info[r["id"]]["sources"]], n)
        elif key.startswith("seniority:"):
            take(key, [r for r in pool if info[r["id"]]["seniority"] == key.split(":", 1)[1]], n)
        else:
            raise ValueError(f"unknown quota {key!r}")

    strata: dict[tuple, list] = {}
    for r in pool:
        if r["id"] in taken:
            continue
        d = info[r["id"]]
        strata.setdefault(
            (d["seniority"], d["language"], d["source"], d["role"], d["place"]), []
        ).append(r)
    order = sorted(strata, key=lambda k: (-len(strata[k]), k))
    while len(picked) < count and any(strata[k] for k in order):
        for k in order:
            if len(picked) >= count:
                break
            if strata[k]:
                r = strata[k].pop(0)
                picked.append(r)
                taken.add(r["id"])
    return picked


# --- model calls ------------------------------------------------------------------


def call_anthropic(client, model: str, system: str, user: str) -> str:
    response = client.messages.create(
        model=model,
        max_tokens=MAX_TOKENS,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text")


def call_openai(client, model: str, system: str, user: str) -> str:
    response = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        max_completion_tokens=MAX_TOKENS,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    choice = response.choices[0]
    # A label cut off mid-JSON must fail loudly: truncated JSON sometimes still parses
    # (a closed array with the tail missing), and a short label would silently become a
    # Golden that is missing skills.
    if choice.finish_reason == "length":
        raise RuntimeError(f"{model} hit the {MAX_TOKENS}-token output cap; label is truncated")
    return choice.message.content or ""


PROVIDERS = {"anthropic": call_anthropic, "openai": call_openai, "google": call_openai}


def make_client(provider: str):
    if provider == "anthropic":
        import anthropic  # imported here so tests never need credentials

        return anthropic.Anthropic()
    if provider == "openai":
        import openai

        return openai.OpenAI()
    if provider == "google":
        import openai

        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            raise SystemExit("GEMINI_API_KEY is not set; it belongs in .env")
        return openai.OpenAI(api_key=key, base_url=GEMINI_BASE_URL)
    raise ValueError(f"unknown provider {provider!r}; use one of {sorted(PROVIDERS)}")


def check_models(model_a: str, model_b: str, extractor: str = EXTRACTOR_MODEL):
    """Refuse to label with the extractor's own model. A labeler that shares the extractor's
    blind spots scores its mistakes as correct, which is the one failure this whole process
    exists to prevent."""
    for name, model in (("A", model_a), ("B", model_b)):
        if model == extractor:
            raise SystemExit(
                f"labeler {name} is {model!r}, the extractor's model. A labeler must not be the "
                f"thing being measured (HIR-70). Pass --model-{name.lower()} with another model, "
                f"or change HIRING_RADAR_MODEL."
            )
    if model_a == model_b:
        raise SystemExit(
            f"both labelers are {model_a!r}; two copies of one model are not two labelers."
        )


def check_extra_model(role: str, model: str, labelers: list[str], extractor: str = EXTRACTOR_MODEL):
    """Refuse a judge or third labeler that already has a stake in the answer.

    The extractor is the thing being measured. A labeler from this run would be ruling on its
    own label - the correlated-labeler failure the two-Claude smoke run showed (HIR-70): two
    models that share their blind spots produce a clean number and measure nothing.
    """
    if model == extractor:
        raise SystemExit(
            f"the {role} is {model!r}, the extractor's model. The {role} must not be the thing "
            f"being measured (HIR-70). Pass another model, or change HIRING_RADAR_MODEL."
        )
    if model in labelers:
        raise SystemExit(
            f"the {role} is {model!r}, which labeled this run. A model cannot rule on its own "
            f"label; pick one that is neither labeler ({', '.join(labelers)})."
        )


def label_posting(posting: str, system: str, provider: str, model: str, client) -> dict:
    """One labeler, one posting. Returns the raw text and the parsed object (or the error)."""
    text = PROVIDERS[provider](client, model, system, f"<posting>\n{posting}\n</posting>")
    record = {"provider": provider, "model": model, "raw": text, "parsed": None, "error": None}
    try:
        record["parsed"] = parse_response(text)
    except (ValueError, json.JSONDecodeError) as e:
        record["error"] = f"{type(e).__name__}: {e}"
    return record


# --- commands ---------------------------------------------------------------------


def run_id_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_label"


def cmd_label(args):
    tax = Taxonomy.load()
    prompt = labeler_prompt(PROMPT_FILE.read_text(), GUIDE_FILE.read_text(), tax)
    labelers = {"A": (args.provider_a, args.model_a), "B": (args.provider_b, args.model_b)}

    if args.run:
        run_dir = RUNS / args.run
        if not run_dir.exists():
            raise SystemExit(f"no such run: {run_dir}")
        queue = run_dir / "review_queue.md"
        if queue.exists() and not args.force:
            # A scope item ships pre-answered `yes`, so "has a decision" means "differs from
            # what the queue was written with" -- otherwise every queue looks decided.
            was = {
                n: i.get("decision", "?")
                for n, i in enumerate(json.loads((run_dir / "items.json").read_text()), 1)
            }
            decided = [
                n
                for n, d in parse_queue(queue.read_text())
                if d not in ("?", "") and d != was.get(n, "?")
            ]
            if decided:
                raise SystemExit(
                    f"{queue} already has {len(decided)} decisions, and a re-merge rewrites it. "
                    f"Run `apply --run {args.run}` first, or pass --force to throw them away."
                )
        picks = json.loads((run_dir / "picks.json").read_text())
    else:
        conn = connect(ng.DB)
        used, top = ng.existing()
        rows = ng.candidates(conn, used)
        if not rows:
            raise SystemExit("no candidate jobs (all are already Goldens or legacy imports)")
        if args.city:
            # A city launch checks that city's postings and no others (HIR-132). Narrowing the
            # pool, not a quota: a quota would let other cities fill the rest of the sample.
            rows = [r for r in rows if r["city"] == args.city]
            if not rows:
                raise SystemExit(f"no candidate jobs in {args.city!r}")
        if args.family:
            rows = only_track(conn, rows, args.family)
            if not rows:
                raise SystemExit(f"no candidate jobs in the {args.family!r} track")
        quotas = {"remote_eu": args.remote_eu, "german": args.german}
        quotas |= {f"source:{s}": n for s, n in args.source}
        quotas |= {f"seniority:{s}": n for s, n in args.seniority}
        unmet: list[str] = []
        chosen = pick(rows, args.count, args.seed, quotas, unmet)
        picks = []
        for i, r in enumerate(chosen, start=top + 1):
            base = ng.draft(f"golden_{i:03d}", r["description_text"], r["title"])
            picks.append(
                {
                    **describe(r),
                    "golden_id": base["id"],
                    "source_sha256": base["source_sha256"],
                    "job_description": base["job_description"],
                }
            )
        print(f"{len(picks)} picks (seed {args.seed}):")
        for p in picks:
            print(
                f"  {p['golden_id']}  job {p['job_id']:>4}  {p['seniority']:<6} {p['language']} "
                f"{p['source']:<14} {p['role']:<14} {p['place']:<12} {p['company']} · {p['title']}"
            )
        counts = {
            k: Counter(p[k] for p in picks)
            for k in ("seniority", "language", "source", "role", "place")
        }
        for k, c in counts.items():
            print(f"  {k}: " + ", ".join(f"{v}={n}" for v, n in sorted(c.items())))
        for u in unmet:
            print(f"  QUOTA NOT MET  {u}")
        if args.dry_run:
            return
        run_dir = RUNS / run_id_now()
        run_dir.mkdir(parents=True)
        (run_dir / "picks.json").write_text(json.dumps(picks, indent=2, ensure_ascii=False) + "\n")

    check_models(args.model_a, args.model_b)
    prompt_sha = ng.sha(prompt)
    raw_dir = run_dir / "raw"
    raw_dir.mkdir(exist_ok=True)
    clients: dict[str, object] = {}
    raw: dict[str, dict] = {}
    failed: list[str] = []

    for p in picks:
        raw[p["golden_id"]] = {}
        for name, (provider, model) in labelers.items():
            path = raw_dir / f"{p['golden_id']}.{name}.json"
            record = None
            if path.exists():
                cached = json.loads(path.read_text())
                # The prompt is part of the key: LABELING.md and the taxonomy are inlined
                # into it, so a guide edit changes what the labeler was asked. Without this,
                # a --run re-merge silently reuses labels made under the old rules.
                if (
                    cached.get("model") == model
                    and cached.get("posting_sha256") == ng.sha(p["job_description"])
                    and cached.get("prompt_sha256") == prompt_sha
                ):
                    record = cached
            if record is None:
                if provider not in clients:
                    clients[provider] = make_client(provider)
                print(f"  labeling {p['golden_id']} with {name} ({model})", flush=True)
                record = label_posting(
                    p["job_description"], prompt, provider, model, clients[provider]
                )
                record |= {
                    "labeler": name,
                    "posting_sha256": ng.sha(p["job_description"]),
                    "prompt_sha256": prompt_sha,
                }
                path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
            raw[p["golden_id"]][name] = record

    merged: list[Merged] = []
    usable: dict[str, dict] = {}
    for p in picks:
        gid = p["golden_id"]
        bad = [n for n in ("A", "B") if raw[gid][n].get("error")]
        if bad:
            failed.append(
                f"{gid}: labeler {'/'.join(bad)} returned no usable JSON "
                f"({raw[gid][bad[0]]['error']})"
            )
            continue
        a, b = raw[gid]["A"]["parsed"], raw[gid]["B"]["parsed"]
        usable[gid] = {"A": a, "B": b}
        merged.append(
            merge(
                gid,
                p["job_description"],
                a,
                b,
                auto_check(a, p["job_description"], tax),
                auto_check(b, p["job_description"], tax),
            )
        )

    by_gid = {m.golden_id: m for m in merged}
    pick_by_gid = {p["golden_id"]: p for p in picks}
    # One scope item per posting, first and pre-answered `yes`: the queue is also where a
    # posting that slipped past the title and city filters gets ruled out, and that has to
    # be a recorded decision rather than a deleted file.
    items = [
        {
            "golden_id": m.golden_id,
            "kind": "scope",
            "key": "in_scope",
            "reason": "in-scope",
            "a": None,
            "b": None,
            "excerpt": excerpt(pick_by_gid[m.golden_id]["job_description"], None),
            "company": pick_by_gid[m.golden_id]["company"],
            "title": pick_by_gid[m.golden_id]["title"],
            "place": pick_by_gid[m.golden_id]["place"],
            "language": pick_by_gid[m.golden_id]["language"],
            "source": pick_by_gid[m.golden_id]["source"],
            "n_skills": len(m.accepted_skills),
            "problems": [],
            "decision": "yes",
        }
        for m in merged
    ]
    items += [{"golden_id": m.golden_id, **i} for m in merged for i in m.review]
    # Where the labelers marked different groups, one `groups` item for the posting, for
    # `propose --key alternative_group` and `judge --key alternative_group` to settle as they
    # settle any other (HIR-388). Agreed non-empty groups go to merged.json and need no
    # reading; postings where neither labeler marked any stay unsettled for `recheck`.
    agreed_groups = {m.golden_id: m.groups for m in merged if m.groups is not None}
    split = {m.golden_id: m.group_sides for m in merged if m.group_sides is not None}
    new_groups, nothing = groups_items(
        items,
        {
            m.golden_id: {"accepted_skills": m.accepted_skills}
            for m in merged
            if m.golden_id in split
        },
        pick_by_gid,
        {},
        set(),
    )
    for item in new_groups:
        item["a"], item["b"] = split[item["golden_id"]]
    # Fewer than two skills left to group: nothing can be grouped, as in `recheck`.
    agreed_groups |= {gid: [] for gid in nothing}
    items += new_groups
    sample = spot_check_sample(merged, args.spot_check, args.seed)
    posting_by_gid = {p["golden_id"]: p["job_description"] for p in picks}
    pool_n = sum(len(m.accepted_skills) + len(m.accepted_attrs) for m in merged)
    for gid, kind, key in sample:
        m = by_gid[gid]
        if kind == "skill":
            value = next(s for s in m.accepted_skills if s["skill_id"] == key)
            quote = value["raw_text"]
        else:
            value = m.accepted_attrs[key]
            quote = value.get(f"{key}_signal")
        items.append(
            {
                "golden_id": gid,
                "kind": kind,
                "key": key,
                "reason": "spot-check",
                "a": value,
                "b": value,
                "excerpt": excerpt(posting_by_gid[gid], quote),
                "problems": [],
                "decision": "?",
            }
        )

    items.sort(key=lambda i: (REASON_ORDER[i["reason"]], i["golden_id"], i["kind"], i["key"]))

    meta = {
        "run_id": run_dir.name,
        "seed": args.seed,
        "provider_a": args.provider_a,
        "model_a": args.model_a,
        "provider_b": args.provider_b,
        "model_b": args.model_b,
        "extractor": EXTRACTOR_MODEL,
        "spot_n": len(sample),
        "spot_pool": pool_n,
    }
    (run_dir / "items.json").write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n")
    (run_dir / "review_queue.md").write_text(render_queue(run_dir.name, meta, items))
    (run_dir / "merged.json").write_text(
        json.dumps(
            {
                m.golden_id: {
                    "accepted_skills": m.accepted_skills,
                    "accepted_attrs": m.accepted_attrs,
                    "unmapped": m.unmapped,
                    **(
                        {"groups": agreed_groups[m.golden_id]}
                        if m.golden_id in agreed_groups
                        else {}
                    ),
                }
                for m in merged
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )

    summary = {
        **meta,
        "taxonomy_version": tax.version,
        "n_picked": len(picks),
        "n_labeled": len(merged),
        "failed": failed,
        "agreement": agreement(merged, usable),
        "accepted_skills": sum(len(m.accepted_skills) for m in merged),
        "accepted_attributes": sum(len(m.accepted_attrs) for m in merged),
        "review_items": Counter(i["reason"] for i in items),
        "spot_check": {
            "n": len(sample),
            "pool": pool_n,
            "seed": args.seed,
            "sample": [list(s) for s in sample],
        },
        "signal_mismatches": [s for m in merged for s in m.signal_mismatches],
        "unmapped": sorted({u.get("label", "") for m in merged for u in m.unmapped}),
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=dict) + "\n"
    )
    (run_dir / "summary.md").write_text(render_summary(summary))
    print(render_summary(summary))
    if failed:
        print("\nFAILED:\n" + "\n".join("  " + f for f in failed))
    print(f"\nReview queue: {run_dir / 'review_queue.md'} ({len(items)} items)")


def render_summary(s: dict, spot: dict | None = None) -> str:
    sk, ag = s["agreement"]["skills"], s["agreement"]

    def f(x):
        return "—" if x is None else f"{x:.3f}"

    lines = [
        f"# Labeling run {s['run_id']}",
        "",
        f"- labeler A: `{s['model_a']}` ({s['provider_a']}); labeler B: `{s['model_b']}` ({s['provider_b']})",
        f"- extractor (excluded as a labeler): `{s['extractor']}`; taxonomy v{s['taxonomy_version']}",
        f"- postings picked {s['n_picked']}, labeled by both {s['n_labeled']}, failed {len(s['failed'])}",
        "",
        "## Labeler agreement (A as reference)",
        "",
        f"- skills: precision {f(sk['precision'])}, recall {f(sk['recall'])}, F1 {f(sk['f1'])} "
        f"(tp {sk['tp']}, B-only {sk['fp']}, A-only {sk['fn']})",
        f"- requirement, on ids both gave: {f(ag['requirement_agreement'])}",
    ]
    for attr, v in ag["attributes"].items():
        lines.append(f"- {attr}: {f(v['rate'])} ({v['agreed']}/{v['n']})")
    lines += [
        "",
        "## Merge",
        "",
        f"- accepted on agreement: {s['accepted_skills']} skills, {s['accepted_attributes']} attributes",
        "- review queue: "
        + (", ".join(f"{n} {r}" for r, n in sorted(s["review_items"].items())) or "empty"),
        f"- spot-check: {s['spot_check']['n']} of {s['spot_check']['pool']} accepted labels, "
        f"seed {s['spot_check']['seed']}",
    ]
    if s["signal_mismatches"]:
        lines += ["", "Agreed value, different quoted signal (A's kept):"] + [
            f"- {m}" for m in s["signal_mismatches"]
        ]
    if s["unmapped"]:
        lines += [
            "",
            "No taxonomy entry fits (a taxonomy gap, never a Golden label):",
            "- " + ", ".join(s["unmapped"]),
        ]
    if spot:
        lo, hi = spot["wilson_95"]
        lines += [
            "",
            "## Spot-check error rate (after review)",
            "",
            f"- {spot['errors']} errors in {spot['n']} reviewed labels = {f(spot['rate'])}",
            f"- 95% Wilson interval: {f(lo)} to {f(hi)}",
        ]
        if spot["wrong"]:
            lines += ["", "Wrong labels found:"] + [f"- {w}" for w in spot["wrong"]]
    return "\n".join(lines) + "\n"


def cmd_apply(args):
    run_dir = RUNS / args.run
    items = json.loads((run_dir / "items.json").read_text())
    merged = json.loads((run_dir / "merged.json").read_text())
    picks = {p["golden_id"]: p for p in json.loads((run_dir / "picks.json").read_text())}
    summary = json.loads((run_dir / "summary.json").read_text())
    decisions = dict(parse_queue((run_dir / "review_queue.md").read_text()))

    skills = {gid: {s["skill_id"]: s for s in m["accepted_skills"]} for gid, m in merged.items()}
    attrs = {gid: dict(m["accepted_attrs"]) for gid, m in merged.items()}
    adjudicated: dict[str, dict[str, str]] = {gid: {} for gid in merged}
    # Wider than `adjudicated`: a field a person spot-checked and confirmed had nothing to
    # decide, but a person did read it, which is what `*_reviewed` records.
    reviewed: dict[str, set] = {gid: set() for gid in merged}
    spot_errors, spot_wrong, spot_n = 0, [], 0
    # Who decided what. An item the judge or the third labeler settled is a model decision, so
    # it must not set `*_reviewed`; the human sample is the one a person actually read.
    record = load_adjudication(run_dir)
    by_model = {int(n) for n, v in record.get("items", {}).items() if v.get("by") == "model"}
    drawn = record.get("spot_check_sample") or {}
    sampled = set(drawn.get("items") or [])
    # Who answered the sample. "human" is the point of drawing one; a model id means the
    # error rate is a further model check, and nothing it confirms counts as reviewed.
    answered_by = drawn.get("answered_by") or "human"
    # A posting with fewer than two skills to group was settled without a reading (HIR-387).
    settled_groups: dict[str, list] = {
        gid: [] for gid in (record.get("groups") or {}).get("nothing_to_group", [])
    }
    # Groups both labelers marked alike were settled at merge, on agreement (HIR-388): no one
    # adjudicated them, so they set neither `adjudicated` nor `reviewed`.
    settled_groups |= {gid: m["groups"] for gid, m in merged.items() if "groups" in m}

    # Scope first: a posting ruled out of scope is not a Golden, so none of its other
    # decisions matter and its spot-checks must not count toward the error rate.
    out_of_scope: dict[str, str] = {}
    for n, item in enumerate(items, 1):
        if item["kind"] != "scope":
            continue
        if decisions.get(n, "?") in ("?", ""):
            raise SystemExit(
                f"item {n} ({item['golden_id']} scope) still says `?`. Every "
                f"posting needs an in-scope answer before anything else is read."
            )
        try:
            keep, why = parse_scope(decisions[n])
        except ValueError as e:
            raise SystemExit(f"item {n} ({item['golden_id']} scope): {e}")
        if not keep:
            out_of_scope[item["golden_id"]] = why
            skills.pop(item["golden_id"], None)
            attrs.pop(item["golden_id"], None)

    # Two runs numbered independently claim the same ids (HIR-167): every labeling run
    # numbers its picks from the highest Golden that existed when it started, so two runs
    # begun before either applied both start at the same id for different postings. Writing
    # by id alone then overwrites the first run's Goldens with the second's, silently - the
    # only symptom is a set that is smaller than it should be. A slot already held by a
    # different posting is a refusal, not a warning. Re-applying the same posting is fine:
    # that is the ordinary loop of fixing a decision and running apply again.
    taken = []
    for gid in sorted(skills):
        path = GOLDENS / f"{gid}.json"
        if not path.exists():
            continue
        was = json.loads(path.read_text()).get("source_sha256")
        if was and was != picks[gid]["source_sha256"]:
            taken.append((gid, was, path))
    if taken:
        free = f"golden_{ng.existing()[1] + 1:03d}"
        lines = [f"{len(taken)} of these Goldens already exist for a different posting:"]
        for gid, was, path in taken:
            held = json.loads(path.read_text())
            lines.append(
                f"  {gid}: on disk {held.get('company')!r} "
                f"({was[:10]}), this run {picks[gid]['company']!r} "
                f"({picks[gid]['source_sha256'][:10]})"
            )
        raise SystemExit(
            "\n".join(lines)
            + (
                f"\n\nThis run was numbered before another run applied its Goldens, so the two "
                f"claim the same ids. Writing them would overwrite the postings already there. "
                f"Renumber this run's picks from {free} (picks.json, items.json, merged.json, "
                f"review_queue.md and raw/) and run apply again; the decisions in the queue are "
                f"keyed by item number, so renumbering does not disturb them."
            )
        )

    # An out-of-scope posting's items are never read, so demanding decisions on them would
    # be busy-work on labels that cannot reach a Golden.
    missing = [
        n
        for n, item in enumerate(items, 1)
        if decisions.get(n, "?") in ("?", "") and item["golden_id"] not in out_of_scope
    ]
    if missing:
        skipped = sum(
            1
            for n, item in enumerate(items, 1)
            if decisions.get(n, "?") in ("?", "") and item["golden_id"] in out_of_scope
        )
        raise SystemExit(
            f"{len(missing)} of {len(items)} items still say `?` (first: {missing[:8]})."
            + (
                f" {skipped} more are left undecided on postings you ruled out of scope, which "
                f"is fine."
                if skipped
                else ""
            )
            + " Decide them, then run apply again."
        )

    for n, item in enumerate(items, 1):
        gid, decision = item["golden_id"], decisions[n]
        if item["kind"] == "scope" or gid in out_of_scope:
            continue
        try:
            add, group = apply_decision(item, decision)
        except (ValueError, json.JSONDecodeError) as e:
            raise SystemExit(f"item {n} ({gid} {item['kind']} {item['key']}): {e}")
        if item["kind"] == "groups":
            # Numbered once the skills are final: a member may not reach the key.
            settled_groups[gid] = group
            who = "model" if n in by_model else "human"
            adjudicated[gid]["alternative_group"] = who
            if who == "human":
                reviewed[gid].add("alternative_group")
            continue
        if item["kind"] == "run":
            skills.pop(gid, None)
            attrs.pop(gid, None)
            continue
        # A spot-check answered `ok` confirms a label; it does not adjudicate one. Only a
        # spot-check that changed something counts as both an error and an adjudication.
        confirmed = False
        if item["reason"] == "spot-check":
            # The error rate is the human sample's, where one exists: a label a third model
            # confirmed is not evidence about the answer key that a person reading it is.
            counts = n in sampled if sampled else True
            if counts:
                spot_n += 1
            if decision.strip().strip("`").lower() == "ok":
                confirmed = True
            elif counts:
                spot_errors += 1
                spot_wrong.append(f"{gid} {item['kind']} `{item['key']}` -> {decision}")
        if n in sampled:
            who = "human" if answered_by == "human" else "model"
        else:
            who = "model" if n in by_model else "human"
        field = f"skill:{item['key']}" if item["kind"] == "skill" else item["key"]
        if item["kind"] == "skill":
            for sid in item["key"].split("|"):
                skills[gid].pop(sid, None)
            for s in add:
                skills[gid][s["skill_id"]] = s
        else:
            attrs[gid][item["key"]] = group
        if not confirmed:
            adjudicated[gid][field] = who
        if who == "human":
            reviewed[gid].add(field)

    labeled_by = [summary["model_a"], summary["model_b"]]
    spot_by_gid: dict[str, str] = {}
    if sampled:
        for n in sampled:
            spot_by_gid[items[n - 1]["golden_id"]] = answered_by
    else:
        # No drawn sample: whoever worked the queue answered every spot-check item in it.
        for gid, _, _ in (tuple(s) for s in summary["spot_check"]["sample"]):
            spot_by_gid[gid] = answered_by
    # A posting the third labeler read carries its model id, so a Golden says who read it.
    third_by_gid = {}
    for gid in skills:
        path = run_dir / "raw" / f"{gid}.C.json"
        if path.exists():
            third_by_gid[gid] = json.loads(path.read_text()).get("model")

    # Build every Golden before writing anything, so a refusal below leaves the disk as it was.
    built = {
        gid: final_golden(
            {**picks[gid], "id": gid},
            list(skills[gid].values()),
            attrs.get(gid, {}),
            labeled_by,
            adjudicated[gid],
            spot_by_gid.get(gid),
            third_by_gid.get(gid),
            reviewed[gid],
            split=args.split,
            groups=(
                number_groups(settled_groups[gid], skills[gid], picks[gid]["job_description"])
                if gid in settled_groups
                else None
            ),
        )
        for gid in sorted(skills)
    }
    texts = {gid: json.dumps(g, indent=2, ensure_ascii=False) + "\n" for gid, g in built.items()}

    # A correction made to a Golden after this run wrote it is lost to a rewrite from the
    # run's own files (HIR-376: re-applying an October batch took five skills, an any-of
    # group and the reviewed marker off one Berlin key, and printed success). So a Golden on
    # disk that differs both from what this run would write and from what this run last
    # wrote (applied.json) is someone's later edit: stop and show it. The ordinary loop -
    # fix a decision, apply again - still writes, because the disk is then this run's own
    # output. `--only` names the Goldens to write once a person has looked; nothing else in
    # the batch is touched.
    if args.only:
        unknown = sorted(set(args.only) - set(built))
        if unknown:
            raise SystemExit(
                f"--only names {', '.join(unknown)}, which this run does not "
                f"write. Its Goldens: {', '.join(built) or 'none'}."
            )
        built = {gid: g for gid, g in built.items() if gid in args.only}
    else:
        changed = changed_since_applied(run_dir, texts)
        if changed:
            lines = [
                f"{len(changed)} of this run's Goldens were changed on disk after this "
                f"run last wrote them. Writing now would undo those changes:",
                "",
            ]
            for gid, disk, text in changed:
                lines += difflib.unified_diff(
                    disk.splitlines(),
                    text.splitlines(),
                    f"{gid} on disk",
                    f"{gid} as this run would write it",
                    n=1,
                    lineterm="",
                )
                lines.append("")
            ids = " ".join(gid for gid, _, _ in changed)
            raise SystemExit(
                "\n".join(lines)
                + (
                    "\nNothing was written. Lines marked - are on disk and would be lost. If they "
                    "are a correction, carry it into this run's decisions first. To write only "
                    "some of this run's Goldens and leave the rest as they are, name them with "
                    f"--only. To overwrite these deliberately, name them too: --only {ids}"
                )
            )

    if out_of_scope and not args.dry_run:
        excluded = ng.excluded_path()
        record = json.loads(excluded.read_text()) if excluded.exists() else {"excluded": []}
        known = {e["source_sha256"] for e in record["excluded"]}
        for gid, why in sorted(out_of_scope.items()):
            pk = picks[gid]
            if pk["source_sha256"] in known:
                continue
            record["excluded"].append(
                {
                    "golden_id": gid,
                    "source_sha256": pk["source_sha256"],
                    "company": pk["company"],
                    "title": pk["title"],
                    "reason": why,
                    "excluded_on": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "run": args.run,
                    "labeled_by": [summary["model_a"], summary["model_b"]],
                }
            )
        excluded.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

    written = []
    for gid, golden in built.items():
        path = GOLDENS / f"{gid}.json"
        if not args.dry_run:
            path.write_text(texts[gid])
        written.append(
            f"{gid}  {golden['split']}  {len(golden['expected'])} skills  "
            f"{len(golden['adjudicated'])} adjudicated"
            f"{'  spot-checked by ' + golden['spot_checked_by'] if golden['spot_checked_by'] else ''}"
        )

    lo, hi = wilson(spot_errors, spot_n)
    spot = {
        "n": spot_n,
        "errors": spot_errors,
        "rate": spot_errors / spot_n if spot_n else None,
        "wilson_95": [lo, hi],
        "wrong": spot_wrong,
        # Not "sample": that key already holds the 80 labels the pool was drawn from.
        "sample_items": sorted(sampled) or None,
        "answered_by": answered_by if sampled else None,
    }
    summary["spot_check"] |= spot
    if not args.dry_run:
        (run_dir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
        )
        (run_dir / "summary.md").write_text(render_summary(summary, spot))
        save_applied(
            run_dir, {**load_applied(run_dir), **{gid: sha256_text(texts[gid]) for gid in built}}
        )
    print(("(dry run) " if args.dry_run else "") + f"{len(written)} Goldens:")
    print("\n".join("  " + w for w in written))
    if out_of_scope:
        print(f"\n{len(out_of_scope)} ruled out of scope -> {ng.excluded_path()}:")
        for gid, why in sorted(out_of_scope.items()):
            print(
                f"  {gid}  {picks[gid]['company']} · {picks[gid]['title']}"
                f"{'  — ' + why if why else ''}"
            )
    print()
    print(render_summary(summary, spot).split("## Spot-check")[-1].strip())
    if not args.dry_run:
        if args.split == "heldout":
            print(
                f"\nWritten to {GOLDENS}. The held-out eval is a separate, release-point "
                f"step: uv run python scripts/run_eval.py --split heldout --i-am-releasing"
            )
        else:
            print(
                f"\nWritten to {GOLDENS} as `dev` Goldens, so they are part of the eval "
                f"gate from now on and may be looked at while tuning. The next extractor "
                f"change is measured against a baseline that includes them, so commit a "
                f"fresh dev run: uv run python scripts/run_eval.py"
            )


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def load_applied(run_dir: Path) -> dict:
    """{golden_id: sha256 of the file} as `apply` last wrote it for this run (HIR-376). A run
    applied before this record existed has none, so any difference on disk there stops."""
    path = run_dir / "applied.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_applied(run_dir: Path, data: dict):
    (run_dir / "applied.json").write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def changed_since_applied(run_dir: Path, texts: dict[str, str]) -> list[tuple[str, str, str]]:
    """(golden_id, on disk, would write) for each Golden someone changed after this run last
    wrote it: on disk, different from what the run would write now, and not the run's own
    last output."""
    last = load_applied(run_dir)
    changed = []
    for gid, text in texts.items():
        path = GOLDENS / f"{gid}.json"
        if not path.exists():
            continue
        disk = path.read_text()
        if disk != text and last.get(gid) != sha256_text(disk):
            changed.append((gid, disk, text))
    return changed


def load_run(run: str):
    """The files a post-label command reads. Decisions come from review_queue.md, never from
    items.json: the queue is where they are written, and items.json still says `?`."""
    run_dir = RUNS / run
    if not run_dir.exists():
        raise SystemExit(f"no such run: {run_dir}")
    items = json.loads((run_dir / "items.json").read_text())
    picks = {p["golden_id"]: p for p in json.loads((run_dir / "picks.json").read_text())}
    summary = json.loads((run_dir / "summary.json").read_text())
    queue_text = (run_dir / "review_queue.md").read_text()
    return run_dir, items, picks, summary, queue_text


def load_adjudication(run_dir: Path) -> dict:
    path = run_dir / "adjudication.json"
    if path.exists():
        return json.loads(path.read_text())
    return {"run": run_dir.name, "items": {}, "human_sample": None}


def save_adjudication(run_dir: Path, data: dict):
    (run_dir / "adjudication.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )


def open_judged_items(run_dir: Path, items: list[dict], decisions: dict[int, str]) -> list[int]:
    """Item numbers the judge ruled on in any pass (its cache holds a ruling) that are still
    undecided in the queue, leaving out postings ruled out of scope.

    The cache is filed by item number, and a re-merge can renumber the queue; a ruling counts
    only while the item now at its number is the one it was about (HIR-1212)."""
    cache = run_dir / "judge"
    if not cache.exists():
        return []
    skip = out_of_scope_goldens(items, decisions)
    judged = []
    for path in sorted(cache.glob("*.json")):
        if not path.stem.isdigit() or not 0 < int(path.stem) <= len(items):
            continue
        n, record = int(path.stem), json.loads(path.read_text())
        item = items[n - 1]
        if all(record.get(f) == item[f] for f in ("golden_id", "kind", "key")):
            judged.append(n)
    return [
        n
        for n in judged
        if items[n - 1]["golden_id"] not in skip and decisions.get(n, "?") in ("?", "")
    ]


def cmd_judge(args):
    """A third model rules on every undecided queue item that carries a proposal.

    Where the judge and the proposal agree, the decision is recorded with `by: "model"`, so
    apply can keep `*_reviewed` false: a model agreeing with a model is not a person looking
    at the label. Where they disagree the item stays `?` and is printed for a person.
    """
    run_dir, items, picks, summary, queue_text = load_run(args.run)
    decisions = dict(parse_queue(queue_text))
    proposals = parse_proposals(queue_text)
    check_extra_model("judge", args.model, [summary["model_a"], summary["model_b"]])
    proposer = (load_adjudication(run_dir).get("proposer") or {}).get("model")
    if proposer and args.model == proposer:
        # A judge agreeing with its own proposal settles the item with one reader.
        raise SystemExit(
            f"the judge is {args.model!r}, which wrote this run's proposals. "
            f"A model cannot rule on its own proposal; pick another judge."
        )
    skip = out_of_scope_goldens(items, decisions)
    only_keys = set(getattr(args, "key", None) or ())

    targets, no_proposal = [], []
    for n, item in enumerate(items, 1):
        if not model_target(item, only_keys):
            continue
        if item["golden_id"] in skip or decisions.get(n, "?") not in ("?", ""):
            continue
        if args.items and n not in args.items:
            continue
        (targets if n in proposals else no_proposal).append((n, item))

    print(f"{len(targets)} undecided items with a proposal, judge `{args.model}` ({args.provider})")
    if no_proposal:
        print(
            f"  {len(no_proposal)} undecided items carry no PROPOSED line and are left alone: "
            + ", ".join(str(n) for n, _ in no_proposal)
        )
    if args.dry_run or not targets:
        return

    cache = run_dir / "judge"
    cache.mkdir(exist_ok=True)
    client, agreed, disagreed, unusable = None, {}, [], []
    rules_used: set[str] = set()
    for n, item in targets:
        proposed, reason = proposals[n]
        system, _, rules = systems_for(item)
        rules_used.add(rules)
        question = judge_question(
            item, picks[item["golden_id"]]["job_description"], proposed, reason
        )
        key = ng.sha(system + "\n" + question + "\n" + args.model)
        path = cache / f"{n:03d}.json"
        record = None
        if path.exists():
            cached = json.loads(path.read_text())
            if cached.get("key_sha256") == key:
                record = cached
        if record is None:
            if client is None:
                client = make_client(args.provider)
            print(
                f"  judging {n:>3} {item['golden_id']} {item['kind']} `{item['key']}`", flush=True
            )
            raw = PROVIDERS[args.provider](client, args.model, system, question)
            record = {
                "item": n,
                "golden_id": item["golden_id"],
                "kind": item["kind"],
                "key": item["key"],
                "reason": item["reason"],
                "provider": args.provider,
                "model": args.model,
                "proposed": proposed,
                "key_sha256": key,
                "raw": raw,
                "decision": None,
                "why": None,
                "error": None,
            }
            try:
                parsed = parse_response(raw)
                record["decision"] = parsed.get("decision")
                record["why"] = parsed.get("why")
            except (ValueError, json.JSONDecodeError) as e:
                record["error"] = f"{type(e).__name__}: {e}"
            path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

        where = f"{n:>3} {item['golden_id']} {item['kind']} `{item['key']}`"
        if record["error"] or record["decision"] in (None, ""):
            unusable.append(f"{where}: {record['error'] or 'no decision in the response'}")
            continue
        text = verdict_text(record["decision"])
        try:
            # A verdict the item does not allow is not a disagreement, it is a bad answer.
            apply_decision(item, text)
        except (ValueError, json.JSONDecodeError) as e:
            unusable.append(f"{where}: judge said {text!r}, which this item does not allow ({e})")
            continue
        if verdicts_agree(item, proposed, record["decision"]):
            agreed[n] = {
                "n": n,
                "golden_id": item["golden_id"],
                "kind": item["kind"],
                "key": item["key"],
                "reason": item["reason"],
                "mode": "judge",
                "by": "model",
                "model": args.model,
                "proposed": proposed,
                "decision": settled_decision(item, proposed, text),
                "judge_said": text,
                "why": record["why"],
            }
        else:
            disagreed.append((n, item, proposed, text, record["why"]))

    adj = load_adjudication(run_dir)
    # The first pass writes a summary only once the judge has settled something; after
    # that, every pass refreshes it, since a pass with no agreement can still add open items.
    if agreed or "judge" in adj:
        if agreed:
            queue_text = write_decisions(queue_text, {n: v["decision"] for n, v in agreed.items()})
            (run_dir / "review_queue.md").write_text(queue_text)
        adj["items"].update({str(n): v for n, v in agreed.items()})
        # A second pass re-rules whatever is still `?`, so the totals are counted from the
        # items themselves; a per-pass record keeps what each run did.
        adj.setdefault("judge_passes", []).append(
            {
                "model": args.model,
                "provider": args.provider,
                "ruled": len(targets),
                "agreed": len(agreed),
                "disagreed": len(disagreed),
                "unusable": len(unusable),
                **({"keys": sorted(only_keys), "rules": sorted(rules_used)} if only_keys else {}),
            }
        )
        settled = sum(1 for v in adj["items"].values() if v.get("mode") == "judge")
        # Open is every item any pass judged that is still undecided, not only this pass's
        # (HIR-416): re-asking a subset must not drop an earlier pass's open items.
        still_open = len(open_judged_items(run_dir, items, dict(parse_queue(queue_text))))
        adj["judge"] = {
            "model": args.model,
            "provider": args.provider,
            "ruled": settled + still_open,
            "agreed": settled,
            "open": still_open,
            "rules": JUDGE_RULES,
        }
        save_adjudication(run_dir, adj)

    print(
        f"\njudge agreed with the proposal on {len(agreed)}/{len(targets)} items "
        f"-> recorded with by=model"
    )
    if disagreed:
        print(f"\n{len(disagreed)} left at `?` for you - judge disagreed with the proposal:")
        for n, item, proposed, got, why in disagreed:
            print(
                f"\n  [{n}] {item['golden_id']} {item['kind']} `{item['key']}` ({item['reason']})"
            )
            print(f"      proposed: {proposed}   judge: {got}")
            print(f"      judge's reason: {why or '(none given)'}")
    if unusable:
        print(f"\n{len(unusable)} left at `?` - the judge's answer could not be used:")
        for u in unusable:
            print("  " + u)


def cmd_propose(args):
    """A model with no stake writes the PROPOSED line the judge then rules on (HIR-379).

    Same item, same rules and same answer form as the judge, without a proposal to read. The
    proposer is refused if it is the extractor or either labeler, and the judge later refuses
    the recorded proposer, so a settled item is always two different models agreeing.
    """
    run_dir, items, picks, summary, queue_text = load_run(args.run)
    decisions = dict(parse_queue(queue_text))
    proposals = parse_proposals(queue_text)
    check_extra_model("proposer", args.model, [summary["model_a"], summary["model_b"]])
    skip = out_of_scope_goldens(items, decisions)
    keys = set(args.skip_key or ())
    only_keys = set(getattr(args, "key", None) or ())
    was = (load_adjudication(run_dir).get("proposer") or {}).get("model")
    if was and was != args.model and proposals:
        # The judge refuses one recorded proposer; a second proposer would slip past that.
        raise SystemExit(
            f"this run's proposals were written by {was!r}; propose with that "
            f"model, so the judge's check on the proposer still holds."
        )

    targets, held = [], []
    for n, item in enumerate(items, 1):
        if not model_target(item, only_keys):
            continue
        if item["golden_id"] in skip or decisions.get(n, "?") not in ("?", "") or n in proposals:
            continue
        if args.items and n not in args.items:
            continue
        (held if skipped_key(item, keys) else targets).append((n, item))

    print(
        f"{len(targets)} undecided items without a proposal, proposer `{args.model}` "
        f"({args.provider})"
    )
    if held:
        print(
            f"  {len(held)} left for a person by --skip-key: " + ", ".join(str(n) for n, _ in held)
        )
    if args.dry_run or not targets:
        return

    cache = run_dir / "propose"
    cache.mkdir(exist_ok=True)
    client, written, unusable = None, {}, []
    rules_used: set[str] = set()
    for n, item in targets:
        _, system, rules = systems_for(item)
        rules_used.add(rules)
        question = judge_question(item, picks[item["golden_id"]]["job_description"], None, None)
        key = ng.sha(system + "\n" + question + "\n" + args.model)
        path = cache / f"{n:03d}.json"
        record = None
        if path.exists():
            cached = json.loads(path.read_text())
            if cached.get("key_sha256") == key:
                record = cached
        if record is None:
            if client is None:
                client = make_client(args.provider)
            print(
                f"  proposing {n:>3} {item['golden_id']} {item['kind']} `{item['key']}`", flush=True
            )
            raw = PROVIDERS[args.provider](client, args.model, system, question)
            record = {
                "item": n,
                "golden_id": item["golden_id"],
                "kind": item["kind"],
                "key": item["key"],
                "reason": item["reason"],
                "provider": args.provider,
                "model": args.model,
                "key_sha256": key,
                "raw": raw,
                "decision": None,
                "why": None,
                "error": None,
            }
            try:
                parsed = parse_response(raw)
                record["decision"] = parsed.get("decision")
                record["why"] = parsed.get("why")
            except (ValueError, json.JSONDecodeError) as e:
                record["error"] = f"{type(e).__name__}: {e}"
            path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

        where = f"{n:>3} {item['golden_id']} {item['kind']} `{item['key']}`"
        if record["error"] or record["decision"] in (None, ""):
            unusable.append(f"{where}: {record['error'] or 'no decision in the response'}")
            continue
        text = verdict_text(record["decision"])
        try:
            apply_decision(item, text)
        except (ValueError, json.JSONDecodeError) as e:
            unusable.append(
                f"{where}: proposer said {text!r}, which this item does not allow ({e})"
            )
            continue
        written[n] = (text, record["why"] or "")

    if written:
        (run_dir / "review_queue.md").write_text(write_proposals(queue_text, written))
    adj = load_adjudication(run_dir)
    if only_keys:
        # A second, narrower pass (HIR-381) is recorded beside the first, not over it: the
        # first pass's record says which items it left for a person and under what rules.
        was = adj.get("proposer") or {}
        adj["proposer"] = {
            **was,
            "model": args.model,
            "provider": args.provider,
            "proposed": len(written) + len(proposals),
        }
        adj.setdefault("proposer_passes", []).append(
            {
                "model": args.model,
                "provider": args.provider,
                "keys": sorted(only_keys),
                "proposed": len(written),
                "unusable": len(unusable),
                "rules": sorted(rules_used),
            }
        )
    else:
        adj["proposer"] = {
            "model": args.model,
            "provider": args.provider,
            "proposed": len(written) + len(proposals),
            "unusable": len(unusable),
            "skip_keys": sorted(keys),
            "rules": JUDGE_RULES,
        }
    save_adjudication(run_dir, adj)

    print(f"\nwrote {len(written)} PROPOSED lines")
    if unusable:
        print(f"\n{len(unusable)} left without a proposal - the answer could not be used:")
        for u in unusable:
            print("  " + u)


# Each degree level as the postings write it. Abbreviations are matched in capitals only
# ("MS", "B.Sc."), words in any case. A plain "degree" / "Studium" with no level counts as
# bachelor, as the guide reads it. Over-matching costs one model call; under-matching lets
# an old-rule label into an answer key, so the patterns lean wide.
DEGREE_PATTERNS = {
    "bachelor": (
        r"\b(bachelor|undergraduate|degree|studium|hochschulabschluss)",
        r"\b(B\.?S\.?|B\.?Sc\.?|B\.?A\.?|B\.?Eng\.?)(?![A-Za-z])",
    ),
    "master": (
        r"\b(master|graduate degree|advanced degree|postgraduate)",
        r"\b(M\.?S\.?|M\.?Sc\.?|M\.?Eng\.?|MBA)(?![A-Za-z])",
    ),
    "phd": (r"\b(ph\.?\s?d|doctora|promotion)", None),
}


def degree_levels_named(text: str) -> set[str]:
    """The degree levels a posting names anywhere, by DEGREE_PATTERNS.

    "Master's degree" names master, not master and a plain degree: the word "degree" after a
    level is removed before a bare "degree" is looked for."""
    out = set()
    bare = re.sub(
        r"(master|bachelor|graduate|advanced|doctoral|ph\.?\s?d)['’]?s?\s+degree",
        "",
        text,
        flags=re.I,
    )
    for level, (words, caps) in DEGREE_PATTERNS.items():
        haystack = bare if level == "bachelor" else text
        if re.search(words, haystack, flags=re.I) or (caps and re.search(caps, text)):
            out.add(level)
    return out


def rule_change_items(
    items: list[dict], merged: dict, picks: dict, key: str, skip: set[str]
) -> list[dict]:
    """Queue items for agreed labels the changed rule could move (HIR-381).

    Only `degree` so far: an agreed, non-null degree in a posting that names more than one
    level. A posting naming one level or none reads the same under the highest-level and the
    lowest-level rule, so it needs no second reading. A posting that already has an item for
    the key is skipped: that item is re-read in its own right, and a second item would give
    apply two decisions for one field.
    """
    if key != "degree":
        raise SystemExit(f"recheck knows the changed rule for `degree` only, not {key!r}")
    queued = {i["golden_id"] for i in items if i["kind"] == "attribute" and i["key"] == key}
    out = []
    for gid in sorted(merged):
        group = (merged[gid].get("accepted_attrs") or {}).get(key)
        if gid in queued or gid in skip or not group or group.get(key) is None:
            continue
        posting = picks[gid]["job_description"]
        if len(degree_levels_named(posting)) < 2:
            continue
        out.append(
            {
                "golden_id": gid,
                "kind": "attribute",
                "key": key,
                "reason": "rule-change",
                "a": group,
                "b": group,
                "excerpt": excerpt(posting, group.get(f"{key}_signal")),
                "problems": [],
                "decision": "?",
            }
        )
    return out


def cmd_recheck(args):
    """Append a `rule-change` item for every agreed label the changed rule could move.

    `apply` already reads such an item like any other: `ok` keeps the agreed label, a JSON
    value replaces it, `drop` empties it. `propose --key` and `judge --key` then settle them.
    Run it once per batch; a second run finds nothing new to add.
    """
    run_dir, items, picks, summary, queue_text = load_run(args.run)
    merged = json.loads((run_dir / "merged.json").read_text())
    decisions = dict(parse_queue(queue_text))
    skip = out_of_scope_goldens(items, decisions)
    if args.key == "alternative_group":
        return recheck_groups(args, run_dir, items, picks, queue_text, merged, decisions, skip)
    new = rule_change_items(items, merged, picks, args.key, skip)
    first = len(items) + 1
    print(
        f"{len(new)} agreed `{args.key}` labels in postings naming more than one level"
        + (f" -> items {first}-{first + len(new) - 1}" if new else "")
    )
    for n, item in enumerate(new, first):
        print(f"  [{n}] {item['golden_id']}  {fmt_value('attribute', item['a'])}")
    if args.dry_run or not new:
        return
    numbered = list(enumerate(new, first))
    (run_dir / "items.json").write_text(
        json.dumps(items + new, indent=2, ensure_ascii=False) + "\n"
    )
    (run_dir / "review_queue.md").write_text(
        queue_text.rstrip("\n") + "\n\n" + "\n".join(render_item(n, i) for n, i in numbered)
    )
    adj = load_adjudication(run_dir)
    adj.setdefault("rule_change", []).append(
        {"key": args.key, "rule": "lowest level named (HIR-245)", "items": [n for n, _ in numbered]}
    )
    save_adjudication(run_dir, adj)


def recheck_groups(args, run_dir, items, picks, queue_text, merged, decisions, skip):
    """Append one `groups` item per posting, for `propose --key alternative_group` and
    `judge --key alternative_group` to settle (HIR-387). For a batch merged before HIR-388,
    whose merge kept no groups: without this no Golden from it is scored on grouping. For a
    batch merged since, postings where the labelers agreed on non-empty groups or split are
    already settled or queued, and this queues the rest (where neither marked any)."""
    new, nothing = groups_items(items, merged, picks, decisions, skip)
    first = len(items) + 1
    print(
        f"{len(new)} postings with two or more skills to group"
        + (f" -> items {first}-{first + len(new) - 1}" if new else "")
        + f"; {len(nothing)} with fewer, nothing to group"
    )
    for n, item in enumerate(new, first):
        print(f"  [{n}] {item['golden_id']}  {len(item['skills'])} skills")
    if args.dry_run or not (new or nothing):
        return
    numbered = list(enumerate(new, first))
    if new:
        (run_dir / "items.json").write_text(
            json.dumps(items + new, indent=2, ensure_ascii=False) + "\n"
        )
        (run_dir / "review_queue.md").write_text(
            queue_text.rstrip("\n") + "\n\n" + "\n".join(render_item(n, i) for n, i in numbered)
        )
    adj = load_adjudication(run_dir)
    record = adj.setdefault(
        "groups",
        {"rule": f"LABELING.md `{GROUPS_HEADING}` (HIR-251)", "items": [], "nothing_to_group": []},
    )
    record["items"] += [n for n, _ in numbered]
    record["nothing_to_group"] = sorted(set(record["nothing_to_group"]) | set(nothing))
    save_adjudication(run_dir, adj)


def kv(text: str) -> tuple[str, int]:
    key, _, n = text.partition("=")
    if not n.isdigit():
        raise argparse.ArgumentTypeError(f"expected NAME=N, got {text!r}")
    return key, int(n)


def cmd_third(args):
    """A blind third labeler over the postings behind the agreed spot-check labels.

    Same prompt as A and B, the whole posting, no sight of their answers - so where it lands
    on the same label, three independent readers agree, and where it does not, a person
    looks. This is a labeler check, not the human spot-check: a third model agreeing is still
    not a person reading the posting, so the labels it confirms stay `*_reviewed: false`.
    """
    run_dir, items, picks, summary, queue_text = load_run(args.run)
    decisions = dict(parse_queue(queue_text))
    check_extra_model("third labeler", args.model, [summary["model_a"], summary["model_b"]])
    skip = out_of_scope_goldens(items, decisions)

    tax = Taxonomy.load()
    prompt = labeler_prompt(PROMPT_FILE.read_text(), GUIDE_FILE.read_text(), tax)
    prompt_sha = ng.sha(prompt)
    raw_dir = run_dir / "raw"

    targets = []
    for n, item in enumerate(items, 1):
        if item["reason"] != "spot-check" or item["golden_id"] in skip:
            continue
        if skipped_key(item, set(args.skip_key or ())):
            continue
        if decisions.get(n, "?") not in ("?", "") or (args.items and n not in args.items):
            continue
        targets.append((n, item))
    needed = sorted({item["golden_id"] for _, item in targets})
    print(
        f"{len(targets)} agreed spot-check labels over {len(needed)} postings; "
        f"third labeler `{args.model}` ({args.provider})"
    )
    if not targets:
        return

    # The comparison only means anything if C is asked what A and B were asked. LABELING.md
    # and the taxonomy are inlined into the prompt, so an edit since the run would make a
    # disagreement here indistinguishable from a rule change.
    for gid in needed:
        was = json.loads((raw_dir / f"{gid}.A.json").read_text()).get("prompt_sha256")
        if was != prompt_sha:
            raise SystemExit(
                f"the labeler prompt has changed since this run ({gid}: {was} -> {prompt_sha}). "
                f"A third labeler asked a different question cannot be compared with A and B; "
                f"check out the LABELING.md and taxonomy/skills.json of the run first."
            )
    if args.dry_run:
        return

    client, failed, problems = None, [], []
    parsed_by_gid: dict[str, dict] = {}
    for gid in needed:
        path = raw_dir / f"{gid}.C.json"
        record = None
        if path.exists():
            cached = json.loads(path.read_text())
            if (
                cached.get("model") == args.model
                and cached.get("posting_sha256") == ng.sha(picks[gid]["job_description"])
                and cached.get("prompt_sha256") == prompt_sha
            ):
                record = cached
        if record is None:
            if client is None:
                client = make_client(args.provider)
            print(f"  labeling {gid} with C ({args.model})", flush=True)
            record = label_posting(
                picks[gid]["job_description"], prompt, args.provider, args.model, client
            )
            record |= {
                "labeler": "C",
                "posting_sha256": ng.sha(picks[gid]["job_description"]),
                "prompt_sha256": prompt_sha,
            }
            path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        if record.get("error"):
            failed.append(f"{gid}: {record['error']}")
            continue
        parsed_by_gid[gid] = record["parsed"]
        for p in auto_check(record["parsed"], picks[gid]["job_description"], tax):
            problems.append(f"{gid}: {p['problem'] if isinstance(p, dict) else p}")

    rows, agreed, differences, unlabeled = [], {}, [], []
    for n, item in targets:
        parsed = parsed_by_gid.get(item["golden_id"])
        if parsed is None:
            unlabeled.append(n)
            continue
        agrees, mine = third_agrees(item, parsed)
        rows.append(("skill" if item["kind"] == "skill" else item["key"], agrees))
        if agrees:
            agreed[n] = {
                "n": n,
                "golden_id": item["golden_id"],
                "kind": item["kind"],
                "key": item["key"],
                "reason": item["reason"],
                "mode": "third",
                "by": "model",
                "model": args.model,
                "decision": "ok",
            }
        else:
            differences.append(
                {
                    "n": n,
                    "golden_id": item["golden_id"],
                    "kind": item["kind"],
                    "key": item["key"],
                    "agreed": item.get("a") or item.get("b"),
                    "third": mine,
                }
            )

    check = {
        "model": args.model,
        "provider": args.provider,
        "prompt_sha256": prompt_sha,
        "n_items": len(rows),
        "agreed": len(agreed),
        "differed": len(differences),
        "rate": len(differences) / len(rows) if rows else None,
        "wilson_95": list(wilson(len(differences), len(rows))) if rows else None,
        "by_field": by_field(rows),
        "differences": differences,
        "auto_check_problems": problems,
        "failed": failed,
        "not_compared": unlabeled,
    }
    (run_dir / "third_check.json").write_text(
        json.dumps(check, indent=2, ensure_ascii=False) + "\n"
    )

    if agreed and not args.no_record:
        (run_dir / "review_queue.md").write_text(
            write_decisions(queue_text, {n: "ok" for n in agreed})
        )
        adj = load_adjudication(run_dir)
        adj["third_labeler"] = {
            k: check[k]
            for k in (
                "model",
                "provider",
                "n_items",
                "agreed",
                "differed",
                "rate",
                "wilson_95",
                "by_field",
            )
        }
        adj["items"].update({str(n): v for n, v in agreed.items()})
        save_adjudication(run_dir, adj)

    lo, hi = check["wilson_95"] or (0.0, 0.0)
    rate = "\u2014" if check["rate"] is None else f"{check['rate']:.3f}"
    print(
        f"\nthird labeler differed on {len(differences)}/{len(rows)} agreed labels "
        f"({rate}, Wilson 95% [{lo:.3f}, {hi:.3f}])"
    )
    print(f"{'field':<12}{'n':>5}{'agreed':>8}{'differed':>10}{'rate':>8}")
    for name, slot in sorted(check["by_field"].items()):
        print(
            f"{name:<12}{slot['n']:>5}{slot['agreed']:>8}{slot['differed']:>10}{slot['rate']:>8.3f}"
        )
    if differences:
        print(f"\n{len(differences)} left at `?` for you:")
        for d in differences:
            third = (
                "(did not label this)" if d["third"] is None else fmt_value(d["kind"], d["third"])
            )
            print(f"\n  [{d['n']}] {d['golden_id']} {d['kind']} `{d['key']}`")
            print(f"      agreed by A and B: {fmt_value(d['kind'], d['agreed'])}")
            print(f"      third labeler:     {third}")
    if not args.no_record:
        print(
            f"\n{len(agreed)} recorded `ok` on three-way agreement (by=model, not a human "
            f"spot-check)."
        )
    for label, rows_ in (("FAILED", failed), ("auto-check problems", problems)):
        if rows_:
            print(f"\n{label}:\n" + "\n".join("  " + r for r in rows_))


def cmd_sample(args):
    """Draw the spot-check sample from the labels all three labelers agreed on.

    This is the number that matters, and the only one a person's attention buys: three models
    agreeing is still three models. The sample is seeded, its items go back to `?` so apply
    cannot pass without them, and the record names who answered them, so an error rate a
    model produced is never read as one a person produced.
    """
    run_dir, items, picks, summary, queue_text = load_run(args.run)
    adj = load_adjudication(run_dir)
    pool = [int(n) for n, v in adj.get("items", {}).items() if v.get("mode") == "third"]
    by = args.answered_by
    if not pool:
        raise SystemExit(
            f"no three-way-agreed labels in {run_dir / 'adjudication.json'}; "
            f"run `third --run {args.run}` first."
        )
    if adj.get("spot_check_sample") and not args.force:
        drawn = adj["spot_check_sample"]
        raise SystemExit(
            f"this run already has a spot-check sample of {len(drawn['items'])} "
            f"(seed {drawn['seed']}, answered by {drawn.get('answered_by')}): "
            f"{drawn['items']}. Pass --force to draw a new one."
        )

    chosen = human_sample_pick(pool, args.n, args.seed)
    by_n = {n: item for n, item in enumerate(items, 1)}
    if not args.dry_run:
        (run_dir / "review_queue.md").write_text(reset_decisions(queue_text, chosen))
        adj["spot_check_sample"] = {
            "n": len(chosen),
            "asked": args.n,
            "seed": args.seed,
            "pool": len(pool),
            "items": chosen,
            "answered_by": by,
        }
        for n in chosen:
            # No longer a model's call: a person is about to read the posting for this one.
            # `mode` stays "third" - the label is still one all three agreed on, and it is what
            # the pool is drawn from, so a redraw must still see it.
            adj["items"][str(n)] |= {
                "by": "human" if by == "human" else "model",
                "answered_by": by,
                "third_agreed": True,
                "decision": None,
            }
        save_adjudication(run_dir, adj)

    print(
        f"spot-check for {by}: {len(chosen)} of {len(pool)} three-way-agreed labels, "
        f"seed {args.seed}\n"
    )
    for n in chosen:
        item = by_n[n]
        print(f"[{n}] {item['golden_id']} - {item['kind']} `{item['key']}`")
        print(f"    > {item['excerpt']}")
        print(f"    agreed label: {fmt_value(item['kind'], item.get('a') or item.get('b'))}\n")
    if not args.dry_run:
        print(
            f"These {len(chosen)} are back at `?` in {run_dir / 'review_queue.md'}; "
            f"{by} answers each one `ok` or what it should be."
        )


def item_range(text: str) -> set[int]:
    """`30-121` or `30,33,41` as a set of item numbers."""
    out: set[int] = set()
    for part in text.split(","):
        lo, dash, hi = part.partition("-")
        if not lo.strip().isdigit() or (dash and not hi.strip().isdigit()):
            raise argparse.ArgumentTypeError(f"expected N or N-M, got {part!r}")
        out |= set(range(int(lo), int(hi or lo) + 1))
    return out


def renumber_plan(run_dir: Path, start: int | None) -> dict[str, str]:
    """Which Golden id each posting in a run moves to, in the run's own pick order.

    `start` defaults to the first id no Golden and no excluded entry holds, which is what
    the apply refusal tells you to renumber from. An id already on disk for a different
    posting is the very thing this fixes, so the plan refuses to aim at one.
    """
    picks = json.loads((run_dir / "picks.json").read_text())
    old = [p["golden_id"] for p in picks]
    if len(set(old)) != len(old):
        raise SystemExit(
            f"{run_dir.name} uses the same Golden id for two postings: "
            f"{sorted(i for i in set(old) if old.count(i) > 1)}"
        )
    top = ng.existing()[1]
    first = top + 1 if start is None else start
    plan = {gid: f"golden_{first + i:03d}" for i, gid in enumerate(old)}
    by_sha = {p["golden_id"]: p["source_sha256"] for p in picks}
    clash = []
    for gid, new in plan.items():
        path = GOLDENS / f"{new}.json"
        if not path.exists():
            continue
        held = json.loads(path.read_text())
        if (held.get("source_sha256") or "") != by_sha[gid]:
            clash.append(f"  {new} is already {held.get('company')!r}")
    if clash:
        raise SystemExit(
            f"renumbering {run_dir.name} from golden_{first:03d} would land on "
            f"ids that hold other postings:\n"
            + "\n".join(clash)
            + f"\n\nThe highest id in use is golden_{top:03d}; renumber from "
            f"golden_{top + 1:03d} instead."
        )
    return plan


def cmd_renumber(args):
    """Move a run's postings onto free Golden ids, so applying it overwrites nothing.

    Every labeling run numbers its picks from the highest Golden that existed when it
    started, so two runs begun before either applied claim the same ids and the second to
    apply would overwrite the first (HIR-167). `apply` refuses and sends you here. The ids
    appear in every file of the run directory and in the names of the cached labeler
    replies, so the run is rewritten whole. The decisions in review_queue.md are keyed by
    item number, not by id, so renumbering leaves them exactly where they were.
    """
    run_dir = RUNS / args.run
    if not run_dir.is_dir():
        raise SystemExit(f"no such run: {run_dir}")
    plan = renumber_plan(run_dir, args.start)
    moves = {old: new for old, new in plan.items() if old != new}
    if not moves:
        print(f"{args.run}: already numbered from {min(plan.values())}; nothing to do")
        return
    print(f"{args.run}: {len(moves)} postings move")
    for old, new in sorted(moves.items()):
        print(f"  {old} -> {new}")
    if args.dry_run:
        print("\n(dry run) nothing written")
        return

    # One pass per file with a callback, so a plan that moves an id onto another id of the
    # same run can never rewrite the same text twice.
    pattern = re.compile(r"golden_\d{3}")
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file() or path.suffix not in (".json", ".md"):
            continue
        text = path.read_text()
        fixed = pattern.sub(lambda m: plan.get(m.group(0), m.group(0)), text)
        if fixed != text:
            path.write_text(fixed)
    # Renamed in two steps: a plan is free to move golden_050 onto golden_049's name, and a
    # direct rename would then clobber a file this run still needs.
    raw = run_dir / "raw"
    staged = []
    for path in sorted(raw.glob("golden_*")) if raw.is_dir() else []:
        gid, rest = path.name.split(".", 1)
        new = plan.get(gid)
        if not new or new == gid:
            continue
        tmp = path.with_name(f"{new}.{rest}.renumbering")
        path.rename(tmp)
        staged.append(tmp)
    for tmp in staged:
        tmp.rename(tmp.with_name(tmp.name.removesuffix(".renumbering")))
    print(f"\nwritten. `apply --run {args.run}` can now be run.")


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    lab = sub.add_parser(
        "label", help="pick, label with A and B, check, merge, write the review queue"
    )
    lab.add_argument("--count", type=int, default=24, help="postings to label (default 24)")
    lab.add_argument(
        "--seed", type=int, default=SEED, help="seeds the picks and the spot-check sample"
    )
    lab.add_argument(
        "--remote-eu",
        type=int,
        default=2,
        help="at least N 'Remote (EU)' postings; their extraction is unmeasured (default 2)",
    )
    lab.add_argument(
        "--german", type=int, default=6, help="at least N German-language postings (default 6)"
    )
    lab.add_argument(
        "--city",
        default=None,
        metavar="CITY",
        help="pick only postings in this city (a city launch checks that city alone)",
    )
    lab.add_argument(
        "--family",
        default=None,
        metavar="TRACK",
        help="pick only postings in this career track, e.g. forward-deployed-engineer"
        " (a track launch checks that track alone)",
    )
    lab.add_argument(
        "--source",
        type=kv,
        action="append",
        default=[],
        metavar="NAME=N",
        help="at least N postings from that feed, repeatable",
    )
    lab.add_argument(
        "--seniority",
        type=kv,
        action="append",
        default=[],
        metavar="LEVEL=N",
        help="at least N at that stored level (intern/junior/mid/senior/none), repeatable",
    )
    lab.add_argument("--provider-a", default="anthropic", choices=sorted(PROVIDERS))
    lab.add_argument(
        "--model-a", default=DEFAULT_MODEL_A, help=f"labeler A (default {DEFAULT_MODEL_A})"
    )
    lab.add_argument("--provider-b", default="openai", choices=sorted(PROVIDERS))
    lab.add_argument(
        "--model-b", default=DEFAULT_MODEL_B, help=f"labeler B (default {DEFAULT_MODEL_B})"
    )
    lab.add_argument(
        "--spot-check",
        type=int,
        default=SPOT_CHECK_N,
        help=f"accepted labels to sample for review (default {SPOT_CHECK_N})",
    )
    lab.add_argument("--run", help="re-merge an existing run from its cached labeler outputs")
    lab.add_argument(
        "--force",
        action="store_true",
        help="with --run: rewrite review_queue.md even though it holds decisions",
    )
    lab.add_argument("--dry-run", action="store_true", help="list the picks and stop")
    lab.set_defaults(fn=cmd_label)

    app = sub.add_parser(
        "apply", help="apply the decisions in review_queue.md and write the Goldens"
    )
    app.add_argument("--run", required=True)
    app.add_argument(
        "--split",
        default="heldout",
        choices=SPLITS,
        help="which eval split these Goldens join (default heldout; `dev` grows the set the gate tunes against, HIR-164)",
    )
    app.add_argument(
        "--only",
        nargs="+",
        metavar="GOLDEN_ID",
        help="write only these Goldens and leave the rest of the batch as it is on "
        "disk; a Golden named here is written even if it was changed since "
        "this run last wrote it (HIR-376)",
    )
    app.add_argument("--dry-run", action="store_true")
    app.set_defaults(fn=cmd_apply)

    ren = sub.add_parser("renumber", help="move a run's postings onto free Golden ids before apply")
    ren.add_argument("--run", required=True)
    ren.add_argument(
        "--start",
        type=int,
        default=None,
        metavar="N",
        help="number from golden_N (default: the first id no Golden and no excluded entry holds)",
    )
    ren.add_argument("--dry-run", action="store_true", help="print the moves and stop")
    ren.set_defaults(fn=cmd_renumber)

    jud = sub.add_parser(
        "judge", help="a third model rules on the undecided items that carry a proposal"
    )
    jud.add_argument("--run", required=True)
    jud.add_argument("--provider", default="google", choices=sorted(PROVIDERS))
    jud.add_argument(
        "--model", default=DEFAULT_MODEL_C, help=f"the judge (default {DEFAULT_MODEL_C})"
    )
    jud.add_argument("--items", type=item_range, help="only these item numbers, e.g. 30-121")
    jud.add_argument(
        "--key",
        action="append",
        metavar="ATTR",
        help="only this attribute's items, its agreed spot-check items included "
        "(e.g. degree, re-read under a changed rule), or alternative_group "
        "for each posting's groups",
    )
    jud.add_argument("--dry-run", action="store_true", help="list what would be judged and stop")
    jud.set_defaults(fn=cmd_judge)

    pro = sub.add_parser(
        "propose", help="a model with no stake writes the PROPOSED lines the judge rules on"
    )
    pro.add_argument("--run", required=True)
    pro.add_argument("--provider", default="anthropic", choices=sorted(PROVIDERS))
    pro.add_argument(
        "--model", default=DEFAULT_PROPOSER, help=f"the proposer (default {DEFAULT_PROPOSER})"
    )
    pro.add_argument("--items", type=item_range, help="only these item numbers, e.g. 30-121")
    pro.add_argument(
        "--skip-key",
        action="append",
        metavar="ATTR",
        help="leave this attribute's items for a person, repeatable (e.g. degree)",
    )
    pro.add_argument(
        "--key",
        action="append",
        metavar="ATTR",
        help="only this attribute's items, its agreed spot-check items included "
        "(e.g. degree, re-read under a changed rule), or alternative_group "
        "for each posting's groups",
    )
    pro.add_argument("--dry-run", action="store_true", help="list what would be proposed and stop")
    pro.set_defaults(fn=cmd_propose)

    thi = sub.add_parser("third", help="a blind third labeler over the agreed spot-check labels")
    thi.add_argument("--run", required=True)
    thi.add_argument("--provider", default="google", choices=sorted(PROVIDERS))
    thi.add_argument(
        "--model", default=DEFAULT_MODEL_C, help=f"the third labeler (default {DEFAULT_MODEL_C})"
    )
    thi.add_argument("--items", type=item_range, help="only these item numbers")
    thi.add_argument(
        "--skip-key",
        action="append",
        metavar="ATTR",
        help="leave this attribute's items for a person, repeatable (e.g. degree)",
    )
    thi.add_argument(
        "--no-record",
        action="store_true",
        help="report the comparison without writing `ok` on three-way agreement",
    )
    thi.add_argument("--dry-run", action="store_true", help="list what would be labeled and stop")
    thi.set_defaults(fn=cmd_third)

    smp = sub.add_parser(
        "sample", help="draw the human spot-check from the three-way-agreed labels"
    )
    smp.add_argument("--run", required=True)
    smp.add_argument("--n", type=int, default=15, help="labels for a person to check (default 15)")
    smp.add_argument("--seed", type=int, default=SEED, help=f"seeds the sample (default {SEED})")
    smp.add_argument(
        "--answered-by",
        default="human",
        metavar="WHO",
        help="who answers it: `human` (the default, and the point of drawing one) "
        "or a model id, which keeps what it confirms out of `*_reviewed`",
    )
    smp.add_argument("--force", action="store_true", help="draw a new sample over an existing one")
    smp.add_argument("--dry-run", action="store_true", help="print the sample without recording it")
    smp.set_defaults(fn=cmd_sample)

    rec = sub.add_parser("recheck", help="queue the agreed labels a changed rule could move")
    rec.add_argument("--run", required=True)
    rec.add_argument(
        "--key",
        default="degree",
        choices=("degree", "alternative_group"),
        help="degree: queue agreed degrees the lowest-level rule could move; "
        'alternative_group: queue each posting\'s "any one of" groups',
    )
    rec.add_argument("--dry-run", action="store_true", help="list what would be added and stop")
    rec.set_defaults(fn=cmd_recheck)

    args = ap.parse_args(argv)
    return args.fn(args)


def load_settings():
    """Keys and the database path, read only when run as a script, never at import."""
    from app.env import load_env

    load_env()  # the real environment wins, then this checkout's .env, then the main checkout's
    if os.environ.get("HIRING_RADAR_DB"):
        ng.DB = Path(os.environ["HIRING_RADAR_DB"])


if __name__ == "__main__":
    load_settings()
    main()
