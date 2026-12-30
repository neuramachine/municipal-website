# Hebrew municipal decision comparison

The [original pilot](../../../runs/decision-hebrew/pilot.json) stopped after two
attempts. One document was scored. The [report](../../../runs/decision-hebrew/comparison/report.json)
and [unresolved judgments](../../../runs/decision-hebrew/comparison/unresolved.json)
remain the official history. Their old interpretation and original receipts
are unchanged. No inference is needed to inspect them.

The current workflow uses `municipal-actions-v2` for both candidates, the source-only
reference and the blinded evaluators. The [taxonomy](../decision_pipeline/taxonomy.json)
distinguishes an information report from a vote to approve it. Prior independently
reviewed AI examples include [Lod](../protocol_research/revision-3/validation/doc-98cd2f89b7ec90594a23.json)
and [Ramat Gan](../protocol_research/revision-10/validation/doc-9d2e2c3696e794a4c218.json).
A presentation, proposal or recommendation followed by a disposition of that
same matter yields one action. Preserve the steps as evidence. A distinct
follow-up instruction or vote yields its own action. Keep a group vote together.

## Offline checks

```sh
cd /Users/igor/Desktop/projects/DocSegmantation
.venv/bin/python -m pytest -p no:cacheprovider -q \
  development/municipal_intelligence_refresh/decision_comparison \
  development/municipal_intelligence_refresh/decision_hebrew \
  development/municipal_intelligence_refresh/decision_pipeline
```

The suites include scripted providers, synthetic municipalities and archive
checks. Restrict the archive checks to the original documents authorized for
inspection. The Beer Sheva regression uses previously saved readings and
rulings in a temporary workspace. It never writes to the historical run.

[Replay](replay.py) checks saved API answers against the request ledger.
[Diagnostic](diagnostic.py) reads the saved v3 findings and signed turns.
The historical diagnostic generators are retired. The original protocols,
reports, decisions and scores remain unchanged. Keep the pinned projections
and ledgers with their runs. A new paid operation requires a separate preview,
workspace and authorization.

## Design

1. [Runner](runner.py) rechecks every source with the existing `evidence.Source`.
   The [reference readers](assessment.py) receive only original pages, overview,
   Hebrew rules and an independent reference schema. Both readings are saved
   before comparison. A third reader checks disputes and material visual claims
   on the source pages. For a shared claim the reader can confirm it directly
   with evidence or explain what remains unknown. Each action has one literal
   `operative` inside its first physical citation. Further citations, financial
   details and common votes supply context. Only the operative passage and
   explicit jointly approved `components` locate potential matches.
   [Reconciliation](reconciliation.py) sends overlapping inventories together
   for one adjudication. A partition accounts for each slot once. It may keep
   a joint decision, confirm a pair, resolve a duplicate or omission, or leave
   part unresolved. A correction can combine independently witnessed
   complementary fields only on an identical action core. Ambiguous cuts still
   require the existing whole-context check.
2. [Direct Codex](direct.py) uses Collection Desk's signed-in stdio transport
   and a fresh ephemeral thread for each candidate request. The [API
   candidate](../decision_hebrew/pipeline.py) uses standalone Responses calls
   with `store=false`. Both use the [same extraction flow](../decision_hebrew/README.md#reading-and-review),
   model, Hebrew instructions, taxonomy, evidence, schemas and local checks.
   Two isolated readers receive the original pages and numbered text. The
   adjudicator checks all proposed findings on the original, even agreements.
   The host saves receipts and any focused follow-up. Reference reconciliation
   and blinded evaluation remain separate. Transport and system instructions
   can differ.
3. The two initial outputs are compared separately from the two admitted result
   sets. Roles never see their competitors. A fresh random X/Y ordering for each
   document and stage is saved privately. Evaluators see only the original
   evidence, reference, common fields and anonymous pair. Both assessments are
   saved before decoding. Wording can still hint at authorship. An identical
   anonymous input within the same document can reuse its recorded review,
   including unresolved results. Each distinct input gets two blind readings.
   The reference and assessments are AI judgments. No human ground truth is claimed.
4. [Scoring](scoring.py) counts one-to-one action matches by meaning, authority,
   scope and source evidence. Wording equality is unnecessary. Procedural codes,
   day and role are checked separately. Merges, splits, duplicate excess and
   invented actions receive no extra matches. A wrong disposition can preserve
   action identity while invalidating usability. Missing reference actions count
   against recall. Pooled rates use raw totals. Empty denominators are null.
5. Each reference detail has a stable position for tracking losses and newly
   wrong information. Category checks and detail checks overlap. The transition
   totals count changed checks, not unique decisions. Citation validity is per
   assessed claim-citation link. Completeness is the share of assertions with at
   least one valid link. A usable decision needs correct document identity and
   date, complete applicable fields and valid evidence. Unsafe admissions are
   asserted actions failing those checks. Holds are assessed at document level.
   Unresolved reference items are excluded for both sides. Mixed or unresolved
   grading blocks the affected comparison. Failures stay in reliability and cost.
   A factual citation identifies its field. A structural responsibility carries no
   evidence indexes and cannot cover a factual claim. Check the inherited date at the
   meeting and check agenda positions against their targets. Score a secondary
   `issue_date` separately. Only optional context belongs in `background`.
   Missing background is measured separately from binding conditions.
6. Paired grades share one eligibility mask per stage. A participant dispute
   excludes that field and complete-document usability. Unresolved secondary
   citations are excluded together. An unresolved fact suppresses the affected
   fact, category and action usability. A known action with unresolved essential
   support is excluded on both sides along with its material dependents. The
   reference records one-based prerequisite positions and resolves them to
   stable IDs. An uncertain detail keeps its original position in the private
   audit. Both judges see the same remaining details and field exclusions.
   A partial action never earns complete usable credit. Without
   a reliable match, withhold action comparisons. An unresolved document
   citation or identity field blocks usability and whole-document credit.
   Independent action matches and unrelated document fields survive. Counts include
   eligible references, usable references, field totals and complete-document
   totals. Omitted units carry reasons. Any incomplete pair stops the run.
   No before/after transition is computed across incomplete stages.
7. Desk writes `measurements.json` separately from semantic grades. It records
   missing outputs, classification agreement, actual inventory sizes, holds
   and evidence locations. A visual declaration alone earns no support credit.
   For a validated context reference with no actions or exclusions, count
   any emitted decisions as false positives. Review only supplied issuer,
   issue date and document claims against the source. Identical metadata is
   reviewed once per pair. No assertions means no grading request. Action
   precision, recall and F1 stay undefined and do not enter pooled rates.
   An original with no eligible actions keeps the independent document
   checks, participant review and measurements. No candidate decisions enter
   those judgments. Identical projected documents within the same anonymous
   pair can share the initial assessment at the final stage.

## Reusing sealed candidates

[Sealed replay](sealed.py) is an explicit library operation for a separately
authorized evaluation. `load_pair(source, root, expected)` reads a closed paired
Desk job. Pin the original execution, comparison version, candidate engine,
interpretation contract, source and rendered page digests from its preflight.
Include the trusted `outputs` fingerprint of the saved API and Direct snapshots
in that order, each with its first checked reading and final output.
The loader verifies the two candidate ledgers and the original blinded
projection bindings. It does no extraction or assessment.

For a new evaluation, first seal a source-only reference with the current
version in a separate evaluation ledger. Pass its audit and pinned fingerprint,
that ledger's sessions and an unused destination to `sealed.evaluate`. The
reference must reproduce exactly from the sealed source turns. Missing
evidence, prior judgments in that workspace or a changed version stop reuse.
The new assessment gets fresh anonymous assignments and the ordinary credit
limits. No historical judgments or scores carry over.

## Accounting and outputs

The proposed API ceiling is **$12 cumulative and $1 per create**. The offline
scenario allows three principal requests per source window, each with 20,000
inputs billed as 12-hour writes and 8,000 outputs. One targeted follow-up per
role and window can increase that count. The engine reserves exact counted
inputs at the maximum write rate and 32,768 outputs before each create.

The signed-in planning assumption is 100,000 uncached inputs and 12,000 outputs
per principal request. The direct scenario uses eight credits per request.
The six-document evaluation scenario uses 432 credits.
Observed-credit stops are 180 and 600 respectively. They are checked after
usage updates and can overshoot. These are estimates using the [Plus, Pro and
Business rate card](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business).
No subscription dollar charge is inferred.

[Accounting](usage.py) uses integer nanodollars, cumulative Codex differences
cross-checked against individual updates and one receipt per API request.
Reasoning is included in output. Actual API estimates use [Standard rates and
the 272,000-input threshold](https://developers.openai.com/api/docs/pricing.md)
with cache reads and writes separated. Common repricing treats all non-read
input as ordinary on both sides because Codex lacks an equivalent write lifetime
breakdown. It is a comparison proxy. Tool counts and images describe evidence
deliveries. Repetition is measured within each document. Elapsed times cover
signed-in turns and API request handling, including counting. Projections
scale observed per-attempt costs linearly, assuming unchanged mix and pricing.

Live artifacts go under `runs/decision-hebrew/comparison/`. Keep the private
`direct/ledger.sqlite3`, `api/ledger.sqlite3`, `evaluation/ledger.sqlite3` and
API reading folders together. The evaluation ledger contains the secret ordering
and source-review history. The local `report.json` includes decoded results,
individual evidence, errors, exclusions, usage and sample-based projections.
A stopped run reports partial coverage. No result files exist before execution.
