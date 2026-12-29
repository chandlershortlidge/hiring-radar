import importlib.util
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("new_goldens", ROOT / "scripts" / "new_goldens.py")
ng = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ng)
spec2 = importlib.util.spec_from_file_location("run_eval", ROOT / "scripts" / "run_eval.py")
re_ = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(re_)

DE = (
    "Wir suchen eine KI-Entwicklerin für unser Team in Berlin. Du arbeitest mit Python und der "
    "Cloud, bist für die Pipelines zuständig und bringst Erfahrung mit LLMs mit. "
) * 4
EN = (
    "We are looking for an AI engineer for our team in Berlin. You work with Python and the "
    "cloud, own the pipelines and bring experience with LLMs. "
) * 4


def test_is_german():
    assert ng.is_german(DE) and not ng.is_german(EN)
    assert not ng.is_german("Python, und")  # too short to call


# The two postings of HIR-355, as stored: short German summaries under English titles.
SHORT_DE_ENGLISH_TITLE = (
    "AI Inference Engineer (all genders)\n\nAls **AI Inference Engineer** konzipierst und "
    "betreibst du produktive **LLM-Inferenzplattformen** on-premises und in privaten Clouds. "
    "Du optimierst **GPU-Ressourcen**, Quantisierung und Latenz und integrierst "
    "**Kubernetes**, Docker sowie Observability in sichere, skalierbare AI-Systeme für "
    "regulierte Produktivumgebungen."
)
SHORT_DE_FREELANCE = (
    "Agentic AI Software Engineer (m/w/d) | Frankfurt | 80% Remote | JBA15245\n\n"
    "Start: Dezember 2026\r\nDauer: 36 Monate\r\nOrt: Frankfurt am Main / 80% Remote\r\n"
    "Projekt-ID: 15245\r\nBewerbungsfrist: 27.11.2026\r\n\r\nLiebes Netzwerk, \r\n"
    "für unseren Kunden in Frankfurt suchen wir einen Agentic AI Software Engineer (m/w/d)."
    "\r\n\r\nAufgaben:\r\n• Entwicklung KI-gestützter Softwarelösungen und agentischer Workflows"
)
SHORT_EN = (
    "Cortex AI Engineer — Scale AI on the Snowflake Data Cloud\n\nCogniify, Inc. is "
    "hiring a Snowflake Cortex engineer to build and ship LLM features for our "
    "customers. You own the pipelines and work with the data team on evaluation."
)


def test_a_short_german_posting_with_an_english_title_is_german():
    """A flat minimum of 20 German function words called every short posting English,
    whatever it was written in (HIR-355)."""
    assert ng.is_german(SHORT_DE_ENGLISH_TITLE)
    assert ng.is_german(SHORT_DE_FREELANCE)
    assert not ng.is_german(SHORT_EN)


def test_a_long_posting_still_needs_twenty_german_words():
    """The minimum only shrinks for short postings: a long list of tools with a few German
    words in it is not enough to call."""
    tools = "Python PyTorch Kubernetes Docker Terraform LangGraph Airflow Spark " * 60
    assert not ng.is_german(tools + "und mit für der die das wir")
    assert ng.is_german(tools + "und mit für der die das wir " * 3)


def test_drafts_are_empty_heldout_and_skipped_by_the_eval(tmp_path, monkeypatch):
    goldens = tmp_path / "evals" / "goldens"
    goldens.mkdir(parents=True)
    (goldens / "golden_007.json").write_text(
        json.dumps(
            {
                "id": "golden_007",
                "split": "dev",
                "job_description": "x",
                "source_sha256": ng.sha("x"),
                "expected": [],
            }
        )
    )
    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.executescript(
        "CREATE TABLE job (id INTEGER PRIMARY KEY, company TEXT, title TEXT, city TEXT,"
        " seniority TEXT, description_text TEXT, first_seen TEXT, extracted_version TEXT);"
        "CREATE TABLE job_source (job_id INTEGER, source TEXT);"
    )
    c.executemany(
        "INSERT INTO job VALUES (?,?,?,?,?,?,?,?)",
        [
            (1, "A", "KI Engineer", "Berlin", "mid", DE, "2026-10-18", None),
            (2, "B", "AI Engineer", "Berlin", None, EN, "2026-10-18", None),
            (3, "C", "KI Engineer", "Berlin", None, DE + " alt", "2026-10-17", "legacy"),
        ],
    )
    c.commit()
    c.close()
    monkeypatch.setattr(ng, "GOLDENS", goldens)
    monkeypatch.setattr(ng, "DB", db)
    ng.main(["--german", "5"])
    d = json.loads((goldens / "golden_008.json").read_text())
    assert (
        d["split"] == "heldout"
        and d["draft"] is True
        and d["expected"] == []
        and d["german"] is None
    )
    assert not (goldens / "golden_009.json").exists()  # English and legacy jobs not picked
    monkeypatch.setattr(re_, "ROOT", tmp_path)  # load_goldens reads ROOT/evals/goldens
    assert [g["id"] for g in re_.load_goldens("heldout")] == []


def test_draft_puts_the_title_on_top_but_hashes_the_stored_text():
    d = ng.draft("golden_099", "Python and RAG", "Senior AI Engineer")
    assert d["job_description"] == "Senior AI Engineer\n\nPython and RAG"
    assert d["source_sha256"] == ng.sha("Python and RAG")


def test_a_non_golden_file_in_the_goldens_directory_is_not_read_as_a_golden(tmp_path, monkeypatch):
    """evals/goldens also holds excluded.json, which agent_label's apply writes. Globbing
    *.json there read it as a Golden and broke every eval run, dev split included."""
    goldens = tmp_path / "evals" / "goldens"
    goldens.mkdir(parents=True)
    (goldens / "golden_001.json").write_text(
        json.dumps(
            {
                "id": "golden_001",
                "split": "heldout",
                "job_description": "x",
                "source_sha256": ng.sha("x"),
                "expected": [],
            }
        )
    )
    (goldens / "excluded.json").write_text(
        json.dumps({"excluded": [{"golden_id": "golden_002", "source_sha256": "abc"}]})
    )
    monkeypatch.setattr(re_, "ROOT", tmp_path)
    assert [g["id"] for g in re_.load_goldens("heldout")] == ["golden_001"]
    # and the excluded list still keeps its posting and its spent number out of the next pick
    monkeypatch.setattr(ng, "GOLDENS", goldens)
    hashes, top = ng.existing()
    assert "abc" in hashes and top == 2


# HIR-178: pure appetite wording ("eager to learn X", "interest in X") is nice_to_have.
# HIR-349 (Option 2, approved 2026-12-15): when a line under a requirements heading asks
# for experience *or* a strong interest/eagerness ("initial experience or a very strong
# interest in X", "Strong Interest or Experience with X", "Erfahrung oder großes Interesse
# an X", "hands-on experience building with X, or are eager to"), the skill is required.
# Pure appetite wording without an experience alternative must still stay nice_to_have.
APPETITE_IN_QUOTE = (
    "eager to",
    "eagerness to",
    "interest in",
    "interested in",
    "keen to",
    "curious about",
    "excited by",
    "hungry to",
    "willing to learn",
    "interesse an",
    "interesse,",
    "interesse daran",
    "lust auf",
)

EXPERIENCE_OR_APPETITE_RE = re.compile(
    r"\b(?:experience|exposure)\b[^.;\n]*\bor\b[^.;\n]*\b(?:interest|eager)\b"
    r"|\binterest\b[^.;\n]*\bor\b[^.;\n]*\b(?:experience|exposure)\b"
    r"|\berfahrung(?:en)?\b[^.;\n]*\boder\b[^.;\n]*\binteresse\b"
    r"|\binteresse\b[^.;\n]*\boder\b[^.;\n]*\berfahrung(?:en)?\b",
    re.IGNORECASE,
)


def test_no_golden_quotes_appetite_wording_and_calls_it_required():
    offenders = []
    for path in sorted((ROOT / "evals" / "goldens").glob("golden_*.json")):
        golden = json.loads(path.read_text())
        for crit in golden.get("expected", []):
            quote = (crit.get("raw_text") or "").lower()
            if (
                any(w in quote for w in APPETITE_IN_QUOTE)
                and not EXPERIENCE_OR_APPETITE_RE.search(quote)
                and crit["requirement"] != "nice_to_have"
            ):
                offenders.append(f"{golden['id']}/{crit['skill_id']}: {crit['requirement']}")
    assert offenders == [], "pure appetite wording labeled required: " + ", ".join(offenders)


def test_hir349_experience_or_interest_dev_goldens_are_required():
    """HIR-349 Option 2: experience-or-interest under a requirements heading is required,
    while pure appetite lines in the same postings stay nice_to_have."""
    expected_required = {
        "golden_020": ("llms",),
        "golden_065": ("llms",),
        "golden_068": (
            "embeddings",
            "llm-guardrails",
            "llms",
            "prompt-engineering",
            "rag",
            "vector-databases",
        ),
        "golden_092": (
            "agents",
            "ai-developer-tooling",
            "evaluation",
            "llms",
            "prompt-engineering",
        ),
    }
    for gid, skills in expected_required.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev"
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid in skills:
            assert by_id[sid]["requirement"] == "required", f"{gid}/{sid}"
            assert by_id[sid]["raw_text"] in golden["job_description"], f"{gid}/{sid} raw_text"

    # Pure appetite lines in golden_020 / golden_065 stay nice_to_have.
    for gid in ("golden_020", "golden_065"):
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid in ("langchain", "llm-orchestration", "vector-databases"):
            assert by_id[sid]["requirement"] == "nice_to_have", f"{gid}/{sid}"


def test_hir1214_four_misread_jobs_are_dev_goldens_with_fixed_labels():
    """HIR-1214: jobs 1063, 393, 2856, and 2814 live in the dev split with the HIR-541
    and HIR-349 rules locked in and every quote verbatim in the posting text."""
    from app.extract import _norm
    from app.taxonomy import Taxonomy

    tax = Taxonomy.load()
    expected_meta = {
        "golden_152": (
            1063,
            "ffdc9dc13450b9ed158c71b3999c1eff188967e4201983a89f1cf6909edc66ba",
        ),
        "golden_153": (
            393,
            "d91c8451be72cb51eb7b6db923b07b9bf000b35b0f014bc4146dc1bba92ce444",
        ),
        "golden_154": (
            2856,
            "0ab7573ce5e9fa6a6de5929d2e3892b2ab6d200e325cf2a7c14d2e0e3fd2470e",
        ),
        "golden_155": (
            2814,
            "bb4f6d71d60d017a8c9eb359f1fa80ee3cff92ca7bbe99a8c8a75ed83cb5c9f2",
        ),
    }

    loaded = {}
    goldens = {}
    for gid, (job_id, sha) in expected_meta.items():
        path = ROOT / "evals" / "goldens" / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        g = json.loads(path.read_text())
        assert g["id"] == gid
        assert g["split"] == "dev"
        assert g.get("draft") is not True
        assert g["source_job_id"] == job_id
        assert g["source_sha256"] == sha
        jd_norm = _norm(g["job_description"])
        skill_ids = [c["skill_id"] for c in g["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: skills must be unique and sorted"
        for crit in g["expected"]:
            assert crit["skill_id"] in tax.skills, f"{gid}: unknown skill {crit['skill_id']}"
            assert _norm(crit["raw_text"]) in jd_norm, (
                f"{gid}/{crit['skill_id']}: quote not found in job_description"
            )
        for sig_key in ("seniority_signal", "german_signal", "degree_signal", "production_signal"):
            sig = g.get(sig_key)
            if sig is not None:
                assert _norm(sig) in jd_norm, f"{gid}/{sig_key}: signal not found"
        loaded[gid] = {c["skill_id"]: c for c in g["expected"]}
        goldens[gid] = g

    # Job 1063: dbt and business-intelligence are nice_to_have under "Nice to have"
    assert loaded["golden_152"]["dbt"]["requirement"] == "nice_to_have"
    assert loaded["golden_152"]["business-intelligence"]["requirement"] == "nice_to_have"

    # Job 393: Adjudication Rule 4 — bullet 2 ("hands-on experience with dbt and a cloud
    # data warehouse") wins over bullet 1 ("ideally"), so data-warehousing is required;
    # bullet 3 ("understanding ... — or the motivation to deepen") is required under HIR-349
    # Option 2; seniority is stated ("strong mid-level engineer").
    assert loaded["golden_153"]["data-warehousing"]["requirement"] == "required"
    assert (
        loaded["golden_153"]["data-warehousing"]["raw_text"]
        == "hands-on experience with dbt and a cloud data warehouse"
    )
    assert loaded["golden_153"]["data-modeling"]["requirement"] == "required"
    assert goldens["golden_153"]["seniority"] == "mid"
    assert goldens["golden_153"]["seniority_basis"] == "stated"
    assert goldens["golden_153"]["seniority_signal"] == "strong mid-level engineer"

    # Job 2856 (KAYAK): "feature management" is NOT feature-engineering
    assert "feature-engineering" not in loaded["golden_154"]

    # Job 2814: tomography "ASR" is NOT speech-recognition
    assert "speech-recognition" not in loaded["golden_155"]


def test_hir323_sf_dev_goldens_have_reviewed_alternative_groups():
    """HIR-323: all 8 grouped dev-split San Francisco goldens carry groups_reviewed=True,
    valid 1-indexed contiguous alternative groups (>=2 members), and the documented groups."""
    expected_groups = {
        "golden_079": {1: ["nlp", "rag"]},
        "golden_081": {
            1: ["airflow", "apache-spark"],
            2: ["llms", "reinforcement-learning", "vision-language-models"],
            3: ["claude-code", "codex", "cursor"],
        },
        "golden_082": {
            1: ["evaluation", "explainable-ai"],
            2: ["jax", "pytorch"],
        },
        "golden_084": {
            1: ["ai-ml", "software-engineering"],
            2: ["agents", "anthropic-api", "mcp", "openai-api", "rag", "vector-databases"],
            3: ["knowledge-graphs", "vector-search"],
            4: ["fine-tuning", "knowledge-distillation", "reinforcement-learning"],
            5: ["aws", "azure", "gcp"],
        },
        "golden_086": {
            1: ["javascript", "python", "typescript"],
            2: ["agents", "llms"],
        },
        "golden_087": {1: ["agents", "ai-deployment"]},
        "golden_091": {1: ["jax", "pytorch", "tensorflow"]},
        "golden_092": {
            1: ["bash", "cpp", "go", "java", "python"],
            2: ["agents", "ai-developer-tooling", "evaluation", "prompt-engineering"],
            3: ["aws", "azure", "docker", "gcp", "github-actions", "kubernetes", "terraform"],
        },
    }

    for gid, want in expected_groups.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        assert golden.get("groups_reviewed") is True, f"{gid} missing groups_reviewed=True"

        actual: dict[int, list[str]] = {}
        for crit in golden["expected"]:
            gnum = crit.get("alternative_group")
            if gnum is not None:
                assert isinstance(gnum, int) and not isinstance(gnum, bool) and gnum >= 1
                actual.setdefault(gnum, []).append(crit["skill_id"])

        assert sorted(actual) == list(range(1, len(actual) + 1)), f"{gid}: non-contiguous groups"
        for gnum, members in actual.items():
            assert len(members) >= 2, f"{gid} group {gnum} has fewer than 2 members"
            actual[gnum] = sorted(members)

        assert actual == want, f"{gid}: group mismatch"


def test_hir1338_dev_goldens_updated_for_taxonomy_v21_batch1():
    """HIR-1338: the 6 matching dev goldens carry the expected taxonomy v21 Batch 1 labels."""
    expected_checks = {
        "golden_003": {
            "a2a": ("nice_to_have", None),
            "amazon-ecs": ("nice_to_have", None),
            "aws-lambda": ("nice_to_have", None),
        },
        "golden_053": {
            "amazon-redshift": ("nice_to_have", None),
            "looker": ("nice_to_have", None),
        },
        "golden_075": {
            "django": ("required", None),
            "fastapi": ("required", None),
        },
        "golden_089": {
            "looker": ("nice_to_have", None),
            "business-intelligence": ("required", None),
        },
        "golden_133": {
            "microsoft-copilot-studio": ("nice_to_have", None),
        },
        "golden_149": {
            "looker": ("required", 1),
            "tableau": ("required", 1),
            "lightgbm": ("required", 2),
            "xgboost": ("required", 2),
        },
    }

    for gid, checks in expected_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        jd = golden["job_description"]
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid, (req, grp) in checks.items():
            assert sid in by_id, f"{gid} missing {sid}"
            crit = by_id[sid]
            assert crit["requirement"] == req, (gid, sid, crit["requirement"])
            assert crit.get("alternative_group") == grp, (gid, sid, crit.get("alternative_group"))
            assert crit["raw_text"] in jd, f"{gid}:{sid} raw_text not verbatim in job_description"


def test_hir1337_dev_goldens_updated_for_taxonomy_v22_batch2():
    """HIR-1337: qualifying dev goldens carry v22 Batch 2 labels and non-qualifying stay out."""
    expected_checks = {
        "golden_067": {
            "llms": ("required", 1),
            "vision-language-models": ("required", 1),
            "vllm": ("required", 2),
            "sglang": ("required", 2),
        },
        "golden_081": {
            "llms": ("required", 2),
            "reinforcement-learning": ("required", 2),
            "vision-language-models": ("required", 2),
        },
        "golden_084": {
            "multimodal-models": ("nice_to_have", None),
        },
    }

    for gid, checks in expected_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        jd = golden["job_description"]
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid, (req, grp) in checks.items():
            assert sid in by_id, f"{gid} missing {sid}"
            crit = by_id[sid]
            assert crit["requirement"] == req, (gid, sid, crit["requirement"])
            assert crit.get("alternative_group") == grp, (gid, sid, crit.get("alternative_group"))
            assert crit["raw_text"] in jd, f"{gid}:{sid} raw_text not verbatim in job_description"

    # Negative guards per evals/LABELING.md:
    # - golden_081: "multimodal AI" only appears in About the Role / role-pitch sections.
    # - golden_087: "Multimodal Neurons" is a research paper title in How we're different.
    # - golden_123: "OCR-Technologien" only appears in DEINE Rolle (responsibilities).
    # - golden_155: "multi-modal data fusion" is particle-physics sensor fusion.
    absent_checks = {
        "golden_081": ("multimodal-models",),
        "golden_087": ("multimodal-models",),
        "golden_123": ("ocr",),
        "golden_155": ("multimodal-models",),
    }
    for gid, sids in absent_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        present = {c["skill_id"] for c in golden["expected"]}
        for sid in sids:
            assert sid not in present, f"{gid} must not label {sid}"


def test_hir1341_dev_goldens_updated_for_taxonomy_v23():
    """HIR-1341: qualifying dev goldens carry v23 labels and non-qualifying stay out."""
    expected_checks = {
        "golden_052": {
            "information-retrieval": ("required", None),
            "recommender-systems": ("required", None),
        },
        "golden_076": {
            "aws-cdk": ("required", None),
            "cloudformation": ("required", None),
            "terraform": ("required", None),
            "fastapi": ("nice_to_have", None),
            "pydantic": ("nice_to_have", None),
        },
        "golden_128": {
            "bigquery": ("nice_to_have", None),
            "google-cloud-dataflow": ("nice_to_have", None),
            "google-cloud-pubsub": ("nice_to_have", None),
        },
        "golden_132": {
            "bigquery": ("nice_to_have", None),
            "google-cloud-dataflow": ("nice_to_have", None),
            "google-cloud-pubsub": ("nice_to_have", None),
        },
        "golden_150": {
            "kserve": ("required", 3),
            "kubeflow": ("required", 3),
            "mlflow": ("required", 3),
            "ollama": ("required", 3),
            "ray": ("required", 3),
            "vllm": ("required", 3),
        },
    }

    for gid, checks in expected_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        jd = golden["job_description"]
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid, (req, grp) in checks.items():
            assert sid in by_id, f"{gid} missing {sid}"
            crit = by_id[sid]
            assert crit["requirement"] == req, (gid, sid, crit["requirement"])
            assert crit.get("alternative_group") == grp, (gid, sid, crit.get("alternative_group"))
            assert crit["raw_text"] in jd, f"{gid}:{sid} raw_text not verbatim in job_description"

    # golden_150 group 3 members must all share the exact same verbatim raw_text.
    g150 = json.loads((ROOT / "evals" / "goldens" / "golden_150.json").read_text())
    g150_by_id = {c["skill_id"]: c for c in g150["expected"]}
    group3_raws = {
        g150_by_id[s]["raw_text"] for s in ("kserve", "kubeflow", "mlflow", "ollama", "ray", "vllm")
    }
    assert len(group3_raws) == 1, group3_raws

    # Negative guards per evals/LABELING.md (Rule 5 & prose-only mentions):
    # - golden_128 / golden_132: "relational databases" appears only in About the Job
    #   responsibilities; "relational" in Preferred qualifications modifies data modeling.
    # - golden_151: "Ollama" appears only in responsibilities bullets.
    # - golden_152: "information retrieval" appears only in Accountabilities.
    # - golden_010 / golden_051 / golden_063: prose "data flows" / "data flow diagrams".
    absent_checks = {
        "golden_010": ("google-cloud-dataflow",),
        "golden_051": ("google-cloud-dataflow",),
        "golden_063": ("google-cloud-dataflow",),
        "golden_128": ("relational-databases",),
        "golden_132": ("relational-databases",),
        "golden_151": ("ollama",),
        "golden_152": ("information-retrieval",),
    }
    for gid, sids in absent_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        present = {c["skill_id"] for c in golden["expected"]}
        for sid in sids:
            assert sid not in present, f"{gid} must not label {sid}"


def test_hir1341_dev_goldens_updated_for_taxonomy_v24():
    """HIR-1341 Batch 2: qualifying dev goldens carry v24 labels and non-qualifying stay out."""
    expected_checks = {
        "golden_053": {
            "fivetran": ("nice_to_have", None),
            "dbt": ("nice_to_have", None),
            "looker": ("nice_to_have", None),
            "snowflake": ("nice_to_have", None),
        },
        "golden_068": {
            "apache-beam": ("required", None),
            "apache-spark": ("required", None),
            "pandas": ("required", None),
        },
        "golden_152": {
            "metabase": ("nice_to_have", 1),
            "tableau": ("nice_to_have", 1),
        },
        "golden_154": {
            "airflow": ("nice_to_have", 1),
            "aws": ("nice_to_have", 1),
            "github-actions": ("nice_to_have", 1),
            "kafka": ("nice_to_have", 1),
            "kubernetes": ("nice_to_have", 1),
            "python": ("nice_to_have", 1),
            "trino": ("nice_to_have", 1),
        },
    }

    for gid, checks in expected_checks.items():
        golden = json.loads((ROOT / "evals" / "goldens" / f"{gid}.json").read_text())
        assert golden["split"] == "dev", f"{gid} must remain dev"
        jd = golden["job_description"]
        by_id = {c["skill_id"]: c for c in golden["expected"]}
        for sid, (req, grp) in checks.items():
            assert sid in by_id, f"{gid} missing {sid}"
            crit = by_id[sid]
            assert crit["requirement"] == req, (gid, sid, crit["requirement"])
            assert crit.get("alternative_group") == grp, (gid, sid, crit.get("alternative_group"))
            assert crit["raw_text"] in jd, f"{gid}:{sid} raw_text not verbatim in job_description"
        relabeled = golden.get("relabeled", [])
        assert any(
            r.get("ticket") == "HIR-1341" and r.get("date") == "2026-12-29" for r in relabeled
        ), f"{gid} missing HIR-1341 2026-12-29 relabeled audit entry"

    # golden_152 group 1 members must share the exact same verbatim raw_text.
    g152 = json.loads((ROOT / "evals" / "goldens" / "golden_152.json").read_text())
    g152_by_id = {c["skill_id"]: c for c in g152["expected"]}
    assert g152_by_id["metabase"]["raw_text"] == g152_by_id["tableau"]["raw_text"]
    assert (
        g152_by_id["metabase"]["raw_text"] == "Experience with Metabase or Tableau is an advantage"
    )

    # golden_154 group 1 members must all share the exact same verbatim raw_text.
    g154 = json.loads((ROOT / "evals" / "goldens" / "golden_154.json").read_text())
    g154_by_id = {c["skill_id"]: c for c in g154["expected"]}
    group1_raws = {
        g154_by_id[s]["raw_text"]
        for s in ("airflow", "aws", "github-actions", "kafka", "kubernetes", "python", "trino")
    }
    assert len(group1_raws) == 1, group1_raws

    # Negative guard: golden_155 mentions "multi-GeV beamlines" (particle physics), not Apache Beam.
    g155 = json.loads((ROOT / "evals" / "goldens" / "golden_155.json").read_text())
    assert g155["split"] == "dev"
    assert "multi-GeV beamlines" in g155["job_description"]
    g155_ids = {c["skill_id"] for c in g155["expected"]}
    assert "apache-beam" not in g155_ids

    # Confirm zero other dev goldens carry any of the 12 new v24 skill IDs.
    v24_ids = {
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
    allowed = {
        "golden_053": {"fivetran"},
        "golden_068": {"apache-beam"},
        "golden_152": {"metabase"},
        "golden_154": {"trino"},
        "golden_176": {"apache-iceberg", "trino"},
        "golden_177": {"trino"},
        "golden_178": {"apache-iceberg"},
        "golden_179": {"amazon-athena"},
        "golden_180": {"apache-iceberg"},
    }
    for path in sorted((ROOT / "evals" / "goldens").glob("golden_*.json")):
        g = json.loads(path.read_text())
        if g.get("split") != "dev":
            continue
        present_v24 = {c["skill_id"] for c in g["expected"]} & v24_ids
        assert present_v24 == allowed.get(g["id"], set()), (g["id"], present_v24)


def test_hir816_intern_and_german_text_english_asked_dev_goldens():
    """HIR-241 + HIR-816: golden_055/056 unparked from excluded.json as intern dev goldens,
    golden_156..160 added as German-text/English-asked dev goldens (german=None under HIR-535),
    and job 135's SHA stays sealed solely in heldout golden_024.json."""
    from app.extract import _norm
    from app.taxonomy import Taxonomy

    tax = Taxonomy.load()
    goldens_dir = ROOT / "evals" / "goldens"

    expected_meta = {
        "golden_055": (
            564,
            "26894eeb294503525996df6fd4f4884e5a34ce0425afdf3e3478e7e171436b65",
        ),
        "golden_056": (
            542,
            "fb2201a9406383c71cdc8cb3cd63511e02fa04d55d09d6e355eb7f2bbcc5af8c",
        ),
        "golden_156": (
            2240,
            "09864f4a750376388c14ee2bb93847da9d6f9406c401fdca04f4b346d9618599",
        ),
        "golden_157": (
            3990,
            "5b0c86cd8c1a398e173a8ae8633d8f2a0d020aea1014e896a9541056cad5d43e",
        ),
        "golden_158": (
            4153,
            "e2fd740c8cb3b7f712d5323c5191a85abaafeeac03621ac49d9570e3ba7c9a72",
        ),
        "golden_159": (
            4155,
            "5e9d8b2c067a5717de465325acc8228960ac27d97da43271d8c25d4edb6a0d28",
        ),
        "golden_160": (
            2852,
            "7645ef45f2362880a8eca3f67fc238af053e669d2afa021e2167362db016ad9d",
        ),
    }

    loaded = {}
    for gid, (job_id, sha) in expected_meta.items():
        path = goldens_dir / f"{gid}.json"
        assert path.exists(), f"missing {path.name}"
        g = json.loads(path.read_text())
        assert g["id"] == gid
        assert g["split"] == "dev"
        assert g.get("draft") is not True
        assert g["source_job_id"] == job_id
        assert g["source_sha256"] == sha
        assert g.get("groups_reviewed") is True

        jd = g["job_description"]
        jd_norm = _norm(jd)
        skill_ids = [c["skill_id"] for c in g["expected"]]
        assert skill_ids == sorted(set(skill_ids)), f"{gid}: skills must be unique and sorted"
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
                assert _norm(sig) in jd_norm, f"{gid}/{sig_key}: signal not found"
        loaded[gid] = g

    # HIR-241: unparked NY intern goldens carry intern/stated + HIR-571 null degree,
    # and are removed from excluded.json while golden_039 and golden_048 stay intact.
    for gid in ("golden_055", "golden_056"):
        g = loaded[gid]
        assert g["seniority"] == "intern"
        assert g["seniority_basis"] == "stated"
        assert g["degree"] is None
        assert g["degree_requirement"] is None
        assert g["degree_or_equivalent"] is False
        assert g["degree_signal"] is None
        assert g["german"] is None
        assert g["production"] is None

    excluded = json.loads((goldens_dir / "excluded.json").read_text())["excluded"]
    excluded_ids = {e["golden_id"] for e in excluded}
    assert "golden_055" not in excluded_ids
    assert "golden_056" not in excluded_ids
    assert {"golden_039", "golden_048"}.issubset(excluded_ids)

    # HIR-816 / HIR-535: German-language postings asking only English (or no language)
    # must record german=None.
    for gid in ("golden_156", "golden_157", "golden_158", "golden_159", "golden_160"):
        g = loaded[gid]
        assert ng.is_german(g["job_description"]), f"{gid} should be detected as German prose"
        assert g["german"] is None
        assert g["german_basis"] is None
        assert g["german_signal"] is None

    # No duplicate source_sha256 across all golden_*.json + excluded.json.
    seen_shas: dict[str, str] = {}
    for path in sorted(goldens_dir.glob("golden_*.json")):
        sha = json.loads(path.read_text())["source_sha256"]
        assert sha not in seen_shas, (
            f"duplicate source_sha256 {sha}: {seen_shas[sha]} & {path.name}"
        )
        seen_shas[sha] = path.name
    for entry in excluded:
        sha = entry["source_sha256"]
        assert sha not in seen_shas, (
            f"duplicate source_sha256 {sha}: {seen_shas[sha]} & excluded.json/{entry['golden_id']}"
        )
        seen_shas[sha] = f"excluded.json/{entry['golden_id']}"

    # Job 135's SHA remains sealed exclusively in heldout golden_024.json.
    job_135_sha = "5d864fbb60b54e57c979bbcd9d188af751f5f9fecfbbf794248e4ff3e1198f14"
    g024 = json.loads((goldens_dir / "golden_024.json").read_text())
    assert g024["split"] == "heldout"
    assert g024["source_sha256"] == job_135_sha
    assert seen_shas[job_135_sha] == "golden_024.json"
