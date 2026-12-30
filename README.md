# Municipal website

The progress timeline, decision dashboard, search, map integration, source explorer, graph, and evidence viewer run from this repository. Python dependencies are in [requirements.txt](development/municipal_website/requirements.txt). The dashboard components moved from the working copy of the Municipality project. The original source identifiers and reviewed checksums are preserved.

## Check the current Reader and GovMap

Run the [regression suite](development/municipal_unified/check-regression.cjs) from the website root after a change. It uses the existing global Playwright installation with Chromium and WebKit. The default and full runs need the managed Reader on port 31982 and the unified preview on port 31990. Use `development/municipal_unified/start.command` to start them on the development Mac.

```sh
export NODE_PATH="$(npm root -g)"
node development/municipal_unified/check-regression.cjs
```

| Mode | What runs |
| --- | --- |
| `--offline` | The actual map host and viewer with controlled SDK responses, an isolated clock and no server, credentials or internet. |
| Default | Offline tests, source and edition checks, responsive Reader and layer workflows, and the unchanged exact comparison against approved images. Uses the local edition and guest browser contexts. |
| `--full` | Adds startup and retry, broader Reader interactions, live GovMap timings, all brief layouts, geometry, area studies, discovery, map continuity, resident entry and recovery, and question history. Requires working GovMap access. The [municipality release runner](development/municipal_website/deployment/verification/AUTOMATIC_REVIEW.md) runs this mode before handoff. |

For a manual full run set `MUNICIPAL_PYTHON` to the account server's Python and `MUNICIPAL_READER_QUESTIONS_FIXTURE` to the absolute path of the private approved Reader response in the [qualification guide](development/municipal_website/deployment/verification/AUTOMATIC_REVIEW.md). Run `node development/municipal_unified/check-regression.cjs --full` with the same `NODE_PATH`.

Each failed check gives a nonzero exit. A preview mismatch stops the browser workflows. For rendering changes also follow the [before and after capture procedure](development/municipal_unified/UI.md). The suite never writes or approves reference images.

The [fixtures](development/municipal_unified/regression/) change only disposable browser sessions. Layout cases exercise short, long and missing notes, mixed-direction numbers, keyboard focus, source errors and retry. The map tests drive every embedded layer in the current menu, check external links separately and inject one extra layer. Register new layers in the product catalogue as usual. The sweep discovers them automatically. A fixture acknowledgement checks the Reader's handling of the alias and selection. It cannot establish provider availability or geographic coverage.

For live timings alone, run `node --test development/municipal_unified/regression/live-govmap.cjs` with the same `NODE_PATH`. It observes normal SDK traffic, tests layer 405, panning and aerial imagery, and retains a failed first selection even if the visible retry works. Timings describe one run per browser. The checks use 35 seconds for startup, 10 seconds for a layer change and 15 seconds for a pan or imagery change.

## Start a checkout on this Mac

Use Python 3.14 and run these commands from the repository root.

```sh
python3.14 -m venv development/municipal_website/.venv
development/municipal_website/.venv/bin/python -m pip install -r development/municipal_website/requirements.txt
development/municipal_website/.venv/bin/python attach-local-data.py /Users/igor/Desktop/projects/DocSegmantation
development/municipal_website/.venv/bin/python start-local.py
```

Open the [Katzrin rehabilitation-planning record](http://127.0.0.1:8769/progress-timeline/?research=1&municipality=municipality-katzrin&view=records&scope=record%3Aintake-kz-rehab-planning&event=record-intake-kz-rehab-planning&record=intake-kz-rehab-planning). The launcher starts the local services on ports 8767, 8768, 8769, 8770, 8785, and 8794. Each port must be free. Press Ctrl+C to stop the services started by the launcher.

GovMap uses `GOVMAP_API_KEY`, an existing key file identified by `GOVMAP_KEY_FILE`, or a one-line key in `development/municipal_website/.local/govmap-key`. Live AI answers use the existing `qwen3-vl:8b-instruct-q4_K_M` Ollama model at port 11434.

The local evidence-search patch also requires `ollama pull bge-m3:latest` for multilingual passage embeddings. It reads admitted original documents, preserves table column labels, HTML contact rows and form links, and caches source text and vectors under the checkout's `.local` directory. The first index build can take several minutes; warm the index before serving users. Answer generation receives at most four source references and 6,000 excerpt characters in total. For undated questions, the 8B model selects existing numbered passages from a diverse list of official web pages before the fixed answer step. No generated text becomes source evidence. The answer model and prompt are separate from the retrieval encoder. Keep both models available in Ollama to avoid reloading between search and answering.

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

## Update the public Katzrin site

For `municipalityguide.org`, follow the [Mac release guide](development/municipal_website/deployment/macos/RELEASE.md). A Git push needs no data export. For a deployment, check for local data changes before choosing whether to reuse the approved snapshot.

## Start the private Katzrin cloud preview

Stage the checked-out repository as `site/` in a private directory on the Linux GPU host. Restore the matching municipal data, map edition, and search catalog into that checkout. The staging directory also needs `.venv/` with the website requirements, `runtime/` with Ollama 0.40.21 and its CUDA 12 backend, the two pinned models in `models/`, and the `cloudflared` binary. Set `GOVMAP_KEY_FILE` to the private key file for the preview and keep `preview-config.json` private with an `authorization` field containing the full Basic authorization header value.

After verifying the staged files and writing `verified` to its `status` file, start the preview with `sh site/development/municipal_website/deployment/start-preview.sh "$PWD"` from the staging directory. The launcher saves the temporary URL in `preview-url.txt`. Signed-in visitors see the starting page until the GPU models, cited answer, source PDF, and map record pass their checks. Readiness is saved in `preview-ready.json`.

The preview prepares the dashboard, resident answers, and map data once at startup to speed up page loads. Restart after updating the staged data so visitors get the new edition.

For a model host configured for ten concurrent requests, start the website with `MUNICIPAL_AI_MAX_CONCURRENT=10`. The default is one. Set Ollama parallelism and memory capacity on the model host separately. Requests beyond the website limit receive the existing busy response. The website limit counts admitted visitors; set `OLLAMA_NUM_PARALLEL` independently on the Ollama server to control model slots.

Set `MUNICIPAL_AI_SHARE_REQUESTS=1` to share identical passage selections and answers in this website process. Search and citation construction run for each request. The cache checks the installed model digest and the exact model input, municipality, and selected record. Up to 256 successful generations are kept for five minutes. Leave the variable unset to disable sharing.

## Local validation changes

The final answer instructions and four-source / 6,000-character evidence budget remain unchanged. The answer output ceiling is 512 tokens, allowing lists and contact details to finish. Longer output is not a guarantee of factual accuracy.

Catalog membership remains pinned by default. To prepare a separate local refresh, run `development/municipal_website/refresh_catalog.py --config OLD_CONFIG --source CORPUS_SQLITE --output NEW_DIRECTORY --municipality REGISTERED_NAME`. It preserves the old snapshot and owner database, and updates metadata only for the selected municipality. Set `MUNICIPAL_CATALOG_CONFIG` to the resulting `catalog.json` only when explicitly testing that snapshot. Existing path, SHA-256 and current exclusion checks still apply. The refreshed catalog is not enabled by default: its retrieval quality needs separate qualification.
