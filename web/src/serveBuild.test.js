import { afterAll, beforeAll, describe, expect, it } from "vitest";
import http from "node:http";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The robot visitor's pre-merge server (e2e/serve-build.mjs) answers the Impressum and the
// privacy page from this branch's own files, not from the live site (HIR-555): otherwise a PR
// that changes a legal page is checked against the old one and the robot cannot pass.
const LEGAL = new URL("../../app/legal/", import.meta.url);
let srv;
let base;
let upstream;
let seenUA = null;
let ROBOT_PROXY_UA;

beforeAll(async () => {
  upstream = http.createServer((req, res) => {
    seenUA = req.headers["user-agent"] || null;
    res.writeHead(200, { "content-type": "application/json" });
    res.end('{"ok":true}');
  });
  await new Promise((ok) => upstream.listen(0, "127.0.0.1", ok));
  const dist = mkdtempSync(join(tmpdir(), "serve-build-"));
  writeFileSync(join(dist, "index.html"), '<div id="root"></div>');
  process.env.DIST = dist;
  process.env.LIVE = `http://127.0.0.1:${upstream.address().port}`;
  const mod = await import("../e2e/serve-build.mjs");
  ROBOT_PROXY_UA = mod.ROBOT_PROXY_UA;
  srv = mod.server();
  await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
  base = `http://127.0.0.1:${srv.address().port}`;
});
afterAll(() => {
  srv?.close();
  upstream?.close();
});

describe("the robot's build server serves this branch's legal pages", () => {
  for (const name of ["impressum", "datenschutz"]) {
    it(`/${name} is the file in app/legal, as HTML`, async () => {
      const res = await fetch(`${base}/${name}`);
      expect(res.status).toBe(200);
      expect(res.headers.get("content-type")).toMatch(/^text\/html/);
      expect(await res.text()).toBe(readFileSync(new URL(`${name}.html`, LEGAL), "utf8"));
    });
  }

  it("still refuses a write to a legal page", async () => {
    const res = await fetch(`${base}/impressum`, { method: "POST" });
    expect(res.status).toBe(405);
  });

  // HIR-1347: label upstream proxy reads instead of sending Node's default "node" User-Agent.
  it("labels proxied upstream requests with HiringRadarRobotProxy/1", async () => {
    seenUA = null;
    const res = await fetch(`${base}/api/stats`, { headers: { "user-agent": "CustomCaller/9" } });
    expect(res.status).toBe(200);
    expect(seenUA).toBe(ROBOT_PROXY_UA);
    expect(ROBOT_PROXY_UA).toBe("HiringRadarRobotProxy/1");
  });
});
