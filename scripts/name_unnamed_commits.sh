#!/bin/sh
# Put the agent's name on this branch's unnamed commits (HIR-1208).
#
# A commit made by a Claude session that did not say who it was carries
# `Agent: unnamed-claude-session`, and the paperwork check sends the PR back. This
# rewrites that one line, and nothing else, on the commits that are this branch's own:
# those reachable from the current branch but not from the base (origin/main by default).
#
# Why not `git rebase -x 'git commit --amend'`: during a rebase HEAD is detached, so the
# branch guard refuses every commit; and a plain rebase flattens a merge of main, copying
# main's commits into the branch under the agent's name. This instead edits messages in
# place (git filter-branch --msg-filter): parents, trees, merges and authors are kept,
# commits outside the range keep their ids, and no hook runs.
#
# Usage:  echo worker/HIR-NN > AGENT     (or HR_AGENT=worker/HIR-NN in the same command)
#         scripts/name_unnamed_commits.sh [base]
# Then force-push the branch.

set -e
base=${1:-origin/main}
root=$(git rev-parse --show-toplevel)

name="$HR_AGENT"
if [ -z "$name" ] && [ -f "$root/AGENT" ]; then
	name=$(tr -d '[:space:]' < "$root/AGENT")
fi
case "$name" in
"" | unnamed-claude-session)
	echo "name_unnamed_commits: no agent name. Write it first: echo worker/HIR-NN > AGENT" >&2
	exit 1
	;;
*"|"*)
	echo "name_unnamed_commits: an agent name cannot contain '|': $name" >&2
	exit 1
	;;
esac

branch=$(git branch --show-current)
if [ -z "$branch" ]; then
	echo "name_unnamed_commits: detached HEAD. Switch to the ticket branch first." >&2
	exit 1
fi
git rev-parse --verify -q "$base^{commit}" > /dev/null || {
	echo "name_unnamed_commits: base '$base' not found (git fetch origin main?)" >&2
	exit 1
}
if ! git diff --quiet || ! git diff --cached --quiet; then
	echo "name_unnamed_commits: uncommitted changes. Commit them first." >&2
	exit 1
fi

pattern='^[Aa][Gg][Ee][Nn][Tt]: *unnamed-claude-session[[:space:]]*$'
n=$(git log --format=%B "$base..$branch" | grep -cE "$pattern" || true)
if [ "$n" = 0 ]; then
	echo "name_unnamed_commits: no unnamed commits on $branch since $base."
	exit 0
fi

HR_NAME="$name" FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch -f --msg-filter \
	"sed -E 's|$pattern|Agent: '\"\$HR_NAME\"'|'" -- "^$base" "$branch" > /dev/null
git update-ref -d "refs/original/refs/heads/$branch" 2> /dev/null || true
echo "name_unnamed_commits: named $n commit(s) on $branch as $name. Now force-push the branch."
