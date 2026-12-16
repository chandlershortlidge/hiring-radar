// @vitest-environment jsdom
// HIR-884: the city list sorts its places by job count, and the counts arrive a moment
// after a filter change. A visitor who opened the list before they arrived saw it re-sort
// under them: with Hamburg highlighted (second in the fixed order), the counts landed,
// Munich moved into the second row, and Enter opened Munich.
//
// The rows keep the order they had when the list opened, and the highlight follows the
// place, not the row number. The next opening sorts by the new counts.
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import CityPicker from "./CityPicker.jsx";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const COUNTS = { Berlin: 40, Munich: 30, Frankfurt: 20, Hamburg: 10, "All of Germany": 90 };

let host, root, picked;
const draw = (counts) => act(() => root.render(
  <CityPicker value={null} counts={counts} recent={[]} onPick={(s) => picked.push(s)} onRequestCity={() => {}} />,
));
const germany = () => [...host.querySelectorAll(".pop-group")].find((g) => g.querySelector(".pop-head").textContent === "Germany");
const rows = () => [...germany().querySelectorAll(".pop-opt .nm")].map((n) => n.textContent.replace(" ✓", ""));
const highlighted = () => host.querySelector(".pop-opt.at .nm")?.textContent;
const key = (k) => act(() => host.querySelector(".pop-search input").dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })));
const toggle = () => act(() => host.querySelector(".qb-btn").click());

beforeEach(() => {
  picked = [];
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("the city list while its counts arrive", () => {
  it("keeps the highlighted city and the row order when the counts land", () => {
    draw(null);
    toggle();
    expect(rows()).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich", "All of Germany"]);
    key("ArrowDown");
    expect(highlighted()).toBe("Hamburg");

    draw(COUNTS);
    expect(rows()).toEqual(["Berlin", "Hamburg", "Frankfurt", "Munich", "All of Germany"]);
    expect(highlighted()).toBe("Hamburg");
    expect(germany().querySelector(".pop-opt .n").textContent).toBe("40");

    key("Enter");
    expect(picked).toEqual(["hamburg"]);
  });

  it("sorts by the new counts the next time it opens", () => {
    draw(null);
    toggle(); toggle();
    draw(COUNTS);
    toggle();
    expect(rows()).toEqual(["Berlin", "Munich", "Frankfurt", "Hamburg", "All of Germany"]);
  });
});
