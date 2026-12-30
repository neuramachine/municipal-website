# Municipal reader

Run [start.command](start.command) to open the [unified resident website](http://127.0.0.1:31990/). Port 31982 supplies the managed backend. Browser visits to the old Katzrin Reader page redirect to the unified site. Bookmarks for other listed municipalities still use the [local archive](http://127.0.0.1:31981/progress-timeline/).

## Local updates

Refresh the unified page after editing the preview. The managed backend watches its own source tree. After about three quiet seconds the launcher updates assets or starts a fresh worker and checks it before switching traffic. A failed edit leaves the previous version serving. Existing requests finish on their original worker. The account store, loopback ports and dedicated Ollama on 31984 stay in place.

From this directory check the running checkout, port and content hashes with the following command. It does not start or restart a server.

```sh
../municipal_website/deployment/macos/local-rag.command --check
```

[The source list](dev/sources.py) covers the Reader and website modules and assets, gateway and account code, retrieval and synthesis, local lookups, context map, geography and shared catalog dependencies. The launcher also tracks the local credential files, encoder receipt and desk settings. It skips generated results, test directories, SQLite activity, logs and document archives. The application runs from a private copy of the selected files so a failed edit cannot change a lazy import. The launcher uses the installed Node executable to check changed JavaScript. Changes to the supervisor itself or the launch environment take effect on the next launch.

For controlled QA, use three free consecutive ports outside 31981–31988. For example, the following command uses a separate local account store, backend and model service. It fixes the application files at startup and omits development diagnostics and browser refresh. Check memory before running a second model pair. Stop only your own terminal instance with Ctrl-C.

```sh
../municipal_website/deployment/macos/local-rag.command --port 32042 --no-reload
```

Omit `--no-reload` to test the watcher on an isolated port. The archive on 31981 remains separate. These options apply only to the development launcher. Public, staging and qualification servers do not start the watcher.

## How development data is loaded

- The [local launcher](../municipal_website/deployment/macos/local_rag.py) runs the current checkout's code with the approved resident data selected in the weekly workspace. It verifies the release manifest and loads the matching search indexes and reviewed website additions. It watches the configured `weekly-release/config.json` package, its `release.json` and the reviewed web pointer under `state/<city>/current.json`. Only an approved package that passes the existing manifest, source, index and web checks can take over. Candidate directories are never searched.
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
python3 -B verification/test_reload.py -v
python3 -B verification/check_shared.py
export NODE_PATH="$(npm root -g)"
node verification/check-development.cjs
node verification/map-sync/check-reader.cjs
MUNICIPAL_READER_PORT=31981 node verification/check-sources.cjs
node verification/check-answers.cjs
# Use the isolated --port 32042 --no-reload instance described above.
# Keep the archive on 31981 and the unified Reader on 31990 for the return trip.
../municipal_website/deployment/macos/local-rag.command --port 32042 --no-reload --check
MUNICIPAL_READER_PORT=32042 node verification/check.cjs
```

The local tests simulate new files, revisions without restart, unavailable services, request routing, source integrity and process ownership. The live comparison reads the decision registry in read-only mode, compares published IDs across municipalities and checks map coverage against the published geography table. A city can have decisions and no published map edition. Both sites should then return the same empty geography response. Adding a municipality's reviewed geography remains a data publication step.

The browser examples use Katzrin questions and sources. For another municipality use its own reviewed IDs, evidence and expected places. Compare the selected decision, related decisions and timeline separately. Matching responses establish delivery, without establishing that a location or interpretation is correct. Live aerial imagery still depends on GovMap.
