import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { startErrorReports } from "./errorReports.js";
// The two typefaces ship with the site instead of loading from Google Fonts, so a visit
// sends nobody's IP address to Google (HIR-641). Same weights the page used from Google.
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "@fontsource/ibm-plex-mono/600.css";
import "./styles.css";

// Before the first render, so an error while the page starts up is recorded too (HIR-259).
startErrorReports();

createRoot(document.getElementById("root")).render(<React.StrictMode><App /></React.StrictMode>);
