# Offline search for Website Updates

This private command compares the two installed Reader models. It never registers an HTTP handler, changes the active edition, or writes to a Reader index. Keep the preview on reviewed answers. Output includes sensitive excerpts and unapproved generated text.

Use a private directory outside the content store. Pass a JSON array of objects with a unique `id`, a Hebrew `query` and `scope` set to `city`. To restrict evidence to a PDF page use `scope` set to `context` with `context` containing `doc` and physical `page`. For a group of pages use `context.pages` with an array of document ID and page pairs. A request with an unsupported selection gets no answer. Check available memory and other local jobs before loading the models.

Run in this directory on the development Mac. Set INPUT to the absolute path of the private questions file. The commands below use the Python environment of the private preview including its pinned page renderer. Set REVIEW and PIN together only for independently reviewed supplemental readings. Obtain the expected digest from the review record that you trust. Without those arguments the command uses only the current reviewed edition.

```sh
umask 077
project="$HOME/Desktop/projects/DocSegmantation"
python="$HOME/.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python"
work="$project/runs/website-updates"
private="$(mktemp -d "$work/private-search.XXXXXXXX")"
export PYTHONPATH="$PWD:$PWD/..:$PWD/../..:$PWD/../../deployment/macos:$PWD/../../..:$project/development/municipal_intelligence_refresh:$project/.venv/lib/python3.14/site-packages"
export OLLAMA_NO_CLOUD=1 MUNICIPAL_AI_SHARE_REQUESTS=0 MUNICIPAL_KEEP_ENCODER_LOADED=1
"$python" -B run.py "${INPUT:?}" "$private/index.offline.sqlite3" \
  --review "${REVIEW:?}" --pin "${PIN:?}" > "$private/answers.jsonl"
```

Reuse the same cache path for subsequent batches. Use a different output filename to preserve earlier answers. The cache contains only derived vectors and their integrity metadata. The command verifies edition, source grants, local model access and page identity. A changed edition requires reopening the session. The original command above limits generation to verified quotations and reviewed page excerpts. Each output includes the edition, model, question ID, answer and retrieval trace. Saved exact titles bypass generation.

## Search the current private export and Reader together

With the same environment and a new private directory, run the following command. Set ARCHIVE to a trusted local JSON object mapping the absolute paths of the two matching Reader archive files (`.sqlite3` and `.npz`) to their full SHA-256 digests. Omit that option to use the managed local archive. Semantic coverage depends on a matching vector file. Expect a substantial verification and loading cost once per batch.

```sh
"$python" -B run.py "${INPUT:?}" "$private/index.offline.sqlite3" \
  --combined --archive "${ARCHIVE:?}" > "$private/combined.jsonl"
```

This mode opens the current simulation and uses its review pin automatically. It checks the historical Reader and its registered web captures against that export. Reopen on any version or access change. Changes to source identity, content, pages, dependencies or permissions invalidate affected evidence. Keep cache files private. A title or a relationship helps retrieval and does not prove a claim.

For an offline check of a successor prepared by the update pipeline, add `--staged` with its full export digest. Use a separate private cache. The successor must descend from the active export and match the current edition and receipt. This command cannot install it. The `index` value in the output identifies the inventory used. A versioned `update_link` can help rank another candidate already in scope. Each candidate must supply its own support.

To collect completed managed simulation jobs, add `--refresh-updates` to the combined command. With `--staged` this retains the specified producer candidate's study requests and restrictions before checking for additional completions. Without it, the producer starts from the active study permissions. The optional `--context-from` accepts a separate reviewed export digest for the same edition and predecessor. The reading texts, decisions, holds and withdrawals must match, and existing context must be preserved. A stale or incompatible candidate fails the refresh. Use the resulting `staged` digest by itself for subsequent reads.

```sh
"$python" -B run.py "$INPUT" "$private/index.offline.sqlite3" --combined \
  --archive "$ARCHIVE" --refresh-updates --staged "$HANDOFF" \
  --context-from "$ANNOTATED" --select --ranker-python "$MLX" > "$private/passages.jsonl"
```

### What can support a claim

- Permitted originals include documents, official web captures and reviewed excerpts. Original citations resolve to a source and page. Only the original text can establish a verbatim quotation.
- The approved historical Katzrin website can establish facts independently, including when older source links are missing. A website citation identifies the entry, edition, revision and passage. A written explanation connecting events also identifies both current events. A claim supported entirely by website content carries `לפי האתר`. Mixed citations retain separate identities.
- Active, independently confirmed or corrected conclusions and findings can establish facts as second-order evidence. Each citation records its review receipt and source pages. A finding can span documents and need no Reader card. Keep date roles, stages, qualifications, units and relationships with the statement. Page identifiers cannot supply numeric facts.
- A reviewed finding with private attribution rights but missing local model access on any supporting source can only appear as a separate, matching `related` reading. It stays out of embeddings, reranking and generation. Drafts, prior generated answers, titles and bare links cannot supply facts. Local inference confers no training or publication rights.

### Retrieval and verification

`--select` keeps the full request and asks for one passage choice per question or clause in a single call. A section can serve several parts. The model can add complementary sections, mark a gap or request original wording. The server checks the identifiers, counts each repeated choice once, and flags an unanswered part even if the model claimed full coverage. A request for an exact document quotation requires original wording.

Add `--check-coverage` to `--combined --select` for an optional second reading. This costs one extra local call per valid proposal, including a proposal to abstain. The same model starts a fresh conversation with the request, the same authorized packet and the proposed section numbers. It receives no previous judgment of completeness. It reviews each proposed section for relevance and checks each request part for gaps. Each fact can be covered by retained material, need a specific additional section or remain missing. Only sections outside the proposal can be added. The check cannot expand permissions or search scope.

The server renders only the selected source sections. A remaining gap yields a partial warning or an abstention. Malformed checks, unknown identifiers, conflicts with an original wording requirement and responses exceeding the selection limit do not release an unchecked answer. Any change in access invalidates the request. The trace records identifier changes and gap counts. The checker’s own wording stays private. Separate calls can still share the same model errors. This option leaves the Reader’s reviewed replies and specialist routes unchanged.

When the search finds both a full website explanation and an exact paragraph from that explanation, the reader sees the full explanation first. Both remain selectable. A saved reply retains its original question as a heading. A written explanation linking events includes both event texts with date roles. Mirrored copies with the same explanation and endpoints appear once.

The citation carries the complete material and the indices of the selected sections. A long reviewed page keeps its independently checked boundaries. When multiple publication titles share a reference number, a separate reviewed page must print the full validated title and the request must distinguish its subject. This cannot authorize arbitrary attachments. Related findings outside model permissions remain separate. Selecting only restricted pages does not invoke a model.

On a single registered card, short groups of related fields can be selected together. Both editions and the existing Reader gateway check the field indices before returning them. Complex selections, tables and specialist routes keep their existing handlers. This option is for offline comparison. Exact copying does not guarantee an answer is relevant or complete.

For the full offline path add `--ranker-python "$MLX"` to the combined command. Set MLX to the absolute path of a local Python interpreter with MLX and the tokenizer dependencies. The worker checks the pinned local Qwen3-Reranker-0.6B weights in `runs/municipal-abc-1226/weights/C` and inference code under `experiments/municipal_abc`. It loads no training examples, evaluation files or adapters. An explicit but unavailable reranker fails the run. Omitting the option selects retrieval without the reranker.

Search uses the question, its parts and specialist leads. It ranks candidates from both the archive and updates. With reranking enabled, a weak result can trigger one lookup of up to four more permitted original locations in city search. The answer receives intact passages within a bounded budget. A missing staff match can lead to approved procedural text only when the directory itself permits that service title. A selected source never expands to the whole city.

The writer requests a source list per claim. The checker assesses support, relevance, individual citations and overall completeness. It can remove a citation, never add an unseen one. The server checks numeric literals again after pruning, attaches citations and flags partial answers. These model judgments can fail. Keep generated answers private and retain reviewed answers in the preview.

On this path the pinned 8B model first identifies the requested information in Hebrew. It records each source fact separately from the proposed answer. Only the proposed statements and references go to the checker along with the question and the original evidence. A second call to the same model compares each statement against its sources. Only a direct match can pass. The 27B comparison keeps its existing writer and checker. Neither model can use the other model's answers.

The 8B checker has accepted incorrect statements even when the corresponding passage was available. A positive check or a complete set of source links does not establish factual accuracy. Keep this mode for local comparison. Prefer an approved answer or the source passage itself when showing information to residents.

For a generated combined answer, follow the statement's one-based reference into `results`. Each retained entry in `citations` carries its own `material` with the source type, title, text and any context supplied to the writer. Use these entries to inspect the wording and limits of each passage separately. Historical explanations and independently reviewed findings retain their own attribution. Only a document excerpt represents original wording.

An exact historical question can return its original answer without model inference. A question shared by a map and the general catalogue uses the general answer in city search and the selected answer inside a registered card. A heading without an answer is only a search lead. An unrelated or invented card cannot access city answers.

For a uniquely identified notice, the optional `related` field can contain previously reviewed cards from verified attachments. It is separate from the answer and its status. A matching filename or an editorial link is insufficient. A rejected transcription blocks raw page fallback. A separately verified current quotation on that page can still lead to its own approved card. An explicit withdrawal blocks that route.

For a specific decision use `scope` of `decision` and a registered `record`. For a Reader selection use `scope` of `context` and its registered `context` object. The server resolves identity and permissible pages. An invalid selection cannot expand into a city search. Some scoped responses contain a `reading` with exact field references instead of generated statements. Never pass expected answers, gold pages or privileged fields as query hints. A genuinely selected page or card belongs in context.

## Reviewing source expansions

Use separate review outside the answering process. Each input item is keyed by `inputs.digest(source)`. Bind `source` to its PDF hash, physical page, rendered image hash and renderer, original grant, local model access, and matching active card hashes from `anchors`. Put complete, visually verified sections with headings and units in `passages`. The other item fields are `initial`, `independent`, `adjudication` and `final`. Preserve reasons and uncertainty. Resolve disagreements separately. Only a final `supported` item from the pinned inventory can contribute. Never supply reference questions, answer keys or grading files to this command. A local digest binds bytes and cannot establish independent review by itself.

For mechanical tests run `"$python" -B -m unittest test_search test_combined test_interpretations test_content_export test_knowledge_updates` with the same environment. These tests do not load a model.
