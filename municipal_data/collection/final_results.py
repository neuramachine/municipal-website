"""Read-only collection outcomes. Count unique originals, not links or review attempts."""
from contextlib import closing
import json

import ledger as L
import merge_queue
import meetings
import reader
import runs
import web_discovery


def item_reason(item):
    return {'merge':'Pending approval in Review.','rejected':'The proposal was rejected.',
            'approved_storage':'Approved. Archive storage is pending.',
            'recover':'Archive match requires text recovery.',
            'process':'Text extraction is pending.'}.get(item['step'],item['detail'])


def decision(item,record,meta,reason):
    if not record:
        return 'Not ready',reason or 'No matching archive record.'
    evidence=meta.get('collection_evidence') or {}
    if (record['metadata_status']=='municipal_archive_context_only' or
            evidence.get('archive_class')=='context_only' or evidence.get('source_review_eligible') is False):
        reasons=list(evidence.get('limitations') or [])
        if evidence.get('governing_date')=='held' and not reasons:
            reasons.append('Governing date has not been verified.')
        if evidence.get('date_basis') and evidence['date_basis'] not in ('meeting','issued'):
            reasons.append('The recorded date is neither a meeting date nor an issue date.')
        if meta.get('issuer_relationship') and meta['issuer_relationship']!='municipal':
            reasons.append('The issuer is not the municipality.')
        return 'Excluded',' · '.join(dict.fromkeys(reasons)) or 'Archive policy excludes decision processing.'
    # Only the downstream queue can confirm that its own readings have passed.
    stage,note=runs.approval.decision_stage(item)
    if not stage or stage=='unavailable':
        if item['step']!='done':
            return 'Not ready',reason
        if record['metadata_status']=='catalog_only_not_source_validated':
            note='Catalogue information only. The original and date need review. '+note
        return 'Unconfirmed',note
    if stage=='extract':
        return 'Ready','Decision Desk is ready for extraction.'
    if stage in ('check_extract','resolve_extract','compare','done'):
        return 'Reviewed' if stage=='done' else 'In progress','Decision Desk · '+stage.replace('_',' ')
    if stage in ('context','screened','hold'):
        return 'Excluded',note or {'context':'Supporting source only.','screened':'Discovery only.',
                                    'hold':'On hold in Decision Desk.'}[stage]
    return 'Not ready',{'inbox':'Waiting for page preparation and independent source review.',
            'read':'Source reading and date verification are pending.',
            'check_read':'Independent English verification is pending.',
            'resolve_read':'Translation adjudication is pending.'}.get(stage,'Decision Desk · '+stage)


def row_view(db,control,arc,run,item,group,proposal):
    ident=item['id']
    base=dict(id=ident,group=group)
    if group=='protected':
        if (item['step']=='review_failed' and item['stage']=='held' and not item['doc']
                and item['city']==control.execute('SELECT city FROM runs WHERE id=?',(run,)).fetchone()[0]
                and reader.visible(arc,dict(item,stage='processed'))):
            return dict(base,title=item['title'],eligibility='Excluded',reason=item['detail'])
        return dict(base,title='Access restricted',eligibility='Excluded',
                    reason='Protected original, unresolved attribution or archive identity mismatch.')
    record=arc.execute("""SELECT * FROM documents WHERE id=? AND municipality=? AND sha256=?
        AND retrieval_status!='sealed_not_opened'""",(item['doc'],item['city'],item['sha'])).fetchone()
    meta=json.loads(record['metadata_json'] or '{}') if record else {}
    evidence=meta.get('collection_evidence') or {}
    step=item['step']
    reason=item_reason(item)
    proposed={}
    notes=[]
    if proposal:
        payload=json.loads(proposal['payload'])
        valid=merge_queue.digest(payload)==proposal['signature'] and payload['item']['sha']==item['sha']
        if record and valid and (meta.get('collection_approval') or {}).get('signature')==proposal['signature']:
            resolution=payload.get('field_review',{}).get('resolution',{})
            notes=[n['reason'] for n in resolution.get('date_notes',[]) if n.get('reason')]
        if valid and step in ('merge','meeting_skip','rejected','approved_storage'):
            proposed=payload
            if step=='merge':
                base.update(changes=payload.get('changes'),
                            archiveClass=payload.get('field_review',{}).get('resolution',{}).get('classification'))
        elif not valid:
            reason='Proposal identity changed. Inspect the saved review.'
    if not record and not proposed:
        last=control.execute("""SELECT lane,status,detail FROM steps WHERE run=? AND ref=?
            AND lane IN ('classify','store','process') ORDER BY id DESC LIMIT 1""",(run,ident)).fetchone()
        if last:
            detail=json.loads(last['detail'])
            if last['status'] in ('interrupted','error','deferred','active'):
                reason=last['lane'].capitalize()+' · '+(detail.get('error') or detail.get('reason') or last['status'])
            elif last['lane']=='classify':
                reason=detail.get('message') or detail.get('detail') or reason
    eligibility,why=decision(item,record,meta,reason)
    if step=='meeting_skip':
        eligibility,why='Skipped',item['detail']
    doc=record['id'] if record else None
    role=meta.get('verified_document_type')
    role=(role.get('role') if isinstance(role,dict) else None) or meta.get('original_document_role') or meta.get('document_type')
    dates=meta.get('verified_source_dates') or meta.get('reviewed_source_dates') or {}
    dates={k:v for k,v in dates.items() if v and k!='catalogue_year'}
    year=evidence.get('context_year') or proposed.get('field_review',{}).get('resolution',{}).get('context_year')
    if not dates and year:
        dates={'context_year_only':str(year)}
    if not dates and meta.get('catalog_date'):
        dates={'catalogue_only':meta['catalog_date']}
    path=L.Path(item['path'] or '').resolve()
    target={'item':ident} if path.is_relative_to(L.DATA.resolve()) and path.is_file() else None
    if record:
        path=L.Path(record['source_path'] or '').resolve()
        if path.is_relative_to(L.DATA.resolve()) and path.is_file():
            target={'doc':doc}
    pdf=(item['media'] or '').startswith('application/pdf') or path.suffix.lower()=='.pdf'
    scan=target if pdf and target and ('doc' in target or step=='merge') else None
    return dict(base,title=meta.get('publisher_title') or meta.get('catalog_title') or proposed.get('title') or item['title'],
                doc=doc,step=step,original=target,pdf=pdf,scan=scan,
                candidate=bool(item['extraction']),archiveText=bool(record and record['text_pages']),
                classification=evidence.get('archive_class') or (record['metadata_status'] if record else step),
                role=role if record else proposed.get('role'),subtype=meta.get('document_subtype'),
                dates=dates if record else proposed.get('dates',{}),dateNotes=list(dict.fromkeys(notes)),
                subjects=meta.get('source_topics') if record else proposed.get('topics'),
                meeting=meetings.related(db,item),eligibility=eligibility,reason=why)


def results(db,control,q):
    run=int(q['run'])
    job=control.execute('SELECT city,status,spec FROM runs WHERE id=?',(run,)).fetchone()
    L.require(job,'Unknown run')
    groups={key:[] for key in ('archived','duplicates','updated','existing','local','protected')}
    selected=q.get('group','all')
    L.require(selected=='all' or selected in groups,'Unknown result group')
    members=runs.history_files(control,run)
    pending=0
    matches=set()
    downloads=dict(new=0,unchanged=0,updated=0)
    for row in control.execute("SELECT detail FROM steps WHERE run=? AND status='ok' AND lane='file'",(run,)):
        d=json.loads(row[0])
        match=d.get('same_bytes') or (d.get('item') if d.get('step') in ('done','recover') else None)
        if match:
            matches.add(match)
        if d.get('updated'):
            downloads['updated']+=1
        elif match or d.get('known') or d.get('unchanged') and d.get('downloaded'):
            downloads['unchanged']+=1
        elif d.get('step')=='process':
            downloads['new']+=1
    # Count only actual dispatch exclusions. Historical runs cannot be reconstructed
    # from today's URLs without counting links first captured by that very run.
    downloads['skipped']=control.execute('SELECT count(*) FROM skipped_urls WHERE run=?',(run,)).fetchone()[0]
    spec=json.loads(job['spec'])
    writes={ref:json.loads(detail) for ref,detail in control.execute("""SELECT ref,detail FROM steps
        WHERE run=? AND status='ok' AND lane IN ('classify','store')
        AND (json_extract(detail,'$.readback') OR json_extract(detail,'$.stage')='enriched') ORDER BY id""",(run,))}
    proposals=db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone()
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        for ident in members:
            item=L.get(db,'items',ident)
            if item['city']!=job['city'] or not reader.visible(arc,item):
                group='protected'
            elif item['doc']:
                hit=arc.execute("""SELECT id FROM documents WHERE id=? AND sha256=? AND municipality=?
                                  AND retrieval_status!='sealed_not_opened'""",(item['doc'],item['sha'],job['city'])).fetchone()
                receipt=json.loads(item['receipt'] or '{}')
                proposal=proposals and db.execute("""SELECT json_extract(p.payload,'$.item.doc') previous
                    FROM merge_proposals p WHERE p.item=? AND p.run=? AND EXISTS (
                    SELECT 1 FROM events e WHERE e.entity='item' AND e.ref=p.item AND e.action='operator_merge'
                    AND json_extract(e.info,'$.signature')=p.signature)""",(ident,run)).fetchone()
                write=writes.get(ident,{})
                own=receipt.get('document_id')==item['doc'] and (receipt.get('approval') or {}).get('run')==run
                if not hit:
                    group='protected'
                elif write.get('stage')=='enriched' or (proposal and proposal['previous']):
                    group='updated'
                elif own or proposal or (write.get('readback') and write.get('document_id')==item['doc']):
                    group='archived'
                else:
                    group='duplicates' if ident in matches else 'existing'
            else:
                group='local'
            groups[group].append(ident)
            if group!='protected' and item['step']=='merge':
                pending+=1
        rows=[(group,i) for group,items in groups.items() if selected in ('all',group) for i in items]
        offset=min(max(0,int(q.get('offset',0))),max(0,(len(rows)-1)//20*20))
        files=[]
        for group,ident in rows[offset:offset+20]:
            proposal=proposals and db.execute('SELECT signature,payload FROM merge_proposals WHERE item=?',(ident,)).fetchone()
            files.append(row_view(db,control,arc,run,L.get(db,'items',ident),group,proposal))
    return dict(counts={k:len(v) for k,v in groups.items()},files=files,total=len(rows),offset=offset,
                status=job['status'],pending=pending,web=web_discovery.report(control,run),
                downloads=downloads if 'file' in spec['lanes'] else None,provider=spec.get('webProvider',''))
