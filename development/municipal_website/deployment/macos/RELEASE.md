# Release Katzrin to municipalityguide.org

## Reader-only production

Keep `--reader-only --email-accounts --google-accounts` on the build command for both initial and subsequent Reader-only releases. Pin the original shared backend and Reader revisions as in [DUAL-SITE.md](DUAL-SITE.md). The original revision supports private compatibility tests. Both public hostnames must show the Reader home and use the same approved preview routes. The previous release remains available for rollback. Keep both existing Google callback addresses.

For the unified resident site previewed on port 31990, also pass `--unified-reader`. Stage the committed decision briefs with the existing content validator. Verify the resulting content edition, including the source bindings, before packaging. The two public roots must load the same pinned `/_account/reader/` page and report `unified_home` on desktop and phone in addition to the existing Reader checks. Keep the dashboard for evidence links within this service. Never forward public requests to the development listeners. Preserve the previous manifest and flags for rollback.

The builder includes five reviewed lookup tables from the committed website data directory. It checks the city and cited source hashes against the resident catalogue. A change to these files changes the snapshot even if database reuse is valid. Verify the new source bindings before approval. Run the full staged and public checks with the new manifest. Confirm `reader_only` in the Ready receipt and `reader_home` for both hosts.

The main website and Municipal Reader can run on the same restricted origin, catalogue and model service. See the [dual-interface deployment instructions](DUAL-SITE.md) for Git pins, staging, hostname configuration and rollback.

| Request | What to do |
| --- | --- |
| Git operations only | Complete the requested Git operations. Stop here. No database export or deployment is needed. |
| Deploy code only, such as a CSS fix | Check the current local edition against the approved snapshot. If it matches, reuse the saved inputs and database. Skip the export. |
| Deploy changed data, with or without code changes | Export the changed edition. Rebuild the public database if the catalogue, evidence, or searchable content changed. |
| Unsure whether data changed | Resolve the difference or capture a new reviewed snapshot. Hold publication if the comparison or source review is incomplete. |

A Git diff covers tracked files. A decision added to a local SQLite database can be missing from that diff. A data-only release can therefore use the same Git commit and a new package.

## Public analytics

The first supported public release starts collection automatically for both public hostnames, even with accounts disabled. The local preview, staging and startup checks have separate state. Keep the production database at `/Library/Application Support/Katzrin/state/accounts/activity.sqlite3` outside release packages, Git and content snapshots. A release change or rollback reuses this database. A version predating analytics leaves it untouched but cannot collect or display new activity. Visits during gaps cannot be reconstructed.

On the hosting Mac, sign in to the local admin website and open **Analytics → Public site**. The dashboard reads summaries through a local Unix socket. It checks the service identity and the service accepts requests from macOS administrator accounts. No public summary route is installed. Verify the public source and the expected start date after switching releases. Public record counts retain the first approved display labels used for each item each day.

The service retains the current calendar month and the preceding 23 months. It verifies a SQLite backup at each supported startup with an existing database and daily while running. It keeps seven daily and three startup copies in `/Library/Application Support/Katzrin/state/accounts/activity-backups`. These are on the same drive. For migration or protection against disk failure, copy a verified snapshot to separate private storage.

For recovery only, stop the service and preserve the existing database and any journal sidecars separately. Choose the verified snapshot in the backup directory and set `snapshot` to its absolute path. With a supported release installed, run the following as the service account. The command refuses to replace an existing database. Start the service and check the restored totals.

```sh
root='/Library/Application Support/Katzrin'
sudo -u _katzrin "$root/current/venv/bin/python" -B \
  "$root/current/site/development/municipal_website/deployment/macos/production_activity.py" --restore "$snapshot"
```

## Check for data changes before a deployment

Keep the development server running on `http://127.0.0.1:8769`. Confirm that it serves the reviewed Katzrin edition and any requested additions or edits. Find the last Ready package and its matching private snapshot, raw exports, and source approvals in the previous release record. Use the package that matches the running release, since the newest directory may be a failed candidate.

Run the examples from the root of the deployment checkout at the selected commit. Set `previous` to the absolute path of the retained approved package containing `release.json`. Use the deployment Python environment with the pinned [requirements](../../requirements.txt). Stop at any command failure and resolve it before continuing.

```sh
release_python='/Users/igor/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python'
deployment="$PWD/development/municipal_website/deployment"
macos="$deployment/macos"
origin='http://127.0.0.1:8769'
commit="$(git rev-parse HEAD)"
"$macos/katzrinctl" verify-package "$previous"
"$release_python" "$macos/preflight.py" "$previous" --reviewed-origin "$origin"
```

These are read-only checks. `verify-package` checks the previous package against its own manifest. [preflight.py](preflight.py) compares the reviewed content, both menus, linked answers, and catalogue IDs with the running development site. It cannot detect every change to the backing files.

Before reusing data, also check the inputs outside that comparison.

- Compare current source hashes, approved citation versions, and searchable page text and metadata with the previous reviewed inventory. A corrected PDF can have the same ID. A corrected search entry can have the same PDF. Use read-only comparisons against the backing data or existing trusted fingerprints.
- Check for changes to the saved guidance, answers, municipality menu, dashboard template, map sample, and local map inputs. A code change that alters a generated export needs that export refreshed.
- If a required input changed, follow the data path below. If a check fails because the local site is unavailable, restore access and rerun it before deciding. A failed integrity check rules out reusing that package.

## Code-only release

Reuse the previous private snapshot as `preview`, the matching unfiltered export directory as `exports`, and the approved package as `previous`. Keep the reviewed `packing-parity.json` alongside those exports. Use a new absolute `package` path and a unique `release_name`. Include the previous approved `--citation-replacements` file when the saved answers depend on it.

```sh
"$release_python" "$macos/build_resident.py" "$PWD" "$preview" "$exports" "$package" \
  --release "$release_name" --commit "$commit" --reuse-corpus "$previous" \
  --citation-replacements "$replacements"
```

Omit the last option when there are no replacement citations. `--reuse-corpus` checks and copies the approved database, publisher register, original sources, and search text cache. The builder still reads the saved exports and map inputs. Compare the candidate's resident file hashes and citation register with the previous manifest. Investigate any unexpected change before continuing to [verification](#verify-and-publish).

## Optional reviewed questions

Leave `--reviewed-questions` off for ordinary Reader releases. To disable the feature, build and verify the next release without that option. The service constructs its own environment and reads only a component registered in the release inventory.

For an authorized feature release, [refresh the catalogue](../../ENRICHMENT.md#refresh-against-an-approved-edition) against the complete approved target package first. When municipal data changes, obtain approval for the underlying edition before reusing any questions. Preserve the validation decisions privately. Use the same data, specialist tables and research and web inputs for the Reader-only build. Include `--research-index`, `--reviewed-web`, `--official-web` and add `--reviewed-questions "$private/refresh/catalogue.json"` to the usual pinned builder invocation.

The builder checks the original answers and wording against the chosen Git commit. It omits review notes, ledgers, aliases and evaluation files. The private component under `development/municipal_website/data/` has its own SHA-256 in `release.json` and points to the unchanged resident snapshot. Keep the full file inventory in release verification. The service sets `MUNICIPAL_REVIEWED_QUESTIONS` and `MUNICIPAL_REVIEWED_QUESTIONS_SHA256` only for an approved release containing that component. A pending build does not enable it. Approximate suggestions have no release option.

Require the usual [verification and authorization](#verify-and-publish). On approved staging, check the resident menu, alternative and exact wording, a dated answer, original citations, guest allowance and an ordinary search against the refreshed eligibility list. A different snapshot or failed binding requires investigation before release.

## Data release

1. Record added, edited, and removed IDs. Capture the reviewed local edition before filtering, including both menus and the questions linked to each decision. Use a new private `work` directory outside Git. Set `dev_checkout` and `dev_data_root` to the absolute paths serving port 8769. The following helper is local to this Mac. If it is unavailable, use an equivalent consistent read-only capture of the same inputs.

   ```sh
   "$release_python" '/Users/igor/.codex/worktrees/katzrin-mac-8b/local-copy-work/snapshot_local.py' \
     "$dev_checkout" "$dev_data_root" "$work"
   preview="$work/private-site"
   exports="$work/development-exports"
   "$release_python" "$deployment/packing_parity.py" "$origin" "$exports/packing-parity.json"
   ```

2. Check the snapshot summary and source inventory. Repeat the capture if the edition changed during the copy. Complete the reference with the audited `catalog_ids`, `approved_additional_catalog_ids`, `required_source_sha256`, `sample_pdf_sha256`, and any `approved_citation_versions`. Use the reviewed edition as the reference throughout.
3. Verify new and replacement evidence against its registered hash, cited page, and claim. Record replacement versions separately. Keep credentials, private research, and captures containing browser tokens out of the package. If a required source cannot be published, record the affected IDs and hold the release.
4. Build in a new `package` directory with a unique `release_name`. For a change confined to website exports, such as a revised answer citing the same evidence, use the code-only build command with the **new** `preview` and `exports` and the verified previous corpus. For changed catalogue entries, evidence, searchable pages, or metadata, rebuild the corpus from the new snapshot. Use the current reviewed approval file of document IDs and SHA-256 values.

   ```sh
   "$release_python" "$macos/build_resident.py" "$PWD" "$preview" "$exports" "$package" \
     --release "$release_name" --commit "$commit" --source-approvals "$approvals"
   ```

   Supply reviewed additions, excerpts, verified source copies, and citation replacements as applicable. See [build_resident.py](build_resident.py) for the available options. The builder rejects `--source-approvals` and `--allow-source` with `--reuse-corpus`.

## Verify and publish

Every code or data release requires the [automated qualification runner](../verification/AUTOMATIC_REVIEW.md) from the clean checkout for the candidate. Before qualification, confirm the managed Reader is ready on 31982 and the unified preview on 31990 serves the matching files and reviewed edition. Keep both private. Set `MUNICIPAL_READER_PREVIEW_CHECKOUT` to the absolute path owning those listeners if it differs from the QA workspace's `website-updates` directory. Leave the shared preview on its authorized checkout.

Set `MUNICIPAL_READER_QUESTIONS_FIXTURE` to the private approved Reader response listed in the qualification guide. Qualification runs `node development/municipal_unified/check-regression.cjs --full` once. It checks the Reader layouts, exact approved images, catalog, question history, recovery, map continuity, startup and retry, layer changes, and live GovMap on desktop and phone. Keep `reader-regression.log` with `qualification.json`. Require `reader_regression.status` to be `PASS`, its candidate to match the pending manifest digest and the log to match its recorded hash. A failed or missing result blocks handoff. The staged and public checks below still apply to the actual package and hosts.

For every dual release, including code-only updates, also run the classic Reader journeys with the local archive on 31981 and the unified Reader on 31990. Port 31982 redirects browser visits to the unified site. Run the classic UI on an [isolated Reader](../../../municipal_reader/README.md) so the original map, decision, source and keyboard checks still exercise that UI. The journey also verifies that returning from the archive opens the selected municipality on 31990.

Set `MUNICIPAL_READER_PREVIEW_CHECKOUT` as in the qualification guide. Check memory for the extra model pair and use three free consecutive ports. Start the private server in a separate terminal. The example reserves 32042 through 32044.

```sh
"$MUNICIPAL_READER_PREVIEW_CHECKOUT/development/municipal_website/deployment/macos/local-rag.command" --port 32042 --no-reload
```

From the clean release checkout, verify the isolated source fingerprint and content edition against Dev and run the checks with global Playwright. Stop only the temporary instance when finished.

```sh
"$MUNICIPAL_READER_PREVIEW_CHECKOUT/development/municipal_website/deployment/macos/local-rag.command" --port 32042 --no-reload --check &&
node --test development/municipal_reader/verification/test-map-startup.cjs development/municipal_reader/verification/test-map-retry.cjs &&
MUNICIPAL_READER_PORT=32042 node development/municipal_reader/verification/check.cjs
```

For future checks, record a warning for a cancelled initial public GovMap `baseLayers` GET only when the provider's exact Axios cancellation and browser exception match, the public GET ended without an HTTP response, and its authenticated replacement finished with a 2xx response in the same SDK frame and navigation. The same map must acknowledge the requested geometry and layers and receive matching native imagery. The workflow must pass every interaction. Log only the attempt, status, background and selection counts. Never log tokens, query strings or coordinates.

An isolated provider cancellation without complete evidence can still use the existing single fresh-context workflow replay in the Reader browser suite. Judge the replay independently, including any new cancellation. Missing proof on replay blocks qualification. There is no additional attempt. A later success in the same viewer cannot clear an HTTP failure. Native image errors, unrelated exceptions, browser crashes and failed assertions block the workflow. Staged readiness never replays an unproven cancellation.

One separate, proven cancellation after public HTTP 200 can use the single private recovery below. Require the exact SDK and browser cancellation, a terminal public request, a completed authenticated HTTP 200, two direct matching catalogue requests, and the primary map, selection, geometry and both native backgrounds in that same document. The public response may have been interrupted after headers. Record the warning and require a clean new browser context with the identical requests, both HTTP 200 downloads complete and all interactions repeated. A second cancellation or another error blocks startup. This shares the existing recovery budget with HTTP 502 and never applies to public verification.

### Resident map checks

Check the actual map and complete every requested interaction. The development Reader, national layer and Nearby browser tests record a GovMap server error as a warning only with a working map in that SDK document. Require successful catalogue data, native imagery, geometry and layer acknowledgement. A catalogue 502 also needs the provider's matching HTTP exception and the other catalogue request must have succeeded. Save the status and evidence without request parameters. For an archive overview without a precise location, require its visible notice, the public map frame, a successful catalogue and completed street imagery from that frame. Keep controlled outages visible. A local fallback can pass a local recovery check. Features requiring GovMap still require the real provider. Missing results, Reader failures and unrelated errors block release.

### Cold mobile Chrome

For every Reader code or data release, verify that the clean checkout runs [check-mobile-chrome.cjs](../../../municipal_unified/check-mobile-chrome.cjs) inside `check-regression.cjs --full`. The qualification runner runs it once against the matching preview on port 31990. Keep the existing desktop, WebKit, live layer, comparison history, outage, staging and rollback checks.

1. Before switching, require `PASS mobile Chrome GovMap 127.0.0.1:31990` and the timing block in the candidate's hash-verified `reader-regression.log`. A missing Chrome installation, test, log or pass blocks promotion. Retain the first failure and keep the running release available.
2. After switching, use the independently verified **installed manifest SHA-256** from the release handoff. Run the public command below from the clean website root and save its output beside the release evidence. Require the expected release on both the first visit and reload, plus a separate pass for each public hostname. Follow the live rollback procedure on failure.

```sh
NODE_PATH="$(npm root -g)" node development/municipal_unified/check-mobile-chrome.cjs --live "${installed_manifest_sha256:?}"
```

The check starts installed Google Chrome with a fresh Pixel 7 profile, matching device scale, touch input, 130 ms latency, 300,000 bytes/s download, 120,000 bytes/s upload and 3× CPU slowdown. It opens the homepage with real SDK traffic. It records viewer start, first usable map, catalogue and directory completion, pin results and reload times in milliseconds. The viewer must start while data is downloading, fill the phone frame and deliver native street tiles. A tap on the first usable map must survive the arrival of results. Moving the pin without zooming must keep its radius. Require native aerial imagery from the same viewer and streets again on reload. A blank frame, unintended local map, missing imagery or stale pin fails the check.

**Recurring failure first reproduced in installed Chrome.** Before commit `8ed3eea`, one throttled public visit took 43.6 seconds to show the local fallback. After the fix, GovMap drew in 10.4 and 10.1 seconds on the two hosts. Use these observations for diagnosis only. A fast desktop visit, a mock SDK or a test delaying only geography can miss the failure.

If the SDK reports `frame_loaded` and no street tiles arrive, check the iframe and its ancestors for `visibility:hidden`. Chrome can suspend the nested viewer while the page waits for its render. Allow painting under a loading cover and keep input inert until the current request renders. If the viewer starts late, check that the small municipality boundary can load alongside the full geography and question catalogue. When checking Back after a comparison, confirm the restored map shows both stages. Preserve the provider, tile outcome, timings and browser errors without tokens, request parameters or pin coordinates.

For diagnosis before packaging, the standalone preview command is `NODE_PATH="$(npm root -g)" node development/municipal_unified/check-mobile-chrome.cjs`. A standalone run cannot replace the qualification log.

### When to check GovMap

Run the existing qualification command once for the package pair. Keep the output in the private QA workspace. Reuse an eligible enrolled rollback through the runner. Leave failed attempts intact. No separate network probe or automatic rerun of qualification is needed.

| Phase | Required evidence |
| --- | --- |
| Release qualification | Full Reader journeys including [cold mobile Chrome](#cold-mobile-chrome) with real imagery and the paired switch rehearsal with a deliberate SDK outage. |
| Staged package before promotion | Run the normal installer preflight. Require the healthy GovMap checks below, including the interrupted requests. A local canvas cannot replace native imagery. |
| Worker activation, restart or rollback | Repeat local integrity, data, security, search and model checks. Check District 12 and the Reader maps with GovMap disconnected. Require `district_local_map` and `offline_maps` at both widths on both routes. Keep the source, zoom, geometry, camera, missing aerial warning, interrupted downloads and stale callback checks. |
| Public verification | Run [cold mobile Chrome](#cold-mobile-chrome) on both public hostnames and verify native backgrounds and installed identity. |

A supervisor always starts its worker with the private channel. It cannot set this mode on the standalone installer preflight. Read the native check results in the preflight output and the separate worker checks in the Ready receipt. If GovMap is offline during activation or recovery, the approved local map can still start. A new release still needs real native imagery.

### Independent healthy GovMap check

The loopback District 12 check permits the SDK and the two native tile paths on the separate GovMap basemap host. Require acknowledged geometry and a completed image for the selected background in the current viewer. If the local geometry appears first, use Return once on the same decision within the original deadline. Connectivity probes, fallback maps and images from a previous viewer cannot pass this check.

The separate startup check verifies the primary provider, including native streets and aerial imagery. Keep one fresh session across a private readiness run if a single eligible cancellation after HTTP 200 or HTTP 502 occurs after all interactions succeed. Verify the same resource, query, width, decision, interruptions, startup path, map geometry and selection. Record the first error and the verified warning in `govmap_recovery`. Public checks remain strict.

* For a base layer catalogue GET require the SDK's matching HTTP 502 rejection, a successful companion request and direct, completed public and authenticated 200 responses on replay.
* For maintenance, personal workspace or feature settings GETs require a direct, completed 200 for the same request. Feature settings must contain a nonempty object of boolean settings.
* For embedded GovMap guest profile and refresh GETs or the guest account POST, match the exact failing request. Require a completed anonymous request without cookies or authorization, its ordinary 401 response on the one fresh map check and a separate successful authenticated catalogue on both attempts. If the SDK repeats either GET, both reads must agree on the new map. A different account endpoint cannot verify recovery. This does not apply to Reader accounts.
* For a normal Reader visit, a single authenticated layer directory GET returning HTTP 502 can use the same private recovery allowance. Both base catalogue GETs must have completed with HTTP 200. Repeat the entire visit once in a fresh browser context. Require the same directory request to finish with HTTP 200. In each visit the SDK must cancel the anonymous directory request before any response, then complete the authenticated request in the same mounted viewer. Match both directory and both base catalogue requests exactly across visits in memory. Never log their URLs. Only the replay can use the proven pre-response base catalogue replacement described above. Require the reviewed geometry, requested layers and native street and aerial imagery in each viewer. A local fallback, second error, changed request or incomplete evidence blocks release.

A slow first download can use that same single recovery on an isolated Reader. The visible map must cancel a stalled GovMap script or viewer at its initial deadline after a successful configuration request. Require a usable local map within the normal time limit, the same decision and geometry, working sources and zoom, and no other errors. Repeat the normal visit once in a fresh browser context. Only direct GovMap with a verified catalogue and both native backgrounds from the active viewer can pass. A second timeout, a manual switch, an unexplained fallback or an actual provider outage blocks release. No cold-start retry applies to public checks or deliberate interruption tests.

A single detached GovMap viewer can leave several unfinished scripts at that deadline. Verify the configuration, SDK, document and successful script traffic in that viewer. Every remaining script must have stalled for at least two seconds until the same teardown. Only requests still pending or cancelled at teardown qualify. Require those exact scripts to finish with HTTP 200 in the new mounted viewer, plus the normal native map checks. This consumes the same recovery. Keep request fingerprints in memory only.

The interrupted Reader check can also accept one automatic GovMap viewer replacement (`directory_recovery`). This uses the same single private recovery allowance and permits no additional session. Require a cancelled anonymous layer directory GET without a response, then a completed authenticated HTTP 502 in that SDK document. A different, active SDK document in the same map must complete the authenticated directory GET in the same language with HTTP 200. Require direct requests, the original request ID and layer selection, the reviewed geometry and fitted camera, a completed authenticated base catalogue and both native backgrounds from the replacement. Record the ordered events and the HTTP warning without URLs. A repeated failure, partial render, changed decision or missing evidence blocks startup.

After two successful catalogue downloads, leaving a slow viewer can cancel tiles still in flight. Use the same single private recovery only for a verified initial 5.4 second deadline with successful scripts, an unchanged decision and all tile cancellations attributable to that one viewer detaching. Require a working local map and a fresh direct native journey with both backgrounds. A failed HTTP response cannot use this rule.

During preflight a second failure, another HTTP error, missing proof or a failed interaction blocks release. The startup recovery rule excludes Reader sign-in, native image HTTP errors, individual layer requests and search requests. Public checks remain strict. The local map must work when GovMap cannot render. On an isolated Reader, run `MUNICIPAL_READER_PORT=31988 node development/municipal_reader/verification/check-local-map.cjs catalogueOutage` to verify a complete catalogue outage, local zoom and return with native imagery.

Keep 401 diagnostics for credential-free reachability checks and the embedded provider's account profile, refresh and authentication endpoints. Neither supplies image or catalogue evidence. Reader resources, actual image requests and catalogue GETs remain subject to their own failure checks. To test the public cancellation on the isolated preview, run `MUNICIPAL_READER_PORT=31988 node development/municipal_reader/verification/check-local-map.cjs catalogueDelay`.

The staged service checks both interfaces on desktop and mobile. Healthy startup always requires confirmed GovMap rendering, a successful catalogue, and matching street and aerial image downloads from the embedded provider. A local map or passive street underlay cannot satisfy this check. Live checks use normal requests.

On the isolated loopback Reader, staging also interrupts the first timeline and map configuration downloads for both municipal orientation and a reviewed planning polygon. Both downloads must recover. At each width, each decision must pass the primary checks directly (`direct_govmap`), pass the verified viewer replacement above (`directory_recovery`) or recover automatically within the existing local fallback bounds and then pass explicit restoration (`local_then_govmap`). The local path requires a usable local map, source links, zoom, disabled aerial imagery, rejection of stale callbacks and the resident Return to GovMap control. The restored provider must deliver fresh matching imagery and a successful catalogue while preserving the decision, reviewed geometry, camera and selection. Only the verified startup recovery above can clear a catalogue HTTP 502 in this check.

Confirm the standalone preflight receipt contains `govmap_catalogue` for both sites and `interrupted_map_start`, `interrupted_timeline` and the per-decision `interrupted_recovery` outcomes for the Reader. A failed check stops qualification. For a deterministic embedded-frame stall, run `MUNICIPAL_READER_PORT=31988 node development/municipal_reader/verification/check-local-map.cjs interruptedJourney` against the isolated preview.

1. Run the [deployment regression suite](../README.md) and the [mandatory automated qualification](../verification/AUTOMATIC_REVIEW.md). Require seven passes for the exact candidate and rollback. Preserve pending packages and verified evidence. Never edit the approval flag.
2. Obtain Igor’s explicit authorization for the exact deployment. Follow the [administrator deployment procedure](../verification/G1.md#deployment) using the enrolled tools and independent report hash. The agent handles backup, staging and switching. There is no personal signing step. Keep both pinned Metal models and require full staged readiness.

3. Confirm the expected commit is Ready. Collect [independent installed-service evidence](../verification/G1.md#collect-the-separate-installed-service-proof) within 15 minutes. Hold acceptance if any check fails. On [municipalityguide.org](https://municipalityguide.org/), check the requested changes by ID or feature, both menus, linked answers, a hosted citation, GovMap, and blocked private routes. If live acceptance fails, [roll back](README.md#operate-and-recover) and verify the restored site.

## Record the release

Save the commit, release name, reviewed origin, package and data checksums, and results of the staged and live checks. Record the changed IDs or the comparisons supporting reuse. Keep the paths to the approved package, private snapshot, raw exports, source inventory, and approval and replacement files in the private release record so the next operator can reuse them. Record the original capture time for reused data and the time of the latest comparison.

When Reader adds transport stops to the archive, pass `--reviewed-reader-origin http://127.0.0.1:31982` to the builder. It verifies every stop against the local Reader and saves only the additional fingerprints. The original archive and served Reader are checked separately.

### Published Reader map

For a code-only build pass `--reuse-corpus PACKAGE --published-edition SHA256` with the independently recorded SHA-256 of the approved package's release.json. The builder verifies the source package, resident snapshot (including databases, geographic files and source archives), citations and reviewed questions. It copies the original map pages byte for byte. Any mismatch stops the build. For a data update, capture and review a fresh edition separately. Never refresh dates or edit hashes to resolve a difference.

New Reader packages bind the reviewed map pages and parity evidence to their snapshot. The same published package selected by the local Reader uses its own search, content and geography. Covered archive requests read the dated pages even when the provider is available. Other areas, other layers and GovMap imagery can still change. Verify both packages independently, including a restart without the archive. Public approval remains separate.

### Temporary spatial archive outages for legacy packages

Reader-only builds include private, manifest-pinned `archive-pages.json`. The builder reads the external spatial tables serially and verifies the click, combined circle and full circle against the existing approved geography. This includes checking the final page of layers without markers. A transport failure during a code-only build permits reuse from the verified previous package for the identical snapshot. To carry forward a separately verified capture, supply `--archive-capture PATH SHA256` with its original independent digest. Never refresh a timestamp by copying a file.

Each worker tries the archive first. Only transport failures for the exact reviewed requests can use complete captured layers less than 24 hours old. Check `release_checks.archive_capture` for their capture time, digest, source and affected layers. Expired captures require live coverage. Missing layers, invalid data, interrupted pagination and changed inventories still block readiness. New reference captures always require live data.

For the separate private reviewed-origin check, the updated loopback server accepts `--archive-release /absolute/path/to/verified/package`. The staged service accepts a fallback report only from its own matching capture. Older origins and rollback workers still require live archive coverage. Keep previous packages immutable. The independent GovMap SDK and native imagery checks are unchanged.

For a later switch, the older release may have outlived its capture. Build with fresh evidence while the archive is healthy. The private rehearsal passes the exact verified candidate path and pending manifest hash to the workers. During an installed rollback the worker reads the approved current package and checks its manifest against the active Ready receipt. Only after its own capture expires can it use the partner's pages. It checks the page hash, original age, matching snapshot, request, pagination, point results and both circle inventories against its own reference. The cache notice reports the digest actually used. The live lookup still runs first.

Do not rely on this for an older release without partner support, a different edition, a cold boot with no partner, or an outage lasting beyond the last verified capture. Those paths need valid local evidence or complete live coverage. Keep the reviewed origin on a build supporting the same capture during staged checks.
