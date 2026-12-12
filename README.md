# Municipal website

The progress timeline, decision dashboard, search, map integration, source explorer, graph, and evidence viewer run from this repository. Python dependencies are in [requirements.txt](development/municipal_website/requirements.txt). The dashboard components moved from the working copy of the Municipality project. The original source identifiers and reviewed checksums are preserved.

## Start a checkout on this Mac

Use Python 3.14 and run these commands from the repository root.

```sh
python3.14 -m venv development/municipal_website/.venv
development/municipal_website/.venv/bin/python -m pip install -r development/municipal_website/requirements.txt
development/municipal_website/.venv/bin/python attach-local-data.py /Users/igor/Desktop/projects/DocSegmantation
development/municipal_website/.venv/bin/python start-local.py
```

Open the [Katzrin rehabilitation-planning record](http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&scope=record%3Aintake-kz-rehab-planning&event=record-intake-kz-rehab-planning&record=intake-kz-rehab-planning). The launcher starts the local services on ports 8767, 8768, 8769, 8770, 8785, and 8794. Each port must be free. Press Ctrl+C to stop the services started by the launcher.

GovMap uses `GOVMAP_API_KEY`, an existing key file identified by `GOVMAP_KEY_FILE`, or a one-line key in `development/municipal_website/.local/govmap-key`. Live AI answers use the existing `qwen3.8:27b-q4_K_M` Ollama model at port 11434.

[runtime-data.json](runtime-data.json) lists the database, source, and evidence locations paired with the code. The local setup links the established archive and makes private snapshots of the two writable caches. Saved references resolve against the attached archive so a verified backup can be restored in another folder.

The attachment step also checks the Katzrin narrative editions. When an attached progress database predates them, it prepares a checkout-local copy from the archived municipal sources and the reviewed evidence in this repository. The source archive is preserved. The [Katzrin research page](http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin) opens the corresponding questions and decisions.

## Check a progress timeline release

Data attachment checks saved local story references before switching the checkout to a new database. A decision can belong to another topic in the same municipality. To check a candidate before attaching it, run `python -m development.municipal_intelligence_refresh.progress_expansion.release_check --database /absolute/path/to/pilot.sqlite3` from the repository root.

From the repository root, run the following regression, collection, and browser checks. The last two use the website running on port 8769. The browser check uses the globally installed Playwright package with Chromium and WebKit.

```sh
development/municipal_website/.venv/bin/python -m unittest discover -s development/municipal_website/verification/decision-timelines -p test_progress_release.py
development/municipal_website/.venv/bin/python -m development.municipal_intelligence_refresh.progress_expansion.release_check --origin http://127.0.0.1:8769
NODE_PATH="$(npm root -g)" node development/municipal_website/verification/decision-timelines/check-progress-release.cjs
```

The collection check compares the served story membership and decision order with the database. A skipped story fails this check even if the endpoint returns HTTP 200. The browser check opens the homepage and a bookmarked question.

## Restore the data backup

Download the manifest and its encrypted volumes. Install `age` 1.3 or newer and `zstd`. Save the recovery key on its own line in a private file and use its path for `KEY_FILE`. Run `python3.14 restore-backup.py DOWNLOAD_FOLDER NEW_DATA_FOLDER --identity KEY_FILE`. The restore checks the volume and file checksums before moving the restored files to the destination.

Pass `NEW_DATA_FOLDER` to `attach-local-data.py` in the startup instructions. Configure GovMap and Ollama for the host before using their live features.
