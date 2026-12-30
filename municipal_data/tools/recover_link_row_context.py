"""Recover literal table-row context for existing, unattempted document links.

This supplies routing clues, never accepted publication dates. A raw-byte row
window and a separate HTMLParser ancestry pass must agree before queue changes.
"""
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlsplit, unquote
import collections
import hashlib
import json
import re
import sqlite3
import sys
from bs4 import BeautifulSoup
import collect_2020 as k
import document_links_2020 as links
import authority_scope_2020 as authority_scope

FOLDER = k.OUT / 'link_row_context_1'

class RowParser(HTMLParser):
    """Independent byte-offset ancestry check; Latin-1 keeps one byte per char."""
    def __init__(self, raw):
        super().__init__(convert_charrefs=False)
        self.raw = raw
        self.lines = [0] + [m.end() for m in re.finditer(b'\n', raw)]
        self.stack = []
        self.anchors = {}
        self.rows = []
        self.feed(raw.decode('latin-1'))
        self.close()
    def byte_position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column
    def handle_starttag(self, tag, attrs):
        if tag == 'tr':
            self.stack.append({'start': self.byte_position(), 'end': None, 'anchors': []})
        if tag == 'a' and self.stack:
            pos = self.byte_position()
            self.stack[-1]['anchors'].append(pos)
            self.anchors[pos] = self.stack[-1]
    def handle_endtag(self, tag):
        if tag == 'tr' and self.stack:
            row = self.stack.pop()
            row['end'] = self.raw.find(b'>', self.byte_position()) + 1
            self.rows.append(row)

def scan():
    assert not FOLDER.exists()
    FOLDER.mkdir()
    db = sqlite3.connect(k.DB.as_uri() + '?mode=ro', uri=True)
    protected = "retrieval_status IN ('sealed_not_opened','excluded_by_existing_inventory','excluded_non_israeli')"
    protected_ids = {r[0] for r in db.execute('SELECT id FROM documents WHERE ' + protected)}
    protected_hashes = {r[0] for r in db.execute('SELECT sha256 FROM documents WHERE ' + protected)}
    protected_urls = {k.canonical(r[0]) for r in db.execute('SELECT url FROM source_urls WHERE document_id IN (SELECT id FROM documents WHERE ' + protected + ')') if r[0].startswith(('https://','http://'))}
    admitted = {r[0] for r in db.execute("SELECT municipality FROM municipal_collection_scope WHERE collection_decision='collect'")}
    db.close()
    state = sqlite3.connect(k.STATE.as_uri() + '?mode=ro', uri=True)
    state.row_factory = sqlite3.Row
    selected, held = [], collections.Counter()
    for raw in state.execute("SELECT * FROM frontier WHERE state IN ('pending','delta_pending') AND attempts=0 AND kind IN ('file','attachment_external') AND json_type(meta,'$.literal_source') IS NOT NULL ORDER BY city,url"):
        row = dict(raw); meta = json.loads(row['meta']); source = meta['literal_source']
        if row['city'] not in admitted:
            held['population_not_admitted'] += 1; continue
        if row['document_id'] in protected_ids or meta.get('previous_document_id') in protected_ids or row['sha256'] in protected_hashes or source['source_sha256'] in protected_hashes or k.canonical(row['url']) in protected_urls:
            held['protected_metadata'] += 1; continue
        if not links.public_pointer(row['url']) or Path(unquote(urlsplit(row['url']).path)).suffix.lower() not in links.DOCUMENT_SUFFIXES:
            held['not_document_pointer'] += 1; continue
        if meta.get('date_context') or meta.get('catalog_date') or k.scope(meta,row['url'])[1] != 'date_unknown_needs_review':
            held['already_has_date_context_or_clue'] += 1; continue
        selected.append({'item_id': f'RC{len(selected)+1:04d}', 'row': row})
    state.close()
    assert selected
    proofs = {city: authority_scope.require_collection(city) for city in sorted({r['row']['city'] for r in selected})}
    k.dump(FOLDER / 'selection.json', {'at':k.now(),'items':selected,'scope_proofs':proofs,'held_before_source_open':dict(held),
        'scope':'Fixed population-admitted unattempted document pointers with literal-source bindings and no existing date clue. No network requests or accepted semantic labels.'})
    pages, proposals, outcomes = {}, [], collections.Counter()
    for item in selected:
        row=item['row'];meta=json.loads(row['meta']);source=meta['literal_source'];path=Path(source['source_path'])
        assert path.resolve().is_relative_to((k.OUT/'responses').resolve()) and not path.is_symlink()
        key=(str(path),source['source_sha256'])
        if key not in pages:
            raw=path.read_bytes();assert hashlib.sha256(raw).hexdigest()==source['source_sha256']
            pages[key]=raw
        raw=pages[key];offset=source['source_byte_offset'];tag=raw[offset:offset+source['source_tag_bytes']]
        if source['attribute']!='href' or not re.match(rb'<a(?:\s|>)',tag,re.I):
            outcomes['not_anchor_href']+=1;continue
        # Conservative raw boundary extraction; malformed/nested rows abstain.
        starts=list(re.finditer(rb'<tr(?:\s[^<>]*|)>',raw[:offset],re.I))
        if not starts:
            outcomes['no_prior_table_row']+=1;continue
        start=starts[-1].start();end_match=re.search(rb'</tr\s*>',raw[offset:],re.I)
        if not end_match:
            outcomes['unclosed_table_row']+=1;continue
        end=offset+end_match.end();window=raw[start:end]
        if len(window)>24_000 or len(re.findall(rb'<tr(?:\s|>)',window,re.I))!=1 or len(re.findall(rb'</tr\s*>',window,re.I))!=1:
            outcomes['row_boundary_ambiguous_or_large']+=1;continue
        try:
            decoded=window.decode('utf-8')
        except UnicodeDecodeError:
            outcomes['row_encoding_not_utf8']+=1;continue
        soup=BeautifulSoup(decoded,'html.parser')
        anchor=soup.find('a',href=source['literal_value'])
        if anchor is None:
            outcomes['literal_anchor_not_in_window']+=1;continue
        text=soup.get_text(' ',strip=True)
        if len(text)>4000:
            outcomes['row_text_too_large']+=1;continue
        if not k.years(text):
            outcomes['row_has_no_year_clue']+=1;continue
        proposal={**item,'source':source,'row_byte_start':start,'row_byte_end':end,
            'row_bytes_sha256':hashlib.sha256(window).hexdigest(),'raw_row_html':decoded,'row_text':text,
            'before_scope':k.scope(meta,row['url'])[1],
            'proposed_scope':k.scope({**meta,'date_context':text},row['url'])[1],
            'date_validation':'validation_not_run','scope':'Exact adjacent source text only. Years are unvalidated routing clues, not publication dates.'}
        proposals.append(proposal);outcomes['proposed_row_context']+=1
    k.dump(FOLDER/'initial-contexts.json',{'at':k.now(),'items':proposals,'outcomes':dict(outcomes),'source_pages_opened':len(pages)})
    print(json.dumps({'selected':len(selected),'source_pages':len(pages),'outcomes':dict(outcomes)}))

def validate():
    selection=json.loads((FOLDER/'selection.json').read_text())
    initial=json.loads((FOLDER/'initial-contexts.json').read_text())
    assert not (FOLDER/'checks.json').exists()
    pages={};items=[]
    for candidate in initial['items']:
        source=candidate['source'];key=(source['source_path'],source['source_sha256'])
        if key not in pages:
            raw=Path(key[0]).read_bytes();assert hashlib.sha256(raw).hexdigest()==key[1]
            pages[key]=(raw,RowParser(raw),BeautifulSoup(raw,'html.parser',from_encoding='utf-8'))
        raw,parser,soup=pages[key];row=parser.anchors.get(source['source_byte_offset'])
        exact_boundary=bool(row and (row['start'],row['end'])==(candidate['row_byte_start'],candidate['row_byte_end']))
        matches=soup.find_all('a',href=source['literal_value'])
        # A repeated target may have several date contexts; do not pick one.
        unique=len(matches)==1
        parent=matches[0].find_parent('tr') if unique else None
        text_matches=parent is not None and parent.get_text(' ',strip=True)==candidate['row_text']
        window=raw[candidate['row_byte_start']:candidate['row_byte_end']]
        literal_matches=hashlib.sha256(window).hexdigest()==candidate['row_bytes_sha256'] and window.decode('utf-8')==candidate['raw_row_html']
        passed=bool(exact_boundary and unique and text_matches and literal_matches)
        items.append({'item_id':candidate['item_id'],'passed':passed,'independent_byte_ancestry_matches':exact_boundary,
            'unique_original_anchor':unique,'original_full_page_row_text_matches':text_matches,'literal_row_bytes_match':literal_matches})
    results=collections.Counter('confirmed_literal_context' if r['passed'] else 'held_ambiguous_context' for r in items)
    k.dump(FOLDER/'checks.json',{'at':k.now(),'passed':all(r['literal_row_bytes_match'] for r in items),
        'items':items,'results':dict(results),'selection_sha256':k.digest(FOLDER/'selection.json'),
        'initial_contexts_sha256':k.digest(FOLDER/'initial-contexts.json'),
        'scope':'Original byte windows, independent HTMLParser ancestry and full-page literal anchor/row comparison. Does not validate publication date or semantic meaning. Ambiguous contexts are not applied.'})
    print(json.dumps({'results':dict(results),'literal_source_checks_passed':all(r['literal_row_bytes_match'] for r in items)}))

def apply():
    selection=json.loads((FOLDER/'selection.json').read_text());initial=json.loads((FOLDER/'initial-contexts.json').read_text());checks=json.loads((FOLDER/'checks.json').read_text())
    assert checks['passed'] and k.digest(FOLDER/'selection.json')==checks['selection_sha256'] and k.digest(FOLDER/'initial-contexts.json')==checks['initial_contexts_sha256']
    assert not (FOLDER/'application.json').exists()
    accepted={r['item_id'] for r in checks['items'] if r['passed']}
    with k.task_lock():
        for city,proof in selection['scope_proofs'].items():assert proof==authority_scope.require_collection(city)
        c=k.state_db();items=[]
        for item in initial['items']:
            if item['item_id'] not in accepted:continue
            old=item['row'];current=dict(c.execute('SELECT * FROM frontier WHERE city=? AND url=?',(old['city'],old['url'])).fetchone());assert current==old
            assert k.digest(item['source']['source_path'])==item['source']['source_sha256']
            meta=json.loads(old['meta']);assert not meta.get('date_context') and not meta.get('catalog_date')
            meta['date_context']=item['row_text']
            meta['literal_row_context']={'receipt':str(FOLDER/'initial-contexts.json'),'item_id':item['item_id'],
                'receipt_sha256':checks['initial_contexts_sha256'],'checks':str(FOLDER/'checks.json'),
                'checks_sha256':k.digest(FOLDER/'checks.json'),'source_path':item['source']['source_path'],
                'source_sha256':item['source']['source_sha256'],'row_byte_start':item['row_byte_start'],
                'row_byte_end':item['row_byte_end'],'row_bytes_sha256':item['row_bytes_sha256'],
                'date_validation':'validation_not_run','scope':'Unvalidated routing clue from exact original table-row context; not an accepted publication date.'}
            c.execute('UPDATE frontier SET meta=? WHERE city=? AND url=?',(json.dumps(meta,ensure_ascii=False),old['city'],old['url']))
            new=dict(c.execute('SELECT * FROM frontier WHERE city=? AND url=?',(old['city'],old['url'])).fetchone())
            assert {a:b for a,b in new.items() if a!='meta'}=={a:b for a,b in old.items() if a!='meta'}
            changed=json.loads(new['meta']);assert {a:b for a,b in changed.items() if a not in ('date_context','literal_row_context')}==json.loads(old['meta'])
            assert k.scope(changed,old['url'])[1]==item['proposed_scope']
            items.append({'item_id':item['item_id'],'city':old['city'],'url':old['url'],'previous_scope':item['before_scope'],'current_scope':item['proposed_scope'],'prior_metadata_preserved':True,'attempt_and_state_unchanged':True})
        c.commit();c.close()
        k.dump(FOLDER/'application.json',{'at':k.now(),'passed':True,'items':items,'routing_clue_counts':dict(collections.Counter(r['current_scope'] for r in items)),
            'corpus_document_mutations':0,'network_requests':0,'publication_dates_assigned':0,
            'scope':'Additive literal row context in acquisition queue only. All prior metadata, attempted states and source bytes preserved. Older-year hints remain pending source review, not confirmed exclusion.'})
        print(json.dumps({'applied':len(items),'routing_clue_counts':dict(collections.Counter(r['current_scope'] for r in items))}))

if __name__=='__main__':
    {'scan':scan,'validate':validate,'apply':apply}[sys.argv[1]]()
