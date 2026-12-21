// HIR-1263: footer "Report a bug" link with privacy-safe page path pre-fill.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { BUG_REPORT_BASE, bugReportUrl, cleanBugPath } from "./bugReport.js";

describe("cleanBugPath", () => {
  it("keeps plain paths and strips query strings and hashes", () => {
    expect(cleanBugPath("/berlin")).toBe("/berlin");
    expect(cleanBugPath("/berlin?q=secret&skills=pytorch#top")).toBe("/berlin");
    expect(cleanBugPath("/jobs/42?ref=cv")).toBe("/jobs/42");
  });

  it("normalizes empty, missing, or relative paths", () => {
    expect(cleanBugPath("")).toBe("/");
    expect(cleanBugPath(null)).toBe("/");
    expect(cleanBugPath(undefined)).toBe("/");
    expect(cleanBugPath("?only=query")).toBe("/");
    expect(cleanBugPath("berlin")).toBe("/berlin");
  });
});

describe("bugReportUrl", () => {
  it("builds a GitHub new-issue URL with bug label, title prefix, and clean page path", () => {
    const url = new URL(bugReportUrl("/berlin/market?q=my-search&profile=1#chart"));
    expect(`${url.origin}${url.pathname}`).toBe(BUG_REPORT_BASE);
    expect(url.searchParams.get("labels")).toBe("bug");
    expect(url.searchParams.get("title")).toBe("Bug: ");
    const body = url.searchParams.get("body") || "";
    expect(body).toContain("Page: /berlin/market");
    expect(body).toContain("What happened:");
    expect(body).toContain("What you expected:");
    expect(body).not.toContain("my-search");
    expect(body).not.toContain("profile");
    expect(body).not.toContain("#chart");
  });
});

describe("footer Report a bug link in index.html", () => {
  const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");

  it("is present inside the footer legal-links with safe external link attributes", () => {
    expect(html).toContain('data-report-bug>Report a bug</a>');
    expect(html).toContain('href="https://github.com/chandlershortlidge/hiring-radar/issues/new?labels=bug&title=Bug%3A%20"');
    expect(html).toContain('target="_blank" rel="noopener noreferrer" data-report-bug');
  });
});
