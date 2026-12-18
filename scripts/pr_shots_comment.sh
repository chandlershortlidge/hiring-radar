#!/usr/bin/env bash
# The comment scripts/pr_shots.sh posts on a PR, written to stdout (HIR-711, HIR-1104).
#
# Why a file of its own: so the comment can be tested without building or shooting anything.
# It says what the workflow's comment says (.github/workflows/pr-demo.yml): a drawer that did
# not open, a width whose run stopped early, and never "No visible change" for a run that
# failed. pr_shots.sh posts nothing when the pictures did not reach the pr-evidence branch,
# so every picture linked here is there.
#
#   CODE=<playwright exit> DATA="<where the data came from>" SHA=<short sha> \
#   BASE=<raw.githubusercontent.com folder of the pictures> scripts/pr_shots_comment.sh <out dir>
#
# Written for bash 3.2, a Mac's own shell (HIR-1104).
set -euo pipefail

OUT="${1:?usage: pr_shots_comment.sh <out dir>}"
CODE="${CODE:-0}"

label() { if [ "$1" = desktop ]; then echo Desktop; else echo Phone; fi; }
# A file a failed run never wrote is read as empty.
changed() { if [ -f "$OUT/$1/changed.json" ]; then python3 -c 'import json,sys; print(" ".join(json.load(open(sys.argv[1]))))' "$OUT/$1/changed.json"; fi; }
broken() {
  if [ -f "$OUT/$1/broken.json" ]; then
    python3 -c 'import json,sys
for b in json.load(open(sys.argv[1])):
    print("**Did not open on %s:** the \"%s\" panel (view `%s`): %s." % (sys.argv[2], b.get("panel"), b.get("view"), b.get("problem")))' \
      "$OUT/$1/broken.json" "$(label "$1")"
  fi
}
# A width whose run stopped before its last view leaves no `finished` file.
unfinished() {
  if [ "$CODE" -ne 0 ] && [ ! -f "$OUT/$1/finished" ]; then
    echo "**The $1 run stopped before it finished.** Views after the one it stopped on were not taken; the terminal output of \`scripts/pr_shots.sh\` says why."
  fi
}

notes=$( { broken desktop; broken phone; unfinished desktop; unfinished phone; } )
if [ -z "$notes" ] && [ "$CODE" -ne 0 ]; then
  notes="**The screenshot run failed before it finished.** The terminal output of \`scripts/pr_shots.sh\` says why."
fi

echo "### Before / after"
echo
echo "Taken with \`scripts/pr_shots.sh\` (the screenshot workflow is switched off), from $DATA."
if [ -n "$notes" ]; then
  echo; echo "$notes" | sed 's/$/  /'
fi
if [ -z "$(changed desktop)$(changed phone)" ]; then
  if [ "$CODE" -eq 0 ]; then
    echo; echo "No visible change on the home, city, compare or job pages, or in the profile panel."
  fi
  exit 0
fi
echo
echo "Only the views that changed are shown. **Before** = main, **after** = this branch at \`$SHA\`."
for p in desktop phone; do
  views=$(changed $p); [ -n "$views" ] || continue
  w=$([ "$p" = desktop ] && echo 420 || echo 200)
  echo; echo "**$(label $p)**"; echo
  echo "| | Before | After |"; echo "|---|---|---|"
  for v in $views; do
    echo "| $v | <img src=\"$BASE/$p/$v-before.png\" width=\"$w\"> | <img src=\"$BASE/$p/$v-after.png\" width=\"$w\"> |"
  done
done
