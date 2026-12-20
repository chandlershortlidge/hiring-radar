// Safety probes (HIR-1007): three things that must hold on every build, checked on the
// bench site behind its real web server config.
//
//   1. A request for a file outside the site gets the normal page, never the file (HIR-931).
//   2. The admin pages, and every request that writes, ask for the password.
//   3. A sign-in link opened in a different browser signs nobody in until that person
//      presses "Sign in" on a page naming the account (HIR-932); in the browser that asked
//      for it, the link signs in at once.
// Does NOT: probe the live site. Every request here goes to this machine.
import { resolve } from "node:path";
import { bench, emptyMailbox, expect, linkIn, mailTo, rawGet, test } from "./bench.js";

// Files that exist on this machine and are not part of the built site: a system file, the
// bench's own database (on the live server: every account's email, profile and saved
// jobs), and the project file two folders above the built site.
const OUTSIDE = [
  { what: "a system file", path: "/etc/passwd", holds: /root:.*:0:0:/ },
  { what: "the database", path: bench.database, holds: /^SQLite format 3/ },
  { what: "a project file", path: resolve(process.cwd(), "..", "pyproject.toml"), holds: /\[project\]/ },
];
// The three shapes that reached a file before the fix: two slashes, an encoded slash, and
// encoded "../" steps up from the site folder.
const shapes = (file) => [
  `/${file}`,
  `/${encodeURIComponent(file)}`,
  `/..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2f${encodeURIComponent(file.slice(1))}`,
];

test.describe("a request for a file outside the site gets the normal page", () => {
  for (const through of ["site", "app"]) {
    for (const { what, path, holds } of OUTSIDE) {
      test(`${what}, asked for through the ${through === "site" ? "web server" : "app itself"}`, async () => {
        for (const probe of shapes(path)) {
          const answer = await rawGet(bench[through], probe);
          const body = answer.body.toString("latin1");
          expect(holds.test(body), `GET ${probe} answered with ${what}; it must answer with the site's normal page`).toBe(false);
          expect(answer.status, `GET ${probe}`).toBe(200);
          expect(body, `GET ${probe} should be the site's own page`).toContain('id="root"');
        }
      });
    }
  }

  test("the site's own files still load", async ({ page, problems }) => {
    const failed = [];
    page.on("response", (r) => { if (new URL(r.url()).pathname.startsWith("/assets/") && r.status() !== 200) failed.push(r.url()); });
    await page.goto("/");
    await expect(page.locator(".hero h1")).toBeVisible();
    expect(failed, "scripts and styles of the built site").toEqual([]);
    expect((await page.request.get("/hero.webp")).status(), "a picture of the built site").toBe(200);
  });
});

test.describe("the admin pages ask for the password", () => {
  // The pages' addresses come from the bench (testbench/serve.py), so no file of the site
  // or its browser tests names them.
  for (const [n, address] of bench.admin.pages.entries()) {
    test(`admin page ${n + 1} without the password is refused; with it, it opens`, async ({ browser }) => {
      const { username, password } = bench.admin;
      // Asked for without a page: a headless browser cannot show the password box, and
      // treats the request for one as a failed load.
      const stranger = await browser.newContext();
      const refused = await stranger.request.get(`${bench.site}${address}`);
      expect(refused.status(), `${address} with no password`).toBe(401);
      expect(refused.headers()["www-authenticate"] || "", "the browser is asked for a password").toMatch(/^Basic/i);
      await stranger.close();

      const owner = await browser.newContext({ httpCredentials: { username, password } });
      const opened = await (await owner.newPage()).goto(`${bench.site}${address}`);
      expect(opened.status(), `${address} with the password`).toBe(200);
      await owner.close();
    });
  }

  test("a request that writes is refused without the password", async ({ request }) => {
    const flag = await request.post("/api/jobs/1/flag", { data: { view: {} } });
    expect(flag.status(), "flagging a job with no password").toBe(401);
  });
});

test.describe("an emailed sign-in link", () => {
  const whoIsSignedIn = async (context) => (await (await context.request.get(`${bench.site}/api/auth/state`)).json()).user;
  const askForLink = async (context, email) => {
    const sent = await context.request.post(`${bench.site}/api/auth/email`, { data: { email }, headers: { origin: bench.site } });
    expect(sent.status(), "asking for a sign-in link").toBe(200);
    const mail = await mailTo(context.request, email);
    expect(mail.length, `emails sent to ${email}`).toBe(1);
    return linkIn(mail[0]);
  };

  test.beforeEach(async ({ request }) => { await emptyMailbox(request); });

  test("opened in a different browser, it signs nobody in until that person agrees", async ({ browser }) => {
    const stranger = await browser.newContext();
    const visitor = await browser.newContext();
    const link = await askForLink(stranger, "stranger@bench.test");

    // The visitor opens the stranger's link, for example from a link on another site.
    const page = await visitor.newPage();
    await page.goto(link);
    expect(await whoIsSignedIn(visitor), "a visitor who opened someone else's sign-in link must not be signed in by it").toBeNull();
    // What they get instead: a page that names the account and asks.
    await expect(page.locator("body")).toContainText("stranger@bench.test");
    await expect(page.getByRole("button", { name: /sign in/i })).toBeVisible();
    await stranger.close();
    await visitor.close();
  });

  test("opened in the browser that asked for it, it signs in at once", async ({ browser }) => {
    const visitor = await browser.newContext();
    const link = await askForLink(visitor, "visitor@bench.test");
    const page = await visitor.newPage();
    await page.goto(link);
    await expect(page.locator("#root")).not.toBeEmpty();
    expect((await whoIsSignedIn(visitor))?.email, "the visitor is signed in to their own account").toBe("visitor@bench.test");
    await visitor.close();
  });
});
