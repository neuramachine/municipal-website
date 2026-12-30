# How to build municipal Reader content

**Start with the questions residents need answered. Keep one history for each local matter and use its reviewed evidence for the decision, project history, questions, map and search.** A council vote can establish authorization. A later record may establish delivery. A current service page may answer a resident without any council vote.

This guide covers a first edition and subsequent updates. It follows Katzrin from the original sources through the unified Reader. The transferable result is a reviewed body of local evidence and resident content. **The present Katzrin build and update tools have city-specific inputs.** A different municipality can finish research while its Reader integration remains blocked. The checks below distinguish those outcomes.

[Worked examples](#two-ways-to-create-content) · [First edition](#first-edition) · [Reader sections](#what-to-write-for-each-reader-section) · [Maps](#maps-and-nearby-services) · [Assembly](#assembling-an-edition) · [Checks](#acceptance-and-updates) · [Katzrin evidence](#what-was-checked-in-katzrin)

## How to start another municipality

For a blank town, use the first two rows below to decide what to research. For a town with existing material, start by finding the last accepted edition and [checking what changed](#update-an-existing-municipality).

| Task | What to leave behind |
| --- | --- |
| Identify the authority and map out who decides, pays and operates each service. | A dated list of responsible bodies, official archives, years, document types and gaps. |
| Screen the whole authorized inventory. Choose one consequential matter with several stages and one everyday service. | A coverage record, two traceable examples and a list of other matters to investigate. |
| Follow each matter from the original evidence to the latest supportable answer. | A reviewed history or service answer, exact citations, verified relationships, rejected matches and a named next source for each important gap. |
| Extend across the inventory. Reuse each finding wherever it helps residents. | Linked decisions, projects, questions, overviews, places, money and roles. Explain omissions. Reconcile the menu, topics and search with the answers. |
| Check the edition in isolation. | Verified content, coverage limits, remaining integration work and a clear statement of which Reader, if any, was tested. |

Reuse the research questions, evidence requirements and checks. Derive the local subjects, locations, wording and number of entries from the town itself. A regional council, for instance, may fund a school in one locality that serves several others. Verify the site, payer, catchment and transport eligibility separately before answering a family in another locality.

Before any Reader editing, follow the [worktree and visual checks](#what-counts-as-complete). The examples below use existing local files and do not require editing or starting a service.

## Two ways to create content

### A family asks when new classrooms will open

The Katzrin licensing authority returned to the same school expansion three times. The application **4530-7/2025**, building file **315/4530** and explicit references to earlier meetings connect the records. The common school name alone would also find unrelated budgets and temporary classrooms.

| Original evidence | What belongs in the history |
| --- | --- |
| [12 January 2026, item 4, physical page 6](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/sources/session-01-26-permit.pdf#page=6) | Conditional approval of a two-storey addition with two protected spaces. |
| [27 July, item 1, page 3](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/sources/session-08-26-permit.pdf#page=3) | The revised application also covers protection for the existing building. |
| [3 November, item 12, page 14](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/sources/session-11-26-permit.pdf#page=14) | The decision says “לאשר את הבקשה” and lists conditions for the permit. Three portable structures were already on site. Counting three new classrooms would mislead families. |
| [Committee register captured 12 December](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/sources/open-4530-7.2025.json) | The register showed five requirements still open and no permit at that check. It lists the decision letter separately. That administrative event adds context without creating another vote. |

**What a parent can use** — “הרחבת בית הספר אושרה בתנאים. בבדיקה ב־12 בדצמבר 2026 עדיין לא הופיע היתר בתיק. אין במקורות שנבדקו מועד לפתיחת כיתות חדשות.” This is an illustrative summary of the saved evidence. A signed permit, work-start approval, handover and the school’s placement notice would answer different follow-ups.

**What the map can show** — The minutes give parcel 103 and the register gives 605 in block 201000. The [place review, N4](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/validation.json) supports a named school point. The relationship between the parcels and the new wing’s footprint remain unresolved. Use that precision even when more detailed polygons are available.

**How to trace it** — In the [research input](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/release.json), follow issue `katzrin/noam-wing` to stage `katzrin/noam-wing#nov` and record `intake-kz-noam-wing-nov`. The same record owns an evidence passage, a short decision brief and a place link. Answer `katzrin/noam-wing:readiness` uses several stages. Its first indexed part, `katzrin/noam-wing:readiness#1`, links to the November original. The [follow-up list](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing/follow-up.json) names the record needed next, its custodian and the answer to revisit.

### A resident asks how to receive a bill by email

The [archived municipal page](/Users/igor/Desktop/projects/DocSegmantation/municipal_data/sources/katzrin/originals/רישום%20לקבלת%20ארנונה%20במייל.html) described registration and removal through an external link. The saved service answer reports those instructions and says submission was unverified. Its decision list is empty. In the package, `service-question` with ID `katzrin/service-mail-bill` and a reviewed service lookup both point to `doc-049c54a8914ed012c950`.

For another town, find its own service owner, instructions and effective period. Keep the page text, exact link destination and check date. Verify a link before making it actionable. Do not submit a form to test a description. If the page changes, revisit both the saved answer and the lookup.

## First edition

### 1. Identify the authority and the baseline

Fill in these facts once in the working notes or the existing snapshot. Record unknowns explicitly.

| Input | What to establish |
| --- | --- |
| Identity | Registry code, official local and English names, archive name, Reader ID, aliases in relevant languages, authority type, constituent localities and jurisdiction. Match against the authority catalogue and existing Reader records. |
| Responsibility | Which council, committees, planning authority, development company, regional partners and service operators can establish each fact. Record their official websites, document repositories and approved hosts. |
| Scope | Cutoff and time zone, years and document types in scope, target audiences and languages, authorized sources, permitted processing, spending and stopping limits. |
| Baseline | Exact archive membership, source hashes and access rights, prior accepted research and Reader editions, current questions, unresolved leads and exclusions. Record zero where verified. Leave missing inputs unknown. |

For example, Katzrin uses code `4100`, registry name `Qazrin`, archive name `Katzrin`, Hebrew `קצרין` and Reader ID `municipality-katzrin`. Deriving one identifier by transliterating another would miss records. Keep an authority separate from a settlement, a neighboring authority and a regional service area.

For a blank town, inventory the archive before choosing a topic. Where material already exists, reconcile its stable IDs and start with the last accepted revision. A municipality can have archival decisions and no unified Reader edition.

### 2. Build the source inventory

Use the [Collection Desk](/Users/igor/Desktop/projects/DocSegmantation/municipal_data/collection/README.md) to inspect the registered authority, years, available originals, missed sources and holds. Preview the scope before any authorized collection. The Simple view can omit older, undated or previously saved URLs. Check existing files and revisions separately. Preserve the frozen inventory and record later captures as dated additions.

**The most important Katzrin finding for a new town** — Only 64 of the 120 registered decision originals matched the central corpus by exact SHA-256 at inspection. Of the other 56, 54 came from the separate planning committee portal. Those 54 supported 159 decision records. A search limited to the central corpus would miss the exact evidence for nearly half the decisions. Different file versions may still describe the same meeting.

| Question to investigate | Where to look and what to retain |
| --- | --- |
| What did the responsible body decide? | Full council and committee minutes, special sessions, signed decisions, appendices, amendments and rescissions. Reconcile meeting sequence numbers, coverage years, duplicate editions and missing attachments. |
| What has actually been delivered? | Planning and licensing portals, tender rounds, amendments, awards, contracts, work orders, inspections, completion records and dated operator notices. Search both before and after the first known event. |
| Where did the money go? | Approved and revised budgets, capital accounts, grants, audited accounts, execution tables, transfers, invoices and payments. Include national funders and municipal companies where relevant. |
| What can a resident do? | Official service pages, published forms and conditions, responsible offices, notices, school registration, operator information, schedules and accessibility details. Preserve the meaningful page section, heading and destination. |
| What is changing across the town? | Local consultations, aggregate service requests, audits, official statistics, regional programmes, sector registers and business sources. Check locality rows and time periods. A national survey can suggest a question but cannot measure local demand. |

Search by exact identifiers, former names, alternate spellings and languages. Preserve leading zeros, punctuation, issuer, year and version. Search the local collection first. For an unresolved consequential question, follow the responsible publisher’s original or an authorized external source. Record the discovery route separately. Search snippets, reposts and directory entries are leads. Trace apparent corroboration to the originating source.

**Coverage output** — For each body, year and source family record what was expected, found, searched, read on original pages, independently reviewed, admitted, held and still missing. Distinguish documents from meetings, agenda items and actions. Track unreadable scans and inaccessible sources separately. A missing year or zero extracted decisions calls for investigating coverage before making a claim about activity.

### 3. Establish what can be used

Keep original bytes unchanged. For each source retain its stable ID, full hash, issuer, URL, capture date, version, document type, language, date roles, permissions and exact locator. Use physical PDF page numbers, workbook sheet and cells with headers, HTML section and quoted span, or geographic feature and layer IDs. Preserve the original passage with enough surrounding context to interpret it.

- **Source access.** Check archive, inspection, processing, indexing, model access, quotation, viewer and public use separately. Apply current restrictions to aliases and replacements. A catalogue entry can be useful even where passage search is unavailable. Withhold private details and unsupported fields.
- **Reading.** Inspect rendered pages, including table headings, handwritten outcomes, continuations and references. OCR can locate a passage. A scan without usable, permitted evidence stays on hold. Follow the [English semantic extraction gate](/Users/igor/Desktop/projects/DocSegmantation/docs/semantic_extraction_workflow.md) for that pipeline. Save the initial translation and have a separate Codex reviewer verify it against the original language and page images before extraction. Recheck names, numbers, units, negation, clauses, roles and omissions.
- **Review.** Save each proposed fact or label and reasoning first. Give the independent reviewer neutral IDs, originals and the same rules in a clean context, withholding the proposal and expectations. Compare after the reviewer records a judgment. Adjudicate only disagreements and explicit uncertainties against the originals, once. Preserve initial, independent and final readings, evidence, reasons, uncertainty, review method, visibility and any adjudication.
- **Admission.** Use `confirmed` or `corrected` material within its reviewed scope. Leave dependent claims out for `unable_to_judge`, `validation_not_run` or `validation_incomplete`. Explain what is missing. Keep AI judgments and human review separate. Reuse a prior review only while the evidence, meaning, rules and scope still match.

Use code to check IDs, hashes, permissions, page existence, amounts and references. Researchers decide what an action means, whether two records concern the same matter and whether an answer overstates the evidence. A well-formed record can still be wrong.

### 4. Reconstruct each matter

Start with a locally consequential question, a real meeting item or a service gap. Keep the full inventory visible so less prominent subjects can be accounted for. Keep one stable issue per identifiable matter. Record aliases, responsible bodies, affected residents, identifiers, places, last confirmed step and what would settle the next open question.

1. **Read the whole item.** Separate the agenda, recommendation, speaker’s account, motion and operative disposition. Capture the body, meeting date and role, item number, exact action, vote if recorded, conditions, funding, named places and evidence pages. Keep a single vote on a package together with its distinct lines. Preserve separate votes or separate committee and adopting-authority actions.
2. **Decide what qualifies.** Only an original municipal meeting protocol can support a formal decision entry here. Check the responsible body and meeting date in the original. Approval of previous minutes is its own action. Preserve recommendation, rejection, deferral and removal as such. A discussion, proposal, report, draft or referral does not establish final authorization. Keep procedural outcome, subject, topic and review status separate. For example, approval is an outcome, a capital-budget increase is a subject and education may be the topic.
3. **Trace the consequences.** Follow the same budget number, plan, building file, tender round, operator or site backward and forward. Seek a competing explanation such as a neighboring plot, another bid round or similar grant. Record rejected matches and why. A recorded milestone may be a document with no decision ID.
4. **Explain relationships.** Record both stable endpoints, direction, dates, evidence on both sides, what connects them, why it matters and the limit. Separate history, dependency, comparison and background. Sharing a meeting or a broad topic is insufficient. Rank direct follow-ups first, then a documented shared project, site or service, then close comparisons. The related list shows up to nine distinct decisions. Keep the complete set of reviewed links in the graph.
5. **Stop with a useful gap.** When the question is answered, authorized limits are reached or searches return the same sources, state the last verified fact, the missing record, likely custodian and trigger to revisit. “No handover record was found in the material checked” leaves open what happened on site.

Before assigning a new ID, check existing decisions and entities. Reuse a person, body, facility, contract, plan, account or service only when the identity matches. Store the admitted action before computing decision links and answers. One admitted action leaves the other agenda items open until each is accounted for. Track unreadable and held items by document and continue with independent material.

## What to write for each Reader section

Write in the residents’ language, using plain Hebrew for the current Reader. Lead with the answer, name the affected people and place, give the relevant date and explain the practical limit. Keep each paragraph tied to the source that supports it. Use the selected minutes for what was decided, then local follow-up evidence and relevant external records. Identify interpretation explicitly. Where a hypothesis genuinely helps, mark it `השערה לבדיקה`, give a plausible alternative and say exactly how to check.

| Section | Editorial work | What to check |
| --- | --- | --- |
| **Decisions · החלטות** | Give the action a specific title and short summary. Preserve the original passage, qualifiers, recorded vote, evidence page and date role. Any additional brief needs a title, what changed, who is affected and why it matters or what remains open. | The summary, underlying decision, evidence viewer and date agree. Conditional approval remains conditional in every view. |
| **Projects and topics · מיזמים ונושאים** | Build the issue from its seed, latest supported stage, status, place, affected people, reason for connecting records and remaining gap. Show dated progress and attach supporting documents to the relevant stage. | A chronological decision history uses explicit, ordered decision milestones. Distinguish the wider event history, where a tender, report or letter can supply context. Keep undated events undated. |
| **Overviews · סקירות** | Start with a practical question spanning more than one record. Give the conclusion, evidence sections, comparison if useful, links to deeper questions, remaining uncertainty and update history. | A local story follows one matter. A cross-topic story can connect separate projects through a resident need. Explain which dependencies are proven and which schedules or budgets remain separate. |
| **Subjects · תחומים** | Group decisions and questions under reviewed, plain-language categories. Retain aliases and one meaningful primary subject where supported. | Every topic has an appropriate parent, every assignment resolves, and ambiguous items can remain unclassified. Revisit assignments after title or passage changes. |
| **Areas · אזורים** | Explain what a location has to do with each decision or question. Include named sites, local services, comparisons and directions only to the precision supported. | The point, line or boundary depicts the right object. Nearby services and orientation markers are clearly distinguished from the subject site. |
| **Money · כסף ומימון** | Trace named accounts through proposal, authorization, transfer, commitment, payment and delivery. Show the purpose, counterparty where documented, dated steps and open balance or gap. | Match period, units, currency, scope, VAT basis and funding share. Show the calculation and denominator. Keep flows separate from balances and avoid counting transfers or repeated grants twice. |
| **People and bodies · מי במועצה** | Use dated public rosters for roles. Use the relevant minutes for each documented proposal, vote, abstention, recusal or action. Link the role and the action to their own evidence. | A roster alone proves no vote. Attendance, a common name or a shared address cannot establish support, a conflict of interest or misconduct. |
| **Questions and services · שאלות** | Choose questions from local needs, material choices and useful answers. Add service instructions, eligibility, exceptions, dates and verified public channels where available. | A practical service answer can stand alone. Open the linked decision only when it actually supports the answer. Keep historical details dated and do not promise current availability. |

### Questions, menus and deeper reading

Build the set of questions from two directions. Read the records for actions that affect residents. Then look for important needs the records leave unanswered. Ask what a family, renter, business owner, older resident or person with limited mobility could actually decide from the information. Keep the locally relevant audiences and collect missing evidence before expanding the menu.

For example, start with “What has changed in access to childcare this year?” A budget can answer how much was authorized. A service notice may answer where registration opened, for which ages and until when. Capacity requires a dated count of places. Availability today requires current evidence. Keep each conclusion attached to its own evidence even when the overview combines them.

1. Write a question that makes sense to a resident who has never heard the project name. Put the most useful answer first. Keep each materially different question separate. Add aliases for search without repeating the same answer across the menu.
2. On a decision, lead with what the body decided and any conditions, then the strongest linked questions about cost, timing, eligibility, delivery or accountability. For the resident menu prioritize broad usefulness, time sensitivity and household impact. For the decision menu prioritize important choices and unresolved oversight. Rank by the substance of the latest evidence. A new download date does not make an old fact recent.
3. Write a short lead, then individually sourced sections for the wider view. In the investigation view make it possible to compare the exact passages, see what changed and identify shared sources. A comparison needs compatible units, clearly labeled columns, sources for each side and a stated limit. Keep a conflict visible even if the comparison is withdrawn.
4. Check the **destination** of each menu entry. An ordinary `question` points to a saved answer with parts. A `council-question` belongs to an issue. A `map-question` or `renter-question` resolves in geography. A `service-question` or `comparison-question` carries its answer in menu details. Verify the comparison’s component questions as well. A menu can be a curated subset of a larger answer collection.

### Maps and nearby services

- **Read the geography from the evidence.** Inspect every relevant budget line and agenda boundary. Separate the actual site, a planned site, an operator’s office, a landmark, an area-wide measure and an unknown location. One decision can have several sites. Exclude letterhead addresses and neighboring agenda items.
- **Resolve identity and shape independently.** Use the relevant official layer or register, such as GovMap, the planning authority, school registry or transport feed. Check municipality, plan, lot, block, parcel, address, local aliases and version. A named place search can corroborate a facility. A map viewport cannot establish its boundary. Retain the provider, feature ID, date, source version, geometry, coordinate system, query extent, review and precision limit.
- **Choose the location that answers the question.** Use a verified facility point, route line or area polygon. Preserve holes and separate parts. The Israeli local map uses EPSG:2039 for metric geometry. Use GovMap `displayGeometries` for selected polygons. If the site is unknown, keep the decision visible and label any municipality-wide fallback as orientation only. Exclude it from site coverage. A council office address cannot locate the work.
- **Check the calculation.** State whether distance is from a boundary, centroid or entrance. A straight line establishes neither walkability nor enrollment. For “all nearby”, cover the full search area, page through results and deduplicate features. Record clipped, missing and unqueried layers. For buses, match stop code and location, feed version, service date, calendar exceptions, direction and boarding rules. A saved timetable describes scheduled service only.
- **Check the connections both ways.** A question should open its own map and sources. A place should lead back to the correct question, record and stage. Check that a general landmark cannot replace a more precise reviewed site. Repeat after a geometry, answer or source change.

## Assembling an edition

### Find the right inputs

These links point to the local examples on this Mac. For another installation, use the same relative paths under its research project and verified website checkout. Recheck the active version and data locations before working.

| Location | What it owns |
| --- | --- |
| [Archive](/Users/igor/Desktop/projects/DocSegmantation/municipal_data/database/corpus.sqlite3) and [originals](/Users/igor/Desktop/projects/DocSegmantation/municipal_data/sources) | `municipal_authority_catalog`, `documents`, `source_urls` and `pages`. Establish authority, membership, revisions and access. A document in the inventory may have no searchable pages. |
| [Research graph](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_corpus_research/data/research.sqlite3) | Entities, relations, geographic evidence, searches and explanations. See the earlier [research instructions](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/prompts/municipal-resident-research.md) and [connection examples](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/prompts/municipal-connection-learning.md) for investigation methods. Their delivery procedures refer to earlier surfaces. |
| [Research directory](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh) | City studies, originals, research results and prior importers. The [pilot database](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3) holds Katzrin’s assembled histories and questions. The [expansion database](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/progress_expansion/decisions.sqlite3) covers different cities. Check `collection_config()` in [preview.py](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_intelligence_refresh/progress_expansion/preview.py) to locate each city’s records and source registry. |
| [Website development tree](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development) | Under `development/`, `municipal_intelligence_refresh` supplies Reader data adapters and geographic inputs, `municipal_website` owns reviewed data and packaging, `municipal_unified` assembles the visible catalogue. Use the [workflow](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/AGENTS.md) for the actual working location. |
| [Saved Reader example](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident) | Frozen outputs for inspecting the complete chain. Its `research.sqlite3` is a packaged search index. The research graph and the pilot database have different schemas and purposes. |

For a read-only first inventory, run this from the research project root with the **registry code** substituted. A blank result calls for resolving the identity. A matching authority with zero documents needs collection work. Inspect aliases and supplementary registries separately.

```sh
sqlite3 -readonly -header municipal_data/database/corpus.sqlite3 "
SELECT a.authority_code, a.registry_name_he, a.registry_name_en, a.municipality,
       d.retrieval_status, count(d.id) AS documents,
       count(DISTINCT d.sha256) AS distinct_file_hashes
FROM municipal_authority_catalog a
LEFT JOIN documents d ON d.municipality = a.municipality
WHERE a.authority_code = '4100'
GROUP BY a.authority_code, a.registry_name_he, a.registry_name_en, a.municipality,
         d.retrieval_status
ORDER BY d.retrieval_status"
```

### Turn a reviewed study into connected records

Keep a dated candidate separate from accepted data. The [school expansion study](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/noam-wing) shows the evidence needed for one subject. Read `snapshot.json`, `coverage.json` and `screening.json` to establish scope, then inspect `sources/` and `pages/`. Compare `initial.json`, `review-input.json`, `independent.json` and `validation.json`. Inspect the money and geography checks where applicable. Follow `release.json` into the receiving records and retain `follow-up.json` and `verification.json`. Older studies use different file names. Preserve the evidence and decisions behind these steps without creating empty files to match the example.

| In the reviewed study | In the research or preview database | Required link |
| --- | --- | --- |
| Original and reviewed passage | `sources`, `web_checks`, the city registry selected by `published_preview_cities.registry_path`, decision evidence and claims | Source ID → exact file hash → physical pages or precise locator → review. Preserve an explicit version mapping for any authorized replacement. |
| Decision | `published_preview_decisions` for this route, `protocol_decision_types`, `protocol_decision_subjects` and the matching presentation episode | Bind record ID, municipality, source, original text, date and role, action, title, summary, pages, topic IDs, review reference and evidence ID. Check the [procedure taxonomy](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/protocol_procedures/taxonomy.json) for disposition and the [subject taxonomy](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_types/taxonomy.json) for what the item concerns. |
| Matter and dated events | `issues`, `milestones`, `records`, `preview_context_documents` | Issue ID → ordered stage IDs → evidence. Link an actual decision through its record ID. Mark context explicitly. A record can inform more than one issue. |
| Continuity and related material | `links`, `preview_pairs`, `published_preview_histories`, `nodes` and `edges` | Use stage IDs for event links, decision IDs for related pairs and selected chronological stage IDs for a decision history. Check direction and municipal identity at both ends. |
| Answers and stories | `questions`, `published_preview_stories`, `published_preview_overviews`, `research_scenarios`, `published_cross_topic_stories`, `scenario_question_index` | Keep question ID, city, issue, category, title, answer, ordered parts, records and citations. Each part carries the wording, basis and evidence. Resolve the lead question and every section of a story. |
| Comparisons and background | `research_financial_checks` and `scenario_sources` | Save the original amounts, calculation, comparison and review reference. Tie scenario evidence to the relevant role, publisher and locator. |
| Discovery and audit | `menu_questions`, `menu_question_years`, `menu_source_files`, `research_results` | Resolve the composite key `(city, kind, id)`, audience, rank, aliases, references, relevant years and detail. Retain the named research inputs with their hashes. |

Check the target’s existing route before importing. For example, Tel Aviv had 38 original live decision records and 123 menu entries here despite zero rows for it in `published_preview_decisions`. Neither geography table had a Tel Aviv edition. Counting one table would give a false picture of both the work already done and the work still needed.

Use the [first Katzrin importer](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_refresh/apply_release.py) and [later subject importer](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-context-refresh/publish.py) to understand how the records fit. **Do not replay historical scripts on a shared database.** The first fixes the city, [menu publication](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/question_menu/publish.py) clears the menu table before rebuilding, and [narrative preparation](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_intelligence_refresh/katzrin_narratives/prepare.py) applies a fixed series. Where a city-scoped importer exists, verify it on an isolated copy against the intended parent. Compare added, changed and removed IDs, repeated imports and other cities’ rows before accepting the result. Where it does not exist, retain reviewed inputs for separate integration.

### Supply the material that a decision import leaves out

Work from the same reviewed source versions for each of these outputs. Check the owner in the version being prepared.

1. **Geography and local map.** The [research example](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/resident_geography/katzrin) holds the layer inventory, measurements, question and renter reviews, decision originals and `release.json`. [Geography publication](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_intelligence_refresh/resident_geography/publish.py) binds these to same-city records and archived evidence in `resident_geography`, `resident_geography_decisions` and `resident_geography_edges`. Then [local_maps.py](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_intelligence_refresh/resident_geography/local_maps.py) uses [local_sources](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_intelligence_refresh/resident_geography/local_sources)/`<slug>/geography.json`, `presentation.json` and the referenced evidence file to compile `resident_local_maps`. Check address corrections, place bindings, event and interest layers, directions, connections and map stories against local evidence. Carry the matching map capture into packaging. Use the [unresolved-place queue](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_map/unidentified_places/README.md) for gaps.
2. **Subjects, relationships and decision briefs.** In [website data](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/data), `question-subjects.json` and `reader-relationships.json` connect subjects, questions and maps. `decision-briefs.json` supplies additional summaries. [resident_content.py](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/macos/resident_content.py) binds them to the exact timeline, presentation and source editions. [decision_comparisons.py](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/macos/decision_comparisons.py) assembles dated steps, chains, groups and conflicts. Withhold an unsupported brief or comparison. Revisit changed claims before renewing their source bindings.
3. **Service and document answers.** Prepare the five lookups below, retaining the city, document ID, full hash, passage or page and review. Check each result against the original rendering and the applicable [specialist checks](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/verification). The current [package check](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/macos/manage.py) requires all five to contain same-city records matching the approved citations.

| Lookup under `municipal_website/data` | How to create an entry |
| --- | --- |
| `municipal-directory.json` | Verify the office, role, permitted public contact fields and relevant date from the official directory. |
| `municipal-services.json` | Extract the task, eligible person, requirements, channel and exceptions from the exact service instructions. |
| `municipal-tenders.json` | Associate the correct row, tender number, issuer, round, dates and amendments. Read headers and neighboring rows. |
| `construction-pages.json` | Match the application and file, requested work, authority, decision, conditions and actual permit status. |
| `reviewed-pdfs.json` | Preserve a difficult passage or table with its header, row, cells, units and qualifications from the physical page. |

4. **Town-wide analysis, finance and roles.** Select useful local questions, reconstruct the accounts and obtain dated rosters and minutes. For national series use the reviewed authority and national rows in `municipal_statistics`, retaining publisher, period, population and units. Check the [statistics export](/Users/igor/Desktop/projects/DocSegmantation/municipal_data/expansion_2020/national_statistics/export_reader.py) against that review. In the saved edition, [city-questions.js, national-statistics.js, finance-cases.js and duty-records.js](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/source/development/municipal_reader/site/progress-timeline) carry content. Also inspect `municipal_resident/broad.js`, `municipal_unified/studies.js` and `question-views.js` for specific wording, source routes and case IDs. The local development checkout also has a separate path through `reader-sections.json` and `reader_sections.py` for these four modules. Confirm which path is active. A generated `reader-panels.json` reflects the displayed material and cannot independently prove it.
5. **Other facts and search.** Check `reader-facts.json`, `reader-pages.json`, `reader-observations.json` and `reader-public-images.json` for referenced evidence, observations and approved excerpts. Keep asking rents distinct from signed leases. Apply current access restrictions to page text, images and quotations. Build search from the accepted edition and its permitted passages. Preserve citation links from every indexed part. [Optional enrichment](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/ENRICHMENT.md) supplies additional reviewed search material. A search hit or a generated answer cannot validate the claim that produced it.

### Follow the content into the Reader

The [unified catalogue](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_unified/catalog.js) combines several inputs. Check the exported files and the served responses for the exact same edition.

| Reader input | File under `site/resident/` | Reconcile |
| --- | --- | --- |
| `/progress-timeline/reviewed.json` | `timeline.json` | Issues, events, links, saved answers, parts, menu destinations and evidence. The large answer collection is here even when `answers.json` and `guidance.json` are empty. |
| `/api/presentation?research=1&progress_preview=1` | `presentation.json` | Decisions, reviewed descriptions, subjects, scenarios and related records. |
| `/api/resident-content` | `content.json` | Decision briefs, comparisons, source bindings and suppressed conflicts. |
| Geographic views | `geography.json`, `local-map.json`, `map-base.json` | Selected objects, layers, source versions, questions and the record IDs remaining after filtering. |
| Evidence viewer | `corpus.sqlite3`, `official-sources.zip`, `publishers.json`, `evidence-aliases.json` and `official-web.json` | Approved original or authorized equivalent, exact page, permission and retained web copy. Resolve a replacement using the version evidence in `packing-parity.json`. A matching title is insufficient. |
| Retrieval | `research.sqlite3`, `reviewed-search.sqlite3` and `source-text-cache.zip` | Saved answers, lexical and vector indexes, permitted excerpts and links must all use the same edition. Exercise a source-only search and a question with no supported answer. |

**What currently blocks a second town’s package.** [build_resident.py](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/macos/build_resident.py) selects Katzrin, its publisher hosts and map paths. The gateway, resident server, editorial data, [update inputs](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/updates/inputs.py) and some tests also assume Katzrin or an existing parent edition. A multi-city research preview can work without a reviewed local map. This package requires one. If a required dataset is genuinely unavailable, report the gap and retain the reviewed study. Never fill it with another town’s data or placeholder records. Enabling a new town in these components requires separately scoped engineering and independent checks on that town.

## Acceptance and updates

### What counts as complete

| Result | Evidence required before claiming it |
| --- | --- |
| **Research complete for the stated scope** | Every in-scope body, period and original is accounted for. Each proposed claim, connection, answer and location has a source review or an explicit hold. Report meaningful coverage gaps and what evidence would change the answer. |
| **Content ready for integration** | The target records, evidence, edition history and remaining gaps are recoverable. Every visible claim has permitted evidence. IDs, pages, dates, permissions, review status, internal links and source versions reconcile. Other municipalities remain unchanged. |
| **Reader verified for this town** | The correct candidate loads. Residents can find the content, follow the history, inspect the cited original and return to the same selection. Required data, layout, browser, search, map and failure checks pass. Record any visual differences awaiting Igor’s approval. |
| **Release qualified** | The exact candidate and rollback have passed the applicable independent checks and scope approvals. Deployment and publication require their own authorization and verification. |

For Reader content and evidence edits, follow the [separate worktree rules](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/AGENTS.md). Inspect the base and existing work first. Run the following before edits and before handoff. For a separately authorized content commit, also run the checker with `--staged` in the receiving checkout. Respect the supported JSON and evidence directories. Leave shared preview data, code, tests and protected references untouched.

```sh
cd /Users/igor/.codex/worktrees/katzrin-dual/reader-content/website
python3 /Users/igor/.codex/worktrees/katzrin-dual/website-updates/check-content.py
```

For a candidate using the progress database, this read-only check runs from the website root. Substitute the actual candidate database. Compare its counts with the expected story list. A zero count can mean the underlying table is missing. Without a matching `--origin` this checks stored histories only.

```sh
python3 -B -m development.municipal_intelligence_refresh.progress_expansion.release_check \
  --database /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3
```

**Check the paths residents actually use**

- Compare expected and exported IDs, menu order and destinations, each answer part, evidence versions, filtered decisions, story sequence and map bindings. Use [packing parity](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/packing_parity.py) and [readiness checks](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/readiness.py). Inspect the actual rendered pages behind representative citations. A match between two exports can preserve the same mistake.
- In an authorized preview, verify the source fingerprint and edition. Check the research preview on `8769` and graph on `8785` where applicable. For a Reader change follow the [UI rules](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_unified/UI.md) **before editing**. Check the managed Reader on `31982` and unified preview on `31990`. Capture comparable desktop and phone views before and after. Run `local-rag.command --check`, `check.cjs`, `check-brief.cjs` and the `check-presentation.cjs` captures, comparison and approved-reference check. Report each failure and show changed pairs. Only Igor can approve a new reference.
- Walk a difficult decision from a plain-language search to its brief, wider history, linked question, exact page, map and back. Open a service answer with no vote, a financial comparison, a person’s documented role and a second city as a control. Test Hebrew aliases, a numeric ID, deep links, reload and keyboard navigation. Record the environment and tested examples.
- Check a missing source, changed edition, withdrawn permission, unresolved place, conflicting date and unsupported question in isolated fixtures. Expect a specific limitation or withheld material. Check for another municipality’s names, contacts, sample questions, hosts, routes, geometry and fallback answers. Preserve real regional connections with their documented scope.
- For a release, follow the [Mac procedure](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/macos/RELEASE.md), [G1 checks](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/verification/G1.md) and [independent automated review](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/deployment/verification/AUTOMATIC_REVIEW.md). A Katzrin-specific test cannot certify a different town. Preserve failed candidates and the previous working edition.

### Update an existing municipality

1. Compare the accepted baseline with the next complete inventory. Include older records found late, amended pages, supplements, reclassifications, withdrawals, changed permissions and unresolved leads. A check of the latest meeting date alone misses corrections.
2. Route the change to the right owner. [Decision Desk](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/README.md) separates reviewed formal actions, validated-English extraction and direct Hebrew candidates. [Private subject research](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/municipal_research/stories/README.md) can extend a history or produce an overview without a vote. [Website Updates](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/updates/README.md) compares retained and proposed material. [Official page review](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/OFFICIAL_REFRESH.md) and [weekly checks](/Users/igor/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/weekly/README.md) cover changing web evidence. Confirm town support and permissions first. A scan, private proposal or approved source does not authorize public use.
3. Follow the selected workflow’s limits, signed inputs and independent source reviews. Keep unreadable pages, unsupported referrals and uncertain requests on hold. Do not resubmit a job with an ambiguous receipt. Reuse unchanged work. For changed evidence trace the source to each claim, stage, dependent answer, brief, comparison, subject, map, lookup, panel and search entry.
4. Compare the retained and proposed answer side by side. Distinguish a new event from a correction of the old one. For the school example, a later permit could close the permit question while the opening date stays unknown. Retain the historic decision and date. Retire obsolete present-tense wording wherever it appears.
5. Recheck the affected paths and controls against the exact parent. If the parent changed, reconcile before applying. Keep earlier evidence and a working rollback. Report changes by municipality and period, what residents can now learn, what remains held and which environment was verified.

## What was checked in Katzrin

### How the collection grew

- **First pass.** The [starting comparison](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_refresh/before.json) showed no Katzrin records in the ordinary and preview city lists. The [5 December 2026 inventory](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_refresh/inventory.json) listed 1,590 active documents, including 282 without indexed pages. The [first edition](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_refresh/release.json) admitted 31 decisions and contained 15 topics, 68 stages and 84 questions. That frozen inventory differs from the current archive.
- **Depth and discovery.** The [resident guidance](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_guidance), [connections](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_connections), [resident outcomes](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/resident_outcomes), [gap review](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_gap_review), geography and [question menu](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/question_menu) added practical follow-ups and routes to answers. [Narrative editions](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin_narratives) joined evidence across services, money, community, facilities and public space.
- **Subject studies and corrections.** Subsequent investigations followed housing, industry, transport, energy, utilities, [commercial evidence](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/commercial_evidence) and [public investment](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment) into specific outcomes. The [connection audit](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/connection-audit/release.json) records 97 removals. Reconsider earlier links when better evidence appears. The final totals below overlap these studies and cannot be reconstructed by adding their counts.

### Saved edition inspected on 30 December 2026

The [local candidate manifest](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/release.json) identifies commit `2c21c51d99fc4623fc93718299ce9a4bcaf6797c` and snapshot `2943c3f465a44db05323784591f2c258b50b67cb85ff4e75dd89543ea035acc4`. These figures describe a worked example. Choose coverage for another municipality from its own responsibilities, evidence and residents’ needs.

| Evidence | What was found |
| --- | --- |
| Research records | All 1,675 stored research payloads across cities matched their stored hashes. A separate check matched 66 relevant release files, including shared work, and 10 narrative editions to local files. |
| [Active source registry](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/katzrin-public-investment/development-orders/source-registry.json) | All 120 originals matched their registered hashes. The exact files outside the central corpus supported 161 of 331 decisions. Check supplemental archives before estimating what is missing. |
| [Presentation](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/presentation.json) | 331 decisions matched the research records by ID and evidence, 330 directly and one through a documented publisher rendering. The edition records independent Codex review and no human review for these decisions. There are 33 subject nodes and 100 stories, 43 local and 57 cross-topic. |
| [Timeline](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/timeline.json) | 180 issues, 871 events and 527 directed links. The stored local history check covered 43 stories and 91 decision references. There are 983 saved answers with 2,726 parts, comprising 516 resident, 455 guidance and 12 overview answers. |
| [Question coverage](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/question-coverage.json) | 1,046 menu entries, 558 for residents and 488 for decisions. By type there are 922 ordinary, 44 service, 27 comparison, 22 council, 22 map and 9 renter entries. No unavailable destinations were listed. |
| [Geography](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/geography.json) | 133 geographic questions plus 9 renter questions. Of 331 decision entries with place links, 86 had orientation links only and 13 mixed orientation with other links. All 20 marked `unreviewed` in the place review had orientation links only. Review of the decision and verification of its site are separate. |
| [Additional editorial material](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/content.json) | 10 decision briefs, 24 comparison steps, 9 chains, 7 groups and 5 conflicts. Separately, the offline panel export yielded 12 town-wide insights, 8 finance panels and 29 people or body panels. |
| [Packaged evidence and version checks](/Users/igor/.codex/worktrees/katzrin-dual/unified-release-1229/repair/unified-live/candidate-2c21c51d/site/resident/packing-parity.json) | 423 package files and snapshot checked. All 2,341 cited files matched their hashes. Checks included 597 version records, 906 source hashes required by question data, the five lookups, subject relationships, the derived briefs and comparisons, and the reviewed statistics export. File integrity does not establish passage accuracy or searchability. |

**Limits of this review.** I traced the content-producing paths, checked stored relationships and inspected original evidence for the worked examples. I did not independently reread every municipal claim, build a second municipality, run a new browser qualification or verify the public site. The managed development Reader pointed to a different edition. The saved candidate has `resident_scope_approved: false` and the normal package verifier rejected it for missing approval. It is useful for tracing the content and cannot serve as an approved release.
