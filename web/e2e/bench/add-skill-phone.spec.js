// "Add skill" stays on a phone's screen (HIR-1160).
//
// HIR-872 moved the box left when it would run off the right edge, but in a real phone
// browser it still did: the box, laid out unshifted first, widened the page, and the width
// read afterwards was the wider page's. And it was placed only on opening, so after a pick
// (the box stays open) the new chip moved the button and the box kept its old place, off
// the right edge or, once the button wrapped to a new line, off the left edge.
//
// Does: in Chrome's phone mode at 320px and 390px, open the city's job list, open "Add
// skill" with no skill, pick skills by name one at a time with the box open, and check after
// each pick that the whole box is on screen; then close it and open it again with one skill
// and with several, and check it again.
// Does NOT: test a real iPhone or Android, or what the box lists.
import { expect, test } from "./bench.js";

// Picked in turn. The button follows the "Showing jobs requiring ..." line: at 390px, with
// Python alone it sits mid-row (where the box used to run about 200px off the right edge),
// and the second pick wraps it back to the left edge (where a stale shift would push the box
// off the left). At 320px it is on the left from the first pick; the run checks it there too.
const PICKS = ["Python", "Kubernetes", "Docker", "PyTorch", "TypeScript"];

for (const width of [320, 390]) {
  test.describe(`phone mode, ${width}px`, () => {
    test.use({ viewport: { width, height: 800 }, isMobile: true, hasTouch: true });

    test("the Add skill box stays on screen as skills are added and when reopened", async ({ page, problems }) => {
      await page.goto("/");
      await expect(page.locator(".hero .picker .qb-btn").first()).toBeVisible();
      await page.getByRole("button", { name: "View jobs →" }).tap();
      await expect(page).not.toHaveURL(/\/$/);
      await expect(page.locator(".jobs-head.city .chip-add")).toBeVisible();

      const chips = page.locator(".jobs-head.city .chip-filter");
      const addButton = page.locator(".jobs-head.city .chip-add");
      const onScreen = async (when) => {
        const pop = page.locator(".skill-pop");
        await expect(pop, `the box is open ${when}`).toBeVisible();
        const { left, right } = await pop.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return { left: r.left, right: r.right };
        });
        expect(left, `${when}: the box's left edge is off the screen`).toBeGreaterThanOrEqual(0);
        expect(right, `${when}: the box's right edge is past the ${width}px screen`).toBeLessThanOrEqual(width);
      };

      await addButton.tap();
      await onScreen("with no skill chosen");

      for (const [n, name] of PICKS.entries()) {
        await page.locator("#add-skill-q").fill(name);
        await expect(page.locator(".skill-pop .pop-row").first()).toBeVisible();
        await page.locator("#add-skill-q").press("Enter");
        await expect(chips).toHaveCount(n + 1);
        await onScreen(`after adding ${name} (skill ${n + 1})`);
        if (n === 0) {
          // reopened with one skill chosen
          await page.locator(".skill-pop .qdone").tap();
          await expect(page.locator(".skill-pop")).toHaveCount(0);
          await addButton.tap();
          await onScreen("reopened with one skill chosen");
        }
      }

      const lines = new Set(await chips.evaluateAll((cs) => cs.map((c) => Math.round(c.getBoundingClientRect().top))));
      expect(lines.size, "the picks wrapped the chips onto more than one line").toBeGreaterThanOrEqual(2);

      await page.locator(".skill-pop .qdone").tap();
      await expect(page.locator(".skill-pop")).toHaveCount(0);
      await addButton.tap();
      await onScreen(`reopened with ${PICKS.length} skills chosen`);
    });
  });
}
