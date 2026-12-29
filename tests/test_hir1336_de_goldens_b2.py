"""Verification tests for HIR-1336 Data Engineer dev goldens Batch 2 (golden_168–golden_175)."""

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
    r"great[\s-]expectations|metabase|polars|trino)\b",
    re.IGNORECASE,
)

BATCH2_META = {
    "golden_168": (
        4146,
        "6ab2ecded3e16f7b9257131a74d9dc0f13ab0c05428b370c2f7d42b110778bbd",
        "Data Platform Engineer (m/w/d)",
    ),
    "golden_169": (
        2327,
        "89d2583ad91bfb54aabd4b5b714725ef64343e4efd7a2e76c5d1282f5a624c58",
        "Lead Data Platform Engineer",
    ),
    "golden_170": (
        2209,
        "82327e2e995e67ee92bbcd44889e150f1dd37b584da9c7d014a869a627aa8629",
        "Senior Data Engineer- Data & AI Platform (f/m/d)",
    ),
    "golden_171": (
        1592,
        "15368619dd01531b76b7d70f9e9a000326e3e3d16ce8f4a3085c7c0c08d42ad3",
        "Data Engineer – Data Warehouse & AI Foundation (m/w/d)",
    ),
    "golden_172": (
        993,
        "a4609439477a9565b2bfeb6085eb7c75e298159f70a4d52f3258b06a64dca4ea",
        "Data Engineer: Merchant Intelligence Agent",
    ),
    "golden_173": (
        2734,
        "50d062ec42f50ea50adee7540896333833cd34d5900dc2fb7f615cc7ca592da6",
        "Senior AI & Data Engineer, Databricks, Microsoft Fabric, Python, COR7760",
    ),
    "golden_174": (
        4534,
        "9eb9300259299735c65d108d389c53aa3b83dd61721582fc98705006bbf29737",
        "Data Engineer NLP (m/w/d)",
    ),
    "golden_175": (
        5179,
        "eca18c439f96d8bfea2bd8a3d6256e319b42407f74ee6cd0fbf1c85c65546168",
        "Interim - Azure Data Platform Engineer",
    ),
}


def test_hir1336_de_goldens_batch2_schema_taxonomy_and_uniqueness():
    """All 8 Batch 2 Data Engineer dev goldens match golden_156-160 schema, stay v23-only,
    quote verbatim text, carry valid contiguous alternative groups, and have unique SHAs."""
    tax = Taxonomy.load()
    loaded = {}

    for gid, (job_id, sha, title) in BATCH2_META.items():
        path = GOLDENS_DIR / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        g = json.loads(path.read_text())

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
        assert jd.startswith(f"{title}\n\n"), f"{gid}: job_description must open with title"
        assert not V24_TEXT_PATTERNS.search(jd), f"{gid}: unexpected v24 skill mention in JD"
        jd_norm = _norm(jd)

        skill_ids = [c["skill_id"] for c in g["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: skills must be unique and sorted"
        assert not (set(skill_ids) & V24_ONLY_SKILLS), f"{gid}: contains v24-only skill"

        groups: dict[int, list[str]] = {}
        for crit in g["expected"]:
            assert crit["skill_id"] in tax.skills, f"{gid}: unknown skill {crit['skill_id']}"
            assert crit["requirement"] in ("required", "nice_to_have")
            assert crit["raw_text"] in jd, f"{gid}/{crit['skill_id']}: raw_text not verbatim"
            gnum = crit.get("alternative_group")
            if gnum is not None:
                assert isinstance(gnum, int) and not isinstance(gnum, bool) and gnum >= 1
                groups.setdefault(gnum, []).append(crit["skill_id"])

        assert sorted(groups) == list(range(1, len(groups) + 1)), f"{gid}: non-contiguous groups"
        for gnum, members in groups.items():
            assert len(members) >= 2, f"{gid} group {gnum} has fewer than 2 members"

        for sig_key in ("seniority_signal", "german_signal", "degree_signal", "production_signal"):
            sig = g.get(sig_key)
            if sig is not None:
                assert sig in jd, f"{gid}/{sig_key}: signal not verbatim in job_description"
                assert _norm(sig) in jd_norm

        loaded[gid] = g

    # Verify global source_sha256 uniqueness across all goldens + excluded.json.
    seen_shas: dict[str, str] = {}
    for path in sorted(GOLDENS_DIR.glob("golden_*.json")):
        sha = json.loads(path.read_text())["source_sha256"]
        assert sha not in seen_shas, f"duplicate sha {sha}: {seen_shas[sha]} & {path.name}"
        seen_shas[sha] = path.name
    excluded = json.loads((GOLDENS_DIR / "excluded.json").read_text())["excluded"]
    for entry in excluded:
        sha = entry["source_sha256"]
        assert sha not in seen_shas, (
            f"duplicate sha {sha}: {seen_shas[sha]} & excluded.json/{entry['golden_id']}"
        )
        seen_shas[sha] = f"excluded.json/{entry['golden_id']}"


def test_hir1336_de_goldens_batch2_harmonized_attributes_and_rulings():
    """Lock in harmonized title-derived seniority and key LABELING.md rulings for Batch 2."""
    by_gid = {gid: json.loads((GOLDENS_DIR / f"{gid}.json").read_text()) for gid in BATCH2_META}
    skills_by_gid = {gid: {c["skill_id"]: c for c in g["expected"]} for gid, g in by_gid.items()}

    # golden_168 (job 4146): 3-5 Jahre midpoint -> mid/inferred; German min B1 -> required;
    # consuming APIs omitted; dbt/Airflow responsibilities-only omitted.
    assert by_gid["golden_168"]["seniority"] == "mid"
    assert by_gid["golden_168"]["seniority_basis"] == "inferred"
    assert by_gid["golden_168"]["german"] == "required"
    assert by_gid["golden_168"]["production"] == "required"
    assert "apis" not in skills_by_gid["golden_168"]
    assert "dbt" not in skills_by_gid["golden_168"]
    assert "airflow" not in skills_by_gid["golden_168"]

    # golden_169 (job 2327): extraction_input prepends "Lead Data Platform Engineer" ->
    # senior/stated from title rather than senior/inferred from 5+ years; tightened raw_text.
    assert by_gid["golden_169"]["seniority"] == "senior"
    assert by_gid["golden_169"]["seniority_basis"] == "stated"
    assert by_gid["golden_169"]["seniority_signal"] == "Lead Data Platform Engineer"
    assert by_gid["golden_169"]["production"] == "required"
    assert skills_by_gid["golden_169"]["data-pipelines"]["raw_text"] == "ingestion, orchestration"

    # golden_170 (job 2209): Senior stated; stack-only & single-ID alternatives nice_to_have.
    assert by_gid["golden_170"]["seniority"] == "senior"
    assert by_gid["golden_170"]["seniority_basis"] == "stated"
    assert by_gid["golden_170"]["degree"] == "master"
    assert by_gid["golden_170"]["degree_requirement"] == "nice_to_have"
    assert skills_by_gid["golden_170"]["bigquery"]["requirement"] == "required"
    assert skills_by_gid["golden_170"]["airflow"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_170"]["gcp"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_170"]["claude-code"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_170"]["github-actions"]["requirement"] == "nice_to_have"

    # golden_171 (job 1592): German prose with no language requirement -> german=None (HIR-535);
    # "Zugriffsrechte" maps to required access-control (17 skills total).
    assert by_gid["golden_171"]["seniority"] is None
    assert by_gid["golden_171"]["german"] is None
    assert by_gid["golden_171"]["degree"] == "bachelor"
    assert by_gid["golden_171"]["degree_or_equivalent"] is True
    assert by_gid["golden_171"]["production"] == "required"
    assert len(by_gid["golden_171"]["expected"]) == 17
    assert skills_by_gid["golden_171"]["access-control"] == {
        "skill_id": "access-control",
        "requirement": "required",
        "raw_text": "Zugriffsrechte",
    }

    # golden_172 (job 993): clickhouse required (Must-have beats Nice-to-have); no apis.
    assert by_gid["golden_172"]["seniority"] is None
    assert skills_by_gid["golden_172"]["clickhouse"]["requirement"] == "required"
    assert "apis" not in skills_by_gid["golden_172"]

    # golden_173 (job 2734): Senior stated; broad cloud stays outside group 1;
    # "pipeline development" maps to required data-pipelines (10 skills total); no ai-ml.
    assert by_gid["golden_173"]["seniority"] == "senior"
    assert by_gid["golden_173"]["seniority_basis"] == "stated"
    assert len(by_gid["golden_173"]["expected"]) == 10
    assert skills_by_gid["golden_173"]["cloud"].get("alternative_group") is None
    assert skills_by_gid["golden_173"]["azure"]["alternative_group"] == 1
    assert skills_by_gid["golden_173"]["databricks"]["alternative_group"] == 1
    assert skills_by_gid["golden_173"]["microsoft-fabric"]["alternative_group"] == 1
    assert skills_by_gid["golden_173"]["data-pipelines"] == {
        "skill_id": "data-pipelines",
        "requirement": "required",
        "raw_text": "pipeline development",
    }
    assert "ai-ml" not in skills_by_gid["golden_173"]

    # golden_174 (job 4534): 5+ years -> senior/inferred; German nice_to_have; HIR-507 single-IDs;
    # tightened raw_texts for sql, rag, and knowledge-graphs.
    assert by_gid["golden_174"]["seniority"] == "senior"
    assert by_gid["golden_174"]["seniority_basis"] == "inferred"
    assert by_gid["golden_174"]["german"] == "nice_to_have"
    assert by_gid["golden_174"]["degree"] == "master"
    assert by_gid["golden_174"]["degree_requirement"] == "required"
    assert by_gid["golden_174"]["degree_or_equivalent"] is False
    assert skills_by_gid["golden_174"]["data-engineering"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_174"]["terraform"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_174"]["sql"]["raw_text"] == "SQL"
    assert skills_by_gid["golden_174"]["rag"]["raw_text"] == "RAG"
    assert skills_by_gid["golden_174"]["knowledge-graphs"]["raw_text"] == "Knowledge Graphs"

    # golden_175 (job 5179): Dutch "Interim" != intern; "Aantoonbare ervaring" -> mid/inferred;
    # "Azure cloud services" maps to azure only (no parent cloud, 10 skills total).
    assert by_gid["golden_175"]["seniority"] == "mid"
    assert by_gid["golden_175"]["seniority_basis"] == "inferred"
    assert len(by_gid["golden_175"]["expected"]) == 10
    assert "cloud" not in skills_by_gid["golden_175"]
    assert skills_by_gid["golden_175"]["azure"]["requirement"] == "required"
    assert skills_by_gid["golden_175"]["apis"]["requirement"] == "required"
    for sid in ("azure-devops", "databricks", "terraform"):
        assert skills_by_gid["golden_175"][sid]["alternative_group"] == 1
