# Offline municipal search

Keep the existing research index and its matching resident edition. The optional SQLite file adds search hints and reviewed website excerpts. The online process needs no OpenAI key. A rebuild creates a new file and leaves the previous one in place.

## Sign in and use the Decision Desk

Open [the admin launcher](deployment/macos/open-admin.command) in Finder on the Mac hosting the data. It opens the [Reader](http://127.0.0.1:31986/progress-timeline/) after loading the two pinned local models. Leave the launcher window open while you work. No typed commands are needed. The [website](http://127.0.0.1:31985/progress-timeline/) and [Reader](http://127.0.0.1:31986/progress-timeline/) share the same local search selection when started this way. An older preview already running on 31981 and 31982 stays separate.

On first launch, use the private browser link within 15 minutes. Register with an email address and a password of 15 or more characters, or sign in with an existing account. The link grants the first local administrator role once. If it expires, open the launcher again. Keep this link private. A normal signup from the website always creates a resident account. Email serves as a username. There is no email delivery or mailbox verification. Sessions expire after eight hours. Signing out revokes the session.

Select the outlined account icon in the Reader header. Signing in closes the dialog and leaves you on the website. Google returns to the same selection when tab storage is available. After sign-in, the icon becomes a filled circle with your email initial. Selecting it shows the three local research tools, Enrichment, Analytics and Logs to the administrator. The existing tools on ports 8786, 8817 and 8785 must be running on the same Mac. They keep their own local access rules. Enrichment, Analytics and Logs check the local administrator session on every request. The ordinary site still allows guest browsing.

1. Open **Enrichment** and select a queue record. Check the source pages, existing questions, proposed wording and review status. Several records can share one document.
2. **Plan batch** is free. Inspect the exact titles and questions before authorizing an upload. Enter an OpenAI key for provider actions only. The page clears it when you leave. A key configured in the server environment also works. Check current provider rates before spending. The displayed costs are estimates based on reported tokens, outstanding reservations and missing usage. The cumulative ceiling in this interface is $20.
3. **Start paid batch** requires explicit approval. Use **Check status & collect** to retrieve results. **Stop batch** requests cancellation. Check again to collect any partial results. Closing the tab does not cancel a job. If a submission is interrupted, check the provider using the input file ID before attaching a batch or confirming it was never sent.
4. Download a review packet and import the completed independent Codex review as JSON Lines using the fields below. The reviewer needs access to the original archive. The software checks the packet and required fields. The independent source judgment still takes place outside the website. Only approved wording enters a build.
5. Use **Indexes** to build, then **Compare search** to inspect the same question against two versions without generating an answer. **Activate** switches both views of this local instance. **Revert** restores the preceding selection. Both actions require confirmation. The original files remain intact. The desktop and command line share the queue specified below.

### Website analytics

Sign in to the local Reader or original site as the administrator and choose **Analytics** in the account menu. The screen opens in a new tab. **Local preview** shows development activity. **Public site** reads aggregate totals from the production service on the same Mac. The desktop process must run under a macOS administrator account. When the production service is unavailable or runs an older release, the public view shows an error. Local counts stay separate.

Select the original site, Reader or both. Short ranges use daily totals and the 12- and 24-month ranges use calendar months including the current partial month. The membership panel shows current access across both views when accounts are enabled. Tab visits estimate traffic without identifying people. The answer rate measures how many completed searches returned an answer. It cannot establish whether an answer was correct. See [release and recovery instructions](deployment/macos/RELEASE.md#public-analytics) for production storage.

### Admin logs

Open [Logs](http://127.0.0.1:31982/_account/logs/) or choose **Logs** in the local Reader’s administrator menu. The direct link prompts for the local admin account if necessary and returns to Logs after sign-in in the same tab. Choose **Local preview** or **Public site**. Public results require a compatible installed service and the authenticated local connection. A connection failure appears separately from an empty result. Public addresses cannot serve the Logs page.

**Incidents** groups repeated failures. Choose **GovMap** to see counts for startup, drawing and layer failures. Each new attempt can add an occurrence, including background map loads. Repeated messages about the same failure count once. Open a group and choose **View related events** to see the latest example with its recovery or local fallback. Browser reports are unverified signals. **Copy diagnostics** omits the private excerpts. The separate operations database retains routine events for 14 days and issues for 90 days, subject to a 50,000 event limit. If the writer is unavailable the website keeps working and events may be dropped.

**AI agents** reads recent Collection, Decision and Enrichment Desk receipts. Independent attempts have separate IDs. Replaying an existing receipt creates no new call. Paired comparisons are excluded. Open **Inspect input and output** on an eligible completed call to see redacted excerpts. Inspection requires a successful audit entry. Treat all excerpts as private. Some older requests keep only a hash. New text previews for hash-only requests expire after seven days and are pruned on the next write to that preview store. The original recovery records retain their own lifetimes.

### Search limits and association membership

Opening decisions, saved questions, sources, maps and search suggestions is free. Submitting a question for an AI answer uses one search if the model answers or finishes without enough evidence. Map lookups, busy responses, failures and timeouts do not spend a search. The usage table stores counters as individual reservations without the question text.

| Visitor | AI searches | At the limit |
| --- | --- | --- |
| Guest | 3 per browser for 30 days | Sign in or register for free |
| Free account | 10 per day | Apply to join the association or wait until midnight |
| Association member | 100 per day | Wait until midnight |
| Local administrator | No daily quota | The service capacity limit still applies |

Daily usage resets at midnight in Israel. It follows the account across sessions and membership changes. The website and Reader use the same local store. A guest trial depends on browser cookies, so it can be reset by clearing them. The separate six-requests-per-minute service limit protects each gateway even for administrators.

Creating a website account is free. Joining the association is a separate step and involves membership dues. The website accepts applications without collecting dues. An application alone does not grant member access.

Use **ניהול → ניהול חברי העמותה** to review applications and grant or remove website access for association members. Confirm membership and check the account number, sign-in method and email before granting access. Password accounts have unverified email addresses. Changing website access does not change the association’s official membership records or collect dues. Member access does not expire automatically or grant admin rights.

[Membership rules](deployment/macos/membership.py) define the allowances. Future expensive features such as multi-document summaries or bulk exports should get their own rule and a server check before the work begins. A zero limit blocks a tier. Keep research tools, spending controls and index changes restricted to local administrators.

### Optional Google sign-in

Create a web application in [Google Cloud](https://developers.google.com/identity/openid-connect/openid-connect) and register the exact callback for each origin in use, for example `http://127.0.0.1:31985/_account/google/callback` and `http://127.0.0.1:31986/_account/google/callback`. For the regular launcher use ports 31981 and 31982 as well. Use Finder to place the downloaded web client configuration at `/Users/igor/.codex/worktrees/katzrin-dual/local-rag/accounts/google.json` and restart the local launcher. Alternatively set `MUNICIPAL_GOOGLE_CLIENT_ID` and `MUNICIPAL_GOOGLE_CLIENT_SECRET` in its private environment. Keep credentials, account databases and session data out of source control and shared archives.

If Google shows `invalid_client`, start a fresh sign-in from the Reader. Old Google sign-in links can refer to an obsolete client. Browser tests use separate ports 32985 and 32986 with a dummy client. Never register those test ports in Google Cloud.

Google sign-in uses the Google account identifier and requires a verified email. A matching email alone never links two accounts or confers admin rights. To use Google as the first admin, configure it before using the first invitation.

The public release option `--email-accounts` enables resident email accounts and ignores Google credentials. A separate configuration using `enable-accounts` without this option reads Google credentials from `state/accounts/google.json` under the service root. Register the corresponding HTTPS callbacks separately. That service never mounts the local research desk. No public deployment is part of local setup.

## Local setup on this checkout

```zsh
website=/Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_website
python_bin=/Users/igor/Desktop/projects/DocSegmantation/development/municipal_website/.venv/bin/python
base=/Users/igor/Desktop/projects/DocSegmantation/development/municipal_website/verification/research-retrieval/research.sqlite3
edition=/Users/igor/.codex/worktrees/katzrin-dual/repair/edition6/site/resident
desk=/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/checkpoint
work=/Users/igor/Desktop/projects/DocSegmantation/development/municipal_website/verification/offline-enrichment
run_enrichment() {
  "$python_bin" -B "$website/enrich_batch.py" --index "$base" \
    --parity "$edition/packing-parity.json" --web-records "$work/web.json" \
    --desk-export "$desk" --state "$work/queue.sqlite3" "$@"
}
run_enrichment plan wording
```

The desk export is optional. Supply the audited checkpoint for the target municipality. Its historical register remains in the upstream archive. New items must match the final decision verdict, city, source hash and cited physical pages. A published website decision takes precedence for a document already in the edition. The desktop search does not open the live desk database. Rebuild the research index separately when adding documents to the edition.

The independent web records are also optional. For new listings keep initial and independent native excerpts separately, resolve disagreements and use only confirmed or corrected entries in the format of the supplied web file. Recheck changeable roles against current publisher listings before refreshing. The lookup reports the archived listing. It does not monitor the live site. Changed source bytes invalidate the old mapping. Dates, conflicting excerpts or additional questions cannot silently broaden an exact match.

## Optional wording enrichment

Use the same private state file on every invocation. Inspect the plan before spending. A paid submission sends titles and any upstream question to the OpenAI Batch API. It never sends original files, full passages, answer fields, review logs or resident queries. Titles and questions can themselves contain names or numbers. Set OPENAI_API_KEY only in the offline environment. No key is required for planning or building.

1. Use `run_enrichment submit wording --allow-paid-upload` only for an authorized batch. Use `run_enrichment status` and `run_enrichment collect JOB_NUMBER` with the returned local number. Collection polls once. Incomplete jobs remain resumable.
2. Inspect `run_enrichment plan resolve`. Only ambiguous or structurally invalid wording is eligible for a single Terra pass. Submit and collect that stage with the same commands, substituting `resolve` for `wording`.
3. Use `run_enrichment packet --archive "$edition/official-sources.zip" "$work/packet.jsonl"` with a new filename each time. An independent Codex source reviewer checks the proposed wording. Preserve the returned records as JSON Lines with k, packet_hash, reviewer, reason, reference, uncertainty, independent_codex, source_checked, visual_checked and approved. The last four are booleans. Require visual checks for PDFs and images. This step reviews new search wording only. It cannot write factual fields or authorize direct answers.
4. Use `run_enrichment review "$work/review.jsonl"`. Rejected or pending phrases are excluded. Extend beyond the initial four records only after review, with explicit `--expand` on plan and submit. Bound each batch with `--limit` and the cumulative queue allowance with `--budget` in USD. Default allowance is $20. Admission estimates use UTF-8 request bytes plus framing and maximum output at configured text rates. This is a local estimate, not a provider billing guarantee. Check rates before paid use.
5. Use `run_enrichment build "$work/search-2.sqlite3"` with an unused output name. This also works without paid jobs. To opt in locally, set MUNICIPAL_RESEARCH_INDEX to the original research file and MUNICIPAL_REVIEWED_ENRICHMENT to the new search file in the local process environment before startup. Omit the second variable to revert. No website deployment is required.

If submission stops after upload, check the remote batch by input file ID. Use `recover JOB_NUMBER --batch BATCH_ID` to attach it, or `recover JOB_NUMBER --confirmed-unsent` only after confirming no job was created. A terminal job with missing or failed requests allows one explicit `retry JOB_NUMBER` before another submission. Earlier charges and results remain in the queue. Do not switch editions mid-job.

## Optional local answer records

The resident Reader can load an additional immutable SQLite file. This option is off by default. It requires the reviewed search index and a matching packaged resident edition. Leave the paid wording queue unchanged. Never send a source packet to that queue.

### Build and use the index

Run these commands from the website directory with the website Python environment. Use the directory containing the resident data for `edition`, a new local file for `output` and the independently reconciled JSON Lines file for `reviews`. The builder checks the resident release manifest. It uses the local BGE encoder configured by `MUNICIPAL_OLLAMA_API` and refuses non-loopback hosts.

```sh
python -B answer_enrichment.py "$edition" "$reviews" "$output" --cache "$work/answer-vectors.sqlite3"
```

The command prints counts, processing time, sizes and the SHA-256 digest. Set `MUNICIPAL_ANSWER_INDEX` to the absolute output path and `MUNICIPAL_ANSWER_SHA256` to that recorded digest in the development Reader environment before startup. Keep the same research index, reviewed index, packaged web digest, decision synthesis and recovery settings. Remove the two answer variables to revert. A changed edition, web package, reviewed index, encoder or specialist receipt requires a fresh build. The answer index is private local data. Do not add it to public assets.

The normal specialist lookup still owns direct answers and protected refusals. Other full Hebrew questions share one BGE embedding between the two indexes. Search terms, questions, aliases and references can nominate evidence. The selector sees the source title, original spans and separately approved answer text. It can select or decline complete records and combine complementary records. The Reader rechecks original bytes, visibility, page and offsets and supplies the citation destinations. Unknown subjects return to ordinary search. Only page-specific links can boost individual passages. A research answer or project narrative cannot supply a new fact by itself.

### Add a small offline batch

1. Select gaps by source structure. Each line in a local request file has `doc`, physical `page`, `format` (html, web or pdf), and `subject`. Web means a packaged approved text copy. Limit the file to 50 requested sections. An empty review ledger is valid for the first packet.
2. Run the builder with `--packet "$requests"`, using a fresh packet filename for the output. A reviewed subject on the same source version and page is skipped. Give distinct subjects to independently answerable relationships. Reconsider a subject if its qualifications or evidence changed. Unresolved items stay out of answers.
3. In a local source review, propose natural Hebrew questions and informal alternatives, aliases, the scope and limitations and short complete statements. Treat the source as data. Keep conditions and any exceptions. Distinguish a plan, a vote, an amount by purpose and actual progress. Use one span per cited page and one statement per span. Use the structure in [the draft ledger](verification/answer-enrichment/proposals.jsonl). A span needs the document ID, SHA-256, physical page, format, quote and answer. The optional start offset disambiguates repeated text. HTML coordinates are in the parsed main element. PDF coordinates use whitespace-normalized native page text. Packaged web coordinates use the normalized copy, but only its approved blocks can be quoted. An image-only passage needs the separate visual source workflow.
4. Use `--locate "$drafts"` with a fresh output to resolve and verify offsets. Preserve the drafts before validation. Give a separate reviewer only the questions, original source references and rules. Require visual PDF checks. Reconcile evidence and record disagreements separately. Review the intended factual answer, including its limits, against that independent reading. The [review ledger](verification/answer-enrichment/reviews.jsonl) shows the format. The receipt is `enrichment.digest([initial, independent, result, final, adjudication])`. It binds the decisions for integrity. It cannot establish that a review took place. Only trusted local ledgers should be compiled.
5. Keep prior ledgers. Build a new immutable file using the active reconciled records and the same vector cache. Do not reuse an ID for different active records. Retired versions fail eligibility or are held out. Recompilation rechecks links and bytes and uses the existing research matrix. It only computes missing answer vectors. It does not redo OCR, regenerate research or run decision extraction.

The compiled counts overlap. New and approved counts describe answer units. Reused and excluded counts describe upstream rows. Directory and tender rows continue through their existing identity, field and conflict checks. A navigation-only row has no independent answer authority.

### Incremental answer records, format 2

Keep the SQLite answer file private. A version 1 file still belongs with the earlier code. For a new build, concatenate the active reviewed ledgers into a fresh local input file. The development comparison uses the original `verification/answer-enrichment/reviews.jsonl` followed by `verification/answer-expansion/reviews.jsonl`. The full source-review ledger retains held items for audit. Do not feed held rows or evaluation files to the builder.

* Use `--packet` with an array of JSON Lines requests, one meaningful section per line. For a PDF, optional `continuation` lists up to three consecutive physical pages after the first. Keep the whole agenda item in view. For an authenticated excerpt use `format` equal to `publisher`. The compiler checks the resident copy, indexed version and unique publisher hash marker. Offsets start in the whitespace-normalized content following the marker. The catalogue description and receipt cannot be quoted.
* Keep the same subject on subsequent requests. A changed source hash or a new subject reopens work. Set `gap` to a short description to revisit an undercovered section. Preserve the original ledger. Retire superseded IDs from the active input. A repeated question or an alias alone does not justify another answer record.
* Give the offline reader the complete local section and ask for one scoped relationship per distinct fact. Preserve audiences, dates, exceptions and the difference between discussion, approval and execution. Use the [proposed records](verification/answer-expansion/drafts.jsonl) as a schema example. The optional `amount_role` is the reviewed financial relationship checked at selection. Use an existing research part ID for a publisher excerpt. For a decision use its recorded ID. Every span must link to the relevant item. Review original PDFs visually, including the intervening pages of a discussion.
* Locate, blind-review, reconcile and compile as above. The builder checks every active span again. Already approved claims can reuse a uniquely aligned vote on the cited pages. A short conditional resolution requires the same numbered subject in the reviewed title, claim and original item. Search can follow a question through a cited event to that decision. It never displays the narrative as evidence. Separate authorities continue to handle contacts, tenders and structured permits.
* Use the same BGE cache across builds. Rebuilding the SQLite file rechecks eligibility and recompiles the joins. It does not repeat semantic review or re-embed unchanged search strings. Verify a second build against the first, including the digest and zero new vectors. A changed reviewed meaning needs a fresh independent review even if the original bytes did not change.

The Reader can select approved units and ordinary passages together. A passage still needs its own answer checks. A partial approved answer stays available if those checks find no answer. Combining with ordinary statements requires separately selected, non-overlapping material from the same service publication. The answer index remains optional.

### Optional local relevance verification

Leave both answer settings and `MUNICIPAL_ANSWER_VERIFIER_API` unset for ordinary Reader search. With the version 2 answer index and checksum configured, setting this third variable to a loopback Ollama API such as `http://127.0.0.1:11434/api/` enables one binary check on the first whole eligible record. Omitting this third setting preserves the earlier experimental selector. Preload `qwen3.8:27b-q4_K_M` with a 4096 token context. The verifier checks the pinned digest and shares the request deadline. A busy, unavailable or negative verifier returns to ordinary retrieval without answer-record boosts or supplements. A positive result establishes only one requested point. The existing 8B model handles complementary passages and sensitive financial or business scope. Never treat search examples as evidence.

### Optional reviewed questions

The ordinary Reader has no reviewed-question catalogue by default. With a catalogue, residents can browse “שאלות עם תשובה ומקור” from the home page or the resident menu. The existing search field filters subjects and wordings. Selecting a question or submitting an exact formulation opens a cited answer without inference or an AI search charge. Exact matching ignores whitespace differences and a final question mark. The server checks the edition, wording, specialist authority, restrictions and original sources again. Other submissions follow ordinary Reader search.

The [saved assessment](verification/reviewed-questions/results.json) found 68 irrelevant suggestions out of 75. Approximate suggestions are confined to an explicit local preview option. The release service never enables them. Neither a separate answer index nor a verifier model is needed.

#### Refresh against an approved edition

From `development/municipal_website` use the pinned requirements and the target edition's five matching specialist tables. Set `ed` to the absolute `site/resident` directory inside a complete, approved Reader package. The matching snapshot alone cannot authorize a trial or pending release. Keep the output outside Git and outside the release.

```sh
v=verification/reviewed-questions
private="$(mktemp -d)"
python -B "$v/refresh.py" "$ed" "$private/refresh"
python -B "$v/release_checks.py" "$ed" "$private/refresh/catalogue.json"
```

The [refresh](verification/reviewed-questions/refresh.py) reconstructs the committed reference from its original [source reviews](verification/reviewed-questions/source-reviews.jsonl) and [wording reviews](verification/reviewed-questions/reviews.jsonl). These were independent AI assessments without human sign-off. It preserves the original IDs, receipts, wording and evidence. It checks the municipality, registered originals, bytes, spans, visibility, dates, conflicts, restricted fields and research links before applying the existing question safeguards.

Inspect `validation.json` for every ID, its eligible wordings and the reasons for withholding others. Reuse unchanged evidence when all checks pass. A specialist veto or a restricted formulation stays withheld. Investigate missing, changed or conflicting evidence before reuse. If the content, meaning or binding changes, require a new independent source review and a separately reviewed reference update. Never retarget an old receipt. If the package or reference fails integrity checks, stop and resolve the inputs. If no answers survive, omit the feature. Only the refreshed `catalogue.json` is input to the [release builder](deployment/macos/RELEASE.md#optional-reviewed-questions).

#### Guarded local checks

The [preview](verification/reviewed-questions/preview.py) uses disposable state and blocks model calls, including ordinary generation. Use Node Playwright with Chromium. For the December 16 reference edition (`dae7102baaa51db49a329e19527894c47d91d7f479466d1aae03c8aab65da5e3`), run the following with the SHA-256 printed by the refresh in `sha`.

```sh
export rt="$(mktemp -d)"
python -B "$v/preview.py" "$ed" "$rt" 0 --accounts \
  --catalogue "$private/refresh/catalogue.json" --sha256 "$sha" >"$rt/server.log" 2>&1 &
preview_pid=$!
# Wait for ready.json and use its loopback URL
python -B "$v/checks.py" "$ed"
node "$v/browser.cjs"
kill "$preview_pid"
```

For the browser comparison, start a fresh preview and replace both catalogue arguments with `--ordinary` or `--local-suggestions`. The latter uses the full pinned reference and its local in-memory FTS table. The tests use December 16 fixtures and counts. For other editions, compare the refresh decisions against the changed sources before adapting the fixtures.

The [original importer](verification/reviewed-questions/prepare.py) is only for historical reproduction. It needs the earlier external review ledgers, frozen inventory and experimental answer database. None of those inputs are used by the refresh or release service.

For historical reproduction, keep the original `answer-enrichment/reviews.jsonl`, `answer-expansion/reviews.jsonl`, `answer-expansion/freeze.json` and `answer-expansion/answers.sqlite3` together. The importer checks their fingerprints and needs the full ledgers to reproduce exclusions. With `inputs` set to that directory and a fresh output path, verify the result with

```sh
python -B "$v/prepare.py" "$ed" "$rt/rebuilt.json" "$inputs"
cmp "$rt/rebuilt.json" "$v/catalogue.json"
```
