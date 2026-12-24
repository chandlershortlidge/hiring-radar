// @vitest-environment jsdom
// Per-city and per-named-zone salary bands on job rows and opened job cards (HIR-1288).
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { Detail, Row } from "./JobList.jsx";
import { rowSalary, salaryBox } from "./jobFacts.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const BANDS_US = [
  { place: "San Francisco", zone_label: "Zone 1", min: 210000, max: 270000, currency: "USD", period: "year" },
  { place: "New York", zone_label: "Zone 1", min: 210000, max: 270000, currency: "USD", period: "year" },
  { place: "Austin", zone_label: "Zone 2", min: 180000, max: 220000, currency: "USD", period: "year" },
];

const BANDS_EU = [
  { place: "Berlin", zone_label: null, min: 70000, max: 90000, currency: "EUR", period: "year" },
  { place: "Munich", zone_label: null, min: 80000, max: 100000, currency: "EUR", period: "year" },
];

const baseJob = (over = {}) => ({
  id: 10,
  company: "Acme",
  title: "AI Engineer",
  city: "San Francisco",
  places: ["San Francisco", "New York", "Austin"],
  region: "us",
  first_seen: new Date(Date.now() - 3 * 86400e3).toISOString(),
  status: "open",
  read: true,
  sources: [{ source: "greenhouse", url: "https://example.com/10" }],
  skills: [],
  required_skills: [],
  nice_skills: [],
  facts: { summary: "Builds AI tools.", duties: [], work_mode: "hybrid", salary_min: null, salary_max: null },
  salary: null,
  pay_bands: BANDS_US,
  ...over,
});

describe("per-city and per-zone salary helpers", () => {
  it("shows the active city band with its zone label when filtered by one city", () => {
    expect(rowSalary(baseJob(), ["Austin"])).toBe("$180k–220k (Zone 2)");
    expect(salaryBox(baseJob(), ["Austin"])).toEqual({
      label: "Salary",
      value: "$180k–220k",
      sub: "per year · Zone 2",
    });
  });

  it("groups cities sharing a zone when viewing multiple cities", () => {
    expect(rowSalary(baseJob(), ["San Francisco", "New York"])).toBe("$210k–270k (Zone 1)");
    expect(salaryBox(baseJob(), ["San Francisco", "New York"])).toEqual({
      label: "Salary",
      value: "$210k–270k",
      sub: "per year · Zone 1 · San Francisco, New York",
    });
  });

  it("summarises distinct bands compactly on rows and leaves multi-band salaryBox as Not specified", () => {
    expect(rowSalary(baseJob(), [])).toBe("$180k–270k (2 bands)");
    const mixed = baseJob({
      pay_bands: [
        { place: "San Francisco", zone_label: null, min: 210000, max: 270000, currency: "USD", period: "year" },
        { place: "Austin", zone_label: null, min: 90, max: 120, currency: "USD", period: "hour" },
      ],
    });
    expect(rowSalary(mixed, [])).toBe("2 pay bands");
    expect(salaryBox(baseJob(), [])).toEqual({
      label: "Salary",
      value: "Not specified",
      sub: null,
    });
    const withStaleFacts = baseJob({
      facts: {
        summary: "Builds AI tools.",
        duties: [],
        work_mode: "hybrid",
        salary_min: 210000,
        salary_max: 270000,
        salary_currency: "USD",
        salary_period: "year",
      },
    });
    expect(salaryBox(withStaleFacts, [])).toEqual({
      label: "Salary",
      value: "Not specified",
      sub: null,
    });
  });

  it("stays identical when pay_bands is empty or absent", () => {
    const plain = baseJob({ pay_bands: [], salary: { min: 150000, max: 190000, currency: "USD", period: "year" } });
    expect(rowSalary(plain, ["San Francisco"])).toBe("$150k–190k");
    expect(salaryBox(baseJob({ pay_bands: [] }), ["San Francisco"]).value).toBe("Not specified");
  });
});

describe("job row and opened job UI", () => {
  let box;
  let root;
  beforeEach(() => {
    box = document.createElement("div");
    document.body.appendChild(box);
    root = createRoot(box);
  });
  afterEach(() => {
    act(() => root.unmount());
    box.remove();
  });
  const draw = (el) => act(() => root.render(el));

  it("shows the filtered city zone band on a US job row and Detail card without duplicating .pay-bands", () => {
    const j = baseJob();
    draw(<Row job={j} open={false} onOpen={() => {}} profile={null} taxonomy={{}} activeCities={["Austin"]} />);
    expect(box.querySelector(".by-pay").textContent).toBe(" · $180k–220k (Zone 2)");
    expect(box.querySelector(".by-pay").getAttribute("title")).toBe("$180k–220k (Zone 2)");
    expect(box.querySelector(".by-rest").textContent).toMatch(/^ · .+ ago$/);
    expect(box.querySelector(".by").textContent).not.toContain("Zone 1");

    draw(<Detail job={j} d={j} profile={null} taxonomy={{}} cov={null} activeCities={["Austin"]} />);
    const text = box.querySelector(".facts").textContent;
    expect(text).toContain("$180k–220k");
    expect(text).toContain("per year · Zone 2");
    expect(text).not.toContain("Zone 1");
    expect(box.querySelector(".pay-bands")).toBeNull();

    // Multiple US cities sharing one zone group also render in Salary box only.
    draw(<Detail job={j} d={j} profile={null} taxonomy={{}} cov={null} activeCities={["San Francisco", "New York"]} />);
    expect(box.querySelector(".facts").textContent).toContain("$210k–270k");
    expect(box.querySelector(".facts").textContent).toContain("per year · Zone 1 · San Francisco, New York");
    expect(box.querySelector(".pay-bands")).toBeNull();
  });

  it("renders multi-band and long single-zone pay in a separate truncating .by-pay span so company and age stay intact", () => {
    const j = baseJob({ company: "AI" });
    draw(<Row job={j} open={false} onOpen={() => {}} profile={null} taxonomy={{}} activeCities={[]} />);
    expect(box.querySelector(".by-co").textContent).toBe("AI");
    expect(box.querySelector(".by-pay").textContent).toBe(" · $180k–270k (2 bands)");
    expect(box.querySelector(".by-pay").getAttribute("title")).toBe(
      "Zone 1 (San Francisco, New York): $210k–270k · Zone 2 (Austin): $180k–220k",
    );
    expect(box.querySelector(".by-rest").textContent).toMatch(/^ · .+ ago$/);
    expect(box.querySelector(".by-text").classList.contains("has-multi-band")).toBe(false);

    // Single-group long zone_label also gets .by-pay with title tooltip and keeps age in .by-rest.
    const longZone = baseJob({
      pay_bands: [
        { place: "San Francisco", zone_label: "Zone 1 Bay Area High Cost Tier", min: 210000, max: 270000, currency: "USD", period: "year" },
      ],
      status: "closed",
    });
    draw(<Row job={longZone} open={false} onOpen={() => {}} profile={null} taxonomy={{}} activeCities={["San Francisco"]} />);
    expect(box.querySelector(".by-pay").textContent).toBe(" · $210k–270k (Zone 1 Bay Area High Cost Tier)");
    expect(box.querySelector(".by-pay").getAttribute("title")).toBe("$210k–270k (Zone 1 Bay Area High Cost Tier)");
    expect(box.querySelector(".by-rest").textContent).toMatch(/^ · .+ ago · Closed$/);
  });

  it("renders compact zone lines in .pay-bands on a multi-city US Detail card", () => {
    const j = baseJob();
    draw(<Detail job={j} d={j} profile={null} taxonomy={{}} cov={null} activeCities={[]} />);
    expect(box.querySelector(".facts").textContent).toContain("Not specified");
    const bands = [...box.querySelectorAll(".pay-bands > span")].map((el) => el.textContent);
    expect(bands).toEqual([
      "Zone 1 (San Francisco, New York): $210k–270k",
      "Zone 2 (Austin): $180k–220k",
    ]);
  });

  it("renders compact location bands on an EU multi-city Detail card and keeps single-city EU identical", () => {
    const eu = baseJob({
      city: "Berlin",
      places: ["Berlin", "Munich"],
      region: "eu",
      pay_bands: BANDS_EU,
    });
    draw(<Detail job={eu} d={eu} profile={null} taxonomy={{}} cov={null} activeCities={[]} />);
    expect(box.querySelector(".pay-bands").textContent).toContain("Berlin: €70k–90k");
    expect(box.querySelector(".pay-bands").textContent).toContain("Munich: €80k–100k");

    const single = baseJob({ city: "Berlin", places: ["Berlin"], region: "eu", pay_bands: [] });
    draw(<Detail job={single} d={single} profile={null} taxonomy={{}} cov={null} activeCities={["Berlin"]} />);
    expect(box.querySelector(".pay-bands")).toBeNull();
  });

  it("picks the active city's region on cross-region multi-city jobs", () => {
    const crossBands = [
      { place: "Berlin", zone_label: null, min: 70000, max: 90000, currency: "EUR", period: "year" },
      { place: "San Francisco", zone_label: null, min: 180000, max: 220000, currency: "USD", period: "year" },
    ];
    // Primary city Berlin, filtered to San Francisco -> US view.
    const berlinFirst = baseJob({
      city: "Berlin",
      places: ["Berlin", "San Francisco"],
      region: "europe",
      pay_bands: crossBands,
      salary: { min: 180000, max: 220000, currency: "USD", period: "year" },
    });
    draw(<Row job={berlinFirst} open={false} onOpen={() => {}} profile={null} taxonomy={{}} activeCities={["San Francisco"]} />);
    expect(box.querySelector(".by").textContent).toContain("$180k–220k");
    draw(<Detail job={berlinFirst} d={berlinFirst} profile={null} taxonomy={{}} cov={null} activeCities={["San Francisco"]} />);
    expect(box.querySelector(".facts").textContent).toContain("Salary");
    expect(box.querySelector(".facts").textContent).toContain("$180k–220k");
    expect(box.querySelector(".pay-bands")).toBeNull();

    // Primary city San Francisco, filtered to Berlin -> EU view.
    const sfFirst = baseJob({
      city: "San Francisco",
      places: ["San Francisco", "Berlin"],
      region: "us",
      pay_bands: crossBands,
      salary: { min: 70000, max: 90000, currency: "EUR", period: "year" },
    });
    draw(<Row job={sfFirst} open={false} onOpen={() => {}} profile={null} taxonomy={{}} activeCities={["Berlin"]} />);
    expect(box.querySelector(".by").textContent).not.toContain("€");
    draw(<Detail job={sfFirst} d={sfFirst} profile={null} taxonomy={{}} cov={null} activeCities={["Berlin"]} />);
    expect(box.querySelector(".facts").textContent).toContain("Language");
    expect(box.querySelector(".facts").textContent).not.toContain("€");
    expect(box.querySelector(".pay-bands").textContent).toContain("Berlin: €70k–90k");
  });
});
