# Municipal collection desk

Open [the local desk](http://127.0.0.1:8817/) or double-click [Open Collection Desk.command](Open%20Collection%20Desk.command). The launcher starts the desk only. It leaves the public website, existing explorer and collection switches alone. Local mode needs no model or API credits. Optional planning can use the linked OpenAI API project or signed-in Codex.

## Start and stop collection

Open [Collect](http://127.0.0.1:8817/#collect). Opening the desk, viewing history and previewing a scope never start work. The default is Complete collection from 2023 through the current year. Model calls and archive writes start off.

1. Check one or more municipalities. Search by English or Hebrew name or code, or filter for a missing evidence type. **Select all** adds all current matches and retains earlier checks. **Selected only** shows your list after you clear the search. **Clear selection** removes all checks. The gap filter selects municipalities only. Select document categories or an open coverage target. The target supplies the relevant categories and intersects open years with the date range. A planning or programme inventory gap covers years from 2023.
2. Enter **Custom document types** as comma-separated phrases in the source language. A phrase in a title or decoded URL qualifies alongside the selected categories. These phrases guide discovery and never create verified labels. Add optional topic phrases and exclusions. These are case-insensitive substring searches in the title and decoded URL. For a verified import the reviewed title, topics and year are also used. When both filters are present, a category or custom type must match and at least one topic must match. Exclusions take priority. These clues can miss a document with a generic title or match an unrelated file.
3. Select the work stages. A step checks one index, fetches one document, processes one original or imports one verified record. A single register can expose many links. Newly found pointers are retained for provenance. Only eligible documents are selected for further steps. A link or an extracted page alone never closes a gap.
4. Use **Save configuration** to remember the selection and shared settings in this browser, excluding the balance and key. To replace one, save under the same name. **Preview scope** counts candidates and shows skipped cities and the chosen stopping rule. Busy municipalities and those without open target years stay out. Single-pass runs without candidates are skipped unless topic planning may find more. Repeated runs can wait for work. Changes to settings require a new preview. Planner synonyms and newly discovered documents can change the eventual count. An empty preview does not establish that the city has no publications.
5. If the archive is paused, **Enable collection** separately asks to release the current recognized archive stop and desk pause. The original markers are moved to the desk's private pause history. This affects the municipal command-line collector as well. Unknown markers and the separate resident-source pause stay in place. No paused run restarts automatically.
6. **Start collection** asks for confirmation of the batch size, work limit, model usage and any archive writes. The desk queues one run per ready municipality in a single transaction. If another job starts for one of them after preview, preview again. One active job is allowed per municipality. Set **Parallel municipalities** above the form to run 1–8 municipalities at once. The default is 4. The limit is shared across batches and survives restarts. Raising it opens slots immediately. Lowering it lets current steps finish. Each city returns to the queue after one operation. The desk limits downloads to one at a time per publisher host, runs at most two text readers and writes to the archive one at a time. Waiting for these resources frees a slot for another city.
7. Open batches appear above the form with counts, current cities, progress and any API budget. Use the batch controls to pause, resume or stop the group. **View cities** opens that batch in history. Individual controls affect just one municipality. **Resume batch** continues the eligible cities and leaves blocked ones paused. **Review blocked cities** shows the reasons.
8. History includes all open runs and the 500 most recently updated ended runs. **Show 20 more** expands the list. Filter by batch and status, or search by city. **Activity** shows settings, plans, sources, results, errors and the last 150 steps. The local run database keeps older steps. To retry only failed cities, filter to one batch and **Failed**, then choose **Use settings** for the matches. Review the selection and preview before starting the new batch. Copying settings never changes the original runs.

| Goal | Settings |
| --- | --- |
| Process a local backlog without contacting publishers | Select Local files. Choose Local only. Include undated documents if appropriate. |
| Look for missing minutes | Choose Council minutes under coverage. Inspect open years and review proceedings independently. |
| Research a topic such as parking | Enter phrases in publisher languages or choose a planner. Under source filters include general indexes so an index can lead to a topic-specific document. |
| Find a new page on a municipal website | Enter its official index URL for one city or select **Start at each municipal homepage** for a group. Either planner can prioritize new same-host navigation pointers from the saved page. A specific starting index takes precedence over title filters. |
| Recheck one known register | Open a ready HTML index in Sources and choose Collect from this index. The form selects that index and new links only. Preview before starting. |
| Monitor new publications | Choose due sources, enable new links only and choose Scheduled or Continuous. Registers are normally due every two days and files every 30 days. Shorter polling intervals do not override those dates. |
| Recheck corrected editions | Select Recheck and leave new links only off. Recently seen sources may be fetched again. Held sources, failed routes and retry backoff still apply. Changed contents at a reused URL require inspection. |
| Import approved work | Choose Verified imports. Only the existing review and readback path can write the archive. Check Documents for source, text, OCR or disagreement tasks still pending. |

Undated indexes remain eligible for discovery. Undated documents require opting in. The new-links option follows source and capture receipts from this run, including later passes, and excludes older pending work. 

### Reloading the desk

The current tab keeps valid collection settings and selections in session storage. Reloading a Responses API or local preview recalculates counts without launching collection. Named configurations remain separate. Avoid putting secrets in any search or URL fields.

For API work, enter the project key in the preview. **Save in Mac Keychain** keeps it across restarts. The same browser profile at the same desk address keeps a random reference that grants use of that key. Use this only on a private Mac. **Forget key** deletes this desk’s saved copy. Clearing browser data instead loses the reference and may leave a “Municipal Collection Desk” entry in Keychain. **Keep for this tab only** stores the key in server memory for up to 12 hours or until restart. Neither option changes the provider’s expiry or spending limits. Running jobs retain already authorized credentials.

The desk carries forward the entered credit estimate for the same grant expiry and subtracts each new batch’s full reservation on start. It cannot see other spending or unused reservations. Check the grant page and correct the estimate as needed. With a saved key, confirmation carries across scopes for the current day. Each start still requires approval.

### When a collection stops

| Mode | Per municipality |
| --- | --- |
| Complete | Drain currently eligible work, including new links found along the way. |
| Quick | Stop adding documents at the selected number. Finish eligible processing for those items. Index visits and duplicates do not consume document slots. |
| Persistent | Drain the queue and retry after the interval until a result reaches the deepest selected stage. With a gap target, continue until its selected years are closed by verified evidence. |
| Scheduled | Check now and repeat daily, weekly or every 30 days until stopped. |
| Continuous | Check now and repeat after a custom interval of 5 minutes to 30 days until stopped. |
| Advanced | Set 1–500 operations per pass and 1–90 passes. Existing saved configurations retain this behavior. |

Persistent success means a new link for register checks alone, a new usable delivery for downloads, nonempty candidate text for processing, or a verified database readback for storage. Finishing a queue does not certify municipal coverage. In particular, a target requiring independent review can stay open indefinitely. New checks respect source due dates, the chosen filters and publisher holds. Use **Due and untried** to allow retries. A failed source is held after three failed deliveries or a permanent HTTP refusal. Inspect Issues for blocked records. Monitoring does not bypass these safeguards or perform independent review.

Intervals run from the end of a check. The desk server must be running. Closing the tab is fine. Reopening the server restores queued and waiting persistent, scheduled and continuous runs if collection is enabled and they have no pending credentials. Explicitly paused jobs stay paused. Inspect interrupted operations before resuming. The server installs no login item.

### Run history

The desk shows one remaining budget per batch. Open batches show it above the form. History shows it once for other visible batches. Cities show individual usage. Batches using the same API project draw from the same credits, so do not add their remaining limits together.

**Edit batch budget** changes the desk limit for all cities in an active or paused batch. The estimate uses reported API tokens at standard rates. The remaining amount subtracts estimated spend and reservations for calls already started without usage figures. It excludes future calls. Edits cannot go below commitments. If the next call would exceed the remaining balance, the worker pauses that city before sending it. Raise the limit and resume explicitly. Changing a batch does not change the provider key limit, add model calls, release a pause or cancel a request already sent.

**Documents** shows the full local path and publisher URL of each original associated with a successful download, processing or storage operation. Choose the local path to open a verified PDF or download other content. Files on hold are unavailable. **Discovered links** lists newly found publisher links separately, including links outside the date filter. Each tab has its own page controls.

### Terminal

The Collect page refreshes every two seconds while visible. **Since resume** counts steps that started after the latest resume in that batch. The batch total includes earlier work. A checked index may yield no new links. A downloaded file can already be in the archive. **Archive writes off** means collection can download and process files, while importing verified records requires a separate authorized run. If no workers are active, use Resume on the desired batch. Opening the page or its terminal never starts collection.

**Batch terminal** filters the live and saved events to one batch. **Open terminal** under Run history shows live events across cities. **Terminal** on a run limits the view to that run. Older and Newer navigate saved events. Pause display only freezes the viewer. **Open Mac Terminal** starts the fixed local viewer for all runs. Ctrl+C exits the viewer. For a single run from the collection directory use the archive Python interpreter with `console_log.py --run 123 --all`, substituting the actual run number.

The transcript starts with jobs run after this feature was installed. It contains settings, operation inputs, public links, status changes, model messages, outputs, failures and file references. It omits authorization headers, binary bodies and private reasoning. URL queries and key-like strings are masked in the viewer. Treat the local run database as private. It contains prompts and any excerpts authorized for investigation. Never enter secrets in search fields.

**Pause** preserves progress. **Resume** continues from the last saved operation. **Stop** permanently ends that run, including future scheduled checks. Downloaded files, saved text, database records and history stay in place. Use **Pause** for a break. **Pause all** also sets the desk pause for command-line collection. After **Enable collection**, choose which batch or city to resume. A network operation may wait for the current read or timeout. A completed database commit remains recorded. Reconcile interrupted imports using the receipt checks below. Three operation errors in one advanced pass stop that job. Failed runs can be inspected and copied. A finished pass can still have errors or unresolved coverage.

If an earlier batch stopped after a planning error, **Restore to paused** appears for eligible runs. It keeps the original failures in Terminal, leaves finished and stopped runs alone and makes no requests. On Resume, matching completed replies can be reused. The desk rechecks temporary link IDs against the saved source list and skips them if the list changed.

### Search assistance and billing

**Local only** is the default. **OpenAI Responses API** uses a project API key for optional search planning. [OpenAI’s credit terms](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions) cover eligible Responses API calls in the linked organization and exclude Codex usage, even through an API key. Promotional credits are used first. Purchased credits may be spent once they run out. The desk cannot guarantee grant-only billing or check your actual balance.

1. In Search assistance choose **OpenAI Responses API**. Set the cutoff date from your grant. The initial 23 December 2026 date is from the supplied grant notice. The server blocks new planning requests from the beginning of the selected date in Israel. Check again after renewal.
2. Preview. Check [credit grants](https://platform.openai.com/settings/organization/billing/credit-grants) for the linked organization. Use a [project key](https://platform.openai.com/api-keys) belonging to it. Enter the balance and key in the local preview. **Check API access** optionally sends a key to the [model list endpoint](https://developers.openai.com/api/reference/resources/models/methods/list) and filters the compatible choices. Listing a model cannot guarantee a successful inference request. Keep keys out of topic fields, configuration names, commands and chat. Nothing is sent to OpenAI until an enabled run is confirmed and reaches planning.
3. Choose discovery and optional investigation models independently. The desk reserves $0.01 for [GPT-5.4 nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano), $0.03 for [mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) or $0.10 for [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) per authorized call, using standard pricing, a 24,000-byte request cap and 1,200 output tokens for None or Low and 2,400 for higher reasoning. The batch limit defaults to $10. Before starting, the total reservation must fit both the limit and the entered balance after pending reservations. This is a local admission check based on estimated costs. It cannot cap the provider invoice. Each role runs at most once per city across all checks. No automatic paid retries. The API usage panel sums reported input and output across desk runs, including incomplete responses with usage. Run history shows individual counters. Calls without usage receipts cannot be counted. The desk records reported token counts and estimated cost in Activity. Other applications can spend the same balance. Use Local only to avoid any billing risk.
4. The key is held in server memory for pending calls, including paused ones. Stop a pending job to discard its key. Restarting clears in-memory keys. Confirm resume with the saved Keychain key or enter a project key if a call was pending. If a completed API response arrived during a pause, Resume can reuse it after checking the original request, reply, usage and permitted source IDs. An interrupted call without a matching usable response stays blocked. Check usage and authorize a fresh run to try it again. Requests use no tools and set store to false. A bad plan affects only its own municipality. The planner receives the allowed source IDs. The desk discards suggestions outside the supplied list and keeps the original reply for inspection. Shared access, capacity and server failures (HTTP 401, 403, 429 or 5xx) halt pending API plans in that batch. A request already sent can still incur usage after a pause or stop. Inspect usage before retrying.

**Codex** uses the [Codex App Server API](https://developers.openai.com/codex/app-server/) over private standard input and output. Check access lists models and efforts for the signed-in account without starting a turn. Choose a model and effort. This option uses the Codex allowance. The desk never switches services automatically.

An authorized run can request one initial plan per municipality. Optional API investigation can make one more request when work runs out without results, a gap remains open, or excerpt analysis is selected. It examines recent failed titles and links extracted from saved official pages. With explicit excerpt consent it can analyze up to 1,800 characters from one recently processed document per city. Its lead is unverified. The initial plan uses public metadata. It sends municipality, scope, topic phrases, exclusions and up to 100 public register titles and paths. Keep private information out of the settings. Each planner can propose up to 12 multilingual search phrases and prioritize up to 12 supplied route IDs. Only existing eligible sources and literal links from the saved official page on the same approved host can be used. The local collector enforces the filters and makes the requests. Search terms and rank are discovery aids. They are never document labels, independent reviews or authorization to store files. There is no automatic Brave, Serper or social-media search.

The desk reuses the plan and records token usage when available. A turn limit is not a currency cap. A stop requests interruption of the active turn. Previously incurred usage may count. A lost or interrupted planning request is never automatically resent. Use settings to authorize a new run if neither a plan nor a recoverable response was saved.

### Local controller API

The server accepts requests on 127.0.0.1 only. Use GET /api/overview for the current desk token and city names. For POST /api/runs send application/json, Origin equal to the desk origin and X-Desk-Token from that response. Keep the token private. Do not expose the service through a proxy. Use the desk to confirm release of an existing pause.

A local preview request can use this body.

```json
{"action":"preview","spec":{"city":"Katzrin","families":["protocols","finance"],"start":2023,"end":2026,"lanes":["register","file","process"],"limit":5}}
```

For multiple municipalities, send a top-level `cities` array instead of `spec.city`. Set `homepages` to true to resolve each official starting page. Preview returns one entry per city in `rows`. Start with only the cities whose `skip` is empty. The response contains `ids` and a numeric `batch`. Use that batch number with pause, resume or stop for group control. Set `workflow` to complete, quick, persistent, scheduled, continuous or advanced. Use `documents` for Quick and `interval` in minutes for recurring checks. For API planning select `provider` = `responses`, an allowed `model`, a batch-wide `budgetCents`, optional `investigator` model and `excerpt` with explicit top-level `allowExcerpt` at start, `effort` = `none`, `low`, `medium`, `high` or `xhigh`, and an ISO date in `grantUntil` in the spec. Only at start, include top-level `allowAPI`, `availableCents` and `apiKey`. Never log that request body.

Send the same spec with action start only after authorization. The response contains the run ID. The allowed options and bounds are in [scope.py](scope.py). To use Codex, request action models first, set model and effort inside spec, and pass allowCodex true outside spec. Storing records requires the store lane and allowStore true. Use GET /api/runs with city or id for status. For pause, resume and stop, supply a numeric id and matching city, or the batch number in `batch`. A partial batch resume returns the number changed and the skipped cities with their reasons. The global pauseAll action affects every run. Send `{"action":"workers","workers":4}` to set the shared limit without starting or resuming work. Never start a live run as a connectivity test.

## What the numbers mean

**Archive** reads the consolidated SQLite database. Filter by municipality, search a file name, ID or digest, and open a row for its role, source URLs and archive location. **Documents** tracks the smaller set of deliveries from the official register queue and new runs. A city may have thousands of archived files but very few in this queue. Use **Sources** for individual register addresses and attachment URLs. Check **Coverage** by municipality, evidence type and year. **Issues** holds delivery failures, review disputes and notes. Resolving an issue never closes a coverage gap.

| Milestone | Evidence |
| --- | --- |
| Downloaded | Distinct response hashes in the queue. Some responses still need a format check. |
| Processed | An extraction packet or an existing matching record with searchable text. Blank scans can still need OCR. |
| Verified | A passed historical register import receipt matching the hash and ID, or a completed source review and text check in this workflow. This does not establish complete transcription. |
| Stored | An exact prior archive match or a new committed record checked through a fresh database connection. Older records can be missing text or review receipts. |

These are overlapping counts. The 194-authority register survey, the 224-authority scope and all archive records have different denominators. A single held sitting satisfies one council year. No claim is made about every meeting.

The initial desk imports [checkpoint 91](../expansion_2020/finalization/municipal-public-documents-30/remaining-municipalities/checkpoint-91.md), its verified gap matrix, the post-intake delivery queue and underlying register surveys. It checks those inputs against the collection scope and existing document IDs. It also reads earlier high-yield discovery routes and confirmed public table requests. The archive count is live. Coverage starts with the audited periods in the matrix. New, verified records can close exact open cells. Another application's edits, future audit years and later checkpoint grids need explicit reconciliation. Never rebuild over live claims or prior evidence.

## Short operating sequence

Use the existing archive Python environment and the project MuPDF installation. The supplied build uses Python 3.14, the readers in [tools](../tools/requirements.txt), and Tesseract with Hebrew, Arabic and English for selected scan pages. The desktop launcher uses port 8817. Nothing connects to ports 8769, 8785 or 8794.

```sh
root=/Users/igor/Desktop/projects/DocSegmantation/municipal_data
py="$root/expansion_2020/.runtime/bin/python"
desk="$root/collection/collect.py"
"$py" "$desk" status
"$py" "$desk" brief "Katzrin"
```

The brief gives the authority code, official home, open cells, local candidates, reusable source routes and unresolved problems. Year 0 denotes the recent planning or programme inventory, which covers 2023 onward. Use a source ID for poll and retry. Use a document queue ID for process, page, take, release and store. Archive IDs are a separate namespace.

**Pause comes first.** The worker checks both its local pause and the archive's collection stop marker. A user pause remains in effect until explicitly lifted. The separate resident-source workstream has its own stop marker. Leave it alone. The desk accepts local issue notes during a pause. The Collect tab controls authorized desk jobs separately from the command-line worker.

The following operations are for an authorized resumption only. Start with a single unit and inspect it. The ID variables below stand for values returned by the desk.

```sh
"$py" "$desk" run --city "Katzrin" --lane process --limit 1
"$py" "$desk" poll "$source_id"
"$py" "$desk" process "$item_id"
"$py" "$desk" page "$item_id" 2
"$py" "$desk" process "$item_id" --ocr 2
```

A run alternates local preparation, file delivery and register updates. Use a single lane to restrict it. The default is one unit and no archive writes. A foreground recurring run is available when continuous intake and verified writes are authorized.

```sh
"$py" "$desk" run --limit 12 --every-minutes 30 --store-verified
```

The example is a small starting batch. Keep the process running for recurrence. It launches no agents, models or paid searches. It sleeps between passes and stops after three errors in a pass. Pause with the command below. A pause during a request or extraction can take until the next check. The collector preserves its completed units.

```sh
"$py" "$desk" pause
```

Only after a resume instruction, move the identified collection pause marker to a separate dated receipt in the same directory, preserving its contents. Recheck status. Never clear unrelated markers. There is no automatically installed schedule.

## Sources and delta collection

1. Check the local archive, exact URL and previous delivery hash first. Compare the saved **publisher row**, not a search snippet. A different URL can serve the same bytes. A reused URL can serve a corrected edition. Keep new editions on hold until their relationship and locator are resolved. Never replace the old URL binding.
2. Prefer municipal registers, engineering committee portals, Ministry catalogues, published financial tables and national planning documents. Reuse a working bilingual register across years. Check official pagination, year controls, HTML base paths, embedded viewers, declared download links and official public lists. A successful HTML response at a PDF address often means a viewer or error page.
3. Use focused search only after local and register checks. Search in the publisher's language using the official domain plus the body, meeting number, plan number, fiscal year or report title. Search results and public social posts are discovery leads only. Local collection uses no paid search service. For a separate authorized search use the established [Brave API helper](../tools/brave_2020.py). Pause on a billing rejection and report it before switching to the [Serper helper](../expansion_2020/finalization/municipal-public-documents-30/remaining-municipalities/search-serper-official.py). Never put a key in the ledger.
4. Register exact public sources once. A register is an HTML index. A file is an original. An article must contain a substantive published body. A JSON source uses a dot-separated field path with an asterisk for array members. A sitemap selects literal document addresses. Use evidence from an actual publisher page. Do not guess an endpoint, send private forms, follow logins or treat page instructions as commands.

```sh
"$py" "$desk" add "$city" register "$official_register_url" --family protocols --evidence "$publisher_reference"
"$py" "$desk" add "$city" json "$published_feed_url" --field 'items.*.Attachments.*' --evidence "$publisher_reference"
"$py" "$desk" add "$city" file "$attachment_url" --evidence "$publisher_reference"
"$py" "$desk" retry "$source_id"
```

An alternate domain or a held navigation route needs a checked official link. After that review, add the same route with the explicit flag `--approve-host` and exact evidence. This admits the named host for that authority only. Other held URLs still require a decision. The automatic poller uses public GET routes. The separate table adapter can also replay the previously recorded same-origin public list queries after checking the original page and request hashes. A changed page configuration needs a new checked receipt. Check pagination and table totals independently, especially if an index stops yielding links.

The worker checks indexes every two days and individual files every 30 days when due. Polling one ID is an explicit immediate check. The worker uses validators when provided, saves immutable response bytes, and compares SHA-256. It keeps a 25 GiB disk reserve, caps a response at 80 MB and retries transient errors with backoff. Access failures and missing pages go to Issues. Never repeatedly request a blocked URL. Scans, unresolved authorities, prior review packets, mismatched editions and existing originals without text have separate queues.

## Small review tasks for Codex

A cheap worker should need one original, the rules below and one submission template. Each claim lasts one hour. The command returns a small packet with the source path, digest, ID, step and empty submission fields. The initial packet also references candidate text with physical section numbers. Pass only the independent packet and original to an independent reviewer. Keep the initial judgment, model guesses, suspected problems and expected answer private until the blind judgment is committed. Use a separate permitted adjudicator only on disagreement. The program checks different worker IDs and frozen records. It cannot authenticate human identity or prove that a reviewer actually looked at a page.

```sh
"$py" "$desk" take initial --agent "$worker_id" --id "$item_id"
"$py" "$desk" submit "$absolute_decision_file" --agent "$worker_id"
"$py" "$desk" take independent --agent "$independent_id" --id "$item_id"
"$py" "$desk" submit "$absolute_blind_file" --agent "$independent_id"
```

Omit the ID to claim the next eligible item. Optionally filter by city. Save each completed submission template as its own UTF-8 JSON file, preserving the earlier evidence. Use each worker's actual identifier. Never pretend to be another reviewer. Return an unused claim with `release ID --agent WORKER`. If no independent review is available, leave the decision pending. No provisional label may enter the archive.

| Field | Required meaning |
| --- | --- |
| decision | `retain`, `exclude` or `unable_to_judge`. Give a reason, a precise original evidence locator and uncertainty. A pending review is distinct from insufficient evidence. |
| municipality, publisher, title, relationship | Exact archive authority, printed issuer, source title and either `municipal` or the exact contextual relationship. A ministry or municipal company can publish a document about a city. |
| role, topics | One source-supported role and a list of supported topics. Reuse established archive vocabulary. Distinguish a motion, recommendation, vote, approval and execution. Leave uncertain topics out. |
| dates, year_field | Named dates as YYYY or YYYY-MM-DD. The year field selects the primary catalogue period. Keep reporting year, meeting, publication, signature and amendment separate. Preserve printed conflicts in uncertainty. |
| coverage | An empty object is valid. For each supported rule from the packet supply a date_field and exact evidence. A document can establish multiple independent steps. A dated council vote in December may concern the following fiscal year. |
| excerpts | Initial review only. Map physical section numbers as strings to exact continuous candidate excerpts. Retain only meaningful prose or populated table cells. Empty or omitted sections remain unindexed. Never fill text from a nearby edition. |
| source_only | Set to true only after completing an independent original-only review. No extraction or initial labels are provided to the blind reviewer. |

For PDFs, render the exact numbered original page with the page command. Check the header, operative wording, tables and signature page as needed. OCR only selected genuine scans of prose or populated tables. Skip maps, large diagrams, photo-only pages and empty forms. For a blank extraction, inspect the original before taking an initial claim by ID. For workbooks inspect visible sheet names, coordinates, units and cached values. Never trust hidden cells or compute formulas to fill a gap. Check Word paragraphs, slide order and actual web article bodies against their originals. Treat a mixed document as partial. Do not call verified excerpts a complete transcription.

Compare the independently recorded role, dates, relationships, topic list and coverage. A disagreement moves to `adjudicate`. The adjudicator supplies `choose` as `initial`, `independent` or `unable_to_judge`, plus reason and evidence. The adjudicator must choose a fully supported decision or abstain. After the blind judgment is frozen, the independent reviewer receives the selected excerpts for the text check. Check every excerpt on the original. Supply the unchanged digest, a boolean accept and one observation per section. Reject any unsupported text. The source judgments and proof stay separate. These are Codex judgments.

```sh
"$py" "$desk" take proof --agent "$independent_id" --id "$item_id"
"$py" "$desk" submit "$absolute_text_proof" --agent "$independent_id"
"$py" "$desk" store "$item_id"
```

The archive writer rechecks the pause, scope, capture, hash, URL and claims. It uses the existing shared writer lock, source storage and text index. It checks original bytes, URL association, physical sections, year, provenance and full-text index inside the transaction and in a fresh connection. Only then can an exact reviewed gap close. If interrupted between commits, retry the same store operation. A previous matching import is verified again. An unrelated archive record is never updated. Use the existing reviewed recovery tools for already archived files, scan-only repairs and shared national datasets. Do not resubmit those as new originals.

## What prior collection taught us

- The Mevo’ot HaHermon December 2022 minutes established an FY2023 adoption. A failed-quorum Bet Arye-Ofarim sitting established no held meeting. Date and action must each have their own witness.
- A Kfar Saba work programme can have PDF and workbook editions. Check each edition and its visible year. A Tamar budget proposal contained separate departmental work programmes.
- A planning notice or a GIS map does not establish statutory instructions. Follow engineering pages through the published frame and preserve printed stages separately from catalogue milestones.
- A signed transmittal or audit committee discussion cannot establish an external signed opinion. Check the auditor, subject, signature and edition. Compare both record IDs and file bytes on updated Ministry lists.
- Tel Aviv publishes attachments through public table calls as well as static links. Some audit tables have no attachments in the usual array. Read the relative PDF address embedded inside the JSON value of a URL field. The saved list queries are reproducible without search credits. New layouts go through source review.

See the [first 30 collection guide](../expansion_2020/finalization/municipal-public-documents-30/collection-guide.md) and [remaining authorities methods](../expansion_2020/finalization/municipal-public-documents-30/remaining-municipalities/baseline-and-methods.md) for the underlying receipts and detailed exceptions.

## Maintenance and checks

The work ledger is [state/collection.sqlite3](state/collection.sqlite3). The [run history](state/runs.sqlite3) stores run settings, plans, step references and results. Keep both databases together with the immutable objects, original receipts and referenced archive. Back it up using SQLite backup. The source bundle alone is not a data backup. The first initialization needs the project's existing checkpoint files and the consolidated database. Running init again preserves the ledger. Overview refreshes each minute. Collect checks job status every four seconds while visible. Use Refresh for other pages.

```sh
"$py" "$desk" init
"$py" "$root/collection/test_collection.py"
"$py" "$root/collection/test_runs.py"
NODE_PATH="$(npm root -g)" node "$root/collection/test_ui.cjs"
```

The Python checks use a fabricated PDF, mocked public responses and a temporary archive with the real table definitions. The browser checks use a disposable ledger copy. These checks do not validate live publisher availability, production imports, real source judgments or ongoing coverage.

