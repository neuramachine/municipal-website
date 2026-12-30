# Private Katzrin story research

This workflow prepares municipal timelines and resident answers from archive material, including subjects with no register decision. It runs on demand. It cannot publish, admit decisions, approve sources, change the archive or switch a live Reader.

## Researching a subject through Website Updates

The **Content updates** tab uses the private Hebrew workflow described below. With `subject_research=1`, the intake binds the current Reader, original evidence, permitted comparison files and specialist directory. Researchers can follow a lead within the remaining allowance, propose a whole subject or extend an earlier one. A reviewed overview can stand alone when no dated event is supported. Existing fields keep their original evidence. An extension to an occupied field appears alongside it in the source view.

Two independent investigators start with the original page images. A comparison can flag an omission even when both drafts agree. The visual adjudicator checks the disputed copy against original pages. Final source review and the separate decision register still apply. Structured findings have their own evidence and permissions. A lead, a draft or a prior website heading cannot supply proof.

Website Updates retains a verified copy of the research software during preparation. Use `story_worker_copy.audit_closed(case)` for offline replay of a completed signed batch after a code change. A review requires matching signed inputs and retained software. Never run a replacement job to recover an older receipt.

## Research

1. Prepare the writable study directory outside both the archive and the evaluation folder. Use `sources.prepare` with the enrolled Katzrin PDF register and independently verified publisher listings. It rechecks the owner record and original digest. The study browser currently uses PDFs with at least one native-text page. Text helps find pages. Only the original images establish what is printed.
2. Use `runtime.plan` with a private Mac operator registration, explicit limits and a fresh workspace. Reconstruction receives only neutral subjects. Discovery receives none. Arrival uses a separately qualified predecessor and an explicit set of incoming originals. Web copy, answer keys and graders stay outside the study. The evaluated holdout has its own separate protocol and approval.
3. Inspect the plan and use the existing external Mac operator to sign the exact job. The operator key, sign-in and website approval are separate. A changed source, scope, profile or processor needs a fresh binding. An expired or revoked permit cannot submit requests.
4. Run `study.run(root, job)` through the private operator. Signed-in Codex chooses search terms, documents and pages. Independent readings use fresh sessions. Checked English, including qualifications and physical source references, feeds independent editors. Adjudication resolves differences. Unknown dates stay unknown. The final proposed content still requires an independent source review.
5. Inspect `research.sqlite3`. The ledger retains the plan, turn inputs, replies, usage, checked readings, gaps, draft interpretations and candidate. An acknowledged response can be replayed exactly. If a submission has no unambiguous receipt, stop for inspection. Never repeat it automatically. Close execution through the operator after each study.

New studies send one assignment at a time within the signed time, turn, token and page limits. An explicit provider limit stops the request and retains its status. In private editorial deliveries, an intermediate HTTP 429 can accompany a stream reconnect notice. Only the signed-in client handles backoff. The worker can wait through two notices on the original thread and turn before any output or usage. Server wait instructions, final failures and identity changes stop processing. Never resubmit an unconfirmed assignment. Existing signed runs keep their original limits and implementation.

When a survey has finished and a later topic's initial request is unconfirmed, a separately signed discovery job can finish the untouched topics. Supply the closed case directory as the continuation and leave topics empty. The handoff verifies the original audit, snapshot, worker, remaining resources and deadline. It keeps the investigator's order and document leads. The incomplete topic stays closed and the earlier study remains interrupted. A combined local view is for inspection only.

For a new topic, a researcher with a selection round left can set `read_first` to the number of priority pages to inspect now. For example, it might check two pages before deciding whether a missing explanation is likely in that document or a second record. Each initial page receives the same independent checks. The researcher sees the verified passages, unresolved questions, earlier leads and provisional list before choosing the remaining pages. Zero keeps the whole original selection. The extra choice uses an unused selection round. Splitting a batch can add reading turns within the original job limits. Both groups count toward the same document and page limits. A page already inspected is never sent again during the second selection.

## Independent review and display

After closing a job, `story_review.audit` reconstructs the exact requests, page digests, outputs and receipt totals from the signed scope. It has no model dispatch. `review_packet` produces original-page images and proposed Hebrew copy for a separate clean-context source reviewer. Save the provisional judgments using `provisional` before review. Keep the reviewer's labels separate. Use `disputes` to identify claims requiring a single independent adjudication, then `integrate` and `reviewed_story`. Unresolved claims remain excluded. Independent AI review is recorded separately from human review.

The Website Updates module `story_preview.py` accepts the reviewed private data. Use its `build` and `verify` commands with the same retained private release. Only previously approved Reader originals with matching versions can enter the preview. The record register stays unchanged. A missing original withholds its dependent copy. The private knowledge index returns checked evidence and preserves citations. Search routes and draft answers cannot serve as original evidence. Embeddings, live answer generation and publication stay off.

The source investigation may cover more than a Reader can display. Always report source coverage, independently supported results, Reader-visible content and comparison with earlier content separately. A topic reconstruction cannot establish complete coverage of the municipality.

### Reviewing an edition

On the research Mac, the manual launcher in `runs/website-updates/phase8/Open Reviewed Stories.command` reopens the inspection copy. It checks the stored edition against its source files and its private Reader parent. It starts only the two loopback preview services if needed. Use the name of an already built edition as the first argument and `check` as the second for a read-only health check. A missing or outdated edition must be investigated before showing it. No research runs on opening.

Search by the reviewed project title in the top search field. Select the project to inspect its timeline. Select a milestone to see its source. A project without a registered decision can appear here only when the backend supplies a reviewed timeline. Historical projects stay intact for comparison. A council follow-up remains an open question.

The private lookup accepts the exact saved question title. It resolves only the linked, current claim revisions. Duplicate titles abstain, and missing or outdated claims fail validation. The generated Hebrew answer is excluded from the evidence. Broader title and alias searches can retrieve project context and require independent evidence selection before answering.

Use the same PyMuPDF runtime that rendered the checked pages. The Mac launcher combines the document project's renderer with the Reader environment's existing map libraries. To verify or inspect data directly, run `story_preview.py verify VIEW PARENT` or `story_preview.py lookup VIEW PARENT --query TEXT` in Website Updates using that environment.

## Incremental updates to existing topics

This private workflow uses Hebrew source images and Hebrew proposals directly. Keep it separate from the checked English reconstruction workflow and from blind evaluation. Website Updates prepares a small case with `story_inbox.py`. Its `editorial-input.json` binds the selected changes to the retained edition. Prior titles, questions and milestones help the researcher find a subject. Factual claims still need the original pages.

Before planning, run `python -B story_worker_copy.py "$operator/worker"` from the refresh directory. Use a new private operator directory beside the study. Prepend the printed import directory to `PYTHONPATH` in a fresh process for planning, preflight, dispatch and replay. Verify which copy is loaded before signing. This keeps concurrent Collection changes outside a running study.

Pass `desk=sources.read(root/'editorial-input.json')` and the bounded `limits` to `runtime.plan(root, [], 'discovery', profile, ...)`. Use the normal operator signature and execution flow. The signed researcher chooses pages, possible matches and topics. Two independent readers draft updates against the same images. Compare their meaning first and send disputes for visual adjudication. Report unused or uncertain material separately. Save the independent source reviews before building the private edition. The initial job status alone cannot establish that a proposal passed review.

Keep an interrupted ledger closed. Only a verified local rejection before dispatch can qualify for a signed remainder through `remainder.certificate` and `remainder_of`. The exact prior responses, scope, remaining allowance and deadline must verify. A missing receipt alone cannot establish that a request was never sent. Never repeat a dispatched request.
