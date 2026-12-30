# Private evidence v3 for Katzrin

The v2 consumer can continue using its existing directory and pin. To opt in to these additional reviews, use the same authenticated, current offline History and import the v3 adapter from the Website Updates directory. Keep the consumer's modules first on the path. The version file is an operator artifact. Use the view for all access.

```python
from pathlib import Path
from research_evidence_v3 import View, ROOTS

root = Path('/Users/igor/Desktop/projects/DocSegmantation/runs/website-updates/research-evidence-v3/candidate')
pin = 'a3f2bc10c14c3b8c352c10cc9dfc08554564a3f36edd3aa9098cb73b822b5c7a'
view = View(root, pin, history)
inventory = view.inventory()
for key, (revision, dependencies) in inventory.items():
    if key.partition(':')[0] in ROOTS:
        package = view.bundle(key)
        root_record = package['records'][key]
        if root_record['kind'] == 'research-answer':
            exact_spans = view.mappings(key)
view.guard()
```

The default local view is the only input for model search, embeddings, ranking or context. Keep lookup=True separate for private inspection. A lookup record can have the same key as a model record. Never merge those caches. Use the trusted pin, edition, mode, record key and revision. Pass the previous inventory from the same mode to view.delta. Retire withdrawals, refresh changed dependencies and discard old derived results before reuse. Call guard before serving. If a check fails, discard the view and dependent results and reopen on stable inputs. A changed parent requires revalidation. There is no fallback to raw files, unguarded historical versions or wider permissions.

## What to return together

- Use an assertion's subject, statement and limit together. Include facets, relation, gaps and every requires record recursively. A finding with independent scope may need companion evidence. It can be understood without the website article. Multiple search results may still be necessary for one use. Preserve each complete package and deduplicate repeated keys. If context exceeds the model budget, omit the dependent claim or narrow the question. Do not remove its conditions.
- For scope “within reviewed answer”, use the complete research-answer in the package. Empty mappings mean no clause-level alignment. Anchors identify versioned text spans, never independent evidence. A question can contain an unverified premise. Keep historical() available under existing policy, including unlinked website accounts. Attribute those to the historical site.
- Follow each direct, context, qualification and contrary key through package['records']. A checked passage includes English, limits, review, original_digest and pages. Each page carries sha, physical, renderer, image and grant. Preserve source identity, physical page and role for citations. Use only already authorized Reader routes to view originals. There is no permission to quote original wording, publish or send the material to another model service.
- Reading sets are incomplete navigation aids. Retain qualifications with passages. A historical source or a policy in an archive may describe a different authority. Distinguish proposals, requirements and opinions from outcomes. Do not count translated passages, historical repetitions or overlapping articles as independent confirmations.
- Use a gap's scope, examined IDs, state, detail and resolving evidence where present. Distinguish explicit denial, bounded silence, unexamined material, conflicting evidence, unclear interpretation and access restrictions. Withheld content stays outside model use. An absent result says nothing about the event itself.

## Production path for future private studies

Use story_evidence_v3.prepare on a new isolated directory with the intended profile before signing. The build example at runs/website-updates/research-evidence-v3/build.py uses the existing bounded mixed profile. Use private_evidence=True in resident_dispatch.request. The dispatcher marker stays private-v1. Only the new processor digest selects the v3 behavior. Existing workers and approvals remain untouched.

The source readers and investigator decide what matters. They check excerpts and translations for omissions, distinguish verified wording from unresolved interpretation and retain meaningful findings outside copy. Independent investigators and the referee choose scope. Only an independently verified final answer with complete parent confirmation can satisfy requires_answer. Missing proof, invalid evidence references and broken dependencies are recorded locally. Missing input IDs in translation review are visible in the job. Matching IDs alone cannot prove that every detail survived. An entire unseen detail still needs fresh inspection.

For new closed jobs use research_evidence.study with trusted closed-job replay and the existing research_evidence_v2.project or its stage function in a fresh private destination. The additional scope and parent bindings travel in the existing assertion contract. Do not replace the frozen v2 parent. The v3 stage function is specifically for adding separately completed historical reviews to that parent. A trusted operator supplies the approved review and its digest. The private release.py example checks cited versions and two independent source readings before staging. It uses no reference facts to write claims. Only a reviewed subset can be released. Validation failure keeps the existing head. A superseding source, classification, permission or proof invalidates the open view. Reconcile and rebuild the authorized subset before consuming again.

## Scope of verification

The four-document recovery used earlier authenticated translations and fresh AI review against originals. It did not run the changed worker on unfamiliar documents. The scripts in the private results directory separately measure reviewed coverage, graph integrity and data size. Scripted responses exercise the isolated processor without inference. No search index or RAG evaluation was performed. The evidence package is local and no running service uses it automatically.
