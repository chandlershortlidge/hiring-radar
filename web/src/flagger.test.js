// HIR-519: the flag button shows only where the admin page has been opened.
import { describe, it, expect } from "vitest";
import { canFlag, FLAGGER_KEY } from "./flagger.js";

const store = (v) => ({ getItem: (k) => (k === FLAGGER_KEY ? v : null) });

describe("who sees the flag button", () => {
  it("is nobody until the admin page has set the key", () => {
    expect(canFlag(store(null))).toBe(false);
    expect(canFlag(store("1"))).toBe(true);
  });

  it("is nobody when the browser has no storage or refuses it", () => {
    expect(canFlag(undefined)).toBe(false);
    expect(canFlag({ getItem() { throw new Error("blocked"); } })).toBe(false);
  });
});
