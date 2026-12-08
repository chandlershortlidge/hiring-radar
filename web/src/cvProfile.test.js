import { describe, expect, it } from "vitest";
import { LANGUAGES, cvSummary, fillFromCv, findDegree, findLanguages, readCvProfile } from "./cvProfile.js";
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
    ["germanSection", ["German", "English", "French"], "master", "Wirtschaftsinformatik"],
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
    expect(readCvProfile(CVS[name])).toEqual({ languages, degree: { level, field } });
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

  it("returns nothing for an empty or non-string CV", () => {
    expect(findLanguages("")).toEqual([]);
    expect(findLanguages(undefined)).toEqual([]);
  });
});

describe("findDegree", () => {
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
      expect(marks).toEqual({ languages: false, degree: false });
    }
  });
});
