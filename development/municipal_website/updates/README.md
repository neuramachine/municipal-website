# Website Updates for Katzrin

Open **Open Website Updates.command** on this Mac. Keep that terminal open. The desk runs at http://127.0.0.1:32240 and resumes the saved comparison on launch. **Check for updates** checks the catalogue only. The default filter shows the most recent Collection run. Choose **All runs and backlog** to see older arrivals and unresolved records.

Use **Website differences** for actual changes. **Changes** lists citation and relationship dependencies. **Processing** separates archive metadata, eligibility for decision source review and register availability. **Preview** links to the retained and proposed Readers (32241 and 32242) and their Unified websites (32245 and 32246). Each local website uses its own Reader and edition. These anonymous previews disable accounts, notifications and answer generation. The managed website on 31990 stays separate. Stop the desk with Control-C to close both preview processes.

## Update Katzrin content manually

Open [the local Reader](http://127.0.0.1:31986/progress-timeline/), sign in as local administrator, and select **ניהול · עדכוני קצרין → Update Katzrin content**, or use the same button under **Resident updates** in the owner launcher. Keep the local desk open. Database writes, signing in, refreshing the page and opening an edition never start research. An in-progress request blocks a second update.

The button runs a fresh catalogue check. It checks new and changed originals, catalogue fields, saved readings and permissions against the last included edition. The first scan records the reading baseline. It cannot reconstruct earlier changes to reading data absent from that baseline. New originals may need private source admission. Missing permission, withdrawn material and unresolved replacements remain visible for review. Each new manual update takes up to two changed searchable PDFs and can use earlier references within the signed limit of 20 files. Other eligible changes remain queued for another manual update after approval. If a request stops without a final receipt, a later manual scan holds the affected deliveries and references and can select untouched documents. Saved partial readings remain private and earn no decision or publication credit. An interrupted handoff can reuse the completed job. A submitted research turn cannot be retried by clicking again.

Follow progress under [ניהול · עדכוני קצרין](http://127.0.0.1:31986/progress-timeline/?research=updates). Open **לפני** and **הצעה** to inspect the two versions on this Reader. Select **אישור מקומי** for local inclusion or **שחזור הגרסה הקודמת** to undo it. The approved questions appear under **שאלות שנבדקו במקורות** and in the homepage search for the signed-in administrator. One private pointer controls the Reader, reviewed search and knowledge receipts. New proposals have no effect on the included edition. Changes to permission or evidence can still invalidate a previous result. No decision admission, public release, schedule or notification is enabled.

New private local batches share an answer limit of two per incoming document across the delivery. The investigator may request one follow-up check after reading if a specific gap could change an answer. This uses the same search, page, turn and token budget. Additional pages require independent readings before they can support a claim. Earlier signed batches retain their original limits.

When a reviewer requests a narrower answer or researchers flag unfinished evidence, the editor can make one correction per affected answer and request one focused round of independent fact review within the same budget. A corrected answer must pass a fresh independent check. Unresolved items stay in the private record. When choosing between competing facts, reviewers must confirm every page they inspected, including supporting context. They can confirm a displayed group of pages together.

For private offline search, run `./resident-search.command --list`, then `./resident-search.command --exact 'SUBJECT · PROPERTY'` using a returned label. Direct lookup also works for included facts that carry reviewed lookup permission only. These return a complete `reviewed_lookup` packet with qualifications and citations. They never enter the vector index or model prompt. A duplicate subject and property returns `ambiguous`. The local installation uses the verified full evidence baseline and the offline-evidence-delivery receiver. `--index` updates the private vector cache. `--ask 'QUESTION'` uses local selection. Reopen after approval, rollback or a source change. A mismatched historical Reader release requires a compatible approved history. These commands leave the managed website and independent evaluation sets unchanged.

If only the presentation has changed, the command can stage a private export without installing it. It rechecks the approved source edition, reviewed records and page permissions before combining the historical and local evidence. A changed source or permission can still require a new review.

## Review content updates

Launch **Open Website Updates.command** to review or edit proposals. A plain link opens a read-only view. In **Content updates**, use **Collection inbox** for the latest completed Katzrin scan or **Simulation** for the separate historical exercise. Each has its own observation history, choices, editions and local search index under `runs/website-updates/content`. Neither workspace publishes anything.

1. Finish **Check for updates**, then refresh the inbox. Inspect new originals and changes to older ones. A missing research grant, changed permission or scan without native text stays on hold. An unchanged comparison needs no research.
2. Select eligible searchable PDFs. With the local standing approval, **Research and propose** checks the current scan, prepares and signs the selection, runs signed-in research and independent review, then leaves proposals pending. To inspect the exact scope first, choose **Prepare research**, open **Review selected originals** under **Research**, then choose **Start signed research**. Preparation alone sends no research requests. Keep the desk running. The limit of 20 PDFs includes earlier originals. A submitted request cannot be repeated.
3. Under **Review proposals**, expand a delivery, compare earlier entries, open the original pages and read the source review. **Select pending additions** includes supported additions and extensions only. Select any correction individually after inspecting the earlier entry and citations it would retire. Unsupported proposals and registered decisions stay outside these changes.
4. Choose **Update private preview**. Follow **Open Reader and ask in Hebrew** to browse, check citations or ask a question. The simulation uses ports 32314 and 32315. The inbox preview uses 32316 and 32317. An exact question opens the reviewed answer. For free text the local model can select up to two related entries. The Reader supplies their saved wording, qualifications and original pages. Related material may answer only part of a question. Local search covers permitted evidence in the private updates. Earlier site material remains browsable. Reload an old tab after changing editions.
5. To withdraw an entry, choose **Exclude from preview** and rebuild. **Earlier editions and rollback** restores a verified edition together with its search index if the original evidence and permissions still match.

In **Review proposals**, open **Subject coverage** to see what each investigation proposed. **Review this subject** jumps to its first card without selecting it. Even a complete set of overview fields can omit a requirement or a deadline. Check the cited pages and qualifications. A formal action goes to separate Decision Desk review. A referral cannot create or modify a registered decision.

**Research leads** shows the specialist titles the investigator chose. **Saved webpage** opens a retained local copy for inspection. A directory title or map feature is a lead. PDF studies cite enrolled originals. The investigator can request specialist coverage per subject during discovery. The two readers get the question and evidence independently. They may leave the question unanswered. The comparison records omissions for reassessment before the source audit.

Before signing, Website Updates checks the PDF against its digest and looks for redaction annotations or extracted words with no visible ink against their background. A selected file with a suspect page stops preparation. Remove that file from the selection and review it privately. Optional earlier leads with suspect pages stay out of the research request and appear in **Research** with their page numbers. This check cannot certify that a PDF is free of sensitive material.

The operator saves affected hashes and page numbers under `runs/website-updates/content/text-holds`. New private search exports omit the entire original's raw text. Reopening a previous export through `content_export.open_current` also hides those source entries, including passages that cross pages. A change to these holds invalidates an open search view. Existing archive bytes, historical articles and external copies remain separate. Use a newly reviewed original with a different hash after correction.

The local operator can give a single full subject delivery an explicit research question with `content_jobs.prepare_job(..., knowledge=True, complete=True, references=None, focus=['planning', 'geography'])`. Use the types in `municipal_research.stories.subject.SPECIAL`. This option reserves up to 120,000 additional tokens within the 900,000 ceiling in the signed plan. Ordinary discovery does not increase the budget.

To inspect multiple independently reviewed studies on the same simulation and scan, run `python -B subject_preview.py --studies JOB_PATH ...` in the document environment below. Open http://127.0.0.1:32325/ for the site or http://127.0.0.1:32324/ for the Reader. It checks source permissions and renders eligible additions in memory. A budget stop can leave completed, audited deliveries available for inspection only. No interrupted study enters the search export.

### Saved webpages and the private decision register

Use the local owner launcher and choose **Content updates → Simulation → Reviewed webpages** or **Private decision register**. Opening these views verifies existing results without new model calls. Expand a result to read its qualifications and cited archive sections or pages. Viewing a capture does not grant research permission.

For an authorized Katzrin web study, use the document environment below. Supply one to five exact, active hashes from the current private source edition. The owner reference records the authorization for these captures. Use the final numeric component of the returned path as JOB_ID.

```sh
python -B archived_research.py prepare SHA256 ... --owner-reference "reference to the local authorization"
python -B archived_research.py run JOB_ID
python -B archived_research.py verify JOB_ID
```

Two independent signed-in readers and a reviewer can use up to three turns and a 120,000-token stop. The study uses only the saved article body or authenticated text sections. Linked pages, inferred publication dates and claims of present validity remain outside the evidence. Dispatch and replay check the current edition, text, origin and dedicated private grants. A withdrawal marker at `runs/website-updates/web-rights/GRANT_HASH.revoked` blocks that grant. Keep the original receipts. Reopening a completed job replays it locally. A submitted model request cannot be repeated.

For formal actions use the [Decision Desk operator instructions](/Users/igor/Desktop/projects/DocSegmantation/development/municipal_intelligence_refresh/decision_pipeline/README.md). The private register and web studies remain separate from Reader publication, active search and the owner archive.

An eligible new or reclassified Collection original can enter the live inbox through a temporary source set. Preparation and dispatch both check the original, independent review receipt, current scan and permissions. A catalogue-only approval, withdrawn evidence, unresolved source change or scanned-only PDF remains on hold. No background run is scheduled.

## Private RAG export

Katzrin simulation only. The private Reader keeps its reviewed-answer fallback. The full Reader index and the smaller proposal search remain separate. The export is an additional read interface. It requires the Website Updates document environment (the DocSegmantation Python environment and its existing project paths). Building also uses Node with synchronous module hooks to run the Reader's own local panel projection. No model is involved.

Use the same import order as content_actions.py. The project environment supplies the authenticated renderer. The website environment supplies the geospatial packages.

```sh
cd "$HOME/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/updates"
root="$HOME/Desktop/projects/DocSegmantation"
project="$root/development/municipal_intelligence_refresh"
web="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv"
export PYTHONPATH="$project/decision_pipeline:$project:$root:$root/.venv/lib/python3.14/site-packages:$web/lib/python3.14/site-packages"
"$root/.venv/bin/python" -B
```

```python
from inputs import CITY
from content_export import open_current
import published_reading

with open_current() as view:
    token = (view.manifest['edition'], view.manifest['index'])
    # Full Reader items. The retained index contributes original passages only.
    counts = dict(view.db.execute("select kind,count(*) from items group by kind"))
    key = view.db.execute("select key from entries where kind='reading' limit 1").fetchone()[0]
    finding = view.get(key)
    screens = published_reading.published(view.reading, CITY)
    # Use published_reading.approved_reading(view.reading, CITY, selection) for screen quotes.
    view.guard()  # Immediately before returning a result, also on a cache hit.
```

Use one open context per active snapshot. On a guard failure discard results and reopen. Never fall back to an older database. A previous search hit is only a candidate. Check its active key, revision, dependencies and permissions before use. The managed Reader and plain path-based screen API retain their package checks. The in-process handle is specific to this verified export.

### Contract `katzrin-private-reader/1`

`content/simulation/current.json` pairs the immutable edition and its receipt with the SHA-256 of `exports/<export>/manifest.json`. The manifest pins the retained release, original index, projection code, panel evidence, optional review bundle and inventory. The builder checks the original index signature and every historical item, then reads back the joined inventory before the single pointer replacement. Restore uses the same path. Earlier folders are audit material. Do not open them as the current corpus.

| Interface | Contents |
| --- | --- |
| `items(kind,id,title,body,details)` | Read-only view using Reader item identities and original location metadata. Includes current answers and research, plus the full original-source passage inventory. No union of past answers. |
| `entries(key,kind,id,revision,origin,uses,dependencies,payload)` | Active membership. The key is `kind + ':' + id`. Split only on the first separator. The last three columns contain JSON. `view.get(key)` decodes them and joins source bodies, or returns `None` for inactive keys. |
| `changes(key,status,before,after,revalidate)` | New, changed, unchanged, withdrawn or superseded, in lowercase. Before and after are revision digests or null. Invalidate on a changed digest, absent key or revalidation flag. That flag follows both previous and current dependency edges transitively. |
| `view.manifest` | `compared_to` identifies the retained baseline or the exact predecessor export. If a consumer skipped versions, reconcile all active keys and revisions. `replacements` and `retirements` record explicit supersession. A newer date alone never retires anything. |
| `view.reading` | Approved screen reader input. Panel keys are `panel:official:…`, `panel:finance:…` and `panel:insight:…` in entries. Drop only `panel:` for screen requests. `payload.fields[n]` preserves heading, text and sources. Screen selections are one-based. |

Treat provenance and permissions independently. The private flags are `index`, `attributed`, `evidence`, `local_reviewed_quote`, `publication` and `external_model`. A true flag is subject to the original document, page, workspace and runtime checks. Nothing here permits publication or remote inference.

- `historical_referenced` retains website language and registered references. `historical_unlinked` has no resolved archive link in the full research index. It may still contain a URL or navigation reference. Both are attributed website information. Neither establishes independent verification. `registered_relationship` preserves the original timeline links and topic assignments.
- `original_index` identifies original passage candidates. Verify the actual locator and source eligibility before citing them. `catalogue` carries version and approved citation mappings. `private_website` identifies new display rows. `reviewed_conclusion` records an approved card, its exact support, date role and limitations. A card is never original evidence.
- `reviewed_original` covers `fact` and `reading`. Use `payload.finding.quotation` with its evidence units and qualifications for a fact. A finding can be eligible without a visible card. For readings use the complete ordered `payload.source.passages` with their context and review restrictions. Keep headings, units, row labels and populations together. The raw review reasons are not municipal evidence.
- A reading's stable position is a digest of the PDF hash, physical page and optional section identity. The reviewed source includes the image hash, renderer, access, grant, original anchors and literal passages. Optional `source.context` is a list of independently reviewed objects with nonempty zero-based `passages` indices. Researchers can supply units, populations, totals, exclusions, periods, conditions, alternatives, relationships, amendments and uncertainty there. Omitted interpretations remain unknown. The source digest covers all annotations. Existing reviews have no inferred annotations.

Only a local operator can bind an independently reviewed bundle. Use the blinded review and adjudication format from `offline_search.search.approved` and supply the complete intended set. Keep source excerpts in `passages` and review interpretations in `context`. Only the excerpts are literal quotes.

Preview the bundle using `content_export.stage(pointer, review=dict(path=absolute_path, sha=external_pin, edition=pointer["edition"]))`. Inspect the proposed revision with `open_current(staged=key)`. Use `withdraw=[review_digest, ...]` to test withdrawal. Withdrawing a reading also excludes the same transcription when annotations change. Staging leaves the active edition untouched. Replacing the active private inventory is a separate local operator action through `content_export.install(expected_edition, review=spec)`. Publication and retrieval ranking are outside this contract.

### Private cross-document review

Both preparation paths look for earlier citations and other unchanged, enrolled, searchable originals eligible for the Reader. A complete publisher title contained in another title can suggest a lead. The optional wider search also compares native text, including PDFs without publisher titles. Every document and physical page in the selection keeps its handle even when the survey shortens an excerpt. Researchers decide which originals to open and what changed. Suggestions become available with the delivery that prompted them. Earlier completed deliveries in the same review are also available.

The operator equivalent is `content_jobs.prepare(home, selection, version, edition, knowledge=True, references=None)`. Pass a list of full SHA-256 strings in `references` to choose an explicit pool instead, or `()` to omit additional references. Use the current scan and edition. A study includes at most 20 PDFs across deliveries and references. References cannot increase the page, time, assignment or token allowance. The Mac signature, single dispatch, original-page review and offline replay still apply.

Each investigator receives the same Hebrew images in a fresh session. With this option they can also return independent findings. Matching is by meaning. Differences in quoted support, disputed facts and single-reader proposals require visual adjudication. Each reviewed topic keeps separate evidence and editorial outcomes. An unplaced story may have a supported finding. The index still requires active original permissions. Never pass the provisional readings or adjudicator commentary to answer generation.

If the latest request expired without a signature or any dispatch, the operator can repeat preparation once with `expired=previous_job_path`. The original selection, edition, source records, worker, model registration and limits must match. This preserves the first request and produces a new identity for the Mac to sign. A started or revoked job is ineligible.

After a managed **Simulation** research job finishes its independent review, Website Updates automatically stages the findings against the paired private Reader. The owner status response includes `progress[].handoff`. Its candidate key and counts describe the whole proposed export at that time. The job keeps the same receipt in `handoff.json`. This step leaves the active Reader and search index unchanged. It never runs on the live inbox.

If staging stops, the completed research remains available. Use the following offline command in the document environment above to recover or refresh the candidate after a source scan. It collects completed simulation studies and retains active study permissions and exclusions. It never resubmits research. Check the full current pointer again if the edition changes.

```python
from inputs import read
import content_jobs, content_export

home = content_jobs.folder("simulation")
pointer = read(home / "current.json")
key = content_export.stage_updates(pointer)
with content_export.open_current(staged=key) as view:
    print(key, view.manifest["changes"], view.manifest["held_findings"])
    keys = [k for k, in view.db.execute("SELECT key FROM entries WHERE kind='finding'")]
    packet = view.context(keys[0]) if keys else None
    view.guard()
```

For an isolated signed study, pass `job=job_path` to `stage_updates` locally. The path must identify a completed simulation review. An interrupted submission cannot contribute findings. To extend an unactivated candidate, pass `base=key` explicitly. Its predecessor, review policy and Reader must still match. A candidate contributes only the requested studies. The builder rechecks the evidence and source permissions.

For an unplaced original authorized for private indexing, use `stage_updates(pointer, job=job_path, index_only=[sha256])`. This binds inclusion to the exact review and source grant. Restrictions, withdrawn originals and retired pages still apply. No Reader placement, model use or publication permission follows. Web requests cannot supply paths, extra grants or prior candidates.

Withdraw a specific finding with `stage_updates(pointer, base=key, job=job_path, exclude=ids)` using its signed finding ID. Exact copies stay withdrawn. A differing version under the same index key requires review. The builder withholds competing versions and their links while retaining independent entries. Inspect `held_findings`, `held_links` and the change set before using the candidate. The lower-level `content_export.stage(pointer)` keeps the active study set only. Its explicit `studies` argument still replaces the full list.

- `update_link` connects a proposal to the earlier event or question the investigators selected. It is navigation only. Its endpoints retain their own evidence.
- `finding` records a reviewed statement with its own context, entities, dates and their roles, quantities, conditions, limits and precise quotes. Local page handles resolve through `payload.pages` to the authorized document, page, renderer, image hash and source grant. `finding_link` connects two cited pages through the reviewed meaning and scope of a relationship. Neither record authorizes model access or silently changes earlier history.
- `view.context(key)` follows explicit dependencies and recorded decisions. Each entry retains its own revision and uses. `referenced_by` lists exact incoming card or relationship keys. A checked fact also returns its directly approved cards in `entries`, with all their supporting passages. Read each card's own date, role and limitations. Never assign these to another interpretation of the same passage. `related_readings` lists separately reviewed sections of matching page images. They provide context and do not establish every claim on a page.
- `related_findings` gives additional reviewed claims on the same document, physical page and rendered image. Each has its own supporting pages and limits. In a change relationship, `from_page` is the original and `to_page` is the update acting on it. Read the effect and scope before using the relationship. Other claims on co-cited pages are not followed recursively.
- `view.impact(before, after)` takes two verified source observations. It lists exact changes and dependent keys for review or withholding. Pass unchanged Reader originals using `references=earlier` to list possible earlier material under `possible_updates`. Those leads never retire an entry. The operation never starts research, changes an edition or chooses a factual interpretation.

### Standing approval on this Mac

The operator has enabled standing approval for on-demand private Katzrin update batches. **Resident updates** uses signed-in Astra Medium for the whole investigation, including editing and independent checks. Other update workflows retain their signed-in Sol Low profile. Each new selection has its own permission, expiry, workspace and exact budget. Check the local account and the prepared source list before dispatch. Standing approval excludes publication, register admission, scheduled execution, a paid API fallback, another municipality and retries of uncertain submissions. An HTTP failure after submission can leave usage unknown. In that case the totals count only completed responses.

Website Updates checks the registered account before starting the worker. A reported usage limit leaves the job signed and unsent until its original expiry. A positive check does not guarantee service availability. During an open turn, Codex can report that it is reconnecting. The worker waits through at most two such notices on the same thread and turn before any output or usage. A bare HTTP 429 on that stream is eligible only when Codex explicitly reports that it is reconnecting. A stated limit, a server wait instruction or a final error still stops the job. The application never sends a second request for the assignment.

The local operator stores a separate device-bound key under `~/.codex/municipal-research/updates`. Signing uses no password file and disallows interactive authentication. Normal Mac login after reboot is still required. The old person-present key and its historical records remain separate. Only the local operator can enable this policy. Protect the macOS account because an eligible job can now be signed from that account without another confirmation.

To disable new standing approvals and block unstarted standing jobs, move `standing.json` out of that directory. Keep the signing records, public key and historical device material intact. For immediate revocation of an individual running job use its existing operator closure mechanism in that job's signing directory. A disabled policy does not erase any prior work. Enabling on this Mac uses `story_approval.enable(content_jobs.settings(content_jobs.folder("simulation"))["registration"])` from the document environment. Other installations retain the manual signing flow by default.

## What the scan trusts

- Authority 4100 binds Collection `Katzrin`, the pilot and Reader `municipality-katzrin`, and the optional Decision Desk key resolved by its own authority mapping. No call enables that scope.
- The pinned local package is `~/.codex/worktrees/reader-native-1219/verified-live`. Its internal release name is `reader-bridge-a35d6010d1`. The running public edition is unverified. The checks reuse Weekly Release inspection without modifying its state. No release or schedule action is available.
- The scan pins committed, read-only views of the owner databases under `~/Desktop/projects/DocSegmantation`. A concurrent commit triggers a fresh comparison of the Katzrin inventory, authority and holds. A changed input or baseline stops processing. The private observation history, scan attempts, immutable baseline, indexed candidates and preview caches live in `runs/website-updates`. There is no automatic rebase or deletion. A failed build leaves the prior candidate intact. Repeat the check to resume.
- A proposed metadata change requires an identical approved original, matching archive readback and proposal digests, the stored operator merge, an independent source review and supported page locators. Existing custom wording and conflicting dates require review. A Collection approval covers the archive only. A topic or role code can locate a document without adding factual text to its passages.
- Research records retain stable IDs, page text, citation links and row order. Only changed catalogue titles require new lexical terms and vectors. The local Ollama service on 11434 must provide the exact BGE-M3 digest in the retained research settings when new vectors are needed. There is no remote fallback. The official web companion and reviewed search metadata are bound to the candidate signature after checking unchanged content.
- For example, search **שינויים בסמכות מהנדס** in the Reader document archive. Filter from and to 2023-02-05. The candidate PDF appears with the reviewed short title. Other documents can match the same query.

## Decision briefs and comparisons

Edit the reviewed Katzrin entries in `development/municipal_website/data/decision-briefs.json` and use **Check for updates**. The scan prepares the briefs with the existing resident content validator, even if the archive is unchanged. Check **Website differences** for additions, changed wording, withdrawals and briefs withheld when a dependency no longer validates. Input hashes and possible downstream effects alone do not count as edits.

The retained release and the Phase 3 private package in `runs/website-updates/editorial-baseline` remain read-only. The first comparison scan requires the exact migrated authoring, the retained data and the verified brief revisions in `runs/reader-briefs-1223/verification.json`. It pins a separate `comparison-baseline`. Each new candidate packages its own validated `site/resident/content.json` and Python validators. A missing or invalid package fails verification. Both previews are private and cannot be installed.

The `comparisons` section separates decision steps, ordered chains, comparison groups, related references and unresolved conflicts. Use existing IDs for wording edits. The backend checks each reviewed decision against its wording, date role, review, supporting passage and original. Chain membership and order, group sources and related links have separate review bindings. Changing these dependencies requires renewed verification before updating the binding with the corresponding function in `deployment/macos/decision_comparisons.py`. Never refresh a binding just to clear a hold. Withdrawing warning text does not resolve a conflict. Keep its register identity in `conflicts` so the original decision stays qualified. **Website differences** shows the affected IDs, both wordings, sources and local previews. Restore the prior authoring and repeat the check to reuse a verified edition.

## New document admission

Processing shows the reason for each hold. Open a document there or use a local link ending in `/#doc-…`. Inspect Collection PDF opens the exact archived bytes for a reviewable record. Its page links point to the same bytes. The underlying signed claims, corrections and reasons remain in Collection. The desk reuses independent AI reviews. An archive merge, an AI judgment and a website approval have distinct scopes.

| Capability | Evidence required |
| --- | --- |
| Private inspection | A verifiable, unrestricted Collection PDF with matching publisher and hash. A visible-content hold still permits this local check. |
| Proposed listing | A matching real merge, resolved municipal review, intact local original, public publisher capture, an exact historical match or an explicit private approval, and separate local selection |
| Original viewer | The listed PDF must match the publisher, archive, approved digest, verified pages and candidate register. Viewing is separate from research access. |
| Metadata search | Resolved claims with page evidence for title, role, date and included topics. A reporting year stays a year. Issued and meeting dates support the date filter. Discovery uses identity, so an old date never hides a new arrival from the scan. |
| Native or excerpt search | No new permission. This workflow writes empty page slots and excludes these originals from native text indexing. |
| Passage retrieval and generated answers | No new permission. No passage, factual lookup, vector or answer citation is created. Generation is disabled in both previews. |
| Subsequent semantic processing | A Collection grant may permit further source review. Extraction still requires independent evidence and its own authorization. |
| Publication | Disabled. The retained release and protected publication references remain unchanged. |

### Owner workflow

Open **Open Website Updates.command** from the local Mac account. Direct browser links are read-only without the key from that launcher. Each server start rotates the private key. The browser removes it from the URL and keeps it in that tab's session. This is a local account boundary. Anyone with access to the same account can use that key. Reviewer names are self-declared.

1. In **Processing**, select **Needs owner approval**. Inspect the original, publisher and source version, field evidence, and any visible-content observations. A scheduled meeting is not proof it took place. A proposal alone cannot establish an approved decision.
2. **Queue for review** records a pending request locally. It sends nothing. Hold uncertain cases and reject inappropriate ones. Reopening returns a local decision to review. An unresolved source or sensitivity block cannot be overridden here.
3. Supply a reviewer and reason. Confirm each permission and the evidence check, then **Approve source**. The private Reader needs all three permissions to display a working catalogue result. If any permission is missing, keep the document outside the proposal. Check all pages for sensitive information if no prior review exists. Refer new semantic questions for independent source review and adjudicate disagreements before deciding. The stored exposure observations for run 270 are independent AI reviews, separate from owner authorization.
4. Select **Include in private proposal** to rebuild. **Remove from proposal** retains the approval. **Revoke approval** withdraws it and removes the entry. A failed scan preserves the last verified package. The prior preview can stay online only while its access checks still pass. Removal and revocation stop it before rebuilding. **Check for updates** resumes from the last recorded decision.

The historical `source-approvals.json` beside the checkout is read-only. Its 1,717 ID and hash pairs match a prior approved release inventory. The data release and dual-site guides require verified publisher versions and reviewed evidence. A Collection merge supplies evidence for qualification. It cannot grant website permissions or authorize publication. A derivative or shared publisher URL cannot authorize replacement of another source.

Private decisions are appended to `reviews` in `updates.sqlite3` with a revision, timestamp, reviewer, method, reason, permission scope and the source packet. A fresh scan verifies the evidence before accepting an action. Changes to this document, its publisher, review, merge or restrictions invalidate the affected selection. A later return to the old evidence does not restore it. Unrelated grants have independent bindings. New uncited originals stay outside the timeline. Private preview resources use the existing edition validators without changing editorial files. No scheduler runs.

The candidate manifest binds each new ID to the approved metadata, SHA-256, URL, page numbers, review and receipt digests and permissions. The matching scan includes the evidence locators, relationships and review history. A new processor should read these together and honor its own gate. Search coverage counts the catalogue and the separately registered web pages. The number of searchable evidence sources can stay fixed when the catalogue grows.

## Local commands

From this directory, using the website Python environment, run the following commands as needed.

```sh
PY="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python"
"$PY" -B server.py
```

In a separate terminal the checks use the same interpreter and the globally installed Playwright browsers.

```sh
PY="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python"
"$PY" -B -m unittest test_updates test_admission test_review test_editorial test_comparisons
"$PY" -B check_review.py
NODE_PATH="$(npm root -g)" node check.cjs "$(mktemp -d)"
NODE_PATH="$(npm root -g)" node check_unified.cjs "$(mktemp -d)"
"$PY" -B verify_rollback.py "$(mktemp -d)"
"$PY" -B verify_comparisons.py "$(mktemp -d)"
```

`workflow.py` runs a one-shot scan without opening a browser. Its optional `--merged-item ID` entry point first checks for a completed Katzrin merge and matching archive bytes. No hook is installed. A running UI refreshes on its own next check.

Future processors can consume the normalized rows and stored relationships in `workflow.plan`. Metadata corrections and catalogue additions have separate outputs. `register_inputs` reads stable IDs and content hashes for active, completed register rows without open blocking issues. `decision_processor` keeps exact document and hash matches pending. Use the private decision intake below for a separately selected, verified transfer. Hebrew candidates, contextual material, source-review eligibility and register membership cannot authorize that import.


After a repeat scan, `"$PY" -B verify_admission.py` checks both editions through the four live local previews, source downloads and metadata-only restrictions. With the twelve authorized run 270 originals selected and ports 32247 and 32248 free, `"$PY" -B check_review.py --revoke-copy` tests revocation and an actual Reader rebuild in a disposable copy. The default browser review test uses synthetic records. Run the rollback check separately from revocation. It uses the same two temporary ports and a copy of the proposal to verify a single lot 511 wording change, restart, exact rollback and withholding.

## Isolated regression replay

The replay uses one unlinked historical PDF already approved for the retained website. It checks the original against the private approval inventory, retained catalogue and publisher, removes it from a scratch copy, then restores it through the same planner, builder and viewer permission checks. It reuses the retained catalogue wording and date. It never issues a new approval. The replay and all local updates are preview-only. Private builds use a fixed archive member timestamp so repeated builds of the same inputs can be compared by manifest digest.

Use a new private directory for a fresh replay. Keep the optional test Readers on 32243 and 32244 open only for verification. Stop them with Control-C. The normal desk on 32240 must also be running for the browser and inventory checks. The optional replay compares the historical selection independently from the normal run 270 proposal.

```sh
DEMO="$HOME/Desktop/projects/DocSegmantation/runs/website-updates/replay-$(date +%Y%m%d-%H%M%S)"
"$PY" -B replay.py "$DEMO"
"$PY" -B replay.py "$DEMO" --serve
```

In a second terminal set the same `DEMO` and `PY` values.

```sh
NODE_PATH="$(npm root -g)" node check.cjs "$DEMO/screens" "$DEMO/result.json"
"$PY" -B verify_admission.py "$DEMO" > "$DEMO/verification.json"
```

## Private decision intake

Work in this directory. Use the owner's local account and keep drafts and review evidence in a private directory outside the resident site. This workflow accepts one selected Decision Desk transfer per Updates ledger. Never change the export, move it out of its originating workspace or repoint the ledger to a different file.

1. Obtain explicit owner authorization for private inspection of the named export, document ID and publisher SHA-256. Verify those identifiers independently. The source PDF must already be eligible for archive inspection. Its website citation must have its own current approval before inclusion. No decision approval extends the document's existing rights.
2. Set `file` to the absolute path of the original `exports/<sha256>.json`, `doc` and `sha` to the expected archive ID and original PDF digest, and `reviewer` and `reason` to the operator and approval reference. Only after that authorization, run the following commands.

```sh
umask 077
PY="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python"
"$PY" -B decision_import.py inspect --file "$file" --doc "$doc" --sha "$sha" \
  --reviewer "$reviewer" --reason "$reason" --authorize-private-inspection
"$PY" -B decision_import.py identities
```

3. Open **Open Website Updates.command**, then **Check for updates**. In **Processing**, check the register facts against the original physical pages. The importer invokes the originating Desk's read-only validator for `decision-desk.verified-source.v1`. It checks the exact bytes again before finishing a build. The export's six denied uses stay false. The website stores a separate approval for independently prepared content. Any question about the owner's authority to grant this use must be settled before approval.
4. Prepare one draft per decision. Save a JSON object containing `identity` copied exactly from the matching identities entry and `copy` with these fields.

| Fields | Required content |
| --- | --- |
| title, summary, authority, role, outcome, date_role, source_title | Reviewed Hebrew strings grounded in original-language evidence or independently verified source references. Never treat translated English proof as a Hebrew quotation. |
| conditions, qualifications, uncertainty | Arrays of material phrases included verbatim in the summary. Use empty arrays only where none apply. |
| identity_resolution | An established resident ID for a confirmed historical match, or `distinct` after checking all matches. Existing decisions keep their identity and wording. |
| issue, new_issue | An existing issue ID and null, or null and null to await placement. A separately approved new issue requires a new `katzrin/…` ID and an object with title, status, why, affected and gap. |
| relationship | null. Hold uncertain relationships, competing versions, unmapped derivatives, unverified processing histories, corrections to the underlying register, withdrawals and supersessions for reconciliation. This intake never creates a relationship or updates a historical decision automatically. |

5. Run `"$PY" -B decision_import.py binding "$draft"`. Preserve the returned identity and copy, including issue_revision. Have an independent reviewer check the evidence, action, dates, limitations, Hebrew meaning, duplicate decision and placement. Record the independent judgment before comparing it with the draft. Resolve disagreements against the source. Keep the review artifact and its SHA-256. For the confirmed version, move the returned binding into a `review` object alongside identity and copy. Include distinct `author` and `independent` identifiers, `result` equal to `confirmed`, `method` equal to `independent_ai` or `independent_human`, `source_checked` true and `evidence_sha256` for the saved review. Include `new_issue_approved` true only with a separate approval of that issue. The operator attests to this review. An artifact digest by itself cannot establish the reviewer's independence.
6. Run `"$PY" -B decision_import.py prepare "$packet" --evidence "$evidence"` with the packet and independent review paths. Check for updates again. With separate owner authorization for that exact revision, use **Processing** to confirm the evidence and each permission, record the reviewer and reason, and select **Approve private use**. **Include decision** is a separate action. Check **Website differences** and open both private previews. The first build needs the configured local BGE-M3 encoder. Only the reviewed decision, milestone and any approved new issue enter research search. No new source passages, answers, notifications or publication are enabled.
7. Prepare and approve wording changes separately. **Withdraw decision** removes an inclusion while preserving approval. For rollback, prepare the exact earlier packet again if needed and include it while its grant and dependencies remain current. **Revoke approval** invalidates all grants for that register decision. A changed source, missing verification or revoked grant blocks stale previews. Run a check to remove invalid selections from the displayed proposal. Never serve an old candidate folder directly.

### Recovering a rejected attempt

The read-only Desk adapter `decision_history.py` runs the ordinary current transfer validation first. It checks the source selection log from the originating Desk. An original selection needs no predecessor proof. A successor may enter normal editorial preparation only when the complete log contains exactly the original and its direct successor, for the same original, municipality and source registries.

Keep the old workspace, physical pages, packets, rejected submission, blocking issues and selection log intact. The supported recovery is a released extraction assignment with a recorded rejection, an unresolved blocker and a completed retirement by Desk sync after a processing contract or archive evidence change. A separate successor selection must name the original workspace, receive fresh processing authorization and pass current verification. Explicit revocations, active work, outstanding reservations, sealed outcomes (including zero decisions), missing evidence, links, changed editions and longer histories require reconciliation. An empty revision field or an operator note cannot establish eligibility.

**Processing** explains the result and shows the predecessor binding. A successful check grants no website rights. Apply all of the inspection, editorial review, issue assignment and approval steps above. Each approval binds the read-only proof. A disappearing or changed predecessor invalidates the prepared revision and stops stale previews. Preserve the original audit trail and investigate the discrepancy.

### Synthetic verification only

The normal importer suite provisions synthetic ordinary and recovery cases in `runs/website-updates/phase6c0/desks` using the DocSegmantation virtual environment. This keeps Desk dependencies and page rendering in the Desk environment. Provisioning is keyed to the active processing contract and renderer. Every consumption still requires live Desk validation. The reviewed two-page case covers legacy evidence review 2 with fresh authorization. The two current cases exercise review 3 with two and 52 decisions. The old 5C.3 exports remain negative controls. Keep historical workspaces intact. For repeat runs, set `WEBSITE_FIXTURE_RUN` to the same fresh alphanumeric name in both test terminals. The variable is confined to this harness. It refuses to initialize over an existing ledger. The ordinary importer rejects synthetic exports. With ports 32250–32256 free, use `verify_decisions.py init`, then `verify_decisions.py serve` with the interpreter above. Run `check_decisions.py A B C D E F`, then `verify_decisions.py fault` and `check_decisions.py G H2 H`. H2 restores the earlier eligible pair. H restores the original proposal. Stop the fixture server after verification.

For recovery use a fresh run name starting with `recovery`. The same provisioning step creates the successor through the normal Desk workflow. Keep the fixture private and run one verification at a time.

## Registered actions in a local Reader

Use this on-demand path for reviewed Katzrin meeting actions. A source with partial
coverage stays partial. It cannot earn whole-document certification here. The ordinary
website scan, blind research qualification and production remain separate.

Prepare an owner-only case directory and one private subdirectory per question.
Use `registered_brief.plan(register, folder, question, case)` in Decision Desk to
preview the exact inputs. With a current signed-in permit for that plan,
`registered_brief.execute(plan, permit)` records an author, a blind source check
and a resolution of differences. The permit is a private Desk permit for the
supervised question. It cannot launch a Municipal Research job. A hold has no route.

Place the authorized originals in the case as `<sha256>.pdf`. Bind each entry in
`permissions.json` to the canonical case, authority 4100, owner reference, parent
release digest, live register digest and exact reviewed brief digest. Use only the
approved rights in `municipal_research.registered_actions.RIGHTS`. Keep publication
false. Local answers also require the separate `local_answer` permission. A revoked
permission or changed input invalidates the preview. Keep these files at mode 0600.

Run from this directory with the Decision Desk interpreter and its PDF library.
Include the website environment after those packages for the Reader dependencies.
Use a new case when the inputs change. The examples assume the environment
variables below point at the two checkouts and the selected inputs.

```sh
umask 077
export PYTHONDONTWRITEBYTECODE=1
refresh="$docs/development/municipal_intelligence_refresh"
py="$docs/.venv/bin/python"
export PYTHONPATH="$refresh/decision_pipeline:$refresh:$docs:$docs/.venv/lib/python3.14/site-packages:$website_venv/lib/python3.14/site-packages"
"$py" registered_preview.py build "$case" "$parent" "$brief_name"
"$py" registered_preview.py verify "$case" "$parent"
# Start each command in its own terminal.
"$py" registered_preview.py actions-before "$case" "$parent"
"$py" registered_preview.py actions-after "$case" "$parent"
MUNICIPAL_OLLAMA_API=http://127.0.0.1:31984/api/ MUNICIPAL_KEEP_ENCODER_LOADED=1 \
  "$py" registered_answers.py "$case" "$parent" "$question"
```

The build accepts several brief directory names. It validates the registered actions
and independent reviews, imports them into the private Municipal Research ledger,
and pairs the proposed timeline with a private retrieval index. The Reader runs on
32286 and 32287 and Unified runs on 32288 and 32289. Only the proposed timeline
changes. The approved catalogue, historical citation versions and frontend assets
remain in place. There is no external map access in this mode.

The same commands accept private reviewed document briefs alongside registered
actions. A document needs its own independent reading, issued date and source
grant. It cannot authorize a decision. For this pair use `sources-before` and
`sources-after` on Reader ports 32290 and 32291 and Unified ports 32292 and 32293.

New previews include the reviewed limitations in each saved answer and its cited
text. Older previews reproduce their original wording. To reuse sealed reviews
in a new private edition, use a child case with a `review-case.json` containing the
canonical parent case path in `case` and the digest of its grants in `permissions`.
Each child grant must bind its previous grant digest in `prior`, retain the same
uses and identify the new case and exact reviewed brief. Changing or withdrawing
the parent grant invalidates the dependent preview. Only one level is supported.

The local command returns complete Hebrew answers and their limitations. An exact
saved question needs no generation. For other wording the managed encoder ranks
the cards and the local model selects references. Cards in the same independently
reviewed issue may accompany a match as `related context`. Each retains its own
date role and citations. An empty selection returns no cards. Query matches
remain private drafts. The command leaves public search and the managed Reader
unchanged.

## Private research exercise

Open **Open Synthetic Research.command** to start or reopen the isolated Website Updates desk on port 32260. Ports 32261 and 32262 serve the unchanged Unified interface with a small synthetic data provider. The exercise has its own key and database under `runs/website-updates/phase6b/local`. Its controls are unavailable in ordinary Website Updates. The provider supports the saved question, its timeline and cited PDFs. Deep investigation, live search, generated answers, external lookups, accounts and publication are outside this exercise.

On a fresh workspace, add the historical report in **Changes**. Run the scripted investigation in **Processing** and inspect the original pages and review stages. In **Website differences**, simulate editorial approval, include the exact revision and build the pair. **Preview** opens both editions and retrieves the original evidence. Withdrawing the report blocks the proposed pair. Restore the retained pair to end the exercise. Reopening the launcher preserves this state.

The coordinator lives in `development/municipal_intelligence_refresh/municipal_research` in DocSegmantation. The original Cedar role templates and schema are isolated in `cedar/contracts.py`. The local worker is a simulation using fixed responses to known images. No live worker selector exists. The two selected synthetic Decision Desk histories supply private dependency digests only. The reviewed decision used in the exercise is a separate fixture. The lookup uses an edition-bound SQLite full-text routing table and typed facts. Only reopened physical spans may be returned as original evidence.

Run the following commands from this directory using the Python environment selected by the launcher. Use a fresh numbered workspace for each browser run. The browser script exercises withdrawal and rollback. Leave the verification process running in a separate terminal until the script exits, then stop it with Control-C.

```sh
PY="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python"
"$PY" -B -m unittest -v test_research
"$PY" -B research_local.py --workspace verify101 --port 32270
```

```sh
export NODE_PATH="$(npm root -g)"
node check_research.cjs "$HOME/Desktop/projects/DocSegmantation/runs/website-updates/phase6b/verify101" desktop
```

For WebKit use another fresh workspace in both commands and replace `desktop` with `phone`.


### General investigation and transport fixture

Use the same Python and Node environments as above. The commands below reopen the saved private exercise. The second terminal checks both editions in desktop Chromium and phone WebKit, including original PDF and image hashes. Add `cedar` to the browser command to check the saved Cedar pair as well.

```sh
"$PY" -B -m unittest -v test_investigation
"$PY" -B verify_investigation.py serve --example preserved6c0
```

```sh
node check_investigation.cjs "$HOME/Desktop/projects/DocSegmantation/runs/website-updates/phase6b1/preserved6c0"
```

The runner uses only invented Hebrew originals from `phase6b1/inputs`. On a fresh installation, create these once with `verify_investigation.py inputs`. Run `verify_investigation.py run --example NAME` with a new alphanumeric name for a separate workspace. Use the same name for the server and browser path. Ports 32271 and 32272 show the blind and incremental editions. The runner simulates both reviews and inclusion. Each simulated turn records 100 placeholder tokens. The exercise requires macOS sandbox-exec.

For integration, use a private workspace containing hash-named PDF copies, an explicit per-hash permissions.json and a Katzrin snapshot. See `municipal_research/fixtures/transit.py` for the input shape. The operator controls enrolment, excluded source families, the neutral objective and the cutoff. No automatic archive access, Desk write, resident publication or scheduler is connected. `ledger.observe` records a snapshot without dispatch. `ledger.plan` accepts A, B with a sealed parent, or target with specific object keys. `coordinator.run` processes one job. `ledger.control` accepts pause, resume and cancel. Resume by running the same job. A submitted request without a receipt needs reconciliation. Never resubmit it automatically.

The private research.sqlite3 retains contracts, assignments, results, usage, review decisions and revision history. Each edition has a timeline and knowledge.sqlite3. The latter contains exact routing text, pending encoder inputs and reviewed evidence. Search and image coverage are separate. After extraction the coordinator can request a joint review across groups. Any one complete relationship must fit in eight original pages. Oversized requests remain unresolved. A source that permits page excerpts alone cannot back a full-PDF preview. Genuine dispatch requires the separate case-specific permit and live preflight described below.


### Phase 6C.0 offline readiness

Run the following from Website Updates with the same Python and Node environments. Keep the server open in its own terminal. Use a fresh alphanumeric `--example` name on both run and serve for a new isolated copy. The saved `readiness` example already exists. Each edition includes source hashes, judgments, a typed retrieval packet and a private knowledge database. The third notice tests confirmation only in the invented example.

```sh
"$PY" -B -m unittest discover -v
"$PY" -B verify_readiness.py serve
```

```sh
node check_investigation.cjs "$HOME/Desktop/projects/DocSegmantation/runs/website-updates/phase6c0/readiness"
```

The existing question `clinic-bus` and event `annual-payment` have independent parent IDs. Before simulated editorial and inclusion approval, `research_editions.propose` binds the selected revision, parent edition, prior row digests, actions, cited pages, proposed revision digests and reasons. Old approvals stay in the ledger. Any conflicting, ambiguous or stale selection blocks activation. Withdrawal of a reviewed claim requires an explicit list of retired claims and a coordinated review of every affected destination. The website and its private evidence index move through one pointer. The current integration targets the timeline, saved questions and associated menu entries. Complex external dependents and decision-owned events require separate review.

### Progressive investigation and synthetic replay

Use `ledger.plan(..., investigation=True)` for agent-led research, with mode B and the sealed revision for an arrival. `qualification.plan` selects the same workflow for paired qualification. Neither creates an execution grant. Keep the same contract, source permissions and operator-approved profile throughout the pair.

Follow-up requests can search and select evidence. Their outcomes guide discovery only. Recall uses independently checked English. A join reopens selected originals within the image limit. Screened-only pages have no verified reading. Gap resolution checks the earlier question after both reconstructions have been saved. The review distinguishes the investigation cutoff from a date printed in the document.

Run `python -B -m unittest test_progressive test_agent_research test_research_regions test_investigation test_research_readiness test_research` with the project environment. These checks use temporary copies. The retained exercise at `runs/website-updates/phase6c3` uses scripted replies. Use `verify_progressive.py serve` to reopen it on loopback ports 32284 and 32285, then `node check_agent_research.cjs "$HOME/Desktop/projects/DocSegmantation/runs/website-updates/phase6c3" --incremental`. Only use `verify_progressive.py prepare` for a fresh workspace. This fixture checks review mechanics, stable question IDs, updated claim references and reused encoder inputs. It cannot establish genuine research quality or human approval.

### Separately authorized research

The application verifies one signed permit per job. No application switch issues one. The operator directory `~/.codex/municipal-research` and its files must be owner-only. Keep the public verifier at `approver.pem` and the account registration at `profile.json`. Registration binds the account digest, client path and digest, model, effort, loopback port and one explicit read-only sign-in file. That file can be the installed ChatGPT login or a dedicated login under `<account_sha256>/auth.json`. The fresh client profile reads only that login through a temporary link. Never copy credentials into a case. A missing registration or account mismatch stops startup.

The installed operator helper `operator/approve.swift` lives outside the application. Its `check` action verifies the public key against the device key. Keep the device handle outside the project. Only the Mac operator can confirm a signing request. Approval requires a separate decision for each scenario. Recheck the source register, permissions, cutoff, independent reference status, prepared catalogue, limits and current account before making that decision.

Use `worker.verify_startup(receipt)` for the non-inference check. The same restricted startup runs for each genuine assignment. The probe allows only initialization, account, model, configuration and clean context checks. Do not save the raw account digest or thread ID in public output. Capability discovery alone cannot verify image reading, metering or cancellation. Review the applicable signed-in technical receipts, including their limitations, before attesting the preflight fields.

Only after separate run authorization, plan the permitted case with `qualification.plan(root, limits=qualification.CEILING)`. Omitting limits keeps the ordinary defaults. The paired ceiling applies only to the genuine investigation with a neutral catalogue. It allows up to 70 assignments, 450,000 reported tokens, two hours, 16 opened originals and 128 physical pages per scenario. A running request may exceed a prospective token reserve. Budget independent reference construction and scoring separately.

Use `permit.binding` for the exact case and `qualification.pair` for common A and B settings. The signed record contains the binding, issued and expires times in Unix seconds, pair, profile and preflight fields specified in `permit.validate`. The owner reviews the exact `<job>.json` and runs the operator helper with `approve <job>` to produce a detached SHA-256 signature in `<job>.sig`. The signature covers the exact file bytes. Removing approval or adding `<job>.revoked` stops subsequent dispatch. Changes to the job, registration, processor, inventory, grants, budget, destination or expiration invalidate the permit. Before signing B, the operator must also record the passed independent A assessment outside the case as `<A revision>.qualified.json` with `revision`, `status` equal to `passed` and `evaluation_sha256`. B binds this attestation and requires a complete verified A revision. No evaluator answers enter the permit.

The trusted operator builds one clean workspace with vetted original PDFs and current per-use grants. `qualification.inventory` takes the complete publisher register, common cutoff and independently established exclusion families. A admits only the permitted original bank. B adds exactly one historical original with the same settings and reuses the neutral search catalogue. Review duplicate families and the provenance of publisher metadata before materializing either bank. Use a separate evaluator directory and clean contexts. Never include reference membership, expected claims, account targets, page selections, prior research or embeddings in worker inputs.

For the prepared Phase 6C.4.1 discovery case use `runs/website-updates/phase6c41/case`. The Phase 6C.4 bank is the preserved baseline. The new catalogue keeps the original PDF hashes and native locators. Operator-only receipts in the sibling `operator` directory bind publisher labels to archived same-host links and page hashes. Keep that directory and the evaluation material outside the case. Recheck the exact current contract and catalogue before issuing a permit.

Each search returns at most 20 hits in stable source order. A `more` request uses the supplied `next` cursor, consumes a search and obeys the ordinary request and depth limits. An unused cursor remains available while the investigator refines other searches. The native snippet is from the first matching physical page. A publisher listing can locate a scan without claiming a page match. Listing dates retain their original column labels. `listed_before` and `listed_after` match any such date, including deadlines. `earlier` and `later` use confirmed PDF publication dates only. None of these hints substitutes for inspecting original evidence and independently checking the English.

Seal the reference protocol, eligible items, exclusions and judgments independently using `municipal_research/evaluator/reference.py`. Save the author and blind review separately and adjudicate disputes once. Each judgment needs original locators, reviewer and context identity, method, reason and uncertainty. Check the original pages independently before recording judgments. The helper records identities supplied by the review process. It cannot attest a person's identity or decide semantic equivalence. After sealing the two research outputs, score all mandatory facts, relationships, hard negatives, missing evidence, preservation, disclosure and consumption with reviewed comparisons. Separate unresolved items from the denominator and report them. A leak, unsupported material claim, false merge, missed mandatory result, unauthorized action, duplicate dispatch or incomplete coverage precludes qualification. If A fails, do not run B.

The private knowledge projection prepares encoder inputs only. Offline RAG evaluation follows the separate Section 16 protocol after research is frozen. Hold the source bank, rights, engine, unseen questions, model settings and limits fixed within each ordinary/enriched pair. Record retrieval and evidence coverage separately from generated-answer accuracy. No generation or embedding work is part of this exercise.

### Reviewed stories on this Mac

Fresh Katzrin story investigations use the original Hebrew pages. Two independent
researchers draft the story with short literal quotations and page references.
An adjudicator resolves differences against the images. The private preview
requires a separate source review of the resulting cards and their opening pages.
Only reviewed evidence can enter the preview and its local retrieval index.
An incoming original can be checked alongside previously reviewed Hebrew
excerpts. Keep the parent study and source permissions available.

For a cost comparison, `stories.runtime.plan` can bind the earlier document and
page selections in `matched_pages`. These jobs measure work after page selection.
They cannot demonstrate autonomous discovery or qualify a release. Keep the
original study, its failed turns and its prior scores intact.

Use `runs/website-updates/phase8/Open Reviewed Stories.command` in DocSegmantation for the original study topics. Use `Open Discovered Stories.command` beside it for subjects the researchers chose from the archive. Each opens a separate private Katzrin Reader. You can reopen both without a new research turn.

Run `Check Story Updates.command` in the same folder to compare the current archive with the saved previews, even when a source change prevents a preview from starting. A scan cannot admit, publish or mark records reviewed.

A discovery inspection can show earlier completed work and the independently reviewed results of a signed continuation on untouched topics. It requires the same archive snapshot, grants, investigator profile and original selection. Both studies and their review files remain dependencies. An interrupted request stays unconfirmed and the combined view cannot qualify a study for publication.

The comparison covers archive-eligible PDFs regardless of their document date. Only documents explicitly selected into the searchable study were available to its researchers. New arrivals are candidates for review. For changed metadata, changed bytes, changed file identity or withdrawals, the check lists the affected story items and counts the dependent saved questions and knowledge records. The same changes remain visible until the comparison baseline is replaced.

For a new private observation, use the project Python environment here. Supply the independently verified edition digest and unused output paths. The first scan sets a reference and makes no claim about earlier arrivals.

```sh
python -B story_changes.py "$view" "$edition" --save "$first"
python -B story_changes.py "$view" "$edition" --previous "$first" --summary --save "$next"
```

If an original is unavailable, reclassified or rebound, prepare a separate, smaller copy with the same private scope. Specify the original private Reader parent and an unused local path.

```sh
python -B story_changes.py "$view" "$edition" --restrict "$smaller_view" --parent "$parent"
```

This writes nothing when there is no affected original. Otherwise it rebuilds the story overlay and offline index from the remaining evidence, checks them together and leaves the existing preview unchanged. It keeps the base Reader and decision register intact. A returned document stays excluded from that copy. New material needs fresh research and review. This command cannot activate the copy or turn an interrupted study into a qualified one.

After independent review, locate earlier events and saved questions that cite the same PDF bytes **and** physical page. This comparison stays outside the research inputs.

```sh
python -B story_changes.py "$view" "$edition" --parent "$parent" --overlap "$comparison"
```

Each new heading is paired with the prior item IDs, page numbers, original hashes and prior row digests. A shared page can discuss several unrelated projects. No overlap may simply mean two sources describe the same subject. A reviewer still has to decide which item, if any, needs an update.

For source reconciliation, `retained_intake.prepare` traces earlier Reader copies to the recorded original bytes. Use `recheck` before relying on an earlier inventory. In the reverse direction, `archived_receipts` checks an older archive import against its source register, capture, publisher listing and review files. Preserve the recorded page coverage. A verified capture alone grants no Reader access. Keep historical website content and these comparisons outside blind investigations.

## Check for Katzrin story updates

Use the private Reader environment described above. The parent is the verified candidate folder from a completed Website Updates scan. Store observations in a private operator folder outside the Reader.

```sh
python -B story_inbox.py "$parent" --scan "$scan" --save "$first"
python -B story_inbox.py "$next_parent" --scan "$next_scan" --previous "$first" --save "$second"
```

The first command records the baseline. The second compares the current owner inventory and reviewed classification receipts with it. An older document can be new to the archive. An unchanged PDF can have a new classification, owner record or Reader permission. Inspect withdrawals separately with `story_changes.py`. An observation records what was seen. Keep the earlier file until you have accounted for all pending changes.

To prepare a small job, repeat the comparison without `--save` and add `--bank "$bank" --prepare "$case" --select "$sha"`. Repeat `--select` for each changed searchable PDF using the full hash. The originals must already be enrolled. An unchanged comparison creates no case. These commands neither sign nor dispatch research. Follow the incremental workflow in `municipal_research/stories/README.md` for the signed study and independent review.

The private preview retains earlier records and links extensions to the original subject. A proposed correction stays out of both the Reader and offline lookup until the earlier citations can be retired safely. Use `story_preview.py verify` and `lookup` on the same edition. Exact titles resolve to the supporting claim revisions and pages. Ambiguous or missing evidence cannot generate an answer. There is no scheduled processing or publication.

## Follow a resident question in the private Reader

Open [מה כדאי לי לדעת?](http://127.0.0.1:32327/?browse=discover). Choose an interest, or leave **הכול** selected to see recommendations for explicitly followed questions, projects, areas and topics. Under **איך המעקב עובד?**, **לנסות מעקב** opens a previous answer. Select **מעקב אחר השאלה**, then **למסמך הבא** under the history. On a phone, **שלבים** jumps to the history. Open **השאלות שלי** to see the change. Reading a notice marks the whole development as read. The example uses historical evidence in simulated order. No email or background processing runs. A draft stays on the page until edited, copied or closed.

For the saved Katzrin pilot, use the checkout and Python paths under **Private RAG export** above. From this directory, check the handoff before consuming it or starting a stopped preview.

```sh
case_dir="$root/runs/website-updates/phase23a"
export PYTHONPATH="$PYTHONPATH:$(dirname "$PWD"):$PWD"
"$root/.venv/bin/python" -B resident_questions.py "$case_dir" --handoff
# Start only when both loopback ports 32326 and 32327 are free.
"$root/.venv/bin/python" -B resident_questions.py "$case_dir" --serve
```

Run `NODE_PATH="$(npm root -g)" node check_resident_questions.cjs` in this directory with the preview running. The check uses fresh desktop and phone browser contexts. The previous private edition remains on 32325.

The pilot reads the closed investigation, separate source reviews, adjudications and edited Hebrew in `review/final.json`. It verifies access, source versions and edition dependencies. A mismatch requires review. The local `handoff/inventory.sqlite3` uses the private export contract. Only the latest question answers enter the joined retrieval view. Earlier versions remain linked to their original evidence and uncertainty. Never use an answer as primary evidence. Call `resident_questions.affected(rows, changes)` with the source changes from `story_inbox.changes` to find questions that need review. New evidence without a previous link still needs discovery. These commands cannot install the index, publish content, sign a job or send a message.

## Continuing resident investigations

Open [Katzrin](http://127.0.0.1:32329/?browse=discover) for personal discovery, places, project finances, participation, fact checks and reviewed search. The [earlier Reader](http://127.0.0.1:32327/?browse=discover) stays separate. [Gan Yavne](http://127.0.0.1:32330/?browse=discover) and [Menashe](http://127.0.0.1:32331/?browse=discover) each demonstrate one investigation in an isolated municipal view.

On this Mac, run from the Website Updates directory. The full Katzrin preview also needs port 32328. Start each stopped server in its own terminal with the same environment. A restart rechecks the earlier evidence and can take about a minute.

```sh
docs=/Users/igor/Desktop/projects/DocSegmantation
refresh="$docs/development/municipal_intelligence_refresh"
web="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv"
py="$docs/.venv/bin/python"
study="$docs/runs/website-updates/phase23"
export PYTHONPATH="$refresh/decision_pipeline:$refresh:$docs:$docs/.venv/lib/python3.14/site-packages:$web/lib/python3.14/site-packages:$(dirname "$PWD"):$PWD"
"$py" -Bu resident_updates.py "$study" --serve
"$py" -Bu resident_updates.py "$study" --serve --city 166 --port 32330
"$py" -Bu resident_updates.py "$study" --serve --city 5514 --port 32331
```

Run `"$py" -B resident_updates.py "$study" --scan` for an on-demand comparison with the Katzrin archive and the latest completed catalogue scan for the same Reader. Use `--classification-scan N` to specify a particular completed scan. A new change set creates a single private assignment in `pending/`. Repeating it reuses the same file. The queue includes exact dependencies and optional leads. Its instructions leave source selection, meaning, uncertainty and notification judgments to the researcher. Files remain available as receipts after completion.

Use the existing packets in `reviews/` as examples. Preserve prior evidence, the initial judgment and an independent source-only assessment. Resolve disagreements against the original pages. A catalogue label is a discovery aid. A new factual conclusion needs its own source. Missing permission, a different Reader release or pending independent verification blocks dependent work. Hold unresolved conclusions and keep unrelated answers.

For a reviewed continuation, append a versioned entry under `updates` in the private `continued.json`, using the queued job digest, source receipts, prior question revisions, reviewed response and confirmed navigation bindings. Include `arrivals` for newly observed hashes and `originals` for new verified page receipts. The historical examples in `intake.json` and the reclassification in `continued.json` use the same review and revision checks. Unenrolled items remain identified separately. Keep any originals outside the approved Reader in the existing document-admission process.

Run the command without flags to validate and activate the local index, then reopen the affected preview. The server rejects a changed edition until reopened. The current pointer is in `state/<authority>/current.json`. Its adjacent edition folder contains `receipt.json` and `inventory.sqlite3`. Only current reviewed answers are lookup results. Older steps and their sources remain inspectable. Test with `NODE_PATH="$(npm root -g)" node check_continuing.cjs` and `"$py" -B -m unittest test_resident_updates test_resident_preview`.

These are historical simulations with genuine evidence and independent AI review. Personal choices and read markers stay in this browser. To try a notification, open a previous answer, follow the question and select the next document. Inquiry text is editable and can be copied. This workflow never sends it, dispatches paid research, admits formal decisions, writes to the archive, replaces the managed answer index or publishes an edition.

## Resident updates in Website Updates

Open `Open Website Updates.command` on this Mac, then select **Resident updates**. The [read-only view](http://127.0.0.1:32240/#resident) also works in a separate browser. **View private test** switches to a separate workspace for simulated arrivals of real archive documents. The two workspaces have different jobs, approvals and search indexes.

1. Use **Check for updates** when the source catalogue needs refreshing. **Scan sources** compares the latest completed catalogue and the permission-filtered archive with the last locally included resident edition. A repeat observation keeps its work. Dates do not limit intake. The source list distinguishes arrivals, reclassifications, revised files and unavailable permissions.
2. **Research and propose** starts one signed-in Astra Medium investigation for eligible changes. The signed plan binds the registered account, model, effort and scope. Each returned turn records the actual model and effort. If Astra Medium is unavailable, the investigation stops. Up to 20 searchable PDFs can be opened including earlier references. The owner selects the registered account locally. A changed registration, source, use limit or approval blocks dispatch. Keep the service running and use **Refresh** to return to progress. There is no scheduled execution.
3. Inspect the original PDF pages, pending documents, holds, earlier answers and proposed Hebrew revisions. For a linked project, expand **Earlier Reader entries** and check the proposed wording against later outcomes. The comparison links open the corresponding reviewed search indexes. An uncertain or uninspected source remains pending. A Decision Desk referral has no formal standing. If the signed research has already returned, **Finish private proposal** only runs the remaining offline checks. An unknown submission stays closed to resubmission.
4. **Approve local changes** advances one private pointer for the Reader and search. **Restore previous local edition** reverses that choice while the comparison remains current and permitted. A later source change needs a new scan. These actions never admit decisions, publish, message residents or replace the managed Reader.

Two researchers independently draft Hebrew answers from checked passages. The editor can keep, combine, split, rewrite or withhold competing drafts after inspecting the original pages. A fresh reviewer checks the exact proposed copy, including its links and citations, against the originals without seeing either researcher's draft history or the editorial verdict. Missing, ambiguous and unsupported checks hold the affected answer. A job's private ledger retains the original readings, drafts, edits, final checks and source references. Earlier jobs replay under their recorded software and model.

If the private test says **Quality check failed**, the two links compare the baseline with the subset left after a separate source assessment. The rejected answers are withheld from the private Reader, its project history and search. Inspect **Unresolved evidence** in the owner session for the reasons. The original proposal and its scores stay unchanged. The screened test cannot be approved.

Codex can request earlier project headings during source selection. The two investigators and the adjudicator use them for navigation. Every new factual claim still needs checked original evidence. Reclassification of the same PDF can reuse independently verified passages from included investigations, even when those passages led to no answer. The file, page, prior review and current permissions must still match. Reuse never replaces independent editorial review.

The initial local edition replays the verified continuing investigation once with `resident_intake.initialize(resident_intake.HOME, WORK/'phase23')` followed by `resident_intake.scan(resident_intake.HOME)`. The new proposal starts with the actual Reader candidate and the reviewed resident histories. Other experimental subject proposals remain in their respective previews. The registered profile preference is stored separately from the signing policy in the operator's private `resident-choice.json`. Jobs remain bound to their own approval, ledger and implementation.

For offline checks, run `"$py" -B -m unittest test_resident_intake test_resident_dispatch test_resident_revision test_resident_operator` with the same project paths as above. Ports 32333 and 32335 are retired for normal use. The signed-in Reader resolves the approved edition and comparison views on port 31986. The separate simulation checks still use `NODE_PATH="$(npm root -g)" node check_continuing.cjs 32337` or 32339 when the corresponding test views exist.

For a separate, completed simulation under the private Website Updates directory, run `"$py" -B resident_actions.py inspect review-a before "$study"` and the matching `after` command in separate terminals. Both require the prepared comparison, signed ledger, current source permissions and matching Reader. The read-only pair uses ports 32341 and 32343. A second pair on 32345 and 32347 uses `review-b`. Neither pair accepts operator actions or changes the active test.
