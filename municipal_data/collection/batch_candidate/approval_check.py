"""One offline approval exercise. All operator actions are simulated in disposable copies."""
from contextlib import closing,contextmanager
import json
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

import ledger as L
import collect_2020
import merge_queue as Q
import reader
import review
from . import approval as A, source_review_check as R, store as S, contract as C, passage_proof as P
from .handoff_check import schema,copy_rows,TABLES,CONTROLS,blocked

NEW,UPDATE=2312,33631
OUTPUT=S.ROOT/'approval.json'
LEDGERS=[R.X.ROOT/'sol.sqlite3',R.PAID/'sol.sqlite3']


def inputs():
    assert L.digest(R.OUTPUT)=='329448459916df20e48782c40b2b4d0dcc6dbf5e47df4f213b69db1fad5e0173'
    assert L.digest(R.REFERENCE)=='0963205bb6ce088d086f28bda3c1e65b918b5d907714ae98974576dd125e2786'
    prior=L.read(R.OUTPUT)
    evidence=L.read(R.REFERENCE)
    def unchanged():
        for path in LEDGERS:
            L.require(L.digest(path)==evidence['index']['files_sha256'][str(path)],'Changed source ledger')
    unchanged()
    documents={}
    readings={}
    costs={}
    with closing(L.connect(LEDGERS[0],'ro')) as h,closing(L.connect(LEDGERS[1],'ro')) as rec:
        for db in (h,rec):
            for stage,model,n,cost in db.execute("""select stage,model,count(*),sum(cost) from requests
                       where job is not null group by stage,model"""):
                assert model=='gpt-6.2-sol'
                costs[stage if db is h else 'recovery']=dict(saved_calls=n,nanousd=cost)
        assert sum(x['nanousd'] for x in costs.values())==evidence['finance']['both_runs']
        for j,old in prior['documents'].items():
            i=int(j)
            p,groups,receipts=R.readings(h,rec,i)
            raw=C.resolve(p,groups,preview=True)
            assert C.digest(raw)==evidence['documents'][j]['result_sha256']
            p=dict(p,source_review=True)
            r=C.resolve(p,groups,preview=True)
            assert r['gates']==old['gates'] and not r['proof'].get('pending')
            supported=evidence['documents'][j]['by_status']['supported']
            assert r['proof']['accepted']=={k:raw['proof']['accepted'][k] for k in supported}
            assert len(supported)==old['current']['supported']
            parts=P.passages(p,r['proof'])
            documents[j]=dict(city=old['city'],original=old['original'],sha=old['sha'],role=r['label']['role'],
                classification=r['classification'],issues=r['issues'],proposals=r['proposals'],date=r['date_context'],
                supported=len(supported),passages_sha256=C.digest(parts),omitted=old['held'],archived=False)
            readings[i]=L.encode([p,groups,receipts])
    assert sum(d['supported'] for d in documents.values())==54
    def read(i):
        unchanged()
        return json.loads(readings[i])
    return read,documents,costs


def clone(live,archive,db,arc,ids,*,include_update=True):
    db.executescript(L.SCHEMA)
    schema(live,db,'merge_proposals')
    db.executemany('insert into authorities values(?,?,?,?,?,?,?,?)',live.execute('select * from authorities'))
    sources=set()
    for i in [*ids,UPDATE] if include_update else ids:
        for name,key in [('items','id'),('reviews','item'),('links','item'),('events','ref'),
                         ('issues','ref'),('merge_proposals','item')]:
            copy_rows(live,db,name,key,i)
        for proof, in db.execute('select proof from links where item=?',(i,)):
            sid=json.loads(proof).get('source')
            if sid:
                sources.add(sid)
                parent=json.loads(L.get(live,'sources',sid)['proof']).get('parent')
                if parent:
                    sources.add(parent)
    for sid in sources:
        copy_rows(live,db,'sources','id',sid)
    db.commit()
    if include_update:
        assert not Q.version(live,Q.load(live,UPDATE)[1])
    for table in ('municipal_authority_catalog',*TABLES):
        schema(archive,arc,table)
        if table.startswith('municipal_'):
            rows=archive.execute('select * from '+table)
            arc.executemany('insert into '+table+' values('+','.join('?'*len(rows.description))+')',rows)
    docs=[CONTROLS[0]]
    if include_update:
        docs.append(L.get(db,'items',UPDATE)['doc'])
    for did in docs:
        copy_rows(archive,arc,'documents','id',did)
        for table in ('pages','document_formats','source_urls','provenance','collection_2020_sources','expansion_scope'):
            copy_rows(archive,arc,table,'document_id',did)
        for n,t in arc.execute('select page,raw_text from pages where document_id=?',(did,)):
            if t.strip():
                arc.execute('insert into page_search values(?,?,?)',(did,n,L.corpus.search_text(t)))
        row=arc.execute('select * from documents where id=?',(did,)).fetchone()
        src=Path(row['source_path'])
        assert L.digest(src)==row['sha256']
        stored=L.corpus.store_file(src,row['municipality'],json.loads(row['metadata_json']),row['sha256'],'.pdf')
        assert not stored.samefile(src) and stored.resolve().is_relative_to(L.STATE)
        arc.execute('update documents set source_path=? where id=?',(str(stored),did))
    arc.commit()


@contextmanager
def private(ids,*,include_update=True):
    with (TemporaryDirectory(dir=S.ROOT,prefix='approval-') as tmp,
          closing(L.ledger('ro')) as live,closing(L.connect(L.ARCHIVE,'ro')) as archive):
        root=Path(tmp)
        (root/'logs').mkdir()
        with (closing(L.connect(root/'collection.sqlite3','rwc')) as db,
              closing(L.connect(root/'corpus.sqlite3','rwc')) as arc,
              patch.object(L,'STATE',root),patch.object(L,'ARCHIVE',root/'corpus.sqlite3'),
              patch.object(L.corpus,'ROOT',root),patch.object(L.corpus,'DB',L.ARCHIVE),
              patch.object(collect_2020,'OUT',root/'expansion')):
            A.isolated(db)
            clone(live,archive,db,arc,ids,include_update=include_update)
            yield db,arc,root
            for connection in (db,arc):
                assert not connection.execute('pragma foreign_key_check').fetchone()
                assert connection.execute('pragma integrity_check').fetchone()[0]=='ok'


def selection(db,i):
    detail=Q.detail(db,i)
    return dict(item=i,decision='merge',allowStore=True,signature=detail['signature'],revision=detail['revision'])


def archive_row(arc,did):
    return dict(arc.execute('select * from documents where id=?',(did,)).fetchone())


def exercise_update(db,arc,read):
    item,proposal,data=Q.load(db,UPDATE)
    did=item['doc']
    before=archive_row(arc,did)
    def stable():
        return [list(map(tuple,arc.execute('select * from '+table+' where document_id=?',(did,))))
                for table in ('pages','page_search','provenance','source_urls')]
    history=stable()
    assert data['update']['fields']==['topics']
    confirmed=selection(db,UPDATE)
    assert A.decide(db,confirmed,read)['document']==did
    after=archive_row(arc,did)
    assert dict(before,metadata_json=data['update']['encoded'])==after and stable()==history
    assert reader.load(db,dict(doc=did),original=True)[1]==before['sha256']
    assert proposal['signature']==confirmed['signature']
    return did,confirmed['signature']


def check_new(db,arc,did,read,*,index):
    r=archive_row(arc,did)
    meta=json.loads(r['metadata_json'])
    proof=meta['collection_review']
    p,groups,sources=read(NEW)
    result=proof['resolution']
    assert proof['judgments']==groups and proof['requests']==sources and result==C.resolve(p,groups,preview=True)
    assert not result['proof']['accept'] and not result['decision_extraction_authorized']
    assert all(note['action_date'] is None for note in result['date_notes'])
    assert meta['verified_source_dates']=={'meeting':'2026-09-10'} and meta['source_topics']==['culture']
    assert result['proposals'] and not set(meta['source_topics'])&set(result['proposals'])
    assert 'selection' not in proof and 'verified_coverage' not in meta and meta['collection_approval']['simulated']
    assert proof['passages']==(P.passages(p,result['proof']) if index else [])
    pages,extra=A.pages_for(proof)
    item=L.get(db,'items',NEW)
    review.verify(arc,item,did,pages,proof)
    path,h=reader.load(db,dict(doc=did),original=True)
    assert path.resolve().is_relative_to(L.STATE) and not path.samefile(item['path']) and h==p['bound']['sha']
    assert L.original(item).read_bytes()==path.read_bytes()
    for name,key in [('provenance','payload_json'),('source_urls','metadata_json'),
                     ('collection_2020_sources','evidence_json'),('expansion_scope','evidence_json')]:
        assert json.loads(arc.execute(f'select {key} from {name} where document_id=?',(did,)).fetchone()[0])==proof
    actual=sorted((int(n),text) for n,text in arc.execute('select page,text from page_search where document_id=?',(did,)))
    assert actual==sorted((int(v['source']),L.corpus.search_text(v['text'])) for v in proof['passages'])
    if index:
        assert extra and len(actual)==14 and result['proof']['corrections']
        assert reader.load(db,dict(doc=did))['packet']['sections']=={str(n):t for n,t in pages}
        for n,text in actual:
            token=next(x for x in text.split() if x.isalnum())
            assert arc.execute('select 1 from page_search where page_search match ? and document_id=? and page=? and text=?',
                               ('"'+token+'"',did,n,text)).fetchone()
    else:
        assert not actual and not r['text_pages']
        blocked(lambda:reader.load(db,dict(doc=did)),'No archived text')
    return dict(document=did,archived=True,sha=h,receipt_sha256=C.digest(proof),approval=meta['collection_approval'],
                passages=len(actual),pages=r['pages'],text_pages=r['text_pages'],topics=meta['source_topics'],
                corrected_passages=[k for k,t in result['proof']['accepted'].items() if P.original(p,k)!=t],
                issuer=meta['actual_issuer'],publisher=meta['actual_publisher'],
                observations=result['date_notes'],provenance_verified=True)



def actions(db,arc,root,read,docs):
    failures={}
    def act(body):
        return A.decide(db,body,read)
    def refuse(name,fn,reason):
        failures[name]=blocked(fn,reason)
    p,groups,sources=read(NEW)
    missing={**groups,'s0001':{'initial':groups['s0001']['initial']}}
    refuse('no_independent',lambda:A.stage(db,NEW,lambda i:(p,missing,sources)),'Missing independent')
    for j,d in docs.items():
        if int(j)!=NEW:
            refuse(j,lambda:A.stage(db,int(j),read),'Unverified classification')
            assert L.get(db,'items',int(j))['step']=='initial'
    A.stage(db,NEW,read)
    assert {q['item'] for q in Q.queue(db)}=={NEW,UPDATE}
    before=selection(db,NEW)
    refuse('no_confirmation',lambda:act({k:v for k,v in before.items() if k!='allowStore'}),'Confirm this merge')
    assert act(dict(before,decision='reject',reason='Test rejection, pending inspection'))['ok']
    assert [q['item'] for q in Q.queue(db,status='rejected')]==[NEW]
    refuse('rejected',lambda:act(selection(db,NEW)),'Stale selection')
    assert act(dict(selection(db,NEW),decision='reopen'))['ok']
    refuse('old_revision',lambda:act(before),'Stale selection')
    body=selection(db,NEW)
    refuse('old_signature',lambda:act(dict(body,signature='old')),'Stale selection')
    item,row,data=Q.load(db,NEW)
    damaged=root/'changed.pdf'
    damaged.write_bytes(L.original(item).read_bytes()+b'changed')
    with db:
        db.execute('update items set path=? where id=?',(str(damaged),NEW))
    refuse('changed_bytes',lambda:act(body),'Original missing or changed')
    with db:
        db.execute('update items set path=? where id=?',(item['path'],NEW))
    link=db.execute('select url,proof from links where item=? and url<>?',(NEW,item['url'])).fetchone()
    with db:
        db.execute('update links set proof=? where item=? and url=?',(link['proof']+' ',NEW,link['url']))
    refuse('stale_link',lambda:act(body),'Stale source evidence')
    with db:
        db.execute('update links set proof=? where item=? and url=?',(link['proof'],NEW,link['url']))
    data['field_review']['resolution']['label']['role']='changed'
    with db:
        db.execute('update merge_proposals set payload=? where item=?',(L.encode(data),NEW))
    refuse('corrupt_proposal',lambda:act(body),'Proposal changed')
    with db:
        db.execute('update merge_proposals set signature=? where item=?',(Q.digest(data),NEW))
    refuse('changed_classification',lambda:act(selection(db,NEW)),'Classification or review evidence changed')
    with db:
        db.execute('update merge_proposals set signature=?,payload=? where item=?',(row['signature'],row['payload'],NEW))
    assert not Q.queue(db,status='approved')
    # Interrupt after archive verification and the ledger change, just before commit.
    db.execute("""create temp trigger interrupt before insert on events when new.action='operator_merge'
                  begin select raise(abort,'injected interruption'); end""")
    try:
        act(body)
    except sqlite3.IntegrityError as exc:
        assert str(exc)=='injected interruption'
        failures['interrupted']=str(exc)
    else:
        raise AssertionError('Interruption did not fire')
    db.execute('drop trigger interrupt')
    assert selection(db,NEW)==body and not Q.queue(db,status='approved')
    assert not db.execute("select 1 from events where action='operator_merge'").fetchone()
    did='doc-'+item['sha'][:20]
    for table in TABLES[:-1]:
        col='id' if table=='documents' else 'document_id'
        assert not arc.execute(f'select 1 from {table} where {col}=?',(did,)).fetchone()
    update,update_signature=exercise_update(db,arc,read)
    assert act(body)['document']==did
    refuse('repeat',lambda:act(body),'already handled')
    assert {q['item'] for q in Q.queue(db,status='approved')}=={NEW,UPDATE} and not Q.queue(db)
    assert arc.execute('select count(*) from documents where sha256=?',(item['sha'],)).fetchone()[0]==1
    assert sum(L.digest(f)==item['sha'] for f in (root/'sources').rglob('*.pdf'))==1
    assert not review.record(db,NEW)
    events=[action for action, in db.execute("select action from events where ref=? and action like 'operator_%' order by id",(NEW,))]
    assert events==['operator_reject','operator_reopen','operator_merge']
    checked=check_new(db,arc,did,read,index=True)
    assert checked['approval']['signature']==body['signature']
    docs[str(NEW)].update(checked,events=events)
    merged={}
    authorities=[]
    for doc in (did,update):
        d=archive_row(arc,doc)
        city=d['municipality']
        m=json.loads(d['metadata_json'])
        merged[doc]=dict(new=doc==did,city=city,sha=d['sha256'],url=m['source_url'],pages=d['pages'],
                         text_pages=d['text_pages'],topics=m['source_topics'],
                         role=m.get('original_document_role') or m.get('document_type'))
        code,he,home=db.execute('select code,he,home from authorities where city=?',(city,)).fetchone()
        path=arc.execute("select registry_source_path from municipal_authority_catalog where municipality=? and authority_code=?",
                         (city,code)).fetchone()[0]
        authorities.append([city,code,he,home,path])
    docs[str(UPDATE)]=dict(merged[update],document=update,archived=True,classification='existing topic update',
        original=L.get(db,'items',UPDATE)['path'],approval=dict(signature=update_signature,simulated=True),
        legacy_topic_proposals=[t for t in merged[update]['topics'] if t.startswith('new.')],
        unchanged=['original bytes','pages','page_search','provenance','source URLs'])
    return failures,dict(merged=merged,authorities=authorities,control=CONTROLS[0])


def run():
    if not __debug__ or OUTPUT.exists():
        raise RuntimeError('Run once, with assertions enabled, preserving existing evidence')
    with closing(L.ledger('ro')) as live:
        original=Q.queue(live)
        assert len(original)==10 and all(q['doc'] for q in original)
    read,docs,costs=inputs()
    print('Verified saved source receipts and 54 passages',flush=True)
    # A storage control for zero searchable text on the same bytes. No new case or claim.
    with private([NEW]) as (db,arc,root):
        A.stage(db,NEW,read,index=False)
        did=A.decide(db,selection(db,NEW),read)['document']
        empty=check_new(db,arc,did,read,index=False)
    print('Original-only storage control verified',flush=True)
    with private(list(map(int,docs))) as (db,arc,root):
        start=monotonic()
        failures,consumer=actions(db,arc,root,read,docs)
        local=monotonic()-start
        print('New and existing approvals verified, rollback and retry passed',flush=True)
        child=subprocess.run([L.HERE.parents[1]/'.venv/bin/python','-B',Path(__file__).with_name('approval_consumer.py')],
            cwd=root,input=L.encode(consumer),text=True,stdout=subprocess.PIPE,check=True,timeout=240)
        downstream=json.loads(child.stdout)
    assert not root.exists()
    with closing(L.ledger('ro')) as live:
        assert original==Q.queue(live)
    result=dict(scope='Disposable simulated operator decisions only. Reused independent AI judgments. No human approval, new model calls or submitted translations.',
        documents=docs,refusals=failures,interruption='Rolled back archive and ledger. Existing update succeeded before the same import was retried.',
        setup_repair='First temporary run stopped after Collection readback, before sync. A local sqlite3.Row shadowed a test helper. Renamed the helper and reconstructed the disposable databases with unchanged inputs and checks.',
        no_text_control=empty,downstream=downstream,control=consumer['control'],
        saved_costs=costs,new_api_nanousd=0,local_processing_seconds=round(local,3),
        timing_scope='Approval and database checks including negative tests and readback, excluding setup and Decision Desk. Local monetary cost unmeasured.',
        supported=54,lost=0,unsupported_indexed=0,distinct_new_imports=1,updates=1,live_pending_preserved=len(original),
        evidence=[str(R.OUTPUT),str(R.REFERENCE),*map(str,LEDGERS)],temporary_databases_removed=True)
    with OUTPUT.open('x',encoding='utf8') as file:
        OUTPUT.chmod(0o600)
        json.dump(result,file,ensure_ascii=False,indent=2)
        file.write('\n')
    assert L.read(OUTPUT)==result
    print('Validated',OUTPUT,flush=True)


if __name__=='__main__':
    run()
