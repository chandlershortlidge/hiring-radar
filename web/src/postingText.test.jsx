// @vitest-environment jsdom
// HIR-632: the opened job's Description printed the stored text's formatting marks
// ("### Minimum qualifications:", "**Munich…**", lines starting "* "). Headings, bold and
// both bullet styles are drawn; links, images and HTML in the posting stay plain text; a
// posting with no marks is the same plain block as before.
import { describe, expect, it } from "vitest";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { Detail } from "./JobList.jsx";
import { blocks, hasMarks, runs } from "./postingText.jsx";

const job = (text) => ({ id: 1, title: "AI Engineer", company: "Acme", city: "Berlin", status: "open",
  first_seen: "2026-11-20T08:00:00+00:00", sources: [], required_skills: [], nice_skills: [], skills: [],
  description_text: text });
const html = (text) => { const j = job(text); return renderToStaticMarkup(createElement(Detail, { job: j, d: j, taxonomy: {} })); };
// The Description section only, so the rest of the pane cannot satisfy a check.
const posting = (text) => html(text).match(/<h4>Description<\/h4>(.*?)(?:<button|<\/div><div class="meta")/s)[1];

describe("the marks a posting is drawn with", () => {
  it("draws a # heading as a small heading, with no # left", () => {
    const out = posting("### Minimum qualifications:\nA degree.\n\nMore.");
    expect(out).toContain('<h5 class="posting-h">Minimum qualifications:</h5>');
    expect(out).not.toContain("#");
  });

  it("draws **…** as bold, with no * left", () => {
    const out = posting("**Munich, Germany; Berlin, Germany**\n\nApply now.");
    expect(out).toContain("<strong>Munich, Germany; Berlin, Germany</strong>");
    expect(out).not.toContain("*");
  });

  it("draws * bullets and - bullets as one list each", () => {
    expect(posting("Tasks\n* Build agents\n* Ship them")).toContain("<ul><li>Build agents</li><li>Ship them</li></ul>");
    expect(posting("Benefits\n- 30 days off\n- JobRad")).toContain("<ul><li>30 days off</li><li>JobRad</li></ul>");
  });

  it("draws bold inside a bullet and a heading", () => {
    expect(posting("- **Python** daily")).toContain("<li><strong>Python</strong> daily</li>");
    expect(posting("## **Benefits**")).toContain('<h5 class="posting-h"><strong>Benefits</strong></h5>');
  });

  it("shows a link, an image and an HTML tag as plain text", () => {
    const out = posting("- See [our site](https://x.example) ![logo](https://x.example/a.png)\n<b>Hi</b> <script>alert(1)</script>");
    expect(out).toContain("[our site](https://x.example)");
    expect(out).toContain("![logo](https://x.example/a.png)");
    expect(out).toContain("&lt;b&gt;Hi&lt;/b&gt; &lt;script&gt;alert(1)&lt;/script&gt;");
    expect(out).not.toMatch(/<a |<img|<b>|<script/);
  });

  it("leaves a lone * or a word-joined * alone", () => {
    expect(hasMarks(["Privatkund*innen and 5*3", "#LI-DS1", "**unclosed bold"])).toBe(false);
    expect(runs("a **b** c **d")).toEqual([{ bold: false, text: "a " }, { bold: true, text: "b" }, { bold: false, text: " c **d" }]);
  });

  it("keeps plain lines between marks as one block, line breaks kept", () => {
    expect(blocks("### Role\nLine one\nLine two\n- a\n- b\nAfter")).toEqual([
      { type: "h", text: "Role" }, { type: "p", text: "Line one\nLine two" },
      { type: "ul", items: ["a", "b"] }, { type: "p", text: "After" }]);
  });
});

describe("a posting with no marks", () => {
  it("is the same plain block as before", () => {
    expect(posting("First paragraph.\n\nSecond.")).toBe('<pre class="posting">First paragraph.\n\nSecond.</pre>');
  });
});

describe("Read the rest, on a drawn posting", () => {
  const text = "### One\nA\n\n- Two\n\n**Three**\n\nFour";
  it("still shows two paragraphs, then Read the rest", () => {
    const out = html(text);
    expect(out).toContain("<h5 class=\"posting-h\">One</h5>");
    expect(out).toContain("<li>Two</li>");
    expect(out).not.toContain("Three");
    expect(out).toContain(">Read the rest ▾</button>");
  });
  it("draws every paragraph once opened, and two again after Show less", () => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    const box = document.createElement("div"); document.body.append(box);
    const root = createRoot(box);
    const j = job(text);
    act(() => root.render(createElement(Detail, { job: j, d: j, taxonomy: {} })));
    const click = (w) => act(() => [...box.querySelectorAll("button")].find((b) => b.textContent.includes(w)).click());
    const paras = () => box.querySelectorAll(".posting.marked .para").length;
    expect(paras()).toBe(2);
    click("Read the rest");
    expect(paras()).toBe(4);
    expect(box.querySelector(".posting.marked strong").textContent).toBe("Three");
    expect(box.querySelector(".posting.marked").textContent).not.toMatch(/[#*]/);
    click("Show less");
    expect(paras()).toBe(2);
    act(() => root.unmount()); box.remove();
  });
});
