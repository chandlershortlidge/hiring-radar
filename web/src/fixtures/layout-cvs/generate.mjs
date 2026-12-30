// Deterministic generator for adversarial PDF CV layout fixtures (HIR-1359).
// Run from repo root:
//   BENCH_CHROME=/usr/bin/google-chrome node web/src/fixtures/layout-cvs/generate.mjs
//
// No external URLs or web fonts are referenced; all styling uses system fonts so PDFs stay
// small, offline-safe, and reproducible. All people, emails, phones, and employers are made up.

import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const OUT_DIR = dirname(fileURLToPath(import.meta.url));
const BASE_CSS = `
  @page { size: A4; margin: 0; }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 0;
    font-family: "Liberation Sans", "DejaVu Sans", Helvetica, Arial, sans-serif;
    font-variant-ligatures: none;
    color: #1f242b;
    background: #ffffff;
    font-size: 9.5pt;
    line-height: 1.42;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  h1, h2, h3, p, ul { margin: 0; padding: 0; }
  ul { list-style: none; }
`;

function dotMeter(filled, total = 5) {
  const dots = [];
  for (let i = 0; i < total; i++) {
    dots.push(`<span class="dot ${i < filled ? "on" : ""}"></span>`);
  }
  return `<span class="meter" aria-hidden="true">${dots.join("")}</span>`;
}

function barMeter(pct) {
  return `<span class="bar-track" aria-hidden="true"><span class="bar-fill" style="width:${pct}%"></span></span>`;
}

// Trap 1: Single-column classic LaTeX / German Lebenslauf with right-aligned dates & locations.
// Includes short/medium bullets staying left of x=400 plus an unfinished M.Sc. with right-aligned
// "expected 2027" and a completed B.Sc. with right-aligned "2021 – 2024".
const singleColRightDates = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  ${BASE_CSS}
  body {
    font-family: "Liberation Serif", "DejaVu Serif", Georgia, serif;
    padding: 36pt 40pt;
    font-size: 9.6pt;
    line-height: 1.38;
  }
  header {
    border-bottom: 1.5pt solid #1f242b;
    padding-bottom: 10pt;
    margin-bottom: 14pt;
    text-align: center;
  }
  h1 { font-size: 20pt; }
  .subtitle { font-size: 11.5pt; font-weight: 700; margin-top: 2pt; color: #2b3a4a; }
  .contact { font-size: 8.8pt; color: #475467; margin-top: 4pt; }
  section { margin-bottom: 13pt; }
  h2 {
    font-size: 10pt;
    text-transform: uppercase;
    border-bottom: 0.8pt solid #98a2b3;
    padding-bottom: 2pt;
    margin-bottom: 7pt;
    color: #101828;
  }
  .entry { margin-bottom: 9pt; }
  .row {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 16pt;
  }
  .row .left { font-weight: 700; }
  .row .sub-left { font-style: italic; color: #344054; }
  .row .right {
    white-space: nowrap;
    text-align: right;
    font-size: 9pt;
    color: #344054;
  }
  ul.bullets { margin-top: 3pt; padding-left: 14pt; list-style: disc; }
  ul.bullets li { margin-bottom: 2.5pt; }
  .compact { margin-top: 2pt; }
  .compact p { margin-bottom: 2pt; }
</style>
</head>
<body>
  <header>
    <h1>Hannah Weber</h1>
    <div class="subtitle">AI Engineer</div>
    <div class="contact">Berlin, Germany · hannah.weber@example.invalid · +49 30 5550192 · github.example/hweber</div>
  </header>

  <section>
    <h2>EXPERIENCE</h2>
    <div class="entry">
      <div class="row">
        <span class="left">AI Engineer — Nordlicht Robotics GmbH</span>
        <span class="right">2022 – Present</span>
      </div>
      <div class="row">
        <span class="sub-left">Applied LLM &amp; Retrieval Systems</span>
        <span class="right">Berlin, Germany</span>
      </div>
      <ul class="bullets">
        <li>Built RAG services with Python, FastAPI, and PostgreSQL.</li>
        <li>Shipped LangGraph evaluation workflows for customer QA.</li>
        <li>Containerized inference APIs using Docker and Kubernetes.</li>
        <li>Ran A/B testing on retrieval prompts to lift answer accuracy.</li>
        <li>Coordinated with a Spanish logistics partner on rollout specs.</li>
        <li>Documented model monitoring dashboards for launch in spring 2027.</li>
      </ul>
    </div>

    <div class="entry">
      <div class="row">
        <span class="left">Data Scientist — Havel Analytics AG</span>
        <span class="right">2019 – 2022</span>
      </div>
      <div class="row">
        <span class="sub-left">Forecasting &amp; Experimentation</span>
        <span class="right">Munich, Germany</span>
      </div>
      <ul class="bullets">
        <li>Trained demand models in scikit-learn and PyTorch.</li>
        <li>Automated feature pipelines with SQL and Airflow.</li>
        <li>Cut batch scoring latency by 42% on AWS.</li>
        <li>Authored model cards for internal compliance reviews.</li>
      </ul>
    </div>
  </section>

  <section>
    <h2>EDUCATION</h2>
    <div class="entry">
      <div class="row">
        <span class="left">M.Sc. in Artificial Intelligence</span>
        <span class="right">2025 – expected 2027</span>
      </div>
      <div class="row">
        <span class="sub-left">TU Berlin — Part-time graduate studies</span>
        <span class="right">Berlin, Germany</span>
      </div>
      <div class="compact">
        <p>Focus on efficient Transformers and retrieval evaluation.</p>
      </div>
    </div>

    <div class="entry">
      <div class="row">
        <span class="left">B.Sc. in Computer Science</span>
        <span class="right">2021 – 2024</span>
      </div>
      <div class="row">
        <span class="sub-left">LMU Munich — Thesis on dense passage indexing</span>
        <span class="right">Munich, Germany</span>
      </div>
    </div>
  </section>

  <section>
    <h2>SKILLS</h2>
    <div class="compact">
      <p><strong>ML &amp; AI:</strong> Python, PyTorch, scikit-learn, Transformers, RAG, LangGraph, Vector Databases, Embeddings, Fine-tuning</p>
      <p><strong>Data &amp; Infra:</strong> SQL, PostgreSQL, Airflow, Docker, Kubernetes, AWS, FastAPI, Git, MLflow</p>
    </div>
  </section>

  <section>
    <h2>LANGUAGES</h2>
    <div class="compact">
      <p>English (fluent), German (B2), No French</p>
    </div>
  </section>
</body>
</html>`;

// Trap 2: Hybrid Canva layout — full-width top header banner above an interleaved two-column body.
// Row-by-row flex bands ensure Chromium emits left/right text items interleaved on matching Y rows
// so baseline pageText mixes LANGUAGES (dot meters, no text level words) and EDUCATION ("M.Sc.")
// directly with EXPERIENCE ("2022 – Present").
const hybridBannerTwoCol = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  ${BASE_CSS}
  .banner {
    background: #173047;
    color: #ffffff;
    padding: 24pt 32pt 20pt;
  }
  .banner h1 { font-size: 22pt; }
  .banner .role { font-size: 11.5pt; color: #b7d7f4; margin-top: 2pt; font-weight: 600; }
  .banner .contact { font-size: 8.8pt; color: #e2ecf5; margin-top: 8pt; }
  .grid-body {
    width: 100%;
    background: linear-gradient(to right, #f2f5f8 0%, #f2f5f8 33%, #dce4ec 33%, #dce4ec 33.2%, #ffffff 33.2%, #ffffff 100%);
    min-height: 700pt;
    padding-top: 14pt;
    padding-bottom: 18pt;
  }
  .band {
    display: flex;
    width: 100%;
    align-items: baseline;
  }
  .left-cell {
    width: 33%;
    flex: 0 0 33%;
    padding: 2.5pt 16pt 2.5pt 26pt;
    font-size: 8.7pt;
    line-height: 1.38;
  }
  .right-cell {
    width: 67%;
    flex: 0 0 67%;
    padding: 2.5pt 30pt 2.5pt 22pt;
    font-size: 9pt;
    line-height: 1.38;
  }
  .band.gap { margin-top: 14pt; }
  .band.small-gap { margin-top: 6pt; }
  .band.head .left-cell, .band.head .right-cell { padding-bottom: 5pt; }
  h2 {
    font-size: 9.2pt;
    text-transform: uppercase;
    color: #173047;
    border-bottom: 1.4pt solid #173047;
    padding-bottom: 2.5pt;
  }
  .skill-label { font-weight: 700; color: #334e68; }
  .lang-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .meter { display: inline-flex; gap: 3pt; }
  .dot { width: 6pt; height: 6pt; border-radius: 50%; background: #cbd5e1; display: inline-block; }
  .dot.on { background: #173047; }
  .edu-title { font-weight: 700; font-size: 9pt; color: #101828; }
  .edu-school { font-size: 8.5pt; color: #475467; }
  .job-title { font-weight: 700; font-size: 9.7pt; color: #101828; }
  .job-meta { font-size: 8.5pt; color: #486581; }
  .bullet { padding-left: 11pt; text-indent: -8pt; }
  .bullet::before { content: "• "; color: #173047; }
</style>
</head>
<body>
  <header class="banner">
    <h1>Nadia Klein</h1>
    <div class="role">AI Engineer</div>
    <div class="contact">Berlin, Germany &nbsp;|&nbsp; nadia.klein@example.invalid &nbsp;|&nbsp; +49 30 5550148 &nbsp;|&nbsp; portfolio.example/nklein</div>
  </header>

  <div class="grid-body">
    <div class="band head">
      <div class="left-cell"><h2>SKILLS</h2></div>
      <div class="right-cell"><h2>SUMMARY</h2></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="skill-label">Languages &amp; ML</span></div>
      <div class="right-cell">Applied AI builder focused on low-latency retrieval pipelines, document extraction,</div>
    </div>
    <div class="band">
      <div class="left-cell">Python, PyTorch, Hugging Face,</div>
      <div class="right-cell">and reliable model serving for European B2B software teams. Delivered production</div>
    </div>
    <div class="band">
      <div class="left-cell">Transformers, scikit-learn, NLP</div>
      <div class="right-cell">assistant features with strict latency budgets and reproducible evaluation suites.</div>
    </div>
    <div class="band small-gap">
      <div class="left-cell"><span class="skill-label">LLM Systems</span></div>
      <div class="right-cell"></div>
    </div>
    <div class="band">
      <div class="left-cell">RAG, LangChain, vLLM, Fine-tuning,</div>
      <div class="right-cell"></div>
    </div>
    <div class="band">
      <div class="left-cell">Embeddings, Vector Databases</div>
      <div class="right-cell"></div>
    </div>
    <div class="band small-gap">
      <div class="left-cell"><span class="skill-label">Platform</span></div>
      <div class="right-cell"></div>
    </div>
    <div class="band">
      <div class="left-cell">FastAPI, Docker, Kubernetes, AWS,</div>
      <div class="right-cell"></div>
    </div>
    <div class="band">
      <div class="left-cell">Terraform, Redis, Git</div>
      <div class="right-cell"></div>
    </div>

    <div class="band gap head">
      <div class="left-cell"><h2>EDUCATION</h2></div>
      <div class="right-cell"><h2>EXPERIENCE</h2></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="edu-title">M.Sc. in Computer Science</span></div>
      <div class="right-cell"><span class="job-title">AI Engineer · SpreeCloud GmbH</span></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="edu-school">TU Berlin (2021)</span></div>
      <div class="right-cell"><span class="job-meta">2022 – Present · Berlin, Germany</span></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="edu-school">Statistical NLP &amp; neural ranking</span></div>
      <div class="right-cell"><div class="bullet">Built multi-stage RAG search across 4M manuals using Vector Databases.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"></div>
      <div class="right-cell"><div class="bullet">Served quantized models with vLLM behind FastAPI on Kubernetes.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"></div>
      <div class="right-cell"><div class="bullet">Built LangChain workflows and automated prompt checks on AWS.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"></div>
      <div class="right-cell"><div class="bullet">Completed migration ahead of the Spring 2025 release milestone.</div></div>
    </div>

    <div class="band gap head">
      <div class="left-cell"><h2>LANGUAGES</h2></div>
      <div class="right-cell"><span class="job-title">Data Scientist · Elbe Digital Labs</span></div>
    </div>
    <div class="band">
      <div class="left-cell"><div class="lang-row"><span>English</span>${dotMeter(5)}</div></div>
      <div class="right-cell"><span class="job-meta">2019 – 2022 · Hamburg, Germany</span></div>
    </div>
    <div class="band">
      <div class="left-cell"><div class="lang-row"><span>German</span>${dotMeter(4)}</div></div>
      <div class="right-cell"><div class="bullet">Built churn classifiers using Python, scikit-learn, and XGBoost.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"><div class="lang-row"><span>Spanish</span>${dotMeter(3)}</div></div>
      <div class="right-cell"><div class="bullet">Partnered with analysts on A/B testing frameworks and metrics.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"><div class="lang-row"><span>No Italian</span>${dotMeter(0)}</div></div>
      <div class="right-cell"><div class="bullet">Maintained feature pipelines in SQL, PostgreSQL, and Docker.</div></div>
    </div>

    <div class="band gap head">
      <div class="left-cell"><h2>CERTIFICATIONS</h2></div>
      <div class="right-cell"><h2>PROJECTS</h2></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="edu-school">AWS Certified Cloud Practitioner</span></div>
      <div class="right-cell"><div class="bullet"><strong>DocuSlice:</strong> PDF table extractor built with Python, PyTorch, Transformers.</div></div>
    </div>
    <div class="band">
      <div class="left-cell"><span class="edu-school">Kubernetes Developer workshop</span></div>
      <div class="right-cell"><div class="bullet"><strong>PromptBench:</strong> Offline RAG grading harness with Terraform runners.</div></div>
    </div>
  </div>
</body>
</html>`;

// Trap 3a: German Lebenslauf / Canva two-column sidebar with interleaved Y rows.
// No top banner; row-by-row flex bands ensure Chromium emits left sidebar (~32%) and right
// main column (~68%) interleaved across matching Y coordinates.
const twoColSidebarInterleaved = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  ${BASE_CSS}
  .sheet {
    width: 100%;
    min-height: 841pt;
    background: linear-gradient(to right, #1f3338 0%, #1f3338 32%, #ffffff 32%, #ffffff 100%);
    padding-top: 24pt;
    padding-bottom: 24pt;
  }
  .band {
    display: flex;
    width: 100%;
    align-items: baseline;
  }
  .aside {
    width: 32%;
    flex: 0 0 32%;
    color: #f1f5f9;
    padding: 2.5pt 16pt 2.5pt 22pt;
    font-size: 8.6pt;
    line-height: 1.38;
  }
  .main {
    width: 68%;
    flex: 0 0 68%;
    color: #1f242b;
    padding: 2.5pt 28pt 2.5pt 22pt;
    font-size: 9pt;
    line-height: 1.38;
  }
  .band.gap { margin-top: 16pt; }
  .band.head .aside, .band.head .main { padding-bottom: 5pt; }
  h1 { font-size: 18pt; line-height: 1.15; color: #ffffff; }
  .role { font-size: 10.5pt; color: #8ad3c9; font-weight: 600; }
  .contact { font-size: 8.4pt; color: #cbd5e1; }
  .aside h2 {
    font-size: 8.8pt;
    text-transform: uppercase;
    color: #8ad3c9;
    border-bottom: 1pt solid #46666d;
    padding-bottom: 2.5pt;
  }
  .main h2 {
    font-size: 9.8pt;
    text-transform: uppercase;
    color: #1f3338;
    border-bottom: 1.4pt solid #1f3338;
    padding-bottom: 2.5pt;
  }
  .lang-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8pt;
    font-size: 8.9pt;
  }
  .bar-track {
    display: inline-block;
    width: 58pt;
    height: 4pt;
    background: #355056;
    border-radius: 2pt;
    overflow: hidden;
    flex-shrink: 0;
  }
  .bar-fill { display: block; height: 100%; background: #8ad3c9; }
  .skill-line { font-size: 8.5pt; color: #e2e8f0; }
  .job-title { font-weight: 700; font-size: 9.7pt; color: #101828; }
  .job-meta { font-size: 8.5pt; color: #475467; }
  .bullet { padding-left: 11pt; text-indent: -8pt; }
  .bullet::before { content: "• "; color: #1f3338; }
  .edu-title { font-weight: 700; font-size: 9.5pt; color: #101828; }
  .edu-meta { font-size: 8.6pt; color: #475467; }
</style>
</head>
<body>
  <div class="sheet">
    <div class="band head">
      <div class="aside"><h1>Jonas Richter</h1></div>
      <div class="main"><h2>BERUFSERFAHRUNG</h2></div>
    </div>
    <div class="band">
      <div class="aside"><span class="role">ML Engineer</span></div>
      <div class="main"><span class="job-title">ML Engineer · Isar Mobility GmbH</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="contact">München, Deutschland</span></div>
      <div class="main"><span class="job-meta">2022 – heute · München</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="contact">jonas.richter@example.invalid</span></div>
      <div class="main"><div class="bullet">Aufbau skalierbarer MLOps-Pipelines mit Airflow, MLflow und Kubernetes.</div></div>
    </div>
    <div class="band">
      <div class="aside"><span class="contact">+49 89 5550134</span></div>
      <div class="main"><div class="bullet">Deployment latenzkritischer PyTorch-Modelle per Ray und Docker auf AWS.</div></div>
    </div>
    <div class="band">
      <div class="aside"></div>
      <div class="main"><div class="bullet">Überwachung von Daten-Drift und Modellen mit Prometheus und Grafana.</div></div>
    </div>

    <div class="band gap head">
      <div class="aside"><h2>SPRACHKENNTNISSE</h2></div>
      <div class="main"><span class="job-title">Data Scientist · Donau Kreditbank</span></div>
    </div>
    <div class="band">
      <div class="aside"><div class="lang-item"><span>Deutsch</span>${barMeter(100)}</div></div>
      <div class="main"><span class="job-meta">2019 – 2022 · München</span></div>
    </div>
    <div class="band">
      <div class="aside"><div class="lang-item"><span>Englisch</span>${barMeter(90)}</div></div>
      <div class="main"><div class="bullet">Entwicklung von Risiko-Modellen mit Python, scikit-learn und XGBoost.</div></div>
    </div>
    <div class="band">
      <div class="aside"><div class="lang-item"><span>Spanisch</span>${barMeter(55)}</div></div>
      <div class="main"><div class="bullet">Datenaufbereitung mit SQL, PostgreSQL, Apache Spark und pandas.</div></div>
    </div>
    <div class="band">
      <div class="aside"><div class="lang-item"><span>kein Französisch</span>${barMeter(0)}</div></div>
      <div class="main"><div class="bullet">Begleitung beim Go-live automatisierter Scoring-Prozesse im Fachbereich.</div></div>
    </div>
    <div class="band">
      <div class="aside"></div>
      <div class="main"><div class="bullet">Konzeption von Feature Stores für zeitkritische Echtzeit-Abfragen.</div></div>
    </div>

    <div class="band gap head">
      <div class="aside"><h2>KENNTNISSE</h2></div>
      <div class="main"><h2>AUSBILDUNG</h2></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line"><strong>Sprachen:</strong> Python, SQL, Java</span></div>
      <div class="main"><span class="edu-title">M.Sc. Informatik, TU München (2020)</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line"><strong>ML &amp; Data:</strong> PyTorch, scikit-learn,</span></div>
      <div class="main"><span class="edu-meta">Schwerpunkt: Maschinelles Lernen und Verteilte Systeme</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line">XGBoost, pandas, NumPy, Apache Spark</span></div>
      <div class="main"></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line"><strong>MLOps:</strong> MLflow, Airflow, Docker,</span></div>
      <div class="main"><span class="edu-title">B.Sc. Wirtschaftsinformatik, FAU Erlangen (2018)</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line">Kubernetes, Ray, Kafka</span></div>
      <div class="main"><span class="edu-meta">Abschlussarbeit zu Anomalieerkennung in Zeitreihen</span></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line"><strong>Cloud:</strong> AWS, Terraform, Prometheus,</span></div>
      <div class="main"></div>
    </div>
    <div class="band">
      <div class="aside"><span class="skill-line">Grafana, PostgreSQL, Git</span></div>
      <div class="main"></div>
    </div>
  </div>
</body>
</html>`;

// Trap 3b: Two-column sidebar where the DOM (and PDF content stream) emits the ENTIRE
// right main column (<main>) BEFORE the left sidebar (<aside>) containing the name & role.
const twoColSidebarRightFirst = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  ${BASE_CSS}
  .layout {
    display: grid;
    grid-template-columns: 32% 68%;
    grid-template-rows: 841pt;
    width: 100%;
  }
  main {
    grid-column: 2;
    grid-row: 1;
    padding: 30pt 30pt 24pt 24pt;
    background: #ffffff;
  }
  aside {
    grid-column: 1;
    grid-row: 1;
    padding: 30pt 18pt 24pt 24pt;
    background: #f5f3ef;
    border-right: 1pt solid #e2ddd3;
  }
  h1 { font-size: 18pt; line-height: 1.15; color: #2d2926; }
  .role { font-size: 10.5pt; font-weight: 700; color: #8c4a27; margin-top: 4pt; }
  .contact { font-size: 8.4pt; color: #5c534a; margin-top: 10pt; line-height: 1.5; }
  aside h2 {
    font-size: 8.8pt;
    text-transform: uppercase;
    color: #8c4a27;
    border-bottom: 1pt solid #c9bfb0;
    padding-bottom: 3pt;
    margin: 18pt 0 8pt;
  }
  main h2 {
    font-size: 9.8pt;
    text-transform: uppercase;
    color: #2d2926;
    border-bottom: 1.5pt solid #8c4a27;
    padding-bottom: 3pt;
    margin: 0 0 8pt;
  }
  main section { margin-bottom: 16pt; }
  .lang-item { margin-bottom: 6.5pt; font-size: 8.9pt; color: #2d2926; }
  .bar-track {
    display: block;
    width: 100%;
    height: 4pt;
    background: #dfd7cb;
    margin-top: 2.5pt;
    border-radius: 2pt;
    overflow: hidden;
  }
  .bar-fill { display: block; height: 100%; background: #8c4a27; }
  .skill-group { font-size: 8.6pt; margin-bottom: 7pt; line-height: 1.45; }
  .job { margin-bottom: 12pt; }
  .job-title { font-weight: 700; font-size: 9.8pt; color: #2d2926; }
  .job-meta { font-size: 8.5pt; color: #6e6359; margin: 1pt 0 4pt; }
  ul.bullets { list-style: disc; padding-left: 13pt; font-size: 9pt; }
  ul.bullets li { margin-bottom: 3.5pt; }
  .edu-title { font-weight: 700; font-size: 9.5pt; }
  .edu-meta { font-size: 8.6pt; color: #5c534a; margin-top: 2pt; }
</style>
</head>
<body>
  <div class="layout">
    <main>
      <section>
        <h2>SUMMARY</h2>
        <p style="font-size:9.1pt;">
          Product-minded engineer specializing in retrieval systems, backend APIs, and
          production LLM features. Comfortable moving from architecture specs to monitored
          cloud deployments with clean observability and fast iteration loops.
        </p>
      </section>

      <section>
        <h2>EXPERIENCE</h2>
        <div class="job">
          <div class="job-title">Data Scientist · Neckar Health Systems</div>
          <div class="job-meta">2023 – Present · Stuttgart, Germany</div>
          <ul class="bullets">
            <li>Built clinical triage RAG assistants with Python, FastAPI, LangGraph, and PostgreSQL.</li>
            <li>Reduced hallucinations using citation checks, Embeddings, and structured Evaluation harnesses.</li>
            <li>Deployed containerized inference services with Docker, Kubernetes, and GCP.</li>
            <li>Shipped internal React review tools backed by TypeScript API clients.</li>
          </ul>
        </div>
        <div class="job">
          <div class="job-title">Backend Engineer · Alster Commerce GmbH</div>
          <div class="job-meta">2021 – 2023 · Hamburg, Germany</div>
          <ul class="bullets">
            <li>Engineered event-driven order microservices with Kafka, Redis, and SQL databases.</li>
            <li>Designed scalable system design docs for multi-region failover and observability.</li>
            <li>Automated CI checks and zero-downtime rollouts using Git and Terraform.</li>
            <li>Collaborated with search engineers on A/B testing for ranking tweaks.</li>
          </ul>
        </div>
      </section>

      <section>
        <h2>EDUCATION</h2>
        <div class="edu-title">B.Sc. in Mathematics, HU Berlin (2021)</div>
        <div class="edu-meta">Minor in Computer Science · Thesis on convex optimization</div>
      </section>
    </main>

    <aside>
      <h1>Miriam Hoffmann</h1>
      <div class="role">AI Engineer</div>
      <div class="contact">
        Berlin, Germany<br>
        miriam.hoffmann@example.invalid<br>
        +49 30 5550175
      </div>

      <h2>LANGUAGES</h2>
      <div class="lang-item">English${barMeter(100)}</div>
      <div class="lang-item">German${barMeter(85)}</div>
      <div class="lang-item">Italian${barMeter(50)}</div>
      <div class="lang-item">French: none${barMeter(0)}</div>

      <h2>SKILLS</h2>
      <div class="skill-group"><strong>AI &amp; Search:</strong> Python, RAG, LangGraph, Embeddings, Vector Databases, Evaluation, PyTorch</div>
      <div class="skill-group"><strong>Backend:</strong> FastAPI, TypeScript, React, PostgreSQL, SQL, Redis, Kafka</div>
      <div class="skill-group"><strong>Cloud &amp; Ops:</strong> Docker, Kubernetes, GCP, Terraform, Git</div>
    </aside>
  </div>
</body>
</html>`;

// Trap 4: Multi-page 2-col -> 1-col transition.
// Page 1: two-column CV (right-first DOM order) with sidebar Data Scientist + LANGUAGES + SKILLS
// and right column SUMMARY + EXPERIENCE filling page 1.
// Page 2: classic single-column with right-aligned dates on EXPERIENCE continued, PROJECTS, and EDUCATION.
const multipageTwoToOne = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  ${BASE_CSS}
  .page1 {
    display: grid;
    grid-template-columns: 32% 68%;
    grid-template-rows: 841pt;
    width: 100%;
    height: 841pt;
    overflow: hidden;
  }
  .p1-main {
    grid-column: 2;
    grid-row: 1;
    padding: 32pt 30pt 26pt 24pt;
    background: #ffffff;
  }
  .p1-aside {
    grid-column: 1;
    grid-row: 1;
    padding: 32pt 18pt 26pt 24pt;
    background: #eef2f7;
    border-right: 1pt solid #d2dbe6;
  }
  .p1-aside h1 { font-size: 18pt; line-height: 1.15; color: #16243b; }
  .p1-aside .role { font-size: 10.5pt; font-weight: 700; color: #2b547e; margin-top: 4pt; }
  .contact { font-size: 8.4pt; color: #4a5568; margin-top: 10pt; line-height: 1.5; }
  .p1-aside h2 {
    font-size: 8.8pt;
    text-transform: uppercase;
    color: #16243b;
    border-bottom: 1pt solid #a9b9cc;
    padding-bottom: 3pt;
    margin: 18pt 0 8pt;
  }
  .p1-main h2 {
    font-size: 9.8pt;
    text-transform: uppercase;
    color: #16243b;
    border-bottom: 1.5pt solid #2b547e;
    padding-bottom: 3pt;
    margin: 0 0 8pt;
  }
  .p1-main section { margin-bottom: 16pt; }
  .lang-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 5.5pt;
    font-size: 8.9pt;
  }
  .meter { display: inline-flex; gap: 3pt; }
  .dot { width: 6pt; height: 6pt; border-radius: 50%; background: #cbd5e1; display: inline-block; }
  .dot.on { background: #2b547e; }
  .skill-group { font-size: 8.6pt; margin-bottom: 7pt; line-height: 1.45; }
  .job { margin-bottom: 13pt; }
  .job-title { font-weight: 700; font-size: 9.7pt; color: #16243b; }
  .job-meta { font-size: 8.5pt; color: #4a5568; margin: 1pt 0 4pt; }
  ul.bullets { list-style: disc; padding-left: 13pt; font-size: 9pt; }
  ul.bullets li { margin-bottom: 4pt; }

  .page2 {
    break-before: page;
    page-break-before: always;
    padding: 36pt 40pt;
  }
  .page2-top {
    font-size: 8.5pt;
    color: #64748b;
    border-bottom: 0.8pt solid #cbd5e1;
    padding-bottom: 6pt;
    margin-bottom: 16pt;
    display: flex;
    justify-content: space-between;
  }
  .page2 section { margin-bottom: 18pt; }
  .page2 h2 {
    font-size: 10pt;
    text-transform: uppercase;
    color: #16243b;
    border-bottom: 1.3pt solid #2b547e;
    padding-bottom: 3pt;
    margin-bottom: 10pt;
  }
  .row {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 16pt;
  }
  .row .left { font-weight: 700; font-size: 9.7pt; color: #16243b; }
  .row .sub-left { font-style: italic; color: #475467; font-size: 9pt; }
  .row .right {
    white-space: nowrap;
    text-align: right;
    font-size: 9pt;
    color: #334155;
  }
</style>
</head>
<body>
  <div class="page1">
    <main class="p1-main">
      <section>
        <h2>SUMMARY</h2>
        <p style="font-size:9.1pt;">
          Quantitative researcher turned applied scientist focused on causal inference,
          demand forecasting, and reliable analytics platforms. Experienced turning messy
          operational logs into validated pricing and inventory models used across Europe.
        </p>
      </section>

      <section>
        <h2>EXPERIENCE</h2>
        <div class="job">
          <div class="job-title">Senior Data Scientist · RheinMarkt Logistics</div>
          <div class="job-meta">2022 – Present · Cologne, Germany</div>
          <ul class="bullets">
            <li>Owned probabilistic demand forecasting models in Python, XGBoost, and scikit-learn covering 18 warehouses.</li>
            <li>Built ELT transformation layers in dbt, BigQuery, and Airflow feeding executive forecasting dashboards.</li>
            <li>Designed multi-region A/B testing protocols for dynamic slot pricing and routing policies.</li>
            <li>Packaged scoring jobs in Docker with automated data quality checks and SQL lineage docs.</li>
            <li>Mentored three analysts on experimental power calculations, regression diagnostics, and clean Git workflows.</li>
            <li>Reduced weekly inventory stockouts by 14% while trimming safety-stock holding costs across peak quarters.</li>
          </ul>
        </div>
        <div class="job">
          <div class="job-title">Data Analyst · Weser Retail Group</div>
          <div class="job-meta">2021 – 2022 · Bremen, Germany</div>
          <ul class="bullets">
            <li>Constructed retention cohorts and LTV models using SQL, pandas, and NumPy.</li>
            <li>Automated weekly margin reporting with Airflow DAGs and Snowflake warehouse views.</li>
            <li>Partnered with merchandising teams to measure promotion lift via quasi-experimental designs.</li>
            <li>Documented KPI definitions across finance, logistics, and storefront analytics stakeholders.</li>
            <li>Migrated legacy spreadsheet macros to reproducible Python notebooks and Git-tracked scripts.</li>
          </ul>
        </div>
        <div class="job">
          <div class="job-title">Quantitative Research Fellow · Bayern Institute</div>
          <div class="job-meta">2020 – 2021 · Munich, Germany</div>
          <ul class="bullets">
            <li>Developed hierarchical Bayesian models for sparse regional sensor time series.</li>
            <li>Presented empirical calibration findings at internal seminars for industry sponsors.</li>
            <li>Published reproducible simulation benchmarks alongside clean Python reference packages.</li>
          </ul>
        </div>
      </section>
    </main>

    <aside class="p1-aside">
      <h1>Lukas Brenner</h1>
      <div class="role">Data Scientist</div>
      <div class="contact">
        Cologne, Germany<br>
        lukas.brenner@example.invalid<br>
        +49 221 5550163
      </div>

      <h2>LANGUAGES</h2>
      <div class="lang-row"><span>English</span>${dotMeter(5)}</div>
      <div class="lang-row"><span>German</span>${dotMeter(5)}</div>
      <div class="lang-row"><span>Dutch</span>${dotMeter(3)}</div>
      <div class="lang-row"><span>No Polish</span>${dotMeter(0)}</div>

      <h2>SKILLS</h2>
      <div class="skill-group"><strong>Modeling:</strong> Python, Statistics, scikit-learn, XGBoost, pandas, NumPy</div>
      <div class="skill-group"><strong>Data Stack:</strong> SQL, dbt, Airflow, BigQuery, Snowflake, DuckDB, Polars</div>
      <div class="skill-group"><strong>Tooling:</strong> Docker, Git, A/B testing</div>
    </aside>
  </div>

  <div class="page2">
    <div class="page2-top">
      <span>Lukas Brenner — Curriculum Vitae</span>
      <span>Page 2 of 2</span>
    </div>

    <section>
      <h2>EXPERIENCE</h2>
      <div class="job">
        <div class="row">
          <span class="left">Research Assistant — LMU Munich</span>
          <span class="right">2019 – 2021</span>
        </div>
        <div class="row">
          <span class="sub-left">Department of Statistics</span>
          <span class="right">Munich, Germany</span>
        </div>
        <ul class="bullets" style="margin-top:4pt;">
          <li>Taught graduate tutorials on statistical inference, regression, and experimental design.</li>
          <li>Maintained benchmark simulation suites using Python, NumPy, and Polars.</li>
          <li>Supported collaborative survey-weighting studies with municipal research offices.</li>
        </ul>
      </div>
    </section>

    <section>
      <h2>PROJECTS</h2>
      <div class="job">
        <div class="row">
          <span class="left">DuckBench — Columnar Feature Benchmark</span>
          <span class="right">2024</span>
        </div>
        <ul class="bullets" style="margin-top:4pt;">
          <li>Compared DuckDB, Polars, and pandas aggregations across 50M synthetic retail rows.</li>
          <li>Published reproducible SQL queries and memory profiles with Docker scripts.</li>
        </ul>
      </div>
      <div class="job">
        <div class="row">
          <span class="left">DemandCalib — Forecast Calibration Kit</span>
          <span class="right">2023</span>
        </div>
        <ul class="bullets" style="margin-top:4pt;">
          <li>Implemented quantile loss diagnostics and interval coverage checks for XGBoost ensembles.</li>
        </ul>
      </div>
    </section>

    <section>
      <h2>EDUCATION</h2>
      <div class="job">
        <div class="row">
          <span class="left">Ph.D. in Statistics</span>
          <span class="right">2015 – 2019</span>
        </div>
        <div class="row">
          <span class="sub-left">LMU Munich — Dissertation on high-dimensional covariance estimation</span>
          <span class="right">Munich, Germany</span>
        </div>
      </div>
      <div class="job">
        <div class="row">
          <span class="left">M.Sc. in Mathematics</span>
          <span class="right">2012 – 2015</span>
        </div>
        <div class="row">
          <span class="sub-left">University of Heidelberg — Probability and stochastic processes</span>
          <span class="right">Heidelberg, Germany</span>
        </div>
      </div>
    </section>
  </div>
</body>
</html>`;

const FIXTURES = [
  ["single-col-right-dates.pdf", singleColRightDates],
  ["hybrid-banner-two-col.pdf", hybridBannerTwoCol],
  ["two-col-sidebar-interleaved.pdf", twoColSidebarInterleaved],
  ["two-col-sidebar-right-first.pdf", twoColSidebarRightFirst],
  ["multipage-two-to-one.pdf", multipageTwoToOne],
];

async function main() {
  mkdirSync(OUT_DIR, { recursive: true });
  const browser = await chromium.launch({
    executablePath: process.env.BENCH_CHROME || undefined,
    headless: true,
  });
  try {
    for (const [filename, html] of FIXTURES) {
      const page = await browser.newPage();
      await page.setContent(html, { waitUntil: "load" });
      const outPath = join(OUT_DIR, filename);
      await page.pdf({
        path: outPath,
        format: "A4",
        printBackground: true,
        preferCSSPageSize: true,
      });
      await page.close();
      console.log(`wrote ${outPath}`);
    }
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
