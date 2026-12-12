# Locating a decision inside a municipal timeline

Katzrin research preview, 12 December 2026

A sudden jump from a junction to a whole municipality is a reason to check the place record first. Compare the selected decision, the individual place lookup and the timeline. They can disagree even when the text on the website is right.

## What a resident sees

Open the [November 2022 budget decision](http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&scope=record%3Aintake-kz-tbr-package-328-2022&event=record-intake-kz-tbr-package-328-2022&record=intake-kz-tbr-package-328-2022#selected-view=intake-kz-tbr-package-328-2022). The community symbol marks the Hamat–Yehudiya junction near the proposed senior centre. The exact building entrance and street number remain unknown. Tap the marker for the decision and the later evidence.

* **עוד 2 מקומות** opens the other mapped parts of this vote. **חזרה למוקד הציר** restores the project view.
* **מקומות ומקורות** lists all four references, including the unmapped court. **התמקדות במקום** temporarily takes the map to a single place. **חזרה לציר** restores the timeline.
* **החלטות קשורות** starts with common map objects where possible. Expand the comparison to see both complete votes. A shared point alone cannot prove that the votes fund the same work.
* **ציר התקדמות** keeps the project at the same scale across the six cards and **כל השלבים יחד**. The six stage numbers identify decisions associated with one marker.
* A number inside a filled circle counts separate nearby points that would overlap at this scale. Tap the number to read the individual source cards or zoom in to separate them. This grouping never edits the stored locations.
* Use **תצלום אוויר** to inspect the surroundings. The imagery and optional layers describe context. They cannot establish what existed on the date of a vote.

## How the 2022 location was resolved

The source record had four place mentions. The saved local map also had an older Family Park point without an archived map source identifier. The map correctly rejected the unsigned point, leaving the entire vote without a usable location. The old timeline then used the jurisdiction boundary and every other project in the later budget package to set the scale.

| Component | Evidence | What the map can support |
| --- | --- | --- |
| Community building, budget 614 | [Meeting 328, p. 7](https://katsrin.com/uploads/n/1678862567.5012.pdf#page=7) and [approval on p. 10](https://katsrin.com/uploads/n/1678862567.5012.pdf#page=10) establish the budget. [Meeting 334, pp. 3–4](https://katsrin.com/uploads/n/1701771007.9020.pdf#page=4) identifies the senior project. [Meeting 338, p. 9](https://katsrin.com/uploads/n/1716976784.2488.pdf#page=9) describes the site near the junction and playground. | [OpenStreetMap node 685384292](https://www.openstreetmap.org/node/685384292) is shared by ways 70106242 and 346338922. It provides orientation based on the later discussion. The 2022 vote alone supplies no address. |
| Family Park | Named in meeting 328, p. 7. [GovMap point 50728](https://www.govmap.gov.il/?c=264863%2C765996&z=10) falls within the separately named park. | The park is a separate component. Its marker cannot establish the location of individual works. |
| Skatepark | Meeting 328 discusses funding. [Meeting 314, pp. 13–14](https://katsrin.com/uploads/n/1624428048.2058.pdf#page=13) discusses possible locations. | [GovMap point 125313](https://www.govmap.gov.il/?c=264602,767003&z=7) is a present-day landmark. The funded site in 2022 remains unconfirmed. |
| Roller-skating court | Named alongside the park in meeting 328. The discussion also mentions a skatepark separately. | Keep the court in the source list without coordinates. A shared budget line cannot settle the location or prove the two facilities are identical. |

## Applying the method elsewhere

1. **Inventory the exceptions.** Flag a municipal fallback among local stages, a sudden change of map scale, distant components in a package, an untraceable map source or two places with one coordinate. Inspect the stored feature, the source reference and the place returned by each website route. Changing the zoom cannot repair a wrong identity.
2. **Separate the components of the vote.** Keep stable identifiers for the vote, each mention, the project and the map feature. Check the original page, decision date and specific budget or plan number. Use later sources only when a documented link connects them to that component. A similar title, a nearby building or another stage alone is insufficient.
3. **Record precision and time.** Distinguish a site or parcel, a named landmark, an approximate junction, and an unlocated mention. State the uncertainty on the map. Preserve both historical and current parcel numbers, and any conflicting evidence. Review new assignments independently against the sources before use.
4. **Bind the verified map feature once.** In the municipality’s place catalogue, keep the original mention under `groups`. Add a `locations` entry with the mention ID, existing feature ID, the archived map source digest, display name, limit and orientation flag. Use `also` for dated supporting evidence, `symbol` for the role in this vote and `replaces` only for an identified superseded feature. The first location is the lead subject. See the [Katzrin example](/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_intelligence_refresh/resident_geography/local_sources/katzrin/place-connections.json). Changes to the vote, linked sources or geographic source must prevent the old assignment from being applied automatically.
5. **Choose the subject before choosing the camera.** A site that appears independently and throughout the located stages takes priority inside a package. The selected vote uses this preference when two or more stages independently point there. In a multi-site story, the map can also prioritize subjects named in the story and retain related plan context. This ranks existing evidence only. Allow residents to inspect every additional place. With no defensible match, preserve the vote’s own places.
6. **Handle missing evidence explicitly.** Keep an unlocated stage on the same project view without a marker. A municipality outline remains appropriate when the entire chronology has no identifiable site. Nearby stops and other optional layers should never force a project-wide change of scale.
7. **Check the actual map.** Compare the provider's level and extent across stages, including the overview. Verify marker clicks, source links, separate locations, unlocated stages and phone layouts. A test of the geometry list alone misses blank first loads and overlapping icons.

## Checks for this edition

The live catalogue grew from 271 to 279 decisions during the checks. Among the original 271, only the November 2022 package changed its place assignments. Existing map geometries were reused unchanged. The current coverage check exercised 279 decisions, 352 comparisons, 527 stage selections and 177 overviews. These counts include repeated views of the same underlying votes. See [coverage.json](coverage.json).

The actual provider returned level 10 and identical extents within each screen size for the senior project on a 1440-pixel desktop and a 390-pixel phone. The four stages in the older-neighborhood story kept level 7 on a phone. Those levels are observed results for these screen sizes. They are not fixed values in the application. A separate three-stage allocation example retained its camera and drew no site for the unlocated stage.

The [initial judgments](initial.json), [independent review](independent.json) and [comparison](validation.json) cover the four 2022 references only. The reviewer received the source records and rules without the preliminary decisions. All four Codex judgments agreed. No adjudication or human review took place. The broader checks cover application behavior and do not certify every municipal address.

## Repeat the checks

With the local preview running on port 8769, run the following from the release checkout. The catalogue check uses the real website data and blocks external map requests. The live check needs connectivity to GovMap. Adapt the example record identifiers and expected evidence when testing another municipality.

```sh
cd "/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release"
/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/.venv/bin/python -B -m unittest discover -s /Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/entity-places -p 'test*.py'
"/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/.venv/bin/python" -B "/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/katzrin-decision-views/check-context.py" municipality-katzrin
NODE_PATH="$(npm root -g)" node "/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/katzrin-decision-views/check.cjs" http://127.0.0.1:8769
NODE_PATH="$(npm root -g)" node "/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/katzrin-decision-views/timeline-focus/check-live.cjs" http://127.0.0.1:8769
```
