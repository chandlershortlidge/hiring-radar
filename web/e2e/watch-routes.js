// Which requests the robot visitor (site-watch.spec.js) steps in on, kept apart so the unit
// tests (src/watchRoutes.test.js) can check them without a browser (HIR-730).
//
// Does: say whether a request is a call to our own server's /api, and whether it is one of
// the browser's own speed or error reports to Sentry.
// Does NOT: decide what happens to them; the spec refuses non-GET calls to our /api and
// answers Sentry reports itself.

// Our own server only. "**/api/**" also matched Sentry's upload address
// ("https://o1.ingest.de.sentry.io/api/<project>/envelope/") and failed the run once the
// site started sending speed reports (HIR-728).
export const ourApi = (origin) => (u) => u.origin === origin && u.pathname.startsWith("/api/");

// The browser's speed and error reports. A robot's visit is not a visitor's: the spec
// answers these in the browser, so they never leave it and never count in the speed figures.
export const isReport = (u) => /(^|\.)sentry\.io$/.test(u.hostname);

// Cloudflare Web Analytics (Real User Measurements, HIR-82, HIR-1347): the beacon script
// lives on cloudflareinsights.com and reports to /cdn-cgi/rum. Answered in the browser so
// robot visits never inflate the launch visitor number.
export const isAnalytics = (u) =>
  /(^|\.)cloudflareinsights\.com$/.test(u.hostname) ||
  u.pathname === "/cdn-cgi/rum" ||
  u.pathname.startsWith("/cdn-cgi/rum/");

// The account robot (account-watch.spec.js, HIR-565) writes, but only to its own account:
// signing in and out (/api/auth/...) and the signed-in person's profile and saved jobs
// (/api/me, /api/me/...). Any other write is still refused.
export const accountWrite = (origin) => (u) =>
  u.origin === origin && (u.pathname.startsWith("/api/auth/") || u.pathname === "/api/me" || u.pathname.startsWith("/api/me/"));
