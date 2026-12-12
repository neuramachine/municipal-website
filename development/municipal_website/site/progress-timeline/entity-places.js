// Preserve membership and provenance even when a place occurs on several votes.
// This is a data view. It never selects, combines or draws map features.
export function entityPlaces(pack, current, anchor, links, stages) {
  const catalogue = pack?.decision_places;
  if (!catalogue?.record_info?.[current]) return null;
  function entries(ids) {
    const rows = [];
    for (const record_id of new Set(ids)) {
      const info = catalogue.record_info[record_id];
      if (info) rows.push({record_id, ...info, places:catalogue.records[record_id]});
    }
    return rows;
  }
  // When a reader chooses a related card the strip is still rooted at the
  // original vote. Include that vote among the peers, never the current card.
  const peers = [anchor, ...links.map(link => link.other)].filter(id => id && id !== current);
  return {
    city:pack.city, anchor,
    selected:entries([current]),
    related:entries(peers),
    timeline:entries(stages.map(stage => stage.record))
  };
}
