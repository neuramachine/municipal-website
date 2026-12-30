# Hebrew municipal decision comparison

Run from the repository root with the existing Python environment and PyMuPDF.
The comparison entry point is [pipeline.run_document](pipeline.py). It takes an open
[Source](evidence.py), a [Ledger](responses.py) and the document's private output
folder. The CLI calls `pipeline.run` to open each catalogue ID in order and report
its result path. It does not start the Decision Desk, import decisions, assign
evaluation labels or use a Codex login.

## Offline

```sh
module=development.municipal_intelligence_refresh.decision_hebrew
.venv/bin/python -m "$module" inspect doc-08f1bdf212b90640f549
.venv/bin/python -m "$module" status
.venv/bin/python -m pytest -q -p no:cacheprovider \
  development/municipal_intelligence_refresh/decision_hebrew \
  development/municipal_intelligence_refresh/decision_comparison \
  development/municipal_intelligence_refresh/decision_pipeline
```

`inspect` checks the original and prints metadata and short local excerpts.
`status` reports lifetime receipt cost, outstanding reservations in nanodollars
and unresolved request IDs. Tests use local synthetic provider replies. The
historical check uses two existing originals when the catalogue is available.
These tests measure software behavior only.

## Reading and review

Decision Desk and the CLI use [one extraction flow](pipeline.py). The API and
[signed-in Codex](../decision_comparison/direct.py) adapters use the same
[Hebrew instructions and response schemas](findings.py), GPT-6.2 Sol Low
Standard and `municipal-actions-v2`. The API sends `store=false`. Signed-in
work uses a fresh ephemeral thread per request. Neither needs tools or a
previous conversation. The credentials, limits and usage ledgers stay separate.

For a managed Collection original, start the single-provider batch from
[Decision Desk](../decision_pipeline/README.md#matching-collection-desk).
The standalone CLI has no authority to open these records. The Desk first
checks the live archive grant and all matching aliases. A separate Hebrew
source reader verifies issuer, date and date role using the original images
without seeing Collection's date. A requested enlargement can add one
focused call. A disagreement stops that original before extraction and
leaves the reason visible.

Collection indexes both minutes and agendas by meeting day. A source reader
can distinguish a scheduled meeting from a meeting that took place. A
scheduled date must match Collection's meeting day exactly and can support
only a background result. If the reader has checked every page and finds
only planned business, a second reader sees the original without the first
answer. Matching issuer, scheduled day and issue-date evidence finish the
document as context with no candidates. Any doubt, missing page or disagreement
keeps the full extraction and review path. A claimed vote or an actual
meeting contradicting the source check stays on hold. Reporting years and archive-only data grant no
permission to extract decisions.

1. Reading document. The host checks the original, renders the pages in order
   and sends them alongside numbered source text and catalogue metadata.
   Reader A returns separate lists of meetings, participants, agenda items
   and decisions. Missing meeting information or an agenda reporting actions
   without any decisions in a single window triggers a focused source check.
   A unanimous outcome can be recorded without inventing a numeric tally.
   Readers identify whether a decision covers a group. They keep the timing
   and conditions of execution with the action, and distinguish a separate
   obligation from a request or a referral.
   When a finding appears to contradict its agenda entry, the reader gets
   both entries and the original evidence during the same correction turn.
   The agents distinguish a resolution, a nonbinding act and an action
   covering a separate scope. A recorded vote alongside `no_decision`
   requires an independently explained scope difference. Readers record
   printed dates, normalized days and their roles. The reviewer checks
   each distinct day and role on the image. Dates of requests or earlier
   proceedings stay separate from the date of an action.
   If the reviewer rejects an extra heading against the source, a retained
   action keeps the other verified topics from its own reading. Both original
   links and the correction remain in the review history. An unresolved topic,
   loss of the only link or a missing action dependency still blocks the item.
2. Independent review. Reader B gets the same source task without A's work.
   Each reader can request context or enlargements. A focused request carries
   only that reader's affected findings and questions. It includes the full
   original window again, even if a failed finding has no resolved addresses.
   If a required identity is still missing, the host stops this document
   before any further paid steps. The next original can proceed.
3. Resolving findings. The adjudicator checks every proposal against the
   originals, including agreements. It groups equivalent claims, checks for
   omissions and selects a supported finding or explains a rejection or
   uncertainty. Undisputed attendance and agenda pairs can use a short
   confirmation with original evidence. A material revision or omission
   needs a separate source-only reading, followed by a focused ruling.
   The new reader sees no previous draft or hints. The replacement needs
   overlapping evidence, matching material checks and an explicit reason.
   The adjudicator can submit a proposal with an explicit limitation for
   review. A blind reading with unresolved uncertainty, invalid evidence
   or gaps cannot confirm that proposal. Its concerns and questions reach
   the adjudicator, and the full response stays in the audit history.
   In the final response the revisions list must be empty. No further
   proposals can be opened. Missing or disputed support leaves the action
   and its dependents on hold.
   When a reader flags uncertainty, the adjudicator checks the precise claim.
   It can preserve a documented vote without extending it to every speaker's
   proposal, or verify conflicting entries while leaving attendance unknown.
   This guidance changes neither the evidence nor the admission checks.
   An explicit reader uncertainty requires an independent explanation in
   `scope_note` before acceptance. The reviewer must explain what the source
   establishes and which limits remain. An unresolved outcome or material
   field still blocks the affected finding. Only one unambiguous meeting
   day can be inherited. For proceedings with several dated stages the
   reader supplies individual action dates and evidence. If the protocol
   only gives a signature or issue date, the meeting day stays empty.
   Each reader's open questions go to the adjudicator for that window.
   The adjudicator checks the source as a whole and cites the evidence for
   its coverage judgment. A missing detail outside the recorded decision
   can yield `complete_with_limits`. Missing actions, material uncertainty
   or an unverified coverage judgment keep the document under review.
   The Desk calculates outcome counts from the saved records. It shows the
   questions, original AI explanation and evidence under source coverage.
   Coverage never overrides an individual hold or missing decision link.
4. Saving results. The host assigns stable IDs and resolves agenda and
   dependency links. A broken link or cycle holds its dependents. Supported
   siblings survive. The Desk keeps these candidates outside the register.

A window covers up to ten primary pages or about 24,000 indexed characters.
A page stays intact. Longer sources include the first and neighboring pages
for context and carry forward IDs and titles within the same role. The host
checks full coverage and resolves links across windows. Each role gets one
principal request and at most one focused follow-up per window. Oversized
requests or reservations stop processing explicitly.

[Evidence addresses](evidence.py) select original spans such as `t3:26-32`,
page images such as `p3.image` and enlargements such as `p3.region5`.
The host records text offsets, source hashes and delivered image hashes.
A visual interpretation needs its own source check and never becomes a text
quotation. Reviewers judge Hebrew meaning, ownership, written amounts and
conditions. The host checks signed tokens, arithmetic, counts, scales,
evidence identities and the adjudicator's material checks. An address alone
cannot verify a claim. Missing, inapplicable and unresolved facts are distinct.

## Scan search

The standard Desk and command-line runs use Collection's
`municipal_data/collection/state/scan-search.sqlite3`. Either Desk can fill a
missing scan with the local CPU worker while the other Desk is closed. The
reader checks original SHA-256, physical page, worker version, payload, search
text, geometry and original rendering. It respects hidden and corrected lines.
The shared worker checks again after waiting for the lock and saves each page
independently. Decision Desk has no paid OCR fallback. If search is unavailable,
the readers can still inspect the originals.

The default work folders are `runs/municipal_decisions` and `runs/decision-hebrew`.
Only compatible local pages in those two former indexes can fill shared misses.
An explicitly redirected workspace uses an isolated index unless both desks
are already pointed at isolated Collection state. Each run ledger keeps its
own immutable locator snapshot for replay.

Both readers can ask for a word, name, date or amount using `find:` in
`inspect`. Results are locations and enlargements from the original,
including surrounding rows. Search can suggest a similar spelling. The
reviewer also looks up reported values after the independent readings.
An address such as `p2.zoom7` must identify a delivered image. Search terms,
matches and OCR transcriptions cannot serve as quotations or decide a claim.
The pictures, page context and independent source ruling establish support.

In **Process → Results → View results**, open **Scan evidence** for search
coverage and original details. **Enlarge** on a citation opens its checked
region with the full page below. The Desk rechecks the original and the
rendered region against their saved hashes. These are AI reviews.

For financial facts, `at` identifies the printed amount and `basis` identifies
the source of its attribution, such as a heading. Both are addresses. Record
the meaning separately in `owner` and `stage`. A visually checked text line
must match its complete signed token and have an independent image citation.
When a figure repeats on the same line, the adjudicator receives the image
address in `verify_images` and checks whether the mentions describe one fact
or several. The host checks every matching multiplier and prevents double
counting. Distinct amounts with the same value need separate source locations.
For equal amounts in separate cells on the same page, each `at` can identify
a physical cell such as `p2.image#t1r3c4`. Agents count tables and data rows
from the top, excluding headings, and columns from the left, including empty
ones. Counting starts at one. The evidence remains the original full page.
The adjudicator must cite it, confirm the individual cells and explain their
attribution. A repeated cell, an unresolved location or an extra copy using
an unnumbered image cannot pass as another occurrence.
Keep figures from a discussion in the cited background when the decision
does not adopt them. Preserve the evidence for all material funding stages.
All operands and results in `calculations` index the same list of amounts
from one. Computed totals absent from the source cannot become printed facts.
A reader can request a verbatim block of component rows with an exact text
range, ordered column headings and `value=null`. The controller copies the
original text and requires independent full-page image support. The reader
must write out exceptions where text order, signs or blank cells are unclear.
Material amounts still need their own numeric checks. Numbers supplied at
an image address stay visual and never acquire a fabricated quotation.
The number and its multiplier use separate decimal fields. External approvals
and conditions belong in `limits`. Only links to other recorded decisions go
in `depends_on`, where the adjudicator verifies the actual target IDs.

`records` contains admitted decisions. `review`, `blocked` and `issues` preserve
rulings, holds and questions. A partial result can contain valid records.
`validation_not_run` and `validation_incomplete` keep unverified work private.
These are AI judgments. Historical drafts and reports remain readable with
their original decisions. Paired evaluation uses its own blinded protocol.

## Paid operation, only with separate authorization

Obtain approval for sending the source, counting tokens and both spending
ceilings. Use the authorized API project and set `OPENAI_API_KEY` in the
environment. Both USD limits must be positive amounts in whole cents.
The workspace limit includes previous documents and open reservations.

```sh
.venv/bin/python -m "$module" run "$DOCUMENT_ID" --send-evidence \
  --request-usd "$PER_REQUEST_USD" --budget-usd "$WORKSPACE_USD"
```

Explicit additional IDs can follow the first. The CLI returns nonzero for
failures or holds and continues with the remaining documents. A second writer
cannot claim the ledger. The earlier consent flag remains a CLI alias.

## Charges and interruption recovery

All roles request [GPT-6.2 Sol Low](https://developers.openai.com/api/docs/guides/deployment-checklist)
with `service_tier=default`, foreground processing and no fallback. An HTTP 403
or 429 refusal can be retried twice with backoff under the same reservation and
client request ID. Explicit permission denials, exhausted credit and ambiguous
submissions stop the request. A lost generation reply still requires reconciliation.
Each [input count](https://developers.openai.com/api/docs/guides/token-counting)
uses the actual multimodal input, instructions, schema and reasoning settings.
Counting itself sends evidence. Each create reserves the full input as cache
writes and 32,768 output tokens before transmission. An explicit 30-minute
request uses the short write rate only when every breakpoint is compatible.
Unknown or longer settings use the 12-hour rate. No hit is assumed.
An interrupted submission retains the original reservation.

The API marks the shared Hebrew rules and original pages for explicit
[30-minute prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).
Each role gets the same public reading and adjudication instructions.
The private task selects the active role. Every call supplies the full
evidence again. Only the shared prefix can be
reused. The assigned work, previous titles, enlargements, private drafts,
questions and rulings follow the last cache marker. Source checks and
adjudication select the applicable
strict [response format](https://developers.openai.com/api/docs/guides/structured-outputs#change-the-response-format-mid-conversation)
after the evidence. Signed-in Codex receives the same rules, task, pages
and effective schema. Each reader generates a new answer. A cache miss
changes billing without changing the evidence or skipping a review.

[Standard USD per million tokens](https://developers.openai.com/api/docs/pricing.md), checked 2026-12-20.

| Input tokens including cache | Ordinary | Cache read | 30m write | 12h write | Output |
| --- | ---: | ---: | ---: | ---: | ---: |
| Up to 272,000 | 2 | 0.10 | 2.50 | 5 | 10 |
| Above 272,000 | 4 | 0.20 | 5 | 10 | 15 |

[Cache reads and writes](https://developers.openai.com/api/docs/guides/prompt-caching)
replace ordinary input. Reasoning is included in output. The ledger computes
estimates from individual receipts. Check invoices separately for custom
pricing, surcharges and changes to rates.

Keep `runs/decision-hebrew/ledger.sqlite3` with its document folders.
The ledger stores provenance, version, request hashes, raw HTTP replies,
request IDs, reservations, receipts and failures. The folders hold
`initial.json`, `independent.json`, `adjudication.json` and `result.json`.
Protect these as sensitive data. A completed request is replayed locally
against its saved binding. Changed evidence or workflow stops replay.
Identical bytes in one municipality cannot be submitted under a second ID.

An uncertain count or submission is never automatically repeated. A lost
acknowledgement keeps the reservation. The existing authorized `reconcile`
lookup can bind an independently retrievable provider reply, including an
older stored response. With `store=false`, a lost response may be
irretrievable. Keep the hold and the saved stages if the charge or result
cannot be verified. Never clear the ledger to retry.
