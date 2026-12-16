# Reader regression suite

Use a trusted Reader candidate folder with its release manifest and site directory. The command below targets the retained audited build. Replace the candidate and output paths for another run. Use a new output directory each time. Run on the hosting Mac with the installed ARM64 Python environment, global Playwright with Chromium and WebKit, Ollama and the existing private preview configuration.

```sh
NODE_PATH="$(npm root -g)" /Users/igor/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python -B -u \
  /Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_reader/verification/regression/run.py \
  --candidate /Users/igor/.codex/worktrees/katzrin-dual/reader-dec16/candidate \
  --runtime /Users/igor/.codex/worktrees/katzrin-dual/specialist-preview/config.json \
  --output /Users/igor/.codex/worktrees/katzrin-dual/reader-regression/next
```

The runtime JSON supplies only the paths named `models` and `key`. The runner makes private copies of the package and model store, verifies the inventory and snapshot, starts the packaged HTTP server and gateway on loopback and uses temporary guest state. It checks model versions before submitting questions. Allow approximately 16–20 GiB of extra RAM and 10 GiB of temporary disk space. Run one candidate at a time. No public URLs, account credentials or installation rights are needed for the tests. Off-origin browser traffic is intercepted. An action test proves that clicking the named link requests the independently reviewed target. It does not revalidate the live publisher or submit a form.

For a comparison on unchanged approved data, append `--development` to stage the checkout's committed runtime with its tracked working edits. Supply any new runtime companions explicitly with repeated `--include /absolute/path` arguments. The output records the base manifest, commit, complete changed-file hashes and working edits. This is a code comparison. It does not regenerate publisher data, indexes or static dashboard content. A staged release remains the authoritative candidate for testing packaging changes.

## Interpretation

Read `results.json` in the chosen directory. Execution and acceptance have separate fields. Exit 0 requires every expected result to pass. Exit 1 means the suite finished with a functional failure. Exit 2 means evidence is incomplete, even if other failures were found. A configuration error or reused output directory stops the command. Each case has one scored attempt with no automatic retry. The scheduler spaces questions around the existing request limit. Startup waits are separate from scoring. Preserve the original run directory on a setup correction.

The three browser profiles use Hebrew, desktop Chromium, touch Chromium and touch WebKit. D6 applies to mobile. D8 runs once per candidate in Python. Each test records its expected outcome, status, reason, observation, identity, profile and attempt. Screenshot names resolve against the result directory. Synthetic control pages are created in Playwright only. The runner starts the real packaged handlers using the existing test-preview pattern. It neither invokes nor certifies deployment readiness.

| ID | Resident outcome and control |
| --- | --- |
| D1 | Activate the reviewed action from an actual answer. The saved service question provides a working control. |
| D2 | Open the exact cited copy, return, refocus search and check query, answer, citations, scroll and submission count. A native tab control has nonzero scroll. |
| D3 | Match the link selected by a resident to the opened identity, heading and reviewed answer. A correct title alone cannot establish a new answer's meaning. |
| D4 | Verify retrieved source bytes and physical page links grouped with the displayed claim. Controls cover a supported answer and an appropriate abstention. |
| D5 | Activate the skip link with Enter and check settled focus and home visibility, with a native anchor control. |
| D6 | Inspect mobile text sizing, direction, language and overflow against a responsive HTML control. The 14 CSS pixel floor is a regression threshold, not an accessibility certification. |
| D7 | Inspect network failures before DOM hiding, expand compact sources, check preview type, decode and visible alternatives. Three text cases and a working multi-PDF case are included. |
| D8 | Resolve every assignment, scenario and parent reference against the published graph. Use an independently constructed valid graph as the control. |

## Adding reviewed examples

Use `--cases /absolute/path/to/cases.json` to select another compatible fixture. Keep target identities, words, document versions, required page sets and approved evidence in the case data. Preserve both historical failures and working controls. A changed or newly worded factual answer, a replaced source or a changed basis for abstention needs a separate review before it can be credited. Use the original pages, prior hashes, blind judgment and adjudication rules. For a newly corrected selection add approved answer excerpts under `accepted` after review and retain the old rejected excerpt. Never accept a panel merely because the original failure disappeared.

The reviewed examples are bounded Codex judgments. The suite cannot infer arbitrary semantic equivalence. It checks one specific path through search, a new-tab source visit, saved questions and the cited evidence. The deployment gate, general accessibility review and full external crawling are separate.

Offline tests in this directory run with `node --test test_checks.cjs` and `python3 -B test_run.py`. They exercise valid behavior, negative mutations, duplicate or missing controls and the incomplete-run exit.

## Development comparison for this audit

The Phase 2A development run staged the tracked files and these two new runtime companions from the active working tree. To repeat that comparison while the two files are untracked, append the following flags to the command above and choose another fresh output path.

```sh
--development \
--include /Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_website/deployment/macos/reader_sources.py \
--include /Users/igor/.codex/worktrees/katzrin-dual/municipal-website/development/municipal_website/deployment/macos/action-destinations.json
```

Recheck the manifest and working-file hashes when the checkout changes. Use the recorded hashes to distinguish the tested preview from a later commit. Neither the protected installation nor the Phase 1 audit folder is a writable test target.

## Select a reference version

The default `cases.json` preserves the original audit and Phase 2A controls.
For Phase 2B use the checked-in `cases-v2.json` explicitly. From the repository root,
set CANDIDATE, RUNTIME and OUTPUT to absolute paths, with OUTPUT a new directory.

```sh
SUITE="$PWD/development/municipal_reader/verification/regression"
NODE_PATH="$(npm root -g)" python3 -B -u "$SUITE/run.py" \
  --candidate "$CANDIDATE" --runtime "$RUNTIME" --output "$OUTPUT" \
  --cases "$SUITE/cases-v2.json"
```

Phase 2B fixture SHA-256 is `edf092f3c204862cf83dc34730641d9e2f9cc58cb605d968d22e2752723190cd`.
The reviewed answer and limitation are bound to the original tender 270/2026 notice
(SHA-256 `a90994d6128f6304988a190be840ece2d9ad8de82088e67ba9de1a1cf1cce88f`).
The prior rejected answer remains disallowed. The edition pin for the exact-date
control reflects separate review of permit 5980, the registry and project schedules.
A group deadline does not establish a resident's handover day. A different edition
requires another review. Keep both physical museum pages 35 and 36.
