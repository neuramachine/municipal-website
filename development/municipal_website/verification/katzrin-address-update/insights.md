# Decision locations in Katzrin

Local implementation, 12 December 2026. The [address review](../katzrin-addresses/insights.md) covered 295 decisions. The local website now lists 299. The review changes 20 decisions. The other 275 reviewed votes and four additions retain their location lists and metadata. No production release or database migration was made.

## Reading the map

1. **Selected decision**. Start with the decision's own locations. A district, a street midpoint and a campus have different precision. The notice and the source card explain the limit. Use **מקומות ומקורות** to inspect a component, its sources and any conflicting references. Use **עוד מקומות** when the map initially shows just the common subject of a package.
2. **Related decisions**. Purple identifies the selected decision and orange identifies the comparison. A shared location is drawn once. Its card identifies the owners. One vote's evidence cannot supply a missing address on its peer.
3. **Progress timeline**. The step selector and **במפה** keep a common frame for the chronology. An unlocated step in a located chronology keeps the frame empty of project markers. **כל השלבים יחד** shows the union of the steps' visible locations.
4. **Optional layers**. Open **היקף המכרז** for a service schedule or **הקשר במפה** for background. The layer temporarily isolates one owner's evidence. Choose **התמקדות במקום** in its sources to see one reference. Use the return button to recover the previous selection, comparison or step. If more than one decision has extra context, open **שכבות ומקורות** and choose the layer within the appropriate decision. A numbered badge opens the nearby references together. Zoom in to separate them where the source coordinates differ.

## What changed

| Evidence | Website behaviour |
| --- | --- |
| 47 additions, 5 replacements and 3 caption corrections | 10 references belong in the ordinary place lists, 44 in seven optional layers and one in an external map link. The 55 rows are decision references. Several reuse a physical location. |
| Cleaning tender 35/2022 | The schedule has 12 examples. The allocation could change. The map makes no claim of completed work. |
| Rejected lighting tender 02/2026 | 27 distinct references cover 40 listed names. Seven names remain in the sources without a marker. The layer and its cards retain the rejection. |
| Other context | Tax rates, the audit, the Tamir academy, summer renovations and the youth hub have separate layers. Dvoranit 3 replaces the Gamla 1 survey point only for the youth hub. |
| Institutions | Hut Shel Hesed has an industrial district. The other charity has a street, Derech HaMayim. Neither reference establishes an individual assessed property. |
| Gamla | The makerspace belongs to active Gamla on Gilbon. The Odem renovation and historical lease refer to the former campus on Dvoranit. The package retains the industrial component. |
| Plans and history | Three expropriation discussions now use the industrial district polygon. It cannot establish the expropriation line. Two earlier lot 900 records lose the later 112-unit caption. The park budget keeps its planning boundary with a decision-specific explanation. |
| Removal and text | The Basalt agreement loses the unrelated Eitan marker. Nashot Junction is a direction with an external map link. Afula appears as the published sorting city, subject to change. Neither reference sets the local camera. |

Of the 63 previously unplaced decisions, two gain a default area or street, six gain optional layers, one gains a direction link and one gains an external destination in text. The other 48 general decisions and five unresolved cases remain unchanged. The five need a dated caravan location, a roof schedule, a matching budget attachment, grant-specific facility evidence or the withdrawn planning item's site drawing. The [decision index](../katzrin-addresses/decisions.csv) and [validation record](../katzrin-addresses/validation.json) preserve those limits. No new labels were inferred. The earlier independent Codex review and adjudication were reused. There was no human review.

## Repeating this in another municipality

* Save the pre-change list and its source, stage, pages, title and current places. Reconcile all record IDs, including newly published votes. Bind a correction to the specific decision, even when its map object occurs in other years.
* Use a municipality-specific [address edition](../../../municipal_intelligence_refresh/resident_geography/local_sources/katzrin/address-updates.json) beside its existing place catalogue. Use the city's identifier, the reviewed input digests and the prior feature and catalogue digest from [prior_revision](../../../municipal_intelligence_refresh/resident_geography/address_updates.py). Keep removal IDs, captions, references, optional layer details and text with their owner. Store geometry once per feature ID in the Israeli grid, EPSG 2039. Keep the original query and digest for search results. A public location link is used when the local archive has no viewer copy.
* Update the common edition before deriving the decision API, contextual layers and detail links. Preserve historical captions locally. Merge only explicit mention IDs and retain shared-coordinate names. Keep optional and remote references outside the set that supplies ordinary markers, comparisons and timeline zoom. Draw polygons through GovMap's existing geometry renderer.
* Check the original reviewed shapes in a common coordinate system and compare every old object ID before replacement. Test changed-source and changed-geometry inputs. Check all three views at both widths. Open grouped markers, inspect sources and return to the exact prior frame.

## Verification

The reference checkout was at `39561b9`. All tests below used the local research preview on port 8769. Results describe the live inventory at the time of verification.

* [Inventory and geometry checks](verify.py) matched all 295 reviewed revisions and all 55 geographic references. Maximum shape difference after projection was 0.51 mm. This measures conversion consistency. It says nothing about the survey accuracy of a landmark. Both stale-revision checks passed. The twelve changed votes with ordinary map objects had matching feature IDs in their separate place-detail endpoint.
* All ten existing place tests passed. The [browser controller checks](../katzrin-decision-views/check.cjs) ran at 1440 and 390 pixels. Each checked 299 selections, 370 comparisons, 565 stage selections, 194 timeline overviews, 44 individual optional references and 5,817 layer toggles. The 194 counts are decision-rooted views and can include the same chronology more than once. These tests use the real site data and controllers with external tiles disabled. See [desktop results](coverage.json) and [mobile results](mobile.json).
* [Live GovMap checks](check-live.cjs) covered nine representative decisions on both screen sizes. The [senior centre and clustering checks](../katzrin-decision-views/timeline-focus/check-live.cjs) covered the shared six-step camera, source links, grouped points and the separate Dvoranit 3 layer. The previous cluster test expected the obsolete fourth default location. It now asserts the three remaining default features by ID and checks the optional replacement separately.

**Provider warning.** In some multi-page live checks the external GovMap frame reported `CanceledError: canceled` at `www.govmap.gov.il/assets/vendor-misc-DnUIWA-O.js:41:18028`. The checks treat that as an error even after rendering. The desktop boundary case reported it again on the first recheck. It had a rendered municipal outline, the direction text and no junction pin. Its final isolated check passed. Every representative case passed at both widths across the checks, including rechecks. The complete live run was not error-free. Preserve the strict error check if repeating this work. The provider cancellation remains unexplained.

For another run use the website Python environment for [verify.py](verify.py) and global Playwright for the JavaScript checks. Run the scripts against the local research server. The inventory verifier optionally accepts a server origin and a saved pre-update city pack. Without that pack it reconstructs the base edition locally with the address update disabled. The controller script accepts the origin, a fresh output filename, municipality ID and viewport width, in that order. The live script accepts the origin, an optional comma-separated decision suffix list and an optional viewport width. Keep any new coverage output separate from this run.
