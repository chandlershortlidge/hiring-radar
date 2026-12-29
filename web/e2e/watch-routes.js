// Which requests the robot visitor (site-watch.spec.js) steps in on, kept apart so the unit
// tests (src/watchRoutes.test.js) can check them without a browser (HIR-730).
//
// Does: say whether a request is a call to our own server's /api, whether it is one of
// the browser's own speed or error reports to Sentry, or a Cloudflare Web Analytics RUM beacon.
// Does NOT: decide policy for our /api; the spec refuses non-GET calls to our /api and
// answers Sentry and RUM reports itself.

// Our own server only. "**/api/**" also matched Sentry's upload address
// ("https://o1.ingest.de.sentry.io/api/<project>/envelope/") and failed the run once the
// site started sending speed reports (HIR-728).
export const ourApi = (origin) => (u) => u.origin === origin && u.pathname.startsWith("/api/");

// The browser's speed and error reports. A robot's visit is not a visitor's: the spec
// answers these in the browser, so they never leave it and never count in the speed figures.
export const isReport = (u) => /(^|\.)sentry\.io$/.test(u.hostname);

// Cloudflare Web Analytics (Real User Measurements, HIR-82, HIR-1347): match only the
// /cdn-cgi/rum reporting endpoint (both same-origin and cloudflareinsights.com), NOT
// static.cloudflareinsights.com/beacon.min.js. The live site's injected beacon tag carries
// integrity="sha512-..." and crossorigin="anonymous", so replacing the script with an empty
// body causes SRI/CORS console errors and rolls back deploys.
export const isAnalytics = (u) =>
  u.pathname === "/cdn-cgi/rum" || u.pathname.startsWith("/cdn-cgi/rum/");

// Answer intercepted RUM beacons (and any cross-origin CORS preflight) with 204 and valid
// CORS headers so Chromium logs no console error.
export function fulfillAnalytics(route) {
  const req = route.request();
  const reqHeaders = req.headers();
  const headers = reqHeaders.origin
    ? {
        "access-control-allow-origin": reqHeaders.origin,
        "access-control-allow-credentials": "true",
        vary: "Origin",
      }
    : { "access-control-allow-origin": "*" };
  if (req.method() === "OPTIONS") {
    headers["access-control-allow-methods"] = "GET, POST, HEAD, OPTIONS";
    headers["access-control-allow-headers"] =
      reqHeaders["access-control-request-headers"] || "content-type";
  }
  return route.fulfill({ status: 204, headers, body: "" });
}

// The account robot (account-watch.spec.js, HIR-565) writes, but only to its own account:
// signing in and out (/api/auth/...) and the signed-in person's profile and saved jobs
// (/api/me, /api/me/...). Any other write is still refused.
export const accountWrite = (origin) => (u) =>
  u.origin === origin && (u.pathname.startsWith("/api/auth/") || u.pathname === "/api/me" || u.pathname.startsWith("/api/me/"));
