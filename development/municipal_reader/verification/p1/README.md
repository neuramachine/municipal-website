# Phase 3B Reader verification

Run alongside P0 and the unchanged D1–D8 suite. These are evidence collectors and acceptance checks. They cannot authorize production. Use trusted preview packages only. The browser runner checks the package pin and cloned inventory and uses the same private fixture as P0. Only the provider test contacts GovMap. Publisher checks are optional to execute and mandatory for acceptance.

## Inputs and execution

Start in the repository root on the native Mac verification host. Supply absolute paths. Use the existing Python environment with PyMuPDF and NumPy, global Playwright with Chromium and WebKit, Poppler pdftoppm, and an external copy of axe-core 4.10.3 axe.min.js. The browser verifies the axe digest. Supply the P0 preview runtime JSON and two trusted manifest pins. Allow approximately 24 GiB for a model pair plus browser memory. Run one private fixture at a time.

* CANDIDATE and SHA256 identify the package under test.
* BASELINE and BASELINE_SHA256 identify the retained Phase 2B package. Its original manifest is `0ba915cf9dc7e8d0dc1f969c12390056aaad571811ebf8e9f4068207dade82a7`.
* AUDIT points to the original reader-qa directory. ACCEPTANCE points to reader-acceptance. The reference files and abstention review are hash-bound. The cases are evaluation inputs only.
* OUT and CACHE are new directories. Keep CACHE private and separate. It holds disposable response bodies. RESULTS are written under OUT. Leave PUBLIC_SECONDS at zero for an offline inventory. For authorized public read-only checks set it to the approved budget in seconds, capped at 1800. Do not run the provider journey without permission to use the test key.

Run in a shell without early exit on a nonzero status. Each line is independent unless it consumes an earlier output. Keep the first output if setup fails. A browser exit of 2 indicates a non-pass or required review. Compare the full inventory even when a component failed.

```sh
umask 077
export NODE_PATH="$(npm root -g)"
QA="$PWD/development/municipal_reader/verification/p1"
mkdir "$OUT"
"$PYTHON" -B "$QA/test_p1.py" -v
"$PYTHON" -B "$QA/publishers.py" --site "$CANDIDATE/site" --output "$OUT/external" --cache "$CACHE" --seconds "${PUBLIC_SECONDS:-0}"
"$PYTHON" -B "$QA/pages.py" "$CANDIDATE/site/resident" "$OUT"
"$PYTHON" -B "$QA/compare_pages.py" "$CANDIDATE/site/resident" "$OUT"
reader_browser_check() {
  "$PYTHON" -B -u "$QA/lab.py" --candidate "$CANDIDATE" --sha256 "$SHA256" \
    --runtime "$RUNTIME" --axe "$AXE" --output "$OUT/$1" "$2"
}
reader_browser_check weekly claims
reader_browser_check navigation routes
reader_browser_check focused focused
reader_browser_check access access
reader_browser_check tasks forms
reader_browser_check devices nearby
reader_browser_check fallback fallback
"$PYTHON" -B "$QA/catalogue.py" --candidate "$CANDIDATE" --sha256 "$SHA256" \
  --baseline "$BASELINE" --baseline-sha256 "$BASELINE_SHA256" --audit "$AUDIT" \
  --acceptance "$ACCEPTANCE" --claims "$OUT/weekly/claims.jsonl" --output "$OUT/catalogue.json"
"$PYTHON" -B "$QA/summary.py" "$CANDIDATE" "$OUT"
```

## Reading the evidence

* U1 injects one failed SDK transfer, reopens the map, then runs the existing nearby workflow. Only the provider's specific cancelled catalogue exception permits one full replay. Inspect the first request sequence and any replacement. Unresolved network errors remain open even if pins worked.
* U5 and G4 keep placements and fragments, deduplicate transport, limit to six hosts, serialize each host with 750 ms spacing, stop on denial or throttling, cap bodies at 32 MB and follow at most three same-host redirects. Review changed responses, intended content, page, conflicts and fallback meaning independently. A hash match proves delivery only. Bare API roots are not evidence of broken resident actions. The fallback browser checks failed PDF events and one non-record PDF per restricted host. Form replays disable scripts, outbound requests and submission. Contact checks compare targets with published digits. An authorized sandbox receipt, dynamic form completion and remaining provider review must be supplied separately.
* U4 and U7 exercise each first decision progress target on three profiles. The desktop matrix visits every distinct decision destination and checks every question binding. Touch also samples a question of each kind. Four lanes per engine apply navigation pressure. The single-tab witnesses test a separate 3.5 second settling interval, optional issue links and multiple records. A resident-only question without a project action may have no issue. Any record must still resolve to a project in the same municipality. An absent project for an advertised project action is invalid. No claim of editorial relevance follows from structural validity.
* U6 rehashes archived sources, renders the physical pages and compares warnings to Poppler images. Inspect the pairs and resolve missing, faint or blank pages against the original before acceptance. A corrupt preview must still expose the correct file and page. The live browser injects one failed preview and checks an actual click and response in addition to independent byte verification.
* G7 compares the complete resident inventory and the weekly questions, answers, source hashes, page sets, statement bindings and navigation. Changed data, statements, negative cases or citations require independent review under the same evidence rules. Never replace the historical answer to obtain a pass. Attach the separate blind review and any adjudication to the final decision.
* G5 tests the first Tab, Enter, focus order, Escape, return focus, RTL, 320-pixel reflow, CSS enlargement and axe checks. Real iOS and Android, OS zoom, screen readers, traps and unresolved contrast or ARIA observations require independent device checks. An emulated browser does not supply this evidence.

Keep JSONL attempts, selected screenshots, warning pairs and cleanup receipts. The summary checks required IDs and rejects duplicates, missing rows, identity drift and incomplete observations. External meaning, hardware and authorized submissions deliberately remain blocked without separate verification. Preserve that distinction in the final decision. Do not treat a partial run as a release gate.
