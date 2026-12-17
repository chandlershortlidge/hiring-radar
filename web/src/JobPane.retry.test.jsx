// @vitest-environment jsdom
// HIR-851: when the opened job's detail failed to load, "Try again" only cleared the error
// and never asked the server again, so the pane sat on "Loading…" for good. Rendered for
// real: the first request fails, the second answers, and a click on Try again must show it.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { JobPane } from "./JobList.jsx";
import { api } from "./api.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const job = { id: 7, title: "Data Engineer", company: "Acme", city: "Berlin", status: "open",
  first_seen: "2026-11-20T08:00:00+00:00", sources: [], required_skills: [], nice_skills: [], skills: [],
  description_text: "The full posting text." };

let box, root;
beforeEach(() => { box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); vi.restoreAllMocks(); });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const tryAgain = () => [...box.querySelectorAll("button")].find((b) => b.textContent === "Try again");

describe("Try again on an opened job that failed to load", () => {
  it("asks the server again and shows the job when it answers", async () => {
    const calls = vi.spyOn(api, "job")
      .mockImplementationOnce(() => Promise.reject(new Error("502")))
      .mockImplementationOnce(() => Promise.resolve(job));
    await act(async () => root.render(<JobPane job={job} profile={null} taxonomy={{}} />));
    await flush();
    expect(tryAgain()).toBeDefined();

    await act(async () => tryAgain().click());
    await flush();

    expect(calls).toHaveBeenCalledTimes(2);
    expect(calls).toHaveBeenLastCalledWith(7);
    expect(tryAgain()).toBeUndefined();
    expect(box.textContent).not.toContain("Loading");
    expect(box.querySelector("pre.posting")?.textContent).toContain("The full posting text.");
  });

  it("offers Try again again when the second request fails too", async () => {
    const calls = vi.spyOn(api, "job").mockImplementation(() => Promise.reject(new Error("502")));
    await act(async () => root.render(<JobPane job={job} profile={null} taxonomy={{}} />));
    await flush();
    await act(async () => tryAgain().click());
    await flush();

    expect(calls).toHaveBeenCalledTimes(2);
    expect(tryAgain()).toBeDefined();
  });
});
