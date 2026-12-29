"""Verification tests for HIR-1336 Data Engineer dev goldens Batch 3 (golden_176–golden_180)."""

import json
from pathlib import Path

from app.extract import _norm
from app.seniority import settle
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

BATCH3_META = {
    "golden_176": (
        2855,
        "e628bf991a6b8ecad8f3acd0208c842820094621848083309112fa855bcb11a6",
        "Staff Data Platform Engineer",
        {"apache-iceberg", "trino"},
    ),
    "golden_177": (
        2287,
        "f43ea27b62321478c0b08293574ae68ba71fcc8bcea99ce34e6f0bc6c2334aa0",
        "Data Platform Engineer (Mid-Level)",
        {"trino"},
    ),
    "golden_178": (
        112,
        "c15e10a8e58c6096580147456808348daff02a4c82967d5107f63aa7e79607c4",
        "Berater Snowflake Data Engineer - AI & Data (w/m/d)",
        {"apache-iceberg"},
    ),
    "golden_179": (
        4920,
        "5e9ea4f8010dd89a824c2635ce4897c730e24a236a63c455bb8983764ba20033",
        "Senior Data Engineer - Modern Data Platform & AI (all genders)",
        {"amazon-athena"},
    ),
    "golden_180": (
        2232,
        "cf9175bd101f6db33a228d19d9ac33ebf92ef5bf1e0a98be1eb2181490c4b465",
        "Senior Data Platform Engineer",
        {"apache-iceberg"},
    ),
}


def test_hir1336_de_goldens_batch3_schema_taxonomy_and_uniqueness():
    """All 5 Batch 3 Data Engineer dev goldens match golden_161 schema, use v24 skills cleanly,
    quote verbatim text, carry valid contiguous alternative groups, agree with app.seniority.settle,
    and have globally unique source_sha256 values."""
    tax = Taxonomy.load()
    assert tax.version == 24
    ref_keys = list(json.loads((GOLDENS_DIR / "golden_161.json").read_text()).keys())
    assert len(ref_keys) == 25

    for gid, (job_id, sha, title, expected_v24) in BATCH3_META.items():
        path = GOLDENS_DIR / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        g = json.loads(path.read_text())

        assert list(g.keys()) == ref_keys, f"{gid}: schema keys mismatch"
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
        assert "taxonomy v24 (331 skills)" in g["label_note"]

        jd = g["job_description"]
        assert _norm(title) in _norm(jd[:300]), f"{gid}: title missing from opening of JD"
        jd_norm = _norm(jd)

        # Seniority must agree deterministically with app.seniority.settle().
        settled = settle(
            title,
            g["seniority"],
            g["seniority_basis"],
            g["seniority_signal"],
            jd,
        )
        assert settled == (
            g["seniority"],
            g["seniority_basis"],
            g["seniority_signal"],
        ), f"{gid}: settle() mismatch {settled}"

        skill_ids = [c["skill_id"] for c in g["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: skills must be unique and sorted"
        assert (set(skill_ids) & V24_ONLY_SKILLS) == expected_v24, f"{gid}: v24 skill mismatch"

        groups: dict[int, list[tuple[str, str]]] = {}
        for crit in g["expected"]:
            assert crit["skill_id"] in tax.skills, f"{gid}: unknown skill {crit['skill_id']}"
            assert crit["requirement"] in ("required", "nice_to_have")
            assert crit["raw_text"] in jd, f"{gid}/{crit['skill_id']}: raw_text not verbatim"
            gnum = crit.get("alternative_group")
            if gnum is not None:
                assert isinstance(gnum, int) and not isinstance(gnum, bool) and gnum >= 1
                groups.setdefault(gnum, []).append((crit["skill_id"], crit["requirement"]))

        assert sorted(groups) == list(range(1, len(groups) + 1)), f"{gid}: non-contiguous groups"
        for gnum, members in groups.items():
            assert len(members) >= 2, f"{gid} group {gnum} has fewer than 2 members"
            assert len({req for _, req in members}) == 1, (
                f"{gid} group {gnum} has mixed requirements"
            )

        for sig_key in ("seniority_signal", "german_signal", "degree_signal", "production_signal"):
            sig = g.get(sig_key)
            if sig is not None:
                assert sig in jd, f"{gid}/{sig_key}: signal not verbatim in job_description"
                assert _norm(sig) in jd_norm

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


def test_hir1336_de_goldens_batch3_harmonized_attributes_and_rulings():
    """Lock in harmonized v24 labels, deterministic alternative groups, and LABELING.md rulings."""
    by_gid = {gid: json.loads((GOLDENS_DIR / f"{gid}.json").read_text()) for gid in BATCH3_META}
    skills_by_gid = {gid: {c["skill_id"]: c for c in g["expected"]} for gid, g in by_gid.items()}

    # golden_176 (job 2855, KAYAK): Staff -> senior/stated; production required;
    # v24 apache-iceberg & trino nice_to_have; cloud nice_to_have (not from cloud object storage);
    # no software-engineering/testing from production-code quality bar.
    assert by_gid["golden_176"]["seniority"] == "senior"
    assert by_gid["golden_176"]["seniority_basis"] == "stated"
    assert by_gid["golden_176"]["production"] == "required"
    assert len(by_gid["golden_176"]["expected"]) == 19
    assert skills_by_gid["golden_176"]["apache-iceberg"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_176"]["trino"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_176"]["aws-s3"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_176"]["data-governance"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_176"]["cloud"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_176"]["object-storage"]["requirement"] == "required"
    assert "software-engineering" not in skills_by_gid["golden_176"]
    assert "testing" not in skills_by_gid["golden_176"]
    assert "observability" not in skills_by_gid["golden_176"]

    # golden_177 (job 2287, SumUp): Mid-Level -> mid/stated; production=None;
    # v24 trino in required group 3; bare AI-enabled systems omits ai-ml; GCP/ETL omitted.
    assert by_gid["golden_177"]["seniority"] == "mid"
    assert by_gid["golden_177"]["seniority_basis"] == "stated"
    assert by_gid["golden_177"]["production"] is None
    assert len(by_gid["golden_177"]["expected"]) == 21
    assert skills_by_gid["golden_177"]["trino"]["requirement"] == "required"
    assert skills_by_gid["golden_177"]["trino"]["alternative_group"] == 3
    assert skills_by_gid["golden_177"]["agents"]["requirement"] == "nice_to_have"
    assert "ai-ml" not in skills_by_gid["golden_177"]
    assert "gcp" not in skills_by_gid["golden_177"]
    assert "data-pipelines" not in skills_by_gid["golden_177"]

    # golden_178 (job 112, EY): 4-7 Jahre -> senior/inferred (midpoint 5.5); German required;
    # degree bachelor or equivalent; v24 apache-iceberg required; Snowflake/Cloud/Kafka/dbt omitted.
    assert by_gid["golden_178"]["seniority"] == "senior"
    assert by_gid["golden_178"]["seniority_basis"] == "inferred"
    assert by_gid["golden_178"]["german"] == "required"
    assert by_gid["golden_178"]["degree"] == "bachelor"
    assert by_gid["golden_178"]["degree_or_equivalent"] is True
    assert len(by_gid["golden_178"]["expected"]) == 15
    assert skills_by_gid["golden_178"]["apache-iceberg"]["requirement"] == "required"
    assert "snowflake" not in skills_by_gid["golden_178"]
    assert "cloud" not in skills_by_gid["golden_178"]
    assert "kafka" not in skills_by_gid["golden_178"]
    assert "dbt" not in skills_by_gid["golden_178"]

    # golden_179 (job 4920, Aroundhome): Senior stated; master or equivalent; v24 amazon-athena
    # in group 3; first-occurrence rule keeps kafka in group 3 (MSK/Kafka), apache-spark & dbt
    # in group 2, and leaves sole remaining streaming skill flink standalone required (5 groups).
    assert by_gid["golden_179"]["seniority"] == "senior"
    assert by_gid["golden_179"]["seniority_basis"] == "stated"
    assert by_gid["golden_179"]["degree"] == "master"
    assert by_gid["golden_179"]["degree_or_equivalent"] is True
    assert len(by_gid["golden_179"]["expected"]) == 25
    assert skills_by_gid["golden_179"]["aws"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_179"]["cloud"]["requirement"] == "required"
    assert skills_by_gid["golden_179"]["cloud"].get("alternative_group") is None
    for sid in ("amazon-athena", "aws-s3", "kafka", "terraform"):
        assert skills_by_gid["golden_179"][sid]["alternative_group"] == 3
    for sid in ("apache-spark", "dbt", "python", "sql"):
        assert skills_by_gid["golden_179"][sid]["alternative_group"] == 2
    assert skills_by_gid["golden_179"]["flink"]["requirement"] == "required"
    assert skills_by_gid["golden_179"]["flink"].get("alternative_group") is None
    for sid in ("feature-stores", "mlflow"):
        assert skills_by_gid["golden_179"][sid]["alternative_group"] == 4
    for sid in ("airflow", "git"):
        assert skills_by_gid["golden_179"][sid]["alternative_group"] == 5

    # golden_180 (job 2232, Smartly.io): Senior stated; production required; v24 apache-iceberg
    # in group 1; HIR-507 single-IDs nice_to_have; ai-ml & feature-stores in group 4; no gitops.
    assert by_gid["golden_180"]["seniority"] == "senior"
    assert by_gid["golden_180"]["seniority_basis"] == "stated"
    assert by_gid["golden_180"]["production"] == "required"
    assert len(by_gid["golden_180"]["expected"]) == 24
    assert skills_by_gid["golden_180"]["apache-iceberg"]["alternative_group"] == 1
    assert skills_by_gid["golden_180"]["backend-development"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_180"]["postgresql"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_180"]["kafka"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_180"]["cloud"]["requirement"] == "nice_to_have"
    assert skills_by_gid["golden_180"]["relational-databases"]["requirement"] == "required"
    for sid in ("ai-ml", "feature-stores"):
        assert skills_by_gid["golden_180"][sid]["requirement"] == "nice_to_have"
        assert skills_by_gid["golden_180"][sid]["alternative_group"] == 4
    for sid in ("go", "python", "ruby", "typescript"):
        assert skills_by_gid["golden_180"][sid]["alternative_group"] == 5
    assert "gitops" not in skills_by_gid["golden_180"]
