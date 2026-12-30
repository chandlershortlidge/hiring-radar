// The profile drawer's suggested skills (HIR-672, spec §7a item 6): the outlined chips with a
// "+" between the visitor's own skills and "+ Choose more".
//
// The server sends the role's most-asked skills in the city and, for each, how many jobs ask
// for it beside every other skill (/api/skills/together). The ranking against the profile
// happens here, because the server is never told the profile (DECISIONS 2026-11-01), and so
// the row refills the moment a skill is added, with no request.
//
// Does NOT fetch anything, decide which city or role is asked about beyond `suggestFilters`,
// or draw the chips.

// Never more than six on the row; never fewer than four while there are four to give.
export const SUGGEST_MIN = 4;
export const SUGGEST_MAX = 6;

// The profile's roles (ProfileDrawer's ROLES) as the site's job families. "LLM / applied
// scientist" is Research: the title rules file "Applied Scientist" there (DECISIONS
// 2026-11-24, scientist titles). "Other", and no role yet, is every family.
export const ROLE_FAMILY = {
  "AI engineer": "ai-engineer",
  "ML engineer": "ml-engineer",
  "Forward deployed engineer": "forward-deployed-engineer",
  "Data scientist": "data-scientist",
  "Data engineer": "data-engineer",
  "ML platform": "ml-platform",
  "LLM / applied scientist": "research",
};

// The suggestions' job set: the role's jobs in the city being viewed, or Berlin from
// anywhere else; open jobs, and "asked for" means listed as required, as on the chart.
export const suggestFilters = (role, cities) => ({
  cities: cities && cities.length ? cities : ["Berlin"],
  seniorities: [],
  families: ROLE_FAMILY[role] ? [ROLE_FAMILY[role]] : [],
  requirement: "required",
  window: "open",
});

// Every pool skill the profile lacks, best first. A skill's score is how many jobs ask for it
// beside each of the profile's skills, added up: a skill asked for in many jobs but never
// beside the profile's skills scores nothing. Ties go to the more-asked skill, then by id.
// With no skills in the profile every score is 0, so this is simply the most-asked first.
export function rankSuggestions(pool, have) {
  const mine = new Set(have);
  const together = pool?.together || {};
  return (pool?.skills || [])
    .filter((s) => !mine.has(s.skill_id))
    .map((s) => {
      const pairs = together[s.skill_id] || {};
      const score = have.reduce((n, h) => n + (pairs[h] || 0), 0);
      return { ...s, score };
    })
    .sort((a, b) => b.score - a.score || b.count - a.count || (a.skill_id < b.skill_id ? -1 : 1));
}

// How many go on the row: every skill asked beside the profile's skills, from four up to
// six. Fewer than six only when fewer are related at all; fewer than four only when the
// pool has run out. With no skills in the profile, six of the most-asked.
export function suggestionCount(ranked, have) {
  const related = have.length ? ranked.filter((s) => s.score > 0).length : SUGGEST_MAX;
  return Math.min(ranked.length, Math.max(SUGGEST_MIN, Math.min(SUGGEST_MAX, related)));
}

// The row itself, as skill ids. `before` is the row as it stood: a suggestion still on the
// new row keeps its place, so a chip never jumps under the visitor's finger, and the gaps
// are filled from the top of the ranking, where skills asked beside the one just added
// now stand.
export function pickSuggestions(pool, have, before = []) {
  const ranked = rankSuggestions(pool, have);
  const top = ranked.slice(0, suggestionCount(ranked, have)).map((s) => s.skill_id);
  const kept = before.filter((id) => top.includes(id));
  return [...kept, ...top.filter((id) => !kept.includes(id))];
}
