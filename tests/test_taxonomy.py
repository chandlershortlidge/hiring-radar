import json
from pathlib import Path

import pytest

from app.extract import SENIORITY_LEVELS
from app.taxonomy import Taxonomy, TaxonomyError

ROOT = Path(__file__).resolve().parent.parent


def tax(skills):
    return Taxonomy({"version": 1, "skills": skills})


def s(id, display, aliases=(), parents=()):
    return {"id": id, "display": display, "aliases": list(aliases), "parents": list(parents)}


def test_resolve_by_display_and_alias_case_insensitively():
    t = tax([s("llms", "LLMs", ["large language models"])])
    assert t.resolve("LLMs") == "llms"
    assert t.resolve("  large Language Models ") == "llms"
    assert t.resolve("Large language model") is None  # no fuzzy guessing


def test_react_and_react_agent_pattern_stay_distinct():
    t = tax([s("react", "React"), s("react-agent-pattern", "ReAct")])
    assert t.resolve("React") == "react"
    assert t.resolve("ReAct") == "react-agent-pattern"


def test_alias_claimed_by_two_skills_is_rejected():
    with pytest.raises(TaxonomyError):
        tax([s("a", "A", ["shared"]), s("b", "B", ["shared"])])


def test_unknown_parent_and_cycles_are_rejected():
    with pytest.raises(TaxonomyError):
        tax([s("a", "A", parents=["missing"])])
    with pytest.raises(TaxonomyError):
        tax([s("a", "A", parents=["b"]), s("b", "B", parents=["a"])])


def test_ancestors_are_transitive():
    t = tax(
        [
            s("vertex-ai", "Vertex AI", parents=["gcp"]),
            s("gcp", "GCP", parents=["cloud"]),
            s("cloud", "Cloud"),
        ]
    )
    assert t.ancestors("vertex-ai") == {"gcp", "cloud"}
    assert t.ancestors("cloud") == set()


def test_committed_taxonomy_loads_and_covers_every_golden_label():
    t = Taxonomy.load()
    for p in sorted((ROOT / "evals/goldens").glob("golden_*.json")):
        g = json.loads(p.read_text())
        for e in g["expected"]:
            assert e["skill_id"] in t.skills, f"{p.name}: {e['skill_id']} not in taxonomy"


def test_every_golden_has_a_valid_seniority_label():
    # None ("no usable signal", LABELING.md) is a label; a level needs a basis, a stated
    # level needs a signal, and a signal must be quoted from the posting.
    for p in sorted((ROOT / "evals/goldens").glob("golden_*.json")):
        g = json.loads(p.read_text())
        if g.get("draft"):
            continue
        assert "seniority" in g, p.name
        if g["seniority"] is None:
            assert g.get("seniority_basis") is None, p.name
            continue
        assert g["seniority"] in SENIORITY_LEVELS, p.name
        assert g["seniority_basis"] in ("stated", "inferred"), p.name
        if g["seniority"] == "intern":
            assert g["seniority_basis"] == "stated", f"{p.name}: intern must be stated"
        sig = g.get("seniority_signal")
        assert sig or g["seniority_basis"] == "inferred", f"{p.name}: stated without a signal"
        if sig:
            norm = lambda x: " ".join(x.split()).lower()
            assert norm(sig) in norm(g["job_description"]), f"{p.name}: signal not in text"


# --- HIR-72: taxonomy v5, the HIR-70 label gaps ---------------------------------------


def test_ambiguous_bare_labels_still_resolve_to_nothing():
    # DECISIONS 2026-10-20 and 2026-11-01: "Triton" is ambiguous between NVIDIA's inference
    # server and OpenAI's kernel language — two unrelated products sharing a word — so the
    # bare label must stay unresolvable rather than pick a side. HIR-128 left it that way:
    # it is at 1 job, and a higher count would not make the word less ambiguous.
    t = Taxonomy.load()
    assert t.resolve("Triton") is None
    assert t.resolve("triton") is None
    assert t.resolve("NVIDIA Triton") == "triton-inference-server"
    assert t.resolve("Ray Serve") == "ray-serve"


def test_bare_ray_resolves_now_that_ray_itself_is_an_entry():
    # Until v8 bare "Ray" resolved to nothing, but for a different reason than "Triton":
    # the only ambiguity was between Ray and its own component Ray Serve, and `ray` had no
    # entry to point at. HIR-72's triage recorded `ray` [distributed-systems] as an entry to
    # land once it reached 3 jobs; HIR-128 landed it, so the framework is the plain reading
    # of the bare word and the longer name still wins where a posting uses it.
    t = Taxonomy.load()
    assert t.resolve("Ray") == "ray"
    assert t.resolve("ray") == "ray"
    assert t.resolve("Ray Serve") == "ray-serve"


def test_german_phrases_fold_onto_their_english_entry():
    # The HIR-70 run reported German and English spellings of one skill as two unmapped
    # labels. Aliases are the fix: they cost no new row on the chart.
    t = Taxonomy.load()
    assert t.resolve("Container-Orchestrierung") == "containerization"
    assert t.resolve("Retrieval-Pipelines") == "rag"
    assert t.resolve("Tool-Engineering") == "tool-calling"
    assert t.resolve("produktiver Betrieb von KI-Modellen") == "mlops"
    assert t.resolve("Training von KI Modellen") == "model-development"


def test_v5_entries_absorb_their_spelling_variants():
    t = Taxonomy.load()
    for label, expected in [
        ("Spring", "spring-boot"),
        ("SpringBoot", "spring-boot"),
        ("Spring/SpringBoot", "spring-boot"),
        ("distillation", "knowledge-distillation"),
        ("Model Distillation", "knowledge-distillation"),
        ("model quantization", "quantization"),
        ("quantization-aware training", "quantization"),
        ("CUDA", "cuda"),
        ("KServe", "kserve"),
        ("Speculative Decoding", "speculative-decoding"),
        ("NVIDIA Dynamo", "nvidia-dynamo"),
    ]:
        assert t.resolve(label) == expected, label


# --- HIR-97: taxonomy v6, the spellings the first real CV run missed -------------------


def test_v6_cv_spellings_resolve():
    # Every phrase here is one the HIR-14 matcher met in a real CV and could not map
    # (DECISIONS 2026-11-01). The singular "LLM" is the load-bearing one: `llms` is the
    # most-asked-for skill, and the taxonomy had only the plural and "LLM APIs".
    t = Taxonomy.load()
    for label, expected in [
        ("LLM", "llms"),
        ("llm", "llms"),
        ("ChromaDB", "vector-databases"),
        ("Chroma", "vector-databases"),
        ("Postgres", "postgresql"),
        ("tool-call", "tool-calling"),
        ("tool calls", "tool-calling"),
        ("spaCy", "nlp"),
        ("Named Entity Recognition", "nlp"),
        ("OpenCV", "computer-vision"),
    ]:
        assert t.resolve(label) == expected, label


def test_ner_stays_unresolvable():
    # Three characters and ambiguous in a CV, so it is deliberately not an alias of `nlp`:
    # the unambiguous spelling carries the same meaning. DECISIONS 2026-11-01.
    assert Taxonomy.load().resolve("NER") is None


def test_v6_cv_spellings_clear_the_browser_matchers_minimum():
    # web/src/cvSkills.js refuses any phrase under MIN_PHRASE = 3 characters, so an alias
    # shorter than that would resolve server-side and still never tick a chip. "llm" is
    # exactly 3 and passes; this test fails if a future alias sneaks under the bar.
    t = Taxonomy.load()
    for label in (
        "llm",
        "chroma",
        "chromadb",
        "postgres",
        "tool-call",
        "tool calls",
        "spacy",
        "named entity recognition",
        "opencv",
    ):
        assert len(label) >= 3, label
        assert t.resolve(label) is not None, label


# --- HIR-101: taxonomy v7, the German and short-form spellings the Golden pass found ---


def test_v7_german_spellings_resolve():
    # Every phrase here is one a Golden posting uses and the taxonomy spelled only in
    # English before v7 (DECISIONS 2026-11-01, HIR-101). Aliases, so no new chart row.
    t = Taxonomy.load()
    for label, expected in [
        ("Vektordatenbanken", "vector-databases"),
        ("Vector DB", "vector-databases"),
        ("Container", "containerization"),
        ("Containerisierung", "containerization"),
        ("Softwareentwicklung", "software-engineering"),
        ("Architekturdesign", "software-architecture"),
        ("Machine-Learning-Konzepte", "machine-learning"),
        ("verteilte Systeme", "distributed-systems"),
        ("Datenpipelines", "data-pipelines"),
        ("Datenmodelle", "data-modeling"),
        ("Evaluierung", "evaluation"),
        ("Versionierung", "model-versioning"),
        ("Versionskontrolle", "git"),
        ("Feinabstimmung", "fine-tuning"),
        ("automatisierte Tests", "testing"),
        ("Testautomatisierung", "testing"),
        ("Netzwerke", "networking"),
        ("statistische Methoden", "statistics"),
        ("Orchestrierungs-Frameworks", "llm-orchestration"),
    ]:
        assert t.resolve(label) == expected, label


def test_v7_short_forms_resolve():
    # The bare product names a stack list uses. "Spark" alone is unambiguous in this
    # corpus — no company called Spark appears in it (DECISIONS 2026-11-01).
    t = Taxonomy.load()
    for label, expected in [
        ("Spark", "apache-spark"),
        ("HuggingFace", "hugging-face"),
        ("NodeJS", "node-js"),
        ("Bedrock", "aws-bedrock"),
        ("S3", "aws-s3"),
    ]:
        assert t.resolve(label) == expected, label


def test_deployment_stays_unresolvable():
    # Bare "deployment" reads as a whole word in 23 of the 46 Goldens, five of them in
    # postings that never ask for AI deployment ("deployment and monitoring of data
    # pipelines"). It is a broader thing than `ai-deployment`, not another spelling of it,
    # so it is deliberately not an alias. DECISIONS 2026-11-01, HIR-101.
    t = Taxonomy.load()
    assert t.resolve("Deployment") is None
    assert t.resolve("deployment") is None
    assert t.resolve("model deployment") == "ai-deployment"


def test_the_postgress_typo_stays_out():
    # A misspelling in one Golden's stack list, not another name for the thing. Aliases
    # are spellings a writer might reasonably use; a typo is not. DECISIONS 2026-11-01.
    assert Taxonomy.load().resolve("postgress") is None


def test_the_short_language_names_are_display_names_and_gain_no_aliases():
    # "C#", "R" and "Go" are each an entry's own display name, so a posting naming one
    # resolves. HIR-101 adds no alias for them: under cvSkills.js's MIN_PHRASE = 3 the
    # browser never matches them in a CV, which is the point — bare "R" and "Go" in prose
    # are an initial or "go-live" far more often than a skill claim. "Go" stays reachable
    # in a CV through "golang".
    t = Taxonomy.load()
    assert t.resolve("C#") == "csharp"
    assert t.resolve("R") == "r-lang"
    assert t.resolve("Go") == "go"
    for sid in ("csharp", "r-lang", "go"):
        assert all(len(a) >= 3 for a in t.skills[sid].aliases), sid


def test_v7_aliases_clear_the_browser_matchers_minimum_except_s3():
    # cvSkills.js refuses any phrase under MIN_PHRASE = 3 characters. Every v7 alias
    # clears it except "s3", which is kept on purpose: two characters, so it resolves a
    # job posting's stack list and is silently ignored in a CV, where "S3" is as likely a
    # model number. DECISIONS 2026-11-01 records the exception.
    t = Taxonomy.load()
    v7 = [
        "vektordatenbanken",
        "vector db",
        "container",
        "containerisierung",
        "softwareentwicklung",
        "architekturdesign",
        "machine-learning-konzepte",
        "verteilte systeme",
        "datenpipelines",
        "datenmodelle",
        "evaluierung",
        "versionierung",
        "versionskontrolle",
        "feinabstimmung",
        "automatisierte tests",
        "testautomatisierung",
        "netzwerke",
        "statistische methoden",
        "orchestrierungs-frameworks",
        "spark",
        "huggingface",
        "nodejs",
        "bedrock",
        "s3",
    ]
    for label in v7:
        assert t.resolve(label) is not None, label
        if label == "s3":
            assert len(label) == 2, "the one documented exception"
        else:
            assert len(label) >= 3, label


# --- HIR-128: taxonomy v8, the seven that cleared 3 jobs in the SF queue ---------------


def test_v8_entries_resolve_with_their_spellings():
    # DECISIONS 2026-11-03. Each of these cleared the 2026-10-20 bar of 3 jobs counting
    # only jobs at the current extractor stamp; the aliases are spellings the SF postings
    # used. `temporal` is the durable-execution engine, capitalised in all three postings.
    t = Taxonomy.load()
    for label, expected in [
        ("Ansible", "ansible"),
        ("NCCL", "nccl"),
        ("nccl", "nccl"),
        ("Bash", "bash"),
        ("bash scripting", "bash"),
        ("Redis", "redis"),
        ("Temporal", "temporal"),
        ("temporal.io", "temporal"),
        ("SageMaker", "sagemaker"),
        ("aws sagemaker", "sagemaker"),
        ("amazon sagemaker", "sagemaker"),
    ]:
        assert t.resolve(label) == expected, label


def test_v8_leaves_out_the_labels_it_deliberately_left_out():
    # Bare "Triton" is out for good: two unrelated products share the word (see above).
    # FSDP and Datadog were out only of *that* change (HIR-131, DECISIONS 2026-11-03).
    # FSDP landed in v11 (HIR-219); Datadog landed in v17 (HIR-131, 37 distinct jobs).
    t = Taxonomy.load()
    assert t.resolve("Triton") is None


def test_v11_adds_the_queue_batch_after_the_german_launch():
    # The 27 suggestions at 3+ distinct postings on 11 Nov. DECISIONS 2026-11-11 (HIR-219).
    t = Taxonomy.load()
    for label, expected in [
        ("Angular", "angular"),
        ("Ruby on Rails", "ruby-on-rails"),
        ("Ruby", "ruby"),
        ("Azure AI Foundry", "azure-ai-foundry"),
        ("Azure AI Studio", "azure-ai-foundry"),
        ("Jenkins", "jenkins"),
        ("SLURM", "slurm"),
        ("Azure Key Vault", "azure-key-vault"),
        ("Microsoft Entra ID", "microsoft-entra-id"),
        ("Entra ID", "microsoft-entra-id"),
        ("Azure AD", "microsoft-entra-id"),
        ("MongoDB", "mongodb"),
        (".NET", "dotnet"),
        ("Microsoft Fabric", "microsoft-fabric"),
        ("Nest.js", "nestjs"),
        ("NestJS", "nestjs"),
        ("Azure DevOps", "azure-devops"),
        ("Playwright", "playwright"),
        ("PowerBI", "power-bi"),
        ("FSDP", "fsdp"),
        ("PydanticAI", "pydanticai"),
        ("OpenShift", "openshift"),
        ("Azure AI Search", "azure-ai-search"),
        ("Transformers", "transformers"),
        ("Megatron", "megatron-lm"),
        ("Megatron-LM", "megatron-lm"),
        ("Hadoop", "hadoop"),
        ("Semantic Kernel", "semantic-kernel"),
        ("OAuth 2.0", "oauth"),
        ("OAuth/OIDC", "oauth"),
        ("Bazel", "bazel"),
        ("Secrets Management", "secrets-management"),
        ("ArgoCD", "argocd"),
        ("Argo CD", "argocd"),
    ]:
        assert t.resolve(label) == expected, label
    # Entra ID is its own entry under Active Directory, not a spelling of it.
    assert "active-directory" in t.ancestors("microsoft-entra-id")
    assert t.resolve("Active Directory") == "active-directory"
    assert "ruby" in t.ancestors("ruby-on-rails")


def test_v11_leaves_out_what_is_below_the_bar_or_not_a_skill():
    # At 2 distinct postings once a posting stored twice is counted once; Scrum is a working
    # method (HIR-72); bare Argo may be Argo Workflows. DECISIONS 2026-11-11 (HIR-219).
    # Neo4j graduated in v20 (HIR-351/HIR-360, 23 distinct jobs globally).
    t = Taxonomy.load()
    for label in ["AWS Glue", "Power Platform", "Scrum", "Argo", "sentence-transformers"]:
        assert t.resolve(label) is None, label


def test_ray_serve_hangs_under_ray_without_losing_distributed_systems():
    # HIR-72's triage recorded `ray-serve` [ray]; it shipped with `distributed-systems`
    # instead only because `ray` had not landed yet. v8 restores the recorded shape, and
    # `distributed-systems` survives as an ancestor through `ray`, so a parent walk is
    # unchanged. DECISIONS 2026-11-03.
    t = Taxonomy.load()
    assert t.skills["ray-serve"].parents == ("model-serving", "ray")
    assert "distributed-systems" in t.ancestors("ray-serve")
    assert "ray" in t.ancestors("ray-serve")
    assert t.skills["ray"].parents == ("distributed-systems",)


def test_v8_parents_follow_the_existing_precedents():
    # `ansible` under infrastructure-as-code follows `terraform`; `sagemaker` under `aws`
    # follows `vertex-ai` under `gcp`; `bash` takes no parent, as every other language
    # entry does. `nccl` takes `distributed-training` because `gpu-computing`, the id
    # HIR-72 proposed above it, never landed. DECISIONS 2026-11-03.
    t = Taxonomy.load()
    assert t.skills["ansible"].parents == ("infrastructure-as-code",)
    assert t.skills["terraform"].parents == ("infrastructure-as-code",)
    assert t.skills["sagemaker"].parents == ("aws",)
    assert t.skills["nccl"].parents == ("distributed-training",)
    assert t.skills["bash"].parents == ()
    assert t.skills["redis"].parents == ()
    assert "gpu-computing" not in t.skills


# --- HIR-177: taxonomy v9, the "test" word boundary ---


def test_v9_testing_is_displayed_as_software_testing_but_keeps_its_id():
    # The chart reads "Software Testing"; the id stays `testing` because 72 stored postings
    # and the Golden set point at it, and an id is never renamed once rows reference it
    # (taxonomy/README.md). DECISIONS 2026-11-05, HIR-177.
    t = Taxonomy.load()
    assert t.version >= 9
    assert t.skills["testing"].display == "Software Testing"


def test_v9_the_bare_word_testing_still_resolves():
    # It used to resolve as the display name. Renaming the display without adding the alias
    # would silently break two paths: extract.py's `new:` branch, where an unresolvable
    # label becomes a *proposed* skill instead of a mention, and web/src/cvSkills.js, which
    # matches a CV against display names and aliases. DECISIONS 2026-11-05, HIR-177.
    t = Taxonomy.load()
    for label in ("testing", "Testing", "Software Testing", "software testing"):
        assert t.resolve(label) == "testing", label


def test_v9_the_test_sharing_phrases_land_on_their_own_skills():
    # Four skills share the word "test". The boundary is written down in
    # taxonomy/README.md, "Skill boundaries". DECISIONS 2026-11-05, HIR-177.
    t = Taxonomy.load()
    for label, expected in [
        ("A/B test", "a-b-testing"),
        ("A/B testing", "a-b-testing"),
        ("split test", "a-b-testing"),
        ("split testing", "a-b-testing"),
        ("statistical testing", "statistics"),
        ("hypothesis testing", "statistics"),
        ("significance testing", "statistics"),
        ("model evaluation", "evaluation"),
        ("llm evaluation", "evaluation"),
        ("evaluation frameworks", "evaluation"),
        ("Evaluierung", "evaluation"),
        ("automated testing", "testing"),
        ("integration testing", "testing"),
        ("test automation", "testing"),
        ("automatisierte Tests", "testing"),
        ("Testautomatisierung", "testing"),
    ]:
        assert t.resolve(label) == expected, label


def test_v9_the_boundary_is_written_down_where_a_labeller_reaches_it():
    # The skill list has no per-entry description field, so the boundary lives in
    # taxonomy/README.md — which evals/LABELING.md already names as the source of truth for
    # what counts as a skill. This test fails if the section is deleted, which is how the
    # skill would drift back. DECISIONS 2026-11-05, HIR-177.
    readme = (Path(__file__).resolve().parent.parent / "taxonomy" / "README.md").read_text()
    assert "## Skill boundaries" in readme
    section = readme.split("## Skill boundaries", 1)[1].split("\n## ", 1)[0]
    for sid in ("a-b-testing", "statistics", "evaluation"):
        assert sid in section, sid
    labeling = (Path(__file__).resolve().parent.parent / "evals" / "LABELING.md").read_text()
    assert "taxonomy/README.md" in labeling


# --- HIR-181: taxonomy v10, the AI-assisted-coding skill in the market's own words ---


def test_v10_ai_coding_tools_is_the_display_name_and_the_id_is_unchanged():
    # The chart reads "AI Coding Tools" — one posting uses exactly that phrase and four
    # more say "AI coding tools". The id stays `ai-developer-tooling` because 70 stored
    # postings and six Goldens point at it, and an id is never renamed once rows reference
    # it (taxonomy/README.md). DECISIONS 2026-11-05, HIR-181.
    t = Taxonomy.load()
    assert t.version >= 10
    assert t.skills["ai-developer-tooling"].display == "AI Coding Tools"


def test_v10_the_old_display_name_still_resolves():
    # "AI developer tooling" used to resolve as the display name, and two stored postings
    # plus golden_009 quote it. Renaming without keeping the alias would send that phrase
    # down extract.py's `new:` path as a *proposed* skill instead of a mention, and would
    # stop web/src/cvSkills.js matching it in a CV. DECISIONS 2026-11-05, HIR-181.
    t = Taxonomy.load()
    for label in ("AI developer tooling", "ai developer tooling", "AI development tools"):
        assert t.resolve(label) == "ai-developer-tooling", label


def test_v10_the_market_spellings_resolve():
    # Every one of these was read off a stored `skill_mention.raw_text` for this skill, in
    # the 61 distinct quotes behind its 70 jobs — not guessed. DECISIONS 2026-11-05.
    t = Taxonomy.load()
    for label in (
        "AI Coding Tools",
        "AI coding tools",
        "AI coding assistants",
        "AI coding agents",
        "coding agents",
        "coding agent",
        "Agentic Coding",
        "agentic coding tools",
        "AI-assisted coding",
        "coding copilots",
        "AI-assisted development tools",
        "AI-assisted developer tooling",
        "AI-powered development tools",
        "AI-powered developer tools",
        "AI dev tools",
        "GenAI coding tools",
        # the German postings
        "KI-Coding-Agenten",
        "AI-Coding-Copiloten",
        "KI-gestützte Tools",
        "KI-Entwicklungstools",
        "Coding-Agenten",
    ):
        assert t.resolve(label) == "ai-developer-tooling", label


def test_v10_leaves_out_the_phrases_that_belong_to_the_neighbours():
    # "agentic development" and "agent-driven development" appear in real quotes but sit one
    # word from `agents` (building agents) and `tool-calling` (a model calling tools), which
    # the ticket names as the confusion to avoid. Bare "AI tools" / "KI-Tools" is too broad:
    # a posting asking for them need not mean coding. DECISIONS 2026-11-05, HIR-181.
    t = Taxonomy.load()
    for label in ("agentic development", "agent-driven development", "AI tools", "KI-Tools"):
        assert t.resolve(label) is None, label
    assert t.resolve("agents") == "agents"
    assert t.resolve("tool calling") == "tool-calling"


def test_v10_cursor_and_copilot_still_hang_off_it():
    # The two children are the specific tools under the renamed parent; the rename must not
    # move them. DECISIONS 2026-11-05, HIR-181.
    t = Taxonomy.load()
    assert t.skills["cursor"].parents == ("ai-developer-tooling",)
    assert t.skills["github-copilot"].parents == ("ai-developer-tooling",)
    for sid in ("cursor", "github-copilot"):
        assert "ai-developer-tooling" in t.ancestors(sid), sid


def test_v10_aliases_clear_the_browser_matchers_minimum():
    # cvSkills.js refuses any phrase under MIN_PHRASE = 3 characters, so an alias shorter
    # than that would resolve a job posting and be silently ignored in a CV.
    t = Taxonomy.load()
    for a in t.skills["ai-developer-tooling"].aliases:
        assert len(a) >= 3, a
        assert a == a.strip().lower(), a


# --- HIR-386: twelve more approved spellings, one display rename, and "genai" ----------

HIR_386_ALIASES = [
    ("make architecture decisions", "software-architecture"),
    ("hallucination risk", "hallucination-detection"),
    ("training ml models", "model-development"),
    ("scalable inference infrastructure", "ai-infrastructure"),
    ("secure healthcare application development", "data-privacy-and-security"),
    ("hipaa-compliant application development", "data-privacy-and-security"),
    ("model and endpoint operations", "mlops"),
    ("unstructured document parsing", "structured-data-extraction"),
    ("document parsing", "structured-data-extraction"),
    ("document processing", "structured-data-extraction"),
    ("information extraction", "structured-data-extraction"),
    ("intelligent document processing", "structured-data-extraction"),
    ("genai", "llms"),  # Chandler's answer on the ticket, 20 Nov
]


def test_hir386_the_approved_spellings_resolve_to_their_skills():
    t = Taxonomy.load()
    for label, sid in HIR_386_ALIASES:
        assert t.resolve(label) == sid, label
        assert label in t.skills[sid].aliases, label  # stored lower case, as written


def test_hir386_document_processing_is_the_display_name_and_the_id_is_unchanged():
    # Chandler, 20 Nov: "display only, keep the id".
    t = Taxonomy.load()
    assert t.skills["structured-data-extraction"].display == "Document processing & extraction"


def test_hir386_the_old_display_name_still_resolves():
    # Same reason as the v9 and v10 renames above: without it the old name would go down
    # the model's "new skill" path instead of counting, and a CV saying it would not match.
    t = Taxonomy.load()
    for label in (
        "Structured data extraction",
        "structured data extraction",
        "Document processing & extraction",
    ):
        assert t.resolve(label) == "structured-data-extraction", label


def test_hir390_cloudformation_is_a_skill_under_infrastructure_as_code():
    # Chandler, 20 Nov: "Terraform/CloudFormation" is an either/or pair, so CloudFormation
    # needs an entry of its own to share a group with Terraform.
    t = Taxonomy.load()
    s = t.skills["cloudformation"]
    assert s.display == "AWS CloudFormation"
    assert s.parents == t.skills["terraform"].parents == ("infrastructure-as-code",)
    for label in ("CloudFormation", "cloudformation", "AWS CloudFormation", "aws cloudformation"):
        assert t.resolve(label) == "cloudformation", label


def test_hir392_agent_harnesses_is_a_skill_under_agents():
    # Chandler, 20 Nov: "yes, agent harnesses, add it". Its own entry, under Agents.
    t = Taxonomy.load()
    s = t.skills["agent-harnesses"]
    assert s.display == "Agent harnesses"
    assert s.parents == ("agents",)
    for label in (
        "Agent harnesses",
        "agent harness",
        "agent harnesses",
        "agentic harness",
        "Agentic harnesses",
    ):
        assert t.resolve(label) == "agent-harnesses", label


def test_hir392_an_evaluation_harness_is_not_an_agent_harness():
    # An evaluation harness is a different thing (it stays under Evaluation), and a bare
    # "harness" names neither, so neither spelling reaches the new skill.
    t = Taxonomy.load()
    for label in ("evaluation harness", "evaluation harnesses", "harness", "harnesses"):
        assert t.resolve(label) != "agent-harnesses", label
    assert "harness" not in t.skills["agent-harnesses"].aliases
    assert "harnesses" not in t.skills["agent-harnesses"].aliases


def test_hir386_genai_does_not_swallow_genai_coding_tools():
    # The longer spelling still lands on AI Coding Tools, both when a label is resolved and
    # when a posting's text is searched for the new spellings.
    from app.targeted_reread import names_pattern

    t = Taxonomy.load()
    assert t.resolve("GenAI coding tools") == "ai-developer-tooling"
    assert t.resolve("GenAI") == "llms"
    pat = names_pattern(["genai", "genai coding tools"])
    assert pat.search("experience with GenAI coding tools").group(0) == "GenAI coding tools"


# --- a skill id is never removed once rows reference it (HIR-209) ----------------------
#
# taxonomy/README.md: an id is "stable; never rename once rows reference it". Nothing
# checked it. A removed or renamed id takes that skill off the chart for every job that
# mentions it — skill_mention rows keep pointing at an id the taxonomy no longer knows, and
# nothing raises. tests/fixtures/skill_ids.json is the list of ids that have ever been
# committed; `uv run python scripts/record_skill_ids.py` appends new ones and never removes
# one, so an id that disappears cannot be made to pass by re-running it.

KNOWN_IDS = ROOT / "tests" / "fixtures" / "skill_ids.json"


def test_no_skill_id_has_disappeared_from_the_taxonomy():
    known = set(json.loads(KNOWN_IDS.read_text()))
    current = set(Taxonomy.load().skills)
    gone = sorted(known - current)
    assert not gone, (
        "skill id(s) removed or renamed: "
        + ", ".join(gone)
        + ". Every job that mentions one loses that skill from the chart, with no error"
        " anywhere, and the stored rows still point at it. Keep the id and change the"
        " display name, or add the old spelling as an alias of the new entry."
    )


def test_every_current_skill_id_is_recorded():
    """So a removal cannot be hidden by deleting the id from the list in the same commit."""
    known = set(json.loads(KNOWN_IDS.read_text()))
    missing = sorted(set(Taxonomy.load().skills) - known)
    assert not missing, (
        "new skill id(s) not recorded: "
        + ", ".join(missing)
        + ". Run `uv run python scripts/record_skill_ids.py` and commit"
        " tests/fixtures/skill_ids.json with them."
    )


def test_the_recorded_list_is_sorted_and_has_no_duplicates():
    """It is appended to by a script and read in diffs, so its order is part of it."""
    ids = json.loads(KNOWN_IDS.read_text())
    assert ids == sorted(set(ids))


def test_hir541_asr_alias_removed_from_speech_recognition():
    """HIR-541: 'asr' is ambiguous (e.g. tomography ASR on job 2814), so it must not
    resolve to speech-recognition while unambiguous aliases still do."""
    tax = Taxonomy.load()
    entry = tax.skills["speech-recognition"]
    assert "asr" not in [a.strip().lower() for a in entry.aliases]
    assert tax.resolve("asr") is None
    assert tax.resolve("automatic speech recognition") == "speech-recognition"
    assert tax.resolve("speech-to-text") == "speech-recognition"
    assert tax.resolve("stt") == "speech-recognition"


def test_hir618_short_name_aliases():
    """HIR-618: unambiguous short forms (3+ chars) resolve to their canonical skills,
    while ambiguous or <3-char forms stay absent."""
    tax = Taxonomy.load()
    assert tax.resolve("k8s") == "kubernetes"
    assert tax.resolve("sklearn") == "scikit-learn"
    assert tax.resolve("keras") == "tensorflow"
    assert tax.resolve("tf.keras") == "tensorflow"
    for absent in ("tf", "py", "ts"):
        assert tax.resolve(absent) is None, absent


def test_hir131_datadog_under_observability():
    """HIR-131: Datadog joined the taxonomy in v17 under observability (FSDP already in v11)."""
    tax = Taxonomy.load()
    assert tax.version >= 17
    assert tax.resolve("Datadog") == "datadog"
    assert tax.resolve("DataDog") == "datadog"
    assert tax.skills["datadog"].parents == ("observability",)
    assert "observability" in tax.ancestors("datadog")
    assert tax.resolve("FSDP") == "fsdp"
    assert tax.skills["fsdp"].parents == ("distributed-training",)


def test_hir475_fde_proposed_skills_added():
    """HIR-475: all 17 verified FDE proposed skills landed in v18 with expected parents."""
    tax = Taxonomy.load()
    assert tax.version >= 18
    expected = [
        ("ai-governance", ("data-privacy-and-security",), ["AI Governance"]),
        ("azure-bicep", ("azure", "infrastructure-as-code"), ["Azure Bicep", "bicep"]),
        ("azure-openai", ("azure", "openai-api"), ["Azure OpenAI", "azure openai service"]),
        (
            "azure-synapse-analytics",
            ("azure", "data-warehousing"),
            ["Azure Synapse Analytics", "azure synapse"],
        ),
        ("claude-agent-sdk", ("agents",), ["Claude Agent SDK", "claude agents sdk"]),
        ("clickhouse", ("sql",), ["ClickHouse"]),
        ("data-governance", ("data-privacy-and-security",), ["Data Governance"]),
        ("delta-lake", ("data-engineering",), ["Delta Lake"]),
        ("expressjs", ("node-js", "apis"), ["Express.js"]),
        ("lora", ("fine-tuning",), ["LoRA", "qlora", "low-rank adaptation"]),
        ("opc-ua", (), ["OPC UA", "opcua"]),
        ("openai-agents-sdk", ("agents",), ["OpenAI Agents SDK", "openai agent sdk"]),
        ("salesforce", (), ["Salesforce"]),
        ("servicenow", (), ["ServiceNow"]),
        ("structured-outputs", ("llms",), ["Structured Outputs", "structured output", "json mode"]),
        ("webhooks", ("apis",), ["Webhooks", "webhook"]),
        ("windsurf", ("ai-developer-tooling",), ["Windsurf"]),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        assert tax.skills[sid].parents == parents, (sid, tax.skills[sid].parents)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)


def test_hir475_turned_down_fde_labels_stay_out():
    """HIR-475: turned-down generic/consumer/buzzword labels and bare 'Express' stay out."""
    tax = Taxonomy.load()
    for label in (
        "ChatGPT",
        "Databases",
        "Data Structures and Algorithms",
        "Spec-Driven Development",
        "Express",
    ):
        assert tax.resolve(label) is None, label


def test_hir334_sf_recall_aliases_resolve_in_v19():
    """HIR-334: 12 verified aliases added to 5 existing skills in taxonomy v19."""
    tax = Taxonomy.load()
    assert tax.version >= 19
    expected = [
        ("interpretability", "explainable-ai"),
        ("Interpretability", "explainable-ai"),
        ("ml infrastructure", "ai-infrastructure"),
        ("ML Infrastructure", "ai-infrastructure"),
        ("retrieval systems", "rag"),
        ("developing ml models", "model-development"),
        ("developing ai/ml models", "model-development"),
        ("developing machine learning models", "model-development"),
        ("deploying ai/ml models", "ai-deployment"),
        ("deploying ml systems", "ai-deployment"),
        ("deploying llm systems", "ai-deployment"),
        ("deploying agent systems", "ai-deployment"),
        ("integrating models into production", "ai-deployment"),
        ("productionizing models", "ai-deployment"),
    ]
    for label, sid in expected:
        assert tax.resolve(label) == sid, (label, sid)


def test_hir334_fp_prone_generic_phrases_stay_out():
    """HIR-334: bare 'memory' and 'technical architectures' remain unmapped to avoid FPs."""
    tax = Taxonomy.load()
    for label in ("memory", "Memory", "technical architectures", "Technical Architectures"):
        assert tax.resolve(label) is None, label


def test_hir351_hir360_city_proposed_skills_added():
    """HIR-351 & HIR-360: all 22 verified city-batch skills landed in v20 with expected parents."""
    tax = Taxonomy.load()
    assert tax.version >= 20
    expected = [
        ("amazon-eks", ("aws", "kubernetes"), ["Amazon EKS", "aws eks", "eks"]),
        ("amazon-sqs", ("aws",), ["Amazon SQS", "aws sqs", "sqs"]),
        ("anomaly-detection", ("machine-learning",), ["Anomaly Detection"]),
        (
            "azure-machine-learning",
            ("azure",),
            ["Azure Machine Learning", "azure ml", "azureml"],
        ),
        ("diffusion-models", ("deep-learning",), ["Diffusion Models", "diffusion model"]),
        ("dpo", ("fine-tuning",), ["DPO", "direct preference optimization"]),
        ("feature-stores", ("mlops",), ["Feature Stores", "feature store"]),
        ("graph-databases", (), ["Graph Databases", "graph database", "graph db"]),
        (
            "hpc",
            (),
            ["HPC", "high-performance computing", "high performance computing"],
        ),
        ("imitation-learning", ("machine-learning",), ["Imitation Learning"]),
        ("infiniband", ("networking",), ["InfiniBand"]),
        (
            "microsoft-graph",
            ("apis",),
            ["Microsoft Graph", "microsoft graph api", "ms graph"],
        ),
        ("milvus", ("vector-databases",), ["Milvus"]),
        ("mlir", (), ["MLIR"]),
        ("neo4j", ("graph-databases",), ["Neo4j"]),
        ("off-policy-evaluation", ("evaluation",), ["Off-Policy Evaluation"]),
        ("powershell", (), ["PowerShell"]),
        ("rdma", ("networking",), ["RDMA", "remote direct memory access"]),
        (
            "rlhf",
            ("fine-tuning", "reinforcement-learning"),
            ["RLHF", "reinforcement learning from human feedback"],
        ),
        ("scipy", ("python",), ["SciPy"]),
        ("spark-ml", ("apache-spark", "machine-learning"), ["Spark ML", "spark mllib", "mllib"]),
        (
            "synthetic-data-generation",
            ("machine-learning",),
            ["Synthetic Data Generation", "synthetic data"],
        ),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        entry = tax.skills[sid]
        assert entry.reviewed is True, sid
        assert entry.parents == parents, (sid, entry.parents)
        for alias in entry.aliases:
            assert len(alias) >= 3, (sid, alias)
            assert alias == alias.strip().lower(), (sid, alias)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)

    assert "graph-databases" in tax.ancestors("neo4j")
    assert {"aws", "cloud", "kubernetes", "containerization"} <= tax.ancestors("amazon-eks")
    assert {"fine-tuning", "reinforcement-learning", "machine-learning", "ai-ml"} <= tax.ancestors(
        "rlhf"
    )


def test_hir351_hir360_turned_down_city_labels_stay_out():
    """HIR-351 & HIR-360: ambiguous, umbrella, and collision-prone labels stay out."""
    tax = Taxonomy.load()
    for label in (
        "Triton",
        "Responsible AI",
        "C",
        "Data Structures and Algorithms",
        "Workflow Orchestration",
        "Performance Profiling",
        "Performance Optimization",
        "Caching",
        "Simulation",
        "Embedded Systems",
        "GPU Computing",
        "Microsoft 365",
        "Diffusion",
        "Alignment",
        "Feast",
    ):
        assert tax.resolve(label) is None, label


def test_hir1338_taxonomy_v21_batch1_skills_added():
    """HIR-1338: all 9 Global Top-40 Batch 1 skills landed in v21 with expected parents."""
    tax = Taxonomy.load()
    assert tax.version >= 21
    assert len(tax.skills) >= 304
    expected = [
        ("a2a", ("agents",), ["A2A", "agent-to-agent", "agent2agent", "a2a protocol"]),
        (
            "amazon-ecs",
            ("aws", "containerization"),
            [
                "Amazon ECS",
                "aws ecs",
                "amazon elastic container service",
                "elastic container service",
            ],
        ),
        (
            "amazon-redshift",
            ("aws", "data-warehousing"),
            ["Amazon Redshift", "redshift", "aws redshift"],
        ),
        ("aws-lambda", ("aws", "serverless"), ["AWS Lambda", "amazon lambda"]),
        ("django", ("python",), ["Django"]),
        ("grpc", ("apis",), ["gRPC", "grpc"]),
        ("looker", ("business-intelligence",), ["Looker"]),
        (
            "microsoft-copilot-studio",
            ("agents",),
            ["Microsoft Copilot Studio", "copilot studio"],
        ),
        (
            "vision-language-action-models",
            ("deep-learning",),
            [
                "Vision-Language-Action Models",
                "vla",
                "vlas",
                "vision-language-action",
                "vision language action models",
                "vision language action",
            ],
        ),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        entry = tax.skills[sid]
        assert entry.reviewed is True, sid
        assert entry.parents == parents, (sid, entry.parents)
        for alias in entry.aliases:
            assert len(alias) >= 3, (sid, alias)
            assert alias == alias.strip().lower(), (sid, alias)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)

    assert {"aws", "cloud", "containerization"} <= tax.ancestors("amazon-ecs")
    assert {"aws", "cloud", "data-warehousing"} <= tax.ancestors("amazon-redshift")
    assert {"aws", "cloud", "serverless"} <= tax.ancestors("aws-lambda")
    assert "agents" in tax.ancestors("a2a")
    assert "agents" in tax.ancestors("microsoft-copilot-studio")
    assert "deep-learning" in tax.ancestors("vision-language-action-models")


def test_hir1338_alias_guardrails_stay_out():
    """HIR-1338: collision-prone bare aliases stay unmapped or keep their existing target."""
    tax = Taxonomy.load()
    for label in ("lambda", "Lambda", "ecs", "ECS", "Microsoft Copilot", "Looker Studio"):
        assert tax.resolve(label) is None, label
    # Bare "copilot" stays on github-copilot, never microsoft-copilot-studio.
    assert tax.resolve("copilot") == "github-copilot"


def test_hir1337_taxonomy_v22_batch2_skills_added():
    """HIR-1337: multimodal-models, ocr, and vision-language-models landed in v22."""
    tax = Taxonomy.load()
    assert tax.version >= 22
    assert len(tax.skills) >= 307
    expected = [
        (
            "multimodal-models",
            ("deep-learning",),
            [
                "Multimodal Models",
                "multimodal ai",
                "multimodal ai systems",
                "multimodal llms",
                "multimodal llm",
                "multimodal machine learning",
                "multimodal model",
                "multi-modal models",
                "multi-modal ai",
            ],
        ),
        (
            "ocr",
            ("computer-vision",),
            ["OCR", "ocr", "optical character recognition"],
        ),
        (
            "vision-language-models",
            ("computer-vision", "llms"),
            [
                "Vision-Language Models",
                "vlm",
                "vlms",
                "vision language models",
                "vision-language model",
                "vision language model",
            ],
        ),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        entry = tax.skills[sid]
        assert entry.reviewed is True, sid
        assert entry.parents == parents, (sid, entry.parents)
        for alias in entry.aliases:
            assert len(alias) >= 3, (sid, alias)
            assert alias == alias.strip().lower(), (sid, alias)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)

    assert "deep-learning" in tax.ancestors("multimodal-models")
    assert {"computer-vision", "deep-learning"} <= tax.ancestors("ocr")
    assert {"computer-vision", "deep-learning", "llms"} <= tax.ancestors("vision-language-models")


def test_hir1337_alias_guardrails_stay_out():
    """HIR-1337: bare multimodal/multi-modal and non-AI phrases never map to multimodal-models."""
    tax = Taxonomy.load()
    for label in (
        "multimodal",
        "Multimodal",
        "multi-modal",
        "Multi-modal",
        "Multimodal Neurons",
        "multi-modal data fusion",
    ):
        assert tax.resolve(label) is None, label


def test_hir1341_taxonomy_v23_skills_added():
    """HIR-1341: 12 cloud/AI/systems skills landed in Taxonomy v23."""
    tax = Taxonomy.load()
    assert tax.version >= 23
    assert len(tax.skills) >= 319
    expected = [
        (
            "aws-cdk",
            ("aws", "infrastructure-as-code"),
            ["AWS CDK", "amazon cdk", "aws cloud development kit"],
        ),
        (
            "aws-step-functions",
            ("aws", "serverless"),
            ["AWS Step Functions", "step functions"],
        ),
        (
            "dspy",
            ("llms", "prompt-engineering"),
            ["DSPy", "dspy"],
        ),
        (
            "google-cloud-dataflow",
            ("gcp", "data-pipelines"),
            ["Google Cloud Dataflow", "cloud dataflow", "gcp dataflow"],
        ),
        (
            "google-cloud-pubsub",
            ("gcp", "event-driven-systems"),
            [
                "Google Cloud Pub/Sub",
                "cloud pub/sub",
                "gcp pub/sub",
                "google pub/sub",
            ],
        ),
        (
            "google-kubernetes-engine",
            ("gcp", "kubernetes"),
            ["Google Kubernetes Engine", "gcp gke"],
        ),
        (
            "information-retrieval",
            ("nlp",),
            ["Information Retrieval", "information retrieval"],
        ),
        (
            "ollama",
            ("open-source-llms",),
            ["Ollama", "ollama"],
        ),
        (
            "protocol-buffers",
            ("apis",),
            ["Protocol Buffers", "protobuf"],
        ),
        (
            "pydantic",
            ("python",),
            ["Pydantic", "pydantic"],
        ),
        (
            "rabbitmq",
            ("event-driven-systems",),
            ["RabbitMQ", "rabbitmq"],
        ),
        (
            "relational-databases",
            ("sql",),
            ["Relational Databases", "relational database", "rdbms"],
        ),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        entry = tax.skills[sid]
        assert entry.reviewed is True, sid
        assert entry.parents == parents, (sid, entry.parents)
        for alias in entry.aliases:
            assert len(alias) >= 3, (sid, alias)
            assert alias == alias.strip().lower(), (sid, alias)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)

    assert {"aws", "cloud", "infrastructure-as-code"} <= tax.ancestors("aws-cdk")
    assert {"aws", "cloud", "serverless"} <= tax.ancestors("aws-step-functions")
    assert {"llms", "prompt-engineering"} <= tax.ancestors("dspy")
    assert {"cloud", "data-pipelines", "gcp"} <= tax.ancestors("google-cloud-dataflow")
    assert {"cloud", "event-driven-systems", "gcp"} <= tax.ancestors("google-cloud-pubsub")
    assert {"cloud", "containerization", "gcp", "kubernetes"} <= tax.ancestors(
        "google-kubernetes-engine"
    )
    assert {"ai-ml", "machine-learning", "nlp"} <= tax.ancestors("information-retrieval")
    assert {"llms", "open-source-llms"} <= tax.ancestors("ollama")
    assert "apis" in tax.ancestors("protocol-buffers")
    assert "python" in tax.ancestors("pydantic")
    assert "event-driven-systems" in tax.ancestors("rabbitmq")
    assert "sql" in tax.ancestors("relational-databases")


def test_hir1341_alias_guardrails_stay_out():
    """HIR-1341: bare gke/cdk/dataflow/pub/sub/pubsub stay unmapped; pydantic != pydanticai."""
    tax = Taxonomy.load()
    for label in (
        "gke",
        "GKE",
        "cdk",
        "CDK",
        "dataflow",
        "Dataflow",
        "pub/sub",
        "Pub/Sub",
        "pubsub",
        "PubSub",
    ):
        assert tax.resolve(label) is None, label
    assert tax.resolve("Pydantic") == "pydantic"
    assert tax.resolve("PydanticAI") == "pydanticai"


def test_hir1341_taxonomy_v24_skills_added():
    """HIR-1341 Batch 2: 12 core Data Engineer skills landed in Taxonomy v24."""
    tax = Taxonomy.load()
    assert tax.version >= 24
    assert len(tax.skills) >= 331
    expected = [
        (
            "airbyte",
            ("data-pipelines",),
            ["Airbyte", "airbyte"],
        ),
        (
            "amazon-athena",
            ("aws", "sql"),
            ["Amazon Athena", "aws athena"],
        ),
        (
            "amazon-kinesis",
            ("aws", "event-driven-systems"),
            ["Amazon Kinesis", "aws kinesis", "kinesis"],
        ),
        (
            "apache-beam",
            ("data-pipelines",),
            ["Apache Beam", "apache beam"],
        ),
        (
            "apache-hudi",
            ("data-engineering",),
            ["Apache Hudi", "hudi"],
        ),
        (
            "apache-iceberg",
            ("data-engineering",),
            ["Apache Iceberg", "iceberg"],
        ),
        (
            "duckdb",
            ("sql",),
            ["DuckDB", "duckdb"],
        ),
        (
            "fivetran",
            ("data-pipelines",),
            ["Fivetran", "fivetran"],
        ),
        (
            "great-expectations",
            ("data-engineering",),
            ["Great Expectations", "great expectations"],
        ),
        (
            "metabase",
            ("business-intelligence",),
            ["Metabase", "metabase"],
        ),
        (
            "polars",
            ("python",),
            ["Polars", "polars"],
        ),
        (
            "trino",
            ("sql", "data-engineering"),
            ["Trino", "trino"],
        ),
    ]
    for sid, parents, labels in expected:
        assert sid in tax.skills, sid
        entry = tax.skills[sid]
        assert entry.reviewed is True, sid
        assert entry.parents == parents, (sid, entry.parents)
        for alias in entry.aliases:
            assert len(alias) >= 3, (sid, alias)
            assert alias == alias.strip().lower(), (sid, alias)
        for label in labels:
            assert tax.resolve(label) == sid, (label, sid)

    assert "data-pipelines" in tax.ancestors("airbyte")
    assert {"aws", "cloud", "sql"} <= tax.ancestors("amazon-athena")
    assert {"aws", "cloud", "event-driven-systems"} <= tax.ancestors("amazon-kinesis")
    assert "data-pipelines" in tax.ancestors("apache-beam")
    assert "data-engineering" in tax.ancestors("apache-hudi")
    assert "data-engineering" in tax.ancestors("apache-iceberg")
    assert "sql" in tax.ancestors("duckdb")
    assert "data-pipelines" in tax.ancestors("fivetran")
    assert "data-engineering" in tax.ancestors("great-expectations")
    assert "business-intelligence" in tax.ancestors("metabase")
    assert "python" in tax.ancestors("polars")
    assert {"sql", "data-engineering"} <= tax.ancestors("trino")


def test_hir1341_v24_alias_guardrails_stay_out():
    """HIR-1341 Batch 2: bare athena, bare beam, and multi-GeV beamlines stay unmapped."""
    tax = Taxonomy.load()
    for label in (
        "athena",
        "Athena",
        "beam",
        "Beam",
        "multi-GeV beamlines",
        "beamlines",
    ):
        assert tax.resolve(label) is None, label
