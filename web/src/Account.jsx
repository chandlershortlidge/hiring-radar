// What a visitor sees of accounts (HIR-563): the header's Sign in button or account menu,
// the sign-in panel, the note after the first sign-in, and the Account page at /account.
//
// Does: draw what useAccount (account.js) reports, and send the person to sign in, sign
// out (here or on every device), download their data or delete their account.
// Does NOT: keep any state about the account beyond what is on screen (account.js does),
// or show anything at all while accounts are switched off: every piece here draws nothing
// then, so the page looks exactly as it did before accounts.
//
// The ways in: Google and GitHub are plain links (the server sends the browser on to them
// and back); the emailed link is a form. Only the ways the server reports set up are shown.
import { useEffect, useRef, useState } from "react";
import Drawer from "./Drawer.jsx";
import { METHOD_NAMES } from "./account.js";
import { accountApi } from "./accountSync.js";
import { Check, X } from "./icons.jsx";

export const SIGN_IN_LINE = "Accounts are optional. Signing in keeps your profile and saved jobs on every device.";

// Where the person comes back to after signing in: the page they were on.
const here = () => window.location.pathname + window.location.search;

// The header: "Sign in" when signed out; the email's first letter in a round button when
// signed in, opening a small menu (Account, Sign out). `onAccountPage`: the Account page is
// the one open now.
export function AccountButton({ account, onSignIn, onOpenAccount, onAccountPage = false }) {
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!account.enabled) return null;
  if (!account.user) return <button type="button" className="pill signin" onClick={onSignIn}>Sign in</button>;
  const email = account.user.email;
  // A profile the account refused is only in this browser, and signing out deletes it: the
  // menu's Sign out then opens the Account page, which says so next to its own Sign out (HIR-1058).
  // On that page already, the warning is in view, so it signs out (HIR-1166).
  const signOut = () => {
    setOpen(false);
    if (account.profileRefused && !onAccountPage) onOpenAccount();
    else account.signOut().catch(() => {});
  };
  return (
    <div className="acct" ref={box}>
      <button type="button" className="avatar" aria-haspopup="menu" aria-expanded={open}
        aria-label={`Your account, ${email}`} onClick={() => setOpen((o) => !o)}>{email[0].toUpperCase()}</button>
      {open && (
        <div className="acct-menu" role="menu" aria-label="Your account">
          <p className="acct-email" title={email}>{email}</p>
          <a role="menuitem" href="/account" onClick={(e) => { e.preventDefault(); setOpen(false); onOpenAccount(); }}>Account</a>
          <button type="button" role="menuitem" onClick={signOut}>Sign out</button>
        </div>
      )}
    </div>
  );
}

// The sign-in panel: Google, GitHub, and an emailed link. After the link is sent it says
// to check the inbox.
export function SignInDrawer({ providers = {}, onClose }) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const next = encodeURIComponent(here());
  const send = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await accountApi.emailLink(email.trim(), here());
      setSent(email.trim());
    } catch (err) {
      setError(err.status === 422 ? "That doesn't look like an email address."
        : err.status === 429 ? "Too many sign-in links were asked for. Try again in an hour."
        : "The link could not be sent. Try again, or use another way in.");
    } finally {
      setBusy(false);
    }
  };
  const none = !providers.google && !providers.github && !providers.email;
  return (
    <Drawer title="Sign in" sub={SIGN_IN_LINE} onClose={onClose}>
      {none && <p className="dim">Signing in is not available right now.</p>}
      {(providers.google || providers.github) && (
        <div className="signin-ways">
          {providers.google && <a className="btn signin-way" href={`/api/auth/google?next=${next}`}>Continue with Google</a>}
          {providers.github && <a className="btn signin-way" href={`/api/auth/github?next=${next}`}>Continue with GitHub</a>}
        </div>
      )}
      {providers.email && (sent ? (
        <div className="signin-sent" role="status">
          <h3><Check /> Check your inbox</h3>
          <p>We sent a sign-in link to <b>{sent}</b>. It works once, for 15 minutes.</p>
          <button type="button" className="btn ghost" onClick={() => { setSent(null); setEmail(""); }}>Use a different email</button>
        </div>
      ) : (
        <form className="signin-email" onSubmit={send}>
          {(providers.google || providers.github) && <p className="signin-or"><span>or</span></p>}
          <label htmlFor="signin-email">Email</label>
          <input id="signin-email" type="email" autoComplete="email" required value={email}
            onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
          <button type="submit" className="btn primary" disabled={busy || !email.trim()}>Email me a sign-in link</button>
          {error && <p className="signin-error" role="alert">{error}</p>}
        </form>
      ))}
    </Drawer>
  );
}

// The note after the first sign-in on this browser, saying what moved into the account.
export function AccountNote({ text, onDismiss }) {
  if (!text) return null;
  return (
    <div className="acct-note" role="status"><div className="acct-note-in">
      <span><Check /> {text}</span>
      <button type="button" className="x" aria-label="Dismiss" onClick={onDismiss}><X size={16} /></button>
    </div></div>
  );
}

// Sign out on all devices pressed after this browser's sign-in ended (HIR-1168): nothing was
// signed out, so a lost phone is still signed in, and the visitor must know that.
const EVERYWHERE_ENDED = "Nothing was signed out, because you were already signed out on this device. Sign in, then press Sign out on all devices again.";

// The Account page: the email, the ways in used, Download my data, Sign out, Sign out on all
// devices (HIR-1031), and Delete my account (confirmed by typing DELETE).
export function AccountPage({ account, onBack, onSignIn }) {
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const back = (e) => { e.preventDefault(); onBack(); };
  // `ended`: what to say when the server refused because this browser's sign-in had already
  // ended (HIR-1168); without it, that refusal reads like any other failure.
  const run = (fn, failed, ended) => async () => {
    setBusy(true); setError(null);
    try { await fn(); onBack(); } catch (err) { setError(ended && err?.status === 401 ? ended : failed); } finally { setBusy(false); }
  };
  const user = account.user;
  // The account refused this browser's profile (HIR-1058): it is not in the account, and
  // signing out deletes the only copy, so the page says both.
  const refused = Boolean(account.profileRefused);
  return (
    <main className="main page account-page">
      <a href="/" onClick={back}>← Back</a>
      <section className="card" aria-labelledby="account-title">
        <h1 id="account-title">Your account</h1>
        {!account.state ? <p className="dim">Loading…</p>
          : !user ? <>
            <p>You are not signed in.</p>
            {account.enabled && <p><button type="button" className="btn primary" onClick={onSignIn}>Sign in</button></p>}
          </>
          : <>
            <dl className="acct-facts">
              <dt>Email</dt><dd>{user.email}</dd>
              <dt>Signed in with</dt><dd>{(user.methods || []).map((m) => METHOD_NAMES[m] || m).join(", ") || "—"}</dd>
            </dl>

            <h2>Your data</h2>
            {refused
              ? <p>Your saved jobs are kept in your account, so they are the same on every device you sign in on. Your profile could not be added to your account, so it is only in this browser.</p>
              : <p>Your profile and saved jobs are kept in your account, so they are the same on every device you sign in on.</p>}
            <p><a className="btn" href="/api/me/export" download>Download my data</a></p>

            <h2>Sign out</h2>
            {refused
              ? <p className="acct-warn">Signs you out on this device. Your saved jobs stay in your account and leave this browser. Your profile is only in this browser, so signing out, here or on all devices, deletes it.</p>
              : <p>Signs you out on this device. Your profile and saved jobs stay in your account and leave this browser.</p>}
            <p><button type="button" className="btn" disabled={busy} onClick={run(account.signOut, "Signing out did not work. Try again.")}>Sign out</button></p>
            <p>Lost a phone, or signed in on a computer that isn't yours? Sign out on every device at once, this one included.</p>
            <p><button type="button" className="btn" disabled={busy} onClick={run(account.signOutEverywhere, "Signing out on all devices did not work. Try again.", EVERYWHERE_ENDED)}>Sign out on all devices</button></p>

            <h2>Delete my account</h2>
            <p>Deletes your account, your profile and your saved jobs at once, and signs you out on every device. This cannot be undone.</p>
            <label htmlFor="acct-confirm">Type DELETE to confirm</label>
            <div className="acct-delete">
              <input id="acct-confirm" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" spellCheck={false} />
              <button type="button" className="btn danger" disabled={busy || confirm !== "DELETE"}
                onClick={run(account.deleteAccount, "Your account could not be deleted. Try again.")}>Delete my account</button>
            </div>
          </>}
        {error && <p className="signin-error" role="alert">{error}</p>}
      </section>
    </main>
  );
}
