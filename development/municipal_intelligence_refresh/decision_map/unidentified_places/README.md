# Unidentified decision places

This research queue connects a decision's original wording to possible places. It reads the municipal timeline and writes its own SQLite file. Each case keeps the decision, the current map reference, page-level mentions, candidate places, proposed searches and any independently reviewed location.

## Work with the queue

Use a Python environment with PyMuPDF installed. Run the example from the repository root after attaching the local timeline database and municipal source files.

```sh
place_tool="$(pwd)"/development/municipal_intelligence_refresh/decision_map/unidentified_places/research.py
python3 "$place_tool" scan --offline --record intake-kz-vet-tel-hai-planning
python3 "$place_tool" list
python3 "$place_tool" show intake-kz-vet-tel-hai-planning
python3 "$place_tool" inventory
```

Use `scan --record ID --term "name from a source"` to investigate another mention in a decision. Use `scan --city MUNICIPALITY_ID` for a municipality's timeline decisions. The default queue is `place-research.sqlite3` beside the script. Set `--db PATH` before the command to use another queue. The scanner uses the site's stored decision locations first. For records outside that coverage it reads the local map service on port 8769. With `--offline` these records carry `map_unchecked`. The list covers decisions already scanned into this queue.

The scanner checks the original file digest, reads the cited pages, and preserves matching text with page numbers and character spans. It uses the decision title, the broader timeline's place hint, municipal place names, reviewed local aliases and any submitted terms. A decision can enter the queue with no known name. Scanned images without searchable text carry a source-reading flag. A match on a page shared by two agenda items needs visual review.

The inventory command lists the stored or selected map state for every timeline decision, with a proposed follow-up action. A council-office fallback or a site matching the office's provider ID, name, address or point goes to source review. Confirmation requires independently reviewed evidence that the decision's subject belongs at the municipal premises. A council meeting header or a return address can occur on an unrelated decision. Citywide matters can be recorded as having no particular site.

To reproduce a local batch, save the inventory output as `map-worklist.json`. Use `scan --worklist PATH` to collect the flagged records. The scanner checks each record's current source digest and cited pages against the worklist. If `follow-up-results.json` is present, accepted source judgments for the same version are included in the queue. Use `--reviews PATH` for another set of judgments.

## Attach an external result

Each lead has Google Maps and Brave search links. Open a search, inspect the source and attach a result with `add-hit FILE.json`. A minimal provider observation has this shape.

```json
{
  "revision": "<revision from show>",
  "lead_id": "<lead id from show>",
  "provider": "<provider name>",
  "query": "<actual search text>",
  "name": "<returned place name>",
  "url": "<public result or publisher URL>"
}
```

Optional fields are `provider_id`, `feature_type`, `address`, `latitude`, `longitude`, `excerpt`, `source_locator` and `retrieved_at`. Coordinates use WGS84 decimal degrees and require both values. Reimporting an identical observation is safe. Different providers and competing observations can coexist. Each stays attached to its lead and source revision. Use `show ID --revision VERSION` to inspect a previous revision.

## Review a connection

`reviewed.json` holds reusable place identities by municipality and accepted research judgments by decision and source revision. Site names, former names and institution names have separate fields. An institution can operate multiple sites. Record the source page and a quote that links the project to the particular site. Record the institution's evidence for a former name and the map source's feature type separately.

Preserve initial and blind independent judgments before adding a reviewed connection. Each final judgment references its evidence and uncertainty. For an image-only original, include the visually read quote, page, a precise locator and anchor method `visual_page`. `context_identified` stays in the work list. `evidence_gap` records the missing evidence. `site_identified` and `no_specific_site` are reviewed closing states for location identity. A site address, lot or plan identifier can be established before its point or footprint is validated. `municipal_site_confirmed` requires the address and an accepted judgment tying the subject to the actual premises. Provider observations are always unreviewed. Publishing a reviewed location to the map is a separate operation. The bundled catalogue includes source links. Initial and independent review files referenced by the catalogue are available in the local research delivery.
