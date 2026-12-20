"""Offline integration test. Reindex already archived controls, never manufacture a review."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ledger as L
import merge_queue
import reader
import review
from . import store as S

# Existing archived council records, followed by archived scope negatives.
CONTROLS=('doc-51d9b2a00546633349b6','doc-27357a9549cb60a35a81')
OUTSIDE=('doc-e86c6efc2942d41d715c','doc-6f4addd85c3249edfc65')
TABLES=('documents','pages','document_formats','page_search','source_urls','provenance',
        'collection_2020_sources','expansion_scope','municipal_collection_scope')


def schema(source,target,name):
    sql=source.execute("select sql from sqlite_master where name=? and type='table'",(name,)).fetchone()[0]
    target.execute(sql)


def copy_rows(source,target,name,field,value):
    for row in source.execute(f'select * from {name} where {field}=?',(value,)):
        target.execute(f'insert into {name} values('+','.join('?'*len(row))+')',tuple(row))


def blocked(fn,reason):
    try:
        fn()
    except ValueError as exc:
        if reason in str(exc):
            return str(exc)
        raise
    raise AssertionError(reason)


def ledger_checks(live,db,candidates):
    db.executescript(L.SCHEMA)
    schema(live,db,'merge_proposals')
    pending=live.execute("select item from merge_proposals join items on item=id where step='merge' order by item limit 1").fetchone()[0]
    failed=live.execute("""select item from reviews where step='proof' and json_extract(body,'$.accept')=0 limit 1""").fetchone()[0]
    for i in [*candidates,pending,failed]:
        for name,col in [('items','id'),('reviews','item'),('links','item'),('events','ref'),('merge_proposals','item')]:
            copy_rows(live,db,name,col,i)
        assert review.record(live,i)==review.record(db,i)
    db.commit()
    refusals={}
    for i in [*candidates,failed]:
        item=L.get(db,'items',i)
        assert item['stage']!='verified'
        refusals[str(i)]=blocked(lambda:review.store(db,item),'Only verified')
    item,row,_=merge_queue.load(db,pending)
    refusals['no_confirmation']=blocked(lambda:merge_queue.decide(db,dict(
        decision='merge',item=pending,revision=item['revision'],signature=row['signature'])),'Confirm this merge')
    assert merge_queue.load(db,pending)[0]==item
    assert not db.execute("select 1 from events where action='operator_merge'").fetchone()
    return dict(refusals=refusals,pending_preserved=pending,failed_proof=failed,
                existing_operator_merges=live.execute("select count(*) from events where action='operator_merge'").fetchone()[0])


def archive_controls(live,db,desk):
    for table in TABLES:
        schema(live,db,table)
    controls={}
    for did in (*CONTROLS,*OUTSIDE):
        row=live.execute('select * from documents where id=?',(did,)).fetchone()
        h,city=row['sha256'],row['municipality']
        assert did=='doc-'+h[:20] and row['retrieval_status']!='sealed_not_opened'
        meta=json.loads(row['metadata_json'])
        path=Path(row['source_path'])
        assert path.is_relative_to(L.HERE.parent) and L.digest(path)==h
        stored=L.corpus.store_file(path,city,meta,h,'.pdf')
        assert stored.is_relative_to(L.DATA) and not path.samefile(stored)
        # Preserve historical extraction status. Test a complete omission on one
        # control. No historical native text is promoted to independently checked text.
        omit=did==CONTROLS[1]
        pages=[(n,'' if omit else t) for n,t in live.execute(
            'select page,raw_text from pages where document_id=? order by page',(did,))]
        assert [n for n,t in pages]==list(range(1,row['pages']+1))
        def insert():
            return L.corpus.index_document(db,did,stored,city,h,meta,
                reviewed_extraction=(pages,dict(extraction_complete=not omit)))
        if did==CONTROLS[0]:
            db.execute('begin immediate')
            assert insert()==(did,True)
            db.rollback()
            for table in ('documents','pages','page_search','document_formats'):
                assert db.execute('select count(*) from '+table).fetchone()[0]==0
        with db:
            assert insert()==(did,True)
            for table in ('provenance','source_urls','collection_2020_sources','expansion_scope'):
                copy_rows(live,db,table,'document_id',did)
            assert insert()==(did,False)
        saved=db.execute('select * from documents where id=?',(did,)).fetchone()
        actual=json.loads(saved['metadata_json'])
        assert all(actual.get(k)==meta.get(k) for k in ('source_url','actual_publisher','source_topics','document_type',
            'catalog_date','catalog_title','source_reviewed_held_council_record_fields','collection_review'))
        assert reader.load(desk,dict(doc=did),original=True)==(stored,h)
        assert dict(db.execute('select page,raw_text from pages where document_id=?',(did,)))==dict(pages)
        assert {int(n):t for n,t in db.execute('select page,text from page_search where document_id=?',(did,))}=={
            n:L.corpus.search_text(t) for n,t in pages if t.strip()}
        if saved['text_pages']:
            assert reader.load(desk,dict(doc=did))['packet']['sections']=={str(n):t for n,t in pages}
        else:
            blocked(lambda:reader.load(desk,dict(doc=did)),'No archived text')
        if did in OUTSIDE:
            continue
        assert db.execute('select 1 from source_urls where url=? and document_id=?',(meta['source_url'],did)).fetchone()
        review_data=actual['source_reviewed_held_council_record_fields']
        fields=review_data['original_date_and_role_fields']
        assert fields['actual_held_meeting_date_iso']==actual['catalog_date']
        controls[did]=dict(source=str(path),sha=h,city=city,url=actual['source_url'],pages=len(pages),
            text_pages=saved['text_pages'],date=actual['catalog_date'],issuer=fields['issuing_body'],
            role=fields['document_role'],review=review_data['independent_source_review']['path'],
            review_sha256=review_data['independent_source_review']['sha256'])
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
    return controls


def excerpt_readback(db,p,r,original,items):
    """Compatibility check only. Roll back before downstream sync, even on success."""
    b=p['bound']
    label=r['label']
    review.valid_label(dict(label),b)
    # Collection Desk supports a single continuous, unchanged excerpt per page.
    # Do not concatenate, substitute a corrected string or invent a proof receipt.
    parts=p['passage_plan']['parts']
    pages=[]
    selected={}
    for n,raw in sorted(p['excerpts'].items(),key=lambda x:int(x[0])):
        candidates=[v for v in items if v['source']==n and raw[v['start']:v['end']]==v['text']]
        best=max(candidates,key=lambda v:len(v['text']),default=None)
        pages.append((int(n),best['text'] if best else ''))
        if best:
            selected[n]=next(k for k,v in parts.items() if v['unit']==n and v['start']==best['start'])
    assert selected and not r['merge_authorized'] and L.digest(original)==b['sha']
    omissions=sorted(set(parts)-set(selected.values()))
    metadata=dict(actual_publisher=label['publisher'],document_type=label['role'],source_topics=label['topics'],
        source_url=b['url'],candidate=dict(date=r['date_context'],issuer=label['issuer'],evidence=r['claims'],
        selected=selected,omitted=omissions,review_sha256=L.sha(L.encode(r).encode()),approved=False))
    did='doc-'+b['sha'][:20]
    copy=L.corpus.store_file(original,b['city'],metadata,b['sha'],'.pdf')
    db.execute('begin immediate')
    try:
        assert L.corpus.index_document(db,did,copy,b['city'],b['sha'],metadata,
            reviewed_extraction=(pages,dict(extraction_complete=False)))==(did,True)
        row=db.execute('select * from documents where id=?',(did,)).fetchone()
        saved=json.loads(row['metadata_json'])
        assert all(saved[k]==v for k,v in metadata.items()) and 'collection_review' not in saved
        assert row['sha256']==b['sha'] and row['municipality']==b['city']
        assert dict(db.execute('select page,raw_text from pages where document_id=?',(did,)))==dict(pages)
        assert {int(n):t for n,t in db.execute('select page,text from page_search where document_id=?',(did,))}=={
            n:L.corpus.search_text(t) for n,t in pages if t.strip()}
        return dict(id=b['id'],selected=selected,omitted=omissions,approved=False,rolled_back=True)
    finally:
        db.rollback()
        assert db.execute('select 1 from documents where id=?',(did,)).fetchone() is None


def check(candidates):
    if not __debug__:
        raise RuntimeError('Run checks with assertions enabled')
    from . import context_review as V
    preview={i:V.passages(p,r) for i,(p,r,_) in candidates.items()}
    with TemporaryDirectory(dir=S.ROOT,prefix='handoff-') as tmp:
        root=Path(tmp)
        (root/'logs').mkdir()
        archive=root/'corpus.sqlite3'
        ledger=root/'collection.sqlite3'
        with (closing(L.connect(L.ARCHIVE,'ro')) as live,closing(L.ledger('ro')) as state,
              closing(L.connect(ledger,'rwc')) as local,closing(L.connect(archive,'rwc')) as db,
              patch.object(L,'STATE',root),patch.object(L,'ARCHIVE',archive),
              patch.object(L.corpus,'ROOT',root),patch.object(L.corpus,'DB',archive)):
            guards=ledger_checks(state,local,candidates)
            staged=[]
            with patch.object(L,'DATA',root):
                controls=archive_controls(live,db,local)
                for i,(p,r,original) in candidates.items():
                    if r['classification']=='verified' and r['gates']['context_search']['state']=='partial_excerpts':
                        staged.append(excerpt_readback(db,p,r,original,preview[i]))
        child=subprocess.run([L.HERE.parents[1]/'.venv/bin/python','-B',Path(__file__).with_name('decision_check.py')],
            cwd=root,input=L.encode(controls),text=True,stdout=subprocess.PIPE,check=True,timeout=180)
        result=json.loads(child.stdout)
        assert result['decisions']==0 and not set(result['cities'])&{'Karmiel','Kiryat Ata'}
        return dict(collection=guards,private_readback=staged,archived=controls,scope_negatives=OUTSIDE,downstream=result,
                    duplicate_skipped=True,interrupted_insert_rolled_back=True,
                    qualification='Previously archived source reviews only. No new approval, translation or decision.')
