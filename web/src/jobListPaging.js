// Pure pagination state helpers for JobList's "Load more" (HIR-1071, HIR-1162, HIR-1247).
// Kept pure (zero React or DOM) so fast-check property tests can exercise every shift,
// closure, archive, repeat, and end-of-list path directly.

// How many jobs in the server's list are reachable from where this list started:
// each skipped repeat means one job sits above the loaded rows, out of Load more's reach.
export function pageReach(total, repeats = 0) {
  return Math.max(0, total - (repeats || 0));
}

// How many non-archived jobs remain to load from the server.
export function pageLeft(total, loadedCount, archivedAhead = 0, repeats = 0) {
  return Math.max(0, pageReach(total, repeats) - loadedCount - archivedAhead);
}

// Starting cursor for a "Load more" click (HIR-1247):
// `nextOffset` runs ahead of `loadedCount` by `repeats` after jobs arrived above the loaded
// rows. Backing up by `overlap = Math.min(repeats, nextOffset)` lets repeat-skipping drop
// jobs already listed while still seeing any job that shifted back up if an earlier job closed.
export function startLoadMore({ nextOffset, loadedCount, repeats = 0, need }) {
  const base = Math.max(0, nextOffset ?? loadedCount);
  const overlap = Math.min(Math.max(0, repeats || 0), base);
  return {
    need: Math.max(0, need),
    offset: base - overlap,
    skipLeft: overlap,
  };
}

// Request size for one iteration of the Load more loop, bounded to [1, maxLimit].
// Covers any archived jobs known to sit ahead and any expected overlap repeats in one request.
export function requestLimit({ need, aheadCount = 0, skipLeft = 0, pageSize, maxLimit }) {
  const want = need + skipLeft + aheadCount;
  const sized = aheadCount > 0 ? Math.max(pageSize, want) : want;
  return Math.max(1, Math.min(maxLimit, sized));
}

// Consume one server page response inside Load more and return the updated cursor.
export function consumePageSlice({ jobs, total, need, offset, skipLeft, have, hidden, ahead, got }) {
  let leftNeed = need;
  let take = 0;
  for (const j of jobs) {
    if (leftNeed === 0) break;
    take += 1;
    if (have.has(j.id)) continue;
    have.add(j.id);
    got.push(j);
    if (hidden.has(j.id)) ahead.delete(j.id);
    else leftNeed -= 1;
  }
  const nextOffset = offset + take;
  const nextSkip = Math.max(0, skipLeft - take);
  const repeats = Math.max(0, nextOffset - have.size);
  const done = !(leftNeed > 0 && jobs.length > 0 && nextOffset < total);
  return { need: leftNeed, offset: nextOffset, skipLeft: nextSkip, repeats, done };
}
