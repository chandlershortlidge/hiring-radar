// HIR-730: the robot visitor refused the site's own speed report to Sentry as a write to
// /api, failed, and a deploy was rolled back. Its rules must tell our /api from Sentry's.
import { describe, expect, it } from "vitest";
import { accountWrite, isAnalytics, isReport, ourApi } from "../e2e/watch-routes.js";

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

// HIR-1347: Cloudflare Web Analytics beacon and RUM reports are intercepted in the robot
// browser so automated visits never inflate launch visitor numbers.
describe("the robot visitor's analytics filter", () => {
  it("matches Cloudflare Web Analytics beacon hosts and /cdn-cgi/rum", () => {
    expect(isAnalytics(new URL("https://static.cloudflareinsights.com/beacon.min.js"))).toBe(true);
    expect(isAnalytics(new URL("https://cloudflareinsights.com/cdn-cgi/rum"))).toBe(true);
    expect(isAnalytics(new URL(SITE + "/cdn-cgi/rum"))).toBe(true);
    expect(isAnalytics(new URL(SITE + "/cdn-cgi/rum/v2"))).toBe(true);
  });

  it("does not match look-alike hosts or regular site routes", () => {
    expect(isAnalytics(new URL("https://notcloudflareinsights.com/beacon.min.js"))).toBe(false);
    expect(isAnalytics(new URL("https://cloudflareinsights.com.evil.example/beacon.js"))).toBe(false);
    expect(isAnalytics(new URL(SITE + "/cdn-cgi/rumor"))).toBe(false);
    expect(isAnalytics(new URL(SITE + "/api/stats"))).toBe(false);
    expect(isAnalytics(new URL(SITE + "/berlin"))).toBe(false);
  });
});

// HIR-565: the account robot may write to its own account and nowhere else.
describe("the account robot's writes", () => {
  const own = accountWrite(SITE);
  it("signing in and out, and the signed-in person's data, are its own", () => {
    for (const p of ["/api/auth/robot", "/api/auth/logout", "/api/me", "/api/me/profile", "/api/me/saved/12"]) {
      expect(own(new URL(SITE + p)), p).toBe(true);
    }
  });
  it("any other write, or another site's account address, is not", () => {
    for (const p of ["/api/flags", "/api/jobs/matching", "/api/media", "/api/meet", "/api/authx", "/mcp"]) {
      expect(own(new URL(SITE + p)), p).toBe(false);
    }
    expect(own(new URL("https://other.example.com/api/me/profile"))).toBe(false);
  });
});
