import { describe, expect, it } from "vitest";
import { LANGUAGES, cvSummary, fillFromCv, findDegree, findLanguages, findProduction, findRole, readCvProfile } from "./cvProfile.js";
import { EMPTY } from "./profile.js";

// Sample CVs (HIR-670). Invented people; none is a real CV. Each says what it exercises.
const CVS = {
  // English, a Languages section with levels in brackets, a Master's and a Bachelor's.
  englishTwoDegrees: `Jane Doe — Machine Learning Engineer
Experience
ML Engineer, Acme GmbH, Berlin, 2018 – present
Education
M.Sc. Computer Science, TU Munich, 2016 – 2018
B.Sc. Mathematics, LMU Munich, 2013 – 2016
Languages
English (native), German (C1), Spanish (B1)
Interests
Climbing`,

  // German, a Sprachkenntnisse section with levels after a dash, Master's above Bachelor's.
  // French at "Grundkenntnisse" (basics) is a beginner's level and is left out (HIR-790).
  germanSection: `Lebenslauf — Max Mustermann
Berufserfahrung
Data Scientist, Muster AG, Hamburg, 2017 – heute
Ausbildung
Master of Science (M.Sc.) Wirtschaftsinformatik, Universität Hamburg, 2015 – 2017
Bachelor of Science Informatik, Universität Kiel, 2012 – 2015
Sprachkenntnisse
Deutsch – Muttersprache
Englisch – verhandlungssicher
Französisch – Grundkenntnisse`,

  // No languages section; languages only inline with a level. Other language words are prose.
  inlineNoSection: `Alex Smith
Summary: Native English speaker, fluent in German. Former journalist turned AI engineer.
Experience: Editor at a Spanish media company; analyst who worked for a German bank.
Education: Bachelor of Arts in Journalism, University of Texas, 2010`,

  // A LinkedIn export as pdf.js hands it over: one line, no line breaks, levels in words.
  linkedinOneLine: "Contact www.linkedin.com/in/someone Top Skills Python LangGraph Languages English (Native or Bilingual) German (Limited Working) Certifications AWS Cloud Practitioner Summary AI engineer. Experience Ironhack AI Engineer 2025 Education Ironhack Bootcamp, AI Engineering · (2025 - 2025) University of Oregon Bachelor's degree, Journalism · (2005 - 2009)",

  // A PhD still in progress does not count; the finished Master's does. Levels after a colon.
  phdInProgress: `Sam Lee
Education
PhD candidate in Physics, Humboldt-Universität zu Berlin, 2022 – present
M.Sc. Physics, Freie Universität Berlin, 2020
Languages: English: C2, German: B2`,

  // A finished PhD with a Master's; the section heading and the levels in capitals.
  phdCapitals: `DR. ANNA ROSSI
EDUCATION
Ph.D. in Machine Learning, ETH Zürich, 2019
MSc Statistics, Politecnico di Milano, 2014
LANGUAGES
ENGLISH · FLUENT
ITALIAN · NATIVE`,

  // German on one line, brackets with German level words, a bare "Bachelor" with the field
  // straight after it.
  germanOneLine: "Profil KI-Entwickler aus Berlin. Sprachen: Deutsch (Muttersprache), Englisch (C1), Türkisch (fließend) Studium Bachelor Medieninformatik (B.Sc.), HTW Berlin, 2014 – 2018 Kenntnisse Python, PyTorch",

  // A bootcamp and nothing above it: the degree stays "None / bootcamp", with no field.
  bootcampOnly: `Chris Doe
Education
Data Science Bootcamp, Ironhack Berlin, 2025
Languages: English, Portuguese`,

  // A degree with no readable field: the field stays empty rather than guessed.
  degreeNoField: `Pat Kim
Education
MBA, INSEAD, 2015
Bachelor of Science, University of Lisbon, 2012
Languages
Korean - native
English - professional working proficiency`,

  // Nothing to fill: language words only as prose and as programming languages, a Scrum
  // Master, "polish" as a verb, a nationality.
  nothingToFill: `Robin Roe — Software Engineer
Nationality: Irish
Programming Languages: Python, Go, JavaScript
Experience: Scrum Master for a German startup; helped polish the UI for French and Spanish customers.
Skills: Docker, Kubernetes, SQL`,
};

describe("readCvProfile on sample CVs", () => {
  const cases = [
    ["englishTwoDegrees", ["English", "German", "Spanish"], "master", "Computer Science"],
    ["germanSection", ["German", "English"], "master", "Wirtschaftsinformatik"],
    ["inlineNoSection", ["English", "German"], "bachelor", "Journalism"],
    ["linkedinOneLine", ["English", "German"], "bachelor", "Journalism"],
    ["phdInProgress", ["English", "German"], "master", "Physics"],
    ["phdCapitals", ["English", "Italian"], "phd", "Machine Learning"],
    ["germanOneLine", ["German", "English", "Turkish"], "bachelor", "Medieninformatik"],
    ["bootcampOnly", ["English", "Portuguese"], "bootcamp", ""],
    ["degreeNoField", ["Korean", "English"], "master", ""],
    ["nothingToFill", [], "", ""],
  ];
  it.each(cases)("%s", (name, languages, level, field) => {
    const { role, production, ...rest } = readCvProfile(CVS[name]);
    expect(rest).toEqual({ languages, degree: { level, field } });
    expect(typeof role).toBe("string");
    expect(typeof production).toBe("boolean");
  });
});

describe("findLanguages", () => {
  it("names each language once, by its English name, whatever spelling the CV uses", () => {
    expect(findLanguages("Languages: Chinese (Mandarin), Deutsch, Español")).toEqual(["Chinese", "German", "Spanish"]);
  });

  it("ignores a language word that is prose, a nationality or a verb", () => {
    expect(findLanguages("Worked for a German bank. Nationality: Irish. Will polish your UI.")).toEqual([]);
  });

  it("ignores a bracket that is not a level", () => {
    expect(findLanguages("Led the German (Berlin) team and the French (2019) launch.")).toEqual([]);
  });

  it("does not read a programming-languages heading as a languages section", () => {
    expect(findLanguages("Programming languages: Python, Go\nWorked with English clients")).toEqual([]);
    expect(findLanguages("PROGRAMMING LANGUAGES Python Go English clients")).toEqual([]);
  });

  it("ends a section at the next heading, so later prose is not read as a language", () => {
    expect(findLanguages("Languages English (native) Experience Analyst at a Spanish bank")).toEqual(["English"]);
  });

  it("finds languages with the level written before them", () => {
    expect(findLanguages("Native German speaker, fluent in English. Muttersprache: Polnisch")).toEqual(["German", "English", "Polish"]);
  });

  it("knows at least 30 languages, each also in its German spelling", () => {
    expect(Object.keys(LANGUAGES).length).toBeGreaterThanOrEqual(30);
    const german = { Englisch: "English", Deutsch: "German", Französisch: "French", Spanisch: "Spanish", Italienisch: "Italian",
      Niederländisch: "Dutch", Russisch: "Russian", Türkisch: "Turkish", Arabisch: "Arabic", Chinesisch: "Chinese", Japanisch: "Japanese" };
    for (const [de, en] of Object.entries(german)) expect(findLanguages(`Sprachen: ${de}`)).toEqual([en]);
  });

  // HIR-790: the persona walk-throughs of 13 Dec. Arjun's CV says "No German" and the
  // reader listed German; Kofi's says "German (A2)" and A2 counted as speaking it. Either
  // put German on the profile, which turned "No German required" back off.
  it("does not add a language the CV says is not spoken (Arjun)", () => {
    expect(findLanguages("Languages: English (fluent), Hindi (native), No German")).toEqual(["English", "Hindi"]);
    expect(findLanguages("Languages\nEnglish – fluent\nGerman: none")).toEqual(["English"]);
    expect(findLanguages("Sprachen: Englisch (fließend), kein Deutsch")).toEqual(["English"]);
    expect(findLanguages("Languages: English (C2). No knowledge of German.")).toEqual(["English"]);
  });

  it("does not add a language at a beginner's level: A1, A2, basic (Kofi)", () => {
    expect(findLanguages("Languages\nEnglish (C1)\nGerman (A2)")).toEqual(["English"]);
    expect(findLanguages("Languages: English (native), German A1")).toEqual(["English"]);
    expect(findLanguages("Native English speaker, basic German")).toEqual(["English"]);
    expect(findLanguages("Sprachkenntnisse Englisch – verhandlungssicher Deutsch – Grundkenntnisse")).toEqual(["English"]);
    expect(findLanguages("Languages: English (native), German (learning, A2)")).toEqual(["English"]);
  });

  it("still adds a language at B1 or above, and reads a beginner word as the next language's", () => {
    expect(findLanguages("Languages: English (native), German (B1)")).toEqual(["English", "German"]);
    expect(findLanguages("Languages English Hindi Basic German")).toEqual(["English", "Hindi"]);
    expect(findLanguages("Languages: Spanish (basic), German (C1)")).toEqual(["German"]);
  });

  it("returns nothing for an empty or non-string CV", () => {
    expect(findLanguages("")).toEqual([]);
    expect(findLanguages(undefined)).toEqual([]);
  });
});

describe("findDegree", () => {
  // HIR-661: the persona CVs. Arjun's M.Tech and Lena's Staatsexamen were read as no
  // degree; Mia's unfinished Bachelor's was read as finished.
  it("reads M.Tech, B.Tech and the Staatsexamen", () => {
    expect(findDegree("M.Tech in Computer Science — IIT Bombay, 2017")).toEqual({ level: "master", field: "Computer Science" });
    expect(findDegree("B.Tech Computer Science, NIT Trichy, 2015").level).toBe("bachelor");
    expect(findDegree("Erstes Staatsexamen, Lehramt Chemie und Biologie — FU Berlin, 2018").level).toBe("master");
    expect(findDegree("Zweites Staatsexamen (Jura), 2016").level).toBe("master");
    expect(findDegree("Staatsexamen Pharmazie 2015").level).toBe("master");
  });

  it("treats a degree as unfinished when the CV is finishing it, or its date is flush right", () => {
    expect(findDegree("Finishing my Bachelor's in Computer Science").level).toBe("");
    expect(findDegree("BSc Computer Science — Universität Hamburg" + " ".repeat(40) + "10/2023 – expected 03/2027").level).toBe("");
    expect(findDegree("BSc Computer Science — Universität Hamburg" + " ".repeat(40) + "2019 – 2022").level).toBe("bachelor");
  });

  it("takes the highest degree, wherever it is written", () => {
    expect(findDegree("B.Sc. Physics, 2010. M.Sc. Data Science, 2012").level).toBe("master");
    expect(findDegree("Master's degree in Physics, 2012. Bachelor's degree in Physics, 2010")).toEqual({ level: "master", field: "Physics" });
  });

  it("reads the field after the kind of degree", () => {
    expect(findDegree("Master of Science in Computer Science and Mathematics, Uni Wien")).toEqual({ level: "master", field: "Computer Science and Mathematics" });
    expect(findDegree("Bachelor of Journalism, 2009")).toEqual({ level: "bachelor", field: "Journalism" });
    expect(findDegree("B.A. Journalism, Madrid")).toEqual({ level: "bachelor", field: "Journalism" });
  });

  it("does not count a degree still in progress", () => {
    expect(findDegree("M.Sc. Data Science, TU Berlin, 2024 – present").level).toBe("");
    expect(findDegree("Currently pursuing a Master's in AI").level).toBe("");
    expect(findDegree("Master's student in Physics").level).toBe("");
  });

  // HIR-1064: "after completing" is a degree already done; "currently finishing" is not.
  it("reads a degree after or since completing it as finished", () => {
    expect(findDegree("After completing my Bachelor's in Computer Science I joined SAP").level).toBe("bachelor");
    expect(findDegree("After finishing my Master's in Physics, I worked at Bosch")).toEqual({ level: "master", field: "Physics" });
    expect(findDegree("BSc Physics, 2018. Since completing my MSc in Data Science, I have built models")).toEqual({ level: "master", field: "Data Science" });
    expect(findDegree("Upon completing my Master's in Physics I moved to Berlin").level).toBe("master");
  });

  it("still reads a degree being finished as unfinished", () => {
    expect(findDegree("Currently finishing my Master's in Physics").level).toBe("");
    expect(findDegree("Completing my Master's in 2027").level).toBe("");
    expect(findDegree("Working on completing my Master's in Physics").level).toBe("");
  });

  it("does not read a job's 'present' as the degree before it being unfinished", () => {
    expect(findDegree("M.Sc. Physics, 2018 Experience Data Scientist, 2019 – present").level).toBe("master");
  });

  it("does not read a Scrum Master, MS Office or a mastered skill as a degree", () => {
    expect(findDegree("Scrum Master of the platform team. MS Office. Mastered SQL.").level).toBe("");
  });

  it("leaves the field empty when it cannot read one", () => {
    expect(findDegree("Diplom-Informatiker (FH), 2005")).toEqual({ level: "master", field: "" });
    expect(findDegree("PhD, 2020")).toEqual({ level: "phd", field: "" });
    // After a comma, the school, not the field.
    expect(findDegree("Master's degree, Stanford University, 2015")).toEqual({ level: "master", field: "" });
  });
});

describe("cvSummary", () => {
  it("counts what was found, as the drawer prints it", () => {
    expect(cvSummary({ skills: 14, languages: 3, degree: "bachelor" })).toBe("CV read · 14 skills, 3 languages, a Bachelor's.");
    expect(cvSummary({ skills: 1, languages: 1, degree: "phd" })).toBe("CV read · 1 skill, 1 language, a PhD.");
    expect(cvSummary({ skills: 5, languages: 0, degree: "bootcamp" })).toBe("CV read · 5 skills, a bootcamp.");
  });

  it("says nothing about languages or a degree the CV did not give", () => {
    const line = cvSummary({ skills: 4, languages: 0, degree: "" });
    expect(line).toBe("CV read · 4 skills.");
    expect(cvSummary({})).toBe("CV read · nothing in it we could match.");
  });
});

describe("fillFromCv", () => {
  const base = { ...EMPTY, skills: ["python"], languages: ["English"], degree: "master", degree_field: "Physics" };

  it("adds skills and languages the profile lacks, keeping its own first", () => {
    const { profile, marks, added } = fillFromCv(base, { skills: ["python", "aws"], languages: ["english", "German"] });
    expect(profile.skills).toEqual(["python", "aws"]);
    expect(profile.languages).toEqual(["English", "German"]);
    expect(added).toEqual({ skills: 1, languages: 1 });
    expect(marks.languages).toBe(true);
  });

  it("puts a CV's degree and field in place of the profile's", () => {
    const { profile, marks } = fillFromCv(base, { degree: { level: "bachelor", field: "" } });
    expect([profile.degree, profile.degree_field]).toEqual(["bachelor", ""]);
    expect(marks.degree).toBe(true);
  });

  it("fills nothing for languages or degree when the CV gave none", () => {
    for (const degree of [{ level: "", field: "" }, { level: "bootcamp", field: "" }]) {
      const { profile, marks } = fillFromCv(base, { skills: [], languages: [], degree });
      expect(profile).toEqual(base);
      expect(marks).toEqual({ languages: false, degree: false, role: false, production: false });
    }
  });
});

// 8 Dec: Chandler's CV says "AI ENGINEER" on its second line and the drawer still asked.
describe("findRole: the one role a CV's header names", () => {
  const chandler = "CHANDLER SHORTLIDGE\nAI ENGINEER | Berlin, Germany · chandler@example.com\n\nAI Engineer building production LLM pipelines.\n\nSKILLS\nPython, SQL\n\nPROFESSIONAL EXPERIENCE\nAI Engineer Intern · Social Health Hub\n\nEARLIER EXPERIENCE\nUX Writer · buycycle\n";
  it("reads AI engineer from Chandler's header", () => expect(findRole(chandler)).toBe("AI engineer"));
  it("works on pdf.js text joined into one line", () => expect(findRole(chandler.replace(/\n/g, " "))).toBe("AI engineer"));
  it("reads the other roles", () => {
    expect(findRole("Jane Doe\nMachine Learning Engineer\nEXPERIENCE\n")).toBe("ML engineer");
    expect(findRole("Jane Doe — Data Scientist\nSkills\n")).toBe("Data scientist");
    expect(findRole("Jane Doe\nResearch Scientist, NLP\nEducation\n")).toBe("LLM / applied scientist");
  });
  // HIR-1024: Kofi's "Junior Data Scientist / ML Engineer" left the role empty.
  it("takes the first of two roles joined as one title", () => {
    expect(findRole("Jane Doe\nJunior Data Scientist / ML Engineer\nExperience\n")).toBe("Data scientist");
    expect(findRole("Jane Doe\nData Scientist & ML Engineer\nExperience\n")).toBe("Data scientist");
    expect(findRole("Jane Doe\nML Engineer and AI Engineer\nExperience\n")).toBe("ML engineer");
    expect(findRole("JANE DOE AI ENGINEER/DATA SCIENTIST Berlin SKILLS Python")).toBe("AI engineer");
  });
  it("leaves a header naming two roles for the visitor", () => {
    // Apart, after a comma, or three of them: not one title (HIR-1024).
    expect(findRole("Jane Doe\nData Scientist\nBerlin · aspiring ML Engineer\nExperience\n")).toBe("");
    expect(findRole("Jane Doe\nData Scientist, ML Engineer\nExperience\n")).toBe("");
    expect(findRole("Jane Doe\nData Scientist / ML Engineer / AI Engineer\nExperience\n")).toBe("");
  });
  it("never reads a past job title below the header", () => {
    expect(findRole("Jane Doe\nBerlin\n\nEXPERIENCE\nData Scientist · Acme\n")).toBe("");
  });
  it("finds nothing in a CV with no role", () => expect(findRole("Jane Doe\nUX Writer\nSkills\n")).toBe(""));
});

describe("fillFromCv and the role", () => {
  it("fills an empty role", () => {
    const { profile, marks } = fillFromCv({ ...EMPTY, role: "" }, { role: "AI engineer" });
    expect(profile.role).toBe("AI engineer");
    expect(marks.role).toBe(true);
  });
  it("never replaces a role the visitor picked", () => {
    const { profile, marks } = fillFromCv({ ...EMPTY, role: "Data scientist" }, { role: "AI engineer" });
    expect(profile.role).toBe("Data scientist");
    expect(marks.role).toBe(false);
  });
});

// HIR-1115: "Shipped to production?" is answered Yes only when the CV's owner did it. Every
// line in NOT_SAID is one an earlier reader (HIR-1024, three review rounds) answered Yes to.
describe("findProduction", () => {
  const NOT_SAID = [
    // the two lines the ticket names
    "Wrote production-ready code with tests and CI",
    "Supported senior engineers who deployed models to production",
    // an aim, a wish, a course, a job title, a film (first review)
    "Eager to learn how to deploy models to production.",
    "Looking for a junior role where I can ship models to production for the first time.",
    "Objective: build production ML systems as part of a team.",
    "Courses: Deploying ML Models to Production (Udemy, 2025).",
    "Courses\nDeploying ML models to production (Udemy, 2025)",
    "Interested in production ML pipelines and MLOps.",
    "Promoted to Production Manager in 2019.",
    "Brought the documentary to production in 2021.",
    // infinitives and contractions (second review)
    "Entry-level data scientist aiming to deploy models to production.",
    "Excited to deploy models to production in my next role.",
    "Would love to ship models to production.",
    "Ready to ship models to production.",
    "Motivated to deploy ML models to production.",
    "Plan to deploy the model to production next year.",
    "Planning to deploy models to production.",
    "Yet to deploy a model to production.",
    "Haven't shipped anything to production yet.",
    "Hasn't yet deployed a model to production.",
    "Didn't get to deploy the model to production.",
    "Studied how companies deploy models to production.",
    // a standard, not a thing that ran; someone else's work (third review)
    "Developed a production-grade data pipeline as a side project.",
    "Built a production-ready API (not deployed).",
    "Assisted the team that deployed the model to production.",
    "Observed how the team deployed models to production.",
    "Worked alongside engineers who run models in production.",
    "Hobbies: music production software and DJing",
    "Maintained production systems (SCADA) at a steel plant",
    // the ticket's other "never" words, and lines a wrapped pdf produces
    "Helped deploy models to production.",
    "Deployed models to production under a senior engineer.",
    "worked with engineers who\ndeployed models to production",
    "Built dashboards for the team that runs models in production.",
    "Ran quality checks in production at a car plant.",
    "Shipped nothing to production.",
    "Built a model; it is not yet running in production.",
    "Running in production: none yet.",
    "Shipped to production by the platform team.",
    "Pushed for observability in production.",
    "Put emphasis on reliability in production.",
    "Ran into memory leaks in production.",
    "Deployed my capstone project to production on Heroku.",
    "Launched my career in production design.",
    // fourth review (HIR-1115 PR): learning, interests, a heading above the bullet, an "-ing" subject
    "Currently learning: deploying ML models to production with Docker and FastAPI.",
    "Interests: deploying machine learning models to production, MLOps.",
    "Currently learning\n- Deploying models to production with MLflow",
    "Currently learning\nDeploying models to production with MLflow",
    "Deploying models to production is the next skill I am learning.",
    "Deploying models to production is what I want to do next.",
    "Deployed to production? Not yet.",
    "", null, undefined,
  ];
  for (const line of NOT_SAID) {
    it(`not said: ${JSON.stringify(line)}`, () => expect(findProduction(line)).toBe(false));
  }

  const SAID = [
    "Deployed the churn model to production.",
    "- Deploying and monitoring models in production at Acme",
    "I have released three services into production.",
    "Successfully shipped a recommender to production",
    "Trained a churn model; deployed it to production on AWS.",
    "• Rolled out the ranking model into production",
    "Deployed machine learning models to production",
    "Ran A/B tests in production for six months.",
    "Built a fraud model; it runs in production for 20 analysts.",
    "EXPERIENCE ML Engineer, Acme 2021 – present • Deployed the ranking model to production",
    "Currently learning\n- Kubernetes\n\nEXPERIENCE\nML Engineer, Acme\n- Deployed the ranking model to production",
  ];
  for (const line of SAID) {
    it(`said: ${JSON.stringify(line)}`, () => expect(findProduction(line)).toBe(true));
  }
});

describe("fillFromCv and production", () => {
  it("answers Yes only while the question is unanswered", () => {
    const filled = fillFromCv({ ...EMPTY, production: false }, { production: true }, { productionPicked: false });
    expect(filled.profile.production).toBe(true);
    expect(filled.marks.production).toBe(true);
  });
  it("never changes an answer already given, and assumes one was given unless told otherwise", () => {
    expect(fillFromCv({ ...EMPTY, production: false }, { production: true }, { productionPicked: true }).profile.production).toBe(false);
    expect(fillFromCv({ ...EMPTY, production: false }, { production: true }).profile.production).toBe(false);
  });
  it("never answers No", () => {
    const filled = fillFromCv({ ...EMPTY, production: true }, { production: false }, { productionPicked: false });
    expect(filled.profile.production).toBe(true);
    expect(filled.marks.production).toBe(false);
  });
});
