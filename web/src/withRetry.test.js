import { describe, it, expect, vi } from "vitest";
import { withRetry } from "./api.js";

// 7 Dec: the job list stayed on "Loading jobs…" when its one request failed during a deploy.
describe("withRetry", () => {
  const sleep = vi.fn(() => Promise.resolve());
  it("returns the first answer that works", async () => {
    let n = 0;
    const fn = () => (++n < 3 ? Promise.reject(Object.assign(new Error("502"), { status: 502 })) : Promise.resolve("ok"));
    await expect(withRetry(fn, [1, 1], sleep)).resolves.toBe("ok");
    expect(n).toBe(3);
  });
  it("gives up after the last wait and throws", async () => {
    const fn = () => Promise.reject(Object.assign(new Error("502"), { status: 502 }));
    await expect(withRetry(fn, [1, 1], sleep)).rejects.toThrow("502");
  });
  it("does not retry a 4xx", async () => {
    let n = 0;
    const fn = () => { n++; return Promise.reject(Object.assign(new Error("400"), { status: 400 })); };
    await expect(withRetry(fn, [1, 1], sleep)).rejects.toThrow("400");
    expect(n).toBe(1);
  });
  it("retries a network failure, which has no status", async () => {
    let n = 0;
    const fn = () => (++n < 2 ? Promise.reject(new TypeError("Failed to fetch")) : Promise.resolve(1));
    await expect(withRetry(fn, [1], sleep)).resolves.toBe(1);
  });
});
