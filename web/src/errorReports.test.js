// HIR-259: browser errors go to Sentry only when the build has a key, and leave with no
// visitor details. The send itself is Sentry's; what is checked here is what we hand it.
import { describe, it, expect, vi, beforeEach } from "vitest";

const span = { end: vi.fn(), setStatus: vi.fn() };
vi.mock("@sentry/react", () => ({
  init: vi.fn(),
  captureException: vi.fn(),
  browserTracingIntegration: vi.fn(() => ({ name: "BrowserTracing" })),
  startInactiveSpan: vi.fn(() => span),
}));
import * as Sentry from "@sentry/react";
import { TRACE_RATE, keepBreadcrumb, options, reportError, scrub, scrubTiming, startErrorReports, startTiming } from "./errorReports.js";

beforeEach(() => vi.clearAllMocks());

describe("browser error reports", () => {
  it("start nothing without a key", () => {
    expect(startErrorReports("")).toBe(false);
    expect(startErrorReports("   ")).toBe(false);
    expect(startErrorReports(undefined)).toBe(false);
    reportError(new Error("x"));
    expect(Sentry.init).not.toHaveBeenCalled();
    expect(Sentry.captureException).not.toHaveBeenCalled();
  });

  it("switch off every visitor detail and load no replay or session pings", () => {
    const o = options("https://k@o1.ingest.de.sentry.io/1");
    expect(o.sendDefaultPii).toBe(false);
    expect(o.dataCollection).toEqual({ userInfo: false, cookies: false, httpHeaders: false, httpBodies: [], urlQueryParams: false });
    expect(o.replaysSessionSampleRate).toBeUndefined();
    const kept = o.integrations([{ name: "GlobalHandlers" }, { name: "BrowserSession" }, { name: "CultureContext" }, { name: "Breadcrumbs" }]);
    expect(kept.map((i) => i.name)).toEqual(["GlobalHandlers", "Breadcrumbs", "BrowserTracing"]);
  });

  it("time one page load in five, through the same filter as an error (HIR-728)", () => {
    const o = options("https://k@o1.ingest.de.sentry.io/1");
    expect(o.tracesSampleRate).toBe(TRACE_RATE);
    expect(TRACE_RATE).toBe(0.2);
    expect(o.beforeSendTransaction).toBe(scrubTiming);
  });

  it("send a timing with no query string in the page name or any request (HIR-728)", () => {
    const e = scrubTiming({
      user: { ip_address: "{{auto}}" },
      transaction: "/berlin?q=pytorch",
      request: { url: "https://hiringradar.app/berlin?q=pytorch" },
      spans: [
        { description: "GET /api/jobs?city=berlin&text=my+cv+words", data: { url: "/api/jobs?text=x", "http.query": "?text=x", "url.full": "https://hiringradar.app/api/jobs?text=x" } },
        { description: "job.open" },
      ],
    });
    expect(e.user).toBeUndefined();
    expect(e.transaction).toBe("/berlin");
    expect(e.request.url).toBe("https://hiringradar.app/berlin");
    expect(e.spans[0]).toEqual({ description: "GET /api/jobs", data: { url: "/api/jobs", "url.full": "https://hiringradar.app/api/jobs" } });
    expect(e.spans[1]).toEqual({ description: "job.open" });
    expect(JSON.stringify(e)).not.toMatch(/pytorch|cv|text=/);
  });

  it("strip what an integration added before the event leaves", () => {
    const e = scrub({
      user: { ip_address: "{{auto}}" },
      request: { url: "https://hiringradar.app/berlin?q=me#x", headers: { "User-Agent": "u" }, cookies: "a=b", query_string: "q=me" },
      breadcrumbs: [{ category: "console", message: "cv text" }, { category: "ui.click" }, { category: "fetch", data: { url: "/api/skills" } }],
    });
    expect(e).toEqual({ request: { url: "https://hiringradar.app/berlin" }, breadcrumbs: [{ category: "fetch", data: { url: "/api/skills" } }] });
  });

  it("drop console, click and typing breadcrumbs, and query strings from the rest", () => {
    expect(keepBreadcrumb({ category: "console", message: "x" })).toBeNull();
    expect(keepBreadcrumb({ category: "ui.input" })).toBeNull();
    expect(keepBreadcrumb({ category: "fetch", data: { url: "/api/jobs?text=my+search" } })).toEqual({ category: "fetch", data: { url: "/api/jobs" } });
    expect(keepBreadcrumb({ category: "navigation", data: { from: "/a?x=1", to: "/b#y" } })).toEqual({ category: "navigation", data: { from: "/a", to: "/b" } });
  });

  it("time an action only once started, and mark a failed one (HIR-728)", () => {
    startTiming("job.open")();
    expect(Sentry.startInactiveSpan).not.toHaveBeenCalled();
    startErrorReports("https://k@o1.ingest.de.sentry.io/1");
    startTiming("job.open")(false);
    expect(Sentry.startInactiveSpan).toHaveBeenCalledWith({ name: "job.open", op: "ui.action", forceTransaction: true });
    expect(span.setStatus).toHaveBeenCalled();
  });

  it("report a caught error once started", () => {
    expect(startErrorReports("https://k@o1.ingest.de.sentry.io/1")).toBe(true);
    expect(Sentry.init).toHaveBeenCalledTimes(1);
    const err = new Error("panel broke");
    reportError(err, { panel: "The chart" });
    expect(Sentry.captureException).toHaveBeenCalledWith(err, { extra: { panel: "The chart" } });
  });
});
