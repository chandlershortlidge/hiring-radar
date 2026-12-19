# How the site looks: the style rules (HIR-285)

Chandler chose this look from pictures: the colours on 14 Nov 2026, the layout on 17 Nov
2026 (direction A, "data first", plus the fit line from direction B). Every frontend
change follows these rules without asking. A change that needs to break one is a visual
direction call, and those are Chandler's (AGENTS.md "What Chandler is asked", item 3).

The values live once, as CSS variables at the top of `web/src/styles.css`. Use the
variable, never a hex code, in new CSS.

## Colour

**One set of colours, each named for its job** (HIR-736, approved by Chandler on the design
canvas on 9 Dec 2026: "much better"). It replaced two sets that had grown side by side
(two plums, two blacks, two peaches, two corals, two backgrounds) and the one-off colours
typed into the code. A rule asks for the job ("action", "quiet text"), never a colour
code; a test fails the build if a colour code appears anywhere else in the stylesheet.

**About 60 / 30 / 10.** 60%: white and light greys with a slight plum tint. 30%:
near-black, for text and data. 10%: plum, **only on things you can click**: main buttons,
links, the selected tab, selected chips and filters.

| Job | Variable | Hex | Used for |
|---|---|---|---|
| Page | `--page` | `#F7F6F7` | Behind everything; the opened job's pane |
| Card | `--card` | `#FFFFFF` | Cards, the header, the drawer, inputs, quiet buttons |
| Hover fill | `--fill-hover` | `#F7F6F7` | A row or a quiet button under the pointer |
| Pressed fill | `--fill-press` | `#ECE9EC` | A quiet button pressed; a selected chart row; the skills box on a job |
| Grid | `--grid` | `#ECE9EC` | Chart grid lines and bar tracks |
| Line | `--line` | `#E4E0E3` | Dividers, card edges |
| Strong line | `--line-strong` | `#D6D1D5` | Input and quiet-button edges, dashed "add" controls |
| Hover / pressed line | `--line-hover`, `--line-press` | `#9E959B`, `#645C62` | A quiet button's edge under the pointer, and pressed |
| Text | `--text` | `#221E21` | Titles and body (16:1 on white) |
| Quiet text | `--text-quiet` | `#645C62` | Labels, captions, disabled words (6.5:1 on white, 5.4:1 on the pressed fill) |
| Text on colour | `--text-inverse`, `--text-inverse-quiet` | `#FFFFFF`, `#ECE9EC` | On plum, on near-black, on the home photo |
| Action | `--action` | `#5E3A66` | Main buttons, links, the selected tab and chips (9.2:1 under white) |
| Action, hover / pressed | `--action-hover`, `--action-press` | `#4C2F53`, `#3A2440` | One and two steps darker |
| Action, soft | `--action-soft` | `#F6F0F7` | A secondary button's fill under the pointer |
| Selected | `--selected` | `#EDE3EF` | The opened job row; a secondary button pressed; a disabled main button |
| Action, muted | `--action-muted` | `#C4A8C8` | A disabled main button's edge |
| Focus | `--focus` | `#8A6392` | The keyboard-focus ring |
| Data | `--data` | `#221E21` | Chart bars, the first compared city, the open-job dot |
| Data, second / third | `--data-2`, `--data-3` | `#B8B1B6`, `#6E666C` | The second compared city; a third (no colour chosen, a middle grey until one is) |
| Missing / dimmed | `--data-gap`, `--data-dim` | `#B8B1B6`, `#E4E0E3` | A skill not yet in the profile; a bar outside the selection |
| Warning | `--warn` | `#D85A30` | Coral: the "German required" box on a job, and nothing else |
| Error | `--error` | `#B3261E` | Something failed, always with words (6.5:1 on white) |
| Highlight | `--highlight` | `#FCDEA6` | Butter: the New tag, open-job counts, the underline behind a marked word. Near-black text |
| Brand gradient | `--brand-gradient` | `#FCDEA6` → `#F89781` → `#6B4769` | One 4px line under the header. Kept as it is for now (not decided). Nowhere else |

The list also holds the shades for shadows and the home photo's dark overlay, and the skill
tree's three branch hues, which are not on any page. The match ring and the row's match
pill (a tiny copy of the ring, HIR-738) use only the data, line and text names above.

Rules that follow from the list:

- **Plum means "you can click this".** Bars, dots, headings, boxes and notes are grey or
  near-black. A new plum thing that cannot be clicked breaks this rule.
- **Coral is the warning, once.** Errors are red, with words. No coral or peach fills.
- **Text is at least 4.5:1 on its background,** disabled words included: a disabled
  control is drawn in quiet text and a grey fill, never faded with opacity.
- **Missing is a colour, not a pattern.** A skill the visitor does not have is light grey,
  solid. No hatching, no hollow outlines (both tried and rejected).
- **No new colours.** A new shade is added to the list with its job, or not at all.

Tried and rejected, so not to be proposed again: solid coral buttons; a darker coral edge
on bars; mustard `#F1AC34` for badges; coral bars for the second city; hollow bars for
missing skills; a full-width Connect-Claude band ("very distracting"); peach and coral
accents on buttons and pickers (too much colour, replaced 9 Dec 2026).

## Dark mode

Every page has a dark look (HIR-986, HIR-555). It is the same list of colour names with a
second set of values, so a rule written for light mode is already right in dark mode: never
write a colour for dark mode only.

- **Which look shows.** A first visit follows the device's light or dark setting. The round
  sun/moon button in the header switches it by hand; that choice is remembered in the
  visitor's browser and wins over the device. The look is chosen before the page draws, so
  a dark-mode visitor never sees a white flash. The Impressum and the privacy page, which
  the server draws itself, keep the visitor's pick too; the admin page follows the device
  only.
- **Same colours, turned for a dark ground.** Plum stays the action colour, lightened so it
  reads on dark (`#CDA8D5`). Things that were dark fills in light mode, the main buttons,
  the bars and the tooltip, turn light, and the words on them turn dark. Coral and the
  error red are lightened the same way.
- **What does not change.** The home photo and the white words on it, the butter New tag
  with its near-black words, and the brand gradient line keep their light-mode look.
- **Contrast.** The 4.5:1 rule above holds in both looks; a test measures each text colour
  on each fill in its written list of pairs, light and dark (web/src/contrast.test.js).
  The list is kept by hand: a new text colour or fill is only measured once it is added.
  The faint dash in an empty match ring (`--data-2`) is not in it yet: it fails the rule,
  and HIR-1113 covers it. In dark mode: body text 15:1 on a card, quiet text 7.6:1, links
  8.3:1, dark words on plum 8.3:1.
- **Checked by the robot visitor.** It walks the live site with the device set to light
  and again set to dark, and checks that the switch flips the page and a reload keeps it.

| Job | Variable | Dark hex |
|---|---|---|
| Page / card | `--page`, `--card` | `#151215`, `#1E1A1E` |
| Hover / pressed fill | `--fill-hover`, `--fill-press` | `#262126`, `#302A30` |
| Grid / line / strong line | `--grid`, `--line`, `--line-strong` | `#2C262C`, `#342E34`, `#4A424A` |
| Text / quiet text | `--text`, `--text-quiet` | `#F2EEF1`, `#B3A9B1` |
| Text on colour | `--text-inverse`, `--text-inverse-quiet` | `#1E1A1E`, `#4A424A` |
| Action, hover, pressed | `--action`, `--action-hover`, `--action-press` | `#CDA8D5`, `#DABBE0`, `#E6CEEA` |
| Action soft / selected / muted | `--action-soft`, `--selected`, `--action-muted` | `#2A2230`, `#3A2C3E`, `#6A5370` |
| Data, second, third | `--data`, `--data-2`, `--data-3` | `#E6DFE4`, `#6F676D`, `#A69DA3` |
| Missing / dimmed | `--data-gap`, `--data-dim` | `#5C545A`, `#342E34` |
| Warning / error | `--warn`, `--error` | `#EE8560`, `#F2877D` |

## Buttons and controls

Every button has five looks: normal, hover (one step darker), pressed (two steps darker),
keyboard focus (a 2px plum ring, 2px away, on every control) and disabled. There are four
kinds; a new button joins one of them, and a test checks each kind's hover differs from its
normal look and keeps its words at 4.5:1.

| Kind | Normal | Hover | Pressed | Disabled | Classes |
|---|---|---|---|---|---|
| Main: one per view (Show my jobs, Apply, Upload your CV, View jobs, Sign in) | Plum, white words | Plum one step darker | Two steps darker | Pale plum, quiet words | `.btn.primary`, `.btn.apply`, `.btn.cv-up`, `.btn.show-jobs`, `.qb-go`, `.avatar` |
| Secondary ("Show 15 more", "Add your profile") | White, plum edge and words | Faint plum fill, darker edge | Pale plum fill | White, grey edge, quiet words | `.btn`, `.btn.add-profile` |
| Quiet (Save, Connect MCP, the role and city pickers, header and filter pills) | White, grey edge, near-black words | Light grey fill, darker edge | Grey fill, darkest edge | Grey fill, quiet words | `.btn.save`, `.pill`, `.qb-btn`, `.fpill`, `.qchip`, `.btn.signin-way`, `.btn.danger` (red words) |
| Link | Plum, underlined | Near-black, thicker line | Darkest plum | Quiet words, no line | `a`, `.btn.ghost`, `.link-btn`, `.link`, `.link.more` |

Selected states of the quiet controls ("Required only" on, a filter set from the
profile, a chosen seniority) are solid plum with white words: they are things you can
click, and plum says so.

- Anything a finger presses on its own is 44px high: header pills, buttons, filter pills,
  pickers. Small controls inside a dense row (the star, the flag, a chip's remove button)
  may be smaller.
- Pills are fully rounded (radius = half the height). Buttons and inputs have a 6px
  radius, pickers 8px.

## Type

Two families, both already loaded: **IBM Plex Sans** for everything a person reads,
**IBM Plex Mono** for numbers, counts, the logo and small uppercase labels.

| Role | Size / line height | Weight | Notes |
|---|---|---|---|
| Home headline ("See what skills employers actually want.") | 46px / 1.12 (30px on a phone) | 700 | letter-spacing -0.02em; "actually" gets a butter underline |
| Card title (the chart's heading, a job's title on its page) | 21px (17px on a phone) | 600 | letter-spacing -0.01em |
| Section heading ("All 7 markets") | 18px | 600 | |
| Small card heading (jobs list, related skills) | 15–16px | 600 | |
| Body | 14px / 1.4 | 400 | |
| Secondary line, help text | 12.5–13px | 400 | secondary text colour |
| Numbers beside bars, badges | 12px mono | 500–600 | |
| Label above a block ("BERLIN · 271 OPEN JOBS") | 11.5–12px mono, uppercase | 400 | letter-spacing 0.06em, secondary text colour; class `.eyebrow` |

Nothing smaller than 10.5px. No third font family.

## Spacing and layout

- The page is one centred column, at most 1200px wide, with 24px at the sides (16px on a
  phone). The phone breakpoint is 720px.
- Spacing steps: 4, 8, 12, 16, 20, 24px. Cards sit 16px apart. A card's padding is
  20–24px (16px on a phone).
- **Home:** a white band holding the headline, the search box (the pickers and "View
  jobs") and a small "or compare with another city" link on the left, and the
  top-skills chart on the right (HIR-474); under it the Connect-Claude strip; under that every
  market as one ranked table. The band's two halves stack on a narrow screen.
- **City page:** three tabs under the pickers, Jobs, Market and Compare cities
  (HIR-605, `docs/city-page-ux-spec.md` sections 0 and 9). Jobs: one pale plum line about
  the visitor's skills, the job list beside the opened job, then what's rising. Market:
  the heading with the "Required only" switch on its right (the filters are in the query
  row above the tabs, HIR-671), a plum band while any bar is selected,
  and the chart beside a 360px column (related skills, then the visitor's gaps) that stays
  in view. That column goes under the chart below 1100px.
- **Compare** keeps one column: the chart needs the full width for its two or three
  city columns.

## Cards, tables and rows

- A card is white, with a 1px light-grey line and an 8px radius. No shadow. (Pop-overs
  and drawers, which float above the page, keep a soft neutral shadow.)
- A list inside a card (jobs, markets) is rows divided by a 1px light-grey line. A row
  that is a link or a button turns light grey on hover.
- A job row is two lines: the title in 14px/600, then company · city · when in secondary
  text. The fit badge sits on the right.
- Badges and neutral chips: mono 12px, 4px radius, light-grey fill. The New tag is
  butter with near-black words. The one warning on a job, German required, is a white
  box with a coral edge.

## Charts

- Bars are plain CSS, 22px high, with a 3px radius on the right end only, on a track of
  light-grey grid lines at every quarter of the scale.
- The value sits to the right of the bar in mono: the count in ink, the percentage in
  secondary text.
- Bars are near-black. With a profile: near-black for a skill in it, light grey for one
  not yet in it, and a legend under the chart that says so.
- Compare cities: the first city near-black, the second light grey, a third middle grey.
- Small bars inside a table row (the markets table) are 6px high, fully rounded,
  near-black on a light-grey track.

## The Connect-Claude (MCP) pieces

- A small plum strip with butter "MCP" label and white text: under the hero on the home
  page, on top of the jobs list on a city page. Never a full-width band. Its "Connect"
  link is a small butter-outlined pill on the right.
- A quiet "Connect MCP" pill (white, grey edge, bold words) in the header on every page,
  phones included.
- Both lead to the connect page (/connect, HIR-339, HIR-556): sections for ChatGPT,
  Claude, Gemini and Grok in alphabetical order. Claude's is a main (plum) "Add to Claude"
  button that opens its add-connector window with Hiring Radar filled in; the others
  show the address with a copy button and three steps each.
- The strip's sentence is a placeholder until the launch wording is settled.

## What these rules do not settle

- A colour for a third compared city.
- How compare shows skills that are not in the profile.
- The final wording of the Connect-Claude line (launch wording). The home headline was
  settled by Chandler on 25 Nov 2026 (HIR-474).

## The name

The product is always written **Hiring Radar**: two words, both capitalised, in every
sentence, heading, page title, button and message a visitor or an assistant reads
(Chandler, 3 Dec 2026). `hiring-radar` stays only where it is an identifier: the repo, the
domain, the MCP server's technical id, storage keys and file names.

## Changelog

- 9 Dec 2026 (HIR-736): one colour list named by job replaces the two palettes; plum only
  on things you can click; peach and orange removed, coral kept for "German required";
  chart bars near-black; the New tag butter; five looks for every button.
- 17–18 Dec 2026 (HIR-986, HIR-555): dark mode, following the device's setting, with a
  sun/moon switch in the header; contrast checked in both looks.
