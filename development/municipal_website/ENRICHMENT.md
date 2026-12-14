# Offline municipal search

Keep the existing research index and its matching resident edition. The optional SQLite file adds search hints and reviewed website excerpts. The online process needs no OpenAI key. A rebuild creates a new file and leaves the previous one in place.

## Sign in and use the Decision Desk

Open [the admin launcher](deployment/macos/open-admin.command) in Finder on the Mac hosting the data. It opens the [Reader](http://127.0.0.1:31986/progress-timeline/) after loading the two pinned local models. Leave the launcher window open while you work. No typed commands are needed. The [website](http://127.0.0.1:31985/progress-timeline/) and [Reader](http://127.0.0.1:31986/progress-timeline/) share the same local search selection when started this way. An older preview already running on 31981 and 31982 stays separate.

On first launch, use the private browser link within 15 minutes. Register with an email address and a password of 15 or more characters, or sign in with an existing account. The link grants the first local administrator role once. If it expires, open the launcher again. Keep this link private. A normal signup from the website always creates a resident account. Email serves as a username. There is no email delivery or mailbox verification. Sessions expire after eight hours. Signing out revokes the session.

Select the outlined account icon next to the map button in the Reader. On a phone it is beside the municipality selector. Signing in closes the dialog and leaves you on the website. Google returns to the same selection when tab storage is available. After sign-in, the icon becomes a filled circle with your email initial. Selecting it shows the three local research tools, Enrichment and Analytics to the administrator. The existing tools on ports 8786, 8817 and 8785 must be running on the same Mac. They keep their own local access rules. Enrichment and Analytics check the local administrator session on every request. The ordinary site still allows guest browsing.

1. Open **Enrichment** and select a queue record. Check the source pages, existing questions, proposed wording and review status. Several records can share one document.
2. **Plan batch** is free. Inspect the exact titles and questions before authorizing an upload. Enter an OpenAI key for provider actions only. The page clears it when you leave. A key configured in the server environment also works. Check current provider rates before spending. The displayed costs are estimates based on reported tokens, outstanding reservations and missing usage. The cumulative ceiling in this interface is $20.
3. **Start paid batch** requires explicit approval. Use **Check status & collect** to retrieve results. **Stop batch** requests cancellation. Check again to collect any partial results. Closing the tab does not cancel a job. If a submission is interrupted, check the provider using the input file ID before attaching a batch or confirming it was never sent.
4. Download a review packet and import the completed independent Codex review as JSON Lines using the fields below. The reviewer needs access to the original archive. The software checks the packet and required fields. The independent source judgment still takes place outside the website. Only approved wording enters a build.
5. Use **Indexes** to build, then **Compare search** to inspect the same question against two versions without generating an answer. **Activate** switches both views of this local instance. **Revert** restores the preceding selection. Both actions require confirmation. The original files remain intact. The desktop and command line share the queue specified below.

### Website analytics

Sign in to the local Reader or original site as the administrator and choose **Analytics** in the account menu. The screen opens in a new tab. **Local preview** shows development activity. **Public site** reads aggregate totals from the production service on the same Mac. The desktop process must run under a macOS administrator account. When the production service is unavailable or runs an older release, the public view shows an error. Local counts stay separate.

Select the original site, Reader or both. Short ranges use daily totals and the 12- and 24-month ranges use calendar months including the current partial month. The membership panel shows current access across both views when accounts are enabled. Tab visits estimate traffic without identifying people. The answer rate measures how many completed searches returned an answer. It cannot establish whether an answer was correct. See [release and recovery instructions](deployment/macos/RELEASE.md#public-analytics) for production storage.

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
