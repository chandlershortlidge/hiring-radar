"""Validation tests for HIR-1336 Data Engineer dev goldens Batch 1 (golden_161..golden_167)."""

import json
import re
from pathlib import Path

from app.extract import _norm
from app.taxonomy import Taxonomy

ROOT = Path(__file__).resolve().parent.parent
GOLDENS_DIR = ROOT / "evals" / "goldens"

V24_ONLY_SKILLS = frozenset(
    {
        "airbyte",
        "amazon-athena",
        "amazon-kinesis",
        "apache-beam",
        "apache-hudi",
        "apache-iceberg",
        "duckdb",
        "fivetran",
        "great-expectations",
        "metabase",
        "polars",
        "trino",
    }
)

V24_TEXT_PATTERNS = re.compile(
    r"\b(?:airbyte|athena|kinesis|apache\s+beam|hudi|iceberg|duckdb|fivetran|"
    r"great\s+expectations|metabase|polars|trino)\b",
    re.IGNORECASE,
)

BATCH1_META = {
    "golden_161": (
        5220,
        "e56e2c46d5a49c34829db8c865a92ef22308fc5e97dca0cbfed62941e524f1c7",
    ),
    "golden_162": (
        4824,
        "7f8b3cf4e99c603e11579763a5a2ec6a2b1b921bc5e3936db787d4eff40f8cd1",
    ),
    "golden_163": (
        5027,
        "88295ce611a6d16bbaa870c7b4bf403c81aea49f7ab1d14a01c97321f1a1339b",
    ),
    "golden_164": (
        2992,
        "c6438b658b3155b96315d61d11d518d1f12cd4ebc8b97f5f81c0094ef6466fcb",
    ),
    "golden_165": (
        2294,
        "570e8bd5ceb16c3e3cffb9c7309f91834d187a6dfc59191640b1f6dc2440ee4d",
    ),
    "golden_166": (
        2132,
        "454638521a4941e710035d06556dac7413f9f787c53863cc4d797cbe7e18a3e9",
    ),
    "golden_167": (
        1000,
        "b4b1f37a544135347b052c4478ec3f05ef422f32397911ae7ea465a21153cc3b",
    ),
}

EXPECTED_GROUPS = {
    "golden_161": {1: ["java", "python", "scala"]},
    "golden_162": {
        1: ["data-science", "software-engineering"],
        2: ["nosql", "relational-databases"],
        3: ["a2a", "google-adk", "langchain", "langgraph", "mcp"],
    },
    "golden_163": {
        1: ["cloud", "data-engineering", "data-warehousing"],
        2: ["embeddings", "rag"],
        3: ["claude-code", "codex"],
        4: ["aws", "azure", "gcp"],
        5: ["aws-bedrock", "aws-s3", "azure-data-lake-storage", "azure-openai"],
        6: ["airflow", "dagster"],
        7: ["mcp", "streamlit"],
    },
    "golden_164": {
        1: ["model-serving", "openai-api"],
        2: ["triton-inference-server", "vllm"],
    },
    "golden_165": {
        1: ["apache-spark", "ray"],
        2: ["kubernetes", "slurm"],
    },
    "golden_166": {
        1: ["data-engineering", "software-engineering"],
        2: [
            "apache-spark",
            "databricks",
            "kafka",
            "microsoft-fabric",
            "relational-databases",
            "snowflake",
        ],
    },
    "golden_167": {},
}


def test_hir1336_batch1_schema_quotes_groups_and_v23_purity() -> None:
    """All 7 Batch 1 Data Engineer dev goldens match golden_156 schema, contain only
    taxonomy v23 skills (zero v24 mentions), carry verbatim quotes/signals, and have
    valid contiguous alternative groups."""
    tax = Taxonomy.load()
    reference_keys = list(json.loads((GOLDENS_DIR / "golden_156.json").read_text()).keys())

    for gid, (job_id, sha) in BATCH1_META.items():
        path = GOLDENS_DIR / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        g = json.loads(path.read_text())

        assert list(g.keys()) == reference_keys, f"{gid}: schema keys mismatch golden_156"
        assert g["id"] == gid
        assert g["split"] == "dev"
        assert g.get("draft") is not True
        assert "relabeled" not in g
        assert g["seniority_reviewed"] is False
        assert g["production_reviewed"] is False
        assert g["attrs_reviewed"] is False
        assert g["groups_reviewed"] is True
        assert g["source_job_id"] == job_id
        assert g["source_sha256"] == sha

        jd = g["job_description"]
        jd_norm = _norm(jd)
        assert not V24_TEXT_PATTERNS.search(jd), f"{gid}: unexpected v24 skill term in text"

        skill_ids = [c["skill_id"] for c in g["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: skills must be unique and sorted"

        actual_groups: dict[int, list[str]] = {}
        for crit in g["expected"]:
            sid = crit["skill_id"]
            assert sid in tax.skills, f"{gid}: unknown skill {sid}"
            assert sid not in V24_ONLY_SKILLS, f"{gid}: v24-only skill {sid} not allowed in Batch 1"
            assert crit["requirement"] in ("required", "nice_to_have")
            assert crit["raw_text"] in jd, f"{gid}/{sid}: raw_text not verbatim"
            assert _norm(crit["raw_text"]) in jd_norm, f"{gid}/{sid}: normalized quote missing"
            gnum = crit.get("alternative_group")
            if gnum is not None:
                assert isinstance(gnum, int) and not isinstance(gnum, bool) and gnum >= 1
                actual_groups.setdefault(gnum, []).append(sid)

        assert sorted(actual_groups) == list(range(1, len(actual_groups) + 1)), (
            f"{gid}: non-contiguous groups"
        )
        for gnum, members in actual_groups.items():
            assert len(members) >= 2, f"{gid}: group {gnum} has fewer than 2 members"
            actual_groups[gnum] = sorted(members)
        assert actual_groups == EXPECTED_GROUPS[gid], f"{gid}: alternative_group mismatch"

        for sig_key in ("seniority_signal", "german_signal", "degree_signal", "production_signal"):
            sig = g.get(sig_key)
            if sig is not None:
                assert sig in jd, f"{gid}/{sig_key}: signal not verbatim"
                assert _norm(sig) in jd_norm, f"{gid}/{sig_key}: normalized signal missing"


def test_hir1336_batch1_key_attribute_and_skill_rulings() -> None:
    """Lock in key labeling rulings across Batch 1, including golden_167 wrapped title
    re-verification (HIR-535, Rule 2, Rule 5, HIR-87) and HIR-507 / HIR-243 / HIR-245."""
    g161 = json.loads((GOLDENS_DIR / "golden_161.json").read_text())
    assert g161["seniority"] is None
    assert g161["german"] == "required"
    assert g161["degree"] == "bachelor"
    assert g161["degree_or_equivalent"] is True
    assert g161["production"] is None

    g162 = json.loads((GOLDENS_DIR / "golden_162.json").read_text())
    g162_by_id = {c["skill_id"]: c for c in g162["expected"]}
    assert g162["seniority"] == "mid"
    assert g162["seniority_basis"] == "inferred"
    assert g162["degree"] == "master"
    assert g162["degree_requirement"] == "nice_to_have"
    assert g162["production"] == "required"
    assert g162_by_id["aws"]["requirement"] == "nice_to_have"
    assert g162_by_id["relational-databases"]["requirement"] == "required"
    assert "sql" not in g162_by_id

    g163 = json.loads((GOLDENS_DIR / "golden_163.json").read_text())
    assert g163["seniority"] == "mid"
    assert g163["seniority_basis"] == "inferred"
    assert g163["german"] == "required"
    assert g163["production"] == "required"

    g164 = json.loads((GOLDENS_DIR / "golden_164.json").read_text())
    g164_by_id = {c["skill_id"]: c for c in g164["expected"]}
    assert g164["seniority"] == "senior"
    assert g164["seniority_basis"] == "stated"
    assert g164["production"] == "required"
    for sid in ("docling", "llmops", "pgvector"):
        assert g164_by_id[sid]["requirement"] == "nice_to_have"

    g165 = json.loads((GOLDENS_DIR / "golden_165.json").read_text())
    g165_by_id = {c["skill_id"]: c for c in g165["expected"]}
    assert g165["seniority"] == "senior"
    assert g165["production"] is None
    for sid in ("apache-spark", "ray", "kubernetes", "slurm"):
        assert g165_by_id[sid]["requirement"] == "required"
    for sid in ("docker", "vector-databases"):
        assert g165_by_id[sid]["requirement"] == "nice_to_have"
    assert "data-governance" not in g165_by_id
    assert "observability" not in g165_by_id

    g166 = json.loads((GOLDENS_DIR / "golden_166.json").read_text())
    g166_by_id = {c["skill_id"]: c for c in g166["expected"]}
    assert g166["seniority"] == "mid"
    assert g166["german"] == "required"
    assert g166_by_id["python"]["requirement"] == "nice_to_have"
    assert g166_by_id["data-privacy-and-security"]["requirement"] == "nice_to_have"
    assert g166_by_id["relational-databases"]["requirement"] == "required"

    # Job 1000 wrapped via extraction_input(title, description_text)
    g167 = json.loads((GOLDENS_DIR / "golden_167.json").read_text())
    assert g167["job_description"].startswith(
        "Data Engineer / KI-Entwickler (m/w/d) – Geodaten & GIS\n\n"
    )
    assert g167["seniority"] is None
    assert g167["german"] is None
    assert g167["degree"] == "bachelor"
    assert g167["degree_requirement"] == "required"
    assert g167["degree_or_equivalent"] is True
    assert g167["production"] is None
    assert [c["skill_id"] for c in g167["expected"]] == ["python", "software-engineering"]


def test_hir1336_batch1_no_duplicate_source_sha256_across_all_goldens() -> None:
    """Every golden_*.json and excluded.json entry must keep a unique source_sha256."""
    seen: dict[str, str] = {}
    for path in sorted(GOLDENS_DIR.glob("golden_*.json")):
        sha = json.loads(path.read_text())["source_sha256"]
        assert sha not in seen, f"duplicate source_sha256 {sha}: {seen[sha]} & {path.name}"
        seen[sha] = path.name
    excluded = json.loads((GOLDENS_DIR / "excluded.json").read_text())["excluded"]
    for entry in excluded:
        sha = entry["source_sha256"]
        assert sha not in seen, (
            f"duplicate source_sha256 {sha}: {seen[sha]} & excluded.json/{entry['golden_id']}"
        )
        seen[sha] = f"excluded.json/{entry['golden_id']}"
