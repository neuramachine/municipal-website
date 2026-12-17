"""Optional Reader lookup. Rank questions only. Bind each answer to the approved originals."""
from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from threading import Lock

from answer_records import bind, dependencies, permitted
from decision_synthesis import private_outcome
from enrichment import check, digest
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
    def __init__(self, index, resident, path, expected, *, local_suggestions=False):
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
        self.version = expected
        self.index = index
        self.registered = registered
        self.entities = {key:i for i,(_,key,_) in enumerate(index.context.entities)}
        self.scope = set(sp.tokens(index.directory.municipality+' '+index.catalog.city_name))
        self.cards = {}
        self.exact = defaultdict(set)
        self.withheld = {}
        self.db = None
        if local_suggestions:
            self.lock = Lock()
            self.db = sqlite3.connect(index.uri, uri=True, check_same_thread=False)
            self.db.execute('PRAGMA temp_store=MEMORY')
            self.db.execute('CREATE VIRTUAL TABLE temp.formulations USING fts5(id UNINDEXED, question, topic, prompt UNINDEXED)')
        for card in data['cards']:
            key = card['id']
            check(key not in self.cards and key not in self.withheld and card['receipt'] and card['questions']
                  and (card['family'] in ('service','web') and card['scope']=='public'
                       or card['family'] in ('research','decision') and card['related']),
                  'Unreviewed or duplicate answer')
            # Never resolve a shared formulation just because another source disappeared.
            for q in card['questions']:
                self.exact[wording(q)].add(key)
            try:
                self.validate(card)
            except (OSError,ValueError,KeyError,IndexError,RuntimeError) as error:
                self.withheld[key] = str(error)
                continue
            self.cards[key] = card
            if self.db is None:
                continue
            topic = vocabulary(terms(' '.join([card['subject'],*card['aliases']]),self.scope))
            for q in dict.fromkeys(card['questions']):
                words = vocabulary(terms(q,self.scope))
                self.db.execute('INSERT INTO formulations VALUES(?,?,?,?)',
                                (key,' '.join(sorted(words)),' '.join(sorted(topic)),q))
        if self.db is not None:
            self.db.commit()

    def validate(self, card):
        check(card['city']==self.index.city, 'Different municipality')
        if card.get('date'):
            check(date.fromisoformat(card['date'])<=date.today(), 'Future answer date')
        if card['id'].startswith('section:'):
            check(any(valid and row['mode']=='direct' and card['id']=='section:'+digest(row)
                      for row,valid,*_ in self.index.services.sections), 'Changed service review')
        for span in card['spans']:
            check(self.registered.get(span['doc'])==span['sha'], 'Changed or unregistered original')
            if card['related']:
                check(any(ref in self.entities and self.linked(card,self.entities[ref],span)
                          for ref in card['related']), 'Missing approved research link or date')
            if span['format']=='web' and card.get('date'):
                check(any(w['doc']==span['doc'] and card['date']==w['dates']['published']
                          for w in self.index.web.pages), 'Changed publication date')
        return bind(self.index,card)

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
        return dict(city=self.index.city,rows=rows,version=self.version,approximate=self.db is not None)

    def linked(self, card, i, span):
        if card['family']=='decision':
            if i not in self.index.context.decisions:
                return False
            record = self.index.context.decisions[i][0]
            if record['municipality_id']!=card['city'] or record['date']!=card.get('date'):
                return False
        else:
            kind,_,part = self.index.context.entities[i]
            if kind!='part':
                return False
            if card.get('date'):
                events = [self.entities[ref] for ref in part.get('refs',[]) if ref in self.entities]
                if not any(self.index.context.entities[j][0]=='event'
                           and self.index.context.entities[j][2].get('observed')==card['date']
                           and self.cites(j,span) for j in events):
                    return False
        return self.cites(i,span)

    def cites(self, i, span):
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
        if not exact and self.db is None:
            return empty
        if private_outcome(query) or ('?' in query.rstrip('?') and not exact):
            return empty
        if self.authority(query)!=Resolution.SEARCH or (exact and len(exact)!=1):
            return empty
        options = []
        if exact:
            key, = exact
            if key not in self.cards or (selected and selected!=key):
                return empty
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
                hits = self.validate(c)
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
