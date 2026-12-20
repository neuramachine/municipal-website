# Isolated municipal classification candidate

This private worker prepares source-bound proposals for review. See [Collection Desk setup](../README.md#optional-field-review) for the opt-in workflow and the separate read-only connection. Keep `work/` private. Treat [pilot](work/pilot.sqlite3), [holdout](work/holdout.sqlite3) and their assessments as frozen evidence. The old holdout is paused. Its stored $2 ceiling grants no new spending authority.

## Source agent

**Supervised, disabled by default.** The [Desk selector](../README.md#supervised-source-agent-45) offers **Source Agent 4.5 · Supervised** with `COLLECTION_SUPERVISED_AGENT=1`. This choice sets both `fieldReview` and `agentReview`. Fresh runs use `source-agent-4.5`. The first source view may propose a date exclusion. Two blind checks must support the same identity, issuer, document type and out-of-range governing date with a full printed year. A disputed or incomplete shortcut returns to full review. An inspection loop receives feedback and one chance to inspect different evidence within the existing turn limit. A proposal still needs operator approval, either manual or through a confirmed run policy. The storage event records the method and binds the proposal to its revision and run. Prior sealed workers retain their own instructions and schema. An older run can explicitly select the new contract for unstarted originals only.

The [archive check](approval.py) replays authenticated material at proposal, approval and recovery. All municipal document types may qualify. The original pilot restriction remains only when replaying the old v3 approval contract. Local reassessment is available for eligible v3 holds and v4 holds where two complete readings support retention and explicitly leave both authorship and affiliation unknown. It binds the original result, revision and receipts to a new pending proposal without modifying the worker. A conflicted retention judgment cannot be rewritten locally. See [activation and rollback](../README.md#local-activation-and-rollback).

| Responsibility | Verified fields with investigation-6 | Source agent |
| --- | --- | --- |
| Reading | Two readings per section, then grouped investigation | Two separate document readings. Each chooses the next evidence and carries its own draft. |
| Adjudication | Typed question queues, citation feedback, new site confirmation and alternate sites | One adjudicator checks all nominated registered subjects and resolves disputed metadata. It can inspect more material and identify equivalent wording. |
| Evidence | Literal matching, owner and neighboring-line inference, proof groups and range recovery | Readers select immutable locations and decide meaning, ownership, context, restrictions and substantive support. Python verifies delivery and materializes the cited ranges. |
| Search | Additional passage, correction and range rounds can affect classification | Each reader separately certifies exactness and standalone meaning. Only the same unchanged range confirmed by both enters search. Missing text proof withholds that text. |
| Failure | A failed passage dependency can block eligibility and skip later proof groups | Each unresolved key keeps its own evidence and status. Missing mandatory evidence, essential subjects, use limits and integrity failures still block storage. Other disputes can proceed. |

[The reader](agent.py) uses GPT-6.2 Sol Low with the same instructions, structured output schema, evidence and verification policy on both providers. Standard Responses uses `store=false`. [Signed-in Codex](agent_codex.py) uses a fresh ephemeral App Server thread per turn with tools disabled. The host executes only [document lookups](agent_source.py). It sends the latest same-role draft and requested material on each turn. A new role starts without the previous conversation. Only adjudication gets disputed metadata alternatives. The worker reconstructs each input from the source and completed receipts, including the rendered images, before approval.

For each registered subject nominated by either reader, the judge receives the ID, its registry definition and pooled source locations. The judge identifies the specific business under consideration and distinguishes it from routine institutional procedure. It checks whether another plausible interpretation lies outside the proposed definition. Unregistered proposals stay private and cannot stand in for an adjudicated subject. An unspecified actor, purpose or relationship cannot supply a required qualification. Reader votes, explanations and materiality flags stay private. The judge checks the substantive connection on the original and cites its own evidence. An entity's identity or reputation cannot establish its activities. Procedural mentions, proposals and conditions require attention to the source's actual scope. Retention requires both a supporting reader and a supporting judge. Optional rejections and unresolved checks remain in the private judgments while supported work continues. A material omission still requires an original-backed finding that omission is safe.

[Publisher authentication](../attribution.py) checks the download chain and original bytes. The worker binds the municipality and municipal host to that record, the URL, original hash and saved extraction. Readers determine printed authorship, relationship to the municipality, document identity and conflicts. When both readers support retention and leave both issuer and affiliation explicitly absent or ambiguous, authenticated municipal hosting can establish only `hosted_only` context. This never assigns an author or opens decision processing.

The first page opens automatically. Each reader must receive all units, including full original views of the first and last PDF pages, scans and layout risks. `p3.image` is physical page 3, `p3.region5` its enlarged center and `t3:8-19` an inclusive range in extraction unit 3. The worker expands `p3`, `t3` and `t3:8` to the page, whole unit and single line respectively. It links a PDF text selection to the matching full image only if that reader already received it. Search hits only locate text. Each display ID maps to exact offsets with an exclusive end. A line longer than one tool result spans several IDs without adding a line break. The trace establishes delivery and cannot prove attention. Scans can qualify on the original alone. Office and HTML text stays out of retrieval.

[Finalization](agent_review.py) requires independent readings of the entire source, identity, relevance, retention, role, title, use and a supported description. Unverified fields stay private. An unknown issuer, unresolved date or lack of supported registered subjects can limit the result to context. A complete, otherwise verified classification can have an empty subject list if the adjudicator cites the original and explicitly finds every nominated tag safe to omit. Missing checks and generic uncertainty cannot grant this exception. No omitted tag enters the index. If a reader repeatedly fails to cite a required fact, the reader gets one final opportunity within its turn limit to inspect the source, correct the reference or explicitly abstain. Python never writes the judgment. A reader can explicitly select `retain_context` for a useful incomplete source, explaining which limitation prevents reliance on the complete record. A named calendar date with connecting words must be one directly observed source expression. Its meaning still requires independent review. A disputed identity, substantive restriction or material omission prevents approval. Publication and deadlines stay separate from issuance and meetings. A numeric short year needs a separate full calendar date on the original and independent agreement on the century and function. A printed weekday conflict blocks the governing date. Reporting periods cannot authorize extraction.

The private worker retains the original binding, field judgments, issues and transcription checks even when a document is held. A missing mandatory response stays unresolved. A targeted judge can complete other disputes and cannot replace an entire blind reading. Search eligibility is checked separately. Only explicit operator approval can import an eligible proposal and release its verified ranges. The archive stores a separate readback confirming storage and eligibility for Decision Desk source review. Decision extraction still requires the independent English check and a verified governing date.

Each role has a base limit of 16 responses, 24 lookup commands per turn, six images and 24,000 text characters per tool result. Large sources get one extra turn per coverage batch beyond twelve. A correction includes the actual rejection, affected keys, outstanding coverage and relevant available original views. The agent can search, inspect regions and reopen pages before submitting. Accepted work stays fixed while new warnings and withdrawals remain effective. A passage cited before delivery requires fresh confirmation. Repeated inspections or repeated unresolved corrections without progress stop that role. The worker never requests new votes merely to obtain agreement.

API requests use exact input counts and incremental worst-case reservations. An unresolved submission keeps its reservation. Codex records the thread and turn IDs, request and reply hashes and reported token counts separately. The output limit is checked on receipt for Codex. It cannot enforce a pre-submission credit ceiling. A missing acknowledgment or token count pauses work without resubmission. No provider can reuse the other's receipts.

From `municipal_data/collection`, run the following offline checks with the existing local environments.

```sh
P=../expansion_2020/.runtime/bin/python
"$P" -B -m unittest batch_candidate.test_agent batch_candidate.test_agent_codex -b
NODE_PATH="$(npm root -g)" "$P" -B -m batch_candidate.agent_check
```

The [subject verification check](agent_subject_check.py) authenticates the four version 2 histories, then holds the reader answers fixed in memory and supplies controlled adjudicator responses. Independent assessments are used only for evaluation after resolution. The [offline result](work/agent-subjects/offline.json) separates these simulations and local cost estimates from genuine historical outputs and the [earlier diagnostic](work/agent-completion/offline.json). The integration uses scripted responses and simulated approvals with real database writes in disposable Desks. No new model quality is measured.

## Ordinary collection runs

The [Desk controller](../runs.py) selects each actual item and owns scheduling, cancellation and API authorization. [Collection review](collection_run.py) pins the item, revision and digest in `field_work`. A private receipt ledger per item keeps the worker’s immutable preparation and request history across restarts. New runs reserve the next counted request against the batch balance before recording its submission intent. The maximum includes the actual output limit and possible cache writes. Unknown charges retain the reservation. The worker reconciles saved replies without automatic retries. Existing whole-document allocations remain bound to their original plans.

New PDF reviews read all sections twice. The first and last pages, layout risks and suspicious text get original views. Disputed passages bring their page into adjudication. Each surviving native citation must have a unique anchor and unchanged, verified original context. Only the affected groups can trigger passage review and further recovery. Image-based claims can qualify without OCR proof. Unverified extraction remains private. The earlier full proof path remains available separately. Approval, archive confirmation and Decision Desk source review remain separate.

### Document eligibility

New Verified fields reviews seal `investigation-6` with the [classification-3 reading contract](precision.py). The [resolver](investigation.py) requires the authenticated original, matching municipal publisher, issuer and relationship, title, role, subtype, document function, retention and a verified governing date. Proceedings and agendas require a meeting date, financial and statistical reporting uses the required reporting period, and other roles need a printed issue date. The function follows from the verified role. An unclassified role (`other`) needs a directly quoted purpose. Individual resolutions and detailed summaries stay outside the classification.

The investigator receives [validation feedback](feedback.py) on provisional structural failures. Each affected question allows up to two corrective turns, including any lookup requested during correction. A new exact site spanning adjacent passages needs a separate confirmation and proof of each piece. A unique overlap with two identical reader citations on a single original line can bind locally. The full context still needs proof. When proof fails, a different site cited by both readers can receive a focused check if its evidence is already available. Completed proof groups stay fixed.

Reader flags require an explicit check of the subject or the effect of omitting it. A finding of immateriality needs its own original support. It can only withhold a subject. Mandatory fields, use restrictions and the minimum of one registered subject remain independent. Structural errors, search leads, rejected attempts and final judgments stay in the sealed request history. A semantic verdict or an uncertain submission cannot trigger another attempt on the same evidence.

Subject reviewers must identify the substantive activity, condition or issue and quote the words that establish it within the same citation. A committee name, title, tabling or administrative handling alone cannot establish the underlying subject. Selection and independent confirmation both require direct support. A procedural or incidental finding can trigger a separate omission check when a reader flagged the subject as essential. The software checks the evidence link. A reviewer still has to judge the meaning correctly.

A reviewer can establish that a repeated observation has no effect on an independently supported field even when the reviewer's secondary quotation fails. The warning itself must locate uniquely on the reviewed page and repeat on the primary page. The comparison requires an explicit matching value. A numeric dateline must agree with the full date already printed in both primary citations. The failed quotation stays rejected in the audit, supplies no evidence and releases no text. Conflicts, uncertain ownership and usage restrictions cannot take this path. The original field and its corroboration still require their own checks. The [offline comparison](work/approval-dependencies-832/replay.json) preserves the prior result and the new diagnostic outcome. A changed packet seal precludes reusing old receipts for approval.

Each retained subject needs an original judgment of the literal, ownership and meaning under one of the 25 IDs in `contract.VOCAB`. At least one registered subject and all essential registered subjects must pass. The worker selects a common cited unit for repeated mentions and keeps all readings. Proposals remain excluded even if a reader flags one as essential. Missing annex contents, optional details and uncertain subjects cannot supply facts. A material conflict still needs resolution. A use restriction blocks storage unless an original check of the exact notice establishes that it only describes the document and imposes no limit on use.

The worker prioritizes missing essential evidence, then other mandatory checks, then optional subjects. A terminal eligibility failure stops outstanding work for that document. Receipts remain available and other documents continue. Missing originals, changed evidence, conflicting municipal identity, invalid receipts and uncertain accounting retain their existing safeguards.

[Passage proof](passage_proof.py) locates each quotation inside its unique original owner. Offsets use the original page text with an exclusive end. Required context includes the printed line, preceding line in the same block, required year context, table headers and corroborating citations. After a prose correction, `intact_ranges` records unique complete lines that remain verbatim from a fixed edge of the part in every valid reading. This allows line counts to change elsewhere. A moved or ambiguous occurrence cannot replace the original. Tables require unchanged cited rows and headers.

Proof considers both sides of the quotation, including a continuation in the next native reference within the same block. The reviewer checks for any additional qualifications outside the assigned context. Missing context, an unverified table relationship or unclear ownership prevents acceptance.

Only `proof.accepted` supplies search text. A substantive change requires a match to the sealed PDF glyph reconstruction or Word XML with a corresponding print view. Agreement between readers alone leaves the transcription rejected. The original, attempted correction and affected ranges remain available for audit. A `format_only` finding still withholds the passage. A faithful passage that depends on a separate condition stays private in `context_only`. Table rows can be searched with their verified header.

When an essential site remains unresolved, the ordinary queue finishes independent checks and can issue one `range.<part>` proof for the missing intervals in that part. It uses the original, neighboring text and enlarged PDF views. An exact returned literal, the same original digest, occurrence and owner, and complete context are mandatory. A conflicting correction inside the required interval cannot be voted away. The result is private and scoped to that site. The original transcription finding remains visible. The existing receipt, restart and spending controls apply. An irreversible failure marks unperformed checks as skipped.

Run `../expansion_2020/.runtime/bin/python -B -m batch_candidate.passage_check` from `municipal_data/collection` for the [read-only replay](work/passage-recovery/replay.json). It authenticates the investigation-5 result before projecting only the historical sites and unresolved work. It creates no answers, receipts or permission to store the document. New approvals on the document investigation path require the current substance and context checks. Already approved operations retain their original recovery contract.

After explicit approval, `collection_evidence` records the original digest, private extraction state, verified classification, date basis, search coverage, corrected and unverified counts and the need for source review. Only released passages populate retrieval text. Decision Desk uses the archive metadata for discovery and retains separate reviewed coverage targets. It checks the original file and independently verifies the English reading and governing date before extraction. Collection approval cannot authorize a decision.

From `municipal_data/collection`, run `../expansion_2020/.runtime/bin/python -B -m batch_candidate.feedback_check` for the [authenticated three-run diagnostic](work/feedback/replay.json). The same interpreter runs `-m batch_candidate.range_check` for the [investigation-4 range diagnostic](work/feedback/range.json) and `-m batch_candidate.document_check` for the [four historical controls](work/feedback/controls.json). Changed requests have no new judgments or authority to reuse receipts. [Disposable handoff results](work/feedback/handoff.json) use synthetic readings, simulated approvals and an isolated copy of each desk.

The ordinary worker binds rendered requests to their submission intents. [Continuation inspection](continuation.py) checks pinned, isolated copies of a finished run without changing a revision or accepting an old spending grant. Its output describes historical compatibility only. Missing evidence for a prior rendering, a changed question or a warning without a demonstrable source cannot authorize reuse.

Older sealed packets keep their own resolver and receipt identities. An older selective review with an accepted `format_only` finding or any review with an uncorroborated substantive change needs fresh proof before a new import. Existing stored receipts remain available for verification. Newly prepared verified readings reserve at least 8,192 output tokens per reader, plus the existing allowance above six units. The Desk counts and reserves only the next request. Truncation leaves the response unusable.

The worker groups up to eight related questions with at most six original views. It supplies the assigned evidence, surrounding text, registry, relevant readings and failed references. A reviewer can request a physical page, a fixed close-up or a literal search with surrounding text and table headers. Requests for the same extra view within a group share a call. A missing essential field can trigger a blind lookup. A newly located value needs separate confirmation of the same citation. An absent answer or completed substantive judgment cannot trigger a retry.

`gates.investigation` records availability, pending or completed investigation, individual field support, withheld items, insufficient essential evidence and eligibility for operator review. The request ledger preserves the inputs and answers across pauses. The final result links each question to its evidence and history. Unresolved essential claims, a required downstream restriction or an unverified governing date prevent approval. An invalid auxiliary citation remains excluded. Completed independent work stays visible on a held document. A hold does not stop other documents.

Each reader names essential subjects, gives a warning scope and identifies pages outside its assignment. Shared PDF views travel once per request. A shared image needs a unique local fragment across all its units. The locator accepts differences in the length and kind of existing whitespace. It records the submitted text, original character range and whether layout normalization was necessary. Letters, digits, punctuation, word boundaries and page ownership remain significant. Image-only evidence supplies no native text for search.

Only the earlier `investigation-1` contract allowed a registration judgment on a proposed ID. A rejected reference cannot become its own replacement. A new citation has its own source, unit, quotation and question binding.

Two readings can establish that a legible image-only table repeats a covered subject, or that a referenced attachment is outside classification. If both report a reading-order defect at different passages in the same unit, the judge checks the original and each warning. Where damaged text overlaps native support, an explicit confirmation on the original can preserve an independently covered topic. The damaged passages remain private. A recommendation alone never establishes final adoption.

Both readers must cover every unit. A boundary warning clears only against completed readings of all named pages elsewhere. Missing annexes, contradictions and damaged extractions remain explicit. An independently scoped individual detail can be preserved as an observation. An unresolved essential impact or required downstream restriction blocks storage. A corroborated governing date cannot supply the date of an unsigned or undated endorsement.

At least one supported registered subject must survive. The resolver records uncertain optional subjects as withheld, keeps proposals separate and marks partial coverage. Withholding makes no assertion of absence. Only verified topics enter search filters. The archive and Decision Desk keep the coverage status and withheld IDs separately from the accepted subjects. [Offline evaluation](evaluation.py) scores ID matches, citation fidelity, subject support and completion separately. Recall is diagnostic and has no release threshold.

Decision Desk independently reads and checks the original and the governing date before extraction. Its operator can see preserved observations after source review. These notes have no enforcement effect. Any uncertainty requiring a downstream restriction blocks storage. The [offline acceptance fixture](classification_check.py) exercises both desks on disposable databases with simulated readings, judgments, passage checks and operator approval.

From `municipal_data/collection`, use the existing collection Python environment with `-B -m batch_candidate.investigation_check` for the [offline historical diagnostic](investigation_check.py). It authenticates the two held workers, compares the original requests, queues the first investigation for each in memory and renders the planned groups locally. It never submits work or migrates a receipt. The [result](work/investigation/result.json) maps the historical issues after planning and separates that evidence from the controlled end-to-end check. Run the latter with `NODE_PATH="$(npm root -g)" ../expansion_2020/.runtime/bin/python -B -m batch_candidate.classification_check` using the existing local Playwright install.

The [offline browser check](run_check.py) exercises this route with disposable databases. Only the test transport uses historical evidence. It matches the rendered requests, authenticates the saved responses and lets the worker recompute the outcome. Simulated token counts and failures test controls. They establish neither current provider pricing nor fresh inference quality. The [offline cost check](selective_check.py) sizes the actual requests locally and stops each replay at the first changed or missing request. See [browser results](work/verified-fields-browser.json) and [cost and coverage](work/verified-fields-cost.json).

## Approval and handoff

[Approval](approval.py) uses the Collection Desk queue, signature, revision, rejection and reopening flow. The operator selects an existing proposal and explicitly confirms storage. The adapter rechecks the original, capture, publisher, links, extraction and resolved fields. Legacy topic updates use the signed snapshot and the existing publisher. Other legacy formats retain the existing merge path.

### Worker and restart contract

The linked Desk opens the configured SQLite file read-only. Its controller calls `approval.open_desk(worker)` at startup to recover approved work, then checks completed worker results on the existing run loop. A pause defers recovery. Each outcome carries the document ID or a problem for that item. An unavailable lock leaves the operation retryable. Paths come from launch configuration. Historical replay receipts are restricted to disposable copies.

For an ordinary completed verification use `approval.stage(desk, item_id, worker)`. [Worker readback](worker_result.py) uses the worker's packet, saved request bodies reconstructed from the contract, actual provider responses, job bindings and the terminal result. It recomputes the field resolution. Unverified text blocks approval when essential evidence depends on it. Provisional readings, unfinished work, missing authentication or a changed result cannot enter the queue. No evaluation file is an input to this path.

Use the existing queue detail for a signed selection and `approval.decide(desk, selection, worker)` for explicit approval. With the ledger in DELETE mode and the archive in WAL mode, commits proceed in order.

1. Record `storage_approved` and move the ledger item to `approved_storage` in one transaction. This removes it from the pending queue. A crash before this commit still needs confirmation.
2. While holding the ledger writer lock, verify the approved snapshot. Reuse a hash-matching file or copy the captured original. Commit the archive rows, separate passage index entries and provenance together. If already present, require the exact approved metadata, source, search rows and receipts. A legacy topic update must match the original snapshot or the precise approved replacement.
3. Record `done` and one signed `operator_merge` together. Identical retries return the verified outcome. Conflicts, missing or damaged committed originals and changed evidence require reconciliation before another startup or identical retry. Storage never schedules classification.

The [process interruption check](recovery_check.py) and [results](work/storage-recovery.json) use disposable copies, simulated operator actions and existing GPT-6.2 Sol Low receipts. The fixture supplies nine real responses from earlier worker revisions to the current worker's queued questions. The original request IDs and seals must match the current questions byte for byte under their saved bindings. Both earlier proof parsing errors are retained. No current-contract live inference was run.

### Desk integration

The [integrated check](desk_check.py) exercises the existing controller and [browser controls](desk_check.cjs) on disposable copies. [Final results](work/desk-verified.json) include the complete inventory reference, both viewports, retries, restart, source assignments and scope readback. The [initial results](work/desk-integration.json) preserve the warning from the incomplete checkpoint fixture. Approvals were simulated. Worker responses came from existing AI reviews.

* The [run controller](../runs.py) retains comparison and reclassification guards. Review distinguishes pending approval from approved work awaiting storage. Classified filters and completed-run accounting recognize `collection-fields-1`. A separate import count avoids attributing an extra model request to the original run.

* A preserved download can still have a classification hold. A new import requires a retained, independently verified classification, authenticated provenance, supported issuer, registered topic and appropriate date basis. A proposed topic and an undated separate signature remain explicit observations. A disputed required field blocks the import.
* Missing or partial OCR can coexist with original evidence for every classified field. Only released passages enter search. Each has a separate search row. The existing single-text page reader displays one intact passage per page. The versioned receipt retains all passages with source offsets, corrections, omissions, judgments and original resolver holds. It makes no selection of a winning reader and asserts no coverage target.
* Decision Desk can extend its historical municipality list with `sync --collection-authorities`. It preserves existing city IDs and prior research matches by city and hash. Source review, English verification and governing date checks remain independent.

The [earlier rollback-journal check](approval_check.py) and [Decision Desk consumer](approval_consumer.py) produced the [previous results](work/approval.json). Only the test copy adds Karmiel and Katzrin to the 29-city registry. The new import and one legacy topic update used actual saved AI evidence and simulated approvals. The zero-text control uses the same new original. No source translations or decisions were submitted. The legacy update retains its signed topic list including three `new.` entries. The field receipt keeps proposals outside `source_topics`. The historical resolver and checks below retain their original rules.

## Current workflow

Use the default `prepare` for provisional intake. The sealed `classification_mode` is `primary`. A fresh plan uses GPT-6.2 Sol Low at every stage. The worker reads each assigned section once, with the same limits of 24 units, six images and 15,000 passage characters. The opening assignment collects attribution, issuer, publishing authority, category, subtype, purpose, title, dates and topics. Later sections supply subjects and conflicting or additional evidence. Each claim needs an assigned source. The worker checks coverage, role, calendar validity, citations and duplicate subjects locally.

A single read is a proposal with `validation_not_run`. It cannot enter dataset scoring, verified context search, archive approval or decision extraction. For an assignment requiring independent verification, choose `prepare --verify-classification` **before any submission**. That mode adds one blind source read per section. Only unresolved alternatives and specific warnings go to adjudication. The reviewer gets cited spans, surrounding evidence and relevant original views. No warning or uncertain field starts another full classification. Neither mode can approve publication. A submitted workspace cannot be prepared again to change modes.

New packets seal `source_review=True`. Provisional intake now orders and reserves only the initial classification. Searchable text proof is deferred and no passage is credited. Use the reviewed mode up front when text or independent classification is required. Existing sealed plans retain their original scheduling and interpretation. A later upgrade of a submitted plan is outside this workflow.

### Failure boundaries

* The original response, job identity, source hash and model binding stay in the private ledger. A refusal, failed envelope check or wrong request still rejects the response. Within a valid envelope, rejected units retain their paths and reasons. Missing, duplicate and unexpected IDs cannot supply evidence. A bad warning stays visible and blocks unsafe approval while unrelated fields remain available.
* Literal line arrays may contain blank separators. An empty correction cannot supply text. Repeated spaces and safe spacing before a comma can agree in prose. Column boundaries, token order, punctuation position, signs, amounts, percentages, identifiers and directional marks remain significant. A fragmented word needs another check.
* The first proof reads the sealed extraction against the original. Only incomplete or uncorroborated items go to a blind second reading. The final request can confirm the first usable correction or adjudicate different complete readings against the page. Alternatives are unranked. A new third version, conflicting layout or missing verdict stays withheld. The worker never asks for a fourth reading.
* A rectangular row needs its original verified header and the same cell boundaries, including blanks. Flattened tables need a complete, aligned transcription. Only verified passages enter the private page viewer. Each is searched separately. Classification and archive holds cannot remove access to an accessible original.
* Withhold a word fragment accepted as formatting, detached signature rules, and extra header or footer lines without a local anchor. A spelling rejected in an adjudicated line can challenge an occurrence elsewhere. A rejected passage cannot challenge another reading. These checks abstain without repairing or overwriting the raw text. They cannot detect every name mistake, particularly if all readers agree and no competing spelling exists.
* The gates distinguish original access, attribution, extraction, searchable text, classification, optional metadata, context search, governing date, archive review and downstream eligibility. The original resolver keeps proposed topics on hold. The isolated adapter evaluates archive eligibility separately. A separately undated signature stays undated. A correction affecting dated evidence requires rechecking. An OCR repair may restore a unique complete dated line when both independent original image readings establish the same role, value and quote, the original numeric sequence is preserved and the proof confirms the line in its own range.

### Historical database and source review checks

The legacy Collection Desk receipt needs a retained winning reading, its independent review and any required adjudication, proof of one continuous original excerpt per selected section, and the operator checkpoint for a staged merge. Unselected pages remain empty. A field receipt records separately supported evidence. It does not establish one of the seven verified Collection Desk coverage targets. Never synthesize a winner, proof or approval.

Decision Desk synchronizes archived originals within its historical municipality list. It groups by city and hash, retains aliases and uses recorded role, topics and verified coverage for selection. It checks the original hash, renders ordered physical pages and makes its own source and English review request. Only original proceedings with independently reviewed English and a full supported meeting or document date may enter extraction. Only a meeting date may fill the meeting field. Signature dates stay separate. `requires_archive`, `check_sync` and `needs_source_review` describe prerequisites. None authorizes extraction.

The [offline source review](work/source-review.json) includes all case IDs, omissions, baseline references and the initial regression record. The [replay](source_review_check.py) uses saved receipts. The [collection check](handoff_check.py) reindexes actual historical archived controls in a temporary corpus and checks readback, interruption and deduplication. Only a rolled-back compatibility check uses current candidate excerpts. The [downstream check](decision_check.py) uses the Decision Desk interpreter, real sync, renderer and source-review claims, then releases them without submitting translations. There was no completed operator merge to replay in the live ledger. The positive controls establish historical archive compatibility only. A production import of candidate results remains blocked.

### Earlier offline comparison

[Saved comparison](work/simplified/comparison.json) and [replay code](simplified_review.py) use the frozen ledgers read-only. The comparison checks original request bodies, ordered alternatives, source intervals and receipts. It folds compatible answers in memory. An unavailable response remains pending. Independent AI assessments are consulted only after resolution. The six original metadata checks include supported absences and exclude issuer, title, subtype, purpose and topic quality. A raw value matching the reference can still lack an acceptable citation. Gross deferral of verification costs excludes fresh proof work. No provider invoice or human labels were available.

On the four saved PDFs, page search returned 22 of 72 passages covering 3,531 of 8,906 source positions (39.6%). All 22 matched prior independent evidence. The remaining 50 comprise 26 lacking a complete independent reading, 13 with layout uncertainty and 11 conflicting readings. No new model response was inferred. One earlier adjudication was incompatible because the revised reviewer would also see another original page. With compatible reviews, one classification qualified and two passages reached context search. No document qualified for archive approval or decision extraction.

The following commands run from the collection directory. The last command checks the comparison in memory without replacing the saved file.

```sh
cd /Users/igor/Desktop/projects/DocSegmantation/municipal_data/collection
P=../expansion_2020/.runtime/bin/python
"$P" -B -m unittest discover -s batch_candidate -t . -b
"$P" -B -c 'from batch_candidate import simplified_review as s; print(s.compare()["totals"])'
```

## Earlier contracts and offline verification

The following notes document the earlier profiles, paired verification path and frozen experiments. Packets without the new mode retain their original scheduling, proof and adjudication rules.

From the collection directory on this Mac, run the following commands. They need no credentials. The private replay checks the saved evidence seals, local originals, current provenance, request identities, raw outputs and the historical schemas. It reads the existing databases without preparing, submitting or modifying the sample.

```sh
cd /Users/igor/Desktop/projects/DocSegmantation/municipal_data/collection
P=../expansion_2020/.runtime/bin/python
"$P" -B -m unittest discover -s batch_candidate -t . -b
"$P" -B -m batch_candidate history
"$P" -B -m batch_candidate replay
"$P" -B -m batch_candidate document-review
```

[Replay details](work/replay.json) include per-document issues, warnings, adjudications, token counts and costs. [Historical preparation results](work/offline.json) describe the earlier unsent samples. The old `offline` command requires both samples to be unsent and is no longer applicable here. The source reviews are AI judgments. No human labels or model outputs were generated for this replay.

## Document-wide classification

The [document-5 profile](document.py) defines the underlying section assignments. Existing submitted packets and their ordered judgments stay on their original contracts. The [offline comparison](work/document-review.json) checks the earlier document-1 profile, the original replay and the separate Lod recovery. It does not submit requests, score hypothetical predictions or transfer previous approvals.

### Citation and text checks

New plans requiring text proof use [passage verification](passage_proof.py) and [source checks](text_recovery.py). The worker keeps the raw extraction and offsets, source hash, sealed proposals, all available readings, verified replacements and remaining gaps. Existing receipts retain their historical proof contracts. Supported format, source access and spending limits still apply.

* PDF page views accompany suspicious reading order, OCR, numbers, dates and table layouts. Closely spaced fragments on one baseline can be reconstructed from their physical positions. Simple Word paragraphs require agreement with original XML and a unique print location.
* Each PDF proof group sees the original physical page and its assigned raw passages. No proposed correction or previous response is supplied. All extracted pages enter the plan, including empty PDF pages. Groups normally contain up to 16 passages and 2,100 characters. Long indivisible lines or tables stay intact and remain subject to the worker's count and output limits.
* Incomplete, unreadable, uncertain or uncorroborated passages alone trigger a second original reading. If this first usable reading proposes a change without independent support, a final focused check must confirm it. Disagreeing readings stay unresolved. Replacements need identical full text from independent evidence. Complete readings have no three-edit limit. Empty or incomplete replies cannot release text. Each possible follow-up is reserved before dispatch and freshly counted if needed. Unknown submissions stay reserved.
* Explicitly rectangular tab-separated rows travel with their header. A missing or disputed header blocks those rows. A flattened table with no reliable row boundaries is a single unit. Readers must verify values, units, blanks and layout together. After a layout warning, a prose transcription alone cannot resolve the structural uncertainty. Search cannot silently bridge unverified passages.
* A corrected citation must still have a unique match for its full original span, position in reading order and neighboring lines. If the dated context changes, its earlier interpretation stays in the audit, the governing gate closes and independent source review is required. A correction never assigns a new governing date.
* Every accessible original page stays available. The private preview distinguishes `verified_excerpts`, `partial` and `original_only`. It searches each verified passage separately. Disputed lines and unverified replacements are excluded. A table without dependable column alignment stays visible in the original. Page availability grants no classification, publication or decision authority. Incomplete proof still prevents whole-document approval. Changes affecting a classification citation require a new source check.

From the collection directory, use the private candidate item ID to view its source and verified passages. Completed passages are available during pending reviews. This preview grants no approval. Add `--search` to restrict the returned passages.

```sh
../expansion_2020/.runtime/bin/python -B -m batch_candidate pages "$ITEM_ID" --search "$QUERY"
```

The [unfamiliar-document check](work/extraction-check/result.json) records an earlier blind Codex visual review. The [passage coverage check](work/passage-check/coverage.json) measures assignment, not accuracy. The [single-page regression](work/passage-check/result.json) records the initial reading, independent Codex judgments, disputed layout evidence and search results before and after the guard changed. It cannot establish live model quality. The seven frozen documents stay on their previous contracts.

Document-5 keeps Sol Low. Both readers receive the same original evidence. A text unit ID can be recovered only when that exact assigned unit has a single canonical text passage belonging to it alone. The audit preserves the original pointer and its replacement. Conflicting signals, images, cross-unit coverage, unknown IDs and ambiguous units get no such recovery. A reader may cite a short unique literal within a mixed passage. The judge receives that literal alongside the passage.

[Word verification](fidelity.py) compares simple original XML paragraphs with complete lines in a print rendering. Every page image must match the sealed evidence. A complete, unique match supplies a physical page alongside the paragraph reference. A mismatch between a checked XML paragraph and the proposed text blocks acceptance. Agreement still requires independent visual proof. For OCR or suspicious right-to-left PDF text, the verifier gets additional checks within the existing proof request. A missing or failed check blocks the text. Layout analysis never rewrites the excerpt.

The [seven-case diagnostic](work/fidelity/results.json) compares the saved reader outputs before adjudication. It does not transfer votes to changed alternatives, authorize a release or rescore the frozen evaluation. Reproduce the offline comparison from the collection directory with

```sh
../expansion_2020/.runtime/bin/python -B -c 'from batch_candidate import fidelity_review as f; print([(d["id"], d["bindings"]) for d in f.replay()["documents"]])'
```

The [Alfe Menashe paragraph check](work/fidelity/proof.json) sent only the failed excerpt, its XML evidence and page 1. Standard Sol Low found the quotation mark faithful. The other 11 judgments are unchanged. The original document remains held, including for the missing issue date. Keep the [single-use ledger](work/fidelity/proof.sqlite3) to prevent repeat submission. Run this offline receipt check from the collection directory.

```sh
../expansion_2020/.runtime/bin/python -B -c 'from batch_candidate import paragraph_check as p; print(p.receipt()["answer"])'
```

## Classification and downstream holds

Document-5 separates classification, context search, archive approval and decision extraction. The [offline preview](work/context.json) uses seven saved Low cases. Run from the collection directory with

```sh
../expansion_2020/.runtime/bin/python -B -m batch_candidate context-review
../expansion_2020/.runtime/bin/python -B -m batch_candidate context-review --search 'תומכות'
```

* `context_only` requires a retained municipal document outside meeting and reporting requirements. Both readers must see all original pages in one assignment and independently cite the same page for a missing date. No competing date, auxiliary date, other classification problem or coverage gap qualifies. Missing text evidence still blocks search. No year is inferred from a URL.
* `existing_index` preserves an existing archive entry. The private PDF preview returns only quotations both readers cited identically and that match the original physical page uniquely after whitespace folding. It does not certify the existing index. For new text, `verified_excerpts` limits search to the exact accepted map. Neither state publishes text.
* `archive` keeps the full approval checks. Decision extraction still requires proceedings, a full governing date with page evidence, verified classification, adequate text and separate source review. Two consistent readings of a short signature date can retain the literal as an observation when the same page corroborates the year. It cannot supply a governing date.
* The replay compares ordered adjudication inputs before reuse and preserves the old result for earlier document-2 holds. The isolated Word proof replaces only its failed row in memory after receipt verification. New PDF spot checks stay outstanding where historical answers do not cover them. The original ledgers, reference labels and previous scores are unchanged.

Document-4 keeps the document-3 blind reads unchanged. Its existing adjudication can decide which use a warning affects. [Resolution](contract.py) requires corroborated claims, the exact warning ID, its original passage ID, a unique literal in that passage and the supporting claim IDs. For a topic both readers must name the same subjects on the warning unit. An unambiguous change of quotation marks can recover the original literal. The audit retains the submitted and recovered forms. Missing essential fields, source defects, inadequate coverage and unresolved contradictions still block classification.

* `gates.classification` records whether the classification itself is supported. A missing detail needed only for a decision can stay open without preventing classification review.
* `gates.searchable_text` records the excerpt check. A transcription-only warning needs two agreeing original image readings on the same PDF page. A failed check still blocks publication and whole-document approval. A terminal proof failure leaves the source reads active. A required proof can finish even if a source read fails. Existing archive text marked `not_required` received no new proof.
* `gates.decision_extraction` records downstream blockers separately from the full-date check. Even a clean result needs independent source review. The classifier authorizes no extraction, publication or merge.
* `gates.informational` preserves nonblocking observations such as an absent optional signing date. A joined printed month and year can validate an exact auxiliary observation. It cannot establish the governing date. An auxiliary issue-date proposal stays unverified.

The [document-4 replay](work/hold-routing/results.json) uses the sealed Standard Low ledgers. Lod and Deir Hanna keep their document-2 rules. The other five use identical document-3 reader inputs under the document-4 resolution rules. One [supplemental receipt](work/hold-routing/impact.sqlite3) addresses only the impact of three open warnings in Safed 32334. Keep this single-use ledger. No reader or field selection was repeated. The earlier assessments and scores still apply only to their recorded outputs. To reproduce the replay offline from the collection directory, run

```sh
../expansion_2020/.runtime/bin/python -B -c 'from batch_candidate import hold_review as h; print(h.replay()["after"])'
```

### Existing review safeguards

One initial read and one blind read establish document information while covering their assigned subjects. The first group prioritizes opening, closing, heading and print evidence, including original boundary images on mixed PDFs. Each group has at most six images, 24 units and 15,000 passage characters. Additional groups cover only their assigned subjects and report cited new evidence or contradictions. A missing field outside that assignment has no warning slot. Every unit is assigned once. No reader receives another answer or a reference label.

The worker waits for all source reads before judging disputed document fields. It sends competing claims, their citations, nearby text from the same unit and any specific contrary evidence. Each resolvable warning needs its own verdict and a supported field. Missing essentials, source or extraction defects and unresolved conflicts remain holds. Invalid citations cannot be selected. An outlying fact without a valid proposed field stays open.

Since document-3, required text proof is scheduled separately from the first classification reading. It receives only the sealed excerpts and proof evidence. Missing proof evidence blocks verification. A failed proof cannot release a held classification and a good proof cannot resolve a metadata conflict. Previously submitted profiles retain their original proof timing.

An agreed field with a caution needs a warning verdict only. If both valid readings agree, an unsupported verdict must identify an explicit conflict for that field by its supplied reference ID. An unresolved challenge preserves the corroborated claim on hold. A shared exact anchor can resolve repeated evidence without judging it again. Passage recovery accepts only a unique typographic quotation-mark variant in the original assigned passage. In direct adjudication the proposed field, value and page must match a reader and the recovered quotation must be unique among offered citations. The original answer and the recovery record remain available.

Readers put the subject ID in `value` and the coverage list. They put any narrower description in `detail`, which stays empty for other fields. The legacy `core#detail` conversion runs only on copies for offline tests. The coverage ledger retains the source evidence. Similar unregistered names from opposite readers on the same reference can share a comparative question when each has just one match. The judge can preserve both distinct matters. Similarity alone never licenses a merge. Unregistered proposals still require review.

Meeting and printed issue dates require a complete calendar date and a dated line. A short year needs printed four-digit corroboration. For proceedings, both readers must establish that the meeting is undated before an issue date can provide document context. A reporting year can classify a budget but cannot pass the full-date check. Auxiliary dates remain observations. A blank signature has no action date. The local date check requires page evidence and successful review. The [decision pipeline](../../../development/municipal_intelligence_refresh/decision_pipeline/README.md) still requires its own original-image and English verification. This classifier never authorizes decision extraction.

The comparison uses the same offline size estimator for the frozen claims-2 prompts, the previous claims-3 prompts and the new profile. Output limits and spending reservations are bounds under those input estimates. Actual usage, recall, citation validity and hold rates for the revised prompts require separate validation. The general worker reserves the whole document and can advance through disputes and proof. Do not use it for a reads-only approval.

## Two-document Sol comparison

The [trial](sol_trial.py) uses the [comparison rules](COMPARISON.md) with only the two opening documents and three approaches. Direct signed-in Sol Low uses a read-only document viewer with page, crop, text, search and excerpt access. Standard Sol Low and Medium use the same document profile, prompts, output limits and source groups. Their separate ledgers share a single $3.50 ceiling. The previous comparison and holdout remain sealed. Each new role runs at most once. A failed or uncertain attempt must remain visible.

The [private results](work/sol-trial/results.json) index the predictions, signed-in receipts, randomized evaluations and reference evidence. To check the completed comparison offline, run `../expansion_2020/.runtime/bin/python -B -c 'from batch_candidate import sol_trial as t; print(t.summarize()["api_nanousd"])'` from the collection directory. This reads existing records only. A held classification can stop before text proof. Count deferred proof separately from detected defects.

## Five remaining comparison cases

The [continuation](work/remaining/results.json) compares direct signed-in Sol Low and Standard Sol Low on the five unopened cases. It uses a separate private ledger and a $2 limit. The prior two cases remain under document-2 and are excluded from this comparison's aggregate. The same [evaluation protocol](COMPARISON.md) applies to the remaining cases, in order. The next case requires a saved assessment of the preceding one. An unresolved receipt stops the run. There are no retries.

The recorded comparison predates two local output corrections. New results preserve additional supporting rows under a verified subject when each reader has a unique matching citation on the same source. Ambiguous rows stay in the audit. In future comparison views a DOCX passage can receive a print page only if the rendered images match the sealed originals and the full passage has one print location. These changes were checked offline. The scores still describe the original blinded submissions. The blind view did not include the selected year field for the Tiberias budget, so inspect the saved date roles alongside its scores.

To verify this run offline from the collection directory, use the following read-only check.

```sh
../expansion_2020/.runtime/bin/python -B - <<'PY'
from contextlib import closing
import ledger
from batch_candidate import comparison as x, comparison_report as report
with closing(ledger.connect(x.REMAINING_ROOT/'standard.sqlite3','ro')) as db:
    print(report.remaining_report(db)['api_nanousd'])
PY
```

## One isolated recovery

The private [recovery workspace](work/recovery.sqlite3) allows only the previously failed Lod 32453 adjudication for s0003. Use `--sample recovery summary` to inspect it. Offline `--sample recovery prepare --mode 8h` verifies the same bindings without resetting any attempt. Keep this database across restarts. Deleting it would lose the local submission record.

[Recovery](recovery.py) verifies the frozen holdout hash and original 503 receipt. It reads the two successful claims-2 responses under their original schema and builds only the claims-3 adjudication. Legacy warnings remain open. Invalid proposal sides stay unavailable. The document remains held after receipt, with no further classification, proof, retry or merge. The historical reservation stays in the original ledger.

No submission is authorized by preparation. A separately authorized run requires a fresh provider count of the exact rendered input. With the $0.03 maximum and 2,300 output tokens, at most 5,400 input tokens fit the 8-hour tariff at the highest cache write rate. The offline estimate cannot authorize dispatch. Use poll or reconciliation after any uncertain attempt.

## Individual requests and Batch

For a new, unsubmitted workspace, `prepare` defaults to Standard Responses for interactive testing. Select `prepare --mode 8h` for the proposed discounted route or `prepare --mode batch` for Batch. New intake requires GPT-6.2 Sol Low. Older comparison receipts retain their recorded settings. The mode, model configuration, evidence profile, contract and tariff are bound to the plan. Repreparing an unsent claims-2 plan rebuilds its queued intents under claims-3 with the document profile. Never prepare over a submitted sample. Do not repeat successful model judgments.

The [background guide](https://developers.openai.com/api/docs/guides/background) describes the 8-hour public beta. It targets completion of each request individually. Both individual modes select Standard processing (`service_tier=default`). Only the discounted route sends `background=true` with `background_options.completion_window=8h`. It shares the queued input allowance with Batch. Each dependent stage gets its own window. We use `store=false` and no conversation chaining. Background results have [temporary provider storage](https://developers.openai.com/api/docs/guides/your-data), so keep the watcher attached. Foreground results may be unrecoverable after a lost reply.

[OpenAI prices](https://developers.openai.com/api/docs/pricing) checked December 17, 2026. Estimated USD per million [Sol](https://developers.openai.com/api/docs/models/gpt-6.2-sol) tokens up to 272,000 inputs.

| Route | Ordinary input | Output | Cache read | Write 30m | Write 12h |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard | 2.00 | 10.00 | 0.10 | 2.50 | 5.00 |
| Background 8h | 1.20 | 6.00 | 0.06 | 1.50 | 3.00 |
| Batch | 1.00 | 5.00 | 0.05 | 1.25 | 2.50 |

The 8-hour route costs 20% more than Batch for the same usage. Its benefit is earlier access to individual results. No provider latency or invoice was verified in this implementation.

### Authorization and recovery

Only after separate approval to transmit public evidence and spend money, use `run` with `--send-public-evidence`, `--approved-usd` (whole cents, at most $3 lifetime) and `--queued-tokens` (available project headroom). Credentials come from the environment or an authorized Mac Keychain reference. Real [input counting](https://developers.openai.com/api/reference/resources/responses/subresources/input_tokens/methods/count) also sends evidence and is gated. Before inference, reserve each planned read, any required adjudication and all bounded proof stages at maximum output and the longest cache write rate. Check project limits, prices and credits separately.

* Batch runs one wave. Individual runs advance ready documents through subsequent stages within the same approval. Each individual attempt commits its intent and reservation before the POST. The job ID is the [client request ID](https://developers.openai.com/api/reference/overview) for tracing. It provides no server deduplication guarantee. The private summary shows response IDs, provider request IDs, timestamps, usage, costs and errors. Raw receipts, events and retry history remain in SQLite.
* The watcher releases the lock between 30-second checks. Inactivity triggers warnings only. The `--stall-minutes` threshold defaults to 15 minutes. No automatic cancellation. A queued or running response keeps its ID. Three consecutive polling errors suspend observation of that individual job for this invocation. Other jobs can finish. Access, credit or rate errors pause new submissions. `pause` and `resume` control dispatch. `poll` can collect and advance local state without submitting any new inference.
* A timeout, interruption or HTTP 503 on an individual POST leaves an unmatched intent. Inspect provider records with the client request ID. When a response ID is available, use `reconcile JOB RESPONSE_ID` in the same workspace. It retrieves the response by ID, checks both metadata bindings and refuses cross-job matches. Unknown work stays reserved. A failed GET is never a reason to send another POST. Missing usage, incomplete answers and cancellations never justify replaying a judgment.
* Batch retains file and metadata recovery, terminal partial collection and cleanup. A matching error-only 503 overload line or explicit pre-execution expiry can qualify for one separately authorized retry. A confirmed pre-acceptance rate rejection can likewise be retried once. Preserve unknown original charges. Never retry a valid judgment, refusal, unexplained missing line or malformed output.

### Evidence and adjudication

The claims-3 reader distinguishes missing information, cautions about supported fields and actual conflicts. Only explicit absence of unassigned metadata is informational. Contradictions, unknown scope, unsupported claims, invalid unit pointers and failed text checks remain blocking. A caution about a particular metadata field receives its own adjudication key and reason alongside the valid field alternatives. Both a supported choice and a resolution of that exact warning are required. Topic-wide ambiguity cannot be cleared by choosing an unrelated topic. Original readings and resolutions remain in the audit.

Repeated supported topics keep their individual evidence. A coverage list must contain only exact passage IDs from that unit. Extra text quotes on title and date must match the cited passage and support the value themselves. A context image never substitutes for an assigned one. A secondary date never fills a missing governing date. The replay interprets historical adjudications against the original ordered alternatives and checks the selected side again. Legacy free-text warnings lack explicit scope and resolution IDs and remain open. No wording heuristics or reference answers enter inference.

## What changed

- [Source preparation](evidence.py) checks Collection Desk scope, visibility, storage problems, capture receipts, publisher chain, archive identity and existing extraction digests. The same checks protect dispatch and receipt acceptance. Never infer the issuing organization from a host. Preserve conflicting links for review. [Incremental checks](store.py) distinguish identical bytes, added links, changed editions, attribution or extraction changes and gaps in existing records. Only an unchanged, independently verified candidate with a matching contract can be reused for approval review. Catalogue metadata alone cannot authorize reuse. The Desk ledger has one item per hash. Cross-city links trigger a hold. An approved sample cannot expand automatically.
- Each PDF page gets either bounded original passages or a hash-bound plan to render that physical page. Scan, image, sparse, rotation, table and suspect-order indicators trigger visual reads. Rendered pages are materialized for authorized counting and dispatch. Both readers see the same original evidence. Neither sees prior labels, OCR guesses or reference answers. Structural units include numbered items, pages, paragraphs and cell ranges. Neighbor references are context only. Repeated margins retain their original locations. The offline check restores these margins and compares non-space character counts against the original PDF text layer. That check cannot certify reading order, topic completeness or visual quality.
- [Office and HTML handling](formats.py) keeps visible sheet data, merged ranges, cell addresses, raw numeric literals, number formats, formatted values, paragraph styles and table coordinates. Static print copies use saved formula results. Unsupported display formats, large unscoped print proofs and legacy workbooks fail closed. Structured HTML requires a distinct body. Ambiguous articles, registers and error pages require review. For scanned text use original images and the existing OCR extractor. Readers can exclude graphics-only material only after checking the assigned evidence. An exclusion contradicted by supported topics is held.
- [Classification](contract.py) requests document metadata in the first section, all substantive subjects in every section and a disposition for each unit. It distinguishes meeting, issue, edition and reporting dates. An absent required date preserves supported claims. The shared topic registry is extended with stable IDs and controlled proposals. A proposal cannot pass as an approved identifier. Free-text citations are retrieved locally. Visual claims require a physical reference, a specific observation and a legibility check. Literal anchors, IDs, vocabulary and date syntax are machine checks. The two source readers and any targeted adjudicator assess meaning. Same-model errors can be correlated.
- Each completed reading is saved before comparison. The second request is stateless and independent of the first answer. Only actual, valid sides are selectable in a dispute. Insufficient evidence and rejection are separate outcomes. Full raw judgments and reasons remain available. Missing dispositions, unsupported metadata, illegibility, unresolved scope or missing proof block readiness. A hold can retain a verified classification separately from a failed text proof.
- Searchable passages are bound to their original source offsets. Only verified ranges enter the private preview. Workbook excerpts use the isolated display extraction. Already indexed text is untouched. No copy to the merge queue occurs.
- [Batch workflow](workflow.py) groups by model, operation and effort. Classification sections and text proof groups have separate receipts. Identifiers cover source, revision, section, stage, evidence, model settings, instructions and schema. An interrupted run can collect completed groups without waiting for unrelated jobs. Historical settings are sealed into their respective plans. New intake enforces GPT-6.2 Sol Low throughout.

## Historical evidence and costs

[Pricing](pricing.py) uses integer nanodollars, rounding fractional nanodollar totals up. The [Batch rates](https://developers.openai.com/api/docs/pricing) for Sol are $1 per million ordinary input tokens, $0.05 for reads, $1.25 for 30-minute writes, $2.50 for 12-hour writes and $5 for outputs. Above 272,000 input tokens the [Sol long-context tariff](https://developers.openai.com/api/docs/models/gpt-6.2-sol) doubles input and cache rates and multiplies output by 1.5 across the request. Dispatch stays within the short band. Confirm the rate card, project permissions, credits, shared queue headroom and any regional or special billing terms before authorizing. The local calculation assumes ordinary Batch terms and cannot reconcile organization invoices or other users' spending.

The 88 pilot receipts contained 56,046 ordinary input tokens, 23,880 reads, 812,226 short writes, zero long writes and 40,260 outputs. Repricing raised the previous $1.070766 total to **$1.2738225**. Compared with ordinary input throughout, writes cost a net $0.1803705. The [cache policy](https://developers.openai.com/api/docs/guides/prompt-caching) now uses explicit mode with no breakpoints. Reconsider caching only a stable prefix after measured reuse pays for writes. No cache hit is assumed. Unknown usage, malformed receipts, ambiguous acknowledgements and missing results keep their reservations. Returned usage is priced even on partial or failed outputs.

| Check | Historical observation | Revised candidate, offline only |
| --- | --- | --- |
| Diagnostic documents | 5 pending, 24 held, 1 blocked | 29 planned, 1 blocked, none judged |
| Long files | 8 sampled, 7,304 omitted passages and 718 missing views | 218 sections over all 29 documents, 2,230 units to account for |
| Disagreements | 107 disputes including 57 equal values with different literal support, 5 equal with bad citations and 4 absent-side selections | Source checks precede comparison. A missing proposal cannot be selected |
| Text | 0 of 8 passed, only 4 reached proof | 8 explicit proof scopes. No fresh proof outcome yet |
| Cost | $0.04246 per attempted file, $0.25476 per pending file and $0.02366 median for unsampled files | Approx. $11.00 for the diagnostic without disputes at illustrative outputs. Large files dominate. No paid replay proposed |

Holon 33022 has 18 numbered entries plus two other structural units. The Karmiel 33556 scan requires both pages and cannot use an absent adjudication side. Katzrin 33644 requires issuer-date evidence. A deadline cannot fill that field. Rishon LeZion 33195 has a raw 1 in C9 formatted as 0% and printed as 100%. Its searchable candidate now shows 100%. The old excerpt also ended mid-address. The OCR on 33650 changed the number of envelopes, and 33660 introduced unrelated Latin text. Those remain genuine proof risks. Tel Aviv 33623–33626 have 3, 70, 71 and 33 sections respectively. The 36-page Katzrin scan 33631 has eight. Deir Al-Asad 31098 used an unregistered topic that is now in the shared candidate vocabulary. The HTML at 31128 still lacks a distinct article body. These IDs are diagnostic only.

Four matched historical cases used 249,257 Codex tokens and 68,008 Batch tokens, a 72.7% reduction. The saved AI assessments gave Batch 100% metadata accuracy and citation validity, with 65% topic recall versus 90% for Codex. These figures belong only to those historical outputs. No new classification was scored and no human ground truth was established.

## Frozen holdout replay

Seven eligible originals span six municipalities, 12 sections and 43 units. Eshkol 27125 stays deferred because its spreadsheet display and scoped print proof are unsupported. The [saved checks](work/holdout-assessments.json) bind four historical predictions. The three incomplete adjudications are excluded from that score. The [replay](replay.py) checks literal role, municipality, date and topic IDs against the original independent reviews and resolved disagreements for all seven. Literal ID overlap cannot establish semantic recall, especially with new topic proposals and incomplete results. No reviewed assessment is transferred to a changed prediction.

The original quality gates remain open. Require zero wrong approvals, silent omissions and duplicate charges, improved fresh proof results, ordinary median below $0.02, at least 60% matched token reduction, topic recall within five points of Codex and no regression in type, date, citations or unsupported topics. The holdout has no matched Codex receipts. Use `pairs` and `score` only with independently completed source checks bound to the exact outputs. Keep all failures and exclusions.

## Collection Desk integration after separate authorization

1. Reuse the existing ledger's discovery, original and capture records. Run the change check on newly discovered or changed items. Keep aliases and prior editions. Use an existing review only if source, provenance, contract, extraction and evidence are still valid. Keep current archive rows in place. Route topics-only archive gaps through the existing enrichment path after validating compatibility.
2. Present discovered, already known, waiting, active, independently verified, pending approval, attention and imported totals. Show receipt cost, outstanding reservations and available budget beside them. Use existing Desk counts for discovery and imports. Candidate results alone cannot establish either. Group problems by remedy, with a drill-down to original, exact text and tables, evidence, both readings, dispute resolution, costs and archive state. Put pause, recovery and advanced settings behind details.
3. Bulk recovery may reconcile receipts or prepare changed evidence. Require new evidence for a source hold. Never bulk approve, replace existing records or retry a successful judgment. Revalidate the publisher, text hash and source revision at the boundary. Require the existing review and merge checks, explicit operator approval, archive readback and search verification. Preserve each field's supporting judgments.
4. Check desktop and mobile flows before separately approving live integration. Keep schedules disabled. Decision-level extraction stays in Decision Desk.
