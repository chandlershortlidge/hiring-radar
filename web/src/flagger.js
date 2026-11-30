// Who sees the "doesn't belong here" button (HIR-519). The site is open for reading, but
// flagging is Chandler's: the web server asks for the password on every flag request. So
// the button is hidden from visitors and shown only in a browser where the admin page has
// loaded, which proves the password was given there. The admin page sets
// this key; nothing else does. It decides only what is shown: the server still refuses a
// flag without the password.
export const FLAGGER_KEY = "hiring-radar:flagger";   // FLAGGER_KEY in the server's admin module

export function canFlag(storage = globalThis.localStorage) {
  try {
    return storage?.getItem(FLAGGER_KEY) === "1";
  } catch {
    return false;   // storage switched off or blocked: a visitor, as far as we can tell
  }
}
