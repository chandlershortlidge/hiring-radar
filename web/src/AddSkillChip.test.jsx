// @vitest-environment jsdom
// HIR-872: the "+ Add skill" popover's list shared a class name with the city picker's list,
// and the city picker's rule came later and won (420px tall, 6px padding instead of 260px
// and none). The popover was also a fixed 340px hung from the chip's left edge, so a chip in
// the middle of a phone-width row opened it past the right edge of the screen.
import { afterEach, describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import AddSkillChip, { popShift } from "./AddSkillChip.jsx";
import { look } from "./cssLooks.testutil.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const css = readFileSync(fileURLToPath(new URL("./styles.css", `file://${__filename}`)), "utf8");

describe("the popover's list keeps its own size", () => {
  it("is 260px tall at most with no padding, whatever the city picker's list sets", () => {
    // every rule that can reach the popover's <ul class="pop-list"> inside .skill-pop
    const list = look(css, [".pop-list", ".skill-pop .pop-list"]);
    expect(list["max-height"]).toBe("260px");
    expect(list.padding).toBe("0");
  });

  it("leaves the city picker's list as it was", () => {
    const city = look(css, [".pop-list"]);
    expect(city["max-height"]).toBe("420px");
    expect(city.padding).toBe("6px 0");
  });

  it("is never wider than the screen less its side margins", () => {
    expect(look(css, [".skill-pop"])["max-width"]).toBe("calc(100vw - 32px)");
  });
});

describe("where the popover opens", () => {
  it("does not move when it fits", () => {
    expect(popShift(16, 340, 1280)).toBe(0);
    expect(popShift(200, 340, 1280)).toBe(0);
  });

  it("moves left just enough to keep 16px clear of the right edge", () => {
    // 390px phone, chip 150px in, popover 340px: right edge would be at 490
    const shift = popShift(150, 340, 390);
    expect(150 + shift + 340).toBe(390 - 16);
  });

  it("never moves past the left margin", () => {
    // 358px popover (100vw - 32px) on a 390px phone, chip far right
    const shift = popShift(300, 358, 390);
    expect(300 + shift).toBe(16);
    expect(300 + shift + 358).toBeLessThanOrEqual(390 - 16);
  });
});

describe("the popover on a 390px phone", () => {
  let host, root;
  const realRect = Element.prototype.getBoundingClientRect;
  const realWidth = window.innerWidth;

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    Element.prototype.getBoundingClientRect = realRect;
    window.innerWidth = realWidth;
  });

  it("opens within the screen from a chip after some text", () => {
    window.innerWidth = 390;
    Element.prototype.getBoundingClientRect = function () {
      if (this.classList.contains("add-skill")) return { left: 180, right: 270, width: 90, top: 0, bottom: 26, height: 26 };
      if (this.classList.contains("skill-pop")) return { left: 180, right: 538, width: 358, top: 32, bottom: 400, height: 368 };
      return realRect.call(this);
    };
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    act(() => root.render(
      <AddSkillChip selected={[]} suggestions={[{ skill_id: "py", display: "Python" }]} taxonomy={[]} aliases={{}} onAdd={() => {}} />));
    act(() => host.querySelector(".chip-add").click());

    const pop = host.querySelector(".skill-pop");
    const left = 180 + parseFloat(pop.style.left || "0");
    expect(left).toBeGreaterThanOrEqual(16);
    expect(left + 358).toBeLessThanOrEqual(390 - 16);
  });
});

// HIR-1160: in a phone browser the unshifted popover widens the page, and window.innerWidth
// then reads the wider page (580 on a 390px screen in Chrome's phone mode); the root
// element's width stays the screen's. And a pick keeps the popover open while the new chip
// moves the button, so the position has to follow the button, not stay as it was on opening.
describe("the popover follows the screen and the button on a phone", () => {
  let host, root, chipLeft, POP;
  const realRect = Element.prototype.getBoundingClientRect;
  const realWidth = window.innerWidth;

  const draw = (selected) => (
    <AddSkillChip selected={selected} suggestions={[{ skill_id: "py", display: "Python" }, { skill_id: "go", display: "Go" }]}
      taxonomy={[]} aliases={{}} onAdd={() => {}} />);
  const span = () => {
    const left = chipLeft + parseFloat(host.querySelector(".skill-pop").style.left || "0");
    return [left, left + POP];
  };

  // the popover is 340px, or the screen less its 16px margins when that is narrower
  const open = (screen, page, left, selected = []) => {
    chipLeft = left;
    POP = Math.min(340, screen - 32);
    window.innerWidth = page;
    Object.defineProperty(document.documentElement, "clientWidth", { configurable: true, get: () => screen });
    Element.prototype.getBoundingClientRect = function () {
      if (this.classList.contains("add-skill")) return { left: chipLeft, right: chipLeft + 90, width: 90, top: 0, bottom: 26, height: 26 };
      if (this.classList.contains("skill-pop")) return { left: chipLeft, right: chipLeft + POP, width: POP, top: 32, bottom: 400, height: 368 };
      return realRect.call(this);
    };
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    act(() => root.render(draw(selected)));
    act(() => host.querySelector(".chip-add").click());
  };

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    Element.prototype.getBoundingClientRect = realRect;
    window.innerWidth = realWidth;
    delete document.documentElement.clientWidth;
  });

  it("measures the screen, not the page the popover has widened", () => {
    // the case found in Chrome: button at 256 with Python chosen, page read as 580 wide
    open(390, 580, 256, ["py"]);
    const [left, right] = span();
    expect(left).toBeGreaterThanOrEqual(16);
    expect(right).toBeLessThanOrEqual(390 - 16);
  });

  it("moves back right when a pick wraps the button to the start of the next line", () => {
    open(390, 390, 256, ["py"]);
    chipLeft = 33; // the new chip took the button's place; the button wrapped
    act(() => root.render(draw(["py", "go"])));
    const [left, right] = span();
    expect(left).toBeGreaterThanOrEqual(16);
    expect(right).toBeLessThanOrEqual(390 - 16);
    expect(host.querySelector(".skill-pop").style.left).toBe(""); // fits unshifted from 33
  });

  it("moves further left when a pick pushes the button along the row", () => {
    open(320, 320, 40);
    expect(span()[1]).toBeLessThanOrEqual(320 - 16);
    chipLeft = 120;
    act(() => root.render(draw(["py"])));
    const [left, right] = span();
    expect(left).toBeGreaterThanOrEqual(16);
    expect(right).toBeLessThanOrEqual(320 - 16);
  });
});

// HIR-1117: with "Required only" off, the suggestions count jobs that only list a skill as
// nice-to-have, so the heading must not say they require it.
describe("the suggestions heading follows Required only", () => {
  let host, root;
  afterEach(() => { act(() => root.unmount()); host.remove(); });

  const headingFor = (requirement) => {
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    act(() => root.render(
      <AddSkillChip selected={["py"]} suggestions={[{ skill_id: "sql", display: "SQL" }]} taxonomy={[]} aliases={{}}
        onAdd={() => {}} requirement={requirement} />));
    act(() => host.querySelector(".chip-add").click());
    return host.querySelector(".pop-note").textContent;
  };

  it("says list when Required only is off", () => {
    expect(headingFor("all")).toBe("Skills these jobs also list");
  });

  it("says require when Required only is on", () => {
    expect(headingFor("required")).toBe("Skills these jobs also require");
  });
});

// HIR-1069: the query row's filter menus got a Done button and, on a phone, a clear layer a
// tap outside lands on (HIR-797). "Add skill" had neither: a tap outside it closed it and
// also went on to the job row behind, opening that job or archiving it.
describe("closing the popover", () => {
  let host, root;
  afterEach(() => { act(() => root.unmount()); host.remove(); });

  const draw = () => {
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    act(() => root.render(
      <AddSkillChip selected={[]} suggestions={[{ skill_id: "py", display: "Python" }]} taxonomy={[]} aliases={{}} onAdd={() => {}} />));
    act(() => host.querySelector(".chip-add").click());
  };

  it("has a Done button that closes it and hands focus back to the chip", () => {
    draw();
    const done = [...host.querySelectorAll(".skill-pop button")].find((b) => b.textContent === "Done");
    expect(done).toBeTruthy();
    act(() => done.click());
    expect(host.querySelector(".skill-pop")).toBeNull();
    const chip = host.querySelector(".chip-add");
    expect(chip.getAttribute("aria-expanded")).toBe("false");
    expect(document.activeElement).toBe(chip);
  });

  it("closes on a tap on the layer outside it, and that tap reaches nothing behind", () => {
    let behind = 0;
    const row = document.createElement("button");
    row.addEventListener("click", () => { behind += 1; });
    document.body.append(row);
    draw();
    const back = host.querySelector(".skill-back");
    expect(back).not.toBeNull();
    act(() => {
      back.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
      back.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
    });
    expect(host.querySelector(".skill-pop")).toBeNull();
    expect(host.querySelector(".skill-back")).toBeNull();
    expect(behind).toBe(0);
    row.remove();
  });

  it("puts the layer over the page on a phone only, just under the popover", () => {
    expect(look(css, [".skill-back"]).display).toBe("none");
    const phone = css.slice(css.indexOf("@media (hover: none) { .qmenu-back"));
    const rule = phone.slice(0, phone.indexOf("}"));
    expect(rule).toContain(".skill-back");
    expect(rule).toMatch(/position: fixed; inset: 0; z-index: 29/);
    expect(look(css, [".skill-pop"])["z-index"]).toBe("30");
  });
});
