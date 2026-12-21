// Pre-filled GitHub bug-report link for the site footer (HIR-1263).
// Includes only the current page path (never query strings, filters, profile or CV data).

export const BUG_REPORT_BASE = "https://github.com/chandlershortlidge/hiring-radar/issues/new";

export function cleanBugPath(pathname) {
  const raw = typeof pathname === "string" ? pathname.split(/[?#]/)[0].trim() : "";
  if (!raw) return "/";
  return raw.startsWith("/") ? raw : `/${raw}`;
}

export function bugReportUrl(pathname = "/") {
  const path = cleanBugPath(pathname);
  const body = [
    `Page: ${path}`,
    "",
    "What happened:",
    "",
    "",
    "What you expected:",
    "",
    "",
    "Browser / device (optional):",
    "",
  ].join("\n");
  const params = new URLSearchParams({
    labels: "bug",
    title: "Bug: ",
    body,
  });
  return `${BUG_REPORT_BASE}?${params.toString()}`;
}
