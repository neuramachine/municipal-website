"""Durable operator checkpoint in the collection ledger, separate from the corpus."""
from contextlib import closing
import json
import shutil
import time
import ledger as L
import reader
import review
import attribution

WAIT='Awaiting review before merge. The main archive is unchanged.'

def digest(data):
    return L.sha(L.encode(data).encode())

def new_data(db,item):
    _,label,pages,_,proof,_=review.material(db,dict(item,step='store'))
    receipt=label.get('receipt',{})
    return dict(model=receipt.get('model'),effort=receipt.get('effort'),title=label['title'],role=label['role'],topics=label['topics'],dates=label['dates'],
                publisher=label['publisher'],relationship=label['relationship'],coverage=label['coverage'],
                evidence=label['evidence'],reason=label['reason'],selection=proof['selection'],
                proof=proof['judgments']['proof']['body'],text={str(n):v for n,v in pages if v},
                proofHash=digest(proof))

def stage(db,item,run,job=None,update=None):
    # Called inside the same ledger transaction as proof acceptance. An approved
    # candidate never spends a committed instant in the automatic store lane.
    L.require(db.in_transaction and L.get(db,'items',item['id'])==item,'Document changed before staging.')
    L.require(update is not None or item['step']=='store','Missing text proof.')
    data=update or new_data(db,item)
    data['item']=item
    db.execute("""CREATE TABLE IF NOT EXISTS merge_proposals(
        item INTEGER PRIMARY KEY,run INTEGER,job INTEGER,created REAL,title TEXT,
        role TEXT,signature TEXT,payload TEXT)""")
    db.execute('INSERT INTO merge_proposals VALUES(?,?,?,?,?,?,?,?)',
               (item['id'],run,job,time.time(),data['title'],data['role'],digest(data),L.encode(data)))
    stage='processed' if data.get('field_review',{}).get('reassessment') else item['stage']
    L.change(db,item['id'],stage,'merge',WAIT)
    return dict(id=item['id'],step='merge',stage='staged',detail=WAIT,classified=True)

def held_rows(db,control,arc,city='',members=(),*,skipped=False):
    """One definition for the review queue, run counts and saved-file selection."""
    import sections
    selected=L.encode(list(members))
    # Only completed classification holds, never quarantined downloads.
    member_filter=' AND i.city=? AND i.id IN (SELECT value FROM json_each(?))' if city else ''
    rows=db.execute("""SELECT i.id item,i.title,i.city,i.revision,i.detail,i.sha,i.step,i.stage
        FROM items i WHERE i.stage='held' AND (
            (i.step='closed' AND EXISTS(SELECT 1 FROM reviews WHERE item=i.id AND step='independent'))
            OR (i.step='review_failed' AND i.extraction IS NOT NULL AND i.doc IS NULL))
        """+member_filter+" ORDER BY i.updated DESC",(city,selected) if city else ())
    held=[dict(item=r['item'],title=r['title'],city=r['city'],revision=r['revision'],detail=r['detail'])
          for r in rows if reader.visible(arc,dict(r,stage='processed'))]
    from batch_candidate.collection_run import skipped_ids, unchanged_ids
    outside=skipped_ids(control,members=selected if city else None)
    unchanged=unchanged_ids(control,members=selected if city else None)
    # Updating an existing record must not quarantine the archived original.
    # As for new files, execution failures belong in Results only.
    match_members=' AND item IN (SELECT value FROM json_each(?))' if city else ''
    for job in control.execute("""SELECT item,run,revision,sha,message FROM field_work
        WHERE status IN ('held','outside')"""+match_members,(selected,) if city else ()):
        if job['item'] in unchanged or (job['item'] in outside)!=skipped:
            continue
        item=db.execute("""SELECT * FROM items WHERE id=? AND sha=? AND revision=?
            AND stage='stored' AND step IN ('done','recover') AND (?='' OR city=?)""",
            (job['item'],job['sha'],job['revision'],city,city)).fetchone()
        if item and sections.missing(arc,dict(item),True):
            held.append(dict(item=item['id'],run=job['run'],city=item['city'],revision=item['revision'],
                             title=item['title'],detail=job['message']))
    if skipped:
        return [r for r in held if r['item'] in outside]
    recovering={r[0] for r in control.execute("SELECT item FROM field_work WHERE status='active'")}
    held=[r for r in held if r['item'] not in outside|recovering]
    # A failed enrichment must leave an existing document in the
    # archive. Its hold therefore lives in the review journal only.
    for job in control.execute("""SELECT j.item,j.city,j.run,j.message,j.revision
        FROM verification_jobs j
        WHERE (j.status='held' OR (j.status='needs review' AND j.run IS NOT NULL))
        AND j.comparison IS NULL AND (?='' OR (j.city=? AND j.item IN (SELECT value FROM json_each(?))))
        AND NOT EXISTS(SELECT 1 FROM verification_jobs newer
                       WHERE newer.item=j.item AND newer.comparison IS NULL AND newer.id>j.id)
        ORDER BY j.updated DESC""",(city,city,selected)):
        item=db.execute("SELECT * FROM items WHERE id=? AND city=? AND revision=? AND stage='stored'",
                        (job['item'],job['city'],job['revision'])).fetchone()
        if not item or item['step'] not in ('done','recover'):
            continue
        # A declined reclassification can leave a complete, searchable
        # original. Show the hold without reopening a pending proposal.
        record=sections.missing(arc,dict(item),True,True)
        if record:
            meta=json.loads(record['metadata_json'] or '{}')
            held.append(dict(item=job['item'],run=job['run'],city=job['city'],revision=job['revision'],
                             title=meta.get('publisher_title') or meta.get('catalog_title') or item['title'],
                             detail=job['message']))
    return held

def review_reasons(control,rows,skipped):
    """Summarize existing evidence only. The authenticated review controls access."""
    from batch_candidate import approval
    import sqlite3
    for row in rows:
        job=control.execute("SELECT f.run,r.spec FROM field_work f JOIN runs r ON f.run=r.id WHERE f.item=?",
                            (row['item'],)).fetchone()
        if not job:
            continue
        row['run']=job['run']
        if not skipped:
            if row['detail'].startswith(approval.agent.INVESTIGATE):
                row['reason']=row['detail']
            elif approval.agent.LIMIT_STOP in row['detail']:
                row['reason']='Inspection limit reached. Pause the source run and open the title to check saved progress.'
            elif 'Repeated inspection without progress' in row['detail']:
                row['reason']='A reviewer repeated the same inspection. Open the title to check recovery options.'
            elif 'Use restriction or unresolved' in row['detail']:
                row['reason']='Use restricted or unclear. Open the title for review details.'
            elif reason:=approval.earlier_hold_reason(row['detail']):
                row['reason']=reason
            continue
        try:
            spec=json.loads(job['spec'])
            with closing(approval.open_managed(row['item'])) as worker:
                result=json.loads(worker.execute('SELECT result FROM docs WHERE id=?',(row['item'],)).fetchone()[0])
            label=result['label']
            basis=label.get('year_field')
            if result.get('scope',{}).get('external_exclusion'):
                row['reason']=label['uncertainty']
                continue
            if groups:=result.get('information_dates'):
                observed=approval.information_dates.catalogue_years(result)
                if not spec.get('gap') and not any(spec['start']<=y<=spec['end'] for y in observed):
                    row['reason']="Information years "+', '.join(map(str,observed))+f" · Outside {spec['start']}–{spec['end']}"
                continue
            if basis:
                date=label['dates'][basis]
            elif result.get('context_year'):
                basis,date='context',str(result['context_year'])
            elif result.get('scope',{}).get('date'):
                basis,date=result['scope']['date'].split(':',1)
            elif spec.get('requireYear'):
                row['reason']=f"No verified year · Required for {spec['start']}–{spec['end']}"
                if row.get('detail')==approval.agent.INSUFFICIENT_DATES:
                    row['reason']='Insufficient date evidence after two readings · '+row['reason']
                continue
            else:
                continue
            if date[:4].isdigit() and not spec.get('gap'):
                year=int(date[:4])
                if not spec['start']<=year<=spec['end']:
                    row['reason']=f"{basis.capitalize()} year {year} · Outside {spec['start']}–{spec['end']}"
        except (ValueError,TypeError,KeyError,AttributeError,OSError,sqlite3.Error):
            continue
    return rows


def queue(db,run=0,rejected=False,control=None,status=''):
    status=status or ('rejected' if rejected else 'pending')
    L.require(status in ('pending','held','skipped','rejected','approved','storage'),'Unknown review status.')
    if status not in ('held','skipped') and not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='merge_proposals'").fetchone():
        return []
    # Filter by the same original IDs counted on Results. Keep p.run intact
    # so the operator can see which follow-up actually created each proposal.
    city,members='',[]
    if run or status in ('held','skipped'):
        import runs
        if control is None:
            with closing(runs.database()) as control:
                return queue(db,run,rejected,control,status)
    if run:
        members=list(runs.history_ids(control,run))
        source=control.execute('SELECT city FROM runs WHERE id=?',(run,)).fetchone()
        if not source or not members:
            return []
        city=source[0]
    if status in ('held','skipped'):
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            rows=held_rows(db,control,arc,city,members,skipped=status=='skipped')
            review_reasons(control,rows,status=='skipped')
            if status=='skipped':
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone():
                    import meetings
                    for r in db.execute("""SELECT i.*,p.run,p.signature FROM items i
                            JOIN merge_proposals p ON p.item=i.id WHERE i.step='meeting_skip'
                            AND (?=0 OR p.run=?) ORDER BY i.id""",(run,run)):
                        if reader.visible(arc,r):
                            rows.append(dict(item=r['id'],city=r['city'],title=r['title'],run=r['run'],
                                revision=r['revision'],reason=r['detail'],meeting=meetings.related(db,r),
                                returnSignature=r['signature']))
                # Local meeting skips do not claim a worker or put the original on hold.
                seen=set()
                for ref,job,reason in control.execute("""SELECT ref,run,json_extract(detail,'$.detail')
                        FROM steps WHERE lane='classify' AND status='skipped'
                        AND json_extract(detail,'$.meeting.parent') IS NOT NULL
                        AND (?=0 OR run=?) ORDER BY id DESC""",(run,run)):
                    if ref in seen:
                        continue
                    seen.add(ref)
                    item=db.execute("SELECT * FROM items WHERE id=? AND step='initial'",(ref,)).fetchone()
                    if item and reader.visible(arc,item):
                        rows.append(dict(item=ref,run=job,city=item['city'],revision=item['revision'],
                                         title=item['title'],detail=reason,reason=reason))
            return rows
    if status=='approved':
        # Archive matches and automatic imports do not establish operator approval.
        rows=db.execute("""SELECT p.item,p.run,p.title,p.role,i.city,i.revision,i.sha,i.step,i.stage,i.doc,
            json_extract(p.payload,'$.field_review.resolution.classification') archiveClass
            FROM merge_proposals p JOIN items i ON i.id=p.item
            JOIN events e ON e.entity='item' AND e.ref=p.item AND e.action='operator_merge'
            AND json_extract(e.info,'$.signature')=p.signature
            WHERE i.stage='stored' AND i.step='done' AND i.doc IS NOT NULL
            AND (?=0 OR (i.city=? AND p.item IN (SELECT value FROM json_each(?))))
            ORDER BY e.at DESC""",(run,city,L.encode(members)))
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            return [dict(r) for r in rows if reader.visible(arc,r)]
    rows=db.execute("""SELECT p.item,p.run,p.title,p.role,p.created,p.signature,
           json_type(p.payload,'$.field_review.reassessment') IS NOT NULL reassessed,
           json_extract(p.payload,'$.changes') changes,
           json_extract(p.payload,'$.field_review.resolution.classification') archiveClass,i.city,i.revision,i.doc,i.detail FROM merge_proposals p JOIN items i ON i.id=p.item
           WHERE i.step=? AND (?=0 OR (i.city=? AND p.item IN (SELECT value FROM json_each(?))))
           ORDER BY p.created,p.item""",
           ({'rejected':'rejected','storage':'approved_storage'}.get(status,'merge'),run,city,L.encode(members)))
    return [dict(r,changes=json.loads(r['changes'])) if r['changes'] else dict(r) for r in rows]

def load(db,ident):
    item=L.get(db,'items',ident)
    L.require(item['step'] in ('merge','rejected'),'Proposal already handled or unavailable.')
    row=db.execute('SELECT * FROM merge_proposals WHERE item=?',(ident,)).fetchone()
    data=json.loads(row['payload'])
    L.require(digest(data)==row['signature'],'Proposal changed. Inspect the saved review.')
    return item,row,data

def version(db,row):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='review_versions'").fetchone():
        return db.execute('SELECT previous,attribution FROM review_versions WHERE item=? AND job=?',
                          (row['item'],row['job'])).fetchone()

def archive_comparison(arc,item,data):
    """Compare the live record with the exact signed update, without exposing the full archive row."""
    current=arc.execute("""SELECT metadata_json,pages,text_pages FROM documents
        WHERE id=? AND municipality=? AND sha256=? AND retrieval_status!='sealed_not_opened'""",
        (item['doc'],item['city'],item['sha'])).fetchone()
    update=data['update']
    if not current or list(current)!=update['snapshot']:
        return dict(stale=True)
    def fields(meta,text_pages):
        verified=meta.get('verified_document_type') or {}
        role=verified.get('role') if isinstance(verified,dict) else None
        values=dict(title=meta.get('publisher_title') or meta.get('catalog_title'),
                    role=role or meta.get('original_document_role') or meta.get('document_type'),
                    date=meta.get('verified_source_dates') or meta.get('reviewed_source_dates') or meta.get('catalog_date'),
                    topics=meta.get('source_topics'),text=text_pages)
        return {key:values[key] for key in data['changes'] if key in values}
    return dict(current=fields(json.loads(current[0] or '{}'),current[2]),
                proposed=fields(json.loads(update['encoded']),sum(bool(t.strip()) for t in data.get('text',{}).values())))

def detail(db,ident):
    import meetings
    item,row,data=load(db,ident)
    prior=version(db,row)
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        L.require(reader.visible(arc,item),'Document on hold.')
        comparison=archive_comparison(arc,item,data) if item['doc'] and 'update' in data else None
    return dict(item=ident,run=row['run'],city=item['city'],revision=item['revision'],signature=row['signature'],
                meeting=meetings.related(db,item),archiveComparison=comparison,
                step=item['step'],doc=item['doc'],message=item['detail'],
                previous=json.loads(prior[0]) if prior else None,attribution=json.loads(prior[1]) if prior else None,
                proposal={k:v for k,v in data.items() if k not in ('item','update','proofHash')})

def chosen_update(update,opinion):
    if not opinion:
        return update
    L.require(set(opinion['selected'])=={'topics'} and ('topics' in update['fields'] or not update['complete']),'Only reviewed topics may be updated.')
    meta=json.loads(update['encoded'])
    review.apply_opinion(meta,opinion)
    return dict(update,encoded=L.encode(meta),label_count=len(meta['source_topics']))

def decide(db,body,*,opinion=None):
    import intake
    action=body.get('decision')
    L.require(action in ('merge','reject','reopen') and type(body.get('item')) is int,'Choose one proposal.')
    if action=='merge' and L.get(db,'items',body['item'])['doc']:
        from batch_candidate import approval
        return approval.decide(db,body,None,opinion=opinion)
    with L.desk_slot(),L.worker_write(db):
        db.execute('BEGIN IMMEDIATE')
        item,row,data=load(db,body['item'])
        ident=item['id']
        L.require(item['revision']==body.get('revision') and row['signature']==body.get('signature')
                  and item['step']==('rejected' if action=='reopen' else 'merge'),'Stale selection. Open the proposal again.')
        event=dict(signature=row['signature'],run=row['run'])
        if opinion:
            event['opinion']=opinion
        L.event(db,'item',ident,'operator_'+action,event)
        if action!='merge':
            reason=str(body.get('reason','')).strip()[:1000]
            if action=='reject':
                L.require(reason,'Record why this result should stay out of the archive.')
                L.problem(db,item['city'],'item',ident,'Merge review',reason)
            L.change(db,ident,item['stage'],'rejected' if action=='reject' else 'merge',
                     reason if action=='reject' else WAIT)
            return dict(ok=True)
        L.require(body.get('allowStore') is True,'Confirm this merge.')
        L.require('field_review' not in data,'Reconnect the classification worker before approval.')
        L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Archive disk reserve reached')
        before=data['item']
        L.require(all(item[k]==v for k,v in before.items() if k not in ('revision','updated','detail','step')),
                  'Document changed since review.')
        L.original(item)
        prior=version(db,row)
        if prior:
            L.require(json.loads(prior[1])==attribution.publisher(db,item),'Publisher evidence changed. Reclassify before merging.')
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            L.require(reader.visible(arc,item),'Document on hold.')
        L.require(not item['doc'],'Document changed. Reopen the proposal.')
        L.require(digest(new_data(db,item))==digest({k:v for k,v in data.items() if k!='item'}),
                  'Text, source evidence or classification changed. Merge blocked.')
        review.store(db,item,approved=True,opinion=opinion)
        return dict(ok=True,document=L.get(db,'items',ident)['doc'])
