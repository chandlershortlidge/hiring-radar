"""Validation tests for HIR-1336 stale dev goldens Batch 1 (golden_001..golden_019)."""

import json
from pathlib import Path

from app.extract import _norm
from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent
GOLDENS_DIR = ROOT / "evals" / "goldens"

# 9 dev goldens, 13 confirmed stale-label ADDs from HIR-1336 --extras-judge audit.
BATCH1_ADDS: dict[str, list[tuple[str, str, str]]] = {
    "golden_001": [
        (
            "machine-learning",
            "required",
            "with data and AI, machine learning, or software development",
        ),
    ],
    "golden_003": [
        (
            "aws-s3",
            "nice_to_have",
            "AWS (Lambda, S3, ECS, and more)",
        ),
    ],
    "golden_004": [
        ("testing", "required", "test automation"),
    ],
    "golden_005": [
        ("testing", "required", "testing"),
    ],
    "golden_006": [
        ("ai-deployment", "required", "deployment of AI applications"),
        ("chain-of-thought", "required", "Chain-of-Thought"),
        ("tool-calling", "required", "Tool Use"),
    ],
    "golden_008": [
        ("testing", "required", "comprehensive testing"),
    ],
    "golden_012": [
        ("context-engineering", "required", "context engineering"),
        ("testing", "required", "testing practices"),
    ],
    "golden_017": [
        ("data-pipelines", "required", "data pipelines"),
    ],
    "golden_019": [
        ("agent-state-management", "required", "state management"),
        ("tool-calling", "required", "tool use"),
    ],
}


def test_hir1336_stale_goldens_b1_expected_adds_verbatim_and_taxonomy() -> None:
    """All 13 added skills across the 9 dev goldens exist in Taxonomy.load(), carry the
    exact requirement and verbatim raw_text, keep expected sorted & unique, remain split=='dev',
    and carry a 2026-12-29 HIR-1336 relabeled audit entry."""
    tax = Taxonomy.load()
    total_adds = 0

    for gid, adds in BATCH1_ADDS.items():
        path = GOLDENS_DIR / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        golden = json.loads(path.read_text(encoding="utf-8"))

        assert golden["id"] == gid
        assert golden["split"] == "dev", f"{gid} must stay split=='dev'"

        jd = golden["job_description"]
        jd_norm = _norm(jd)

        skill_ids = [c["skill_id"] for c in golden["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: expected must be sorted & unique"

        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for crit in golden["expected"]:
            assert crit["skill_id"] in tax.skills, f"{gid}: unknown skill {crit['skill_id']}"
            assert crit["requirement"] in ("required", "nice_to_have")
            assert crit["raw_text"] in jd, f"{gid}/{crit['skill_id']}: raw_text not verbatim"
            assert _norm(crit["raw_text"]) in jd_norm, (
                f"{gid}/{crit['skill_id']}: normalized raw_text missing"
            )

        added_skill_ids = []
        for sid, req, raw_text in adds:
            total_adds += 1
            added_skill_ids.append(sid)
            assert sid in tax.skills, f"{sid} not in Taxonomy.load()"
            assert sid in by_id, f"{gid} missing added skill {sid}"
            crit = by_id[sid]
            assert crit["requirement"] == req, f"{gid}/{sid}: expected {req}, got {crit}"
            assert crit["raw_text"] == raw_text, f"{gid}/{sid}: raw_text mismatch"
            assert raw_text in jd, f"{gid}/{sid}: raw_text not verbatim in job_description"
            assert _norm(raw_text) in jd_norm, f"{gid}/{sid}: normalized raw_text missing"

        relabeled = golden.get("relabeled", [])
        matching_entries = [
            r for r in relabeled if r.get("ticket") == "HIR-1336" and r.get("date") == "2026-12-29"
        ]
        assert matching_entries, f"{gid}: missing HIR-1336 2026-12-29 relabeled entry"
        entry = matching_entries[-1]
        assert entry.get("reason"), f"{gid}: relabeled entry missing reason"
        assert sorted(entry.get("skill_ids", [])) == sorted(added_skill_ids), (
            f"{gid}: relabeled skill_ids mismatch"
        )

    assert len(BATCH1_ADDS) == 9
    assert total_adds == 13


def test_hir1336_stale_goldens_b1_golden003_aws_s3_matches_siblings() -> None:
    """In golden_003, aws-s3 matches sibling tech-stack entries amazon-ecs and aws-lambda
    (nice_to_have, identical verbatim raw_text, no alternative_group)."""
    g003 = json.loads((GOLDENS_DIR / "golden_003.json").read_text(encoding="utf-8"))
    by_id = {c["skill_id"]: c for c in g003["expected"]}
    for sid in ("amazon-ecs", "aws-lambda", "aws-s3"):
        assert by_id[sid]["requirement"] == "nice_to_have"
        assert by_id[sid]["raw_text"] == "AWS (Lambda, S3, ECS, and more)"
        assert "alternative_group" not in by_id[sid]
    assert "S3" in by_id["aws-s3"]["raw_text"]
