// The posting text's simple formatting marks, drawn instead of printed (HIR-632).
//
// Some sources store the posting with Markdown-style marks: "### What to Expect" (Tesla),
// "**Deine Benefits**" and "- " bullets (NTT DATA), "* " bullets (DKB). Printed as they
// are, the visitor reads the # and * characters. Three marks are drawn, nothing else:
//   - a line starting with 1–6 "#" and a space is a small heading;
//   - "**…**" on one line is bold;
//   - a line starting with "* " or "- " is a bullet; consecutive bullets are one list.
// Everything else stays plain text: a link "[x](url)", an image or an HTML tag in the
// posting shows as the characters it is. Every piece of text goes to React as a string,
// which escapes it, so nothing from the posting is ever parsed as HTML.
//
// The work is per paragraph, so "Read the rest" still counts paragraphs as before. A
// posting with none of the marks is not drawn here at all: Posting keeps its old plain
// block for it, so it looks exactly as it did.

const HEADING = /^\s{0,3}#{1,6}\s+(\S.*?)(?:\s+#+)?\s*$/;
const BULLET = /^\s*[*-]\s+(\S.*)$/;
const BOLD = /\*\*([^*\n]+?)\*\*/;
const BOLD_ALL = /\*\*([^*\n]+?)\*\*/g;

// Does any of these paragraphs hold a mark this file draws?
export const hasMarks = (paras) =>
  paras.some((p) => BOLD.test(p) || p.split("\n").some((l) => HEADING.test(l) || BULLET.test(l)));

// One paragraph as blocks: { type: "h", text }, { type: "ul", items: [text] } or
// { type: "p", text }, where a "p" is consecutive plain lines joined by "\n".
export function blocks(para) {
  const out = [];
  for (const line of para.split("\n")) {
    const h = HEADING.exec(line);
    const b = !h && BULLET.exec(line);
    const last = out[out.length - 1];
    if (h) out.push({ type: "h", text: h[1].trim() });
    else if (b && last?.type === "ul") last.items.push(b[1].trim());
    else if (b) out.push({ type: "ul", items: [b[1].trim()] });
    else if (last?.type === "p") last.text += `\n${line}`;
    else out.push({ type: "p", text: line });
  }
  return out;
}

// A line as runs of plain and bold text: [{ bold, text }]. An unpaired "**" stays as written.
export function runs(text) {
  const out = [];
  let at = 0;
  for (const m of text.matchAll(BOLD_ALL)) {
    if (m.index > at) out.push({ bold: false, text: text.slice(at, m.index) });
    out.push({ bold: true, text: m[1] });
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push({ bold: false, text: text.slice(at) });
  return out;
}

const Inline = ({ text }) => runs(text).map((r, i) => (r.bold ? <strong key={i}>{r.text}</strong> : r.text));

function Block({ b }) {
  if (b.type === "h") return <h5 className="posting-h"><Inline text={b.text} /></h5>;
  if (b.type === "ul") return <ul>{b.items.map((t, i) => <li key={i}><Inline text={t} /></li>)}</ul>;
  return <p><Inline text={b.text} /></p>;
}

// The shown paragraphs, drawn. Same box and type as the plain block, one blank line
// between paragraphs as before.
export function MarkedPosting({ paras }) {
  return (
    <div className="posting marked">
      {paras.map((p, i) => <div className="para" key={i}>{blocks(p).map((b, j) => <Block b={b} key={j} />)}</div>)}
    </div>
  );
}
