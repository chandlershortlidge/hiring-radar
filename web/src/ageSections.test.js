// HIR-741 (docs/city-page-ux-spec.md §8a): the job list in three age sections — This week,
// This month, Older — by when the job was first posted, each in the sort's own order.
//
// Covers: the boundaries (7 and 30 days, both inclusive; an unreadable date is Older), the
// split keeping the order it was given, empty sections left out, and when Older starts open.
// Does NOT cover: drawing the sections or the fold's click (jobListSections.test.jsx).
import { describe, expect, it } from "vitest";
import { MONTH_DAYS, THIN_LIST, WEEK_DAYS, ageSection, jobCount, olderStartsOpen, splitByAge } from "./ageSections.js";
import { orderByMatch } from "./profile.js";
import { EMPTY } from "./profile.js";

const NOW = Date.parse("2026-12-10T12:00:00Z");
const DAY = 24 * 60 * 60 * 1000;
const ago = (days, id = 1, extra = {}) => ({ id, first_seen: new Date(NOW - days * DAY).toISOString(), ...extra });

describe("which section a job is in", () => {
  it("is decided by days since it was first posted, 7 and 30 inclusive", () => {
    expect(WEEK_DAYS).toBe(7);
    expect(MONTH_DAYS).toBe(30);
    expect(ageSection(ago(0), NOW)).toBe("week");
    expect(ageSection(ago(7), NOW)).toBe("week");
    expect(ageSection(ago(7.01), NOW)).toBe("month");
    expect(ageSection(ago(8), NOW)).toBe("month");
    expect(ageSection(ago(30), NOW)).toBe("month");
    expect(ageSection(ago(30.01), NOW)).toBe("older");
    expect(ageSection(ago(56), NOW)).toBe("older");
  });

  it("puts a job with no readable date in Older: nothing shows it is recent", () => {
    expect(ageSection({ id: 1 }, NOW)).toBe("older");
    expect(ageSection({ id: 1, first_seen: "not a date" }, NOW)).toBe("older");
  });
});

describe("splitting a sorted list", () => {
  it("keeps the order it was given inside each section", () => {
    const list = [ago(40, 1), ago(3, 2), ago(20, 3), ago(1, 4), ago(9, 5), ago(50, 6)];
    expect(splitByAge(list, NOW).map((s) => [s.label, s.jobs.map((j) => j.id)])).toEqual([
      ["This week", [2, 4]],
      ["This month", [3, 5]],
      ["Older", [1, 6]],
    ]);
  });

  it("leaves out a section with no jobs", () => {
    expect(splitByAge([ago(40, 1), ago(2, 2)], NOW).map((s) => s.key)).toEqual(["week", "older"]);
    expect(splitByAge([], NOW)).toEqual([]);
  });

  it("does not change the list it was given", () => {
    const list = [ago(40, 1), ago(3, 2)];
    splitByAge(list, NOW);
    expect(list.map((j) => j.id)).toEqual([1, 2]);
  });
});

describe("whether Older starts open", () => {
  const sections = (week, month, older) => splitByAge([
    ...Array.from({ length: week }, (_, i) => ago(1, 100 + i)),
    ...Array.from({ length: month }, (_, i) => ago(10, 200 + i)),
    ...Array.from({ length: older }, (_, i) => ago(40, 300 + i)),
  ], NOW);

  it("folded when This week and This month hold 5 or more jobs together", () => {
    expect(THIN_LIST).toBe(5);
    expect(olderStartsOpen(sections(3, 2, 5))).toBe(false);
    expect(olderStartsOpen(sections(5, 0, 9))).toBe(false);
  });

  it("open when the two together hold fewer than 5, so a thin list never looks empty", () => {
    expect(olderStartsOpen(sections(3, 1, 5))).toBe(true);
    expect(olderStartsOpen(sections(0, 0, 8))).toBe(true);
  });
});

it("counts say \"1 job\" and \"3 jobs\"", () => {
  expect(jobCount(1)).toBe("1 job");
  expect(jobCount(3)).toBe("3 jobs");
});

// Inside a section the order is Best match's: the pill's number, highest first, ties newest,
// no pill last. HIR-741 drops the short-list discount, so 2 of 2 (100%) is not pushed below
// a fuller 75%.
describe("Best match inside a section", () => {
  const me = { ...EMPTY, skills: ["python", "rag", "sql"], seniority: ["junior"] };
  const job = (id, days, required, extra = {}) => ago(days, id, { required_skills: required, read: true, ...extra });

  it("orders by the pill's number, so a fully covered short posting sits at the top", () => {
    const short = job(1, 3, ["python", "rag"]);                       // 2 of 2 = 100%
    const fuller = job(2, 2, ["python", "rag", "sql", "docker"]);     // 3 of 4 = 75%
    expect(orderByMatch(me, [fuller, short]).map((j) => j.id)).toEqual([1, 2]);
  });

  it("breaks a tie on the printed number in favour of the newer job", () => {
    const older = job(1, 6, ["python", "rag", "sql", "docker"]);      // 75%
    const newer = job(2, 1, ["python", "rag", "sql", "go"]);          // 75%
    expect(orderByMatch(me, [older, newer]).map((j) => j.id)).toEqual([2, 1]);
  });

  it("puts a job with no pill last in its section, newest first", () => {
    const none = job(1, 2, ["go", "java"]);
    const noneNewer = job(2, 1, ["rust"]);
    const some = job(3, 5, ["python", "go", "java", "rust"]);        // 25%: Low match, still a pill
    const list = orderByMatch(me, [none, noneNewer, some]);
    expect(splitByAge(list, NOW)[0].jobs.map((j) => j.id)).toEqual([3, 2, 1]);
  });

  it("never lets a number go up as you read down a section", () => {
    const jobs = [
      job(1, 1, ["python", "rag"]), job(2, 2, ["python", "rag", "sql", "docker"]), job(3, 3, ["python", "go"]),
      job(4, 4, ["python", "rag", "sql"]), job(5, 5, ["go", "python", "rag", "java", "c"]),
    ];
    const pct = (j) => Math.round((j.required_skills.filter((s) => me.skills.includes(s)).length / j.required_skills.length) * 100);
    const week = splitByAge(orderByMatch(me, jobs), NOW)[0].jobs.map(pct);
    expect([...week].sort((a, b) => b - a)).toEqual(week);
  });
});
