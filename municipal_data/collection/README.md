# Municipal collection desk

Open [the local desk](http://127.0.0.1:8817/) or double-click [Open Collection Desk.command](Open%20Collection%20Desk.command). The launcher starts the desk only. It leaves the public website, existing explorer and collection switches alone. Local search and text extraction need no API credits. New classifications use signed-in Codex by default. The Responses API remains available by explicit selection. Optional planning can use the linked OpenAI API project or signed-in Codex.

## Optional field review

Verified fields is disabled by default. On a Desk configured with `COLLECTION_VERIFIED_FIELDS=1`, open **Collect → + New collection**. Choose the municipalities, categories and years. Under **Schedule, models & budget → Classification workflow**, choose **Verified fields · GPT-6.2 Sol Low**. Set the batch limit and credit cutoff. Preview and confirm API access and sharing the originals. Review before import stays on. The existing classifier remains available.

### Supervised Source Agent 5

**Build the database** and **Maintain the database** use the run budget for new originals only. Build includes matching saved files outside the archive. **Complete historical records** uses its own run and budget for gaps in existing records, including topics. **Process saved files** offers the same two alternatives for one run or batch. Earlier runs keep their selected scope on resume. The cost breakdown divides all recorded API spending, including unsuccessful work, by completed archive writes. It withholds this average while usage is incomplete or money remains reserved. **Already archived · unchanged** means a check found no verified improvement. The original remains available with its existing permissions. This count includes earlier checks with the same outcome.

For an abbreviated meeting or issue date, both readers can compare the original with a saved official register row linking the exact PDF. They must independently confirm the same event and calendar date. The row can corroborate the century only. It cannot supply an absent date, override a conflict, cause a file to be skipped, or authorize decision extraction.

This option has its own switch and is off by default. On an enabled Desk, **Build the database** is the default for new collections. It runs once, skips saved URLs, finishes matching saved files, requires a verified year and uses Sol Low through the Responses API. Local OCR and targeted Terra checks are selected when available. Paid web search is off. **Maintain the database** checks for updates when due and leaves the saved backlog alone. **Complete historical records** checks incomplete archive records without discovery or downloads. All three buttons keep the selected municipalities and year range, require a verified year by default and send proposals to manual review. Clicking a button only sets options. Preview the scope and confirm spending before starting. Choose **Collect and classify documents** for the existing classifier. No change to municipal coverage or scheduling is needed.

1. In **Collect → + New collection** select the municipalities and years. **Council & committees** or **Tenders** can narrow discovery. Choose **Collect and classify documents** or **Classify saved text**. Open **Schedule, models & budget → Classification workflow → Source Agent 5 · Supervised · GPT-6.2 Sol Low**. Use **Run once** or a finite limit.
2. Choose **Classification provider** here or under **Process saved files → Advanced**. **Responses API** is the default. Set its batch limit and optional cutoff, then confirm the balance and project key. **Signed-in Codex** uses the local ChatGPT sign-in for both readers and adjudication. It requires access to GPT-6.2 Sol Low. Use it only for permitted, supervised research. The Desk reports Codex tokens. It cannot cap account credits with an API dollar limit. Discovery has its own provider, so choosing API discovery can still require a key. Choose **Local search** to avoid API discovery calls.
   **Preview collection** is free. Confirm the scope and permission to share public originals with OpenAI before starting. Existing work resumes with its saved provider. Only API-first classification may automatically switch to signed-in Codex when a new request cannot fit the authorized limits. **Archive approval** defaults to **Manual**. **Automatic · Verified only** archives verified results and leaves context-only proposals pending. **Automatic · Verified and context only** archives both eligible classes. Automatic modes require separate confirmation at launch, carry through a restart, and cover only qualifying new results from that run. Existing proposals and older runs keep their original approval rules. No mode approves a hold or extracts a decision.
3. Open **Collect → Review → Pending**. Compare the municipality, issuer, subtype and governing date with the original. Expand each subject and follow its original page links. Inspect withheld reasons, cost and searchable passages. An archived original can have no searchable transcription. Use **Approve and merge** for verified material or **Approve as context** for reference material. To approve several, filter the queue, select proposals and confirm **Approve selected**. Each signature and revision is rechecked separately. Address additional opinions that flagged differences individually. **Reject this result** records a reason. **Rejected → Return to review** reopens it without approving it.
4. **Require a verified year in this range** is on by default for Source Agent collections with downloads. Links without a year can still be inspected. A document needs a verified year in range to reach Pending or automatic storage, even as context. Two independent readers can establish a context year from the same full date on the same original page, including a month written in words. They decide whether it dates the entire work or only a row. Python checks their normalized answers, original references and calendar validity. With a year filter, both readers can use the first two pages of a PDF for early exclusion. The second also checks the last page. Uncertainty leads to full review. This year filters context records only. The official meeting, reporting or issue date stays unresolved. To collect undated context, include undated links and turn off the year requirement when setting up the collection. It cannot be relaxed on an existing strict run. Context stays out of decision extraction. Check **Date evidence and uncertainty** and **Automatic investigation**. A verified publisher can host a document whose issuer is unknown. A verified document may have no subject tags if the adjudicator checked the original and found each proposed tag safe to omit. Open the withheld reasons to see why. The archive preserves that distinction and only indexes independently checked passages.
5. **Skipped** shows files outside the date settings. For undated PDFs the Desk first checks local meeting links (below). When model screening is needed for multi-page PDFs, the first reader checks the cover. Before skipping, a second reader independently checks the cover, second page and last page. The Desk applies the year filter locally. Neither reader sees the requested years during this check. A reviewer can confirm that differences in names or report labels refer to the same document. Disputed dates, unclear evidence or unresolved differences trigger full review. These checks use the chosen provider and count toward its usage. **Held** explains unresolved evidence. A paused 4.4 run can offer **Queue recovery** after an independent reader repeated an inspection. This preserves prior replies and schedules one focused continuation on the same provider when you continue that run. It always returns qualifying results to manual approval. **Reassess for archive review** appears when saved evidence can resolve an earlier hold locally. This includes eligible Source Agent 3 holds and Source Agent 4 files where both readers support retention but cannot establish either the author or affiliation. In the latter case the Desk records verified hosting only and keeps the file out of decision processing. A successful check moves that individual file to Pending. Its original review and version stay intact. No model call or import occurs. An unresolved identity, retention or use conflict stays held. Failed execution and interrupted work appear separately in Results.
6. **Continue** on an older run keeps started reviews on their saved contract. Check **Use Source Agent 5** to change only unstarted originals. Leave it unchecked to preserve the old contract throughout the run. An unconfirmed provider submission remains paused for reconciliation. If OpenAI rejects the project key with HTTP 401, enter a valid key under **Continue → Replacement project key**. This applies to the resumed work. Update any saved key separately.
7. In **Continue** for one Source Agent run, enter **Pause after this many classifications** to limit how many documents finish from now. Choose **Increase limit** during processing to add more documents. At zero, use **Increase limit & continue** under **Current work** and enter the number of additional documents or choose **Continue without a classification limit**. A completed review counts once, including a hold or failure. Downloads and local reassessments do not count. The remaining limit survives a pause or restart. API budgets stay separate.
8. **Approved** shows the stored result. Context-only sources, externally issued context and reporting periods alone cannot enter decision processing. Decision Desk can search approved passages. Eligible files still require independent original review, verified English and a confirmed governing date before decision extraction.

**Estimated cost so far** appears in Current work even during pauses, and by run in Results. **Breakdown** separates classification, discovery, web searches and reservations. Codex credits are estimated from the [Standard rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business). The Sol API equivalent is for comparison only. Missing usage is marked incomplete. The total includes interrupted, held and skipped originals and excludes separately authorized opinions. Actual account balances remain with the providers.

### API balance and batch spending

**Collect → OpenAI API** shows the amount you confirmed from [OpenAI Billing](https://platform.openai.com/settings/organization/billing/) minus subsequent estimated API costs on this Desk. **Available after reservations** also deducts all outstanding holds, including paused and hidden work with missing usage. **Update balance** takes the current provider balance before subtracting these holds. Use it after purchases, renewals or spending in other tools. The estimate assumes one organization. Codex allowance and external search provider credits are separate.

The Desk checks the shared estimate and each batch limit before reserving paid work. A $50 batch can start with less than $50 available. The next reservation must fit both amounts. Editing either amount leaves the other unchanged. Use **Continue** to resume paused work. Both dates are optional. The earliest configured date stops new API calls at midnight in Israel as that date begins. Clearing a date leaves the dollar limits in force. Existing Desk cutoffs remain until explicitly changed under **Update balance**. The average in batch details divides estimated API spend, including API search, by distinct documents with reported API usage so far. It includes in-progress work and skips documents with no billable usage.

In **Collect → Work → Details → Edit budget & funding**, change the API limit or cutoff during collection. Source Agent also offers **OpenAI API only**, **Signed-in Codex only** and **API first, then signed-in Codex**. Confirm a change before saving. The whole batch uses the new choice for unstarted classifications. Started documents retain their provider and fallback permissions, even after interruption. Search and paid OCR keep separate permissions. To switch to API, confirm the Desk balance first and supply a project key or use the saved key.

### Final results and web discovery

Open **Collect → Results → Final results** for a municipality, even while the run is paused. You can also open **Final results** from the run in **Work** or **Documents**. It counts each local original once. A new import requires a matching archive ID, municipality, file hash and evidence of storage by that run. A downloaded copy of an already archived original appears under **Existing duplicates**. Existing work, updates, local files and restricted results are separate. Refresh after approving a proposal.

Choose **View stored fields** on an archived document to see its type, date, subjects and purpose. Expand **Raw database record (JSON)** for the exact SQLite `documents` row, including `metadata_json`. **Expanded metadata** makes that field easier to read. **Text & OCR** shows the stored page text and offers a separate search of scanned PDF pages. Use **← Final results** to return to the same filter and document.

**Verification & approval** includes the linked collection review when available. Decision extraction status reflects the current Decision Desk queue and archive eligibility. **Ready** requires a matching active record at the extraction stage. Context-only files show their exclusions. OCR hints and catalogue dates cannot authorize decisions. For a file still awaiting storage, open **Details & files** to inspect the original, local extraction and classification when available.

New collections default to **New documents · skip saved URLs**. The Desk still checks indexes and can finish eligible saved files. It preserves version parameters. For a publisher that replaces files at the same URL, use **Source checks → Check for updates when due** or **Recheck even if recently checked**. A changed digest indicates a different edition and does not authorize replacing an archived document.

**Continue** lets you change source checks for the remaining downloads. Copied settings default to skipping saved URLs. **Final results** separates URLs skipped before a request, downloads matching earlier content, new downloads and changed editions. The download counts exclude HTTP 304 responses and work on previously saved files. Archive totals count documents separately. URL skips are recorded from this version onward.

For a single-page PDF in a strict Source Agent collection, two readers can independently confirm that the entire readable page has no governing date. The file then appears in **Review → Skipped** without subject review. A short date, a potentially relevant register date, unclear ink or disagreement still requires investigation. Existing reviews retain their original requests. Tightening the year requirement on resume also protects the archive when those reviews finish.

In **More settings**, enable web search and preview the proposed query before starting. Each municipality can make one external query per run. Automatic terms use recent open coverage gaps and selected filters. Entering your own search terms overrides automatic targeting. The default seven-day window suppresses an identical query to the same provider across restarts, including attempts with unknown billing. Choose 0–365 days. Zero allows repeats across runs. Previously discovered links remain subject to the ordinary source filters. Final results count each hit once, separating new and known URLs, changed files, duplicate links or contents, and filtered results. Historical runs without hit details show only the numbers originally recorded.

### Search scanned PDFs

For an existing PDF, open **Collect → Review → Pending** or **Approved**, or expand **Text & OCR** on its **Archive** record. Choose **Search scanned pages → Run local OCR**. Search for a name, place, date or number, then zoom in on the original. Date searches accept dots, slashes, hyphens and optional leading zeros. Keep the printed day and month order and the number of digits in the year. Name searches accept equivalent Hebrew and typographic quotation marks and hyphens. Whole numbers may include thousands commas. For repeated matches use **Next area** and check the row, column, sign and units. To search across locally indexed archive records, choose **Archive → Scan OCR · unverified**. A miss does not prove the original lacks the text. Handwriting, Arabic script, stamps and small digits are particularly unreliable.

For new collections, choose **Collect → + New collection → Schedule, models & budget → Classification workflow → Source Agent**. In **Step 2 · Documents**, the verified-year and saved-file options appear above the expandable source filters when applicable. Enable **Read PDF scans locally for search and classification** to supply short, unverified text hints with scanned page images. The readers still inspect the original, including image-heavy pages with little native text. A reader can enlarge a region, compare nearby pages or flag an uncertainty even if OCR fails. The same cached pages support private search. Local reading adds no separate API request, but hints can add input tokens to classification. Each reader's input is frozen for replay and approval. Older runs keep their original behavior.

The two desks share Collection’s `state/scan-search.sqlite3` and local OCR
lock. A page saved by either desk is available to the other for the same
original, physical page, worker version and rendering. Older local readings
from the two default Decision workspaces are checked on demand. Existing
Collection corrections take priority. Only Collection can authorize paid
checks. Reusing a page never changes approval or source-review permissions.

The optional worker uses the OCR project's existing Paddle environment, PP-OCRv5 detector and retained Hebrew SVTRv2 epoch 6 checkpoint. See [the worker](ocr_worker.py) for the paths and expected hashes. Uncertain lines that fit the recognizer can receive a second reading with a different margin. Only identical, untruncated readings qualify for this recovery. Weak detections with an interior stroke crossing the crop are skipped. No weights are downloaded.

**Automatic paid checks** are optional. Select **Check difficult scans with Terra Low · Paid API** and confirm the shared API budget, even with signed-in Codex. By default a reader can request a closer check of one already inspected scan at a time during classification. This can incur costs even if the document is later excluded. The second coverage option also checks remaining scans in retained documents after classification. Earlier runs authorized only for post-classification checks keep that behavior. For one existing PDF, choose **Search scanned pages → Check with Terra Low · Paid API → Run paid scan check**. Its separate manual dollar limit includes earlier manual checks on that PDF.

Local OCR can confidently misread handwriting. GPT-6.1 Terra Low checks each selected scan against the local readings, including blank results or individual page errors. This sends the original page image and local readings to OpenAI. The inspector picks up to 32 areas per page. A second reader examines the original crops without seeing the proposed answers. It can widen a clipped area to read a complete field on the same line.

For disagreements, small spelling changes or possible strikeouts, Terra can examine enlarged originals and compare letter shapes with up to four cropped lines from the same PDF. Every accepted field must be legible in the target itself and occur intact in an earlier reading. A clear name, place or date can remain searchable even if the rest of the line is withheld. Disputed local readings can be removed from search. Other lines stay available. The same budget covers up to three paid requests per scanned page. Completed checks are reused. A missing local installation, inaccessible original or expired authorization prevents paid work.

Check the document's **Search scanned pages** status for incomplete checks, hints added, suggestions withheld and API spending. If the budget runs out, completed readings survive. Reauthorize with a sufficient limit to finish the remaining checks. A missing response keeps its reservation and blocks automatic resubmission. Check provider usage before reconciling it. Run costs include automatic OCR. Manual checks appear in the document status and overall API usage.

Search hints and boxes are indexed in the local `scan-search.sqlite3` file, keyed by PDF hash, reader version and page. Search matches within one detected line or table cell. OCR cannot approve classifications, establish dates, join table cells, modify archive text or supply evidence for decisions. Original access restrictions still apply.

### Local activation and rollback

Obtain explicit authorization before changing the live Desk. Check **Work** for active jobs and schedules and **Review → Awaiting storage** for prior approvals. Defer the restart if it could start work or write an approved import. Identify the existing Collection Desk listener on port 8817 and arrange a clean stop of that instance only. The launcher reuses a running instance, so reopening it alone cannot change the option. Keep existing launch options and pause markers. From `municipal_data/collection`, launch the ordinary local Desk for the authorized session with

```sh
COLLECTION_SUPERVISED_AGENT=1 ./Open\ Collection\ Desk.command
```

Reload **Collect**. Check that **Build the database** selects the supervised workflow and **Existing classifier** remains available. Do not start a run to check activation. The flag applies to that process only. Selecting **Existing classifier** before the next preview switches back immediately for that new run.

For rollback, pause active supervised work at a safe boundary and check reservations. After the same restart checks, launch with `COLLECTION_SUPERVISED_AGENT=0 ./Open\ Collection\ Desk.command` and reload. Verify that the option is absent. Saved supervised settings cannot silently start another classifier. Keep the ledgers, proposals, originals and worker files intact. Existing approvals and recovery records persist. A paused agent run needs the option enabled to resume.

### Saved files and recovery

Eligible new files continue automatically after extraction. Include matching saved files to work through local originals too. For files belonging to a previous run, open **Results → Details → Start processing saved files** and choose the workflow under **Advanced**. Archived backfills and reclassification use the existing workflow.

For new PDFs, two independent readings check the source, issuer, role, subtype, purpose, retention, governing date and subjects. A document needs at least one supported registered subject. A proposal stays separate. A meeting record can qualify without a separate signing date or a conclusion about each resolution. Unresolved essential evidence or a genuine use restriction still prevents approval. An operator must confirm storage.

Only verified passages enter search. A correction outside the quotation and its required context can leave the evidence intact. Formatting judgments alone do not release text. A document can qualify on the original alone. Decision Desk independently checks the original, English reading and governing date before extracting any decisions. See the [evidence rules](batch_candidate/README.md#document-eligibility).

**Work** shows the batch totals. **Results → Documents → Classification** shows the individual outcome. Each request reserves its maximum charge against the shared limit. Recorded usage is calculated from returned tokens. Unused credit becomes available after reconciliation. If the next step exceeds the balance, work pauses with prior replies saved. Pause allows an in-flight response to finish. After a restart, resume explicitly and confirm API access. If a submission is uncertain, the Desk keeps its reservation and blocks another attempt. Check provider records before resolving it. Stop ends the run permanently.

The separate read-only connection remains available for previously completed worker results. To link an authorized worker, start the Desk from this directory with `../expansion_2020/.runtime/bin/python collect.py serve --classification-worker /absolute/path/to/worker.sqlite3`. Keep the same trusted worker available across restarts. This connection can stage proposals and finish already approved storage without starting model work.

In **Collect → Review**, inspect the original, governing date, verified topics and excluded proposals. Expand the searchable and withheld passages to check what will enter the archive. Use **Approve and merge** only after checking the evidence. **Awaiting storage** shows approved items whose write still needs confirmation. Inspect any problem before choosing **Retry storage**. This rechecks the signed selection and writes only missing work. The next linked startup also checks outstanding approvals. Ordinary pending and rejected proposals stay out of recovery.

## Start and stop collection

Open [Collect](http://127.0.0.1:8817/#collect). **Work** shows running and paused tasks. **Results** lists individual municipalities and their documents. **Review** opens classifications waiting for approval. Choose **+ New collection** to prepare a search. Browsing and previewing are free and never start a job. The default collects and classifies documents from 2023 through the current year in one run. Older jobs keep their original settings.

1. Check one or more municipalities. Search by English or Hebrew name or code, or filter for a missing evidence type. **Select all** adds all current matches and retains earlier checks. **Selected only** shows your list after you clear the search. **Clear selection** removes all checks. The gap filter selects municipalities only. Select document categories or an open coverage target. The target supplies the relevant categories and intersects open years with the date range. A planning or programme inventory gap covers years from 2023.
2. Open **Types** and enter **Other document types** as comma-separated phrases in the source language. A phrase in a title or decoded URL qualifies alongside the selected categories. These phrases guide discovery and never create verified labels. Add optional topic phrases and exclusions. These are case-insensitive substring searches in the title and decoded URL. For a verified import the reviewed title, topics and year are also used. When both filters are present, a category or custom type must match and at least one topic must match. Exclusions take priority. These clues can miss a document with a generic title or match an unrelated file.
3. Choose **What should the desk do?** Open **Schedule, models & budget** to change the run mode, stages, models or spending limit. A step checks one index, fetches one document, processes one original or imports one verified record. A single register can expose many links. Newly found pointers are retained for provenance. Only eligible documents are selected for further steps. A link or an extracted page alone never closes a gap.
4. Use **Save or reuse settings → Save settings** to remember the selection and shared settings in this browser, excluding the balance and key. To replace one, save under the same name. **Preview collection** counts candidates and shows skipped cities and the chosen stopping rule. Busy municipalities and those without open target years stay out. Single-pass runs without candidates are skipped unless topic planning may find more. Repeated runs can wait for work. Changes to settings require a new preview. Planner synonyms and newly discovered documents can change the eventual count. An empty preview does not establish that the city has no publications.
5. If the archive is paused, **Enable collection** separately asks to release the current recognized archive stop and desk pause. The original markers are moved to the desk's private pause history. This affects the municipal command-line collector as well. Unknown markers and the separate resident-source pause stay in place. No paused run restarts automatically.
6. **Start collection** asks for confirmation of the batch size, work limit, model usage and any archive writes. The desk queues one run per ready municipality in a single transaction. If another job starts for one of them after preview, preview again. One active job is allowed per municipality. Set **Parallel municipalities** in **Work → Usage & settings** to run 1–8 municipalities at once. **Parallel API classifications** separately limits how many of those municipalities can classify at once using Verified fields or Source Agent with the API. Both limits default to 4, apply across batches and survive restarts. For example, 6 municipalities and 4 API classifications leave room for two more municipalities to download or extract files while all four reviewers are busy. Each municipality works on one document at a time. Legacy and signed-in Codex classification share a separate single slot. Raising it opens slots immediately. Lowering it lets current steps finish. Each city returns to the queue after one operation. The desk limits downloads to one at a time per publisher host, runs at most two text readers and writes to the archive one at a time. Paid web searches run one at a time. Waiting for these resources frees a slot for another city.
7. Open **Work**. Each task shows the stages it will run and one main action. **Details** holds the batch budget, progress, terminal and stop control. **View results** opens the municipalities in that batch. A paused task opens a confirmation showing the eligible cities, any blocked cities, the spending limit for API work and where passing records go. Cancel leaves the job paused.
8. **Results** includes all open runs and the 500 most recently updated ended runs. **Show 20 more** expands the list. Filter by batch and status, or search by city. **Details → Activity** shows settings, plans, sources, results, errors and the last 150 steps. The local run database keeps older steps. To retry only failed cities, filter to one batch and **Failed**, then choose **Use settings** for the matches. Review the selection and preview before starting the new batch. Copying settings never changes the original runs.

9. **Delete** under **Current work** ends the selected work and moves its history to **Results → Deleted results** after any active step stops. **Delete group** applies to the group's current work and preserves completed results. Restoring a row restores its history only. Choose **Pause** if you plan to continue. In Results, filter by batch, status or search to delete several ended results across pages. Files, proposals, the run journal, archive records and usage totals stay intact.

| Goal | Settings |
| --- | --- |
| Process a local backlog without contacting publishers | Select **Extract saved files**. Choose Local only. Include undated documents if appropriate. |
| Look for missing minutes | Choose Council minutes under coverage. Inspect open years and review proceedings independently. |
| Research a topic such as parking | Enter phrases in publisher languages or choose a planner. Under source filters include general indexes so an index can lead to a topic-specific document. |
| Find a new page on a municipal website | Enter its official index URL for one city or select **Start at each municipal homepage** for a group. Either planner can prioritize new same-host navigation pointers from the saved page. A specific starting index takes precedence over title filters. |
| Recheck one known register | Open a ready HTML index in Sources and choose Collect from this index. The form selects that index and new links only. Preview before starting. |
| Monitor new publications | Choose due sources, enable new links only and choose **On a schedule** or **Monitor continuously**. Registers are normally due every two days and files every 30 days. Shorter polling intervals do not override those dates. |
| Recheck corrected editions | Select Recheck and leave new links only off. Recently seen sources may be fetched again. Held sources, failed routes and retry backoff still apply. Changed contents at a reused URL require inspection. |
| Import approved work | Choose Pending imports. Only the existing review and readback path can write the archive. Check Documents for source, text, OCR or disagreement tasks still pending. |

Undated indexes remain eligible for discovery. Undated documents require opting in. The new-links option follows source and capture receipts from this run, including later passes, and excludes older pending work. 

### Related meetings

On startup and when a parent arrives, the Desk rechecks pending undated context proposals against their original run's year range. An out-of-range match moves to **Review → Skipped**. Inspect the original or open the linked minutes there. **Return to Pending** restores that saved proposal and its opinions without new inference. The choice persists across restarts. No archive approval or document date is implied.

Discovery saves each register listing even if another page already listed the download. For undated PDF attachments the Desk checks the official publisher, a single number in the file label, the same municipality, a numbered heading and full calendar date in the archived minutes, and matching native text. A catalogue date also requires the same authenticated register listing and a protocol record. A reviewed meeting can match across URLs. Conflicting matches or missing evidence leave ordinary processing in place.

The collection ledger stores the link separately in `meeting_links`. A later archive import rechecks waiting matches. Open **Review → Pending → View differences** or **Final results** to see the related meeting and supporting page. This date is context only and cannot authorize a decision. Before automatic classification, if the linked meeting falls outside the run's years and no in-range year appears in the text or checked register row, the Desk records a run-specific skip. Another collection can select the file again.

Multiple coverage references of the same kind keep their own dates and evidence. On startup the Desk rechecks pending comparisons previously interrupted by duplicate references against saved request receipts. No new model call or approval is involved.

### Signed-in Codex

Choose **Codex · account default** or **Load Codex models** to select an available model. The desk checks ChatGPT sign-in, model and reasoning access at start and pins the model for the run. The same choice is available for saved files, individual retries and second opinions. Review before import is on for a new profile. Existing jobs retain their settings. For an older API job, use **Start processing saved files** with Codex to start a separate job on eligible originals. Resuming keeps the original provider.

Each reading uses a separate temporary Codex App Server thread. The desk sends public source material to OpenAI using the signed-in account allowance. If access fails, the desk cannot switch to an API key. Codex tokens are reported separately. API budget limits apply only to explicitly selected API work, including optional discovery.

In **Review → Pending**, **Request additional opinion** starts a separate comparison. The panel updates every two seconds while Collect is visible. For multi-section documents the bar counts saved section replies. The document count advances when a complete opinion returns. The panel shows elapsed time on the active step and estimates the finish from completed sections. Estimated Codex credits or API cost cover reported usage in this round only. The final totals stay in Pending after the round ends.

To approve saved additional opinions together, choose **Select all**, set **Save on approval** to **Additional opinion**, then choose **Approve selected**. Documents without a usable opinion are deselected and stay pending. This uses no credits. **Request additional opinion** starts a new review.

Choose **View differences** beside a document or select several documents and choose **Compare selected**. Use **Next** and **Previous** to compare saved opinions without spending more credits. Under **Save on approval** choose **Original** (default) or **Additional opinion**. A complete alternate reading can supply the title, document type and topics for a new record. Existing topic updates only change topics. Verified dates, attribution, eligibility and text remain protected. Incomplete or non-retaining opinions cannot replace the proposal. Expand the section evidence for the reasoning. **Close comparison** keeps the selection.

Open a document to compare the readings and inspect any incomplete sections. A problem comparing a saved reply affects that document alone. Missing provider receipts can stop further calls. **Select without an opinion** includes interrupted documents with zero calls and excludes documents already sent. An opinion never changes or approves the proposal.

**Approve selected** shows which additional opinions did not confirm the original proposals. Cancel to inspect a document or deselect it. To keep the originals, acknowledge the warnings and then confirm archive storage. Cancelling either prompt leaves the selection pending. A changed proposal or newer opinion requires another review.

For archived PDFs that already have searchable text, the agent searches the text index and opens selected physical pages of the original. The independent reading sees no previous labels or focus note. One adjudication addresses disagreements. Citations must refer to opened pages. This checks document-level metadata and broad topics with sampled coverage. It cannot certify every page or replace archived text. New originals and scan transcriptions retain page checks and text proof. No local language model runs in this workflow. Local extraction, OCR and indexing remain available.

### Automatic classification and the document viewer

1. **Download documents** saves a copy and its capture receipt. A publisher link alone has no local extraction. **Extract text & tables** is a later operation on local originals. It saves a JSON packet keyed by source section, including text, empty sections, original checksum, OCR pages and available sheet locators. **Extract saved files** lets you process a backlog without downloading it again. Blank scans go to inspection for targeted OCR. Check original pages before requesting OCR.
2. Open [Extracted text & tables](http://127.0.0.1:8817/#extracted) or **Results → Documents → Local files**. **Text & tables** opens the candidate. **Archive text** opens the indexed version. An existing exact archive match may only have archive text. Use page or sheet navigation, search, copy, JSON or **Open original**. Spreadsheet tables show saved cells. PDF grids are suggested on demand from the physical page. They can miss merged cells or get reading order wrong. They never change the extraction or the index. **Download JSON** exports the saved packet or an archive text export, excluding the suggested PDF grid.
3. Choose **Collect and classify documents**. Set the **Classification model** and reasoning independently of search. New downloads are processed before the next register or file in the same municipality. This option checks matching public archived PDFs for missing type, title, date, topics or searchable text. Duplicate and unchanged responses use the captured file when the municipality and digest match. Known fields are retained. Select **Classify saved text** to process an existing queue or use [Ready for classification](http://127.0.0.1:8817/#review) for specific files. After a pause, continue with the same settings. A paid request without a completed response requires separate inspection before another attempt.
4. The local worker freezes the first classification, then makes a separate request with only original source evidence, authority and rules. It uses the same model in a fresh context. Disagreement requires one further adjudication. A final request checks exact selected text against the original. Image reviews require an observation for every rendered page. These are model judgments. Check verified metadata and evidence by opening a document row. Rejected, incomplete, unsupported and unresolved records cannot enter the archive through this review.
5. In automatic merge mode a passing text proof triggers immediate import and readback. The source file, reviewed classification and approved excerpts enter the consolidated archive. The extraction can contain more than the indexed text. In **Documents** or **Results → Documents → Local files**, choose **Classification** beside **Original** and **Text & tables**. It shows the source type, dates, topics, evidence and status. Viewing it cannot start work. The [Classified & imported](http://127.0.0.1:8817/#classified) filter shows results of this workflow. Decision extraction remains a separate process.

### Optional Responses API costs

API search and API classification share one batch limit across municipalities. The preview shows the minimum to start. This covers the selected search allowances and an initial classification allowance. Source Agent or paid scan checks require only a $0.01 minimum in addition to search. The actual next reservation can be larger. A fixed single-file reclassification still requires the full quoted amount. Each paid request reduces the remaining budget by its reported token cost at the configured model rates. Unreported calls retain a conservative hold. Provider charges may differ. The desk can send original pages, numeric workbook values, candidate text and review evidence to OpenAI.

**Economy** is selected in new collection and saved-file forms. For older paused runs, check the option in Continue. It applies to files that have not started. Existing paid reviews keep their original models and request checks. Manual single-file reviews and jobs with Economy off retain full-file reservations of up to four calls per section ($2.40 for GPT-5.4, $0.72 for Mini or $0.20 for Nano). With Economy, the desk reserves one archive section at a time and rechecks the shared limit before each new call. A file that cannot start is deferred while other eligible work proceeds. Continue retries deferred files. A budget pause within a file preserves paid replies and prevents partial import.

When an archived PDF lacks only topics, Economy uses readable saved text for the draft and original page images wherever text is missing or too short. An independent reader always checks every original page without seeing the draft. With GPT-5.4 selected, two Mini readings and a possible GPT-5.4 decision reserve $0.96 per section. Other models stay at the selected level. An uncertain answer cannot win. Cost examples assume agreement or a decision on every section. Neither predicts the bill or changes the budget. The original date, title, type and text stay intact.

Each municipality reviews one document at a time. New Collect classification requests set `sectional: true` and `completeArchive: true`. Classify saved text checks linked public PDFs within the filters. It uses 12-page sections with independent readings and adjudication on disagreement. Only a complete result fills missing fields. Existing populated text and metadata stay intact. A 134-page match needs 12 sections. With GPT-5.4, a topics-only match reserves $0.96 for its first section in Economy or $28.80 for the whole file in standard mode. New PDFs over 24 pages or 80 KB of extracted text use sections of up to 12 pages with cover context and separate text proofs. Conflicting identities or unresolved results prevent import. The manual queue and non-PDF reviews retain the single-request limits. Each request is limited to 24 rendered pages, 80,000 bytes of section JSON, 120,000 bytes of text evidence per request and 22 MB of encoded images. Rendering Office files requires LibreOffice. An XLSX print copy substitutes publisher-saved formula values without recalculation. Missing caches, legacy XLS, unsupported formats, large sources and ambiguous conversions require separate review. An unresolved reviewer failure pauses its municipality. In the separate manual queue it stops that selection. A restart interrupts a review and preserves receipts. Reopening Documents shows the last five batches.

### Review before merge

Turn on **Review before database import** to hold passing classifications for approval. Changing this choice while processing saved files leaves your usual collection settings unchanged. Check the preview when reusing an older configuration. Running jobs retain their initial settings. With this mode on, successful results stay in the local collection ledger. This includes new documents, updates to archived PDFs, recovered scans and pending imports selected by the run. Automatic import and retry lanes skip waiting or rejected proposals.

Open **Review** in Collect or **Review queue** in Documents. Use **Review results** on a run to narrow the queue. Compare the original, proposed type, topics, dates, supporting evidence and proposed text. **Approve and merge** applies one frozen proposal after a fresh source and revision check. **Reject** records a reason and keeps the record out of the archive. A rejected proposal can return to review. It still needs explicit approval. The original archive stays available for existing records.

For an optional second opinion select 1–25 waiting results and choose **Request additional opinion** in the queue or inside one proposal. Choose the reviewer model and effort independently. Confirm Codex use or the separate API reservation. Each PDF section of up to 12 pages uses one request, with the cover repeated for context. Other supported originals use one request. The model sees the original and municipality without the proposed labels, extracted text or earlier reasoning. The desk compares classification fields after the response. It does not repeat the text proof. Filter for **Differences or uncertain** and open an item to see side-by-side values. Differences can reflect wording. Agreement alone cannot prove quality. Review does not change the proposal or publish anything. Approval stores the selected reading within the proposal scope. The separate review queue can be stopped without stopping collection.

### Automatic review and page checks

For a held document, open **Collect → Review → Held** and select the file. **Why this file is held** shows the final disagreement. Expand **Reviewer observations** to compare each note with its original PDF page. An earlier automatic check may have succeeded even if a later disagreement kept the file out of import.

**Diagnose pages…** is available for an unresolved archived PDF section in a paused run. The preview names one document and page range. Confirming checks saved replies against the source and their original requests. The desk pauses before starting an unread section or another document. Use **Continue** to finish unread sections. A complete result from this targeted action always waits in Review. Starting a new classification of the whole file is a separate action.

Responses API collections and continued API work in the desk enable diagnosis automatically for unresolved archived PDF sections. API clients can request it with `autoReview: true` and `diagnoseSections: true`. This applies when neither reading passed adjudication. The original readings and decision remain in the history. The diagnostic compares both readings with every rendered page in that section, alongside short samples of stored and embedded text. It must identify the affected pages and explain what it sees.

- Damaged, conflicting, missing or ambiguous evidence keeps the document held. A better copy or additional context is needed.
- The AI assessment shows which reading was flagged and links to the affected pages. Expand **Source observations** to inspect the explanation. Diagnosis is separate from classification. For example, a heading may omit a detail that is visible inside a table.
- Only a concrete reading or extraction error with sufficient evidence permits a single correction. Both fresh readers see the original images, without the disputed claims or diagnosis. A text extraction error also removes the suspect text from their inputs. Disagreement requires fresh adjudication. Scan transcriptions still need a separate text check.
- The desk uses GPT-5.4 with high reasoning for these checks, retaining xhigh if already selected. It reserves $0.60 per request against the existing batch limit. Diagnosis alone takes one request. A correction adds two readings, a decision if needed and a text check if needed. A second unresolved judgment stops this recovery. The model’s diagnosis and the resulting classification are AI judgments.
- A response that reaches the output limit without an answer is a technical failure. An older 6,000-token diagnosis or 8,000-token correction that stopped at its limit can be retried once with confirmation and a 16,000-token allowance. Both charges stay visible in batch usage.
- When a stronger reading or its checks stop at 16,000 output tokens, **Continue** offers one confirmed retry. The desk allows 64,000 output tokens and a 30-minute response timeout for that retry and outstanding checks on the same section. Each extended request reserves $1.32 until usage arrives. The original budget and earlier charges still apply. Completed responses are checked and reused. Another cutoff leaves the document held.

**Automatic review requested** in Terminal explains why a check started. Follow the later events for the reviewer request, saved reply, validation and decision. If you pause while a reply is in flight, the desk can save it before validation. **Continue** checks the saved request and response without paying for a matching reply again. Later steps can still cost money. For one interrupted run in review-before-merge mode, select **Pause after document** to avoid starting the next document.

The desk requests one required observation for each expected page. It checks page numbers, coverage, nonempty observations, supporting evidence and the applicable classification or text proof before accepting the step. An incomplete response cannot pass just because the model says it inspected every page.

For Economy reviews of missing topics on archived PDFs, the desk indexes passages from the original file when usable embedded text fits the request. A reader selects a passage ID. The desk copies the source text and physical page together. Scanned pages, including pages with just a selectable heading above a large image, use the rendered original. The independent reader sees all images and never sees the draft. In **Review**, expand **Check topic citations** and use **Original page** to inspect the source. A repeated passage can be a page heading.

Older requests keep their original inputs and receipts. A page-zero placeholder cannot become a topic. The desk excludes the entire affected proposal and requires a source check of the alternative. For earlier unresolved readings, **Check PDF citations** can offer a new paid check with additional source evidence. A scanned section with citations consisting only of the same repeated header also gets a fresh reading. Unrelated sections remain saved. **Review → Held** includes unsuccessful additions to existing records, even though the original record remains in the archive.

For each unusable response, the desk gives a fresh reviewer one attempt at the affected step, using the selected classification model within the same budget. This includes missing page evidence, invalid classification fields, unusable text proof, transient server errors and malformed responses. For an incomplete section the reviewer gets the full affected section, including the original pages. A blind review never sees the failed answer. The original response and its usage stay in the journal. Valid disagreements and uncertainty use the existing independent reading and adjudication path. A valid abstention by the final adjudicator stays unresolved. No partial topic set is imported.

**One disputed file does not pause the collection.** Reviewers flag incidental discrepancies separately. If a required claim, its evidence or the text remains uncertain after review, the desk holds that file, preserves the original and continues with the next eligible document. This also applies to multi-file selections in Documents. Open **Review → Held** for the reason and **Reclassify** to try the file again. Processing saved files from Results skips these holds. A run can finish with gaps while other files await approval. A run paused by an earlier version still needs **Continue** once.

A second reply with incomplete evidence also holds only that file. The original responses remain in Reviewer history. If the reviewer cannot access the original or the service cannot return a reply, the run still pauses. Open **Results → Documents → Classification → Reviewer history** or **Automatic reviewer used**. The newest activity appears first. The document history includes the stage, page range when available, model, reason and result of the calls. Pending proposals show the same history in **Review**. When no new source evidence is available, Continue moves past the failed review and leaves that document out of import. A budget pause resumes the interrupted work after checking saved responses. Missing keys, expired grants, protected or changed sources and unsafe requests still block processing. A deliberate pause or a service restart never authorizes an unreported call to be repeated.

The desk sends the top-level flag `autoReview: true` when starting or resuming classification and when requesting manual classification. Older API clients can send this flag with their existing request. Manual classification keeps the four-call limit per document. Optional second opinions are separate and never recursively reviewed.

### Review one saved document

In **Results → Documents**, use **Classify and review** beside a file or inside its classification. It appears for extracted files ready for initial classification and eligible archived PDFs with missing fields or text. A free preview lists the missing fields, number of sections and required budget for the selected model. Changing the model or reasoning clears confirmation.

**Start for this file** authorizes a separate job for that document only. For the Responses API, the limit is based on sections and actual charges depend on token usage. Other files and the original job are unchanged. Follow progress in **Work**. Passing proposals wait in **Review** even when automatic import is enabled elsewhere. A separate model comparison is optional in Review. Only **Approve and merge** changes the main archive. If a preview is out of date, reopen the file and check the new preview.

### Finishing saved files

Open **Classification** to see the current step. The panel switches to the proposal when it is ready. The **Review** queue refreshes even when empty. **Review results** on the original collection and on the processing job both find proposals for their files. The proposal still names the job that created it.

If you pause during classification, choose **Continue processing** on the file or in **Work**. Check the run number and scope before confirming. A single-file job continues only that file. A batch continues the interrupted file first and then the remaining files. The desk checks saved replies against the original, the review history and the exact request before reuse. Reusing a reply costs nothing. Unfinished checks can use the remaining budget. If a request has no reply, the desk requires separate confirmation for a paid retry and keeps the earlier usage or reservation. If the evidence or request has changed, inspect the issue before starting a fresh review.

**Review API returned HTTP 503** means the review service was unavailable. The automatic reviewer can replace a failed request once. For previously paused runs with an outstanding request and no saved reply, check the document number, failed step and reservation in Work before confirming a paid retry. A reservation for a request without reported usage is an estimate, not a confirmed charge.

Open **Work** to continue a paused task. **Continue collecting** checks sources or downloads files with the original settings. If classification was off, it stays off. **Continue processing** works on saved documents without new downloads. The desk groups related tasks together. Continuing one leaves the other paused. Only one task can run per municipality at a time.

In **Collect and classify documents**, select **Finish matching saved files and incomplete archive records** to include matching local files and incomplete archived PDFs alongside new downloads. The preview counts archive checks separately. They use the selected classifier, provider, limits and approval setting. A saved original can supply missing document type, title, date, subjects or independently verified text. The Desk checks the original and updates the same record, preserving existing values and text. An inconclusive review leaves the archive untouched. Protected records and intentionally original-only or context-only imports stay excluded. Leave the box clear for new downloads only.

To start processing incomplete files, open **Results → Details → Start processing saved files**. For several municipalities, filter Results by batch and choose **Process saved files**. The free preview counts eligible files by their next step. This can include extraction, classification, filling missing archive fields or retrying an import. Check **Documents** and **Issues** for files without an automatic next step. Links without a saved file still need a download.

Open **Model & budget** for optional changes. Select **Review before database import** to hold passing records for approval. After changes, choose **Refresh free preview**. A large file may need more than the selected limit. **Start processing** asks for confirmation and starts a separate job with its own budget. The original collection and your draft settings stay unchanged.

If a processing job already exists, **View saved-file work** opens its details. Its file count covers the documents it has worked on so far. The source run’s incomplete count covers the original selection. The **Processing saved files** filter finds these jobs across batches.

In the legacy classifier, new scan-only PDFs use local OCR as a candidate for normal source verification. Source Agent reads original images directly and can store an approved original without a verified transcription. Archived PDFs without text use two-page visual transcription sections, independent reading and a separate text proof. Zero-page index failures are checked against the original PDF. Missing evidence, conflicting claims and rejected text prevent publication. An unresolved source judgment goes to Issues. Each scan request requires a separate transcription for every physical page. Page notes alone cannot serve as text. A page without readable material can have an empty entry, and an unreadable scan must be flagged. Missing page entries or rejected text still block import after the automatic recheck. The collection moves on to the next document. An accepted recovery writes pages, search entries, counts and metadata together. Older runs keep their settings.

**Finished with gaps** means there were failed steps or some linked files still lack text or classification. **Fully classified** means every linked file currently has searchable text, type, title, date and topics, with no failed steps in that run. This measures field presence, not independent verification of historical labels or completeness of a municipality’s website. **Finished** alone applies when there were no linked files or errors.

### Reloading the desk

The current tab keeps valid collection settings and selections in session storage. Reloading a Responses API or local preview recalculates counts without launching collection. Named configurations remain separate. Avoid putting secrets in any search or URL fields.

For API work, enter the project key in the preview. Open **Save key for future collections** to choose where to keep it. **Save in Mac Keychain** keeps it across restarts. The same browser profile at the same desk address keeps a random reference that grants use of that key. Use this only on a private Mac. **Manage saved key → Forget key** deletes this desk’s saved copy. Clearing browser data instead loses the reference and may leave a “Municipal Collection Desk” entry in Keychain. **Keep for this tab only** stores the key in server memory for up to 12 hours or until restart. Neither option changes the provider’s expiry or spending limits. Running jobs retain already authorized credentials.

The desk carries forward the entered credit estimate for the same grant expiry and subtracts each new batch’s full reservation on start. It cannot see other spending or unused reservations. Check the grant page and correct the estimate as needed. With a saved key, confirmation carries across scopes for the current day. Each start still requires approval.

### When a collection stops

| Mode | Per municipality |
| --- | --- |
| Run once | Drain currently eligible work, including new links found along the way. |
| Limit documents | Stop adding documents at the selected number. Finish eligible processing for those items. Index visits and duplicates do not consume document slots. |
| Until success | Drain the queue and retry after the interval until a result reaches the deepest selected stage. With a gap target, continue until its selected years are closed by verified evidence. |
| On a schedule | Check now and repeat daily, weekly or every 30 days until stopped. |
| Monitor continuously | Check now and repeat after a custom interval of 5 minutes to 30 days until stopped. |
| Set steps and passes | Set 1–500 operations per pass and 1–90 passes. Existing saved configurations retain this behavior. |

Persistent success means a new link for register checks alone, a new usable delivery for downloads, nonempty candidate text for processing, or a verified database readback for storage. Finishing a queue does not certify municipal coverage. In particular, a target requiring independent review can stay open indefinitely. New checks respect source due dates, the chosen filters and publisher holds. Use **Due and untried** to allow retries. A failed source is held after three failed deliveries or a permanent HTTP refusal. Inspect Issues for blocked records. Monitoring does not bypass these safeguards or perform independent review.

Intervals run from the end of a check. The desk server must be running. Closing the tab is fine. Reopening the server restores queued and waiting persistent, scheduled and continuous runs if collection is enabled and they have no pending credentials. Explicitly paused jobs stay paused. Inspect interrupted operations before resuming. The server installs no login item.

### Run history

The desk shows one budget per batch. Check **Work → Details** for an open task or **Results → Completed batch costs** for past work. Each municipality’s **Details** shows its own usage. Batches on the same API project draw from the same credits, so do not add the remaining limits together.

**Edit batch budget** changes the desk limit for all cities in an active or paused batch. The estimate uses reported API tokens at standard rates. The remaining amount subtracts estimated spend and reservations for calls already started without usage figures. It excludes future calls. Edits cannot go below commitments. If the next call would exceed the remaining balance, the worker pauses that city before sending it. Raise the limit, then continue the paused task in Work. Changing a batch does not change the provider key limit, add model calls, release a pause or cancel a request already sent.

**Documents** shows the full local path and publisher URL of each original associated with a successful download, processing or storage operation. Choose the local path to open a verified PDF or download other content. Files on hold are unavailable. **Discovered links** lists newly found publisher links separately, including links outside the date filter. Each tab has its own page controls.

### Terminal

If **Live updates disconnected** appears, the displayed run status is the last one the browser received. Check the time beside the warning. If the server has closed, double-click [Open Collection Desk.command](Open%20Collection%20Desk.command). Leave the existing Collect tab open. It reconnects automatically and never resends a command. Check **Work** before clicking **Continue**, especially if the connection dropped just after a click.

The Collect page refreshes every two seconds while visible. **Since resume** counts steps that started after the latest resume in that batch. The batch total includes earlier work. A checked index may yield no new links. A downloaded file can already be in the archive. **Archive writes off** means collection can download and process files, while importing verified records requires a separate authorized run. For paused work, choose the task you want to continue in **Work**. Opening the page or its terminal never starts collection.

Under **Work → Details**, **Terminal** shows events for that task. The **Terminal** at the top of Results shows events across all cities. In one municipality’s **Details**, it shows that run only. Older and Newer navigate saved events. Pause display only freezes the viewer. **Open Mac Terminal** starts the fixed local viewer for all runs. Ctrl+C exits the viewer. For a single run from the collection directory use the archive Python interpreter with `console_log.py --run 123 --all`, substituting the actual run number.

The transcript starts with jobs run after this feature was installed. It contains settings, operation inputs, public links, status changes, model messages, outputs, failures and file references. It omits authorization headers, binary bodies and private reasoning. URL queries and key-like strings are masked in the viewer. Treat the local run database as private. It contains prompts and any excerpts authorized for investigation. Never enter secrets in search fields.

**Pause** preserves progress. **Continue collecting** and **Continue processing** use the last saved operation. Stopping permanently ends that run, including future scheduled checks. Downloaded files, saved text, database records and history stay in place. Use **Pause** for a break. **Pause all** also sets the desk pause for command-line collection. After **Enable collection**, choose which batch or city to resume. A network operation may wait for the current read or timeout. A completed database commit remains recorded. Reconcile interrupted imports using the receipt checks below. Three operation errors in one advanced pass stop that job. Failed runs can be inspected and copied. A finished pass can still have errors or unresolved coverage.

If an earlier batch stopped after a planning error, **Restore to paused** appears for eligible runs. It keeps the original failures in Terminal, leaves finished and stopped runs alone and makes no requests. When you continue, matching completed replies can be reused. The desk rechecks temporary link IDs against the saved source list and skips them if the list changed.

### Search assistance and billing

**Local search** is the default for discovery. For a fully local run disable **Classify documents** too. **OpenAI Responses API** uses a project API key for optional search planning. [OpenAI’s credit terms](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions) cover eligible Responses API calls in the linked organization and exclude Codex usage, even through an API key. Promotional credits are used first. Purchased credits may be spent once they run out. The desk cannot guarantee grant-only billing or check your actual balance.

1. In Search assistance choose **OpenAI Responses API**. Optionally set a batch cutoff date. Leaving it blank keeps any Desk-wide cutoff in effect. The server blocks new planning requests from the beginning of the selected date in Israel. Check again after renewal.
2. Preview. Check [credit grants](https://platform.openai.com/settings/organization/billing/credit-grants) for the linked organization. Use a [project key](https://platform.openai.com/api-keys) belonging to it. Set the balance under **Collect → OpenAI API** or confirm it at the first launch. Enter the key in the local preview. **Check API access** optionally sends a key to the [model list endpoint](https://developers.openai.com/api/reference/resources/models/methods/list) and filters the compatible choices. Listing a model cannot guarantee a successful inference request. Keep keys out of topic fields, configuration names, commands and chat. The batch confirmation covers the chosen search and classification stages. A manual selection in Documents has its own confirmation.
3. Choose discovery and optional investigation models independently. The desk reserves $0.01 for [GPT-5.4 nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano), $0.03 for [mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) or $0.10 for [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4) per authorized call, using standard pricing, a 24,000-byte request cap and 1,200 output tokens for None or Low and 2,400 for higher reasoning. The batch limit defaults to $10. Before starting, the total reservation must fit both the limit and the entered balance after pending reservations. This is a local admission check based on estimated costs. It cannot cap the provider invoice. Each role runs at most once per city across all checks. No automatic paid retries. The API usage panel sums reported input and output across desk runs, including incomplete responses with usage. Run history shows individual counters. Calls without usage receipts cannot be counted. The desk records reported token counts and estimated cost in Activity. Other applications can spend the same balance. Use Local only to avoid any billing risk.
4. The key is held in server memory for pending calls, including paused ones. Stop a pending job to discard its key. Restarting clears in-memory keys. Confirm with the saved Keychain key or enter a project key if a call was pending. If a completed API response arrived during a pause, the desk can reuse it after checking the original request, reply, usage and permitted source IDs. An interrupted call without a matching usable response stays blocked. Check usage and authorize a fresh run to try it again. Requests use no tools and set store to false. A bad plan affects only its own municipality. The planner receives the allowed source IDs. The desk discards suggestions outside the supplied list and keeps the original reply for inspection. Shared access, capacity and server failures (HTTP 401, 403, 429 or 5xx) halt pending API plans in that batch. A request already sent can still incur usage after a pause or stop. Inspect usage before retrying.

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

Send the same spec with action start only after authorization. The response contains the run ID. The allowed options and bounds are in [scope.py](scope.py). To use Codex, request action models first, set model and effort inside spec, and pass allowCodex true outside spec. Automatic classification uses the classify lane plus classModel, classEffort, grantUntil and budgetCents in the spec. Include process alongside file for new downloads. At start, set shareOriginals, allowAPI and allowStore true with the project credential and availableCents. The store lane handles previously verified pending records and requires allowStore. Use GET /api/runs with city or id for status. For pause, resume and stop, supply a numeric id and matching city, or the batch number in `batch`. A partial batch resume returns the number changed and the skipped cities with their reasons. The global pauseAll action affects every run. Send `{"action":"workers","workers":4}` to set the shared limit without starting or resuming work. Never start a live run as a connectivity test.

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

The worker checks indexes every two days and individual files every 30 days when due. Polling one ID is an explicit immediate check. The worker uses validators when provided, saves immutable response bytes, and compares SHA-256. It keeps a 25 GiB disk reserve, accepts PDF attachments up to 256 MB after checking the PDF signature and disk reserve, caps other responses at 80 MB and retries transient errors with backoff. Access failures and missing pages go to Issues. Never repeatedly request a blocked URL. Scans, unresolved authorities, prior review packets, mismatched editions and existing originals without text have separate queues.

### Municipal files delivered by external storage

An unfamiliar redirect puts that file in **Check**. Verify the municipal register link, the original download address, and independent evidence for the observed storage object or tenant directory. A redirect or bucket name alone cannot establish the relationship. Use the source ID from the issue and a query-free HTTPS scope.

```sh
"$py" "$desk" approve-storage "$source_id" "$storage_scope" --evidence "$verification_reference"
"$py" "$desk" poll "$source_id"
```

Prefer the exact object. A directory ending in `/` allows other query-free objects below the same verified tenant path for this municipality. Never approve a shared directory. Storage query values are hashed, so a changed signed address requires fresh verification. Do not put credentials or signed links in evidence. This permission is separate from `--approve-host`. It only covers redirects from files independently traced to the municipality's HTTPS register. Each external hop requires approval. The ledger retains the original municipal address and register evidence. Verified fields receives query-free municipal URLs.

## Small review tasks for Codex

For a separate source review, use a capable reviewer with one original, the rules below and one submission template. Each claim lasts one hour. The command returns a small packet with the source path, digest, ID, step and empty submission fields. The initial packet also references candidate text with physical section numbers. Pass only the independent packet and original to an independent reviewer. Keep the initial judgment, model guesses, suspected problems and expected answer private until the blind judgment is committed. Use a separate permitted adjudicator only on disagreement. The program checks different worker IDs and frozen records. It cannot authenticate human identity or prove that a reviewer actually looked at a page.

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
```

A successful proof normally stores the record immediately. To defer this on the command line, add `--defer-import` to submit. Use `store` with the item ID for deferred imports or a checked recovery.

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
"$py" "$root/collection/test_verification.py"
NODE_PATH="$(npm root -g)" node "$root/collection/test_ui.cjs"
```

The Python checks use a fabricated PDF, mocked public responses and a temporary archive with the real table definitions. The browser checks use a disposable ledger copy. These checks do not validate live publisher availability, production imports, real source judgments or ongoing coverage.


### Meeting attachments and collection years

New Source Agent 5 packets can include a short list of same-municipality archive
records with a verified meeting date. Numbers in the listing or opening text select
candidates only. Both readers must independently identify the same parent. Conflicting
dates, a changed parent original or an unresolved child date conflict prevent reliance
on that link. The archive stores the link as `meeting_attachment` and records
`related_meeting` as the catalogue year basis. This permits context-only storage
within the selected years. The child receives no governing date or decision permission.

Previously sealed packets keep their original inputs. For a historical skip with a
completed context-only review, a trusted local review can record two independent
source assessments via `meetings.record_review`. With the run paused, use
`batch_candidate.collection_run.reassess` to authenticate the worker and stage the
item for operator review. A date-screen-only result still requires full classification.
