# Preserve evidence from interrupted Reader switches

Use the private P0 lab. The observer targets the two switching scripts from
QA revision `db4c184db0934462a403de99221f33ec91a41906`. It refuses other source
hashes and existing destinations. Keep each run in its own private directory.

Run `prepare.py` with the path to that revision's `verification/p0` directory
and a fresh directory outside the checkout. Import `run_p0` from the original
directory, then prepend the fresh directory to `sys.path` before importing
`switches`. Check that `switches.__file__` resolves inside that directory.
Run `switches.transitions(lab)` with the original staging, verification and
cleanup procedures. No approval or installation is involved.

The observer writes one HTTP probe per line to `http-live.jsonl` and each
signed-in observation to `browser-live.jsonl` under the lab output directory.
These records exclude registration responses and credentials. An unexpected
switch exception also produces `exception.jsonl` and asks the browser to
capture the recovery view before shutdown. If the browser finishes, the
observer preserves the original result as `<transition>-failure.json`.
A failed promotion can correctly leave the resident on the previous release
while the requested destination still fails its acceptance check.

Retain the original status, all partial journals and any failed worker logs.
Count a rehearsal as successful only if the unchanged checks for all three
transitions completed in that run.
