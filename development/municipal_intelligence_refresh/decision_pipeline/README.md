# Decision desk

Open [Process](http://127.0.0.1:8786/#process) to run batches or [Documents](http://127.0.0.1:8786/) to inspect individual sources. If the desk is stopped, double-click [start.command](start.command). The service listens on this Mac only. Leave it running for scheduled checks. The default is every five minutes. **Sync now** forces a comparison. Stop the launcher with Control-C.

## Extract from one document

Open **Documents** and search by title or ID. Select a PDF or image, then **Extract decisions**. Check the original, edit the USD spending limit if needed, and choose **Preview extraction**. The Desk checks eligibility and shows the file, page count and estimated cost. Only **Start extraction** submits the confirmed request. **Choose other files** restores the previous batch setup.

Open [Results](http://127.0.0.1:8786/#results) for saved Hebrew results in this workspace. Search within a result by Hebrew text, amount or ID. Use a page link to see the evidence and **See why** to inspect a held detail when available. [Register](http://127.0.0.1:8786/#decisions) contains reviewed outcomes from the separate register workflow.

## Automation

Open **Automation** in **Documents** or **Process**. Choose manual sync or checks every 1, 5, 15, 30 or 60 minutes. **Include new Collection municipalities** adds approved authorities on sync. Turning this off keeps existing selections. Manual mode waits for **Sync now**, including after a restart with an existing queue.

Automatic processing is off by default. Set the daily USD limit, choose when new runs can start, and confirm the API key and charges. The Desk records hashes of originals already in the entire catalogue, including unselected municipalities. Only new eligible originals enter automatic Hebrew API batches, one at a time. Existing documents, other stages and retries remain available through manual processing. **Sync now** can trigger paid work when enabled. Find automatic batches under **Results**.

Start windows use the Mac's clock, can cross midnight and do not interrupt a document in progress. The daily cap counts automatic requests by submission day. New batches need at least $1 remaining. Unsettled reservations block new starts. Manual batches and Collection Desk have separate limits. A failed automatic run pauses new starts for inspection.

Closing the browser leaves the scheduler running. A server restart or **Pause all** requires fresh confirmation to continue automatic starts, keeping pending arrivals. Paused batches require an explicit resume in **Process → Activity**. Turning automatic processing off pauses current work at the next safe step. Turning it back on takes a new snapshot and skips the backlog.

## Run a batch

1. Open **Process → New batch** and choose a task. **Prepare pages** is the local default. Choose **Hebrew decisions · API** for Hebrew extraction and set the spending limit. Direct Codex and paired comparison are also available.
2. Search **Municipalities** by English or Hebrew name or authority code. **Select all** selects the current matches. Use **Save or reuse settings** for named setups in this browser. The tab also restores your last valid form. Keys are never saved.
3. Under **Documents**, enter years or topics if needed. Expand **Coverage** to choose a Collection Desk coverage target. Use **File type and other filters** for priority, file format, undated files and excluded phrases.
4. Check **Limits** for files per municipality and pages per file. **All** removes the corresponding limit. For register tasks, expand **Models & reasoning** to choose the service, model and effort for each role.
5. The count updates automatically. **Preview batch** shows scope, sample files, models and any API budget. Select **Start batch** to run this manual selection. The server checks that the selection is still current. New arrivals belong to a later batch.

## Follow progress and inspect results

- **Process → Activity** lists active and paused batches. Use **Details** for settings and controls. **Usage & settings** shows model usage and sets parallel municipalities from 1 to 8. **Pause all** lets current steps finish before pausing. Resume per batch or municipality. **Stop** releases unfinished work and keeps saved results.
- **Results** lists Hebrew runs and register batches separately. Open **View results** for the decisions or **Costs and activity** for usage. Filter register batches by municipality, batch or status. **Use settings** copies a selection without starting work.
- After starting a full cycle, **Decisions** opens automatically. Results update as each document completes review and any required edition check. Open a decision to see its evidence. Other stages open **Documents**. Click a title for its source and issues, **Text** for page text and validated English, or **Readings** for saved passes, including provisional drafts. **Activity** shows steps and usage.
- **Process → Review queue** opens the document queue for translation checks, decision checks, disagreements and edition comparisons. Switch to **On hold** or **With open issues** to inspect gaps. Viewing a document leaves its review status unchanged.

| Stage | Where the run stops |
| --- | --- |
| Prepare pages | Local rendering and evidence checks. No model use. |
| One draft per document | One initial translation packet or one initial extraction if the validated English is ready. Drafts stay provisional. |
| Validated translation | Independent Codex translation check and resolution of disagreements. Original proceedings can then enter extraction. |
| Full decision cycle | Continue from the current stage through source review, extraction and independent review of outcomes. Unresolved evidence and edition comparisons stay visible for supervised work. |

Finished files count progress through the selected stage. The **Register** tab includes reviewed referrals and reports as well as votes. The controls do not publish anything.

### Hebrew decision candidates

The [Hebrew workflow](../decision_hebrew/README.md) uses the original document
directly. **Reading document** and **Independent review** run separately.
**Resolving findings** checks both readings against the original. **Saving
results** stores the candidate in its private run folder. Results and Activity
show completed requests, page coverage and interruptions. Unverified readings
stay private. API spending and signed-in credits have separate controls.
This workflow leaves the operational register and translation queue unchanged.

In **Results**, the OCR line above **Scan evidence** counts
reused, newly read and unavailable pages for a document. Additional OCR
API cost excludes prior Collection checks and the separate cost of decision
extraction. Paired readers share the same page locations. Open a detail to
inspect the original. A locator alone cannot support a finding.

### Matching Collection Desk

In **Documents**, select **Include Collection municipalities** to add approved Collection Desk authorities to this workspace. Future syncs retain the selection. With automation off, sync starts no model work. Then use **Process → New batch** and choose **Hebrew decisions · API** or **Hebrew decisions · Direct Codex**.

Collection approval permits storage. A separate review grant allows the Desk to check the municipal issuer, date and date role against original pages in Hebrew. The reader does not see the proposed date. Only a confirmed match can proceed to independent extraction. **Results** shows the check and its source page. Archive-only records remain restricted across aliases for the same municipality and original. The Desk checks live permissions again during processing.

Hebrew candidates stay outside the operational register. The register retains its verified English workflow. Paired comparisons still exclude managed originals because their reference reader runs before the candidates. Historical approvals retain their original contracts.

**Coverage target** in **Process → Coverage** and **Documents → Filters** uses Collection Desk’s seven targets. Choose **All eligible years** to include sources without a recorded target. Totals under a target cover all municipalities and stages. The batch count applies your settings. Files with more than one target can match each one. For example, December minutes can cover the next budget year. Select council minutes to filter by meeting year or council budget adoption to filter by fiscal year.

Sync reads the stored Collection Desk review and its verified coverage. For older imports it also accepts the checked planning and programme inventory behind Collection Desk’s coverage table and source-reviewed held council records with matching receipts. A newer review takes precedence, including an empty target list. Archive descriptions and discovery clues never assign a target. Older saved filters remain visible until cleared. Coverage controls selection only. Sealed originals remain closed, and the decision evidence requirements are unchanged.

### Models, cost and recovery

- The desk reads the signed-in model list for initial Codex work, independent review and adjudication. **Refresh Codex models** retries this lookup after a sign-in change. Choose a model and effort separately for translation, extraction, review and adjudication. Confirming a model batch sends its evidence to the listed providers. Codex uses the local sign-in and a fresh, tool-disabled context per assignment through the [Collection Desk client](../../../municipal_data/collection/codex_plan.py). A blind reviewer receives the source without the competing judgment. The adjudicator receives disagreements. Earlier registration and evidence requirements still apply.
- The optional **OpenAI Responses API** can draft translations and extractions. Review and adjudication use Codex. Confirm spending for each batch. To reuse Collection Desk’s saved project key, start the stopped desk with `./start.command --link-collection-key` from this folder. The default browser has 90 seconds to redeem the single-use link. It saves only the same opaque reference that Collection Desk uses. The existing key stays in Mac Keychain. **Disconnect this browser** removes the local reference and leaves the shared key intact. For a different project, disconnect first and enter a key for just this batch. The API budget is shared by the municipalities in that batch. It does not cover Codex plan usage.
- **Edit batch budget** changes the local spending allowance. Each API attempt reserves an estimate for 240,000 input tokens and up to 16,384 output tokens. Reported usage replaces the reservation. Unknown usage remains reserved. Cached-input discounts are ignored. Check the provider for actual charges. The estimate uses published standard rates for [GPT-5.4 nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano), [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4). Rates can change.
- Automated image review accepts direct PDF or image evidence. Converted files need comparison with their originals. Oversized packets go to supervised work above 16 images, 22 MB of images or 120 KB of text. The preview excludes known incompatible packets from the per-city limit. Rendering can reveal further limits. Use the manual workflow below without dropping pages.
- Model failures pause remaining work. Inspect **Activity**, **Readings** and open claims before continuing. If a saved reply leaves a claim open, choose **Results → Documents → Recheck saved reply** after fixing the cause. The desk checks the original response against the same evidence without making a model call. Activity keeps the original error. Pending work stays paused. **Resume** continues pending files. It does not replay an interrupted provider request. After a restart, check the saved results and confirm charges again when prompted. If only the final Codex checks remain, no API key is needed. When funds are insufficient, Resume shows the current minimum limit before you decide whether to change it. Linked browsers can reuse Keychain. The desk stores settings, job history and usage in its SQLite database. Each model assignment has a packet directory with the request, the raw answer when received, and the parsed submission when available. A draft fact can be linked to an exact, unique passage on its cited page. Undeclared group links force adjudication. A publisher link can supplement an issuer check only when the archived catalogue and download receipt match the original. It cannot establish an outcome. Only one server may schedule work from a given queue.

## Daily work

1. Open **Documents → Filters**. Select the **New** queue for arrivals or **Priority** for prior protocol leads. The seven stage totals cover the whole collection. Use the table filters to narrow the list. A discovery entry is an earlier screening result. A reviewed file can be a supporting source. Neither count measures the number of decisions.
2. Open a source. Check the original, prepare pages and expand **Manual assignment** to use **Copy claim** with a unique worker ID. A worker can also claim the next eligible source directly. Each claim creates a private request folder and prints the exact submit command.
3. Use **Log issue** for an uncertain reading, missing annex, reference, vote or amount. Add the page and item if known. **Block work and export** pauses that source until someone records a resolution. Closing a manual note preserves the note and its resolution. System and archive evidence gaps stay attached to their evidence.
4. Open **Register** and select **New workflow**. The register includes other outcomes such as referrals and reports. Filter by **Approved** when counting approvals. Inspect the exact quote and open its source page. Check **Find references** for candidate documents. Inspect both originals before asserting a relationship.
5. Check **Issues** before using the results. Follow links in both directions. Record a new lead when a later document could clarify an award, payment, correction or cancellation. A search match alone never creates a historical action.

## Operating the queue

These shell examples use the existing project environment and do not launch models. An assigned worker does the reading. Independent checks and adjudication require fresh, separate reviewers under the repository rules. CLI claims skip sources assigned to batches.

```sh
python_bin=/Users/igor/Desktop/projects/DocSegmantation/.venv/bin/python
desk=/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/pipeline.py
"$python_bin" "$desk" sync
"$python_bin" "$desk" status
"$python_bin" "$desk" jobs
```

For a short assignment, the following command prepares missing pages on demand. Use a stable ID for the actual worker. The page cap applies to the complete document and is checked again after conversion. If a file turns out to be longer, its pages stay ready for a larger assignment.

```sh
"$python_bin" "$desk" claim --actor reader-01 --band priority --max-pages 5
```

A claim returns an absolute path to `request.json`, a token and a submit command. The worker reads the instructions and indicated evidence, saves the completed reply as sibling `reply.json` and submits once. The inspection flag requires an explicit true value. Exact repeats are safe. A rejected response stays in the attempt history. Fix a formatting error without changing the saved judgment. A new interpretation belongs in the review process.

| Assignment | What the worker receives | What moves it forward |
| --- | --- | --- |
| `read` | Original pages, native text and provenance, up to four pages per packet | Eligibility, complete English and an explicit description of any obstruction |
| `check_read` | Same original evidence with earlier judgments hidden | Independent page reading. Differences go to `resolve_read` |
| `resolve_read` | Originals and competing readings | Adjudication of disputed units only. Essential ambiguity blocks the source |
| `extract` | Validated English files in physical order and the procedural taxonomy | Account for every agenda position, including administration, group actions and unresolved outcomes |
| `check_extract` | Validated English and originals, without the first extraction | Independent complete reading, including amount ownership, conditions, votes, actors and exclusions |
| `resolve_extract` | Competing interpretations and their evidence | Resolve conflicting items. A grouping change requires reconciliation of the whole agenda |
| `compare` | Possible editions in the same municipality with matching date or meeting number | Compare both originals. Alternate or unclear copies stay out of new admissions |

Use `claim --actor WORKER_ID --stage STAGE --doc DOCUMENT_ID` for an assigned check. A validator must receive only their packet and its referenced evidence. The original author must never submit the independent judgment. The desk rejects reused IDs across incompatible roles. These are local controls. It relies on the operator to keep reviewer contexts separate and attest to actual inspection.

### Handling expensive and ambiguous cases

- Prefer small, clear protocols for low-cost workers. For a long table, keep its headers, ownership and continuation pages together when reading. Check the preceding and following page. Semantic extraction still requires the complete meeting, including appendices and closing. If the evidence cannot fit, record a blocking issue and use a suitable context. Never submit a partial read as complete.
- Use separate references for each request in a combined motion. In the [worked example](checkpoint/decisions.json), two requisitions share an annual approval. Two other requests each have their own approval. The two requests to Procurement are follow-ups. No supplier, price or vote count follows from those approvals.
- Keep the exact printed amount, scale, period, VAT, owner and financial stage. Group totals only when comparable. Arithmetic conflicts are withheld. Keep project location separate from the committee venue. The outcome type and subject topics are separate fields.
- A file's catalogue page count can be misleading. The Kfar Saba Word example has one indexed block and seven rendered pages. The fixed-width HTML example needed a wider print area to preserve the table. Compare converted pages to the original. Check omitted resources, hidden spreadsheet cells, handwritten selections and clipped text. Lock or flag missing coverage.
- Different wording can trigger adjudication even when the substance agrees. Keep the independent reading blind. Never use the earlier text to steer the reviewer. One independent check and one adjudication are the normal limit. Unresolved judgments have no usable final label.

### More commands

```sh
"$python_bin" "$desk" batch --band new --limit 2
"$python_bin" "$desk" find municipality-ramat-hasharon 41060
"$python_bin" "$desk" leads doc-055b55af44c32039ca9f
"$python_bin" "$desk" audit
```

**Batch** prepares files in sequence without claiming or approving anything. **Find** searches the existing municipal text index. **Leads** looks up up to ten distinct identifiers from a source, with up to ten indexed page matches per term before removing the source itself. Missing text or a missing hit leaves the question open.

A claim becomes overdue after an hour. Confirm the worker has stopped before using `release TOKEN "Reason"`. The queue never steals an active claim automatically. If source bytes or pages have changed, sync the replacement or restore the exact original evidence and use `restore DOCUMENT_ID`. This command can reopen an integrity interruption only. Failed preparation can be retried after correcting the converter or file access. A new source hash creates a separate version. Retiring a referenced version creates a follow-up issue.

**Export** takes a new directory, for example `"$python_bin" "$desk" export /Users/igor/Desktop/projects/DocSegmantation/runs/municipal_decisions/next-checkpoint`. It checks active evidence before writing. Use a fresh output path each time. The [example](checkpoint/) contains new reviewed outcomes, issue history, status, an integrity check, saved passes and final resolutions. Match the initial and independent tokens in the resolutions to the saved judgments. A whole-agenda resolution compares the full lists because their row counts can differ. Earlier research stays separate. The export is for research use. No website, model training or production database is updated.

## Files and limits

- The read-only [catalogue](../../../municipal_data/database/corpus.sqlite3) and [revision 29](../protocol_research/revision-29/research.sqlite3) supply the originals and prior research. The initial scope contains 29 municipalities, excluding Ramla. Exact byte matches within a municipality share a queue entry. Metadata and aliases remain separate.
- For an authorized expansion, use `pipeline.py sync --collection-authorities` with the Decision Desk interpreter and the intended queue. This imports the current set of approved collection authorities into that queue’s scope. The ledger, catalogue and collection scope must agree on name and code, and the scope must say `collect`. Existing city IDs stay unchanged. Later syncs keep this selection and stop if a selected authority loses its binding. Use the explicit option again or enable automatic inclusion for future authorities. Expansion can bring existing archive records into the queue. It starts no model jobs and grants no translation, coverage or extraction approval.
- The live [queue database](../../../runs/municipal_decisions/desk.sqlite3), page bundles and assignment packets live under [runs/municipal_decisions](../../../runs/municipal_decisions/). Keep these together when backing up. Stop the desk and let any active CLI writers finish before copying. The delivery ZIP excludes the large queue database. It contains the example and code, and requires the original project data to operate.
- The development environment uses Python with PyMuPDF, LibreOffice for Office files, Node and global Playwright Chromium for offline HTML and text. The renderer runs one conversion at a time. Unavailable converters, password protection or unsupported formats create holds. There is no separate OCR repair step.
- [Field notes](../protocol_research/field-notes/municipal-protocols.md), [English workflow](../../../docs/semantic_extraction_workflow.md) and [outcome rules](taxonomy.json) explain the evidence requirements. The local taxonomy is pinned. Change the rule version when the interpretation contract changes.
- Run `"$python_bin" -m pytest -p no:cacheprovider -q /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline` for synthetic workflow and provider tests. Run `node /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/check-ui.cjs` and `node /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/check-batches.cjs` against the example checkpoint. The optional `--scratch` checks require a disposable queue copy launched with `DECISION_WORK` and another port selected with `DESK_URL`. They prepare real files locally. The model replies in automated tests are simulated.

