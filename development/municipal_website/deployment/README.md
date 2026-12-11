# Deployment readiness tests

Both the CUDA preview and the public Mac gateway check the running loopback origin before writing Ready. `readiness.py` checks the saved questions and menu references, then runs headless browser tests. The Mac release also verifies that the bytes served for the timeline match the package manifest and checks the archived bytes for the answer sources required by the release. The Ready receipt records the Git revision, the timeline SHA-256, and the browser checks that ran. A failed check leaves the gateway unready. The Mac updater restores the previous release when the candidate fails readiness.

The coverage check compares both Katzrin menus and the linked answers for each published decision against the reviewed question data. The Mac builder captures `resident/question-coverage.json` before it filters the sources. The CUDA preview uses the checked-out reviewed timeline. Titles, audience, answer availability, and saved answer IDs must agree. To check for a mismatch, use the reviewed reference from before filtering. A copy of the filtered candidate cannot detect omissions. The browser also checks the rendered menus and opens an answer from the District 12 branding decision.

For the Mac release, capture `packing-parity.json` from the reviewed development server with `deployment/packing_parity.py`. Add the audited catalog IDs, any specifically approved additions, the required source digests and the sampled PDF digests to the captured reference. Include it among the builder's raw exports. The startup gate compares the served decision, timeline, story, context-document and map data with that reference, verifies PDF bytes and checks that GovMap renders for District 12.

## Browser setup

Install the Python packages from `development/municipal_website/requirements.txt`. On the Mac host, install Google Chrome system-wide in `/Applications` so the service account can launch it. On the CUDA host, prepare headless Chromium from the verified staging directory before starting the preview.

```sh
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright" .venv/bin/python -m playwright install --with-deps --only-shell chromium
```

Use the preview launcher with that staging directory. Its default browser cache matches the command above. The preview reads its full Git commit from `current-update.json` or `preview-config.json`. An unavailable browser or a missing revision fails readiness.

## Add a regression case

Add a named function to `BROWSER_CASES` in `readiness.py`. Use a stable question or decision ID and assert the content or interaction that failed. Exercise the running site through its loopback origin. Use verified source identifiers for citation checks and keep real user requests and secrets out of the test fixtures. For a data contract failure, add a failing input to `test_readiness.py` as well.

Run this suite against a running Mac candidate's loopback gateway before updating the installed service. Point `--package` to the directory that contains its `release.json`. At startup the Mac service uses a temporary loopback gateway while the public gateway stays closed.

```sh
python development/municipal_website/deployment/readiness.py http://127.0.0.1:29070 --package /absolute/path/to/release
```

Run the same script against the CUDA origin with `--reference` pointing to the original `site/progress-timeline/reviewed.json`. After the switch, check the public hostname separately to verify the tunnel and public gateway.
