"""Offline only. Build against one immutable resident directory in a private search state.

MUNICIPAL_SEARCH_STATE=/absolute/cache python build_research_index.py RESIDENT OUTPUT
Set MUNICIPAL_RESEARCH_INDEX to the resulting file to opt in at resident startup.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pymupdf

SITE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(SITE), str(SITE.parent)]
from municipal_intelligence_refresh import corpus_api
from resident_catalog import ResidentCatalog, visible_page
import research_index
import evidence_selection
import source_passages as sp


def research(timeline, presentation, geography, city, versions):
    """Keep each unit and its own relationships. Never use the first decision as a proxy."""
    copies = timeline['source_copies']
    events = timeline['events']
    issues = {r['id']: r for r in timeline['issues'] if r['city'] == city}
    menu = {(r['kind'], r['id']): r for r in timeline['menu_questions'] if r['city'] == city}
    blocked = {k for k, r in menu.items() if r['detail'].get('awaiting_source_review')}
    rows = {}

    def link(source):
        digest = source.get('sha') or source.get('sha256')
        if not digest:  # A URL-only reference is retained for navigation alone.
            return []
        doc = copies[digest]
        if source.get('document', doc) != doc:
            receipt = versions.get(source['document'])
            if receipt != (doc, digest):
                raise ValueError('Mismatched source reference')
        return [(doc, tuple(source.get('pages') or []))]

    def add(kind, item, title, body, links, raw):
        key = kind, item
        if key in blocked:
            return
        if key in rows:
            raise ValueError('Duplicate research identity: ' + str(key))
        rows[key] = dict(kind=kind, id=item, title=title, text=body,
                         links=list(dict.fromkeys(links)), metadata=raw)

    refs = {}
    by_issue = defaultdict(list)
    for event in events.values():
        if event['issue'] not in issues:
            continue
        links = link(dict(event['source'], pages=event['pages']))
        refs[event['id']] = links
        by_issue[event['issue']].extend(links)
        add('event', event['id'], event['heading'], event['observed'] + ' ' + event['body'], links, event)
    for web in timeline['web']:
        if web['issue'] in issues:
            refs['web:' + web['sha']] = link(dict(web, pages=[web['page']] if web['page'] else []))
    for key, issue in issues.items():
        add('issue', key, issue['title'], ' '.join(issue[k] or '' for k in ('why','gap','affected')),
            by_issue[key], issue)

    evidence = {r['id']: r for r in presentation['evidence']}
    decisions = {}
    for r in presentation['episodes']:
        if r['municipality_id'] != city:
            continue
        links = []
        for ref in r['evidence_ids']:
            source = evidence[ref]
            links.extend(link(dict(sha=source['document_sha256'], pages=source['physical_pages'])))
        decisions[r['id']] = links
        add('decision', r['id'], r['subject'], (r['date'] or '') + ' ' + r['summary'], links, r)
    graph = presentation['topic_graph']
    for node in graph['nodes']:
        members = [a['episode_id'] for a in graph['assignments'] if node['id'] in a['topic_ids']
                   and a['episode_id'] in decisions]
        add('topic', node['id'], node.get('label_he') or node['label'], ' '.join(node.get('aliases', [])),
            [l for i in members for l in decisions[i]], dict(node, records=members))

    for q in timeline['questions']:
        if q['city'] != city or ('question', q['id']) in blocked:
            continue
        links = [l for ref in q['citations'] for l in refs[ref]]
        for i, part in enumerate(q['parts']):
            own = [l for ref in part['refs'] for l in refs[ref]]
            own.extend(l for source in part.get('sources', []) for l in link(source))
            add('part', f"{q['id']}#{i+1}", q['title'], part['text'], own, dict(part, parent=q['id']))
            links.extend(own)
        add('question', q['id'], q['title'], '', links, dict(q, menu=menu.get(('question',q['id']))))

    if geography['city'] != city:
        raise ValueError('Wrong geography edition')
    for kind, group in [('map-question','questions'), ('renter-question','renters')]:
        for q in geography[group]:
            sources = [geography['sources'][s] for s in q['sources'] if s in geography['sources']]
            add(kind, q['id'], q['title'], q['answer'] + ' ' + q['limit'],
                [l for s in sources if s.get('sha',s.get('sha256')) in copies for l in link(s)],
                dict(q, source_details=sources))
    for (kind, ident), item in menu.items():
        if kind == 'question' or (kind, ident) in rows or (kind, ident) in blocked:
            continue
        detail = item['detail']
        links = [l for s in detail.get('sources', []) for l in link(s)]
        if kind == 'council-question':
            links.extend(l for key in item['records'] for l in decisions.get(key, []))
        add(kind, ident, item['title'], detail.get('answer', ''), links, item)
    # A comparison may depend on several independent service or decision questions.
    for key, item in menu.items():
        if key in rows:
            for pair in item['detail'].get('parts', []):
                rows[key]['links'].extend(rows[tuple(pair)]['links'])
    return list(rows.values())


def extra_pages(path, mime, pages):
    # Preserve physical page numbers. Never synthesize text for scans, spatial
    # layers, or spreadsheets from the researcher's description of them.
    if mime == 'application/pdf':
        with pymupdf.open(path) as pdf:
            for page in sorted(pages or range(1, len(pdf)+1)):
                if 1 <= page <= len(pdf) and visible_page(pdf[page-1]):
                    yield page, sp.compact(pdf[page-1].get_text())
    elif mime == 'text/html':
        parsed = sp.source_html.read(path.read_text(errors='replace'))
        if parsed:
            yield 1, parsed['text']
    elif mime in ('text/plain', 'application/json'):
        text = path.read_text(encoding='utf-8-sig')
        if '"FeatureCollection"' not in text:
            yield 1, ' '.join(text.split())


def build(root, output):
    def data(name):
        return json.loads((root / name).read_bytes())

    presentation = data('presentation.json')
    municipality, = presentation['municipalities']
    city, name = municipality['id'], municipality['name']
    timeline = data('timeline.json')
    versions = {'doc-' + digest[:20]: (r['document_id'],r['sha256']) for digest,r in
                data('packing-parity.json')['approved_citation_versions'].items()}
    records = research(timeline, presentation, data('geography.json'), city, versions)
    print(Counter(r['kind'] for r in records), flush=True)
    state = Path(os.environ['MUNICIPAL_SEARCH_STATE']).resolve()
    if state.is_relative_to(root) or output.is_relative_to(root) or output.exists():
        raise ValueError('Use private storage and a new output file')
    state.mkdir(parents=True, exist_ok=True)
    signature = research_index.signature(root, city)
    with TemporaryDirectory(dir=state) as scratch, TemporaryDirectory(dir=output.parent) as staging:
        scratch = Path(scratch)
        catalog = ResidentCatalog(root, scratch, name)
        with closing(sqlite3.connect(catalog.database.as_uri()+'?mode=ro', uri=True)) as db:
            metadata = {k: json.loads(v) for k,v in db.execute('SELECT id,metadata_json FROM documents')}
        for digest, doc in timeline['source_copies'].items():
            if catalog.rows[doc]['sha256'] != digest:
                raise ValueError('Wrong source version: ' + doc)
        needed = defaultdict(set)
        for row in records:
            for doc, pages in row['links']:
                needed[doc].update(pages)
        # Only memoized embeddings are reusable across editions. Start with
        # this edition's page cache and freshly fingerprinted archive members.
        sp.CACHE = scratch / 'source-text-v2'
        sp.CACHE.mkdir()
        with ZipFile(root / 'source-text-cache.zip') as archive:
            for name_in_zip in archive.namelist():
                if Path(name_in_zip).name != name_in_zip or not name_in_zip.endswith('.json'):
                    raise ValueError('Bad text cache member')
                (sp.CACHE / name_in_zip).write_bytes(archive.read(name_in_zip))
        base = sp.SourceIndex(corpus_api, catalog, name, city)
        if base.errors:
            raise ValueError(base.errors)
        base.vectors.db.close()
        store = sp.retrieval_vectors.Store(state / 'retrieval-vectors.sqlite3')
        pending = Path(staging) / 'index'
        with closing(sqlite3.connect(pending)) as db, closing(store.db):
            db.executescript("""
                CREATE TABLE settings(data TEXT);
                CREATE TABLE documents(id TEXT PRIMARY KEY, sha TEXT, metadata TEXT);
                CREATE TABLE items(kind TEXT, id TEXT, title TEXT, body TEXT, details TEXT,
                                   UNIQUE(kind,id));
                CREATE TABLE embeddings(start INTEGER PRIMARY KEY, vectors BLOB);
                CREATE VIRTUAL TABLE terms USING fts5(words,content='',detail=none);
            """)
            db.executemany('INSERT INTO documents VALUES(?,?,?)',
                           ((k,r['sha256'],json.dumps(metadata[k],ensure_ascii=False)) for k,r in catalog.rows.items()))
            counts = Counter()
            indexed = set()
            seen = set()
            batch = []
            def flush():
                if batch:
                    vectors = store.encode(batch)
                    db.execute('INSERT INTO embeddings VALUES(?,?)',
                               (counts.total()-len(batch), vectors.astype('<f2').tobytes()))
                    batch.clear()
                    db.commit()
                    if counts.total() % 2048 == 0:
                        print(counts, flush=True)

            def add(kind, key, title, text, details):
                value = title + '\n' + text if text else title
                db.execute('INSERT INTO items VALUES(?,?,?,?,?)',
                           (kind,key,title,text,json.dumps(details,ensure_ascii=False)))
                db.execute('INSERT INTO terms(rowid, words) VALUES(?,?)',
                           (counts.total()+1,' '.join(sorted(sp.vocabulary(value)))))
                batch.append(value[:1600])
                counts[kind] += 1
                if len(batch) == 256:
                    flush()

            def passage(doc, pages, unit, body, web, offset):
                row = catalog.rows[doc]
                if not catalog.eligible(doc,pages) or not body.strip():
                    return
                if metadata[doc].get('source_version',{}).get('kind') == 'reviewed_public_summary':
                    return
                ident = f"{doc}:{pages[0]}:{unit}:{offset}:" + sha256(body.encode()).hexdigest()[:16]
                if ident in seen:
                    return
                seen.add(ident)
                add('source', ident, row['title'], body,
                    dict(doc=doc,pages=pages,unit=unit,web=web,sha=row['sha256']))
                indexed.add(doc)

            for row in records:
                add(row['kind'],row['id'],row['title'],row['text'],
                    dict(links=row['links'],metadata=row['metadata']))
            for row in base.rows:
                passage(row['ident'],row['pages'],row['unit'],row['body'],row['web'],row['start'])
            for doc, pages in needed.items():
                row = catalog.rows[doc]
                if row['retrieval_status'] != 'metadata_only':
                    continue
                path, mime, digest = catalog.source(doc)
                version=metadata[doc].get('source_version') or {}
                if version.get('kind')=='publisher_structured_data':
                    # Do not embed archive receipts. Keep independent rows from
                    # the admitted publisher body under the same source identity.
                    for offset,(text,_) in enumerate(evidence_selection.records(path,version,set(),set(),limit=None)):
                        passage(doc,[1],'original',text,False,offset)
                    continue
                for page, text in extra_pages(path, mime, pages):
                    for start, _, body in sp.chunks(text):
                        passage(doc,[page],'original',body,mime=='text/html',start)
            flush()
            settings = dict(signature=signature, city=city, encoder=store.digest,
                            counts=dict(counts), linked=len(needed), linked_readable=len(indexed & needed.keys()),
                            without_passages=sorted(needed.keys()-indexed))
            db.execute('INSERT INTO settings VALUES(?)',(json.dumps(settings),))
            db.commit()
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            print(json.dumps({k:v for k,v in settings.items() if k!='without_passages'}), flush=True)
        os.link(pending, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('resident',type=Path)
    parser.add_argument('output',type=Path)
    args = parser.parse_args()
    build(args.resident.resolve(), args.output.resolve())
