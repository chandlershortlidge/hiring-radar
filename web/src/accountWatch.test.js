// HIR-1187: the account robot must never leak WATCH_ROBOT_SECRET in thrown errors or
// watch-out artifacts when /api/auth/robot drops or fails, and must warn loudly when
// /api/auth/state is enabled without WATCH_ROBOT_SECRET.
import http from "node:http";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  parseSetCookie,
  robotSignIn,
  scrubSecret,
  scrubWatchArtifacts,
  warnMissingRobotSecret,
} from "../e2e/robot-sign-in.js";

const SECRET_SENTINEL = "super-secret-robot-sentinel-value-9876543210";
const AUTH_SENTINEL = "watchuser:super-secret-site-pass";
const AUTH_B64 = Buffer.from(AUTH_SENTINEL).toString("base64");

const temps = [];
const makeTempDir = () => {
  const d = mkdtempSync(join(tmpdir(), "hr-account-watch-"));
  temps.push(d);
  return d;
};

afterEach(() => {
  while (temps.length > 0) {
    rmSync(temps.pop(), { recursive: true, force: true });
  }
});

describe("robotSignIn secret safety (HIR-1187)", () => {
  it("never leaks the secret sentinel when the server drops the connection", async () => {
    const srv = http.createServer((req) => {
      req.socket.destroy();
    });
    await new Promise((resolve) => srv.listen(0, "127.0.0.1", resolve));
    const { port } = srv.address();
    try {
      let caught = null;
      try {
        await robotSignIn({
          baseURL: `http://127.0.0.1:${port}`,
          secret: SECRET_SENTINEL,
          auth: AUTH_SENTINEL,
        });
      } catch (err) {
        caught = err;
      }
      expect(caught).toBeInstanceOf(Error);
      expect(caught.message).toMatch(/robot sign-in request failed:/);
      expect(caught.message).not.toContain(SECRET_SENTINEL);
      expect(caught.message).not.toContain(AUTH_SENTINEL);
      expect(caught.message).not.toContain(AUTH_B64);
      expect(caught.cause).toBeUndefined();
    } finally {
      await new Promise((resolve) => srv.close(resolve));
    }
  });

  it("scrubs the secret sentinel even if fetchImpl echoes request headers in its error", async () => {
    const leakyFetch = async () => {
      throw new Error(
        `request failed\n  - X-Robot-Secret: ${SECRET_SENTINEL}\n  - Authorization: Basic ${AUTH_B64}`,
      );
    };

    let caught = null;
    try {
      await robotSignIn({
        baseURL: "https://hiringradar.app",
        secret: SECRET_SENTINEL,
        auth: AUTH_SENTINEL,
        fetchImpl: leakyFetch,
      });
    } catch (err) {
      caught = err;
    }

    expect(caught).toBeInstanceOf(Error);
    expect(caught.message).not.toContain(SECRET_SENTINEL);
    expect(caught.message).not.toContain(AUTH_SENTINEL);
    expect(caught.message).not.toContain(AUTH_B64);
    expect(caught.message).toContain("[REDACTED]");
  });

  it("sends Origin, X-Robot-Secret, and Basic auth, and installs the session cookie on 200", async () => {
    let seenHeaders = null;
    const srv = http.createServer((req, res) => {
      seenHeaders = req.headers;
      res.writeHead(200, {
        "content-type": "application/json",
        "set-cookie": "hr_session=tok123; Path=/; HttpOnly; SameSite=Lax; Max-Age=3600",
      });
      res.end(JSON.stringify({ email: "robot@hiringradar.app" }));
    });
    await new Promise((resolve) => srv.listen(0, "127.0.0.1", resolve));
    const { port } = srv.address();
    const baseURL = `http://127.0.0.1:${port}`;
    const addCookies = vi.fn(async () => {});

    try {
      const res = await robotSignIn({
        baseURL,
        secret: SECRET_SENTINEL,
        auth: AUTH_SENTINEL,
        context: { addCookies },
      });
      expect(res).toEqual({ status: 200 });
      expect(seenHeaders.origin).toBe(baseURL);
      expect(seenHeaders["x-robot-secret"]).toBe(SECRET_SENTINEL);
      expect(seenHeaders.authorization).toBe(`Basic ${AUTH_B64}`);
      expect(addCookies).toHaveBeenCalledTimes(1);
      const [cookies] = addCookies.mock.calls[0];
      expect(cookies).toHaveLength(1);
      expect(cookies[0]).toMatchObject({
        name: "hr_session",
        value: "tok123",
        url: `${baseURL}/`,
        httpOnly: true,
        secure: false,
        sameSite: "Lax",
      });
    } finally {
      await new Promise((resolve) => srv.close(resolve));
    }
  });

  it("returns non-200 status cleanly without installing cookies", async () => {
    const addCookies = vi.fn(async () => {});
    const res = await robotSignIn({
      baseURL: "https://hiringradar.app",
      secret: SECRET_SENTINEL,
      context: { addCookies },
      fetchImpl: async () => ({ status: 403, headers: new Headers() }),
    });
    expect(res).toEqual({ status: 403 });
    expect(addCookies).not.toHaveBeenCalled();
  });
});

describe("scrubWatchArtifacts & scrubSecret", () => {
  it("redacts secrets from report.json and error-context.md while leaving PNGs alone", () => {
    const dir = makeTempDir();
    const resultsDir = join(dir, "results", "account-test");
    mkdirSync(resultsDir, { recursive: true });

    const reportPath = join(dir, "report.json");
    const errCtxPath = join(resultsDir, "error-context.md");
    const pngPath = join(resultsDir, "failure.png");

    writeFileSync(
      reportPath,
      JSON.stringify({
        error: `POST failed with X-Robot-Secret: ${SECRET_SENTINEL} and auth ${AUTH_SENTINEL}`,
      }),
    );
    writeFileSync(errCtxPath, `Header leaked: ${SECRET_SENTINEL}\n`);
    const fakePng = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    writeFileSync(pngPath, fakePng);

    const scrubbed = scrubWatchArtifacts(dir, [SECRET_SENTINEL, AUTH_SENTINEL]);
    expect(scrubbed.sort()).toEqual([reportPath, errCtxPath].sort());

    const reportAfter = readFileSync(reportPath, "utf8");
    const errCtxAfter = readFileSync(errCtxPath, "utf8");
    expect(reportAfter).not.toContain(SECRET_SENTINEL);
    expect(reportAfter).not.toContain(AUTH_SENTINEL);
    expect(errCtxAfter).not.toContain(SECRET_SENTINEL);
    expect(readFileSync(pngPath)).toEqual(fakePng);
  });

  it("strips X-Robot-Secret header lines even if the exact secret value is unknown", () => {
    const out = scrubSecret("  - X-Robot-Secret: anything-here\nnext line", "");
    expect(out).toBe("  - X-Robot-Secret: [REDACTED]\nnext line");
  });

  it("parses Secure and SameSite cookie attributes", () => {
    const c = parseSetCookie(
      "session=abc=123; Path=/api; HttpOnly; Secure; SameSite=Strict",
      "https://hiringradar.app",
    );
    expect(c).toMatchObject({
      name: "session",
      value: "abc=123",
      url: "https://hiringradar.app/api",
      httpOnly: true,
      secure: true,
      sameSite: "Strict",
    });
  });
});

describe("warnMissingRobotSecret", () => {
  it("emits a GitHub Actions ::warning:: annotation and writes to GITHUB_STEP_SUMMARY", () => {
    const dir = makeTempDir();
    const summaryPath = join(dir, "summary.md");
    const lines = [];

    const annotation = warnMissingRobotSecret({
      baseURL: "https://hiringradar.app/jobs",
      log: (line) => lines.push(line),
      summaryPath,
    });

    expect(annotation).toMatch(/^::warning::/);
    expect(annotation).toContain("https://hiringradar.app");
    expect(annotation).toContain("WATCH_ROBOT_SECRET");
    expect(annotation).toContain("/api/auth/state");
    expect(lines).toEqual([annotation]);

    const summary = readFileSync(summaryPath, "utf8");
    expect(summary).toContain("WATCH_ROBOT_SECRET");
    expect(summary).toContain("/api/auth/state");
    expect(summary).toContain("https://hiringradar.app");
  });
});
