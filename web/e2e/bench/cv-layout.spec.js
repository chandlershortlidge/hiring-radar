// HIR-1359: Real browser E2E check for two-column PDF CV parsing in the Profile Drawer.
// Uploads two held-out adversarial PDFs from src/fixtures/layout-cvs/ through the file input,
// asserting that role, degree, languages, and key skills pre-fill cleanly with zero server
// upload and zero browser console/page errors.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "./bench.js";

const FIXTURES = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src", "fixtures", "layout-cvs");

function pdfFixture(filename) {
  return {
    name: filename,
    mimeType: "application/pdf",
    buffer: readFileSync(join(FIXTURES, filename)),
  };
}

async function openProfileDrawer(page) {
  await expect(page.locator("#jobs-title")).not.toHaveText(/Loading/);
  await expect(page.locator(".jobs .row, .jobs .empty").first()).toBeVisible();
  await page.getByRole("button", { name: "Your profile", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  return drawer;
}

test.describe("two-column PDF CV upload in the browser (HIR-1359)", () => {
  test("hybrid banner + two-column PDF fills role, degree, languages, and skills locally", async ({ page, problems }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await page.goto("/berlin");
    const drawer = await openProfileDrawer(page);

    const uploads = [];
    page.on("request", (req) => {
      if (req.method() !== "GET" && req.method() !== "HEAD") uploads.push(`${req.method()} ${req.url()}`);
    });

    await drawer.locator('input[type="file"]').setInputFiles(pdfFixture("hybrid-banner-two-col.pdf"));
    await expect(drawer.locator(".cv-line")).toContainText("CV read");
    await expect(drawer.locator(".cv-line")).toContainText("Master's");
    await expect(drawer.locator("#role")).toHaveValue("AI engineer");
    await expect(drawer.locator("#deg")).toHaveValue("master");
    await expect(drawer.locator("#dfield")).toHaveValue("Computer Science");
    await expect(drawer.locator(".chips.langs")).toContainText("English");
    await expect(drawer.locator(".chips.langs")).toContainText("German");
    await expect(drawer.locator(".chips.langs")).toContainText("Spanish");
    await expect(drawer.locator(".chips.langs")).not.toContainText("Italian");
    await expect(drawer.locator(".chips.mine")).toContainText("Python");
    await expect(drawer.locator(".chips.mine")).toContainText("PyTorch");
    await expect(drawer.locator(".chips.mine")).toContainText("RAG");
    await expect(drawer.locator(".chips.mine")).toContainText("LangChain");
    await expect(drawer.locator(".chips.mine")).toContainText("vLLM");
    await expect(drawer.locator(".chips.mine")).toContainText("Kubernetes");

    expect(uploads).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("right-column-before-left-column PDF fills role, degree, languages, and skills locally", async ({ page, problems }) => {
    const consoleErrors = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });

    await page.goto("/berlin");
    const drawer = await openProfileDrawer(page);

    const uploads = [];
    page.on("request", (req) => {
      if (req.method() !== "GET" && req.method() !== "HEAD") uploads.push(`${req.method()} ${req.url()}`);
    });

    await drawer.locator('input[type="file"]').setInputFiles(pdfFixture("two-col-sidebar-right-first.pdf"));
    await expect(drawer.locator(".cv-line")).toContainText("CV read");
    await expect(drawer.locator(".cv-line")).toContainText("Bachelor's");
    await expect(drawer.locator("#role")).toHaveValue("AI engineer");
    await expect(drawer.locator("#deg")).toHaveValue("bachelor");
    await expect(drawer.locator("#dfield")).toHaveValue("Mathematics");
    await expect(drawer.locator(".chips.langs")).toContainText("English");
    await expect(drawer.locator(".chips.langs")).toContainText("German");
    await expect(drawer.locator(".chips.langs")).toContainText("Italian");
    await expect(drawer.locator(".chips.langs")).not.toContainText("French");
    await expect(drawer.locator(".chips.mine")).toContainText("Python");
    await expect(drawer.locator(".chips.mine")).toContainText("PyTorch");
    await expect(drawer.locator(".chips.mine")).toContainText("FastAPI");
    await expect(drawer.locator(".chips.mine")).toContainText("LangGraph");
    await expect(drawer.locator(".chips.mine")).toContainText("React");
    await expect(drawer.locator(".chips.mine")).toContainText("TypeScript");

    expect(uploads).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });
});
