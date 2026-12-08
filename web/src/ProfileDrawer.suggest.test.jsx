// @vitest-environment jsdom
// HIR-672: the suggested skills in the profile drawer's skills box, driven the way a visitor
// clicks, against a stand-in server for the pool and its pair counts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";
import { createRoot } from "react-dom/client";

let asked = [];
let together;   // what the stand-in server answers, or an Error to fail with
vi.mock("./api.js", () => ({
  api: {
    skills: () => Promise.resolve({ skills: [{ skill_id: "sql", display: "SQL", count: 9 }, { skill_id: "excel", display: "Excel", count: 7 }] }),
    skillsTogether: (f) => { asked.push(f); return together instanceof Error ? Promise.reject(together) : Promise.resolve(together); },
  },
  withRetry: (fn) => fn(),
}));
const { default: ProfileDrawer, FLASH_MS } = await import("./ProfileDrawer.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const SKILLS = ["python", "docker", "kubernetes", "aws", "pytorch", "sql", "spark", "rag", "langchain"];
const taxonomyList = SKILLS.map((id) => ({ id, display: id.toUpperCase() }));
// python is in the profile. Six skills are asked beside it; rag only ever beside docker.
const POOL = {
  total: 50,
  skills: [["sql", 30], ["docker", 25], ["aws", 22], ["kubernetes", 20], ["pytorch", 18], ["spark", 15], ["rag", 6]]
    .map(([skill_id, count]) => ({ skill_id, display: skill_id.toUpperCase(), count, pct: count * 2 })),
  together: {
    sql: { python: 2 }, docker: { python: 20 }, aws: { python: 15 }, kubernetes: { python: 12 },
    pytorch: { python: 10 }, spark: { python: 8 }, rag: { docker: 6 },
  },
};
const SAVED = { role: "ML engineer", seniority: ["mid"], languages: [], degree: "", degree_field: "", production: false, skills: ["python"] };

let box, root;
beforeEach(() => { asked = []; together = POOL; box = document.createElement("div"); document.body.append(box); root = createRoot(box); });
afterEach(() => { act(() => root.unmount()); box.remove(); vi.useRealTimers(); });

const open = async (props = {}) => {
  await act(async () => root.render(<ProfileDrawer onClose={() => {}} profile={SAVED} save={() => {}} taxonomyList={taxonomyList} {...props} />));
};
const row = () => [...box.querySelectorAll(".skillbox .chips.mine > button")];
const mine = () => [...box.querySelectorAll(".chip.have")].map((c) => c.textContent);
const suggested = () => [...box.querySelectorAll(".chip.suggest")].map((c) => c.textContent);

describe("the suggested skills", () => {
  it("sit between your skills and '+ Choose more' as outlined chips with a +, best first", async () => {
    await open({ cities: ["Munich"] });
    expect(asked).toEqual([{ cities: ["Munich"], seniorities: [], families: ["ml-engineer"], requirement: "required", window: "open" }]);
    expect(suggested()).toEqual(["+DOCKER", "+AWS", "+KUBERNETES", "+PYTORCH", "+SPARK", "+SQL"]);
    const classes = row().map((b) => b.className.split(" ")[0] === "chip-add" ? "add" : b.classList.contains("have") ? "mine" : "suggest");
    expect(classes).toEqual(["mine", "suggest", "suggest", "suggest", "suggest", "suggest", "suggest", "add"]);
  });

  it("are Berlin's away from a city page", async () => {
    await open();
    expect(asked[0].cities).toEqual(["Berlin"]);
  });

  it("on a tap: the skill joins yours at the end with a brief highlight, and the row refills", async () => {
    vi.useFakeTimers();
    await open();
    await act(async () => box.querySelector(".chip.suggest").click());   // DOCKER
    expect(mine()).toEqual(["✓PYTHON", "✓DOCKER"]);
    expect(box.querySelector(".chip.have.added").textContent).toBe("✓DOCKER");
    // The other five keep their places; rag, asked beside docker, comes in at the end, dashed.
    expect(suggested()).toEqual(["+AWS", "+KUBERNETES", "+PYTORCH", "+SPARK", "+SQL", "+RAG"]);
    expect([...box.querySelectorAll(".chip.suggest.fresh")].map((c) => c.textContent)).toEqual(["+RAG"]);
    expect(asked).toHaveLength(1);   // no request: the ranking is in the browser
    await act(async () => vi.advanceTimersByTime(FLASH_MS));
    expect(box.querySelector(".added, .fresh")).toBeNull();
  });

  it("keep four to six on the row as skills are added", async () => {
    await open();
    const counts = [suggested().length];
    while (box.querySelector(".chip.suggest")) {
      await act(async () => box.querySelector(".chip.suggest").click());
      counts.push(suggested().length);
    }
    // Seven in the pool: six until only four are left, then what remains.
    expect(counts).toEqual([6, 6, 5, 4, 3, 2, 1, 0]);
    expect(mine()).toHaveLength(1 + POOL.skills.length);
  });

  it("fall back to the market's most-asked skills when the request fails", async () => {
    together = new Error("down");
    await open();
    expect(suggested()).toEqual(["+SQL", "+Excel"]);
  });
});
