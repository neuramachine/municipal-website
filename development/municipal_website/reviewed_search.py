"""Optional local-only decision routing. Nothing in this file generates evidence."""
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import enrichment as e
import evidence_selection as es
import source_passages as sp


class ReviewedSearch:
    def __init__(self,path,base,settings):
        self.uri = Path(path).resolve().as_uri()+'?mode=ro&immutable=1'
        self.routes = {}
        with closing(sqlite3.connect(self.uri,uri=True)) as db:
            signature,version = db.execute('SELECT * FROM metadata').fetchone()
            e.check(json.loads(signature)==settings['signature'] and version==e.VERSION,
                    'stale enrichment edition')
            self.pointers = defaultdict(list)
            for query,doc,sha,page,quote in db.execute('SELECT query,doc,sha,page,quote FROM pointers'):
                self.pointers[query].append((doc,sha,page,quote))
            for ident,doc,sha,pages,site_row in db.execute('SELECT id,doc,sha,pages,site_row FROM decisions'):
                if site_row is not None:
                    e.check(base.execute("SELECT 1 FROM items WHERE rowid=? AND id=? AND kind='decision'",
                                         (site_row,ident)).fetchone(),'wrong decision mapping')
                original = []
                for rid, in db.execute('SELECT rid FROM links WHERE id=?',(ident,)):
                    row = base.execute("SELECT details FROM items WHERE rowid=? AND kind='source'",(rid,)).fetchone()
                    e.check(row,'missing source passage')
                    meta = json.loads(row[0])
                    e.check(meta['doc']==doc and meta['sha']==sha and set(meta['pages']) & set(json.loads(pages)),
                            'stale decision citation')
                    original.append(rid-1)
                self.routes[ident] = site_row,original

    def boost(self,query,scope,scores):
        words = sorted(es.terms(query,scope))[:24]
        if not words:
            return
        expression = ' OR '.join('"'+v+'"' for v in sorted(set().union(*(sp.forms(w) for w in words))))
        boosts = {}
        with closing(sqlite3.connect(self.uri,uri=True)) as db:
            for ident,terms in db.execute("""SELECT id,words FROM hints WHERE hints MATCH ?
                                         ORDER BY rank LIMIT 48""",(expression,)):
                available = set(terms.split())
                matches = sum(bool(sp.forms(w) & available) for w in words)
                if matches < min(2,len(words)):
                    continue
                strength = .18*matches/len(words)
                site_row,original = self.routes[ident]
                if site_row is not None:
                    boosts[site_row-1] = strength
                # Shared pages and repeated sightings must never multiply the score.
                for index in original:
                    boosts[index] = max(boosts.get(index,0),strength)
        for index,weight in boosts.items():
            scores[index] += weight
