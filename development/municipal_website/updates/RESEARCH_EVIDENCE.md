# Private Katzrin evidence supplement v1

This is a read-only addition to the existing offline History. Keep the existing Reader, retained website routes and resident revision pipeline running independently. Never install the candidate as a replacement for them. Only use a digest supplied by the producer through a trusted channel. The files are private operator material and contain two different access levels. Do not feed the file or a flattened inventory to a model.

## Open from the offline search process

Use the normal authenticated History from the combined session. Make the producer module available after the consumer's offline_search and updates directories on PYTHONPATH. Open against the matching current private export. An incompatible Edition, changed grant or moved candidate is an error. Fail closed and rebuild the supplement before reusing it.

```python
from pathlib import Path
from research_evidence import View

root = Path('/Users/igor/Desktop/projects/DocSegmantation/runs/website-updates/research-evidence-v1/candidate')
pin = '8ca4aec87c48ffbd1230ee15a276bb2192ead4b8220d5e0042c7a859842e4ac7'
view = View(root, pin, history)
inventory = view.inventory()
for key, (revision, dependencies) in inventory.items():
    if key.startswith(('research-answer:', 'assertion:')):
        packet = view.bundle(key)
        root_record = packet['records'][key]
        # Preserve the packet and its exact revision for verification.
        if key.startswith('research-answer:'):
            spans = view.mappings(key)
view.guard()
```

Call guard() again before any release of cached material, including a model answer or a citation. Discard a session on failure. The default local mode requires admission of every supporting page by continuing_evidence.page_grants plus the signed and current research and Reader grants. A separate View with lookup=True is for private inspection only. Do not use those rows, their routing text or embeddings for model input. Keep mode and private edition in cache identities. Neither mode permits external inference, publication or quoting original text. The old Reader's own quotation rules remain in force for its own evidence.

## Meaning and scope

- **research-answer** is an attributed, independently reviewed Hebrew account. Preserve answer, limit, effect, when, role, event_date, deadline, change and coverage together. The claim field is a proposition under examination. It can be false. Empty fields establish nothing. Whole-answer support is limited to the authored question. This is private proposed copy.
- **assertion** is a reviewed interpretation. Keep statement, subject, limit, facets and scoped gaps together. direct, context, qualification and contrary reference checked passages by their function. requires lists the other findings that must travel with it. relation is an authored account of their connection. A shared topic, page or citation does not prove one. Preserve contradictory constraints even when only one side matches a query.
- **checked-passage** is a dependency. Its suffix is the resident-fact digest over the verified passage, including its original wording. The payload provides the exact checked English, limitations, review ID, original digest and physical page coordinates with PDF, grant, renderer and image hashes. It is neither a standalone assertion nor a quotation license. Reopen an original only through the separate authorized Reader source interface.
- **mappings(answer_key)** returns assertion IDs and exact Python Unicode [start,end) spans on named fields of that answer version. Check span_digest against the slice. Mappings can be partial. An anchor invalidates the dependent interpretation when an answer changes. It does not pull the rest of the answer into proof. For legacy passages without reviewed anchors, do not guess which sentence a citation supports.
- **Gaps** distinguish explicit_negative, document_absence, unresolved, conflicting, unexamined and restricted. Preserve the specific scope, detail and possible resolution. An explicit refusal may itself be a documented finding. A missing source or silence never establishes that an event did not happen. No completeness judgment transfers to a different question.
- **historical()** passes through the existing History.rows unchanged. Continue using the existing website and explanation projectors with their source and permission rules. This preserves historical_unlinked, referenced accounts and authored relationship explanations. A bare relationship or navigation edge confers no evidence. Keep the existing source, interpretation and quotation routes distinct.

## Refresh and provenance

Use view.delta(previous_inventory) against the previous inventory of the same mode. Values are [state, old_revision, new_revision, affected_by_dependency]. Reuse only unchanged entries whose last flag is false. Remove withdrawn records and refresh every dependent marked dirty before serving. Keep dependencies in that comparison even if a row is not an index root. Use a separate comparison for the existing historical route.

The producer runs study(job, base, packet) on a completed signed private proposal, then stage(root, studies, history, previous=prior_pin) in its own dedicated private directory under runs/website-updates, outside content. Pass one current study per case. The stage function writes immutable versions and an evidence-head.json in that directory only. A changed head invalidates earlier views. Use the whole current set on replacement. Omit withdrawn jobs and include the verified replacement. Reclassification and permission changes require a fresh check. Never carry forward rows by title. The producer can reuse verified readings but cannot silently reinstate a stale grant. On a failed check, keep the affected supplement unavailable.

For future on-demand jobs, resident_dispatch.request accepts private_evidence=True at preparation. Its default is off. This binds private-v1 to the desk before signing. Both writers propose optional findings independently. Disagreements can be reconciled by the existing referee using the original page images if that turn is already needed and space permits. Unresolved differences cannot supply support. No extra worker request, retry, budget or changes to previous signatures are required. The final copy check remains separate. If no findings qualify, the verified answer and whole-answer coverage still work.

The example candidate combines the four bounded Phase 27 mixed studies and the completed mixed recovery. Other model variants are separate audit observations. The extra 15 assertion mappings were reviewed separately on the original pixels for two legacy deliveries. The new signed prompt path has only been exercised in scripted tests. Evidence eligibility is not an answer-quality score.

## Reproduce privately without inference

Use the project environment and matching current archive, grants and installed replay releases. The included driver recreates the experimental verifier from trusted private checkout sources and reviewed role changes. It never imports a worker from a job. It uses temporary local Reader state with no listener, model loading, dispatch, shared cache replacement or release change.

```sh
umask 077
cd /Users/igor/Desktop/projects/DocSegmantation
export D="$PWD/development/municipal_intelligence_refresh"
export U="$HOME/.codex/worktrees/katzrin-dual/website-updates/development/municipal_website/updates"
export R="$HOME/.codex/worktrees/katzrin-dual/offline-evidence-delivery/development/municipal_website/updates/offline_search"
export B="$PWD/runs/website-updates/research-evidence-v1"
export PYTHONPATH="$U:$U/..:$D:$D/decision_pipeline:$PWD:$PWD/.venv/lib/python3.14/site-packages:$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/lib/python3.14/site-packages"
export PYTHONDONTWRITEBYTECODE=1
.venv/bin/python "$B/verify.py"
.venv/bin/python "$B/consume.py"
```

verified.json links source assessments and the checked candidate. accounting.json records one disposition per checked passage per study and mode. Eligible means required by an approved root. Duplicate means an identical repeated fact. Restricted means outside the relevant authorization. Unresolved includes pending document disposition. Withheld means no usable reviewed root in that mode, including when dependent pages are blocked. No one of these counts measures discovery or answer accuracy.
