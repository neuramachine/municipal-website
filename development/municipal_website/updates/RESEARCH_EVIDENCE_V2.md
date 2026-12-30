# Private Katzrin research evidence v2

This is a separate read-only supplement. The original Reader, RAG agent, v1 candidate and their configuration stay independent. No index installation, publication, training, sharing or external inference is authorized by opening a view.

## Consumer

Use the authenticated offline History and the producer updates directory on PYTHONPATH after the consumer's modules. Take the pin from a trusted producer handoff. The private version file contains both access levels and operator metadata. Never pass it or its full inventory to a model.

```python
from pathlib import Path
from research_evidence_v2 import View, ROOTS

root = Path('/Users/igor/Desktop/projects/DocSegmantation/runs/website-updates/research-evidence-v2/candidate')
pin = '06d6b1d5c1f3b4b6a7b4461dd75e4b90fa75bccdb088cf4f7dcb1351e7ab31b9'
view = View(root, pin, history)
inventory = view.inventory()
for key, (revision, dependencies) in inventory.items():
    if key.partition(':')[0] in ROOTS:
        packet = view.bundle(key)
        if key.startswith('research-answer:'):
            links = view.mappings(key)
view.guard()
```

The default is the local model projection. A separate View with lookup=True is restricted to private inspection. Never infer, embed or rank for the model from the lookup projection. Separate caches by edition, mode, pin and revision. Call guard again immediately before release. A failed open or guard invalidates the session. Discard the affected results and reopen against stable current inputs. A moving owner database caused two rejected reads in the final check. Both subsequently passed on fresh reads. No integrity test was disabled.

Use delta(previous_inventory) on the same mode. Each value gives state, old revision, new revision and whether a dependency changed. Retire withdrawn items and refresh every affected item before use. Retain dependencies in the comparison. historical() returns the same authorized History rows. V1 consumers must import the v2 adapter explicitly to read the new format. Its answer, assertion and checked-passage keys are compatible with v1. The local migration retained 70/70 existing revisions and added 147. Lookup retained 121/121 and added 164.

## Interpretation

- A reading-set is a source navigation root. Preserve its document, job, checked passages and limits together. Each account contains selected independently checked translations, possibly from an earlier review. It is incomplete even when the researcher opened all pages. Do not treat silence as a negative. Do not count overlapping earlier readings as independent corroboration. The earlier review flag identifies historical context. No answer, status or municipal decision is inferred from the reading set.
- Checked passages carry exact PDF, rendering, image, page, grant, source-wording digest and review identity. Their English and qualifications are inseparable. No original quotation license. Reopen only via an authorized Reader route.
- An assertion carries subject, statement, limit, facets, gaps, relation and typed citations. Include all requires recursively. Keep both sides of contrary evidence. For semantics.scope equal to “within reviewed answer”, retain the whole parent answer supplied with the packet. These are reviewed clauses whose intended scope comes from the final answer. Standalone findings have independent support. A missing presentation anchor cannot supply or substitute evidence.
- A research-answer is proposed Hebrew website copy. Preserve its effect, time roles, change and limitations. A question or a proposition being checked can be false. An anchor points at a specific review, version, field and half-open Python Unicode interval. Verify the span_digest against the exact slice with inputs.digest. Links can overlap and be partial. An unlinked clause has no implied passage-level mapping.
- New structured gaps carry the examined checked-passage IDs, scope, state, detail and possible resolving evidence. Legacy gaps retain their original precision. Explicit denial, omission within a record, unresolved interpretation, conflict, unexamined material and restricted access have different meanings. A hold does not give the model permission to read the withheld material.

## Producer and replay

Use research_evidence.study with the trusted closed-job audit. Then use research_evidence_v2.stage in a separate private research-evidence-v2 directory under runs/website-updates with a candidate child. Pass the current verified selection, any eligible archive studies in priority order, the review proof hashes and the expected previous pin. Earlier studies supply additional checked pages only. Rebuild from the current selection after a change, omitting withdrawn jobs and replacing superseded versions. Never merge solely by title. The live guard covers the original, job, owner, Reader edition, grants, additional review, private head and content digest.

The historical producer and tests are private in runs/website-updates/research-evidence-v2. producer.py reconstructs the twelve closed receipts from trusted operator code, bind.prepare returns verified development inputs, and repro.py rebuilds the separate candidate. verify2.py contains the inventory, closure, graph mutation and consumer checks. The signed replies were never run against changed prompts. The recovered mappings use two independent AI assessments or previously reviewed evidence. No human approval. These development measurements cannot be used as an automatic score.

For an isolated future processor, use development/municipal_intelligence_refresh/story_evidence_v2.prepare on a new directory before signing. Its trusted configure callback installs the bounded mixed research profile before the versioned patch is applied. worker.py shows that configuration. Use the returned file digests and the isolated runtime's own processor identity in the operator plan. The private_evidence option retains the existing private-v1 request marker for dispatcher compatibility. The processor hash selects the new behavior. A marker alone on an old worker does not upgrade it. No existing job, service or signature is modified. A new signed plan is required.

The researcher chooses sources, meaning, dependencies and materiality. Source readers preserve substantive detail regardless of website space. Both investigators supply independent findings even when the website is unchanged. The referee can reconcile private disagreements without a copy disagreement. The final proofreader checks exact final wording and occurrences. Incomplete reviews, capacity holds or invalid links remain visible in the job. The revised workflow can need a referee turn on a private-only dispute. It has no extra budget. Scripted tests used the real worker interface and fixed responses. Cost and quality on new signed jobs are unmeasured.
