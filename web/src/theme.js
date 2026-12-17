// Dark mode (Chandler, 17 Dec). The theme lives on <html data-theme>; index.html sets it
// before the first paint. A visitor's own pick from the header button is remembered in
// this browser and wins over the system setting; with no pick, the site follows the system
// setting, also when it changes while the page is open.
const KEY = "hr-theme";

export const currentTheme = () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

export function savedTheme() {
  try { const t = localStorage.getItem(KEY); return t === "dark" || t === "light" ? t : null; } catch { return null; }
}

export function applyTheme(theme, { remember = true } = {}) {
  document.documentElement.dataset.theme = theme;
  if (remember) try { localStorage.setItem(KEY, theme); } catch { /* private mode: this visit only */ }
}

// Follow the system setting until the visitor picks; returns the unsubscribe.
export function followSystem(onChange) {
  if (!window.matchMedia) return () => {};
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const on = (e) => { if (savedTheme()) return; const t = e.matches ? "dark" : "light"; applyTheme(t, { remember: false }); onChange(t); };
  mq.addEventListener("change", on);
  return () => mq.removeEventListener("change", on);
}
