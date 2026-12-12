# Reading a municipal decision on the map

Katzrin preview, 12 December 2026

## What residents can do

1. Select a decision. Tap a point, line or area to see its role, location limits and sources. Open **מקומות ומקורות** to review the full decision and any mentions without a verified location.
2. Open **החלטות קשורות**. The map keeps the selected vote and starts with places it shares with the other vote. **עוד … מקומות** reveals the rest of that vote. **צמצום ההשוואה** returns to the focused comparison. If the decisions have no common object, the map shows the available sites from both.
3. In **ציר התקדמות**, use **במפה** on a card, the stage selector, or the previous and next buttons. **כל השלבים יחד** shows the overview. A single camera covers that chronology. A different topic or an explicit zoom gesture can change the view.
4. On a phone, use **הצגה במפה** in a docked question to scroll up while keeping the answer open. **תצלום אוויר** switches to GovMap aerial photography. **מפה רגילה** restores the street map. The layers menu has the same control under **מפת רקע**. Scroll the legend for additional context switches. A manual background choice persists while browsing the municipality.

## How to repeat this in another municipality

Start from the municipality’s own place catalogue, geometry, citations, local boundary and layer inventory. Reuse the selection logic. Replace the local source bindings and symbol choices. Keep dates, uncertainty and references attached to the original vote.

| Situation | What to draw | What to keep clear |
| --- | --- | --- |
| A vote covers several projects | The vote's own sites. In a comparison, defer unrelated sites from the second vote to the expansion control. | Keep the full minutes and all site references available. |
| A question has a published map | Prefer an existing answer-specific choice, then a unique linked map. A related question's map can provide context only for the same issue, with at least two shared citations, all its citations present and a cited publication for every feature. | If several maps qualify, fall back to the question’s decision evidence. A linked map does not establish an outcome. |
| A street, community service or public facility | The actual street geometry or a symbol for the service, plus nearby stops where available. | A junction can be an approximate reference. Keep the entrance and exact-address warning visible. |
| A school or building | The place first, then a relevant neighborhood. Offer parcels, plans and stops where indexed. | A surrounding area does not identify a room, a worksite or the parcel owner. |
| A planning site | Prefer specific recorded plan objects. Offer linked land uses, plan markings, paths, trees and other local features before generic blocks. | Preserve genuine differences between boundaries. Separate plan status from actual construction. |
| A small selected site that includes a polygon | Start with aerial imagery when the longer side of the site bounds is at most 600 metres. | This is a display choice. Verify the photography date separately. It cannot prove occupancy, operation or employment. |
| A decision without a mapped site | Keep the authority boundary and explain the evidence gap. Show identical-name candidates separately when available. | Never copy a neighboring vote’s site into the decision. |

### Duplicate drawings and source identity

Compare the geometry itself in the Israeli metre grid. One feature can have several parts. Preserve those parts and each source name, limit and link. The current comparison tolerates 1 cm of coordinate variation, or up to 0.5 m between plan polygons. For polygons it also requires valid geometry and a symmetric difference of at most 1% of the smaller area. The symmetric difference is the area covered by just one of the outlines. Use the local version of a plan for comparison when the published map clips that plan at the municipal edge. Test these tolerances against the next provider before reuse.

A shared drawing can represent two named facilities. It does not imply a common entrance. In Katzrin the industrial neighborhood and the wider industry and motor park plan have different extents. The historical reference for plot 401 and current planning cell 217 also describe different things. Suppressing either solely because they overlap would hide an important distinction.

### Layer and timeline rules

Use one source-linked overlay first. For a single mapped decision site without a stronger match, show at most one small nearby layer of up to three objects. Label it **רקע**. Keep town-wide examples optional. A layer listed as an external source is a link for further checking. Automatic question overlays require documented objects or an expressly requested point category.

Fit the union of the published stages' source bounds once. Allow room for controls and warnings. Include the authority frame when a stage has no located site. Keep the same camera identity across dates, stage details and overview. A wide chronology may make individual sites small. Users can zoom manually. Do not change the actual geometry to fit the screen.

### Katzrin checks

- The government complex comparison starts with two shared references. Expanding it reveals four other places in the linked budget vote.
- The industrial jobs answer shows six tender lots. The map retains the warning about the neighborhood boundary covering about 29% of lot 544. The lots do not establish that jobs opened.
- Five senior centre votes use the community icon. A separate vote referring to the same junction keeps its street role. The senior centre card explains that the address and entrance remain unverified.
- All five published street-rehabilitation stages used one viewport on desktop and on a phone. A record-specific view of the same subject had four linked stages and an overview. These views use the membership published for each route.

## Verification and limits

The local release used 252 Katzrin decisions. The service check compared the returned place IDs with every published list. The browser catalogue checked 442 comparisons, 510 stage selections, 179 multi-stage views, and 5,076 layer toggles. The layer catalogue contained 33 entries and 229 context objects. Of the entries, 24 supplied local objects, one was aerial imagery, three used provider layers and five linked to external sources. The counters describe views and selections, so the same decision can appear more than once.

The separate question check opened 1,063 routes. It used a linked map on 74 routes and found six answers with merged drawings. It checked retained site IDs, names and source links. There were no saved-answer cases in this Katzrin run. Catalogue checks substitute a capture frame for remote tiles. Live GovMap checks sampled the four reported cases on desktop and mobile, including received aerial tiles, touch controls, the senior centre details and the timeline viewport. These are presentation checks against existing data. No new source extraction, independent label review, adjudication or human review was performed.

### Reproduction on this workstation

Run the local preview on port 8769. Use a fresh output filename for another run. The commands use the existing website environment and the globally installed Playwright.

```sh
/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/.venv/bin/python -B /Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/katzrin-decision-views/check-context.py
NODE_PATH="$(npm root -g)" node /Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/katzrin-decision-views/check.cjs http://127.0.0.1:8769
MUNICIPAL_AUDIT_CITY=municipality-katzrin NODE_PATH="$(npm root -g)" node /Users/igor/Desktop/projects/DocSegmantation/municipal-website-release/development/municipal_website/verification/question-map-layers/check-catalogue.cjs
```

For a different municipality, pass its identifier to the service check and after the site URL and a new summary path in the browser check. Set the question audit's municipality filter accordingly. Confirm that the municipality has a published local atlas and appropriate backdrop before applying the Katzrin checks. Open representative decisions, linked questions, an unlocated stage and every distinct boundary type against real GovMap on a phone and desktop.
