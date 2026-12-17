"""Optional Reader lookup. Rank questions only. Bind each answer to the approved originals."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Lock

from answer_records import bind, dependencies, permitted
from decision_synthesis import private_outcome
from enrichment import check
from municipal_services import NEUTRAL
from research_index import Resolution, resolution
from search_index import original, STOP
import source_passages as sp


def wording(text):
    # Authorization preserves every word, character, number and operator.
    return ' '.join(text.strip().removesuffix('?').split())


def terms(text, scope):
    return {w for w in sp.tokens(text) if len(w)>1 and w.isalpha()
            and w not in STOP | NEUTRAL | sp.QUESTION_WORDS and not sp.forms(w) & scope}


def vocabulary(words):
    return {v for w in words for v in sp.forms(w) if len(v)>=3 or w==v}


def qualifiers(text):
    # A single letter after a noun may distinguish grades, groups or sections.
    tokens = sp.tokens(text)
    return [(sp.forms(w),q) for w,q in zip(tokens,tokens[1:]) if len(w)>2 and len(q)==1 and q.isalpha()]


class ReviewedQuestions:
    def __init__(self, index, resident, path, expected):
        from deployment.macos.manage import source_package, web_sources
        folder, manifest = source_package(resident.parents[1])
        check(manifest['reader_only'] and folder/'site/resident' == resident
              and index.answers is None and index.web.package, 'Approved ordinary Reader required')
        raw = Path(path).read_bytes()
        check(sha256(raw).hexdigest()==expected, 'Changed reviewed catalogue')
        data = json.loads(raw)
        check(data['snapshot']==manifest['snapshot'] and data['inputs']==dependencies(index),
              'Different reviewed edition')
        registered = {**manifest['citations'], **web_sources(folder/'site',manifest)}
        self.index = index
        self.scope = set(sp.tokens(index.directory.municipality+' '+index.catalog.city_name))
        self.cards = {}
        self.exact = defaultdict(set)
        self.lock = Lock()
        # A TEMP table on the existing immutable research connection. Nothing written to the edition.
        self.db = sqlite3.connect(index.uri, uri=True, check_same_thread=False)
        self.db.execute('PRAGMA temp_store=MEMORY')
        self.db.execute('CREATE VIRTUAL TABLE temp.formulations USING fts5(id UNINDEXED, question, topic, prompt UNINDEXED)')
        entities = {key:i for i,(_,key,_) in enumerate(index.context.entities)}
        for card in data['cards']:
            key = card['id']
            check(key not in self.cards and card['receipt'] and card['questions']
                  and (card['family'] in ('service','web') and card['scope']=='public'
                       or card['family'] in ('research','decision') and card['related']),
                  'Unreviewed or duplicate answer')
            for s in card['spans']:
                check(registered.get(s['doc'])==s['sha'], 'Unregistered original')
                if card['related']:
                    check(any(self.linked(card,entities[ref],s) for ref in card['related']),
                          'Missing approved research link')
            bind(index,card)
            self.cards[key] = card
            topic = vocabulary(terms(' '.join([card['subject'],*card['aliases']]),self.scope))
            for q in dict.fromkeys(card['questions']):
                self.exact[wording(q)].add(key)
                words = vocabulary(terms(q,self.scope))
                self.db.execute('INSERT INTO formulations VALUES(?,?,?,?)',
                                (key,' '.join(sorted(words)),' '.join(sorted(topic)),q))
        self.db.commit()

    def eligible(self, prompt, card):
        return (self.exact.get(wording(prompt))=={card['id']}
                and permitted(prompt,card) and self.authority(prompt)==Resolution.SEARCH)

    def menu(self):
        # Navigation only. Never include answer text or trust this list at selection time.
        rows = []
        for card in self.cards.values():
            questions = [q for q in card['questions'] if self.eligible(q,card)]
            if questions:
                rows.append(dict(id=card['id'],questions=questions,subject=card['subject'],
                                 historical=card['scope']=='historical',date=card.get('date')))
        return dict(city=self.index.city,rows=rows)

    def linked(self, card, i, span):
        if card['family']=='decision':
            if i not in self.index.context.decisions:
                return False
        elif self.index.context.entities[i][0]!='part':
            return False
        return any(doc==span['doc'] and (span['page'] in pages or not pages and span['format']=='publisher')
                   for doc,pages in self.index.links[i])

    def ranked(self, query):
        words = terms(query,self.scope)
        if not words:
            return []
        expression = ' OR '.join('"'+word+'"' for word in sorted(vocabulary(words)))
        with self.lock:
            rows = self.db.execute('''SELECT id,question,topic,bm25(formulations,0,1,0.65),prompt
                FROM formulations WHERE formulations MATCH ? ORDER BY 4,id,rowid''',(expression,)).fetchall()
        labels = qualifiers(query)
        scores = {}
        for key,question,topic,rank,prompt in rows:
            if key in scores:
                continue
            subject = self.cards[key]['subject']
            if any(a & b and x!=y for a,x in labels for b,y in qualifiers(subject)):
                continue
            keys = set(topic.split())
            matched = keys.union(question.split())
            matches = {w for w in words if sp.forms(w) & matched}
            anchor = any(sp.forms(w) & keys for w in matches)
            if len(matches)<2 and not (anchor and len(words)==1):
                continue
            if self.eligible(prompt,self.cards[key]):
                scores[key] = (-rank,prompt)
        # Alternative wording cannot vote more than once for the same answer.
        best = max((score for score,_ in scores.values()),default=0)
        return [(k,q) for k,(score,q) in scores.items() if score>=best*.45]

    def authority(self, query):
        # A protected refusal, conflict, tender or existing direct specialist owns the request.
        # Never ask for a model-ranked supplement to a missing tender field here.
        return resolution(self.index.structured(query,self.scope,supplement_tenders=False))

    def lookup(self, query, selected=''):
        empty = dict(results=[],statements=[],questions=[],status='unavailable' if selected else 'ordinary')
        exact = self.exact.get(wording(query))
        if private_outcome(query) or ('?' in query.rstrip('?') and not exact):
            return empty
        if self.authority(query)!=Resolution.SEARCH or (exact and len(exact)!=1):
            return empty
        options = []
        if exact:
            key, = exact
            card = self.cards[key]
            prompt = next(q for q in card['questions'] if wording(q)==wording(query))
            if prompt!=query and not self.eligible(prompt,card):
                return empty
            candidates = [(key,prompt)]
        else:
            candidates = self.ranked(query)
        for key,prompt in candidates:
            c = self.cards[key]
            if not permitted(query,c):
                continue
            try:
                hits = bind(self.index,c)
            except (OSError,ValueError,KeyError,IndexError,RuntimeError):
                continue
            if selected==key or exact and not selected:
                return self.answer(c,hits,prompt)
            options.append(dict(id=key,question=prompt,subject=c['subject'],
                                historical=c['scope']=='historical',date=c.get('date')))
            if len(options)==3:
                break
        if selected or not options:
            return empty
        return dict(empty,status='choose',questions=options)

    def answer(self, card, hits, prompt):
        results, statements = [], []
        for i,h in enumerate(hits,1):
            results.append(dict(h,kind='document',city=self.index.city,source=original(h['ident'],h['page'])))
            statements.append(dict(text=h['focus'],quote=h['body'],reference=i))
        results.extend(self.index.context.navigation(hits))
        return dict(status='answered', reviewed=card['id'], question=prompt, historical=card['scope']=='historical',
                    date=card.get('date'), results=results, statements=statements, questions=[])
