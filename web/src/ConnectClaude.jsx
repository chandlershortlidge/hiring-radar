// The place the site points at connecting an assistant to it (HIR-285, HIR-339): a
// coral-outlined "Connect MCP" pill in the header on every page, leading to the connect
// page at /connect. The plum strip that also stood on top of a city page's job list went
// with HIR-627 (Chandler, 4 Dec: the header button already offers the connection).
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
export const CONNECTOR_NAME = "Hiring Radar";
// Anthropic's documented install link (claude.com/docs/connectors/building/directory-vs-custom).
// Each assistant's own instructions, linked under its steps (HIR-556).
export const PROVIDER_DOCS = {
  ChatGPT: "https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt",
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
  return <a className="pill connect" href="/connect" onClick={follow(onOpen)}>Connect your AI</a>;
}

function CopyAddress() {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(MCP_URL); setCopied(true); setTimeout(() => setCopied(false), 2000); } // guardrail: allow HR003: clipboard copied flash timer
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
        <h1 id="connect-title">Connect your assistant to Hiring Radar</h1>
        <p>Hiring Radar is an MCP server: any assistant that supports MCP can use it, including
          ChatGPT, Claude, Gemini and Grok.</p>
        <p>Ask your assistant about the jobs and skills on this board: what a city asks for, which
          skills are rising, which jobs fit your profile. It reads the board; it cannot change anything.</p>

        <h2>ChatGPT</h2>
        <p>On plans that support custom MCP servers (web only):</p>
        <CopyAddress />
        <ol>
          <li>On chatgpt.com, open Plugins, click +, then Add custom MCP server.</li>
          <li>Enter Hiring Radar as the Name, keep Connection on Server URL, and paste the address.</li>
          <li>Click Authentication (it defaults to OAuth) and choose No authentication from the dropdown.</li>
          <li>Tick "I understand and want to continue" and click Create as a plugin.</li>
          <li>Install the plugin, then type @Hiring Radar in a chat to use it.</li>
        </ol>
        <p className="dim">Leaving Authentication on OAuth fails with "Couldn't discover OAuth settings" because Hiring Radar needs no sign-in.</p>
        <Docs name="ChatGPT" />

        <h2>Claude</h2>
        <p>One click opens Claude's "Add custom connector" window with Hiring Radar filled in. Then click Add.</p>
        <p><a className="btn primary" href={CLAUDE_INSTALL_URL} target="_blank" rel="noopener noreferrer" data-connect="claude">
          Add to Claude <Ext /></a></p>
        <p className="dim">The free plan allows one custom connector.</p>
        <Docs name="Claude" />

        <h2>Gemini</h2>
        <CopyAddress />
        <ol>
          <li>On gemini.google.com, open Settings, then Developer Mode.</li>
          <li>In Choose an app, click Create new and paste the address as the MCP Server URL.</li>
          <li>Accept the notice, click Connect, name it Hiring Radar, then click Connect again.</li>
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
