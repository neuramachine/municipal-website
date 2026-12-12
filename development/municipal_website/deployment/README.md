# Deployment readiness tests

For updates to the public Katzrin site, use the [Mac release guide](macos/RELEASE.md) to choose between reusing approved data and exporting changes. A Git commit or push alone needs no export.

Both the CUDA preview and the public Mac gateway check the running loopback origin before writing Ready. `readiness.py` checks the saved questions and menu references, then runs headless browser tests. The Mac release also verifies that the bytes served for the timeline match the package manifest and checks the archived bytes for the answer sources required by the release. The Ready receipt records the Git revision, the timeline and packing reference checksums, and the browser checks that ran. A failed check leaves the gateway unready. The Mac updater restores the previous release when the candidate fails readiness.

The coverage check compares both Katzrin menus and the linked answers for each published decision against the reviewed question data. The Mac builder captures `resident/question-coverage.json` before it filters the sources. The CUDA preview uses the checked-out reviewed timeline. Titles, audience, answer availability, and saved answer IDs must agree. To check for a mismatch, use the reviewed reference from before filtering. A copy of the filtered candidate cannot detect omissions. The browser also checks the rendered menus and opens an answer from the District 12 branding decision.

Both launchers require `packing-parity.json`. Reuse the matching reviewed reference for a verified code-only release. For a new data snapshot, capture it from the reviewed development server before filtering. The check compares decisions, timeline events and links, stories, source cards, map data and sample GovMap requests with the reviewed edition.

```sh
python development/municipal_website/deployment/packing_parity.py http://127.0.0.1:8769 /absolute/path/to/packing-parity.json
```

For a new Mac reference, add the audited catalog IDs, specifically approved additions, required source digests and sampled PDF digests. Put the reference alongside the matching raw exports. The builder checks those exports against it, copies website code directly from the specified Git commit and writes a manifest with a checksum for every package file. Before a new Mac release starts serving, `katzrinctl setup` or `update` compares it with the running reviewed loopback site and runs the Ready gate on a separate origin. The production startup gate repeats the browser, citation and GovMap checks.

Run the deployment regression tests from the repository root.

```sh
python3 -m unittest discover -s development/municipal_website/deployment -p 'test_*.py'
```

For the CUDA preview, put the captured reference beside `preview-config.json` before launching. Refresh the reference from the reviewed server when expected content changes.

## Browser setup

Install the Python packages from `development/municipal_website/requirements.txt`. On the Mac host, install Google Chrome system-wide in `/Applications` so the service account can launch it. On the CUDA host, prepare headless Chromium from the verified staging directory before starting the preview.

```sh
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright" .venv/bin/python -m playwright install --with-deps --only-shell chromium
```

Use the preview launcher with that staging directory. Its default browser cache matches the command above. The preview reads its full Git commit from `current-update.json` or `preview-config.json`. An unavailable browser or a missing revision fails readiness.

## Add a regression case

Add a named function to `BROWSER_CASES` in `readiness.py`. Use a stable question or decision ID and assert the content or interaction that failed. Exercise the running site through its loopback origin. Use verified source identifiers for citation checks and keep real user requests and secrets out of the test fixtures. For a data contract failure, add a case to `test_readiness.py` or `test_packing_parity.py` that fails when the content is omitted or altered.

Run this suite against a running Mac candidate's loopback gateway before updating the installed service. Point `--package` to the directory that contains its `release.json`. At startup the Mac service uses a temporary loopback gateway while the public gateway stays closed.

```sh
python development/municipal_website/deployment/readiness.py http://127.0.0.1:29070 --package /absolute/path/to/release
```

Run the same script against the CUDA origin with `--reference` pointing to the original `site/progress-timeline/reviewed.json` and `--packing-reference` pointing to the captured packing reference. After the switch, check the public hostname separately to verify the tunnel and public gateway.
