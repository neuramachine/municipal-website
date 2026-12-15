# Local official website refresh

The local Reader uses a small reviewed web index next to its verified research index.
The Collection Desk registry supplies municipal ownership, approved hosts and registered
indexes. Its saved responses, archive, discovery frontier, public link parser, sitemap
reader, guarded GET, conditional headers, pause checks and worker lock are reused.
The signed edition, collection ledger and research database are read only.
Questions never cause collection or indexing.

## Run on this Mac

Use this shell function from Terminal. It selects the same edition and state as the
supervised Reader. The command prints progress and ends after one bounded operation.

```sh
official_refresh() {
  local project=/Users/igor/Desktop/projects/DocSegmantation
  local home_dir=/Users/igor/.codex/worktrees/katzrin-dual
  "$project/municipal_data/expansion_2020/.runtime/bin/python" \
    "$home_dir/municipal-website/development/municipal_website/refresh_official.py" \
    --desk "$project/municipal_data/collection" \
    --edition "$home_dir/repair/edition6/site/resident" \
    --research "$project/development/municipal_website/verification/research-retrieval/research.sqlite3" \
    --state "$home_dir/local-rag/official-web" "$@"
}
official_refresh status
```

- `official_refresh inventory` checks the edition and registry. Add `--output` and a new absolute filename to keep the inventory.
- `official_refresh collect --saved --limit 10` reads available saved originals before live collection. A saved copy alone cannot supersede an existing edition page.
- `official_refresh refresh --limit 10 --index-hours 24 --page-hours 168 --delay 2` checks due URLs and publishes eligible changes locally. Use `collect` for staging only. Only HTTPS public pages on registered hosts qualify for live requests. Do not add unapproved domains to work around a rejection.
- `official_refresh status --output /Users/igor/.codex/worktrees/katzrin-dual/local-rag/pending-review.json` exports a blind review list. Use a fresh filename each time. The command refuses to overwrite a prior export.
- `official_refresh publish --reviews /Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_website/verification/official-refresh/validation.json` is an idempotent example with this delivery's receipts. For future reviews supply the new validated file. The next full question reloads the approved snapshot.
- `official_refresh rollback` restores the previous pointer. `official_refresh rollback --base` removes the local additions from search. Hold scheduled publishing during investigation. A later publish uses the retained queue and approvals.
- For a different municipality supply its registered edition, matching research database and `--city` identifier. Use a new state location for a different edition signature. The local launcher looks under its own state folder in `official-web/<municipality ID>`.

## Scheduling and recovery

An existing local scheduler can run the function definition followed by one refresh command each hour. No timer was installed. Use a cap of 1–50 URLs per invocation. Start with 10. Use 6–12 hours for time-sensitive notices and tender indexes, 24 hours for discovery indexes, 48–72 hours for routine announcements, and 7 days for stable services. Override specific registered or discovered URLs using `--intervals` with a JSON object mapping complete URLs to hours, for example `--intervals '{"https://katsrin.com/news/":12}'`. Repeat this setting each run. It sets the next due time after a successful check. Repeat `--url` to limit a run to known addresses. Use the exact URL from the queue.

The operation holds the Desk worker lock while collecting. If busy or paused, retry later without changing collection controls. Resume an interruption with the same command. Each finished page has a checkpoint. A server error backs off from 30 minutes up to a week. A denial or removal stops automatic requests for that URL. After the publisher restores access, use `--retry --url` on a due URL. This still checks Desk holds, approved hosts, DNS, robots, redirects and pacing. The worker uses public GET requests without cookies, form submission or script execution.

## Approval boundary

Within the municipality folder, `objects` contains raw SHA-256-addressed HTML inputs. `candidates` holds extracted sections for initial review. `queue.json` records origins, responses, validators, check times, retrieval times, versions and review receipts. Keep these files private. The staged index is digest-bound to the edition. Only reviewed captures can be served through the Reader source gateway, as inert text.

Use the repository's independent source review procedure. Save the initial judgment first. Give the independent reviewer only the original evidence, stable keys, municipal scope and rules. Review the complete substantive text, section boundaries, tables, contacts and dates. Resolve disagreements separately. See the delivered `validation.json` for the receipt format. Each item needs the review key, original SHA, separate reviewer identities, source locators, reasons, judgments and final decision. A retained label names the municipality and uses ISO dates for publication, effective date and expiry where supported. Leave unknown dates null. Do not infer these from retrieval. Only confirmed or corrected approvals qualify. This is a local trusted review workflow. The file format does not authenticate a reviewer.

New or substantively changed content waits for approval. Cosmetic changes keep the original approved citation. Duplicates share one passage set. Conflicting active versions for the same final route are withheld. Superseded reviewed additions need an explicit matching historical period. The immutable base and earlier captures remain available for audit. The system cannot resolve arbitrary conflicts across unrelated URLs. Pages without a usable HTML content boundary, interactive forms, scripts and attachments require other handling.

## Verification

Reader checks use globally installed Playwright, the running local URL and a fresh output name. The original logs remain unchanged. The following isolated tests use no network or live questions.

```sh
work=/Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_website
project=/Users/igor/Desktop/projects/DocSegmantation
PYTHONPATH="$project/municipal_data/collection:$work:$work/deployment/macos:$work/.." \
  "$project/municipal_data/expansion_2020/.runtime/bin/python" \
  "$work/verification/official-refresh/test_refresh.py" -v
```
