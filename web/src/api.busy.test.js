// HIR-801: a read the server answers "busy, try again" (503) is asked once more after the
// wait the server names, capped at BUSY_WAIT_MAX_MS; a write is never repeated.
//
// Covers: one retry on a busy read, the error after a second busy answer, the wait's cap,
// that a POST is not repeated, and that the archived-jobs check (a read sent as a POST,
// HIR-972) is. Does NOT cover: the server's limit (tests/test_busy.py).
import { afterEach, describe, expect, it, vi } from "vitest";
import { BUSY_WAIT_MAX_MS, api, call } from "./api.js";

const answer = (status, body = {}, headers = {}) => ({
  status,
  ok: status >= 200 && status < 300,
  statusText: String(status),
  headers: new Headers(headers),
  json: async () => body,
});

afterEach(() => vi.unstubAllGlobals());

describe("a busy answer", () => {
  it("is asked once more after the server's wait, and the second answer is used", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(answer(503, { detail: "busy" }, { "retry-after": "1" }))
      .mockResolvedValueOnce(answer(200, { jobs: 3 }));
    vi.stubGlobal("fetch", fetch);
    const waits = [];
    expect(await call("/api/stats", undefined, async (ms) => waits.push(ms))).toEqual({ jobs: 3 });
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(waits).toHaveLength(1);
    expect(waits[0]).toBeGreaterThanOrEqual(500);
    expect(waits[0]).toBeLessThanOrEqual(1000);
  });

  it("is an error when the second answer is busy too", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(answer(503, { detail: "busy" })));
    await expect(call("/api/stats", undefined, async () => {})).rejects.toMatchObject({ status: 503 });
  });

  it("never waits longer than the cap, whatever the server asks", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(answer(503, {}, { "retry-after": "60" }))
      .mockResolvedValueOnce(answer(200, {})));
    const waits = [];
    await call("/api/skills", undefined, async (ms) => waits.push(ms));
    expect(waits[0]).toBeLessThanOrEqual(BUSY_WAIT_MAX_MS);
  });

  it("on a write is not repeated", async () => {
    const fetch = vi.fn().mockResolvedValue(answer(503, { detail: "busy" }));
    vi.stubGlobal("fetch", fetch);
    await expect(call("/api/jobs/1/flag", { method: "POST" }, async () => {})).rejects.toMatchObject({ status: 503 });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("on the archived-jobs check is asked once more, so archived jobs still leave the count", async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(answer(503, { detail: "busy" }, { "retry-after": "1" }))
      .mockResolvedValueOnce(answer(200, { job_ids: [77] }));
    vi.stubGlobal("fetch", fetch);
    vi.stubGlobal("setTimeout", (fn) => { fn(); return 0; });
    expect(await api.jobsMatching({ cities: ["Berlin"] }, [77])).toEqual({ job_ids: [77] });
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch.mock.calls[1][0]).toMatch(/^\/api\/jobs\/matching\?/);
    expect(fetch.mock.calls[1][1].method).toBe("POST");
  });
});
