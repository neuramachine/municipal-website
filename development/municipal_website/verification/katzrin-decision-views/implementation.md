# Mapping a decision, a comparison and a timeline

Katzrin research website, 12 December 2026

A resident should be able to answer three questions. What did the council decide here? Which other votes refer to this place? What changed between dates? The map follows the open view. Each shape keeps the records that supplied it.

[Open the Daliyot example](http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&scope=record%3Aintake-kz-daliyot-head-acceptance&event=record-intake-kz-daliyot-head-acceptance&record=intake-kz-daliyot-head-acceptance#selected-view=intake-kz-daliyot-head-acceptance)

## How residents use the map

1. **Selected decision** — Start with the date, action and recorded place. Click a marker, street or area to inspect its source. Open **מקומות ומקורות** for the full text, evidence pages, location limits and other names. For a vote covering several sites, choose **התמקדות במקום** and return with **כל המקומות**.
2. **Related decisions** — The map starts with the first linked card. When opening a related card it compares back to the original vote. Choose a different comparison or **ללא השוואה**. Purple shows the current or shared reference. Orange identifies geometry unique to the comparison. The explanation distinguishes a shared reference, two different locations, one located vote and neither located. Two cards linked to a third vote may have no direct link to each other.
3. **Progress timeline** — Start at the selected vote. Use **במפה** on a stage, the date menu, **הקודם** or **הבא**. These change the map while keeping the vote open. **כל השלבים יחד** counts how many stages have geometry and shows each distinct shape once with the stage numbers. A repeated shape can accompany a change in budget or status. There is no implied route or claim that works were completed.

## What transferred from the research

The website grew from 119 to 125 decisions. The live catalogue contained 317 place references, including defaults. The 80 decisions with sourced shapes, 24 with names only and 21 with a municipality default require different displays.

| Evidence | Map behavior | Example |
|---|---|---|
| Source identifies a site or reference | Draw the registered geometry in GovMap. Show the recorded limit. | A school point locates the campus. It cannot identify the gate. |
| A layer documents a relevant object | Prioritize the linked object. Show differences with the minutes. | Motor park cell 6759 is about 147 dunams. The discussion mentioned about 156–157. Preserve both figures. |
| Several names share one coordinate | Show one marker with both names. Flag why a separate entrance cannot be shown. | Kahal and Tzofit kindergartens share a registration point. |
| Later or different evidence | Expose its date or role before a resident attributes it to the vote. | The 2023 Daliyot tender is later context for the 2021 cancellation. The street line does not trace the proposed cycle path. |
| A place has a name but no admitted geometry | Keep the municipal outline. Offer a same-name search where possible. Display a warning on selection. | Gamla can name a neighborhood or a facility. Ten decision views offer this optional search. |
| No specific location | Keep the authority boundary and label examples as background. | A staffing decision gets no council-office pin. A related vote can show its own pin only in comparison. |

## Repeat in another municipality

1. Start with the live decision inventory. Join the existing catalogue by municipality, record ID and source revision. Retain the milestone, source digest and pages. Keep aliases and reviewed connections separate from new candidates. Test the exact card list and chronological membership independently.
2. Supply the official jurisdiction polygon and its source date. Transform to the Israeli coordinate grid EPSG 2039. Keep the smaller service search area separate. The current decision controls require a local atlas, an authority shape and a place catalogue. Other cities retain their existing map until these inputs are available.
3. Audit the layer inventory by capability. Katzrin has 33 entries. Of these, 24 hold 229 local objects, four use provider controls including aerial imagery and five open sources for inspection. The menu depends on the current view. Local objects include 142 points, 84 polygons and three lines. The optional same-name search reuses objects and adds no new geographic layer.
4. Check every source marker against the proximity index after a data refresh. Two areas covering 13 references in Katzrin were missing from it. Reuse the existing spatial tests on the available objects. The current rules use containment for a point inside a plan, meaningful overlap for areas and distance limits for public services. A nearby stop is background. It does not establish service availability or a walking route.
5. Use reviewed decision rules for priority and the layer menu for exploration. Preserve the source outline when a filter changes. Automatic selection is limited to one documented context layer. A name search is a literal lookup, has no default markers and never updates the place catalogue. Date-sensitive site notices need an explicit source year.
6. Test the service and the browser separately. Some records have only a map link or a layer download. Requiring both caused a 404 even though the browser already had the location. A calculated camera center is only for navigation. A missing archived source cannot produce a new decision marker.
7. Test a point, line and polygon, including a vote with two sites, a disputed boundary, a date change, a related card switch, a name-only record and a municipal fallback. Check phone scrolling and keyboard access. Look for controls hiding the markers. Keep decision-map controls out of question and address-search views.

## Reproduce the checks

Use the release checkout and its running local website. The commands below target the Katzrin edition. For another prepared city, replace the city argument in both checks and use a fresh summary path.

```sh
ROOT="/Users/igor/Desktop/projects/DocSegmantation/municipal-website-release"
SITE="$ROOT/development/municipal_website"
CHECK="$SITE/verification/katzrin-decision-views"
"$SITE/.venv/bin/python" -B "$CHECK/check-context.py" municipality-katzrin
NODE_PATH="$(npm root -g)" node "$CHECK/check.cjs" http://127.0.0.1:8769 "$CHECK/recheck.json" municipality-katzrin
```

The service check compares record ownership and feature IDs for all published votes. The Playwright check uses the published source pages and geometry, with external network requests disabled. It exercised 125 decisions, 266 comparison links, 259 stage entries, 79 combined timelines, 32 site selections and 2,688 layer toggles. Those counts include repeated sites and stages across views. They measure display coverage.

Separate live browser checks included the motor park, Daliyot, Ohalo, dormitories, school funding, lighting, staffing and the Nahalim school and community center lot. Live GovMap occasionally reported a canceled request during navigation. The tested views reached the rendered state. The complete inventory check does not certify every external tile or provider overlay. The implementation reused the prior place research. No new source labels, document review, independent adjudication or human validation were performed.
