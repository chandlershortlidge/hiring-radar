// Serve a pull request's own build of the site with the live site's data behind it, for the
// robot visitor before merge (HIR-754). Started by ci.yml's "Robot visitor (this build)" job;
// by hand: `npm run build && node e2e/serve-build.mjs` in web/, then
// `WATCH_URL=http://localhost:8000 npm run watch`.
//
// Does: answer every request on PORT (default 8000).
//   - A file in web/dist (the page's script, styles, pictures): from this build.
//   - The Impressum and the privacy page (/impressum, /datenschutz): this branch's own files
//     in app/legal, served as the server serves them, so the robot checks this PR's legal
//     pages and not the live ones (HIR-555).
//   - Anything else, read-only (GET or HEAD): from the live site, unchanged — the API, the
//     job pages, /llms.txt. Where the live site answers with the app's own
//     page (its index.html), this build's index.html is served instead, so every page shows
//     this build's code.
//   - /mcp, any method: passed to the live site. The MCP tools only read (app/mcp_server.py),
//     and the robot's MCP checks speak the protocol, which needs POST.
// Does NOT: send any other write to the live site. A POST, PUT, PATCH or DELETE elsewhere is
// refused with 405, so nothing the robot does can change stored data.
import http from "node:http";
import { existsSync, readFileSync, statSync } from "node:fs";
import { extname, join, normalize, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const DIST = process.env.DIST || join(HERE, "..", "dist");
const LIVE = (process.env.LIVE || "https://hiringradar.app").replace(/\/$/, "");
const PORT = Number(process.env.PORT || 8000);
const LEGAL_DIR = process.env.LEGAL_DIR || join(HERE, "..", "..", "app", "legal");
const LEGAL_PAGES = ["/impressum", "/datenschutz"]; // app/api.py LEGAL_PAGES
const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
  ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".jpg": "image/jpeg",
  ".woff2": "font/woff2", ".json": "application/json", ".txt": "text/plain", ".ico": "image/x-icon" };
const PASS_UP = ["accept", "content-type", "authorization", "mcp-session-id", "mcp-protocol-version", "last-event-id"];
const PASS_DOWN = ["content-type", "cache-control", "mcp-session-id", "location"];
// Identifies pre-merge CI proxy reads in edge logs instead of Node's default "node" UA
// (HIR-1347). Purely a label: nothing in app/ treats this header as trusted or bypasses limits.
export const ROBOT_PROXY_UA = "HiringRadarRobotProxy/1";
const INDEX = readFileSync(join(DIST, "index.html"));

function localFile(pathname) {
  if (pathname === "/" ) return null;
  const f = normalize(join(DIST, decodeURIComponent(pathname)));
  if (!f.startsWith(DIST)) return null;
  return existsSync(f) && statSync(f).isFile() ? f : null;
}

const body = (req) => new Promise((ok) => { const c = []; req.on("data", (d) => c.push(d)); req.on("end", () => ok(Buffer.concat(c))); });

export function server() {
  return http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url, "http://local");
      const mcp = url.pathname === "/mcp" || url.pathname.startsWith("/mcp/");
      const read = req.method === "GET" || req.method === "HEAD";
      if (!read && !mcp) { res.writeHead(405, { "content-type": "text/plain" }); return res.end("read-only: this build is served for the robot visitor\n"); }
      const file = !read || mcp ? null
        : LEGAL_PAGES.includes(url.pathname) ? join(LEGAL_DIR, `${url.pathname.slice(1)}.html`)
        : localFile(url.pathname);
      if (file) { res.writeHead(200, { "content-type": TYPES[extname(file)] || "application/octet-stream" }); return res.end(req.method === "HEAD" ? undefined : readFileSync(file)); }
      const headers = { "user-agent": ROBOT_PROXY_UA };
      for (const h of PASS_UP) if (req.headers[h]) headers[h] = req.headers[h];
      const up = await fetch(LIVE + url.pathname + url.search, { method: req.method, headers, redirect: "manual",
        body: read ? undefined : await body(req) });
      const type = up.headers.get("content-type") || "";
      const buf = Buffer.from(await up.arrayBuffer());
      // The live site's app page (its own index.html, for "/" and the app's routes) is swapped
      // for this build's, so the page runs this build's code.
      if (read && !mcp && up.status === 200 && type.startsWith("text/html") && buf.includes('id="root"')) {
        res.writeHead(200, { "content-type": TYPES[".html"] });
        return res.end(req.method === "HEAD" ? undefined : INDEX);
      }
      const out = {};
      for (const h of PASS_DOWN) if (up.headers.get(h)) out[h] = up.headers.get(h);
      res.writeHead(up.status, out);
      res.end(req.method === "HEAD" ? undefined : buf);
    } catch (e) {
      res.writeHead(502, { "content-type": "text/plain" });
      res.end(`could not reach the live site: ${e.message}\n`);
    }
  });
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  server().listen(PORT, () => console.log(`serving ${DIST} on http://localhost:${PORT}, data from ${LIVE}`));
}
