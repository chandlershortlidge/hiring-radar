// The places the site points at connecting an assistant to it (HIR-285, HIR-339): a
// coral-outlined pill in the header on every page, and a small plum strip, under the hero
// on the home page and on top of the jobs list on a city page. Chandler asked for it to be
// highlighted and rejected a full-width band as "very distracting". Both lead to the
// connect page at /connect.
//
// The connect page (HIR-339, Chandler's 23 Nov scope note): one click for Claude, through
// Anthropic's install link that opens the "Add custom connector" dialog with our name and
// address filled in; for ChatGPT, Gemini and Grok, which have no such link, a copy button for
// the address and three short steps. Named "Connect MCP", not after one assistant (HIR-556):
// the sections are in alphabetical order so no provider is favoured.
import { useState } from "react";
import { Ext } from "./icons.jsx";

// The live address, not this page's origin: a local or preview copy of the site has no
// connection an assistant's servers could reach.
export const MCP_URL = "https://hiringradar.app/mcp";
export const CONNECTOR_NAME = "hiring-radar";
// Anthropic's documented install link (claude.com/docs/connectors/building/directory-vs-custom).
// Each assistant's own instructions, linked under its steps (HIR-556).
export const PROVIDER_DOCS = {
  ChatGPT: "https://help.openai.com/en/articles/12584461-developer-mode-and-full-mcp-connectors-in-chatgpt",
  Claude: "https://claude.com/docs/connectors/building/directory-vs-custom",
  Gemini: "https://developers.google.com/connected-apps/mcp/dev-mode/usage",
  Grok: "https://docs.grok.com/grok/connectors",
};

function Docs({ name }) {
  return <p className="dim"><a href={PROVIDER_DOCS[name]} target="_blank" rel="noopener noreferrer">{name}'s own instructions <Ext /></a></p>;
}

export const CLAUDE_INSTALL_URL = "https://claude.ai/customize/connectors?modal=add-custom-connector"
  + `&connectorName=${encodeURIComponent(CONNECTOR_NAME)}&connectorUrl=${encodeURIComponent(MCP_URL)}`;

// A plain link to /connect, so it works with no script and opens in a new tab; a normal
// click is handed to the app so the page opens without a reload.
const follow = (onOpen) => (e) => {
  if (!onOpen || e.metaKey || e.ctrlKey || e.shiftKey || e.button > 0) return;
  e.preventDefault();
  onOpen();
};

export function ConnectPill({ onOpen }) {
  return <a className="pill connect" href="/connect" onClick={follow(onOpen)}>Connect MCP</a>;
}

export function ConnectStrip({ onOpen }) {
  return (
    <aside className="mcp" aria-label="Connect MCP">
      <span><span className="mcp-tag">MCP</span>Connect your AI assistant to this job board.</span>
      <a className="mcp-go" href="/connect" onClick={follow(onOpen)}>Connect</a>
    </aside>
  );
}

function CopyAddress() {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(MCP_URL); setCopied(true); setTimeout(() => setCopied(false), 2000); }
    catch { setCopied(false); }
  };
  return (
    <span className="connect-url">
      <code>{MCP_URL}</code>
      <button type="button" className="btn" onClick={copy}>{copied ? "Copied" : "Copy address"}</button>
    </span>
  );
}

export function ConnectPage({ onBack }) {
  const back = (e) => { e.preventDefault(); onBack(); };
  return (
    <main className="main page connect-page">
      <a href="/" onClick={back}>← Back</a>
      <section className="card" aria-labelledby="connect-title">
        <h1 id="connect-title">Connect your assistant to hiring-radar</h1>
        <p>hiring-radar is an MCP server: any assistant that supports MCP can use it, including
          ChatGPT, Claude, Gemini and Grok.</p>
        <p>Ask your assistant about the jobs and skills on this board: what a city asks for, which
          skills are rising, which jobs fit your profile. It reads the board; it cannot change anything.</p>

        <h2>ChatGPT</h2>
        <p>On plans that support custom MCP servers:</p>
        <CopyAddress />
        <ol>
          <li>On chatgpt.com, open Plugins, click +, then Add custom MCP server.</li>
          <li>Paste the address and choose No authentication.</li>
          <li>Click Create.</li>
        </ol>
        <Docs name="ChatGPT" />

        <h2>Claude</h2>
        <p>One click opens Claude's "Add custom connector" window with hiring-radar filled in. Then click Add.</p>
        <p><a className="btn primary" href={CLAUDE_INSTALL_URL} target="_blank" rel="noopener noreferrer" data-connect="claude">
          Add to Claude <Ext /></a></p>
        <p className="dim">The free plan allows one custom connector.</p>
        <Docs name="Claude" />

        <h2>Gemini</h2>
        <CopyAddress />
        <ol>
          <li>On gemini.google.com, open Settings, then Developer Mode.</li>
          <li>In Choose an app, click Create new and paste the address as the MCP Server URL.</li>
          <li>Accept the notice, click Connect, name it hiring-radar, then click Connect again.</li>
        </ol>
        <p className="dim">Google calls this a developer mode, meant for trying out MCP servers.</p>
        <Docs name="Gemini" />

        <h2>Grok</h2>
        <CopyAddress />
        <ol>
          <li>On grok.com, open Connectors.</li>
          <li>Click New Connector, then Custom.</li>
          <li>Paste the address and add it.</li>
        </ol>
        <Docs name="Grok" />
      </section>
    </main>
  );
}
