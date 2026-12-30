# Decision desk

Open [Process](http://127.0.0.1:8786/#process) to run batches or [Documents](http://127.0.0.1:8786/) to inspect individual sources. If the desk is stopped, double-click [start.command](start.command). The service listens on this Mac only. Leave it running for scheduled checks. The default is every five minutes. **Sync now** forces a comparison. Stop the launcher with Control-C.

## Extract from one document

Open **Documents** and search by title or ID. Select a PDF or image, then **Extract decisions**. Check the original, edit the USD spending limit if needed, and choose **Preview extraction**. The Desk checks eligibility and shows the file, page count and estimated cost. Only **Start extraction** submits the confirmed request. **Choose other files** restores the previous batch setup.

Open [Results](http://127.0.0.1:8786/#results) for saved Hebrew results in this workspace. Search within a result by Hebrew text, amount or ID. Use a page link to see the evidence and **See why** to inspect a held detail when available. [Register](http://127.0.0.1:8786/#decisions) contains reviewed outcomes from the separate register workflow.

## Admit actions from one reviewed Katzrin original

The local operator can request independent reading, review of material conditions and admission to a **private** register in one invocation. From this directory, use the project interpreter with the repository, municipal intelligence and decision pipeline on `PYTHONPATH`. Supply the source edition folder containing `release.json`, the full archived PDF SHA-256 and the reference to the owner's source authorization.

```sh
python -B automatic_actions.py preview SHA256 --edition EDITION_PATH
python -B automatic_actions.py run SHA256 --edition EDITION_PATH --owner-reference "reference to the local authorization"
python -B automatic_actions.py verify SHA256
```

Preview checks the reviewed meeting date, searchable original, eligibility, earlier selections and permissions without starting research. The signed-in Sol Medium run has up to six turns across both stages. The 600,000-token stop is checked between requests, so a final request can take the total above it. Researchers decide what the body did. Reviewers resolve conflicting citations against original pages and may withhold a proposed action. A private admission does not certify coverage of the whole document.

Results live under `runs/website-updates/formal-actions/SHA256`. The Website Updates owner view under **Content updates → Simulation → Private decision register** verifies the current source before displaying them. Reopening a completed selection verifies it without repeating inference. Preserve incomplete or rejected records. Only a legacy register with unassessed citation conflicts can use `assess-pending SHA256 --owner-reference "reference to the supplemental authorization"`. This does not repeat an assessed action. This workflow does not change the owner database, website decisions or publication rights.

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

### Which date belongs to a decision?

The initial reader and the independent reviewer inspect the original images, even when the text layer is empty. On a page that establishes a date, `source_date` contains its role (`meeting` or `document`), full ISO value and exact dated line in the validated English. Other pages carry null. The reader preserves the printed date alongside its ISO form. Differences go through the existing adjudication step.

Extraction waits until the complete source has one supported meeting date or, when the meeting is undated, a supported document issue date. A catalogue year, submission deadline, earlier event or upload timestamp cannot fill the gap. Missing, invalid or conflicting evidence holds that source for review. The batch continues with other files.

For new exports, `meeting.date_context` carries the date, role, page and quote. `meeting.date` stays null when only an issue date is known. Each record's `day` is the date of that action. Meeting actions use the meeting date. Separate signatures and other actions use their own cited `action_date`. For example, a blank signature date gives `date_role="signature"` and null for both `day` and `action_date`. Show the meeting date separately as context.

After upgrading, sync before assigning more work. Previously prepared pages with no assignments can be reused. Unfinished readings under the old rules require revalidation. Completed older results remain in history and stay outside new decision exports.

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

## Isolated English register and private decision transfer

Run `decision_transfer.py` from this checkout with the project Python. It works on one original for one additional Collection authority. It uses the existing English register and the same Desk tables, claims, independent checks, adjudication and audit. The ordinary Desk and historical research stay separate.

### Private decision review from a searchable original

For a new Katzrin research selection, use the preview, selection and processing grant described
below. The on-demand workflow uses signed-in Sol Medium. Both original readings and both
decision accounts are independent. Codex adjudicates disputed interpretations against the original
pages. The desk binds the evidence, checks required context and records unresolved matters.
The factual finding is separate from the suggested category and stage. An unclassified action
can have a clear outcome.

Run these commands from this folder with the project Python. `WORK` is the absolute selected
workspace, with no prior research in it. Prepare renders the selected PDF without inference.

```sh
python record_decisions.py prepare "$WORK"
python record_decisions.py preview "$WORK" --source "$(python -c 'import json,sys; print(json.dumps(dict(fresh=sys.argv[1])))' "$WORK")"
# The operator records the authorized plan in "$WORK/permit.json" as described below.
python record_decisions.py run "$WORK"
python record_decisions.py verify "$WORK"
```

Verification reconstructs requests and responses locally. An unstarted role cannot be sent
by verification. Full-page investigations can issue up to six turns. Reuse of checked English
requires a separate plan in an unused destination and permits up to three decision turns.
Use `--source` with the original `work`, `prior` research folder and `prior_permit` paths,
or the folder of an independently checked source alignment in `review`. Source permissions,
selection ownership, review links, document bytes and predecessor receipts must still match.
An interrupted journal is never itself a checked input. An explicit recovery plan can bind
a completed edit submission, its saved draft, provider usage, issued views and both sealed
source readings. The original failure remains unchanged. The result in
`research/findings.json` is private and does not register or publish a decision.

### Lower-token option for searchable originals

For a fresh supervised Katzrin review, two independent Sol Medium researchers
read the Hebrew originals and identify actions directly. Each receives full page
images and numbered source lines from the same archive index. Each can enlarge
details and must submit a complete answer. The researchers decide what each date
and action means. A third reading resolves differences when needed. The resulting
evidence retains the Hebrew wording, page locations and uncertainties.
This private path does not change the operational register or English report.

```sh
umask 077
# WORK is the isolated selection. REVIEW is a new, non-existing absolute path.
python record_decisions.py prepare "$WORK"
python efficient_review.py preview "$REVIEW" --source "$(python -c 'import json,sys; print(json.dumps(dict(fresh=sys.argv[1])))' "$WORK")"
# Record the exact authorized plan in "$REVIEW/permit.json".
python efficient_review.py run "$REVIEW"
python efficient_review.py verify "$REVIEW"
```

Use `shared_evidence.decision` for a verified private Hebrew handoff. Inspect
`checked_hebrew`, required context and any requests for missing pages. A line
number in the packet spans the document. Its source locator is page-local.
Check the page image whenever the extracted layout is unclear. Approval of a
private finding grants no admission, publication or sharing rights.

#### Existing English reviews

For eligible checked English, skip preparation and use the same checked source
arguments as the standard workflow. The three decision roles receive the checked
passages and original pages. Earlier decisions are never supplied as hints.
Use the review directory as the `decisions` path below. Verify the existing register
when its inputs are unchanged. A cost comparison does not call for duplicate admission.

An optimized review with completed source roles can also supply the checked input,
even if a later role stopped. Use an unused destination and
`--source '{"direct":"/absolute/path/to/the/first/review"}'`. Verification replays
both source responses, the adjudication when needed, page views and the original
checked inventory. An earlier grant only authenticates its own history. The new
plan binds the resulting passages and source chain before any new decision work.

For a visually adjudicated passage, the comparison retains the two transcriptions
and the selected reader's text. Punctuation, line wrapping and the layout of
independent pieces of text can differ. Signed numbers, currency, date roles,
table ownership, marks and dependencies still have to check out. Explicit
withholds stay local. If both readers report uncertain issuance and the
adjudicator supports a reading, a verified meeting date can support private
contextual research. These findings appear under `contextual` and cannot enter
the municipal register or a resident brief.

Optimized English source reviews save `research/checked.seal.json` before the
decision roles. For older optimized reviews, run
`python direct_reading.py --work "$REVIEW"` to revalidate the source roles
and add an immutable sidecar. Use the original fresh review directory even
when a later decision-only review exists. This command cannot send a model
request. The sidecar grants no use on its own. Municipal Research still needs
a separate, revocable case permission and producer consent. Every read
rechecks the original, views, live selection, use rights and reader chain.
Only complete, unqualified passages can travel without a new review.

### Individual action registration

Use a new private directory for each source. The original signed-in processing permission is
kept with the original record. A new permission for this plan covers two independent eligibility
judgments and at most one adjudication of disputes. It authorizes local registration only.

```sh
python record_register.py preview "$OUT" --source "$(python -c 'import json,sys; print(json.dumps(dict(decisions=sys.argv[1])))' "$WORK")"
# After approval record the exact plan in "$OUT/permit.json".
python record_register.py run "$OUT"
python record_register.py verify "$OUT"
```

An earlier complete private investigation can instead be identified by `work`, `prior` and
`prior_permit` as above. Each reviewer sees the proposed facts, the original and checked English.
They assess whether a gap or limitation could change the specific assertion. The register holds
unresolved claims and retains the limits of supported claims. It leaves taxonomy and stage codes
unset. The scope is recorded actions at the verified meeting, excluding separately dated acts.

`actions.sqlite3` uses the Desk records and verdict tables. The enclosing document remains on
hold in this private register. Whole-document certification and its transfer format remain
separate. Use `record_register.live(out)` to consume the records. It replays the underlying
evidence and both independent reviews, compares the stored rows and checks current source
permissions. A changed record fails verification. The JSON snapshot alone grants no permissions.

If only the eligibility verifier changes, existing records can be checked with an
owner-authorized read-only binding from `materiality.verification_binding`. It pins the
old and new plans, original permit and existing register. The private
`verify-<current plan hash>.json` file contains that binding and the owner reference.
Verification still reconstructs every request, reviewed response and admitted row.
This permission cannot run a new assessment, change evidence or write the register.

### Supervised whole-document research (evidence review 4)

This is an explicit CLI workflow for one original Katzrin PDF of up to six physical pages. The
ordinary queue, web batch and earlier contracts are separate. For a *new* authorized source use
`--research` on both the isolated `preview` and `select` commands below. Obtain the usual
source-bound `authorize` grant. A prior selection cannot be supplied to this workflow. The
research contract includes the backend and Collection client digests. Code changes invalidate
older bindings. Never synchronize, retire or replace a historical qualification to run a diagnostic.

For research selections, an alternate same-publisher PDF link needs a signed Collection
update naming both URLs, archive ownership of both URLs by the same document, the original
register link at its recorded byte offset and the matching captured delivery. Missing
receipts, changed bytes, restrictions and competing editions still block selection.

The two source readers determine each prose date's role and normalized value from the
original. A month can be written in words. The desk checks the typed date, literal evidence,
independent agreement and required context. Collection can corroborate a date only after
both readings. A qualification remains attached to the passage. A withheld date, missing
heading or circular dependency cannot open extraction. When the adjudicator selects a
combined passage, an acyclic prerequisite retained entirely inside it is already satisfied.

For a disputed decision the adjudicator can give a `resolution` explaining the choice of
one complete account. The `basis` must cover its anchor and every operative passage, all
cited by both accounts. Additional citations to shared context keep their original roles.
An adjudicator can confirm an unpriced literal lookup from a shared operative passage when
the other account expressed it in prose. Such findings remain private. Original numbers, ownership, evidence
bindings, dependencies and limitations remain enforceable. An older choice without this
assessment cannot be reinterpreted as a resolution of conflicting decision types.

* `agent_evidence.py --check-client` checks the isolated ChatGPT sign-in, image support and
  configured efforts for both models. It sends no document and starts no thread or model turn.
  The macOS sandbox can check metadata on the temporary profile's parent directories and read
  the system CA file at `/private/etc/ssl/cert.pem`. Startup errors expose only fixed diagnostic
  categories and available exit codes.
* `agent_desk.py --work /absolute/new/selection` prints the exact register run plan for owner review.
* `agent_diagnostic.py 33663`, `agent_diagnostic.py D3` or `agent_diagnostic.py D5` checks a
  pinned historical ledger and prints a diagnostic plan. This check reads the prior workspace
  immutably and requires current permissions, matching bytes, one prior selection, the expected
  terminal history, raw packet digests and no open work or admissions. No recovery right is inferred.
* Only after separate owner approval of the printed plan, supply `--permit /absolute/private/file.json`
  to the same command. The local operator records that approval in a mode 0600 JSON file with
  `plan` equal to the entire printed object, a nonempty `owner_reference` to the explicit authorization,
  `authorize_signed_in` true and Unix times `issued` and `expires` at most 24 hours apart. This is
  an operator attestation. No approval or paid API fallback is inferred from a sign-in or an old grant.
  Permission checks repeat before and after each turn and when retrieving detail views.

Use `--astra-high` on the preview and execution commands to select signed-in
`gpt-6.3-astra` at high effort for every research and adjudication role. Pass the same
flag when resuming from `--reading-only`. This option can substantially increase token
use. The plan binds both profiles before any dispatch. The model is checked at each
turn and cannot change mid-investigation. Offline verification and checked reading
reuse recover the authorized profile from the saved plan.

By default, two fresh Sol Low turns read the whole original and translate independent regions regardless of
eligibility. A single fresh adjudicator can match equivalent groups against the original.
Both Sol decision researchers receive the same independently checked English and original
pages in separate contexts. They choose their inspection order and enlargements. Neither sees
the other's findings or any grading data. The original can disprove a claim. Only checked
passages can support claims. A separate turn can resolve decision disputes. The dispatcher selects Astra Light
for difficult conflicts and Sol Low for routine wording. The default client effort is `low`
for both. The current macOS worker
needs an available local ChatGPT login profile and sandbox. Each turn uses a disposable profile
and no project, shell, search, plugins or arbitrary file tool. The visual roles can inspect the selected
PDF repeatedly in the same turn. The bundled CLI needs its package manifest and code-mode host
to return enlarged images. The sandbox permits that executable by exact path. All jobs are
sequential. Six turns maximum, ten minutes each, eight extra views per visual turn. The 600,000
token stop is checked between turns. It cannot cap an in-flight response.
Before its single final submission each role can use `inspect_original` once with only
`draft`, a JSON string, to check its own format and evidence references. Mechanical feedback
stays in that turn. The draft and feedback are replayed at the same point in the view history.
The worker may confirm, replace the whole draft or edit up to 24 disjoint fields or existing
list entries. An empty edit list confirms the exact typed draft. A new leaf is allowed only if
the complete object passes the supplied schema. For example,
`{"path":"pages/1/units/2/view","json":"\"P1\""}` names the second
unit of the first page. Paths are one-based. The dispatcher reconstructs the answer and checks
the complete schema and proof. There is one submission per role and no automatic retry.

Ordinary prose needs only the view, original and English. Dates, tables, ink and uncertainties
retain their detailed fields. For selected alternatives both readers record the position and
number of choices in printed order. A position conflict cannot support the act. For a legible
but consequential visual ambiguity, a reader may request `recheck`. Even exact agreement then
requires a ruling and an independently inspected, distinct crop of the disputed detail.
The adjudicator sees the previous regions and can reframe at the same zoom. The tool
reports geometric overlap and remaining view and byte allowances during inspection.
The adjudicator decides whether the detail is actually visible and explains the choice.
Use one handle or a list in `support.view`. Each handle must belong to this adjudicator
and the correct original page. An identical image or the full page alone cannot resolve
a recheck. Unresolved values stay withheld. A different reading of a sign or currency gets explicit
feedback. The system never strips a sign to make the numbers match.

For prose such as `2 ו-2`, both readers must independently identify the exact
word and attached number as a punctuation join. Each keeps the literal original
and explains the reading. Money, dates, table cells and identifiers cannot use
this option. A disagreement leaves the number unresolved. Use `impact.kind`
`requires` with physical page and unit references for necessary qualifications.
The draft check identifies the units in a dependency cycle. Both readers' links remain
required by default. An adjudicator may select the independently self-contained account
and explain why a disputed link is only context. Each entry in `support.context_only`
must cite the other reader's physical page and unit, an issued view of that page and
a reason. `support.requires` uses the selected reader's coordinates. Shared prerequisites
stay required. Missing, ambiguous or circular references block the dependent passage.

The adjudicator can confirm a reading, correct it by selecting its counterpart, narrow
the finding to what both establish, or withhold it. Use `support.use=passage` for a link
ruling and explain the limitation in `uncertainty`. For an independently read line whose
financial label or connection to another page remains disputed, `support.use=literal`
preserves the wording as an observation. It cannot supply a decision or financial fact.
Both routes remain private. Prior responses have no implicit permission to drop links.

Reading disputes keep physical unit numbers and show differing excerpts with local positions.
Exact, uniquely aligned ordinary prose is restored from the original readings. Separate
blocks can occur in different orders. A group cannot span a hidden unit within either reading.
A reference to
an omitted position cannot change it. `linked_context` shows referenced agreements without
asking for another judgment on them. Decision disputes include the cited checked passages,
prerequisites and gap context. Both kinds of adjudication retain the original page images.
The private `agent_desk.checked_input(work)` check can replay the source reviews without a model
call. It returns the neutral packet and the mapping from short handles to checked passages and
page hashes. It requires the same live selection and grant, checks the original, render, reader
history, processor and `checked.seal.json`, and never supplies decision labels. This gives no
right to transfer a reading into Municipal Research, another selection or a published edition.

Each unit can cite one issued view or a list. Older responses may separate handles
with commas or semicolons. A unit needs direct evidence from its own physical page.
Cross-page views are context only. Missing, repeated or unissued handles withhold
the affected region. The checked record keeps its unit positions, issued evidence
and validation issues. Missing physical coverage, corrupt receipts, inconsistent
document identity and broken alignment still stop processing.

An exact short Hebrew designation in English prose or a single-cell heading is stored literally with its
evidence and represented by letter names in checked English. It does not supply
a numeric year. Both accounts must support the designation. Untranslated prose,
altered figures and incompatible currency remain blocked.

When a source region cannot be verified, both visual readers must independently bound its
impact. They can identify detached material, link affected provisions by page and unit, or
isolate an uncertain date that cannot change the act itself. The Desk maps both readings to
checked passages. An absent, invalid or conflicting boundary leaves the risk unbounded.
The English packet includes gap locations, categories and known links. Both researchers must
assess independence. Material conflicts block affected acts and their dependencies.

An agreed observation may carry a limitation in `checked.json`. An explicit withholding
never supplies a passage. Adjudicators align the independent source units by meaning.
A caption, mark and signature can span multiple units in one reading. The chosen translation
keeps its reviewed boundaries even when an entry contains several sentences. Both sets of
physical evidence remain attached. Numbers, currency, roles and table columns are checked
across each alignment. A qualified row keeps the literal cells. An unresolved intervening
row can preserve the table layout when both readers explicitly link it to the same header.
Its contents and potential impact remain unresolved. An agreed
empty field cannot establish an amount or settle a disputed financial classification.
A financial reason need not contain a number. An amount asserted
from a separate table still needs its own row, header, purpose and column evidence.
A `table_amount` claim cites its own related row. An extra non-operative lookup can use
`background`. If a separate claim fails, the Desk retains the failure and verifies the
remaining act from scratch. Both researchers must independently support the same operative
evidence and facts. The adjudicator must cite the shared basis, name every withheld passage in
`independent_of` and explain the limitation. Only a private finding can survive. A required
amount, condition, actor, vote or dependency cannot be dropped. An affected dependent act
remains blocked. Unrelated acts keep their own evidence and status.
The researchers distinguish the words a source actually prints from any uncertainty
about their implications. A meeting date belongs to the checked meeting identity.
Every required supporting passage must have an evidence role on the action. A
necessary non-operative reference is distinct from optional context. The subject
identifies the matter in the operative wording. When the chosen anchor only records
a vote, the subject needs its own excerpt. A successful draft check cannot guarantee
that a later comparison of the independent accounts will pass.

Decision adjudication selects one submitted account. The reason explains the common meaning,
and uncertainty records what remains outside it. For a fact expressed as text in one account
and a field in the other, `basis` cites the shared operative passages. Only literal unpriced
details already in both accounts can qualify this way. Earlier signed rulings can cite a
single shared action directly through both anchor numbers. If one account quotes a heading
and the other includes the full wording, the adjudicator may choose the fuller account
for private review. Cite the anchor and each shared provision in `basis`. Each shorter
excerpt must bind uniquely to the same independently cited fact with unchanged roles,
numbers and ownership. A one-sided dependency on a separately agreed action may be
classified as `context_only` with its anchor, reason, shared basis and explicit limitation.
The original proposals and rulings stay in the role responses. The adjudicator can check
the draft once in the same turn. Specific binding problems in the final submission remain
in `adjudication_issues` in the private findings file. The usual hold status stays unchanged.
The `private` section of `findings.json` keeps independently supported acts with unresolved
scope or limited evidence apart from `verified`. They receive no strict score or register credit.
If the meeting authority cannot be bound, matching acts can still survive privately. They
lose inherited authority and date attribution. Separately evidenced actors keep their own
identity. A date repeated from a unique cell in the preceding row can carry the row's
financial tag. Both readers must link it to the same row through the literal value and
position. For an isolated date absent from the row, both accounts must explicitly link
the note to the preceding row, with no competing date in its cells. Its validity and
impact remain separate from table continuity. A date cannot
serve as a monetary amount. A bad semantic handle blocks affected items and their
dependents. Missing coverage limits other supported acts to private review.

Private findings distinguish meeting dates, independently dated acts, visible blank dates,
unstated dates and dates that could not be verified. Separate undated acts need a limitation.
A signature requires positive signed evidence. Cite the operative passage as `at` and
each additional passage once. A standalone `signature_only` field cannot serve as the
disposition. Only a `signed_action` explicitly confirmed by both readings can carry a
redundant signature citation on the action itself. It contributes just one proof.
A body reporting an earlier act is recorded
separately from an unknown original authority. A signed acceptance can stand alone only within
its own evidence. It cannot validate an uncertain schedule. Any remaining source gap, unresolved
act or Collection date discrepancy prevents admission, transfer and private knowledge generation.

The private `research/` directory keeps the exact requests, dispatch intents, provider receipts,
views, raw responses, independently checked regions and final findings. Resume using the same
command and unchanged authorization. The dispatcher verifies prior responses without resending
them. A missing response after an intent, corrupt history or an incomplete provider receipt blocks
the run. A held document has no register credit. Independently established date differences remain
in `checked.json` alongside Collection's value and prevent admission. Resolve discrepancies separately.

Only complete normal runs use the existing admission, audit, private transfer and knowledge paths.
Diagnostics write under `runs/decision-diagnostics/` and have no register database.
The last 33663 slot at `after-5c17/<original SHA-256>/` is occupied. Preserve that run
and its predecessors. A changed processor gives no right to repeat a past investigation.

Give the frozen `grading.json`, original and sealed references to two independent graders.
`diagnostic_grading.py` separates whole acts proposed by either researcher (deduplicated
by reference), privately retained acts supported within their stated limits, and verified
items. Only verified items enter the original strict precision and recall calculation.
Document completeness and actual admission remain separate. All diagnostic work stays
ineligible for register credit, import and resident use.

Keep the two graders independent even for empty results. Each needs the frozen
packet, scoring rules, original pages and detail images. Read the packet and
display its authenticated images together when possible. Revisit details when
needed. Record one complete judgment per grader before comparison. Separate
reported input, cached input and output when reviewing usage. Token counts alone
do not establish credit consumption.

### Share a checked reading with a private research case

Sharing is off by default. A fresh Katzrin register run can stop after its two
independent source readings and any necessary adjudication. Add `--reading-only`
to the approved `agent_desk.py --work … --permit …` command. This creates
`research/checked.seal.json` without registering a decision. Resuming under the
same valid authorization replays completed turns and proceeds to independent
decision extraction. A normal completed reading also works. Diagnostics, old
processor versions, detached copies and unresolved meeting discrepancies cannot
supply this handoff.

Collection, Decision Desk and private research share the version 2 line
coordinates of a PDF. The Desk checks the raw render hashes, reconstructs
Collection's text order and seals the page and line index. The private
researcher verifies that index against the authorized original and uses it
for search even when its own PDF library orders Hebrew differently. Only
the search copy is normalized. A search match has no citation rights.
The receiving application still verifies the visible pages independently.

When both independent readings agree on a printed meeting date, the Desk can
reuse a confirmed Collection date as corroboration for the same page and field.
Both Collection readers must have located the same date. A printed date alone
does not establish the role. Only the adjudicator can see this corroboration
during source review, after both readings are sealed. An explicit challenge
still requires inspection. A withheld or conflicting date stays unresolved.
The private `collection_dates.meeting` entry records the matching receipt and
reader unit numbers. This never supplies a missing year or a signature date.

The command output and private `research/checked.json` include
`collection_dates`. For a compatible review, `attached` and `skipped`
identify one-based groups in the approved Collection receipt, with
skipped groups organized by reason. An incompatible version, different
line layout or OCR stream withholds those dates. A date group cannot
establish a meeting date. Only independently checked passages may carry
matching periods, terms or measurements. Earlier grants and unversioned
search catalogues are not automatically converted.

The private [source evidence reader](../shared_evidence.py) runs from the
repository root. Supply an absolute path to an authorized supervised workspace.
These commands replay evidence locally. They never call a model or write an approval.

```sh
reader=development/municipal_intelligence_refresh/shared_evidence.py
.venv/bin/python -B "$reader" collection "$work"
.venv/bin/python -B "$reader" gaps "$work"
.venv/bin/python -B "$reader" decision "$work" --page 1
.venv/bin/python -B "$reader" decision "$work" --passage "$passage"
.venv/bin/python -B "$reader" research "$root" "$revision" "$original_sha256" --page 1
```

Keep the output private. `collection` returns the signed review's observations,
catalogue dates, source locations and separately certified original passages.
`gaps` shows unresolved source regions and each reader's incomplete date
observations, even when the meeting check failed. Both views are for inspection
only. The blind readers see original pages and native text. On long pages,
independently cited intervals can fill part of the existing preview budget.

Repeat `--page` to open more pages together. A page request lists missing
prerequisite pages. A passage request includes its checked prerequisites.
Use `handles[].passage` for a Desk selection or `checked_english[].id` for a
research revision. Document and event roles can point to the same checked
date without creating a new event. `independent_source_review` identifies
unresolved regions for further investigation. It schedules nothing.
Use the complete review for claims about coverage or absence. Research
passages remain within their authorized case.

For a fresh, isolated Sol Medium investigation without register admission,
preview `agent_desk.plan(source, work, "private_sol_medium")`. After selection
and authorization, pass the matching permit to
`agent_desk.run(work, permit, private_sol_medium=True)`. This fixes all roles
to Sol Medium. Only the checked source can be replayed downstream under the
separate consent below. Older diagnostics cannot be converted to this mode.

The receiving case needs a separate private directory and ledger. Enroll the
identical original with whole-document `inspect`, `research`, `model` and
`checked_reading` rights. With `development/municipal_intelligence_refresh` on
`PYTHONPATH`, use absolute canonical Path objects for `root` (case) and `work`
(Desk) and the enrolled source key for `key`.

```python
from municipal_research import ledger, shared

preview = shared.preview(root, key, objective, work)
```

The preview returns the exact request and its consent path. Only with the
owner's approval, record a private mode 0600 JSON file there with that same
`request`, a nonempty `owner_reference`, Unix times `issued` and `expires`, and
`allow_reading` set to true. Removing the file revokes access. Planning checks
that consent and replays the sealed original reviews without calling a model.

```python
job = ledger.plan(root, objective, mode="target", targets=[key],
                  investigation=True, checked_sources={key: work})
```

The case still needs its own signed execution permit, with the exact job
binding from `municipal_research.permit.binding` and the pair digest of
`[job, profile, "private municipal source review"]`. The ordinary launcher
remains `coordinator.run(root, job)`. Planning grants no execution right.
This path is excluded from blind qualification and parent inheritance.

The researcher chooses which pages to open. The receiving ledger binds the
literal text, checked English, numerical readings, original locations, both
renderers' page hashes and required context. When an unopened page is necessary,
the lead sees its physical number in `required_pages`. The dependent passage
stays hidden until its prerequisites are available. A repeated quotation has an
occurrence number within its physical page. The seal identifies the reviewed
version. Only eligible passages and their needed context can support a claim.
Decision findings and private reviewer notes stay in the Desk. Research keeps
its own independent fact and answer checks. Neither pipeline gains publication
rights.

Use `shared.current_objects(root, revision)` for a current private view. It
checks permissions and source evidence again, suppresses affected conclusions
and lists withdrawn IDs. A whole-revision replay must pass all checks.
Historical rows remain available for audit. Never serve a stored revision
directly. To replace a source or a reading, bind a new plan and authorization.

Research reserves turns, image views, token estimates and time for independent
review and final writing before optional discovery. It recalculates estimates
when actual disputes and supporting citations become available. Limits on
exploration can leave a partial private proposal with reviewed answers and
visible gaps. A failed permission check or expired deadline still stops work.
The token estimate cannot cap the current provider turn or predict credits.

The offline checks in [test_shared_reading.py](test_shared_reading.py) use
temporary fictional records and scripted replies. No live approvals are needed.

### Inspect, select and authorize

From the project root, supply a trusted local resident release directory containing `release.json` and its matching `site/resident` registries. The release establishes municipality and citation identities only. Use the exact decimal authority code, catalogue ID and full lowercase SHA-256.

```sh
D=development/municipal_intelligence_refresh/decision_pipeline
desk_transfer() { .venv/bin/python -B "$D/decision_transfer.py" "$@"; }
desk_transfer preview --edition "$edition" --authority "$code" --doc "$doc" --sha "$sha"
```

Preview reads catalogue metadata, stored evidence and merge receipts without opening the PDF, writing a selection or contacting providers. It reports the reviewed role separately from access, the historical meeting date separately from the merge time, and any selection conflicts. A historical arrival means a reviewed meeting from an earlier calendar year than its archive merge. Legacy field completion is enrichment.

Live checks use read-only SQLite transactions that see committed changes in the write-ahead log. If a commit overlaps the check, the Desk discards that snapshot and reads again, up to three reads in total. This never repeats a model request. A changed source binding, replaced ledger during inspection or persistent contention stops processing. Sealed historical ledgers still require their original hashes and a clean checkpoint.

Only after deciding to select, set `work` to a **new absolute directory** under an existing private parent. Use the binding from the preview. Selection rechecks the bytes, persists one inactive row, and records its location in the per-original history under `runs/decision-selections`. Keep that history with the workspaces. The local operator is responsible for recording a genuine owner approval reference for the exact binding. The authorization command is a separate action. It permits qualification and the English register only.

```sh
desk_transfer select --edition "$edition" --authority "$code" --doc "$doc" --sha "$sha" --binding "$binding" --work "$work"
desk_transfer status --work "$work"
# Only with explicit owner approval for this original and processing revision
desk_transfer authorize --work "$work" --binding "$binding" --approval-ref "$owner_reference" --confirm-owner-approval
```

A managed source also needs its intact Collection review grant. A legacy PDF needs the bound, reviewed Collection completion and the explicit local grant. Restrictions, conflicts and unsupported documents cannot be overridden. The grant starts no job. Actual model use needs separate owner consent.

### Run and recover

For an authorized run, check `status` for `ready_for_manual_start` and confirm the directory before starting an isolated instance on a free port. Never point the regular launcher at an empty directory.

```sh
DECISION_WORK="$work" .venv/bin/python -B "$D/server.py" --port "$unused_port"
```

Use **Process → New batch → Full decision cycle**, **Codex · Codex allowance**, all dates including undated, the selected municipality and a one-file limit. Check the document and all model roles before confirming. Codex consumes signed-in allowance. This scope rejects Responses API batches, Hebrew candidates, automation and global expansion. The normal supervised claim and submission commands also require the same `DECISION_WORK`. Keep the independent reviewers blind. Worker identities and inspection are attestations. Human review requires its own evidence.

### Passage-based register

New isolated assignments use evidence review **3** in [investigation.py](investigation.py). The regular Desk and Hebrew workflow are separate. Earlier packet versions remain covered by synthetic compatibility tests. A version change never upgrades an earlier grant.

1. Inspect all physical pages. Save the original English reading and independent original-page review. Use one adjudication only on disagreements and unresolved evidence. A blocked page without an explicitly checked partition contributes only a gap. A partition uses `[[GAP]]` on its own line for each unavailable passage. All other lines must pass original-page review. The actual source and issuer gate still applies. Scheduled or archive dates never establish proceedings.
2. Follow the physical order in `order`. Each assignment owns up to 12 potential dispositions identified by page, offset and text digest. Both readers see the full reviewed context, including later pages. Only the independent semantic reviewer and adjudicator also get original evidence. Only the adjudicator sees the competing readings. Each position needs an action or a reason for exclusion. A continuation or component points to its parent action, even across assignments. Explain why every material claim is independent of gaps. Use unresolved for an uncertain dependency.
3. Select evidence by role. Shared identity, references, proposals and context stay outside operative content. Select adopted terms only when incorporated. Earlier recommendations and subsequent acceptances can have different authorities and dates. Preserve group votes, separate outcomes, time limits and the distinction between permission and implementation. Printed identifiers are lookup evidence only. The backend copies the cited text, binds references, indexes facts, checks quoted relationships and compares each physical occurrence independently.
4. On financial tables use one checked `[[HEAD]]` line and one `[[ROW]]` line per row, with pipe-delimited cells in source order. Each individually marked row needs an outcome, activity and column mapping. Price columns keep their individual stage, printed values and measurement basis. A separate instruction can cite multiple rows. A repeated identifier is not an occurrence ID. A column coordinate cannot establish that the interpretation is correct.
5. Each translation packet and extraction assignment takes two requests and at most one adjudication. After translation, `Semantic assignments` in the event log and the packet's `assignment` give the window count and upper bound on remaining semantic calls. Every window repeats the reviewed context. Existing text and image limits still apply. Oversize inputs require supervised review. Do not trim evidence or automatically replay a request. Provider output, assembled responses, review positions, disagreements and decisions stay in the isolated workspace.
6. A malformed selection, missing anchor or disputed material claim cannot enter the register. Only equivalent subject spans may be selected on a wording disagreement. At the end, reconcile merged positions, shared evidence and dependencies across all assignments. `partial_review` retains checked decisions by anchor in the private review ledger. It has no register seal, admission or export. A confirmed zero has complete coverage and no positive export. Verify any positive result through live transfer and history validation. Independent AI review can miss omissions or a wrong interpretation shared by both readers.

A processor change invalidates the binding. The history validator accepts at most one automatically retired, failed, never-admitted predecessor with complete evidence. A prior admission, missing evidence or longer chain requires reconciliation. Katzrin item 5116 already has two unsuccessful selections. A third selection would fail the direct-predecessor requirement for Website Updates. Preserve both histories. No retry, retirement or review reset is implied.

Use `status --work "$work"` for current eligibility. `sync --work "$work"` refreshes provenance or retires stale work. It never starts calls or expands the queue. Reuse unchanged admissions including a verified zero. URL or nonmaterial metadata updates preserve the decisions. Review conflicting editions and changed roles, dates or issuer before proceeding. Check interrupted jobs, saved replies and reservations in Activity before any explicit recovery. Missing or changed evidence, unresolved reviews and blockers prevent transfer.

Use `revoke --work "$work" --reason "$reason"` to retire the whole source for a withdrawal, correction or lost approval. Preserve the prior workspace. If authorized reprocessing is necessary, select into a fresh directory with `--previous "$old_work"` after the old selection is retired and outstanding work is resolved. A fresh grant is required. A changed original has a separate identity. Possible competing editions are held for review.

### Private contract for a future importer

```sh
desk_transfer export --work "$work"
desk_transfer validate --work "$work" --file "$file"
```

The only transfer format is `decision-desk.verified-source.v1`. The file is canonical sorted UTF-8 JSON with one trailing newline, named `exports/<sha256>.json` inside the workspace. Creation provenance is frozen at admission. Export verifies the live selection, admission seal, rules, accepted packets, translations, page hashes, all review verdicts and register audit. It checks inputs around atomic publication, never overwrites a file, and withholds a zero-decision source. The other Desk research export is disabled for this scope.

- `municipality` and `source` bind the authority, catalogue ID, full original digest, publisher, alias and citation mappings, Collection review, evidence manifest and physical pages. URL queries are withheld and full URL digests retained. Use the original SHA and physical page to obtain original evidence through an authorized reader. English quotations refer to reviewed translations.
- `processing_revision`, `prior_processing`, `meeting`, `coverage` and `decisions` describe the admission. Each item carries its register ID, revision, date role, outcome, content, proof, limitations and cited facts including conditions and votes where available. A register ID uses the source key and agenda position. Reconcile item identity across revisions even if the positions match. Resident IDs stay unassigned.
- `verification` includes job and verdict digests for the initial pass, independent pass and applicable adjudication. `permissions` explicitly withholds website use, search, display, answers, publication and deployment. Each requires its own authorization.
- An operator can record a separately reviewed link with `relate --work "$work" --decision "$id" --kind corrects --prior "$prior_id" --revision "$prior_digest" --page "$page" --review-sha256 "$review_digest" --confirm-reviewed`. Supported relationships are `corrects`, `withdraws`, `supersedes` and `supports`. This attests to an external review, changes the current item revision and preserves both records. Retire an affected earlier workspace separately. The command neither verifies the external review itself nor merges identities.

Validate against the originating workspace immediately before every use. Require exit code zero, `valid=true`, the exact format, the expected authority, source and revisions, and matching SHA-256 on the bytes consumed. Reject `synthetic=true` for genuine use. Revalidate at the end of a long build. Treat any error or missing dependency as unavailable. Historical files can remain for audit. Validation checks local integrity and current authorization, and makes no claim about extraction accuracy or publication rights.

### Private research handoff

`decision_knowledge.live(work, file)` accepts paths to one current isolated workspace and its verified export. It returns `decision-desk.private-knowledge.v1` in memory after live transfer and history validation. Treat the synthetic example as a schema demonstration only. This view conveys **no permission** for indexing, answers, resident search, publication or copying originals. No website code reads it.

* The municipality code identifies the local authority. The deciding body is the cited meeting authority. A register ID is stable within its source and agenda, subject to reconciliation across revisions. A decision revision plus fact position identifies an individual assertion. Do not merge similarly named people, organizations or identifiers across sources.
* `source.pages` identifies original-language evidence by physical page and original image and native-text hashes. Resolve original pixels only through an authorized original. Native text is unverified. `reviewed_english` holds translation passages separately. Resolve `facts[i].proof` inside that decision, then follow the passage's physical page to the source. In review 3 each passage also has an evidence role. For a price, follow both the row proof and header_proof with its one-based column. A shared basis_column points to the actual heading used. The authority and meeting date have separate proof. Other action dates require their own date facts.
* A printed value and its quoted evidence are distinct from the reviewed interpretation of its subject, role, procedural scope, vote or financial basis. Preserve units, exact identifiers, conditions and component bindings. Null, `no_verified_value` and `limitations` indicate missing knowledge. They do not establish zero, absence of conditions or a negative vote. A printed reference does not prove a link to another file. `reviewed_links` carry separate review attestations. The topic and fact positions in `discovery` are navigation hints only.
* Retain `dependencies(view)` per source. On each refresh compare it with a freshly validated view using `changes(previous, current)`. Invalidate dependent records before refreshing changed revisions. On refusal, withdrawal or unavailable evidence pass `None` and retire all dependencies of that source. Process `invalidate_prior` against the exact earlier ID and revision, including cross-source corrections, withdrawals and supersessions. Support links alone do not retire prior records. Never use old output to bypass a failed validation. Revalidate before use.
* Later research must independently resolve aliases, names, cross-document matches, actual implementation, original-language excerpts or regions, and open questions. A separately approved edition must bind any resident output to the permitted publisher version and pages. The transfer cannot stand in for that approval.

### Independent qualification

The [supervised operator](qualification_run.py) implements the six-source Katzrin check.
From the project root, run the following with a trusted local edition and a new absolute
destination under an existing private directory.

```sh
D=development/municipal_intelligence_refresh/decision_pipeline
.venv/bin/python -B "$D/qualification_run.py" screen --edition "$edition" --work "$work"
```

Screening checks reviewed metadata, aliases, prior use and selection history within six pages.
The fixed seed orders eligible hashes without replacement. The slots use a short proceeding
(up to two pages, preferring text), a longer proceeding, a scan, procurement minutes, an agenda
and another context document. These are selection proxies. Independent source review alone
establishes decisions and actual zeros. If the mix is unavailable the operator prints counts
and stops before reading original PDFs, selecting a document or creating a workspace.

For a complete mix, review the exact plan with the owner. Only an explicit signed-in permit
for that plan enables `reference` or `grade` in place of `screen`, with `--permit "$permit"`.
The assessment limit applies separately to each source across both steps. Two independent
reference inventories use the original alone. One separate adjudicator can resolve disputed IDs.
Freeze every reference before any application selection. Insufficient references do not justify
replacing a source. For each processing plan separately, use the existing research selection,
source authorization and exact register permit described above. Use its specified destination.
Only admitted, positive registers need a private export for the history check. Never send a
screened control or a reference to a researcher.

Grading freezes the live application outputs, then uses two new independent assignments and
one adjudication of disagreements as needed. It rechecks the frozen inputs and reports discovery,
private support and strict admitted results separately, including a second view without the
largest source. A qualifying accuracy result requires at least ten assessable decisions, a
multi-decision document and a verified zero. Precision must be 100% with a nonempty denominator
and recall at least 80%. Unsupported links, incorrect material fields and failed submissions
prevent a pass. The strict evaluators are unchanged. An accuracy pass alone cannot qualify
expansion, publication or production use.

Usage is separate for research, reference preparation and grading. A model step counts only
when the provider's increments reconcile with the final totals. Unavailable step counts and
actual credit debits stay null. Standard-rate estimates separate uncached input, cached input
and output. Durations and extra views remain traceable to individual receipts. Interrupted
turns keep the observed usage notifications. Never resubmit an ambiguous completion.

The operator-only [inventory](qualification_inventory.py) traces historical pilot entries through protocol records, replacements, publisher page maps and local PDF bytes. Its output is excluded from worker inputs. The historical cards are incomplete candidate lists. Their AI review status cannot establish exhaustive human truth.

The frozen example in `runs/decision-5c3-qualification/inputs.json` contains only authority code, opaque document IDs, full hashes and page counts. Four proceedings are potential separately authorized candidates. The agenda and public notice exercise exclusion at the source gate only. Three historical challenge sources in `inventory.json` are deferred pending eligible archive evidence. Do not send context controls, blocked sources, previous failed selections, the inventory, expected counts or labels to extraction. Recheck permissions for every source. The subsequent [5C.4 results](../../../runs/decision-5c4-qualification/results.json) retain 61 independently AI-reviewed decisions and zero admissions. Preserve them as prior failures.

Use [qualification.py](qualification.py) and the invented ledger in [test_qualification.py](test_qualification.py) as the executable format. Keep the following files outside worker directories.

1. Before inspecting predictions, freeze the cohort and source-based reference rules. Read every physical page of every original, including appendices and apparently negative documents. Save an initial inventory and reasoning before one independent blind review in a clean context with only the original, neutral ID and rules. Use stable occurrence IDs based on original page, motion and order, independent of model wording and register positions. Count one operative disposition per distinct act, including adverse outcomes and deferrals. Preserve grouped votes, boundaries and substantive conditions. An invitation or pure discussion cannot establish a decision.
2. Key each reference pair by full source SHA. Record `initial`, `independent` and a null or single `adjudication`. Each account has a distinct actor, method (AI or human), visibility, binding, all physical pages in order, reason, uncertainty and labels. Bind both source accounts to `fingerprint([inputs, sha])` with visibility `original_only`. Every label has result, exact locating pages, reason and uncertainty. Include a document result of decisions, zero or abstain. Abstain means independently established grounds for withholding the whole document. Insufficient evidence to judge correctness is `unable_to_judge` and blocks evaluation. For each decision supply subject, procedure including stage, authority, date and role, vote, finance, conditions and evidence. Use explicit unknowns where appropriate and null only for inapplicable optional fields.
3. Preserve both accounts. For disagreements alone use a separate source adjudicator with visibility `disputes_and_source`, the same binding, `accounts=fingerprint([initial.labels, independent.labels])` and only the disputed IDs. Each choice identifies the supported initial or independent position and a source reason. Keep the final label, uncertainty, reason, confirmation or correction and provenance with the review ledger. No majority voting, silent relabeling or repeat review. Record unavailable or unfinished review as `validation_not_run` or `validation_incomplete`. Reject dependent scores. The tool checks recorded identities and bindings. Actual reviewer isolation and chronology require supervision.
4. Freeze each real run before scoring. The runs file maps each source SHA to its absolute Desk workspace, or null solely for a verified context exclusion. Use `references(inputs, pairs)` and `capture(inputs, runs, edition)` to obtain the reviewed inventories and live results. Independently grade every prediction against original evidence in a second pair of saved assessments. Neither grader sees the other's judgments. Bind to `fingerprint([inputs, sha, reference, prediction])` for that document with visibility `original_reference_prediction`. Each prediction label gives the matching original occurrence IDs in `matches`, a boundary judgment of whole, fragment, merge or spurious, and the number of unsupported relationships. Grade each whole prediction separately with booleans for procedure, authority, date, vote, finance, conditions and evidence. Include incorrect or invented details as failures. Use null only when the field is inapplicable to both accounts. Never infer a match from text overlap alone.
5. Run `qualification.py inputs.json references.json runs.json EDITION assessments.json` with the project Python. The scorer checks a complete cohort with validated multi-decision and zero-decision documents. One whole match per reference earns detection credit. Duplicates, merged rows, fragments and unsupported extra decisions remain in the prediction denominator. Held or failed documents retain every reference in recall. Field denominators include applicable whole predictions including duplicates. The scorer reports failure, verified zero, screened context, expected abstention and unnecessary hold separately. Undefined rates remain null. A small cohort answers questions about those sources only.

