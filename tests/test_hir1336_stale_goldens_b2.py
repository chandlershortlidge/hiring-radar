"""Regression tests for HIR-1336 stale dev goldens batch 2 (golden_020–golden_127)."""

import json
from pathlib import Path

from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent
GOLDENS_DIR = ROOT / "evals" / "goldens"

TARGET_GOLDENS = (
    "golden_020",
    "golden_063",
    "golden_067",
    "golden_070",
    "golden_072",
    "golden_074",
    "golden_075",
    "golden_077",
    "golden_127",
)

# (golden_id, skill_id) -> (requirement, raw_text, alternative_group)
EXPECTED_ADDITIONS = {
    ("golden_020", "machine-learning"): ("required", "ML libraries", None),
    ("golden_063", "data-governance"): ("nice_to_have", "usage controls, data governance", None),
    ("golden_067", "structured-outputs"): ("nice_to_have", "structured outputs", None),
    ("golden_070", "ai-deployment"): ("required", "deploying machine learning models", None),
    ("golden_072", "context-engineering"): (
        "required",
        "orchestration and context engineering",
        None,
    ),
    ("golden_072", "datadog"): ("nice_to_have", "Datadog", None),
    ("golden_072", "nestjs"): ("nice_to_have", "Nest.js", None),
    ("golden_074", "azure-ai-foundry"): ("nice_to_have", "n8n, Azure AI Foundry", 4),
    ("golden_075", "azure-openai"): (
        "nice_to_have",
        "idealerweise erste praktische Erfahrung mit Azure OpenAI",
        None,
    ),
    ("golden_077", "data-engineering"): ("required", "Data Engineering", None),
    ("golden_127", "webhooks"): ("nice_to_have", "REST APIs, JSON oder Webhooks", None),
}


def _load_golden(gid: str) -> dict:
    return json.loads((GOLDENS_DIR / f"{gid}.json").read_text())


def test_hir1336_batch2_dev_goldens_schema_sorting_taxonomy_and_audit():
    """All 9 batch-2 goldens are dev-split, sorted, verbatim, taxonomy-valid, and audited."""
    tax = Taxonomy.load()

    for gid in TARGET_GOLDENS:
        golden = _load_golden(gid)
        assert golden["id"] == gid
        assert golden["split"] == "dev", f"{gid} must be in dev split"
        assert golden.get("draft") is not True

        jd = golden["job_description"]
        expected = golden["expected"]
        skill_ids = [c["skill_id"] for c in expected]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: expected must be unique and sorted"

        for crit in expected:
            sid = crit["skill_id"]
            assert sid in tax.skills, f"{gid}: unknown taxonomy skill_id {sid!r}"
            assert crit["requirement"] in ("required", "nice_to_have"), (gid, sid)
            assert crit["raw_text"] in jd, f"{gid}/{sid}: raw_text not verbatim in job_description"

        relabeled = golden.get("relabeled", [])
        matching = [
            entry
            for entry in relabeled
            if entry.get("ticket") == "HIR-1336"
            and entry.get("date") == "2026-12-29"
            and bool(entry.get("reason"))
        ]
        assert matching, f"{gid} missing HIR-1336 2026-12-29 relabeled audit entry with reason"


def test_hir1336_batch2_all_11_added_skills_present_with_exact_labels():
    """All 11 confirmed stale-label additions carry exact requirement, verbatim raw_text, and group."""
    tax = Taxonomy.load()

    for (gid, sid), (req, raw_text, grp) in EXPECTED_ADDITIONS.items():
        assert sid in tax.skills, f"{sid} must exist in Taxonomy.load()"
        golden = _load_golden(gid)
        assert golden["split"] == "dev"
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        assert sid in by_id, f"{gid} missing added skill {sid}"
        crit = by_id[sid]
        assert crit["requirement"] == req, (gid, sid, crit["requirement"])
        assert crit["raw_text"] == raw_text, (gid, sid, crit["raw_text"])
        assert crit["raw_text"] in golden["job_description"], (gid, sid)
        assert crit.get("alternative_group") == grp, (gid, sid, crit.get("alternative_group"))


def test_hir1336_batch2_golden_074_companion_group4_and_contiguous_groups():
    """golden_074 pairs n8n + azure-ai-foundry in group 4, keeps workflow-automation ungrouped,
    and keeps groups 1..4 contiguous."""
    golden = _load_golden("golden_074")
    assert golden["split"] == "dev"
    assert golden.get("groups_reviewed") is True

    by_id = {c["skill_id"]: c for c in golden["expected"]}
    assert by_id["n8n"]["requirement"] == "nice_to_have"
    assert by_id["n8n"]["raw_text"] == "n8n"
    assert by_id["n8n"].get("alternative_group") == 4
    assert by_id["azure-ai-foundry"]["requirement"] == "nice_to_have"
    assert by_id["azure-ai-foundry"]["raw_text"] == "n8n, Azure AI Foundry"
    assert by_id["azure-ai-foundry"].get("alternative_group") == 4
    assert by_id["workflow-automation"].get("alternative_group") is None

    groups: dict[int, list[str]] = {}
    for crit in golden["expected"]:
        gnum = crit.get("alternative_group")
        if gnum is not None:
            assert isinstance(gnum, int) and not isinstance(gnum, bool) and gnum >= 1
            groups.setdefault(gnum, []).append(crit["skill_id"])

    assert sorted(groups) == [1, 2, 3, 4], f"expected contiguous groups 1..4, got {sorted(groups)}"
    for gnum, members in groups.items():
        assert len(members) >= 2, f"golden_074 group {gnum} has < 2 members"
    assert sorted(groups[1]) == ["deep-learning", "machine-learning", "software-engineering"]
    assert sorted(groups[2]) == ["aws", "azure", "gcp"]
    assert sorted(groups[3]) == ["langchain", "langgraph"]
    assert sorted(groups[4]) == ["azure-ai-foundry", "n8n"]


def test_hir1336_batch2_golden_075_removes_stale_parent_openai_api():
    """golden_075 replaces stale parent openai-api with azure-openai per LABELING.md lines 41-45."""
    golden = _load_golden("golden_075")
    assert golden["split"] == "dev"
    by_id = {c["skill_id"]: c for c in golden["expected"]}
    assert "azure-openai" in by_id
    assert by_id["azure-openai"]["requirement"] == "nice_to_have"
    assert (
        by_id["azure-openai"]["raw_text"]
        == "idealerweise erste praktische Erfahrung mit Azure OpenAI"
    )
    assert "openai-api" not in by_id, "stale parent openai-api must be removed from golden_075"


def test_hir1336_batch2_golden_077_promotes_business_intelligence_to_required():
    """golden_077 promotes business-intelligence to required alongside data-engineering (HIR-507)."""
    golden = _load_golden("golden_077")
    assert golden["split"] == "dev"
    assert not golden.get("groups_reviewed")
    by_id = {c["skill_id"]: c for c in golden["expected"]}
    assert by_id["business-intelligence"]["requirement"] == "required"
    assert by_id["business-intelligence"]["raw_text"] == "Business Intelligence"
    assert by_id["data-engineering"]["requirement"] == "required"
    assert by_id["data-engineering"]["raw_text"] == "Data Engineering"
