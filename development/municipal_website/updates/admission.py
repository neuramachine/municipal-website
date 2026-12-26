"""Private, metadata-only Katzrin admission. Never issue a publication receipt."""
from datetime import date
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit
import json
import re

from inputs import WORK, HERE, DOCS, FILES, NAME, check, decisions, digest, ro, sha
from build_resident import publisher

from resident_catalog import PREVIEW_STATUS as STATUS

APPROVALS = HERE.parents[3]/'source-approvals.json'
CAPABILITIES = dict(listing=True, original=True, metadata=True, text=False, answer_evidence=False,
                    semantic_processing=False, publication=False)
DENIED = dict.fromkeys(CAPABILITIES,False)


def approvals(path=APPROVALS):
    if not path.exists():
        return {}, None
    check(path.is_file() and not path.is_symlink(),'Unsafe website approval file')
    def unique(pairs):
        data = dict(pairs)
        check(len(data)==len(pairs),'Conflicting website approvals')
        return data
    raw = path.read_bytes()
    data = json.loads(raw,object_pairs_hook=unique)
    check(isinstance(data,dict) and all(re.fullmatch('doc-[a-f0-9]{20}',k)
          and isinstance(v,str) and re.fullmatch('[a-f0-9]{64}',v) for k,v in data.items()),
          'Invalid website approval file')
    return data,sha256(raw).hexdigest()


def public_url(url):
    u = urlsplit(url)
    check(publisher(url) and u.hostname==u.netloc and u.path.startswith('/') and not u.query
          and not u.fragment and not any(c.isspace() for c in url),'Unverified public publisher URL')
    return url


def original(doc,h,url=None):
    """Read back by stable identity. Never accept file paths from the browser or a review."""
    import inputs
    for _ in range(3):
        path,watched,epoch=_read_original(doc,h,url)
        if inputs.live_epoch(watched)==epoch:
            return path
    raise ValueError('Archive changed during original verification')


def _read_original(doc,h,url):
    import inputs
    with inputs.owner_snapshot(FILES[:3]) as (dbs,epoch):
        return checked_original(dbs,doc,h,url),FILES[:3],epoch


def checked_original(dbs,doc,h,url):
    """Use the caller's pinned rows for the URL, status and signed review."""
    import inputs
    from sqlite3 import Row
    db,col,runs=dbs[:3]
    reviewed=None
    row = db.execute("""select source_path,media_type,retrieval_status,metadata_json,metadata_status
            from documents join document_formats on document_id=id
            where id=? and sha256=? and municipality=? and not exists
            (select 1 from context_document_exclusions where document_id=? and source_sha256=?)""",
            (doc,h,NAME,doc,h)).fetchone()
    if url:
        matches=db.execute('select document_id from source_urls where url=?',(public_url(url),))
        check([r[0] for r in matches]==[doc],'Archive URL is missing or identifies another original')
    if row and json.loads(row[3]).get('catalogue_year_basis')=='information_dates':
        cursor=db.cursor()
        cursor.row_factory=Row
        entry=cursor.execute('select * from documents where id=? and sha256=?',(doc,h)).fetchone()
        meta=json.loads(row[3])
        proof=inputs.review(entry,meta,inputs.receipts(col,runs,hashes={h}))
        reviewed=inputs.indexed_metadata(db,col,entry,meta,proof)
    check(row and row[1]=='application/pdf' and not row[2].startswith(('sealed','excluded')),
          'Missing, restricted or unsupported original')
    meta=json.loads(row[3])
    check(not meta.get('municipal_context_source') and not meta.get('restrictions')
          and meta.get('source_permissions') is None
          and decisions.archive_access(meta,row[4],h,row[2],reviewed_metadata=reviewed)!='context',
          'Restricted original')
    path = Path(row[0])
    check(path.resolve(strict=True).is_relative_to(DOCS/'municipal_data/sources') and not path.is_symlink()
          and sha(path)==h and doc=='doc-'+h[:20],'Original identity changed')
    return path


def verified_fields(doc, h, meta, proof):
    """Project already resolved fields only. A completed topic gap is not a reviewed title."""
    result, capture = proof['resolution'], proof['capture']
    label, gates = result['label'],result['gates']
    url = public_url(proof['url'])
    check(proof['format_extension']=='.pdf' and capture['media']=='application/pdf',
          'Unsupported format. Private admission supports verified PDFs only.')
    check(doc=='doc-'+h[:20] and capture['sha256']==h and capture['authentication']=='none'
          and capture['http_status']==200 and capture['request_url']==capture['final_url']==url
          and url in meta.get('source_urls',[]) and meta.get('source_url',url)==url,
          'Publisher capture, archive URL or document identity differs')
    check(result['classification']=='verified' and label['decision']=='retain'
          and label['relationship']=='municipal' and label['municipality']==label['publisher']==NAME
          and all(result['judgments'][k]['result']=='authenticated' and result['judgments'][k]['final']==NAME
                  for k in ('publisher','municipality'))
          and gates['original']['sha']==h and gates['original']['state']=='available' and gates['classification_evidence']['state']=='verified'
          and not gates['classification_evidence']['unresolved'], 'Incomplete municipal evidence')
    evidence = {}
    def field(key,value):
        judgment=result['judgments'][key]
        check(judgment['result'] in ('confirmed','corrected') and judgment['final']==value
              and result['claims'][key]['value']==value,
              'Unresolved field '+key)
        pages=sorted({x['page'] for x in result['claims'][key]['evidence'].values()
                      if type(x.get('page')) is int and x['page']>0})
        check(pages and set(pages)<=set(proof['pages']), 'Missing page evidence for '+key)
        evidence[key]=dict(pages=pages,reason=judgment['reason'],result=judgment['result'],
                           value=value,readers=result['claims'][key].get('verified_by',[]))
    use=result['claims']['use']['value']
    check(use in ('clear','description_only'),'Unresolved use restriction')
    field('use',use)
    field('decision','retain')
    field('title',label['title'])
    field('relationship','municipal')
    field('role',label['role'])
    for key in ('subtype','purpose'):
        if label.get(key):
            field(key,label[key])
    basis=label['year_field']
    value=label['dates'][basis]
    check(result['date_gate_passed'] and gates['governing_date']['state']=='supported','Date not confirmed')
    field('date',basis+':'+value)
    check(label['title'] and label['role'],'Incomplete approved metadata')
    fields=dict(catalog_title=label['title'],document_type=label['role'])
    if basis in ('meeting','issued') and date.fromisoformat(value).isoformat()==value:
        fields.update(catalog_date=value,catalog_date_role=basis,catalog_year_strings=[value[:4]])
    elif basis=='reporting' and re.fullmatch('[0-9]{4}',value):
        fields.update(catalog_year_strings=[value],catalog_year_role=basis)
    else:
        raise ValueError('Unsupported or partial date role')
    for topic in label['topics']:
        field('topic/'+topic,topic)
    fields['source_topics']=label['topics']
    check(meta.get('source_topics')==label['topics'],'Archive topics differ from reviewed fields')
    if not meta.get('collection_field_completion'):
        check(meta['publisher_title']==label['title'] and meta['document_type']==label['role']
              and meta['verified_source_dates']==label['dates'] and meta['issuer_relationship']=='municipal',
              'Archive differs from reviewed metadata')
    return dict(meta=fields,url=url,pages=proof['pages'],evidence=evidence,review=digest(proof),
                capture=capture['observed_at'],date_role=basis,use=use,
                packet=proof['packet_sha256'],validation=result['validation'],method=result['review_method'],
                human=result['human_review'],subtype=label.get('subtype'),purpose=label.get('purpose'),
                version={k:capture[k] for k in ('request_url','final_url','media','authentication',
                          'observed_at','sha256','http_status','bytes')})


def restriction(row):
    meta=row['meta']
    info=meta.get('collection_evidence') or {}
    reason=[row.get('marker'),meta.get('issuer_relationship') or row['proof'].get('relationship'),
            info.get('archive_class'),info.get('date_basis')]
    if meta.get('municipal_context_source'):
        reason.append('Contextual source in Collection')
    if row['proof'].get('format') not in (None,'.pdf'):
        reason.append('Unsupported format '+row['proof']['format'])
    if row['proof'].get('exclusion'):
        reason.append(row['proof']['exclusion'])
    if row.get('retrieval','').startswith(('sealed','excluded')):
        reason.append(row['retrieval'])
    if info.get('source_review')=='ineligible':
        reason.append('Collection source review ineligible')
    if meta.get('restrictions') or meta.get('source_permissions') is not None:
        reason.append('Explicit source restrictions')
    reason.extend(info.get('limitations') or [])
    if row.get('error'):
        reason.append(row['error'])
    return 'Restricted · '+' · '.join(str(v) for v in reason if v)


def inspect_pdf(path,pages):
    import pymupdf
    with path.open('rb') as stream:
        check(stream.read(5)==b'%PDF-','Wrong original format')
    with pymupdf.open(path,filetype='pdf') as pdf:
        check(pdf.is_pdf and not pdf.needs_pass and not pdf.is_repaired and not pdf.embfile_count()
              and len(pdf)>0 and pages==list(range(1,len(pdf)+1)), 'Incomplete or unsafe PDF')


def packet(doc,row,details,exposure):
    proof=row['proof']
    return dict(municipality=NAME,doc=doc,sha=row['sha'],item=proof.get('item'),run=row.get('run'),
                receipt=proof.get('receipt'),source=details,exposure=exposure,private_inspection=True,
                restrictions=dict(use=details.get('use'),archive=row.get('access'),restricted=row['restricted']),
                scope='private proposal',requested=CAPABILITIES)


def proposal(packet,binding,grant):
    source=packet['source']
    return dict(sha=packet['sha'],meta=source['meta'],url=source['url'],pages=source['pages'],
                permissions=CAPABILITIES,approval=grant,binding=binding,
                receipt=packet['receipt'],review=source['review'])


def authority(history,binding,historical):
    """Only the uninterrupted current decision can authorize inclusion."""
    grant=historical
    included=False
    for event in history:
        action=event['action']
        if event['binding']!=binding or action in ('invalidate','hold','reject','revoke','reopen'):
            grant=None
            included=False
        elif action=='approve':
            grant=digest(event)
            included=False
        elif action in ('include','exclude'):
            included=bool(grant and action=='include')
    return grant,included


def verify_selection(doc,record,*,replay=False):
    """Recheck the live private register even for a cached build or a direct Reader launch."""
    approved,file_id=approvals()
    historical=approved.get(doc)
    h=record['sha']
    check(record['permissions']==CAPABILITIES and historical in (None,h),'Conflicting website approval')
    if replay:
        check(historical==h and record['approval']==file_id,'Unapproved historical replay')
        return
    import workflow
    with ro(WORK/'updates.sqlite3') as db:
        events=workflow.history(db).get(doc,[])
        exposure=workflow.exposures(db).get((doc,h))
    binding=record['binding']
    grant,included=authority(events,binding,digest([doc,h]) if historical else None)
    check(included and grant==record['approval'] and events[-1]['action']=='include','Selection revoked or stale')
    verified=events[-1]['details']['packet']
    check(verified['doc']==doc and verified['exposure']==exposure and not (exposure and exposure['final']!='no_visible_flag')
          and proposal(verified,binding,grant)==record,'Proposal differs from reviewed evidence')
    if grant!=digest([doc,h]):
        check(any(e['action']=='approve' and digest(e)==grant and e['details']['packet']==verified
                  and e['details']['permissions']==CAPABILITIES and e['details']['checked'] is True
                  for e in events),'No matching private approval')


def evaluate(doc,row,base,history,*,snapshot=None):
    h=row['sha']
    check(h==row['actual'] and not row['restricted'] and not row['error']
          and doc not in base['catalogue'] and doc not in base['hidden'],'Not an unrestricted new original')
    proof=row['proof']
    details=proof.get('admission',{})
    replay=base.get('retained_replay',{}).get(doc)
    if replay:
        check('replay_folder' in base and replay['sha']==h and replay['url'] in row['meta']['source_urls'],
              'Replay does not match the authorized original')
        details=replay
    historical=base.get('approved',{}).get(doc)
    exposure=base.get('exposures',{}).get((doc,h))
    binding=digest(['private-v1',base['identity'],doc,row,historical,exposure,CAPABILITIES])
    last=history[-1] if history and history[-1]['binding']==binding else {}
    action=last.get('action')
    grant,included=authority(history,binding,digest([doc,h]) if historical==h else None)
    result=dict(binding=binding,permissions=DENIED,actions=[],proposal=None,inspection=False,
                approval='historical' if historical==h else 'conflict' if historical else 'missing',
                publisher=details.get('url'),metadata=details.get('meta'),review=details.get('review'),
                capture=details.get('capture'),evidence=details.get('evidence'),stage='pending')
    def finish(reason,stage='pending'):
        result.update(reason=reason,stage=stage)
        return result
    if proof.get('format') not in (None,'.pdf'):
        return finish('Unsupported format '+proof['format']+'. Private admission supports verified PDFs only.')
    if proof.get('admission_error'):
        return finish(proof['admission_error'])
    if not details or not replay and not proof.get('receipt'):
        return finish('No independent admission evidence or verified publisher capture')
    if historical and historical!=h:
        return finish('Website approval binds a different SHA-256')
    path=(original(doc,h,details['url']) if snapshot is None else
          checked_original(snapshot[0],doc,h,details['url']))
    inspect_pdf(path,details['pages'])
    data=packet(doc,row,details,exposure)
    result.update(packet=data,inspection=True)
    if exposure and exposure['final']!='no_visible_flag':
        result['approval']='held'
        return finish('Source review hold · '+exposure['reason'],'held')
    if replay:
        check(historical==h,'No historical grant for replay')
        grant=base['approval_id']
        data['receipt']=replay['review']
        included=True
    if action in ('reject','hold','revoke'):
        state={'reject':'rejected','hold':'held','revoke':'revoked'}[action]
        result.update(actions=['reopen'],approval=state)
        return finish('Private decision · '+last.get('details',{}).get('reason',state),state)
    if not grant:
        queued=action=='request review'
        result.update(approval='pending' if history else 'missing',
                      actions=['approve','hold','reject']+([] if queued else ['request review']))
        return finish('No active website approval for this original and reviewed fields. '+
                      ('Queued for owner review.' if queued else 'Owner authorization required.'))
    result['approval']='historical' if grant==digest([doc,h]) else 'approved'
    if not included:
        result['actions']=['include','revoke','hold']
        return finish('Approved for private use. Select to rebuild the proposal.','eligible')
    result.update(permissions=CAPABILITIES,actions=['exclude','revoke'],proposal=proposal(data,binding,grant))
    return finish('Verified original and metadata only','proposed')
