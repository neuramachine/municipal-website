# Automatic private evidence for Katzrin

The owner-operated `resident-test` Process action stages reviewed evidence even if the research produces no website answer. Each new observation uses a fresh isolated v3-based processor. A trusted checkout builds the processor before signing. The same implementation handles preparation, approval checks, processing and closed replay. Existing studies keep their pinned workers and cannot be resubmitted by recovery. The standard resident model and budget are unchanged. Local live publication, ad hoc research and the older subject-oriented `content_actions.handoff` remain separate. No scheduler or Reader change is needed.

## Producer and recovery

1. The current scan, eligibility, archive, page grants and the selected originals define the assignment. Researchers select authorized pages, can ask to revisit previously excerpted originals, read the original images independently and check English against the evidence. Reused pages remain excerpts. They cannot establish complete coverage.
2. Two independent interpretations may preserve facts outside website copy. The referee resolves differences and omissions. Use `requires` for indispensable companion findings, `related` for optional navigation, and role-specific citations for direct support, surrounding context, qualifications and contrary evidence. A real contradiction needs a scoped description and both sources. A private finding tied to copy also needs a unique, sufficient reviewed answer. Final copy proof and private evidence eligibility are separate.
3. A closed replay and private proposal with paired indexes precede completion. A private immutable version under `home/evidence/versions` pins the verified study digests, target and eligible predecessor chain. Only the final atomic replacement of `evidence-head.json` exposes the new receipt. This directory stores no transcripts, model index or new publication permission. Acceptance is separate. Prior proposals enter subsequent versions only through the privately accepted chain.
4. After an interruption use Process again on the same current observation. With an existing proposal this validates and finishes staging only. Changed scope, broken audit, pending submission, rolled-back proposal or superseded receipt cannot authorize delivery. Keep original study files and the reviewed release available. Incomplete source coverage and missing dependencies withhold affected records. A failed handoff is not a reason to run the study again.

## Consumer

Use the existing guarded offline History and its `continuing_evidence.page_grants` implementation. Keep consumer modules first on the path. Obtain a trusted pin from the operator after the job completes. Never let a request choose paths or grant access. Use the automatic adapter for this supplement only. Existing v3 users need no change. This does not automatically activate a RAG index.

```python
from pathlib import Path
from research_evidence_auto import View

root = Path('/Users/igor/Desktop/projects/DocSegmantation/runs/website-updates/phase24/qualification/evidence')
view = View(root, trusted_pin, history)
inventory = view.inventory()
key = next((k for k in inventory if k.startswith('assertion:')
            and any(d.startswith('assertion:') for d in inventory[k][1])), None)
if key is not None:
    packet = view.bundle(key)
    records = packet['records']
    claim = records[key]['payload']
    assert set(claim['requires']) <= records.keys()
    pages = [p for row in records.values() if row['kind'] == 'checked-passage'
             for p in row['payload']['pages']]
    view.guard()
```

The example selects a claim with required companions to demonstrate closure. Ordinary search picks the relevant root using the consumer's own retrieval. An empty result is valid. The path above is for future completed simulations. Offline tests used temporary directories. The executable example is `test_research_evidence_auto.Managed.test_private_only`, including the no-article case. Run with the directory returned by an isolated build first on the import path, for example from the private results directory after loading the project environment.

```sh
PYTHONPATH="$PWD/automatic/development/municipal_intelligence_refresh:$PWD/automatic:$PYTHONPATH" \
  /Users/igor/Desktop/projects/DocSegmantation/.venv/bin/python -B -m unittest test_research_evidence_auto
```

- The read-only view reconstructs exact pinned studies from the operator ledger and filters superseded source interpretations before applying current owner, classification, visibility, grant, archive, Reader and physical-page checks. A new admission or withdrawal can change eligibility even for the same producer pin. An obsolete or invalid view must be discarded. Reopen on stable inputs. The consumer must have the existing trusted local access to the research files.
- Use `inventory()` for stable keys, revisions and invalidation dependencies. Use `delta(previous_inventory)` within the same permission mode. Each value gives status, old and new revisions and the affected-dependent flag. Remove withdrawn records and refresh affected descendants even if their own revision is unchanged. A new investigation can produce a withdrawal plus an addition. Separate caches by history, mode, pin, identity and revision. Check `guard()` before serving. Never fall back to stale data.
- Use `bundle(key)` on assertions, research answers and reading sets. Keep `origin`, subject, statement, limit, semantics, relation, facets, gaps, review and evidence roles intact. Do not flatten required findings or split qualifications to save space. The package includes the mandatory closure, supporting passages and any obligatory answer. An independent assertion can have an optional copy anchor for `mappings(answer_key)`. The anchor contributes no evidence. Dropping the anchor need not withdraw independently reviewed facts.
- Optional `payload.related` holds eligible assertion keys only. Fetch a separate package if useful. The lack of a link is not a negative finding. Mere co-occurrence, missing evidence and contradiction are distinct. Restrict factual support to approved citations. Gaps describe state, scope, examined IDs and what could resolve them.
- Each checked passage includes original wording digest, checked English, limits, review, and physical pages with original SHA, renderer, image and grant. Keep them for citation. Reading sets are navigational checked excerpts. They neither certify full-document coverage nor add municipal findings. There is no permission to publish, quote the original text or transmit the data to another model service.
- Use only the default mode for local model context, indexing and ranking. `lookup=True` is separate private inspection. Never mix inventories. `historical()` preserves the website's attributed account, including unlinked material. Do not promote it to primary evidence.

## Separate offline review

The bounded addendum has its own `complement.View` in the private results directory. Use the same constructor with that directory's `candidate` and its own trusted pin. It first opens the unchanged v3 view and verifies additional source and review receipts. The only new context comes from two checked alternate excerpts with identical physical-page and grant identities. Their `alternative_to` links denote the same source, never independent corroboration. Four reviewed links have a `relationship_review` digest. Only the indispensable link affects mandatory closure. This addendum is optional and must not be counted as automatic research quality.
