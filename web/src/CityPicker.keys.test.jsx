// @vitest-environment jsdom
// HIR-975: two faults in the city list.
// 1. The arrow keys moved the highlight but never scrolled the list, so from the ninth
//    press the highlighted city was out of sight while Enter still opened it.
// 2. Clicking outside closed the list but kept the typed text, so the next opening showed
//    only the places matching it. Escape and Close cleared it.
//
// jsdom lays nothing out, so the scroll is checked as the call that asks the browser to
// bring the row into view, made on the highlighted row and only for a keyboard move.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import CityPicker from "./CityPicker.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let host, root, scrolled;
const draw = () => act(() => root.render(
  <CityPicker value={null} counts={null} recent={[]} onPick={() => {}} onRequestCity={() => {}} />,
));
const input = () => host.querySelector(".pop-search input");
const key = (k) => act(() => input().dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })));
const toggle = () => act(() => host.querySelector(".qb-btn").click());
const type = (text) => act(() => {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  set.call(input(), text);
  input().dispatchEvent(new Event("input", { bubbles: true }));
});
const rowCount = () => host.querySelectorAll(".pop-opt").length;
const highlightedRow = () => host.querySelector(".pop-opt.at");

beforeEach(() => {
  scrolled = vi.fn(function () { return this; });
  Element.prototype.scrollIntoView = scrolled;
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
  draw();
});
afterEach(() => {
  act(() => root.unmount()); host.remove();
  delete Element.prototype.scrollIntoView;
});

describe("moving through the city list", () => {
  it("brings the highlighted city into view on every arrow-key press, to the end of the list and back", () => {
    toggle();
    const total = rowCount();
    expect(total).toBeGreaterThan(9);
    for (let i = 1; i < total; i++) {
      key("ArrowDown");
      const row = highlightedRow();
      expect(scrolled).toHaveBeenCalledTimes(i);
      expect(scrolled.mock.contexts[i - 1]).toBe(row);
      expect(scrolled.mock.calls[i - 1][0]).toEqual({ block: "nearest" });
    }
    // The last row is the one in view.
    expect(highlightedRow()).toBe([...host.querySelectorAll(".pop-opt")].at(-1));

    key("ArrowUp");
    expect(scrolled.mock.contexts.at(-1)).toBe(highlightedRow());
  });

  it("does not scroll when the mouse moves the highlight", () => {
    toggle();
    const rows = host.querySelectorAll(".pop-opt");
    act(() => {
      // React builds mouseenter from the mouseout of the row the pointer leaves.
      rows[0].dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: rows[5] }));
    });
    expect(highlightedRow()).toBe(rows[5]);
    expect(scrolled).not.toHaveBeenCalled();
  });
});

describe("closing the city list", () => {
  it("clicking outside forgets the typed text, the same as Escape", () => {
    toggle();
    const all = rowCount();
    type("ham");
    expect(rowCount()).toBeLessThan(all);

    act(() => document.body.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    expect(host.querySelector(".pop")).toBeNull();

    toggle();
    expect(input().value).toBe("");
    expect(rowCount()).toBe(all);
  });

  it("Escape still forgets it", () => {
    toggle();
    const all = rowCount();
    type("ham");
    key("Escape");
    toggle();
    expect(input().value).toBe("");
    expect(rowCount()).toBe(all);
  });
});
