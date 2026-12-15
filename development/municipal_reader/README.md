# Municipal reader

Open [the reader](http://127.0.0.1:8890/) or run [start.command](start.command). The reader uses the local [municipal website](http://127.0.0.1:8769/) as its backend. You can close either browser tab.

## How updates reach residents

1. Publish reviewed changes to the local municipal website using the existing data process. Reload an open reader page to request the new version. There is no reader export, file copy, periodic job or Git pull.
2. Restart the shared service when a change requires it, such as a change to Python code already loaded by that service. Both sites use the same service. A reader restart is needed for changes to its own Python launcher, HTTP adapter or preview code.
3. Commit routine Reader presentation changes to `main` in `development/municipal_reader/`. Its layout, menus, question panels, navigation and source preview tools have their own code. A change to the original site's visual controls needs a separate reader design decision. New API routes and shared files are forwarded by default.

[reader_http.py](reader_http.py) keeps requests on the reader's browser origin. It adds the reader styles and scripts only to the dashboard. Maps, reviewed records, timelines, questions, research, searches, answers and source downloads go to port 8769. Reader image previews reuse the source registration checks and attached archive from the same checkout. The original site can run without the reader.

For the public Mac installation, use the [dual-interface deployment guide](../municipal_website/deployment/macos/DUAL-SITE.md). Both public interfaces use the same approved resident release. The local launcher is for development.

## Starting and stopping

[start.py](start.py) reuses ports 8767, 8768 and 8769 and starts missing dependencies from the attached website checkout. It verifies the archive path with the backend. It stops only processes that it started when it exits. If the shared server goes away, requests fail visibly until it is back. The reader does not use the earlier private runtime, ports 8891 and 8892, or the former map synchronization script. Existing private files can stay in place.

A reader worktree without attached data defaults to the primary Git checkout. To use a different installation set `MUNICIPAL_INPUTS` to its absolute root, with data and dependencies installed as described in the [website setup](../../README.md). The selected installation must also be the one running on port 8769. Avoid starting a second copy on those ports.

## Checking a municipality

From this directory run the following commands with the website's Python 3.14 environment and globally installed Playwright.

```sh
python3 -B start.py --check
python3 -B verification/test_shared.py -v
python3 -B verification/check_shared.py
export NODE_PATH="$(npm root -g)"
node verification/map-sync/check-reader.cjs
node verification/check-sources.cjs
node verification/check-answers.cjs
node verification/check.cjs
```

The local tests simulate new files, revisions without restart, unavailable services, request routing, source integrity and process ownership. The live comparison reads the decision registry in read-only mode, compares published IDs across municipalities and checks map coverage against the published geography table. A city can have decisions and no published map edition. Both sites should then return the same empty geography response. Adding a municipality's reviewed geography remains a data publication step.

The browser examples use Katzrin questions and sources. For another municipality use its own reviewed IDs, evidence and expected places. Compare the selected decision, related decisions and timeline separately. Matching responses establish delivery, without establishing that a location or interpretation is correct. Live aerial imagery still depends on GovMap.
