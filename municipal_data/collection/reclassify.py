"""Explicit, single-original reruns. Never clear a live judgment to retry it."""
from contextlib import closing
import json
import sqlite3
import time

import attribution
import ledger as L
import merge_queue
import process
import reader
import review
import sections


def eligible(db,arc,item):
    if (item['owner'] and (item['expires'] or 0)>time.time() or
        db.execute("SELECT 1 FROM issues WHERE entity='item' AND ref=? AND category='Storage' AND resolved IS NULL",
                   (item['id'],)).fetchone()):
        return False
    if item['stage']=='held':
        # A review failure can precede the first valid judgment. Only this
        # distinct state can be retried without completed source judgments.
        if item['step']=='review_failed':
            return bool(not item['doc'] and item['extraction'] and reader.visible(arc,dict(item,stage='processed')))
        # A quarantine, failed download or sealed original stays closed.
        if item['step']!='closed' or item['doc'] or not item['extraction']:
            return False
        history=review.record(db,item['id'])
        if not all(history.get(k,{}).get('body',{}).get('sha256')==item['sha'] for k in ('initial','independent')):
            return False
        return reader.visible(arc,dict(item,stage='processed'))
    if item['doc']:
        return bool(sections.missing(arc,item,True,True))
    return bool(item['stage']=='verified' and item['step'] in ('merge','rejected','store')
                and item['extraction'] and reader.visible(arc,item))


def reextract(item,history):
    return (item['stage']=='held' and (item['media'] or '').startswith('application/pdf')
            and history.get('proof',{}).get('body',{}).get('accept') is False)


def plan(db,item,selection):
    ident=item['id']
    focus=selection.get('focus','')
    L.require(isinstance(focus,str) and len(focus)<=600,'Keep the review note under 601 characters.')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        L.require(eligible(db,arc,item),'This original is protected or has no completed classification.')
        L.require(arc.execute("SELECT 1 FROM municipal_collection_scope WHERE municipality=? AND collection_decision='collect'",
                              (item['city'],)).fetchone(),'Municipality outside collection scope.')
        snapshot=list(sections.missing(arc,item,True,True)) if item['doc'] else item['extraction']
    L.original(item)
    process.capture(db,item)
    previous=merge_queue.load(db,ident)[1]['signature'] if item['step'] in ('merge','rejected') else None
    units=sections.units(item,True,True)
    L.require(units>0,'Original unavailable. Reopen this file.')
    result=dict(run=selection['run'],id=ident,revision=item['revision'],city=item['city'],
                fields=['classification'],units=units,reclassify=True,attribution=attribution.publisher(db,item))
    signature=merge_queue.digest([result,item['sha'],item['doc'],snapshot,previous,review.record(db,ident)])
    return dict(result,signature=signature,focus=focus.strip())


def summary(data):
    return {k:data[k] for k in ('title','role','dates','topics','publisher','relationship','reason',
                                'decision','model','effort') if k in data}


def previous(db,item,old):
    if item['step'] in ('merge','rejected'):
        data=summary(json.loads(old['payload']))
    elif item['doc']:
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            meta=json.loads(sections.missing(arc,item,True,True)['metadata_json'] or '{}')
        verified=meta.get('verified_document_type')
        data=dict(title=meta.get('publisher_title') or meta.get('catalog_title') or item['title'],
                  role=(verified.get('role') if isinstance(verified,dict) else None)
                       or meta.get('original_document_role') or meta.get('document_type'),
                  dates=meta.get('verified_source_dates') or meta.get('reviewed_source_dates') or meta.get('catalog_date'),
                  topics=meta.get('source_topics'))
    elif item['step']=='review_failed':
        data=dict(reason=item['detail'])
    else:
        history=review.record(db,item['id'])
        body=history.get(review.winner(history),history['initial'])['body']
        data=summary(body)
        data.update(summary(body.get('receipt',{})))
        if item['stage']=='held':
            data['reason']=history.get('proof',history.get('adjudicate',history['initial']))['body']['reason']
    return dict(data,status=item['detail'])


def stage(db,item,job,pinned,trial):
    """Keep both versions. Only the active proposal can be explicitly merged."""
    ident=item['id']
    _,_,data=merge_queue.load(trial,ident)
    candidate=data.pop('item')['extraction']
    history=review.record(trial,ident)
    with L.worker_write(db):
        db.execute('BEGIN IMMEDIATE')
        L.require(L.get(db,'items',ident)==item and plan(db,item,pinned)==pinned,
                  'Original or proposal changed while reading. No replacement staged.')
        db.execute("""CREATE TABLE IF NOT EXISTS review_versions(
            item INTEGER,job INTEGER,revision INTEGER,prior_item TEXT,prior_proposal TEXT,
            previous TEXT,judgments TEXT,attribution TEXT,PRIMARY KEY(item,revision))""")
        old=None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone():
            old=db.execute('SELECT * FROM merge_proposals WHERE item=?',(ident,)).fetchone()
        db.execute('INSERT INTO review_versions VALUES(?,?,?,?,?,?,?,?)',
                   (ident,job['id'],item['revision'],L.encode(item),L.encode(dict(old) if old else None),
                    L.encode(previous(db,item,old)),L.encode(history),L.encode(pinned['attribution'])))
        if old:
            db.execute('DELETE FROM merge_proposals WHERE item=?',(ident,))
        if item['stage']=='held':
            # Only promote the new extraction along with its validated proposal.
            # The previous pointer and frozen judgments remain available.
            L.change(db,ident,'verified','store','Replacement passed source checks.',extraction=candidate)
        merge_queue.stage(db,L.get(db,'items',ident),job['run'],job['id'],data)
        L.event(db,'item',ident,'reclassified',dict(job=job['id'],previousRevision=item['revision']))
        L.running()
    return 'staged',merge_queue.WAIT


def run(db,item,job,pinned,classify):
    # Run the usual checks on a private copy, including blind review and text
    # proof. The durable per-call journal still belongs to the real paid job.
    with closing(sqlite3.connect(':memory:')) as trial:
        trial.row_factory=sqlite3.Row
        trial.executescript(L.SCHEMA)
        with trial:
            trial.execute('INSERT INTO items VALUES('+','.join('?' for _ in item)+')',tuple(item.values()))
            trial.executemany('INSERT INTO links VALUES(?,?,?,?)',db.execute('SELECT * FROM links WHERE item=?',(item['id'],)))
            if not item['doc']:
                trial.execute("UPDATE items SET stage='processed',step='initial',owner=NULL,expires=NULL")
                if reextract(item,review.record(db,item['id'])):
                    old=process.candidate(item)
                    saved,doc=process.extract_candidate(item,L.original(item),old['ocr'])
                    L.require(doc['extension']=='.pdf' and doc['sections'].keys()==old['sections'].keys(),
                              'The PDF page set changed. Check the original.')
                    trial.execute("UPDATE items SET extraction=? WHERE id=?",(str(saved),item['id']))
        status,message=classify(trial)
        if status!='staged':
            history=review.record(trial,item['id'])
            reason=(list(history.values())[-1]['body']['reason']
                    if history and L.get(trial,'items',item['id'])['step']!='review_failed' else message)
            return status,'Previous result kept. '+reason
        return stage(db,item,job,pinned,trial)
