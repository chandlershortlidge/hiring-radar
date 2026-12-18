import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// The robot visitor's pre-merge server (e2e/serve-build.mjs) answers the Impressum and the
// privacy page from this branch's own files, not from the live site (HIR-555): otherwise a PR
// that changes a legal page is checked against the old one and the robot cannot pass.
const LEGAL = new URL("../../app/legal/", import.meta.url);
let srv;
let base;

beforeAll(async () => {
  const dist = mkdtempSync(join(tmpdir(), "serve-build-"));
  writeFileSync(join(dist, "index.html"), '<div id="root"></div>');
  process.env.DIST = dist;
  process.env.LIVE = "http://127.0.0.1:9"; // nothing listens there: a page fetched from "live" fails
  const { server } = await import("../e2e/serve-build.mjs");
  srv = server();
  await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
  base = `http://127.0.0.1:${srv.address().port}`;
});
afterAll(() => srv?.close());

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
});
