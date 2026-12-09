import {backgroundPairs} from './timeline-background.js?v=1';

// A topic can collect multiple projects. Trace only documented history edges
// from the selected action. Another decision can be shown as a neighbor, but
// cannot bridge two actions merely because they were voted on together.
export function indexDecisionHistory({links, events, records}) {
  const decisions = new Set(records.filter(r => r.is_decision).map(r => r.milestone));
  const neighbors = new Map();
  const pairKey = (a,b) => JSON.stringify([a,b].sort());
  const background = new Set(backgroundPairs.map(([a,b]) => pairKey(a,b)));
  function add(from,to) {
    if (!neighbors.has(from)) neighbors.set(from,new Set());
    neighbors.get(from).add(to);
  }
  for (const {src,dst,relation} of links) {
    if (relation !== 'history' || !events[src] || !events[dst] ||
        events[src].issue !== events[dst].issue || background.has(pairKey(src,dst))) continue;
    add(src,dst);
    add(dst,src);
  }
  return function connectedStages(selected) {
    const seen = new Set([selected]), queue = [selected];
    for (const current of queue) {
      for (const next of neighbors.get(current) || []) {
        if (seen.has(next)) continue;
        seen.add(next);
        if (!decisions.has(next)) queue.push(next);
      }
    }
    return seen;
  };
}
