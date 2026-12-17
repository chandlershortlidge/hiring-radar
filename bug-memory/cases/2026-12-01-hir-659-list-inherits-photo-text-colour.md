---
id: HIR-659
introduced_in: "#341"
found_in: HIR-659
found_by: not recorded
missed_by_runs: []
area: web-ui
category: inherited-style
severity: medium
files: [web/src/styles.css, web/src/QueryBar.jsx]
detectable_from_diff: unsure
---
# HIR-659: City list is white on white on the home page

## What happened
On the home page every city name in the open list was white on the white list; only the counts
showed. The list also showed keyboard hints on touch phones.

## Root cause
Moving the search box and city picker onto the home photo made the open list inherit the photo's
white text colour.

## Signal
An element moved into a container with its own text colour or background, with the child's
colour left to inherit.

## Minimal diff
Sketch of the pattern, not the merged lines. The real change is pull request #341.
```diff
+.hero { color: #fff; background: url(hero.webp); }
+.hero .query-bar .city-list { /* no colour of its own: inherits #fff on a white panel */ }
```

## Generalizes to
Moving a component into a themed container (photo, dark panel, banner): list the colours it now
inherits.

## Does not apply to
Components that set their own foreground and background.

## How it was found
Needs the running app. Needs the page rendered, desktop and phone.
