# Offline municipal search

Keep the existing research index and its matching resident edition. The optional SQLite file adds search hints and reviewed website excerpts. The online process needs no OpenAI key. A rebuild creates a new file and leaves the previous one in place.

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
