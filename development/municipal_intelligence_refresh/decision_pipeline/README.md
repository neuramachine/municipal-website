# Decision desk

Open [Process](http://127.0.0.1:8786/#process) to run batches or [Documents](http://127.0.0.1:8786/) to inspect individual sources. If the desk is stopped, double-click [start.command](start.command). The service listens on this Mac only. Leave it running to check the catalogue for changes every five minutes. **Sync now** forces a comparison. Stop the launcher with Control-C.

## Run a batch

1. In **Process**, choose municipalities by name, Hebrew name or authority code. **Select all** adds the visible matches. To try the controls locally, choose one municipality, **Priority protocols**, **PDF**, **Quick batch**, two documents and **Prepare pages**. A new batch starts only after confirmation.
2. Use **New arrivals** for later additions. **Work priority** controls which queue to search. Choose **All unreviewed sources** to search across priorities. Check the page limit when selecting long documents. Without a specific coverage target, year filters use catalogue years or dates. Many records have no year. Clear **Include sources without a catalogue year** for a strict range. Comma-separated phrases match any listed phrase in the title, ID, publisher URL or catalogue type. They select work only. **All matching files** removes the per-city count limit.
3. Choose the stage below. **Preview scope** shows counts, busy cities and examples. It sends no model request and changes no sources. The server rechecks the selection on start. Later arrivals belong to a future batch. **Save configuration** stores the form in this browser. The current tab also restores unsaved choices on reload. When a stage requires Codex, its available models load automatically, including after reload.
4. Choose **Start batch**. **Parallel municipalities** sets the shared limit from 1 to 8. Each city works on one document at a time. Use **View cities** to pause, resume or stop a single municipality. **Pause all** lets current steps finish and keeps assignments reserved. **Stop** releases unfinished work after the current step. Saved results remain in history.
5. Open **Decisions** on a batch or city to follow individual reviewed outcomes, newest documents first. The list refreshes while the batch runs. **View decision and evidence** takes you to the exact outcome in its source. A document's outcomes appear together after its review and any required edition check.
6. Open **Results** and filter by title, ID, open issues, outcomes or state. **Document** opens the evidence and issue log. **Text** shows each prepared page and its validated English when available. **Readings** shows the saved passes from that run, including provisional judgments. **Batch terminal** shows step history, model, effort, reported tokens and interruptions. **Use settings** copies the scope into a new form. It never repeats a run automatically.

| Stage | Where the run stops |
| --- | --- |
| Prepare pages | Local rendering and evidence checks. No model use. |
| One draft per document | One initial translation packet or one initial extraction if the validated English is ready. Drafts stay provisional. |
| Validated translation | Independent Codex translation check and resolution of disagreements. Original proceedings can then enter extraction. |
| Full decision cycle | Continue from the current stage through source review, extraction and independent review of outcomes. Unresolved evidence and edition comparisons stay visible for supervised work. |

Finished files count progress through the selected stage. Only the **Decisions** register shows admitted outcomes, including referrals and reports. The controls do not publish anything.

### Matching Collection Desk

**Coverage target** in Processing scope and the work queue uses Collection Desk’s seven targets. Choose **All eligible years** to include sources without a recorded target. The count covers all municipalities and stages. Preview applies your municipality, stage, year, priority, page and other limits. Files with more than one target can match each one. For example, December minutes can cover the next budget year. Select council minutes to filter by meeting year or council budget adoption to filter by fiscal year.

Sync reads the stored Collection Desk review and its verified coverage. For older imports it also accepts the checked planning and programme inventory behind Collection Desk’s coverage table and source-reviewed held council records with matching receipts. A newer review takes precedence, including an empty target list. Archive descriptions and discovery clues never assign a target. Older saved filters remain visible until cleared. Coverage controls selection only. Sealed originals remain closed, and the decision evidence requirements are unchanged.

### Models, cost and recovery

- The desk reads the signed-in model list for initial Codex work, independent review and adjudication. **Refresh Codex models** retries this lookup after a sign-in change. Choose a model and effort separately for translation, extraction, review and adjudication. Confirming a model batch sends its evidence to the listed providers. Codex uses the local sign-in and a fresh, tool-disabled context per assignment through the [Collection Desk client](../../../municipal_data/collection/codex_plan.py). A blind reviewer receives the source without the competing judgment. The adjudicator receives disagreements. Earlier registration and evidence requirements still apply.
- The optional **OpenAI Responses API** can draft translations and extractions. Review and adjudication use Codex. Enter a project key for the batch and explicitly authorize spending. The key stays in the running server's memory until the batch closes or the service stops. No Collection Desk key is reused. The API budget is shared by the municipalities in that batch. It does not cover Codex plan usage.
- **Edit batch budget** changes the local spending allowance. Each API attempt reserves an estimate for 240,000 input tokens and up to 16,384 output tokens. Reported usage replaces the reservation. Unknown usage remains reserved. Cached-input discounts are ignored. Check the provider for actual charges. The estimate uses published standard rates for [GPT-5.4 nano](https://developers.openai.com/api/docs/models/gpt-5.4-nano), [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) and [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4). Rates can change.
- Automated image review accepts direct PDF or image evidence. Converted files need comparison with their originals. Oversized packets go to supervised work above 16 images, 22 MB of images or 120 KB of text. The preview excludes known incompatible packets from the per-city limit. Rendering can reveal further limits. Use the manual workflow below without dropping pages.
- Model failures pause remaining work. Inspect **Batch terminal**, **Readings** and open claims before continuing. A rejected reply can leave the claim open for correction. **Resume** continues pending files. It does not replay an interrupted provider request. After a server restart, check the preserved results and re-enter the API key if needed. Settings and usage are stored in the existing desk database. Only one server may schedule work from a given queue.

## Daily work

1. Open **Documents**. Select the **New** queue for arrivals or **Priority** for prior protocol leads. The seven stage totals cover the whole collection. Use the table filters to narrow the list. A discovery entry is an earlier screening result. A reviewed file can be a supporting source. Neither count measures the number of decisions.
2. Open a source. Check the original, prepare pages and use **Copy claim** with a unique worker ID. A worker can also claim the next eligible source directly. Each claim creates a private request folder and prints the exact submit command.
3. Use **Log issue** for an uncertain reading, missing annex, reference, vote or amount. Add the page and item if known. **Block work and export** pauses that source until someone records a resolution. Closing a manual note preserves the note and its resolution. System and archive evidence gaps stay attached to their evidence.
4. Open **Decisions** and select **New workflow**. The register includes other outcomes such as referrals and reports. Filter by **Approved** when counting approvals. Inspect the exact quote and open its source page. Check **Find references** for candidate documents. Inspect both originals before asserting a relationship.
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

- The read-only [catalogue](../../../municipal_data/database/corpus.sqlite3) and [revision 29](../protocol_research/revision-29/research.sqlite3) supply the originals, municipal scope and prior research. The scope contains 29 municipalities, excluding Ramla. Exact byte matches within a municipality share a queue entry. Metadata and aliases remain separate. The desk discovers changes in the database. It does not crawl municipality websites.
- The live [queue database](../../../runs/municipal_decisions/desk.sqlite3), page bundles and assignment packets live under [runs/municipal_decisions](../../../runs/municipal_decisions/). Keep these together when backing up. Stop the desk and let any active CLI writers finish before copying. The delivery ZIP excludes the large queue database. It contains the example and code, and requires the original project data to operate.
- The development environment uses Python with PyMuPDF, LibreOffice for Office files, Node and global Playwright Chromium for offline HTML and text. The renderer runs one conversion at a time. Unavailable converters, password protection or unsupported formats create holds. There is no separate OCR repair step.
- [Field notes](../protocol_research/field-notes/municipal-protocols.md), [English workflow](../../../docs/semantic_extraction_workflow.md) and [outcome rules](taxonomy.json) explain the evidence requirements. The local taxonomy is pinned. Change the rule version when the interpretation contract changes.
- Run `"$python_bin" -m pytest -p no:cacheprovider -q /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline` for synthetic workflow and provider tests. Run `node /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/check-ui.cjs` and `node /Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/check-batches.cjs` against the example checkpoint. The optional `--scratch` checks require a disposable queue copy launched with `DECISION_WORK` and another port selected with `DESK_URL`. They prepare real files locally. The model replies in automated tests are simulated.

