# Phase 3A Reader P0 checks

Run this alongside the permanent D1–D8 suite. The runner accepts trusted Reader packages, never installs them and does not authorize a release. Use the Mac host and dependencies described in [the regression instructions](../regression/README.md). Allow 20–25 GiB of additional memory and about 20 GiB of temporary disk space for sequential APFS clones, private models and browser profiles. Check free memory and space first. Keep this process in the foreground. The private clock and test identities must never point to a shared service.

## One command

From the repository root, set absolute paths in CANDIDATE, PREVIOUS, RUNTIME and OUTPUT. OUTPUT must be new. Obtain SHA256 and PREVIOUS_SHA256 independently from the two approved build receipts, not by trusting the folders under test. RUNTIME is the existing private preview JSON with local models and key paths. Use the Python environment from the permanent regression suite.

```sh
NODE_PATH="$(npm root -g)" /Users/igor/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python -B -u \
  "$PWD/development/municipal_reader/verification/p0/run_p0.py" \
  --candidate "$CANDIDATE" --sha256 "$SHA256" \
  --previous "$PREVIOUS" --previous-sha256 "$PREVIOUS_SHA256" \
  --runtime "$RUNTIME" --output "$OUTPUT"
```

The default is loopback-only with external browser requests intercepted. Supply the following additional inputs for a complete qualification. Absent external evidence or credentials block acceptance. Use a dedicated sandbox, no public production hostnames, no live credentials and no real resident account.

* G1 takes `--attestation "$ENVELOPE" --key "$TRUSTED_PEM" --hosts "$PRIMARY" "$SECONDARY"`. Use a trusted, independent installation inspector. The public key comes from QA configuration. The envelope contains base64 payload and signature fields. Verify an RSA/SHA-256 signature over the raw UTF-8 JSON payload using OpenSSL. Required fields are listed below.
* G2 takes `--google "$GOOGLE_STAGE"`. Supply a private JSON file naming two isolated HTTPS origins with a qa, stage, staging or test DNS label, the authorized candidate manifest digest, and one designated Google test email. Example keys are `authorized_isolated_staging` (true), `origins` (two origins without paths), `manifest_sha256` and `test_email`. Register each exact origin plus `/_account/google/callback` on a staging-only OAuth client. The server owns the credentials. No secrets or cookies go into this file. Provision fresh Google consent for both origins. A QA operator signs in and denies or grants the real consent prompt as directed in the headed Chromium window within three minutes. The test verifies the redirect, callback, decision, session, reload and logout. A provider challenge or lack of consent cannot be credited. With Google disabled the two cases per host check absence from decision and account entry points. Do not use a simulated callback as provider evidence.

The signed installation payload must contain the actual installed manifest_sha256, commit, snapshot, models (tag to digest), inventory_sha256, hosts (both names to observed editions), receipt (service-observed commit, snapshot, models, manifest_sha256), scope_approved=true, preview_only=false, ready=true, issued and receipt_time (Unix seconds, at most 15 minutes old). The inspector must rehash the entire installed site and model store and sample the two live host identities. Compute inventory_sha256 from the observed path-to-hash map with identity.inventory_hash. An input package or a local rehearsal receipt cannot sign for the installed service.

## Scope and interpretation

* G1 pins candidate bytes and model content before crediting both private Reader routes. It separately requires release approval and signed installation evidence.
* G3 runs the packaged switch function with isolated links, private processes and gateway probes replacing privileged service management. Both virtual hostnames terminate at the loopback gateway. Sample the page and session repeatedly, both full assets and a real search, with boundary checks before and after each transition. A signed-in Chromium tab navigates during each switch and reopens the same account afterward. On handoff-capable packages, rejection is injected after the real citation warm-up. Legacy packages withhold gateway readiness. This does not measure public tunnel downtime.
* U2 uses desktop Chromium, mobile Chromium and mobile WebKit. Interrupt the first presentation or timeline response after a 1024-byte prefix. Require an automatic replacement or a single visible recovery action, matching full payload hashes, successful selection, history and direct entry. The separate direct-entry check loads a cold page and a new returning tab in the same context. It uses a local reject-only proxy for external requests so that normal browser caching remains enabled. In the fault test Playwright routing disables HTTP cache. No cold network benchmark is implied.
* U3 releases three real requests together from separate profiles within 250 ms. Each answer must match a previously reviewed question, text, linked page and original bytes. The three references in controls.json reuse unchanged audit judgments. Review changes independently. A busy or timed-out search can use one visible retry after 1.5 seconds. Its first result and balance remain recorded. An additional injected busy control verifies the retry path even if no actual contention occurs.
* G6 uses guest, registered and member limits of 10, 20 and 100. Advance private account and gateway clocks, prepare limit-minus-one with the real reservation API, then use the UI at each boundary. Check guest trial expiry, Jerusalem midnight, minute throttling, last-credit contention, requests versus grants, persisted account use and saved projects, revocation, logout and session expiry. A local test helper applies membership decisions with the packaged administrative operation. No payment or administrative login is simulated. The throttle cohort spends six credits through the same browser context before submitting from an already open tab. The visible retry balance must match server state.

Inspect results.json, events.jsonl, probes.jsonl and failure or recovery screenshots. Entries inherit the release, snapshot and device definitions from results.json. All P0 checks are mandatory. Exit zero requires all passes and clean shutdown. FAIL, BLOCKED and INCOMPLETE are distinct non-passing states. Execution errors also block. Retain first attempts, including failed network transfers, separately from permitted recovery. Never reuse an output folder.

Run offline checks with `python3 -B test_p0.py -v` in this directory. They check the inventory and signed proof using a disposable test key. They do not attest an installation.

## Private stable-supervisor rehearsal

Use two handoff-capable packages, distinct manifest and edition pins, matching account modes, an unprivileged Apple Silicon runtime and at least 24 GiB available for a second worker. The runner keeps the original checks and exercises the packaged listener, worker receipt, controller, handoff, drain and rollback. Lab workers use verification mode with isolated account state and two virtual hosts. A disposable RSA key signs only domain-separated preview pins. No operator signature, installation, tunnel, production traffic or Google callback is used. G1 approval and installation remain independent mandatory checks.

Each transition verifies the old and new boundaries and samples the listener during preparation. Check the route, manifest header, edition, both complete asset hashes, active account, answers, exact remaining allowances and signed-in Chromium tab. Six searches per transition share the real minute limit. The pause between cases is outside the measurement. Unexpected failures and missing probes block acceptance. Retain events, probes, worker logs and supervisor receipts in a new output directory.

For disjoint development and deployment changes, prepare the two preview packages with the command below. Run from a checkout containing both Git objects. Use full commit IDs, trusted retained packages, expected manifest hashes and a new directory on the same APFS volume. The helper does not merge branches. The deployment tree supplies the supervisor and the rollback code. Data files in the candidate remain byte-identical.

```sh
mkdir "$PAIR"
"$PYTHON" -B "$PWD/development/municipal_reader/verification/p0/combine.py" \
  --development "$DEV_COMMIT" --deployment "$DEPLOY_COMMIT" \
  --candidate "$INPUT" --sha256 "$INPUT_SHA256" \
  --previous "$ROLLBACK_INPUT" --previous-sha256 "$ROLLBACK_INPUT_SHA256" \
  --output "$PAIR" --distinct-transport
```

Use distinct compatible retained editions when available and omit `--distinct-transport` in that case. When only one compatible dataset exists, supply the same retained package and pin twice and include this flag. It appends whitespace only to the private rollback publisher JSON, checks parsed equality and recomputes the edition. This exercises version confusion with two code revisions and distinguishable data bytes. It does not qualify a historical installation. Inspect `packages.json`, verify the pins separately and supply the resulting candidate and previous directories to the standard P0 command above. Never pass a preview fixture to an installer.
