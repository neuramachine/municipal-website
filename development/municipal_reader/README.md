# Municipal reader

Open [the development Reader](http://127.0.0.1:31982/progress-timeline/) or run [start.command](start.command). Katzrin opens by default. Select a different municipality to open the [live archive](http://127.0.0.1:31981/progress-timeline/) in the same tab. Select Katzrin to return. The sources and updates panel also links to the current local document archive, including files that are outside the approved edition. A local bookmark for another listed municipality opens the matching archive city and retains its record and question.

## How development data is loaded

- The [local launcher](../municipal_website/deployment/macos/local_rag.py) runs the current checkout's code with the approved resident data selected in the weekly workspace. It verifies the release manifest and loads the matching search indexes and reviewed website additions. Restart this local service to change its base edition.
- The multi-city archive uses [reader_http.py](reader_http.py) to serve this checkout's Reader UI and forward data to the [municipal website](http://127.0.0.1:8769/). Reload to see updates published there. The two search collections stay separate.
- Use the main branch for routine Reader changes. Starting the local Reader does not publish a release.

For the public Mac installation, use the [dual-interface deployment guide](../municipal_website/deployment/macos/DUAL-SITE.md). Both public interfaces use the same approved resident release. The local launcher is for development.

## Starting and stopping

The archive adapter [start.py](start.py) reuses ports 8767, 8768 and 8769 and starts missing dependencies from the attached website checkout. It verifies the archive path with the backend. It stops only processes that it started when it exits. If the shared server goes away, requests fail visibly until it is back. The reader does not use the earlier private runtime, ports 8891 and 8892, or the former map synchronization script. Existing private files can stay in place.

A reader worktree without attached data defaults to the primary Git checkout. To use a different installation set `MUNICIPAL_INPUTS` to its absolute root, with data and dependencies installed as described in the [website setup](../../README.md). The selected installation must also be the one running on port 8769. Avoid starting a second copy on those ports.

## Checking a municipality

From this directory run the following commands with the website's Python 3.14 environment and globally installed Playwright.

```sh
python3 -B start.py --check
python3 -B verification/test_shared.py -v
python3 -B verification/check_shared.py
export NODE_PATH="$(npm root -g)"
node verification/check-development.cjs
node verification/map-sync/check-reader.cjs
MUNICIPAL_READER_PORT=31981 node verification/check-sources.cjs
node verification/check-answers.cjs
node verification/check.cjs
```

The local tests simulate new files, revisions without restart, unavailable services, request routing, source integrity and process ownership. The live comparison reads the decision registry in read-only mode, compares published IDs across municipalities and checks map coverage against the published geography table. A city can have decisions and no published map edition. Both sites should then return the same empty geography response. Adding a municipality's reviewed geography remains a data publication step.

The browser examples use Katzrin questions and sources. For another municipality use its own reviewed IDs, evidence and expected places. Compare the selected decision, related decisions and timeline separately. Matching responses establish delivery, without establishing that a location or interpretation is correct. Live aerial imagery still depends on GovMap.
