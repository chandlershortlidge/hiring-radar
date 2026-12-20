import { describe, expect, it } from "vitest";
import { MIN_PHRASE, flatten, matchCvSkills, occursAsWord, phrasesFor } from "./cvSkills.js";

// A slice of the real taxonomy (v5 ids, displays and aliases), including every entry whose
// name is short or case-sensitive enough to be a hazard.
const TAX = [
  { id: "python", display: "Python", aliases: [] },
  { id: "pytorch", display: "PyTorch", aliases: ["torch"] },
  { id: "rag", display: "RAG", aliases: ["retrieval-augmented generation"] },
  { id: "react", display: "React", aliases: [] },
  { id: "react-agent-pattern", display: "ReAct", aliases: [] },
  { id: "go", display: "Go", aliases: ["golang"] },
  { id: "r-lang", display: "R", aliases: [] },
  { id: "csharp", display: "C#", aliases: [] },
  { id: "cpp", display: "C++", aliases: [] },
  { id: "javascript", display: "JavaScript", aliases: ["js"] },
  { id: "aws", display: "AWS", aliases: [] },
  { id: "triton-inference-server", display: "Triton Inference Server", aliases: ["NVIDIA Triton"] },
];

const ids = (text) => matchCvSkills(text, TAX).ids;

describe("matchCvSkills", () => {
  it("matches a display name and an alias, and reports which phrase hit", () => {
    const { ids, found } = matchCvSkills("Built pipelines in Python with torch.", TAX);
    expect(ids).toEqual(["python", "pytorch"]);
    expect(found.find((f) => f.id === "pytorch").phrase).toBe("torch");
    expect(found.find((f) => f.id === "python").phrase).toBe("Python");
  });

  it("is case-insensitive for ordinary skills", () => {
    expect(ids("PYTHON, python, Python")).toContain("python");
    expect(ids("aws lambda")).toContain("aws");
  });

  it("returns ids sorted and each skill at most once", () => {
    const got = ids("Python Python python and AWS and RAG");
    expect(got).toEqual(["aws", "python", "rag"]);
  });

  it("returns nothing for an empty or non-string CV", () => {
    expect(ids("")).toEqual([]);
    expect(matchCvSkills(undefined, TAX).ids).toEqual([]);
    expect(matchCvSkills("Python", undefined).ids).toEqual([]);
  });

  describe("word boundaries", () => {
    it("does not match inside a longer word", () => {
      expect(ids("ragged edges and a goner")).toEqual([]);
      expect(ids("I was going to the shop")).not.toContain("go");
      expect(ids("Pythonista")).toEqual([]);
    });

    it("matches next to punctuation and across lines", () => {
      expect(ids("Skills: Python, AWS.\n- RAG\n")).toEqual(["aws", "python", "rag"]);
      expect(ids("(Python)")).toContain("python");
    });

    it("matches a phrase ending in punctuation even when a digit follows", () => {
      // "C++" ends in '+', so no right-hand boundary is required.
      expect(ids("Wrote C++11 for three years")).toContain("cpp");
      expect(ids("C++ and Python")).toContain("cpp");
    });

    it("matches a multi-word phrase", () => {
      expect(ids("served models on NVIDIA Triton in prod")).toContain("triton-inference-server");
      expect(ids("built retrieval-augmented generation over our docs")).toContain("rag");
    });

    it("matches a multi-word phrase a PDF wrapped across lines", () => {
      // How pdf.js hands back a wrapped line: the break lands mid-phrase.
      expect(ids("served models on NVIDIA\nTriton in prod")).toContain("triton-inference-server");
      expect(ids("NVIDIA   Triton")).toContain("triton-inference-server");
      expect(ids("retrieval-augmented\n   generation")).toContain("rag");
    });
  });

  describe("ReAct vs React (case carries meaning)", () => {
    it("tells the framework from the agent pattern", () => {
      expect(ids("Front end in React with hooks")).toEqual(["react"]);
      expect(ids("Agents using the ReAct loop")).toEqual(["react-agent-pattern"]);
    });

    it("does not let a lowercase mention claim either", () => {
      expect(ids("we react to incidents quickly")).toEqual([]);
    });

    it("can match both when the CV names both", () => {
      expect(ids("React front end; ReAct agents")).toEqual(["react", "react-agent-pattern"]);
    });
  });

  describe("phrases too short to be trusted", () => {
    it("never matches a bare R or C#", () => {
      expect(ids("R&D lead. Modelling in R. Also C#.")).toEqual([]);
    });

    it("never matches a bare Go, but does match golang", () => {
      expect(ids("Go-live owner; go to market")).not.toContain("go");
      expect(ids("Services in golang")).toContain("go");
    });

    it("still matches a 3-character name", () => {
      expect(ids("Owned the RAG stack")).toContain("rag");
      expect(ids("Owned the AWS bill")).toContain("aws");
    });

    it("drops the 2-character 'js' alias, but JavaScript itself still matches", () => {
      expect(ids("Wrote plain js")).toEqual([]);
      expect(ids("Wrote plain JavaScript")).toContain("javascript");
    });

    it("drops short phrases from a skill's phrase list", () => {
      expect(phrasesFor({ display: "C#", aliases: [] })).toEqual([]);
      expect(phrasesFor({ display: "Go", aliases: ["golang"] })).toEqual(["golang"]);
      expect(MIN_PHRASE).toBe(3);
    });
  });

  it("reads a realistic CV without inventing skills", () => {
    const cv = `
      Jane Doe — Machine Learning Engineer, Berlin

      EXPERIENCE
      Acme GmbH (2023–2026). Shipped a retrieval-augmented generation assistant used by
      40,000 customers. Served fine-tuned models on NVIDIA Triton behind AWS. Training
      code in Python and PyTorch. Went to market with a React dashboard.

      EDUCATION
      MSc Computer Science. Thesis on reinforcement learning.
    `;
    expect(ids(cv)).toEqual([
      "aws", "python", "pytorch", "rag", "react", "triton-inference-server",
    ]);
  });
});

describe("hyphens and slashes are word separators (HIR-100)", () => {
  // Its own slice: these entries are multi-word or punctuated, which is what the rule is
  // about, and adding them to TAX would change every exact-array expectation above.
  const COMPOUNDS = [
    ...TAX,
    { id: "prompt-engineering", display: "prompt engineering", aliases: [] },
    { id: "docker", display: "Docker", aliases: ["container technologies"] },
    { id: "machine-learning", display: "machine learning", aliases: [] },
    { id: "kubernetes", display: "Kubernetes", aliases: ["deployment patterns"] },
    { id: "agent-frameworks", display: "agent frameworks", aliases: ["orchestration frameworks"] },
    { id: "sqlite", display: "SQLite", aliases: [] },
    { id: "postgres", display: "Postgres", aliases: ["PostgreSQL"] },
    { id: "tool-calling", display: "tool calling", aliases: ["function calling"] },
    { id: "dotnet", display: ".NET", aliases: [] },
    { id: "nodejs", display: "Node.js", aliases: [] },
    { id: "tool-call-hyphen", display: "tool-call", aliases: [] },
    { id: "cicd", display: "CI/CD", aliases: [] },
  ];
  const ids = (text) => matchCvSkills(text, COMPOUNDS).ids;

  it("matches a hyphenated compound against the spaced phrase", () => {
    expect(ids("Erfahrung mit Prompt-Engineering")).toContain("prompt-engineering");
    expect(ids("Container-Technologien wie Docker")).toContain("docker");
    expect(ids("Deployment-Patterns in der Cloud")).toContain("kubernetes");
    expect(ids("Kenntnisse in Machine-Learning-Konzepten")).toContain("machine-learning");
    expect(ids("Orchestrierungs-Frameworks")).not.toContain("agent-frameworks");
    expect(ids("Orchestration-Frameworks kennen")).toContain("agent-frameworks");
  });

  it("matches both sides of a slashed pair", () => {
    const got = ids("Datenbanken: SQLite/Postgres");
    expect(got).toContain("sqlite");
    expect(got).toContain("postgres");
  });

  it("matches a phrase split by a slash in the text", () => {
    const got = ids("tool/function calling with the API");
    expect(got).toContain("tool-calling");
  });

  it("matches a hyphenated phrase against spaced text, and the reverse", () => {
    // phrase "tool-call" against spaced text
    expect(ids("we do a tool call per step")).toContain("tool-call-hyphen");
    // phrase "CI/CD" against spaced and hyphenated text
    expect(ids("owned CI CD pipelines")).toContain("cicd");
    expect(ids("owned CI-CD pipelines")).toContain("cicd");
    expect(ids("owned CI/CD pipelines")).toContain("cicd");
  });

  it("reports the taxonomy's own spelling, not the flattened one", () => {
    const { found } = matchCvSkills("Erfahrung mit Prompt-Engineering", COMPOUNDS);
    expect(found.find((f) => f.id === "prompt-engineering").phrase).toBe("prompt engineering");
  });

  it("leaves dots alone, so .NET and Node.js still match as one token", () => {
    expect(ids("backend in .NET and Node.js")).toEqual(
      expect.arrayContaining(["dotnet", "nodejs"]),
    );
    // and a dot is still not a separator: "NET" alone must not claim ".NET"
    expect(ids("NET revenue grew")).not.toContain("dotnet");
    expect(ids("node js scripts")).not.toContain("nodejs");
  });

  it("keeps every rule the fix had to leave alone", () => {
    expect(ids("Wrote C++11 for three years")).toContain("cpp");
    expect(ids("Front end in React with hooks")).toContain("react");
    expect(ids("Front end in React with hooks")).not.toContain("react-agent-pattern");
    expect(ids("Agents using the ReAct loop")).toContain("react-agent-pattern");
    expect(ids("Go-live owner; go to market")).not.toContain("go");
    expect(ids("Wrote plain js")).not.toContain("javascript");
    expect(ids("R&D lead. Modelling in R.")).not.toContain("r-lang");
  });

  it("flattens separators but not other punctuation", () => {
    expect(flatten("Machine-Learning/Konzepten")).toBe("Machine Learning Konzepten");
    expect(flatten("Node.js")).toBe("Node.js");
    expect(flatten("C++")).toBe("C++");
    expect(flatten("  a - b  ")).toBe("a b");
    expect(flatten(undefined)).toBe("");
  });
});

describe("occursAsWord", () => {
  it("requires a boundary on sides where the phrase edge is alphanumeric", () => {
    expect(occursAsWord("a go b", "go")).toBe(true);
    expect(occursAsWord("ago b", "go")).toBe(false);
    expect(occursAsWord("a going", "go")).toBe(false);
    expect(occursAsWord("c++11", "c++")).toBe(true);
    expect(occursAsWord("", "go")).toBe(false);
    expect(occursAsWord("go", "")).toBe(false);
  });

  it("keeps scanning past a rejected occurrence", () => {
    // first "go" is inside "ago", the second stands alone
    expect(occursAsWord("ago, then go", "go")).toBe(true);
  });

  it("treats accented letters as word characters", () => {
    expect(occursAsWord("begrüßen", "grü")).toBe(false);
  });
});

// HIR-661: the CV-only rules on top of the literal match, from the persona CVs.
describe("CV-only rules (HIR-661)", () => {
  const T = [
    ...TAX,
    { id: "machine-learning", display: "Machine Learning", aliases: [] },
    { id: "scikit-learn", display: "scikit-learn", aliases: [] },
    { id: "kubernetes", display: "Kubernetes", aliases: [] },
    { id: "software-architecture", display: "Software Architecture", aliases: [] },
    { id: "testing", display: "Software Testing", aliases: ["testing"] },
    { id: "a-b-testing", display: "A/B Testing", aliases: ["a/b test"] },
  ];
  const got = (text) => matchCvSkills(text, T).ids;

  it("reads spellings the skill list has no alias for", () => {
    expect(got("Models in sklearn, deployed on k8s")).toEqual(expect.arrayContaining(["scikit-learn", "kubernetes"]));
    expect(got("Led the system design of the payments platform")).toContain("software-architecture");
  });

  it("reads a bare Go only as an item of a list", () => {
    expect(got("Languages: Python, Go, SQL")).toContain("go");
    expect(got("Skills\nGo\nPython")).toContain("go");
    expect(got("Python | Go | Rust")).toContain("go");
    expect(got("Go-live owner; go to market. Let's Go!")).not.toContain("go");
    expect(got("Ready to Go further")).not.toContain("go");
  });

  it("ticks Machine Learning from scikit-learn, regression or classification", () => {
    expect(got("scikit-learn")).toContain("machine-learning");
    expect(got("Linear regression on rent data")).toContain("machine-learning");
    expect(got("Image classification")).toContain("machine-learning");
    expect(matchCvSkills("regression", T).found.find((f) => f.id === "machine-learning").phrase).toBe("regression");
  });

  it("ticks Machine Learning from Regression or Classification written with a capital (HIR-1064)", () => {
    expect(got("Linear Regression")).toContain("machine-learning");
    expect(got("Logistic Regression")).toContain("machine-learning");
    expect(got("Image Classification")).toContain("machine-learning");
    expect(got("Skills: Regression, Classification, Clustering")).toContain("machine-learning");
    expect(got("Python, SQL, Logistic Regression, Random Forest, Tableau")).toContain("machine-learning");
  });

  it("does not tick Machine Learning from regression testing in any case (HIR-1064)", () => {
    expect(got("Regression Testing")).not.toContain("machine-learning");
    expect(got("regression Testing")).not.toContain("machine-learning");
    expect(got("REGRESSION TESTS")).not.toContain("machine-learning");
  });

  it("does not tick Machine Learning from regression testing", () => {
    expect(got("Wrote regression tests and ran the regression test suite")).not.toContain("machine-learning");
    expect(got("Owned regression testing")).not.toContain("machine-learning");
  });

  // HIR-1165: "Regression" in a list of kinds of test is testing, not a model.
  it("does not tick Machine Learning from Regression in a list of tests", () => {
    expect(got("Testing: Functional, Regression, Smoke")).not.toContain("machine-learning");
    expect(got("Manual, Regression and Integration Testing")).not.toContain("machine-learning");
    expect(got("Regression & Unit Tests, Selenium")).not.toContain("machine-learning");
    expect(got("functional, regression, smoke")).not.toContain("machine-learning");
  });
  it("still ticks it for a regression model on a CV that also names testing elsewhere", () => {
    expect(got("Linear Regression on rent data in Python. Unrelated: wrote unit tests for the API")).toContain("machine-learning");
  });

  it("does not read A/B or hypothesis testing as Software Testing, but still reads testing", () => {
    expect(got("Ran A/B testing for ranking models; hypothesis testing")).not.toContain("testing");
    expect(got("Ran A/B testing for ranking models")).toContain("a-b-testing");
    expect(got("A/B testing, and unit testing with pytest")).toContain("testing");
  });

  it("adds nothing the skill list lacks", () => {
    expect(matchCvSkills("sklearn, regression, Python, Go", TAX).ids).toEqual(["go", "python"]);
  });
});

describe("bare \"spring\" is the season unless written as the framework (HIR-1025)", () => {
  const SPRING = [{ id: "spring-boot", display: "Spring Boot", aliases: ["spring", "springboot", "spring/springboot", "spring/spring boot"] }];
  const spring = (text) => matchCvSkills(text, SPRING).ids.includes("spring-boot");

  it("ticks Spring Boot for the framework written with a capital", () => {
    expect(spring("Python, Java, FastAPI, Spring, PostgreSQL")).toBe(true);
    expect(spring("the move from a Spring monolith to services")).toBe(true);
    expect(spring("Spring Boot")).toBe(true);
    expect(spring("spring boot microservices")).toBe(true);
    expect(spring("Spring Framework 6")).toBe(true);
    expect(spring("Spring 5 and Hibernate")).toBe(true);
    expect(spring("SpringBoot")).toBe(true);
  });

  it("does not tick it for the season", () => {
    expect(spring("Looking for an internship or entry-level role in AI from spring.")).toBe(false);
    expect(spring("Available from Spring 2027")).toBe(false);
    expect(spring("Available in Spring")).toBe(false);
    expect(spring("Spring semester exchange in Lyon")).toBe(false);
    expect(spring("Spring '27 intake")).toBe(false);
    expect(spring("Spring/Summer 2026 internship")).toBe(false);
    expect(spring("starting next Spring")).toBe(false);
  });

  // HIR-1064: a Spring product name counts after a season word; a year past punctuation does not.
  it("ticks it for Spring Framework, MVC or Cloud after in or from", () => {
    expect(spring("5 years of experience in Spring Framework")).toBe(true);
    expect(spring("Experienced in Spring MVC, Hibernate")).toBe(true);
    expect(spring("Migrated from Spring MVC to Quarkus")).toBe(true);
    expect(spring("Backend development in Spring Cloud")).toBe(true);
    expect(spring("Moved from Spring Cloud to Kubernetes")).toBe(true);
    expect(spring("Built services in Spring Boot")).toBe(true);
  });

  it("still does not tick it for the season after in or from", () => {
    expect(spring("Available in Spring 2027")).toBe(false);
    expect(spring("Available from Spring")).toBe(false);
  });

  it("does not tick it for a year after a curly apostrophe, a comma or a bracket", () => {
    expect(spring("Available Spring ’27")).toBe(false);
    expect(spring("Available from: Spring ’27")).toBe(false);
    expect(spring("Exchange, Spring, 2024")).toBe(false);
    expect(spring("Exchange term Spring (2024)")).toBe(false);
    expect(spring("Java, Spring, Docker")).toBe(true);
  });

  // HIR-1165: a range of years or a number after it is a job's dates or a count, not the season.
  it("ticks it for a Java line with a year range or a number after Spring", () => {
    expect(spring("Backend Developer, Java/Spring (2019–2022)")).toBe(true);
    expect(spring("Java, Spring, 2019 - 2022")).toBe(true);
    expect(spring("Java, Spring, 1000+ users")).toBe(true);
    expect(spring("Java, Spring 2020 – present")).toBe(true);
  });
  it("does not tick it for a season followed by a job title", () => {
    expect(spring("Exchange in Spring\nData Analyst at SAP")).toBe(false);
    expect(spring("Winter/Spring Data Science Fellowship")).toBe(false);
    expect(spring("Graduated last Spring\nSecurity Analyst, Bosch")).toBe(false);
    expect(spring("Experienced in Spring Data JPA and Spring Security")).toBe(true);
    expect(spring("Experience in Spring Security, OAuth2")).toBe(true);
  });

  it("does not tick it for lower-case spring on its own", () => {
    expect(spring("a spring in my step")).toBe(false);
  });
});
