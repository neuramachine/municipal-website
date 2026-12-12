# How to map municipal decisions when the evidence varies

Katzrin research preview, 12 December 2026. This supplement changes 13 of 299 decision records. The other 286 retain their place lists and decision metadata. Display and recovery changes apply across the map. [Coverage by decision](coverage.csv) lists all 299 with their own source pages, default and optional object IDs, precision flags and limits.

## What residents see

1. **Selected decision.** Open **מקומות ומקורות** for the vote, pages, map sources and conflicting details. A street or district caption describes how far to trust the marker. A municipal outline alone gives no project location. For example, the meeting point at Hamat and Yehudiya helps residents orient themselves near the senior centre. Its entrance is still unverified.
2. **Related decisions.** Compare the selected decision in purple with the other in orange. A shared place appears once with both owners. Check each decision's source card for what that place means to it. A decision about a proposal can share a location with a later decision without proving that work began.
3. **Progress timeline.** Choose a step or **במפה**. The timeline keeps its common frame. A step with no supported site can stay in that frame with no project marker. The map does not enlarge the frame to include a municipal fallback. Open **כל השלבים יחד** to compare stages. Optional context can change the view temporarily. Use **חזרה לציר** to return to the step.
4. **Separate context.** Use **היקף המכרז** to view a tender list or **חלקה מ־2025** to see the later parcel. Open the sources and choose **התמקדות במקום** for an individual reference. Close the layer to restore the original view. If the map fails to start, **טעינה חוזרת של המפה** reloads the map frame while keeping the selection and source cards available.

| What the default map can show | Decisions |
| --- | ---: |
| At least one mapped reference, including 24 with every default marker marked for orientation | 237 |
| Named mentions with a separate optional layer only | 7 |
| Text without a default or optional site | 13 |
| Municipality only | 42 |
| Total | 299 |

A mapped reference can be a whole plan, campus or parcel. The figure 237 cannot be read as a count of verified street addresses. One of those decisions also has an optional layer. The earlier review's 48 general votes describe the subject of the vote. The 42 municipal fallbacks describe what is displayed. These counts measure different things.

## Evidence that changed the map

- **Two permits in District 12.** The September 2024 minutes give lot 208 for application 5742 and lot 211 for 5743. The work descriptions and [permit 5713](https://qatzrin.erpgis.co.il/ScannedImages/LocalVaadaDocs/Permits/5713/5713n0.pdf#page=1) and [permit 5714](https://qatzrin.erpgis.co.il/ScannedImages/LocalVaadaDocs/Permits/5714/5714n0.pdf#page=1) identify lots 501 and 503. Later permits 5796 and 5795 corroborate these sites. Display block 201054 parcels 156–158 and 159–160, respectively. The cards preserve the conflict and explain that parcel boundaries do not identify a building footprint.
- **Two dates for one technology project.** Application 5479 in 2022 identifies Derekh HaShemen 4 and block 201000 parcel 8. The [original permit](https://qatzrin.erpgis.co.il/ScannedImages/LocalVaadaDocs/Permits/5525/5525n0.pdf#page=1) and [later record](https://qatzrin.erpgis.co.il/ScannedImages/LocalVaadaDocs/Permits/5525/5525n2.pdf#page=1) use different parcel numbers. Retain the old address in text. Offer block 201092 parcel 5 separately in the 2022 view and directly in the 2025 extension. A dated cadastral crosswalk or historical survey would be needed to equate the boundaries.
- **One plan with different roles.** Show the complete XPLAN boundary of plan 1032, ID 99000514015, for the [District 12 promotion budget](https://katsrin.com/uploads/n/1662370114.9662.pdf). The earlier local crop omitted part of the area. The [grants discussion](https://katsrin.com/uploads/n/1723442770.1160.pdf) cites prior advertising as an example. It retains that explanation and the five other locations without a District 12 polygon.
- **Industrial district.** [Tender 44/2023](https://katsrin.com/uploads/n/1706688300.9682.pdf) identifies a district. GovMap layer 22 object 24434 supplies that area. A search midpoint would suggest an unsupported installation site.
- **Lighting scope.** The [rejection decision](https://katsrin.com/uploads/n/1774436097.3769.pdf#page=2) controls how to read [Annex 13](https://katsrin.com/uploads/n/1767719205.6353.pdf#page=45). The optional layer now relates 42 of 47 names to 27 unique markers, up from 40 names. It shows the tender scope only. The [council directory](https://katsrin.my.canva.site/dafvdznvvtu) and [education register snapshot](https://www.over.org.il/api/versions/9ffdd766-40d1-498f-b652-4906f607f5bd/download/_geojson) support Shizaf Street for Te’ena and Agur Street for Noam and Haruv. They share street markers where appropriate. The council directory is undated. Differences with the facilities survey remain visible. The two Shoshanim records are disputed registry references. Five names remain unpinned, including a previously pinned Chabad name with two plausible institutions. The other four are the Civil Guard building, Efroni, the Zavitan kindergarten pair and the separate Zavitan daycare. A dated council roster with institution codes and building IDs could resolve them.

## Five decisions still missing a location

The map explains each gap. A current directory or a nearby project cannot establish which site an earlier vote covered.

| Decision | Evidence needed before adding a site |
| --- | --- |
| [MDA tax relief](https://katsrin.com/uploads/n/1765231942.6210.pdf#page=30) | The caravan's address during the tax period. The proposed station is a separate project. |
| [Solar loan](https://katsrin.com/uploads/n/1604477100.3779.pdf#page=66) | The 2020 list of selected roofs shown to council members. |
| [Pais advance](https://katsrin.com/uploads/n/1757170342.2857.pdf#page=12) | The missing project table for 2025–2028. |
| [Shelter grant](https://katsrin.com/uploads/n/1712213869.6818.pdf#page=16) | A work order or allocation list linking specific shelters to ₪355,068. |
| [Withdrawn Tel Hai item](https://qatzrin.erpgis.co.il/ScannedImages/LocalVaadaDocs/AhlatatVaada/2026/Mlia_03-26/SignedProtocol/PermitedProtocol_Mlia_03-26.pdf#page=2) | A plan or parcel schedule explicitly tied to N_20260006. |

## Repeating the work in another municipality

1. Export a row per live decision. Preserve the stable decision and stage IDs, source URL, file digest and page list. Use [coverage.csv](coverage.csv) as the column template. Count unique default objects separately from text mentions, municipal fallback and objects that only appear by choice. Filter on positive default count equal to orientation count to find decisions with only approximate markers.
2. Identify what the vote concerns. Distinguish a funded site, jurisdiction, nearby landmark, service schedule, future proposal and example in debate. Search by application, permit, tender, budget or institution number across dated sources. Use map search to find candidates. Require the source connection before assigning them.
3. Choose the smallest defensible geometry. Use a parcel for a matched block and parcel number, a plan for the full development area and a street marker when only a street is supported. Compare the full official shape with the displayed geometry after transforming to one coordinate system. Removing a clipping flag alone cannot restore missing vertices.
4. Save the initial interpretation. Have an independent reader check original pages and layer records without the first interpretation. Adjudicate disagreements against the same evidence. Preserve the conflicting values in the resident's language. Do not reuse an assignment if its vote, source pages, original geometry or prior reviewed edition changed.
5. Attach precision to each decision's use of a place. Deduplicate geometry at drawing time and retain every owner and mention. Rank the common subject before computing a timeline frame. Test selection, comparison, chronology and the return from optional layers separately. Keep provider errors visible even if the map eventually draws.

## Verification and limits

The [previous address review](../katzrin-addresses/insights.md) covered 295 records. Unchanged judgments were reused. For the new scope a blind Codex reviewer checked 17 judgments against 25 source files, including the four additional decisions. A separate Codex adjudicator resolved two disagreements about the historical technology parcel and the grants example. Fifteen original readings were confirmed and two corrected. No human review was performed. See [initial](initial.json), [independent](independent.json), [adjudication](adjudication.json) and [final validation](validation.json).

[The verification script](verify.py) checks the live research API against the preceding edition, all source digests for the supplement, unchanged vote citations, stale revision handling and the archived shapes. The four parcel checks matched at the reported precision. Maximum boundary differences were 0.000635 m for the plan and zero at reported precision for the district. These measure reproduction of the archived geometry. They say nothing about field survey accuracy.

Run the script with the website Python environment and the local origin as first argument. It uses the existing read-only pilot database and [source index](sources.csv). Four source inputs captured outside that database are cached under the release checkout's ignored `.local/katzrin-map-inputs` directory. An optional second argument supplies an alternative source directory with files named by SHA-256. A public link may lead to a changing service or a source from which a local subset was extracted. Check the digest before reusing any capture. The delivery ZIP contains changed outputs only and depends on the earlier address edition, website and source archive.

The [controller check](../katzrin-decision-views/check.cjs) uses global Playwright. Supply the local origin, a new output path, municipality ID and viewport width. [Desktop](desktop.json) and [mobile](mobile.json) each covered 299 decisions, 370 comparisons, 565 stage selections and 194 timeline views with a common camera. Repeated views can belong to the same story. These checks disable external tiles.

The [live check](../katzrin-address-update/check-live.cjs) ran eight selected decisions at each width. The [original log and rechecks](provider-checks.log) retain two strict failures after rendering, District 12 promotion at 390 px and the shelter grant at 1440 px. GovMap emitted `CanceledError: canceled`. Both passed one isolated recheck. A startup trace showed an aborted catalogue request before the application's single zoom command. The precise cause inside GovMap remains unconfirmed. The site retries a failed configuration request once and offers a map-only reload on failure. The [recovery check](check-recovery.cjs) interrupted one desktop request and two mobile requests. Both restored the selection and later parcel. The mobile check also opened the sources while the provider was unavailable. These checks do not guarantee uninterrupted provider service.
