// Offline runtime UI verification suite (HIR-1260).
//
// Exercises the core product flows documented in process/FEATURE_MAP.md against the built
// frontend (web/dist/) using deterministic fixture API responses intercepted on
// http://radar.test. Asserts zero uncaught pageerror exceptions, zero console.error
// messages, and zero tripped Panel.jsx error boundaries, and saves screenshots to
// web/verify-out/.
import { expect, test } from "@playwright/test";
import { existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { extname, join, normalize, resolve } from "node:path";

const DIST = resolve(process.env.VERIFY_DIST || "dist");
const OUT = resolve(process.env.VERIFY_OUT || "verify-out");

const MIME_TYPES = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".webp": "image/webp",
  ".jpg": "image/jpeg",
  ".ico": "image/x-icon",
  ".json": "application/json",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

const TAXONOMY = {
  version: 1,
  skills: [
    { id: "python", display: "Python", aliases: ["py"], parent: null },
    { id: "pytorch", display: "PyTorch", aliases: ["torch"], parent: null },
    { id: "rag", display: "RAG", aliases: ["retrieval augmented generation"], parent: null },
    { id: "docker", display: "Docker", aliases: ["containers"], parent: null },
    { id: "sql", display: "SQL", aliases: ["postgres", "postgresql"], parent: null },
    { id: "kubernetes", display: "Kubernetes", aliases: ["k8s"], parent: null },
  ],
};

const FIXTURE_JOBS = [
  {
    id: 101,
    title: "Senior AI Engineer",
    company: "Nebula Labs",
    city: "Berlin",
    places: ["Berlin"],
    family: "ai-engineer",
    seniority: "senior",
    german: "not_required",
    degree: "bachelor",
    degree_requirement: "preferred",
    degree_or_equivalent: true,
    production: true,
    first_seen: "2026-12-18T08:00:00+00:00",
    last_seen: "2026-12-20T06:00:00+00:00",
    repost_count: 0,
    sources: [{ source: "greenhouse", url: "https://example.com/jobs/101" }],
    url: "https://example.com/jobs/101",
    summary: "Build production RAG pipelines and LLM evaluation harnesses in Python and PyTorch.",
    facts: {
      summary: "Build production RAG pipelines and LLM evaluation harnesses in Python and PyTorch.",
      duties: [
        "Design and ship retrieval-augmented generation workflows in Python.",
        "Benchmark model quality and latency in production.",
      ],
    },
    required_skills: ["python", "pytorch", "rag"],
    nice_skills: ["docker"],
    skills: [
      { skill_id: "python", display: "Python", requirement: "required", raw_text: "Strong Python engineering experience." },
      { skill_id: "pytorch", display: "PyTorch", requirement: "required", raw_text: "Hands-on experience with PyTorch." },
      { skill_id: "rag", display: "RAG", requirement: "required", raw_text: "Production RAG systems." },
      { skill_id: "docker", display: "Docker", requirement: "nice", raw_text: "Familiarity with Docker is a plus." },
    ],
    description_text: "Nebula Labs is hiring a Senior AI Engineer in Berlin to build production RAG pipelines with Python, PyTorch, and Docker.",
    flagged: false,
  },
  {
    id: 102,
    title: "Applied ML Engineer",
    company: "Kestrel Robotics",
    city: "Berlin",
    places: ["Berlin"],
    family: "ai-engineer",
    seniority: "mid",
    german: "required",
    degree: "master",
    degree_requirement: "required",
    degree_or_equivalent: false,
    production: true,
    first_seen: "2026-12-16T09:30:00+00:00",
    last_seen: "2026-12-20T06:00:00+00:00",
    repost_count: 1,
    sources: [{ source: "lever", url: "https://example.com/jobs/102" }],
    url: "https://example.com/jobs/102",
    summary: "Deploy computer-vision and foundation models to edge robotics fleets.",
    facts: {
      summary: "Deploy computer-vision and foundation models to edge robotics fleets.",
      duties: [
        "Train and quantize PyTorch models for real-time inference.",
        "Maintain containerized deployment pipelines with Docker and Kubernetes.",
      ],
    },
    required_skills: ["python", "pytorch", "docker", "kubernetes"],
    nice_skills: ["sql"],
    skills: [
      { skill_id: "python", display: "Python", requirement: "required", raw_text: "Fluent in Python." },
      { skill_id: "pytorch", display: "PyTorch", requirement: "required", raw_text: "Deep PyTorch experience." },
      { skill_id: "docker", display: "Docker", requirement: "required", raw_text: "Containerized services in Docker." },
      { skill_id: "kubernetes", display: "Kubernetes", requirement: "required", raw_text: "Production Kubernetes clusters." },
      { skill_id: "sql", display: "SQL", requirement: "nice", raw_text: "SQL analytics experience helpful." },
    ],
    description_text: "Kestrel Robotics seeks an Applied ML Engineer in Berlin working with Python, PyTorch, Docker, and Kubernetes.",
    flagged: false,
  },
  {
    id: 103,
    title: "AI Platform Engineer",
    company: "Alpen Cloud",
    city: "Munich",
    places: ["Munich"],
    family: "ai-engineer",
    seniority: "mid",
    german: "not_required",
    degree: null,
    degree_requirement: null,
    degree_or_equivalent: false,
    production: true,
    first_seen: "2026-12-15T11:00:00+00:00",
    last_seen: "2026-12-20T06:00:00+00:00",
    repost_count: 0,
    sources: [{ source: "ashby", url: "https://example.com/jobs/103" }],
    url: "https://example.com/jobs/103",
    summary: "Operate internal LLM gateways, vector indexes, and SQL telemetry stores.",
    facts: {
      summary: "Operate internal LLM gateways, vector indexes, and SQL telemetry stores.",
      duties: [
        "Scale model-serving infrastructure on Kubernetes.",
        "Own evaluation datasets and SQL reporting.",
      ],
    },
    required_skills: ["python", "sql", "kubernetes"],
    nice_skills: ["rag"],
    skills: [
      { skill_id: "python", display: "Python", requirement: "required", raw_text: "Python services." },
      { skill_id: "sql", display: "SQL", requirement: "required", raw_text: "SQL warehouse experience." },
      { skill_id: "kubernetes", display: "Kubernetes", requirement: "required", raw_text: "Kubernetes operations." },
      { skill_id: "rag", display: "RAG", requirement: "nice", raw_text: "Interest in RAG retrieval." },
    ],
    description_text: "Alpen Cloud is hiring an AI Platform Engineer in Munich using Python, SQL, and Kubernetes.",
    flagged: false,
  },
];

function filterJobs(params) {
  const cities = params.getAll("city");
  const skills = params.getAll("skill");
  const seniorities = params.getAll("seniority");
  const q = (params.get("q") || "").trim().toLowerCase();
  const text = (params.get("text") || "").trim().toLowerCase();
  const german = params.get("german") || "any";

  return FIXTURE_JOBS.filter((job) => {
    if (cities.length && !cities.some((c) => job.places.includes(c))) return false;
    if (seniorities.length && !seniorities.includes(job.seniority)) return false;
    if (german === "no" && job.german === "required") return false;
    if (german === "yes" && job.german !== "required") return false;
    if (skills.length && !skills.every((s) => job.required_skills.includes(s))) return false;
    if (q && !`${job.title} ${job.company}`.toLowerCase().includes(q)) return false;
    if (text && !job.description_text.toLowerCase().includes(text)) return false;
    return true;
  });
}

function buildSkillsResponse(params) {
  const jobs = filterJobs(params);
  const byCityTotals = {};
  for (const job of jobs) {
    byCityTotals[job.city] = (byCityTotals[job.city] || 0) + 1;
  }
  const counts = new Map();
  const byCity = new Map();
  for (const job of jobs) {
    const req = params.get("requirement") === "all"
      ? [...job.required_skills, ...job.nice_skills]
      : job.required_skills;
    for (const id of new Set(req)) {
      counts.set(id, (counts.get(id) || 0) + 1);
      if (!byCity.has(id)) byCity.set(id, {});
      byCity.get(id)[job.city] = (byCity.get(id)[job.city] || 0) + 1;
    }
  }
  const display = Object.fromEntries(TAXONOMY.skills.map((s) => [s.id, s.display]));
  const skills = [...counts.entries()]
    .map(([skill_id, count]) => ({
      skill_id,
      display: display[skill_id] || skill_id,
      count,
      by_city: byCity.get(skill_id) || {},
    }))
    .sort((a, b) => b.count - a.count || a.display.localeCompare(b.display));
  return { total: jobs.length, skills, city_totals: byCityTotals };
}

function answerApi(url, method) {
  const { pathname, searchParams } = url;

  if (pathname === "/api/auth/state") {
    return { enabled: false, providers: {}, user: null };
  }
  if (pathname === "/api/stats") {
    return {
      last_updated: "2026-12-20T06:00:00+00:00",
      open_by_city: { Berlin: 2, Munich: 1 },
      open_by_family_city: { "ai-engineer": { Berlin: 2, Munich: 1 } },
    };
  }
  if (pathname === "/api/taxonomy") {
    return TAXONOMY;
  }
  if (pathname === "/api/skills") {
    return buildSkillsResponse(searchParams);
  }
  if (pathname === "/api/skills/related") {
    return {
      total: 2,
      skills: [
        { skill_id: "pytorch", display: "PyTorch", count: 2, pct: 100, base_pct: 67 },
        { skill_id: "docker", display: "Docker", count: 1, pct: 50, base_pct: 33 },
      ],
    };
  }
  if (pathname === "/api/skills/together") {
    const base = buildSkillsResponse(searchParams);
    return {
      total: base.total,
      skills: base.skills,
      together: {
        python: { pytorch: 2, rag: 1, docker: 1, sql: 1 },
        pytorch: { python: 2, rag: 1, docker: 1 },
      },
    };
  }
  if (pathname === "/api/skills/rising") {
    return {
      status: "ok",
      current: { open_jobs: 2 },
      previous: { open_jobs: 2 },
      risers: [
        { skill_id: "rag", display: "RAG", current_share: 50, previous_share: 25, current_count: 1, previous_count: 1 },
      ],
      fallers: [],
    };
  }
  if (pathname === "/api/jobs/counts") {
    const jobs = filterJobs(searchParams);
    const total = jobs.length;
    return {
      total,
      unfiltered_total: FIXTURE_JOBS.length,
      options: {
        seniority: { junior: 0, mid: jobs.filter((j) => j.seniority === "mid").length, senior: jobs.filter((j) => j.seniority === "senior").length },
        german: { any: total, no: jobs.filter((j) => j.german !== "required").length, yes: jobs.filter((j) => j.german === "required").length },
        production: { any: total, yes: total, no: 0 },
        degree: { any: total, none: 1, bachelor: 1, master: 1, phd: 0 },
        window: { open: total, "30d": total, "90d": total, all: total },
      },
    };
  }
  if (pathname === "/api/jobs/places") {
    const byPlace = { Berlin: 2, Munich: 1 };
    return { total: FIXTURE_JOBS.length, by_place: byPlace };
  }
  if (pathname === "/api/jobs") {
    const jobs = filterJobs(searchParams);
    const byCity = {};
    for (const j of jobs) byCity[j.city] = (byCity[j.city] || 0) + 1;
    return {
      total: jobs.length,
      jobs,
      city_split: { by_city: byCity, in_several: 0 },
    };
  }
  if (pathname.startsWith("/api/jobs/") && method === "GET") {
    const id = Number(pathname.split("/").pop());
    const found = FIXTURE_JOBS.find((j) => j.id === id);
    if (found) return found;
    return { __status: 404, detail: "no such job" };
  }
  if (pathname === "/api/jobs/matching" && method === "POST") {
    return { ids: [], by_city: {} };
  }
  if (pathname === "/api/jobs/by-ids" && method === "POST") {
    return { jobs: [] };
  }
  return { __status: 404, detail: `unhandled fixture route: ${method} ${pathname}` };
}

async function mountOfflineApp(page) {
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.host !== "radar.test") {
      return route.abort();
    }
    if (url.pathname.startsWith("/api/")) {
      const payload = answerApi(url, req.method());
      const status = payload?.__status || 200;
      const body = payload?.__status ? { detail: payload.detail } : payload;
      return route.fulfill({ status, json: body });
    }
    let file = join(DIST, normalize(url.pathname));
    if (!file.startsWith(DIST) || !existsSync(file) || statSync(file).isDirectory()) {
      file = join(DIST, "index.html");
    }
    return route.fulfill({
      body: readFileSync(file),
      contentType: MIME_TYPES[extname(file)] || "application/octet-stream",
    });
  });
}

test.describe("Runtime UI verification (process/FEATURE_MAP.md)", () => {
  test("core flows render cleanly with zero pageerror or console.error", async ({ page }) => {
    mkdirSync(OUT, { recursive: true });

    const pageErrors = [];
    const consoleErrors = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await mountOfflineApp(page);

    // 1. Home view -> navigate to Berlin AI Engineer Jobs tab
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /Find the right job based on your skills/i })).toBeVisible();
    await expect(page.getByText(/Refreshed daily with AI, ML, and data roles across Europe and the US/i)).toBeVisible();
    await page.screenshot({ path: join(OUT, "01-home.png"), fullPage: false });

    await page.getByRole("button", { name: /Find jobs/i }).click();
    await expect(page).toHaveURL(/\/berlin\/ai-engineer$/);
    await expect(page.locator(".by-co", { hasText: "Nebula Labs" })).toBeVisible();
    await expect(page.locator(".by-co", { hasText: "Kestrel Robotics" })).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await page.screenshot({ path: join(OUT, "02-city-jobs.png"), fullPage: false });

    // 2. Search filtering updates the visible job rows
    const searchInput = page.locator(".tabs-tools input[type='search'], input[placeholder*='Search' i]").first();
    await expect(searchInput).toBeVisible();
    await searchInput.fill("Nebula");
    await expect(page.locator(".by-co", { hasText: "Nebula Labs" })).toBeVisible();
    await expect(page.locator(".by-co", { hasText: "Kestrel Robotics" })).toHaveCount(0);
    await page.screenshot({ path: join(OUT, "03-city-filtered.png"), fullPage: false });

    await searchInput.fill("");
    await expect(page.locator(".by-co", { hasText: "Kestrel Robotics" })).toBeVisible();

    // 3. Open a job in the detail pane
    await page.getByText("Applied ML Engineer").first().click();
    await expect(page).toHaveURL(/\/berlin\/ai-engineer\/jobs\/102$/);
    await expect(page.getByText(/Kestrel Robotics seeks an Applied ML Engineer/i)).toBeVisible();
    await page.screenshot({ path: join(OUT, "04-job-detail.png"), fullPage: false });

    // 4. Open Profile Drawer
    await page.getByRole("button", { name: "Your profile", exact: true }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.screenshot({ path: join(OUT, "05-profile-drawer.png"), fullPage: false });
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);

    // 5. Switch to Skill demand ("Market") tab
    await page.getByRole("link", { name: "Skill demand" }).click();
    await expect(page).toHaveURL(/\/berlin\/ai-engineer\/market$/);
    await expect(page.locator("#chart-title")).toBeVisible();
    await expect(page.getByRole("button", { name: "Required only" })).toBeVisible();
    await page.screenshot({ path: join(OUT, "06-skill-demand.png"), fullPage: false });

    // 6. Switch to Compare cities tab
    await page.getByRole("link", { name: "Compare cities" }).click();
    await expect(page).toHaveURL(/\/compare\//);
    await expect(page.locator("#chart-title")).toBeVisible();
    await page.screenshot({ path: join(OUT, "07-compare-cities.png"), fullPage: false });

    // 7. Connect your AI page
    await page.getByRole("link", { name: "Connect your AI" }).click();
    await expect(page).toHaveURL(/\/connect$/);
    await expect(page.getByRole("heading", { name: /Connect your assistant to Hiring Radar/i })).toBeVisible();
    await page.screenshot({ path: join(OUT, "08-connect-mcp.png"), fullPage: false });

    // 8. About the data page
    await page.goto("/about-the-data");
    await expect(page.getByRole("heading", { name: "About the data" })).toBeVisible();
    await page.screenshot({ path: join(OUT, "09-about-data.png"), fullPage: false });

    // Final invariants: zero Panel error boundaries, zero pageerror, zero console.error
    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(pageErrors, `Uncaught page errors: ${pageErrors.join("; ")}`).toEqual([]);
    expect(consoleErrors, `Console errors: ${consoleErrors.join("; ")}`).toEqual([]);
  });

  test("320px phone open job keeps Apply, Save, and Archive inside .pane at >=44px tall (HIR-1146)", async ({ browser }) => {
    mkdirSync(OUT, { recursive: true });
    const context = await browser.newContext({
      viewport: { width: 320, height: 568 },
      hasTouch: true,
      isMobile: true,
    });
    const page = await context.newPage();
    const pageErrors = [];
    const consoleErrors = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await mountOfflineApp(page);
    await page.goto("/berlin/ai-engineer/jobs/102");
    await expect(page.getByText(/Kestrel Robotics seeks an Applied ML Engineer/i)).toBeVisible();

    const pane = page.locator(".pane");
    const acts = page.locator(".pane-acts");
    const apply = page.locator(".pane-acts .btn.apply");
    const save = page.locator(".pane-acts .btn.save:not(.archive)");
    const archive = page.locator(".pane-acts .btn.save.archive");

    await expect(apply).toBeVisible();
    await expect(save).toBeVisible();
    await expect(archive).toBeVisible();

    const [paneBox, actsBox, applyBox, saveBox, archiveBox] = await Promise.all([
      pane.boundingBox(),
      acts.boundingBox(),
      apply.boundingBox(),
      save.boundingBox(),
      archive.boundingBox(),
    ]);

    expect(paneBox).not.toBeNull();
    expect(actsBox).not.toBeNull();
    expect(applyBox).not.toBeNull();
    expect(saveBox).not.toBeNull();
    expect(archiveBox).not.toBeNull();

    const paneRight = paneBox.x + paneBox.width;
    expect(actsBox.x + actsBox.width, "pane-acts right <= pane right").toBeLessThanOrEqual(paneRight + 0.5);
    for (const [label, box] of [["Apply", applyBox], ["Save", saveBox], ["Archive", archiveBox]]) {
      expect(box.x, `${label} left >= pane left`).toBeGreaterThanOrEqual(paneBox.x - 0.5);
      expect(box.x + box.width, `${label} right <= pane right`).toBeLessThanOrEqual(paneRight + 0.5);
      expect(box.height, `${label} height >= 44px`).toBeGreaterThanOrEqual(44);
    }

    // "Apply ↗" stays on a single line (no vertical wrap)
    const applyLineCount = await apply.evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return range.getClientRects().length;
    });
    expect(applyLineCount, "Apply ↗ stays on one line").toBe(1);

    await acts.scrollIntoViewIfNeeded();
    await page.screenshot({ path: join(OUT, "10-phone-320-job-detail.png"), fullPage: false });

    // Also verify 375px and 390px keep all three buttons on one row inside .pane.
    for (const vp of [{ width: 375, height: 667 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(vp);
      const [pBox, aBox, sBox, arBox] = await Promise.all([
        pane.boundingBox(),
        apply.boundingBox(),
        save.boundingBox(),
        archive.boundingBox(),
      ]);
      const pRight = pBox.x + pBox.width;
      expect(aBox.x + aBox.width).toBeLessThanOrEqual(pRight + 0.5);
      expect(sBox.x + sBox.width).toBeLessThanOrEqual(pRight + 0.5);
      expect(arBox.x + arBox.width).toBeLessThanOrEqual(pRight + 0.5);
      expect(Math.abs(aBox.y - arBox.y), `${vp.width}px keeps Apply and Archive on one row`).toBeLessThan(2);
    }

    await expect(page.getByRole("alert")).toHaveCount(0);
    expect(pageErrors, `Uncaught page errors: ${pageErrors.join("; ")}`).toEqual([]);
    expect(consoleErrors, `Console errors: ${consoleErrors.join("; ")}`).toEqual([]);
    await context.close();
  });
});

