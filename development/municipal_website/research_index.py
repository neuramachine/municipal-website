"""Edition-bound research retrieval. Only original passages can become evidence."""
from collections import defaultdict
from contextlib import closing
from hashlib import file_digest
import json
import math
import os
import sqlite3
from urllib.request import urlopen

import numpy as np

import answer_deadline
import answer_timing
import evidence_selection
import factual_answers
import retrieval_vectors
import source_passages as sp


def signature(root, city):
    result = {'format': 1, 'city': city}
    for name in ('presentation.json','timeline.json','geography.json','corpus.sqlite3',
                 'source-text-cache.zip','official-sources.zip','packing-parity.json'):
        with (root / name).open('rb') as stream:
            result[name] = file_digest(stream,'sha256').hexdigest()
    return result


class ResearchIndex:
    """Immutable side index for full submissions. Suggestions use the regular routes."""

    strict_selection = True
    render_answer = staticmethod(factual_answers.answer)

    def __init__(self, path, root, city, catalog):
        self.uri = path.resolve().as_uri() + '?mode=ro&immutable=1'
        self.catalog, self.city = catalog, city
        self.links = defaultdict(list)
        self.rows = []
        self.documents = defaultdict(list)
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            self.settings = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])
            if self.settings['signature'] != signature(root, city):
                raise ValueError('Stale research index')
            self.enrichment = None
            if sidecar := os.getenv('MUNICIPAL_REVIEWED_ENRICHMENT'):
                from reviewed_search import ReviewedSearch
                self.enrichment = ReviewedSearch(sidecar,db,self.settings)
            for kind, details in db.execute('SELECT kind, details FROM items ORDER BY rowid'):
                i = len(self.rows)
                data = json.loads(details)
                if kind == 'source':
                    doc = data['doc']
                    row = catalog.rows[doc]
                    if (row['sha256'] != data['sha'] or
                            row['retrieval_status'].startswith(('sealed', 'excluded'))):
                        raise ValueError('Stale source')
                    self.documents[doc].append(i)
                    self.rows.append(data)
                else:
                    self.links[i] = data['links']
                    self.rows.append(None)
            self.split = len(self.links)
            self.numbers = evidence_selection.number_index(db)
            chunks = db.execute('SELECT vectors FROM embeddings ORDER BY start')
            self.matrix = np.frombuffer(b''.join(v for v, in chunks), dtype='<f2').reshape(len(self.rows), -1).astype('f')
            if not np.isfinite(self.matrix).all() or not self.split or not self.documents:
                raise ValueError('Incomplete research index')

    def scores(self, db, query, scope_words):
        # Never persist a query. Compare the installed encoder to the one that
        # built the offline matrix before mixing embedding spaces.
        with urlopen(retrieval_vectors.API + 'tags', timeout=answer_deadline.remaining(3)) as response:
            models = json.load(response)['models']
        if not any(m['name'] == retrieval_vectors.MODEL and m['digest'] == self.settings['encoder']
                   for m in models):
            raise ValueError('Wrong research encoder')
        vector = retrieval_vectors.Store._embed([query])[0]
        dense = self.matrix @ vector
        scope = sp.vocabulary(' '.join(scope_words))
        lexical = np.zeros(len(self.rows))
        total = 0
        terms = {}
        for word in dict.fromkeys(sp.tokens(query)):
            # FTS detail=none cannot execute multi-token phrases for decimals.
            variants = {v for v in sp.forms(word) if v.isalnum()}
            if not variants:
                continue
            if len(word) < 2 or word in sp.QUESTION_WORDS or variants & scope:
                continue
            expr = ' OR '.join('"' + v + '"' for v in sorted(variants))
            ids = [i-1 for i, in db.execute('SELECT rowid FROM terms WHERE terms MATCH ?', (expr,))]
            weight = min(7, math.log(1 + len(self.rows)/max(1,len(ids))))
            if ids:
                if word.isdigit() and len(word) >= 3:
                    weight *= 2
                lexical[ids] += weight
                total += weight
                terms[word] = weight
        lexical /= total or 1
        # All source kinds compete before any shortlist. Duplicate questions or
        # multiple copies of the same citation cannot multiply their influence.
        scores = dense + .22 * lexical
        boosts = np.zeros(len(self.rows))
        for i in np.argsort(-scores[:self.split], kind='stable')[:32]:
            strength = max(0, scores[i] - .48) / math.sqrt(max(1,len(self.links[i])))
            for doc, pages in self.links[i]:
                for j in self.documents.get(doc, ()):
                    if pages and not set(pages).intersection(self.rows[j]['pages']):
                        continue
                    affinity = float(self.matrix[i] @ self.matrix[j])
                    boosts[j] = max(boosts[j], strength * max(0, affinity-.3))
        if self.enrichment is not None:
            self.enrichment.boost(query, scope_words, boosts)
        return dense, lexical, scores + boosts, terms

    def query(self, query, scope_words, select_sources=None):
        if self.enrichment is not None:
            from official_pages import lookup
            verified = lookup(self.enrichment.pointers,query,scope_words,self.catalog)
            if verified is not None:
                return verified
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            ranked = self.scores(db, query, scope_words)
            with answer_timing.span('evidence_selection'):
                return evidence_selection.select(self, db, query, scope_words, ranked, select_sources)
