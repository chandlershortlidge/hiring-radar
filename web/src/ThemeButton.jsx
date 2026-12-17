import { useEffect, useState } from "react";
import { applyTheme, currentTheme, followSystem } from "./theme.js";

// The header's light/dark switch (17 Dec). It shows what a click turns on: a moon in light
// mode, a sun in dark mode. Server rendering has no document, so it starts on light there.
export default function ThemeButton() {
  const [theme, setTheme] = useState(() => (typeof document === "undefined" ? "light" : currentTheme()));
  useEffect(() => followSystem(setTheme), []);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className="theme-btn" aria-label={next === "dark" ? "Dark mode" : "Light mode"} title={next === "dark" ? "Dark mode" : "Light mode"}
      onClick={() => { applyTheme(next); setTheme(next); }}>
      {next === "dark"
        ? <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" /></svg>
        : <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" /></svg>}
    </button>
  );
}
