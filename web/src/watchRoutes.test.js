// HIR-730: the robot visitor refused the site's own speed report to Sentry as a write to
// /api, failed, and a deploy was rolled back. Its rules must tell our /api from Sentry's.
import { describe, expect, it } from "vitest";
import { isReport, ourApi } from "../e2e/watch-routes.js";

const SITE = "https://radar.example.com";
const mine = ourApi(SITE);
const SENTRY = "https://o4512.ingest.de.sentry.io/api/4512492844548176/envelope/?sentry_version=7";

describe("the robot visitor's request rules", () => {
  it("a Sentry upload is a report, not a call to our /api", () => {
    expect(mine(new URL(SENTRY))).toBe(false);
    expect(isReport(new URL(SENTRY))).toBe(true);
    expect(isReport(new URL("https://sentry.io/api/1/envelope/"))).toBe(true);
  });

  it("our own /api is ours, and not a report", () => {
    for (const p of ["/api/skills?requirement=all", "/api/jobs/12", "/api/profile"]) {
      expect(mine(new URL(SITE + p)), p).toBe(true);
      expect(isReport(new URL(SITE + p)), p).toBe(false);
    }
  });

  it("our pages, other sites' /api and look-alike hosts are neither", () => {
    expect(mine(new URL(SITE + "/berlin"))).toBe(false);
    expect(mine(new URL(SITE + "/apidocs"))).toBe(false);
    expect(mine(new URL("https://other.example.com/api/skills"))).toBe(false);
    expect(isReport(new URL("https://notsentry.io/api/1/envelope/"))).toBe(false);
    expect(isReport(new URL("https://sentry.io.evil.example/api/1/envelope/"))).toBe(false);
  });
});
