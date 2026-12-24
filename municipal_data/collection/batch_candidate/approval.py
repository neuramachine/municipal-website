"""Field-level proposals for an explicitly linked Desk or a disposable validation copy."""
from contextlib import closing,contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time

import ledger as L
import meetings
import collect_2020
import intake
import merge_queue as queue
import process
import review
import sections
import attribution
import reader
from . import contract as C, evidence as E, passage_proof as P, store as S, worker_result
from . import agent, agent_source, information_dates

FORMAT='collection-fields-1'
LIVE_STATE=L.HERE/'state'
LINKED_WORKER=None


class ScopeHold(ValueError):
    """Authenticated source falls outside the operator's selected scope."""


def open_managed(i):
    path=managed_path(i)
    L.require(path.resolve()==path and path.is_file() and path.stat().st_nlink==1,'Missing or unsafe worker history')
    return L.connect(path,'ro')


def managed_path(i):
    L.require(type(i) is int and i>0,'Invalid collection item')
    return L.STATE/'field-reviews'/f'{i}.sqlite3'


def authorize_desk(db,worker,i=None):
    """Only the local launch configuration selects a worker. Never accept a path from HTTP."""
    if L.STATE!=LIVE_STATE:
        isolated(db)
        return
    path=Path(worker.execute('pragma database_list').fetchone()[2])
    L.require((path==LINKED_WORKER or i is not None and path==managed_path(i))
              and L.ARCHIVE.resolve()==L.DATA/'database/corpus.sqlite3'
              and L.corpus.ROOT==L.DATA and collect_2020.OUT==L.DATA/'expansion_2020'
              and Path(db.execute('pragma database_list').fetchone()[2])==LIVE_STATE/'collection.sqlite3'
              and worker.execute('pragma query_only').fetchone()[0],
              'Open the Desk with its trusted classification worker.')


def isolated(db):
    root=L.STATE.resolve()
    L.require(root.parent==S.ROOT.resolve() and root.name.startswith('approval-')
              and L.corpus.ROOT.resolve()==root and collect_2020.OUT.resolve()==root/'expansion'
              and L.ARCHIVE.resolve()==root/'corpus.sqlite3'
              and Path(db.execute('pragma database_list').fetchone()[2])==root/'collection.sqlite3'
              and all(f.stat().st_nlink==1 for f in (L.ARCHIVE,root/'collection.sqlite3')),
              'Requires disposable Collection Desk copies')


def resolve(packet,groups,sources):
    """Only the worker supplies readings. The operator supplies a selection, never a result."""
    L.require(S.current_contract(packet) and packet['classification_mode']=='verify' and
              (agent_source.active(packet) or
               all(all(stage in groups.get(s,{}) for stage in C.READS) for s in packet['sections'])),
              'Missing independent source review')
    L.require(set(sources)=={s+'/'+stage for s,rows in groups.items() for stage in rows}
              and len({r['request'] for r in sources.values()})==len(sources)
              and len({r['response'] for r in sources.values()})==len(sources),
              'Missing or repeated review receipt')
    if agent_source.active(packet):
        L.require(all(r['seal']==C.digest(packet) for r in sources.values()),'Changed agent evidence')
        _,result=agent.replay(packet,groups)
    else:
        result=C.resolve(packet,groups)
    L.require(result and result['validation']=='independently_reviewed'
              and (result['classification']=='verified' or packet.get('agent_policy') in agent_source.ARCHIVE_POLICIES
                   and result['classification']=='context_only') and result['label']['decision']=='retain',
              'Unverified classification')
    return result


def check_years(result,selected):
    groups=result.get('information_dates',[])
    observed=information_dates.years(groups)
    # Never let a publication/edition year stand in for disputed table years.
    independent_fact=(result.get('information_date_version') in (2,3,4) and
                      any(g['kind']!='document' for g in groups) and not set(observed).isdisjoint(selected))
    if ('information_dates' in result and not independent_fact and not any(g['kind']=='measurement' for g in groups)
            and any(g['kind']=='measurement' for stage in C.READS
                    for g in result['readings'][stage].get('information_dates',[]))):
        raise ScopeHold('Readers could not verify the measurement years')
    label=result['label']
    if not observed and label['year_field']:
        observed=[int(label['dates'][label['year_field']][:4])]
    if observed and set(observed).isdisjoint(selected):
        raise ScopeHold('Verified year outside selected scope')


def eligible(p,r,*,already_stored=False):
    """Apply archive policy to the resolver's output. No fallback to issue dates for meetings."""
    b,g,label=p['bound'],r['gates'],r['label']
    general = r.get('archive_policy')==agent.review.ARCHIVE_POLICY and p.get('agent_policy') in agent_source.SUBJECT_CHECKS
    context = general and r['classification']=='context_only'
    review.valid_label(dict(label),b,undated_context=context and not r['date_gate_passed'])
    L.require(g['original']['sha']==b['sha']==r['sha256'] and g['original']['state']=='available'
              and b['published'] and (g['attribution']['state']=='supported' and label['issuer']
                   or context and label['issuer'] is None and 'issuer' not in r['claims']
                   and agent_source.authenticated(b) and 'relationship' in r['claims'])
              and (not b['archive'] or E.completing(b)) and not b['other_editions'] and not b['other_archive'],
              'Original, attribution or edition conflict')
    L.require(g['classification']['state']==('context_only' if context else 'verified')
              and not g['classification']['issues'] and set(label['topics'])<=C.VOCAB.keys() and not label['coverage']
              and (label['topics'] or context or general and p.get('agent_policy') in agent_source.OMISSION_POLICIES),
              'Essential classification or registered topic missing')
    L.require((context or label['subtype'] and label['purpose']) and
              sorted(v['value'] for v in r['claims'].values() if v['field']=='topic')==
              sorted(label['topics']+r['proposals']) and
              all(t.startswith('new.') for t in r['proposals']),'Changed topic or purpose evidence')
    L.require(not any(w.get('impact')=='decision_only' for notes in r['audit'].values() for w in notes),
              'Decision Desk cannot enforce a required downstream hold')
    if C.X.active(p):
        L.require(not r['blocked'] and not set(r['withheld_topics']).intersection(label['topics'])
                  and all(v['outcome'] not in ('blocked','requires_adjudication') for v in r['resolution_issues']),
                  'Unresolved classification or missing independent topic evidence')
        if 'investigation_policy' in p:
            from . import investigation
            investigation.authorize(p,r)
        else:
            L.require(all(r['claims']['topic/'+t].get('corroboration') or any(
                d['claim']=='topic/'+t and d['choice'] in ('A','B') for d in r['disputed'])
                for t in label['topics']),'Unresolved classification or missing independent topic evidence')
    basis=label['year_field']
    required=C.required_basis(label['role'])
    if context and not r['date_gate_passed']:
        L.require(not basis and not r['date_context'] and g['governing_date']['state']=='held'
                  and not r['proof']['pending'], 'Unverified date or unfinished review')
        return agent.review.authorize(p,r)
    L.require(not required or required==basis,'Wrong catalogue date role')
    if basis=='reporting':
        if agent_source.active(p):
            L.require(required=='reporting' and r['date_gate_passed'] and g['governing_date']['state']=='supported'
                      and r['claims']['date']['value']=='reporting:'+label['dates'][basis],
                      'Unverified reporting period')
        else:
            L.require(required=='reporting' and 'reporting' in r['claims'],'Unverified reporting period')
    else:
        date=r['date_context']
        L.require(r['date_gate_passed'] and g['governing_date']['state']=='supported' and date
                  and basis in ('meeting','issued') and date['role']==('meeting' if basis=='meeting' else 'document')
                  and date['page'] and (date['quote'] or agent_source.active(p) and date['source'])
                  and len(date['date'])==10
                  and date['date']==label['dates'][basis],'Missing verified governing date')
    proof=r['proof']
    L.require(not proof or not proof.get('pending'),'Text review still running')
    if agent_source.active(p):
        return agent.review.authorize(p,r)
    if proof and 'accepted' in proof:
        transcriptions={**proof['accepted'],**proof.get('context_only',{})}
        if C.X.recovery(p):
            L.require(not any(P.detached(p,k,r['source_ranges']) for k in proof['accepted']),
                      'Search text detached from a qualification')
    if p.get('selective'):
        L.require(g['archive']['state']=='pending_approval' and
                  g['classification_evidence']['state']=='verified' and proof and
                  not P.unverified(p,r['claims'],proof,r.get('evidence_dependencies',())),
                  'Unverified text-dependent classification')
        if not already_stored:
            # An older sealed resolver can still reproduce its historical result.
            # Never grant fresh authority to its formatting-only transcription.
            L.require(all(row['finding']!='format_only' for k in transcriptions
                          for row in proof['history'][k]['readings'].values()),
                      'Formatting evidence requires a new passage review')
    elif not proof or not proof['accept']:
        # Without complete text proof, only fields supported directly on original views
        # (or the authenticated publisher record) can authorize a new import.
        def original(claim):
            return (claim['source'] in p['images'] or claim['source']=='publisher') and all(
                original(c) for c in [*claim.get('other_sections',[]),*claim.get('supporting_rows',[]),
                                      *([claim['corroboration']] if 'corroboration' in claim else [])])
        L.require(all(original(c) for c in r['claims'].values()),'Unverified text-dependent classification')
    if proof and 'accepted' in proof:
        if not already_stored:
            L.require(all(P.corroborated(p,k,value) for k,value in transcriptions.items()),
                      'Uncorroborated transcription requires a new passage review')
        return P.passages(p,proof)
    return []


# The registry has broad roles. Subtype is an independently verified description,
# not an enum. Accept only complete, unambiguous classes in this route. Never
# infer a class from search terms, titles, topics or fragments of the original.
SUPERVISED_TYPES = {
    'council_minutes': re.compile(
        r'(?:regular|ordinary) (?:(?:municipal|local|city|regional) )?'
        r'(?:plenary council|council(?: plenary)?)(?: meeting| session)? minutes'),
    'procurement_minutes': re.compile(
        r'(?:(?:public|municipal) )?(?:tenders?|procurement)(?: committee)? '
        r'(?:financial )?bid(?: envelope)? opening(?: meeting| session)? minutes'),
}


def _pilot_scope(label):
    """Frozen version 3 approval rules. Only explicit reassessment can supersede them."""
    pattern=SUPERVISED_TYPES.get(label['role'])
    subtype=re.sub(r'[\s_‐‑-]+',' ',label['subtype'].strip().casefold())
    if not (label['relationship']=='municipal' and label['year_field']=='meeting'
            and pattern and pattern.fullmatch(subtype)):
        raise ScopeHold(
              'Outside supervised scope or ambiguous subtype. Results kept privately. '
              'Only regular council minutes and procurement committee bid-opening minutes qualify. '
              f"{label['role']} · {label['subtype']}")


def proposal(db,item,worker,*,index,approved=False,reassess=False,inspect_hold=False,update=None,years=None):
    # Re-read the item, authenticated publisher chain, link history, scope, capture and bytes.
    current,bound=E.origin(item['id'])
    observed=dict(bound)
    changed={'revision','step','updated','detail'}
    if item['doc']:
        L.require(not reassess and bound['archive']==item['doc'] and item['stage']=='stored'
                  and item['step'] in ('done','recover'),'Invalid archive completion')
        # After a crash the archive may already contain the exact approved update.
        # Rebuild from the signed preimage. Check the live row under the archive lock below.
        if approved:
            L.require(update,'Missing archive update')
            sealed=S.packet(worker,item['id'])['bound']
            bound.update(archive_info=sealed['archive_info'],status=sealed['status'])
    elif approved:
        did='doc-'+item['sha'][:20]
        L.require(current['doc'] in (None,did) and bound['other_archive'] in (None,did),'Conflicting archive edition')
        bound.update(other_archive=None)
        if current['step']=='done':
            L.require(current['doc']==did and current['stage']=='stored','Changed stored identity')
            changed.update(('stage','doc','receipt','title','years'))
            bound.update(stage=item['stage'],archive=None,status=None,archive_info={})
    if reassess:
        L.require(item['stage']=='held' and item['step']=='review_failed' and not item['doc']
                  and (current==item or current['stage'] in ('processed','stored')),
                  'Not a completed classification hold')
        changed.add('stage')
        bound.update(stage='processed')
    L.require(current==L.get(db,'items',item['id']) and not current['owner'] and
              all(current[k]==v for k,v in item.items() if k not in changed)
              and (item['doc'] or (reassess or item['stage']=='processed' and item['step']=='initial')),
              'Document changed since review')
    p=S.packet(worker,item['id'])
    extraction=bound['saved']
    if item['doc'] and not extraction and not agent_source.active(p):
        extraction=E.digest(process.extract(L.original(item),item['media'],p['coverage']['ocr']))
    L.require(p['bound']==dict(bound,revision=item['revision']-int(reassess),step='initial' if reassess else item['step'])
              and p['extraction']==extraction,'Stale source evidence')
    expected=p
    if agent_source.active(p):
        L.require(p==agent_source.rebuild(item,p),
                  'Agent packet no longer matches original')
    if not approved and C.X.document_only(p):
        L.require(C.X.recovery(p),'Fresh substance and passage context checks required')
    p,groups,sources,saved=worker_result.completed(worker,item['id'],verified_bound=observed,
                                                   inspect_skip=reassess and inspect_hold)
    L.require(p==expected,'Worker packet changed during approval')
    if L.STATE==LIVE_STATE:
        L.require(all(s['seal']==C.digest(p) for s in sources.values()),
                  'Historical fixture receipts cannot authorize a live import')
    doc=E.original_extraction(item)
    L.require(doc['extension']==p['format'] and len(doc['sections'])==p['coverage']['units'],
              'Changed extraction or page count')
    attachment=None
    if agent_source.active(p) and meetings.undated_context(saved):
        attachment=meetings.reader_link(item,p,saved) or meetings.reviewed_link(db,item)
    if reassess:
        continuation=S.setting(worker,'loop_recovery')
        if continuation:
            sid=continuation['section']
            prefix={k:v for k,v in groups.items() if (len(k),k)<(len(sid),sid)}
            step,prior=agent.replay(p,prefix)
            L.require(not step and prior['state']=='held' and C.digest(prior)==continuation['result']
                      and continuation['revision']==item['revision'] and agent.continuation_role(p,prior) in groups.get(sid,{}),
                      'Invalid continuation history')
        L.require(p.get('agent_policy') in (agent_source.V44,agent_source.V5) and continuation or
                  p.get('agent_policy')==agent_source.V3 or
                  p.get('agent_policy')==agent_source.V4 and saved['state']=='held' or
                  attachment or inspect_hold and agent_source.active(p), 'Ineligible historical review')
        L.require(len({v['request'] for v in sources.values()})==len(sources)
                  and len({v['response'] for v in sources.values()})==len(sources),
                  'Repeated review receipt')
        step,replayed=agent.replay(p,groups)
        L.require(not step and replayed==saved,'Worker classification changed')
        r=agent.review.archive_result(saved) if p['agent_policy']==agent_source.V3 else saved
        if p['agent_policy']==agent_source.V4 and saved['state']=='held':
            readings=saved['readings']
            pending=agent.review.questions(readings,policy=agent_source.V4)
            r=agent.review.finish(agent_source.Source(p),readings,pending,saved['inspections'],reassess=True)
        if inspect_hold:
            return p,r,sources
        L.require(r['state']=='pending_approval','Further source review needed. '+r['label']['uncertainty'])
    else:
        r=resolve(p,groups,sources)
        L.require(C.digest(r)==C.digest(saved),'Worker classification changed')
    already_stored=approved and not item['doc'] and (current['step']=='done' or observed['other_archive']==did)
    label=r['label']
    # Apply the run's year filter to the authenticated, replayed classification
    # before asking whether the archive could accept it. Older context records
    # otherwise fail the archive's minimum year check instead of being excluded.
    if years is not None:
        check_years(r,years)
    passages=eligible(p,r,already_stored=already_stored)
    if p.get('agent_policy')==agent_source.V3 and not reassess:
        _pilot_scope(label)
    proof=dict(format=FORMAT,original_sha256=item['sha'],city=item['city'],url=item['url'],
               capture=process.capture(db,item),binding=p['bound'],packet_sha256=C.digest(p),
               relationships=[dict(city=c,url=u,proof=json.loads(v)) for c,u,v in db.execute(
                   'select city,url,proof from links where item=? order by city,url',(item['id'],))],
               extraction_sha256=p['extraction'],format_extension=p['format'],
               ocr_pages=p['coverage']['ocr'] if p.get('local_ocr_sha') else doc['ocr'],pages=sorted(map(int,doc['sections'])),
               render=p.get('render'),coordinates=(r['proof']['coordinates'] if agent_source.active(p)
                                                  else p.get('passage_plan',{}).get('parts',{})),
               judgments=groups,requests=sources,resolution=r,index=index,
               passages=passages if index else [])
    if attachment:
        proof['meeting_attachment']=attachment
    if reassess:
        proof['reassessment']=dict(policy=r['archive_policy'],original_result_sha256=continuation['result'] if continuation else C.digest(saved),
                                   prior_state='held' if continuation else saved['state'],prior_detail=item['detail'])
    initial=next(v for k,v in sources.items() if k.endswith('/initial'))
    model=('codex:' if initial['mode']=='codex' else '')+initial['model']
    data=dict(model=model,effort=initial['effort'],
                title=label['title'],role=label['role'],topics=label['topics'],proposals=r['proposals'],
                dates=label['dates'],issuer=label['issuer'],publisher=label['publisher'],
                relationship=label['relationship'],reason=label['reason'],field_review=proof,
                archive='pending_approval',searchable=len(proof['passages']),
                source_review='ineligible' if r.get('archive_policy') and not agent.review.source_review_allowed(r)
                              else 'requires_sync',
                decision_extraction=False)
    if item['doc']:
        _completion(item,data,update if approved else None)
    return data


def stage(db,ident,worker,*,index=True,run=None,years=None,undated=False,reconsider=None,consent=None):
    authorize_desk(db,worker,ident)
    with L.desk_slot(),L.worker_write(db):
        db.execute('begin immediate')
        item=L.get(db,'items',ident)
        if reconsider is not None:
            L.require(item['revision']==reconsider and years is not None,'Stale reassessment')
        data=proposal(db,item,worker,index=index,reassess=reconsider is not None,years=years)
        r=data['field_review']['resolution']
        if years is not None and not r['label']['year_field'] and not r.get('information_dates'):
            if r.get('context_year'):
                if r['context_year'] not in years:
                    raise ScopeHold('Verified year outside selected scope')
            elif attachment:=data['field_review'].get('meeting_attachment'):
                if int(attachment['date'][:4]) not in years:
                    raise ScopeHold('Verified year outside selected scope')
            elif not undated or r['classification']!='context_only':
                raise ScopeHold('Undated documents excluded by run settings')
        if reconsider is not None:
            L.event(db,'item',ident,'archive_reassessment',data['field_review']['reassessment'])
        if attachment:=data['field_review'].get('meeting_attachment'):
            meetings.remember(db,item,attachment)
        result=queue.stage(db,item,run=run,update=data)
        if r.get('catalogue_review',{}).get('role_options'):
            return dict(result,detail='Readers proposed different document types. Check the original in Review before approval.')
        if not consent or reconsider is not None:
            return result
        if (r.get('catalogue_review',{}).get('text_first') and title_number_disagreement(r['readings'])
                and not any(k.startswith('p') for k in r['claims']['title']['sources'])):
            return dict(result,detail='Readers disagree on title number order. Check the heading in Review.')
        mode=consent['policy']
        L.require(run and mode in ('verified','eligible') and r.get('agent_policy') in agent_source.SCOPE_POLICIES
                  and r.get('validation')=='independently_reviewed' and r.get('state')=='pending_approval',
                  'Automatic approval requires a qualifying new Source Agent reading')
        if mode=='verified' and r['classification']!='verified':
            return result
        # Bind the new proposal and the operator's run-scoped grant in one ledger commit.
        pending,row,_=queue.load(db,ident)
        approval=dict(signature=row['signature'],revision=pending['revision'],run=run,
                      simulated=L.STATE!=LIVE_STATE,method='automatic',policy=mode,
                      authorized_at=consent['at'],approved_at=time.time(),source_revision=item['revision'])
        record_approval(db,pending,approval)
        L.change(db,ident,pending['stage'],STORING,'Automatically approved. Awaiting archive verification.')
        L.running()
    # Never reclassify if storage alone fails. Startup and Retry storage use the same receipt.
    try:
        out=_finish(db,ident,worker)
        return dict(result,detail='Automatically archived',document=out['document'],stored=True)
    except (Exception,SystemExit) as exc:
        return dict(result,detail='Approved. Retry storage. '+str(exc)[:180],awaitingStorage=True)



def pages_for(proof):
    # The existing page reader has one text field per physical page. Give it one
    # intact excerpt. Each remaining passage gets a separate full-text search row.
    pages={n:'' for n in proof['pages']}
    extra=[]
    for part in proof['passages']:
        page,text=int(part['source']),part['text']
        L.require(page in pages and (proof.get('format_extension')!='.pdf' or part['page']==page),
                  'Invalid passage locator')
        if len(text)>len(pages[page]):
            pages[page],text=text,pages[page]
        if text:
            extra.append((page,text))
    return list(pages.items()),extra



def _completion(item,data,approved):
    """Project only independently supported gaps. Keep all existing archive evidence."""
    proof=data['field_review']
    b=proof['binding']
    result=proof['resolution']
    label=result['label']
    L.require(E.completing(b) and b['archive']==item['doc'] and proof['format_extension']=='.pdf',
              'Expected an incomplete archived PDF')
    if result['classification']!='verified':
        raise ScopeHold('Context only. Existing archive permissions and evidence preserved.')
    if approved:
        snapshot=approved['snapshot']
    else:
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            _original(arc,item,item['doc'])
            row=sections.missing(arc,item,True)
            L.require(row,'Archive changed or already complete')
            snapshot=list(row)
    raw,total,text_pages=snapshot
    meta=json.loads(raw or '{}')
    L.require(E.digest(meta)==b['archive_info']['metadata_digest'] and text_pages==b['archive_info']['text_pages']
              and total in (0,len(proof['pages'])),'Archive evidence or page count changed')
    gaps=sections.archive.gaps(meta)
    fields=[]
    basis=label['year_field']
    date=label['dates'].get(basis)
    year=sections.archive.document_year(meta)
    if year and date and int(date[:4])!=year:
        raise ScopeHold('Reviewed year conflicts with the archive. Original record preserved.')
    if 'role' in gaps and label['role']:
        meta.update(document_type=label['role'],document_type_validation='source_reviewed')
        fields.append('role')
    if 'date' in gaps and date and result['date_gate_passed']:
        meta.update(catalog_date=date,date_validation='source_reviewed')
        fields.append('date')
    if 'title' in gaps and label['title']:
        meta['publisher_title']=label['title']
        fields.append('title')
    if 'topics' in gaps and label['topics']:
        meta['source_topics']=label['topics']
        fields.append('topics')
    if not text_pages and proof['passages']:
        fields.append('text')
        data['text']={str(n):t for n,t in pages_for(proof)[0] if t}
        meta.update(text_validation='source_checked_excerpts',retrieval_text_extent='Separate verified excerpts only.')
    if not fields:
        raise ScopeHold('No missing fields independently confirmed. Existing archive preserved.')
    # Keep the full signed review private. Bind the archive to it without exposing rejected readings.
    L.require('collection_field_completion' not in meta,'Archive already has a completion receipt')
    meta['collection_field_completion']=dict(fields=fields,model=data['model'],effort=data['effort'],
        sha256=item['sha'],review_sha256=C.digest(proof),packet_sha256=proof['packet_sha256'])
    data.update(changes=fields,update=dict(snapshot=snapshot,fields=fields,complete=True,encoded=L.encode(meta),
                prior_step=item['step'],total=len(proof['pages']),job_id=None),searchable=len(proof['passages']) if 'text' in fields else 0)


def _store_completion(arc,item,data,approval,*,done):
    """The existing ID and original never change, including after an interrupted commit."""
    did=item['doc']
    _original(arc,item,did)
    proof=data['field_review']
    update=queue.chosen_update(data['update'],approval.get('opinion'))
    meta=json.loads(update['encoded'])
    meta['collection_field_completion']['approval']=approval
    encoded=L.encode(meta)
    def current():
        return tuple(arc.execute("""SELECT metadata_json,pages,text_pages,retrieval_status FROM documents
                                  WHERE id=?""",(did,)).fetchone())
    before=(*update['snapshot'],proof['binding']['status'])
    target=(encoded,*before[1:])
    text='text' in update['fields']
    if text:
        pages,extra=pages_for(proof)
        target=(encoded,len(pages),sum(bool(t.strip()) for _,t in pages),'archive_verified_passages')
        expected=[(n,L.corpus.search_text(t)) for n,t in pages+extra if t.strip()]
    if current()!=target:
        L.require(not done and current()==before,'Archive changed since review. No fields overwritten.')
        if text:
            L.require(not arc.execute('SELECT 1 FROM page_search WHERE document_id=?',(did,)).fetchone(),
                      'Existing search text found. No pages overwritten.')
            sections.archive.store_text(arc,item,[dict(transcriptions=[dict(page=n,text=t) for n,t in pages])],len(pages))
            arc.executemany('INSERT INTO page_search VALUES(?,?,?)',[(did,n,L.corpus.search_text(t)) for n,t in extra])
        arc.execute('UPDATE documents SET metadata_json=?,retrieval_status=? WHERE id=?',(encoded,target[3],did))
    L.require(current()==target,'Archive update readback failed')
    if text:
        L.require(dict(arc.execute('SELECT page,raw_text FROM pages WHERE document_id=?',(did,)))==dict(pages)
                  and list(map(tuple,arc.execute('SELECT page,text FROM page_search WHERE document_id=? ORDER BY rowid',
                                                 (did,))))==expected,'Verified archive excerpts changed')
    return dict(doc=did)


def _store(arc,item,proof,approval,*,done):
    """Insert or reconcile an exact, committed receipt. Never replace a conflicting row."""
    city,url,h=item['city'],item['url'],item['sha']
    did='doc-'+h[:20]
    b=proof['resolution']['label']
    years=[b['dates'][b['year_field']][:4]] if b['year_field'] else []
    pages,extra=pages_for(proof)
    meta=dict(publisher_title=b['title'],actual_publisher=b['publisher'],actual_issuer=b['issuer'],
              source_url=url,source_urls=[url],retrieved_at=proof['capture']['observed_at'],
              acquisition_collection='expansion_2020',verified_source_dates=b['dates'],
              catalog_year_strings=years,catalogue_year_basis=b['year_field'],date_validation='source_reviewed',
              original_document_role=b['role'],document_type=b['role'],document_type_validation='source_reviewed',
              source_topics=b['topics'],issuer_relationship=b['relationship'],
              municipal_context_source=b['relationship']!='municipal',collection_review=proof,
              collection_approval=approval,retrieval_text_extent='Separate verified excerpts only. See collection_review.passages.')
    if proof['resolution'].get('observations'):
        meta['collection_observations']=proof['resolution']['observations']
    if 'topic_coverage' in proof['resolution']:
        meta.update(collection_topic_coverage=proof['resolution']['topic_coverage'],
                    collection_withheld_topics=proof['resolution']['withheld_topics'])
    r=proof['resolution']
    if r.get('investigation',{}).get('policy') in C.X.DOCUMENT_POLICIES or agent_source.active(r):
        # A compact readback for Decision Desk. Keep the raw readings, proposed
        # subjects and unverified extraction out of the downstream selection data.
        g=r['gates']
        meta['collection_evidence']=dict(
            original_sha256=h,original=g['original']['state'],extraction=g['extracted_text'],
            classification=g['classification_evidence']['state'],date_basis=b['year_field'],
            governing_date=g['governing_date']['state'],
            searchable=g['searchable_text']['state'] if proof['passages'] else 'original_only',
            indexed_passages=len(proof['passages']),
            corrected_passages=sum(x['transcription']=='corrected' for x in proof['passages']),
            unverified_parts=sum(v['status']!='verified' for v in r['proof']['history'].values()),
            source_review='required',decision_extraction=False)
        if agent_source.active(r) and r['agent_policy'] != agent_source.LEGACY:
            meta['collection_evidence'].update(archive='approved_and_stored',source_review_eligible=True)
    general = r.get('archive_policy')==agent.review.ARCHIVE_POLICY
    if general:
        allowed=agent.review.source_review_allowed(r)
        meta['collection_evidence'].update(policy=r['archive_policy'],archive_class=r['classification'],
                    date_value=b['dates'].get(b['year_field']),source_review_eligible=allowed,source_review='required' if allowed else 'ineligible',
                    unresolved=r['gates']['classification_evidence']['unresolved'],
                    limitations=[v for v in r['gates']['optional_metadata']['issues']
                                 if not v.startswith('Withheld subject ')])
        if not years:
            meta['date_validation']='unresolved'
            if attachment:=proof.get('meeting_attachment'):
                years=[attachment['date'][:4]]
                meta.update(catalog_year_strings=years,catalogue_year_basis='related_meeting',
                            meeting_attachment=attachment)
                meta['collection_evidence']['context_year']=int(years[0])
            elif r.get('context_year'):
                years=[str(r['context_year'])]
                meta.update(catalog_year_strings=years,
                            catalogue_year_basis='document_dateline')
                meta['collection_evidence']['context_year']=r['context_year']
        if groups:=r.get('information_dates'):
            observed=information_dates.years(groups)
            years=list(map(str,observed))
            meta.update(information_dates=groups,catalog_year_strings=years,
                        catalogue_year_basis='information_dates')
            meta['collection_evidence']['information_years']=observed
        # Raw judgments, withheld claims, unsuccessful transcriptions and notes
        # stay in the private Desk. Bind that record without publishing its text.
        proof=dict(format=FORMAT,original_sha256=h,packet_sha256=proof['packet_sha256'],
                   review_sha256=C.digest(proof),archive_policy=r['archive_policy'],
                   archive_class=r['classification'],passages=proof['passages'],
                   ocr_pages=proof['ocr_pages'],format_extension=proof['format_extension'],
                   agent_policy=r['agent_policy'],sources={k:c['sources'] for k,c in r['claims'].items()},
                   approved_signature=approval['signature'])
        meta.update(collection_review=proof,document_subtype=b['subtype'],document_purpose=b['purpose'])
        meta.pop('collection_withheld_topics',None)
    review.apply_opinion(meta,approval.get('opinion'))
    status='image_only_needs_text' if not proof['passages'] else (
        'reviewed_ocr_excerpt_indexed' if any(t and n in proof['ocr_pages'] for n,t in pages)
        else 'partial_native_text')
    if general:
        # Direct Hebrew research loaders accept only legacy extraction statuses.
        # These records require the independently reviewed English workflow.
        status='archive_verified_passages' if proof['passages'] else 'archive_original_only'
    rows=arc.execute('select * from documents where id=? or sha256=?',(did,h)).fetchall()
    pointer=arc.execute('select document_id from source_urls where url=?',(url,)).fetchone()
    payload=L.encode(proof)
    if rows:
        L.require(len(rows)==1 and rows[0]['id']==did and rows[0]['sha256']==h and pointer and pointer[0]==did,
                  'Archive identity or edition conflict')
        saved=json.loads(rows[0]['metadata_json'])
        L.require(all(saved.get(k)==v for k,v in meta.items()),'Conflicting archive receipt')
        meta.update(collection_search_rowids=saved['collection_search_rowids'],
                    collection_additional_rowids=saved['collection_additional_rowids'],
                    page_locator_kind='pdf_page' if proof['format_extension']=='.pdf' else 'sheet_or_document_section',
                    text_validation='source_checked_excerpts' if proof['passages'] else 'no_excerpts')
    else:
        L.require(not done and not pointer,'Missing document or conflicting URL')
        ext=process.candidate(item)['extension']
        stored=L.corpus.store_file(L.original(item),city,meta,h,ext,name_hint=meta['publisher_title']+ext)
        high=lambda:arc.execute('select coalesce(max(rowid),0) from page_search').fetchone()[0]
        start=high()+1
        out=L.corpus.index_document(arc,did,stored,city,h,meta,item['media'],
                                    reviewed_extraction=(pages,{'extraction_complete':True}))
        L.require(out==(did,True),'Archive insert failed')
        last=high()
        arc.executemany('insert into page_search values(?,?,?)',[(did,n,L.corpus.search_text(t)) for n,t in extra])
        meta.update(collection_search_rowids=[start,last],collection_additional_rowids=[last+1,high()],
                    page_locator_kind='pdf_page' if ext=='.pdf' else 'sheet_or_document_section',
                    text_validation='source_checked_excerpts' if proof['passages'] else 'no_excerpts')
        arc.execute("""update documents set metadata_json=?,retrieval_status=?,
                      metadata_status=? where id=?""",(L.encode(meta),status,
                      'municipal_archive_'+r['classification'] if general else 'primary_source_role_and_date_reviewed',did))
        arc.execute('insert into source_urls values(?,?,?)',(url,did,payload))
        arc.execute('insert into provenance values(?,?,?,?)',(did,'official_reviewed_resident_document',url,payload))
        arc.execute('insert into collection_2020_sources values(?,?,?,?,?,?)',
                   (did,city,url,'information_dates' if r.get('information_dates') else
                    'related_meeting' if proof.get('meeting_attachment') else 'document_dateline_context' if r.get('context_year') else
                    'source_reviewed_year_in_range_2020' if years else 'undated_context',L.encode(years),payload))
        arc.execute('insert into expansion_scope values(?,?,?,?)',
                   (did,L.encode(years),'undated_context' if not years else 'catalog_year_in_range' if max(years)>='2023' else 'catalog_year_in_range_2020',payload))
    _original(arc,item,did)
    review.verify(arc,item,did,pages,proof)
    row=arc.execute('select metadata_json,retrieval_status from documents where id=?',(did,)).fetchone()
    if general:
        L.require(arc.execute('select metadata_status from documents where id=?',(did,)).fetchone()[0]
                  =='municipal_archive_'+r['classification'],'Archive eligibility changed')
    L.require(tuple(row)==(L.encode(meta),status),'Archive metadata changed')
    actual=[(n,t) for n,t in arc.execute(
        'select page,text from page_search where document_id=? order by rowid',(did,))]
    L.require(actual==[(n,L.corpus.search_text(t)) for n,t in pages+extra if t],'Search rows changed')
    for table,col in [('source_urls','metadata_json'),('provenance','payload_json'),
                      ('collection_2020_sources','evidence_json'),('expansion_scope','evidence_json')]:
        L.require([v for v, in arc.execute(f'select {col} from {table} where document_id=?',(did,))]==[payload],
                  'Archive provenance changed')
    return dict(doc=did,receipt=L.encode(dict(document_id=did,verification=FORMAT,approval=approval)),
                title=meta['publisher_title'],years=L.encode(years))


def _original(arc,item,did):
    row=arc.execute("""select source_path from documents where id=? and sha256=? and municipality=?
                       and retrieval_status!='sealed_not_opened'""",(did,item['sha'],item['city'])).fetchone()
    L.require(row and arc.execute("""select 1 from municipal_collection_scope
              where municipality=? and collection_decision='collect'""",(item['city'],)).fetchone(),
              'Archive scope or identity changed')
    path=Path(row[0])
    L.require(path.resolve().is_relative_to(L.corpus.ROOT) and path.is_file() and L.digest(path)==item['sha'],
              'Stored original missing or damaged')


def _update_ready(db,item,row,data,*,approved):
    """The legacy signed metadata is itself the postcondition for a topics-only update."""
    u=data['update']
    L.require(u['fields']==['topics'] and not u.get('reclassify'),
              'Expected a topics-only update')
    L.require(all(item[k]==v for k,v in data['item'].items() if k not in ('revision','updated','step','detail')),
              'Document changed since review')
    L.original(item)
    prior=queue.version(db,row)
    if prior:
        L.require(json.loads(prior[1])==attribution.publisher(db,item),'Publisher evidence changed')
    if u.get('publication'):
        L.require(u['publication']==attribution.publisher(db,item,resolve_base=True),'Publisher evidence changed')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        _original(arc,item,item['doc'])
        L.require(reader.visible(arc,item),'Document on hold')
        snapshot=arc.execute('select metadata_json,pages,text_pages from documents where id=?',(item['doc'],)).fetchone()
        if approved and list(snapshot)==[u['encoded'],*u['snapshot'][1:]]:
            return True
        old=sections.missing(arc,dict(item,step=u['prior_step']),u['complete'])
        L.require(old and list(old)==u['snapshot'],'Archive changed. No topics overwritten.')
        return False


STORING='approved_storage'


def _validate(db,item,row,data,worker,*,approved):
    if 'field_review' in data:
        if data['field_review']['resolution'].get('resolution_issues') is not None:
            history=[action for action,info in db.execute("""SELECT action,info FROM events
                WHERE entity='item' AND ref=? AND action IN ('operator_reject','operator_reopen') ORDER BY id""",
                (item['id'],)) if json.loads(info).get('signature')==row['signature']]
            delta=1+len(history)+int(approved)+int(item['step']=='done')
            L.require(history==['operator_reject','operator_reopen']*(len(history)//2)
                      and item['revision']==data['item']['revision']+delta,'Unexpected approval revision')
        fresh=proposal(db,data['item'],worker,index=data['field_review']['index'],approved=approved,
                       reassess='reassessment' in data['field_review'],update=data.get('update'))
        L.require(queue.digest(dict(fresh,item=data['item']))==row['signature'],
                  'Classification or review evidence changed')
    else:
        return _update_ready(db,item,row,data,approved=approved)


def _operation(db,i):
    item=L.get(db,'items',i)
    done=item['step']=='done'
    row=db.execute('select * from merge_proposals where item=?',(i,)).fetchone()
    L.require(row and item['step'] in (STORING,'done'),'No approved storage operation')
    data=json.loads(row['payload'])
    if done and 'field_review' in data and 'update' not in data:
        receipt=json.loads(item['receipt'] or '{}')
        L.require(receipt.get('verification')==FORMAT and receipt.get('document_id')==item['doc']
                  and receipt.get('approval',{}).get('signature')==row['signature'],'Invalid storage receipt')
    history=[(action,json.loads(info)) for action,info in db.execute("""select action,info from events
        where entity='item' and ref=? and action in ('storage_approved','operator_merge') order by id""",(i,))]
    L.require(history and history[0][0]=='storage_approved','Missing explicit approval')
    approval=history[0][1]
    L.require(history==[history[0]]+([('operator_merge',approval)] if done else [])
              and approval['signature']==row['signature']==queue.digest(data)
              and approval['revision']+1+int(done)==item['revision'] and approval['run']==row['run']
              and data['item']['id']==i and approval['simulated'] is (L.STATE!=LIVE_STATE),
              'Stale or conflicting approval history')
    return item,row,data,approval,done


def _finish(db,i,worker,body=None):
    # The ledger write lock serializes retries. A crash rolls back this transaction
    # without losing the earlier approval. An archive commit survives independently.
    authorize_desk(db,worker,i)
    with L.desk_slot(),L.worker_write(db):
        db.execute('begin immediate')
        item,row,data,approval,done=_operation(db,i)
        if body is not None:
            L.require(all(body.get(k)==approval[k] for k in ('signature','revision')),'Conflicting retry')
            choice=approval.get('opinion',{})
            L.require(body.get('opinionDigest')==choice.get('digest') and
                      body.get('choice','original')==('additional' if choice else 'original'),'Conflicting opinion retry')
        if 'update' in data and 'field_review' not in data and 'opinion' in approval:
            data=dict(data,update=queue.chosen_update(data['update'],approval['opinion']))
        L.require(shutil.disk_usage(L.STATE).free>=intake.DOWNLOAD_DISK_RESERVE,'Archive disk reserve reached')
        updated=_validate(db,item,row,data,worker,approved=True)
        if 'field_review' in data:
            with collect_2020.task_lock(),closing(L.connect(L.ARCHIVE)) as arc,arc:
                arc.execute('begin immediate')
                if 'update' in data:
                    fields=_store_completion(arc,item,data,approval,done=done)
                else:
                    fields=_store(arc,item,data['field_review'],approval,done=done)
                L.running()
        else:
            u=data['update']
            if not updated:
                L.require(not done,'Completed update changed')
                sections.publish(db,item,**u)
                L.require(_update_ready(db,item,row,data,approved=True),'Archive update readback failed')
            elif not done:
                L.event(db,'item',i,'archive_completed' if u['complete'] else 'topics_added',
                        dict(job=u['job_id'],count=u['label_count']))
            fields=dict(doc=item['doc'])
        if done:
            L.require(all(item[k]==v for k,v in fields.items()),'Completed ledger receipt changed')
        else:
            L.change(db,i,'stored','done','Verified archive readback complete',**fields)
            L.event(db,'item',i,'operator_merge',approval)
        L.running()
        return dict(ok=True,document=fields['doc'],already_complete=done)


def decide(db,body,worker,*,opinion=None):
    i=body.get('item')
    authorize_desk(db,worker,i)
    L.require(type(i) is int,'Choose one proposal')
    if body.get('decision')!='merge':
        return queue.decide(db,body)
    L.require(body.get('allowStore') is True,'Confirm this merge')
    with L.desk_slot(),L.worker_write(db):
        db.execute('begin immediate')
        item=L.get(db,'items',i)
        if item['step'] not in (STORING,'done'):
            item,row,data=queue.load(db,i)
            L.require(item['step']=='merge' and item['revision']==body.get('revision')
                      and row['signature']==body.get('signature'),'Stale selection')
            if 'field_review' not in data and not (item['doc'] and data['update']['fields']==['topics']
                    and not data['update'].get('reclassify')):
                legacy=True
            else:
                legacy=False
                _validate(db,item,row,data,worker,approved=False)
                approval=dict(signature=row['signature'],revision=item['revision'],run=row['run'],
                              simulated=L.STATE!=LIVE_STATE,method='operator',approved_at=time.time(),
                              source_revision=data['item']['revision'])
                if opinion:
                    approval['opinion']=opinion
                record_approval(db,item,approval)
                L.change(db,i,item['stage'],STORING,'Approved, awaiting verified archive storage')
                L.running()
        else:
            legacy=False
    if legacy:
        return queue.decide(db,body,opinion=opinion)
    return _finish(db,i,worker,body)


@contextmanager
def open_desk(worker):
    """Recover durable approvals only. Never auto-approve pending or rejected work."""
    with closing(L.ledger()) as db:
        authorize_desk(db,worker)
        outcomes={}
        for i, in db.execute('select id from items where step=? order by id',(STORING,)).fetchall():
            try:
                outcomes[i]=_finish(db,i,worker)
            except (Exception,SystemExit) as exc:
                outcomes[i]=dict(ok=False,problem=str(exc)[:300])
        yield db,outcomes


def record_approval(db,item,approval):
    if item['doc']:
        stage,_=decision_stage(item)
        L.event(db,'item',item['id'],'before_enrichment',
                dict(signature=approval['signature'],stage=stage,doc=item['doc']))
    L.event(db,'item',item['id'],'storage_approved',approval)


def decision_stage(item):
    """Read the matching active original only. Never open a live queue from a fixture."""
    root=(Path(os.environ.get('DECISION_WORK',L.DATA.parent/'runs/municipal_decisions'))
          if L.STATE==LIVE_STATE else L.STATE/'decision')
    try:
        with closing(L.connect(root/'desk.sqlite3','ro')) as desk:
            desk.execute('pragma busy_timeout=200')
            # Decision Desk uses its own city IDs. Match the archive alias and full digest.
            row=desk.execute("""select d.stage,d.key from aliases a join docs d on d.key=a.key
                where a.doc=? and d.sha=? and d.active=1""",(item['doc'],item['sha'])).fetchone()
            if not row:
                return None,'No active Decision Desk record matches this archive ID and file hash.'
            if row[0]=='hold':
                reasons=desk.execute("""SELECT note FROM issues WHERE key=? AND blocking=1 AND closed IS NULL
                                        ORDER BY id DESC""",(row[1],))
                return row[0],' · '.join(dict.fromkeys(r[0] for r in reasons if r[0]))
            return row[0],''
    except (OSError,sqlite3.Error):
        return 'unavailable','Decision Desk status unavailable.'


def decision_status(item):
    if item['step']!='done':
        return 'Requires archive storage first'
    current,_=decision_stage(item)
    if current=='unavailable':
        return 'Original stored · sync status unavailable'
    if not current:
        return 'Awaiting synchronization or outside Decision Desk scope'
    stage={'inbox':'Awaiting page preparation','read':'Source review',
           'check_read':'Independent English verification','resolve_read':'Translation adjudication',
           'extract':'Ready for extraction'}.get(current,str(current).replace('_',' '))
    return 'Synced · '+stage


def status(db,i,*,outcomes=None):
    """Read-only model for the existing proposal detail and recovery views."""
    item=L.get(db,'items',i)
    row=db.execute('select * from merge_proposals where item=?',(i,)).fetchone()
    data=json.loads(row['payload'])
    L.require(row['signature']==queue.digest(data),'Changed proposal')
    proof=data['field_review']
    r=proof['resolution']
    state=item['step']
    error=(outcomes or {}).get(i,{}).get('problem')
    if state in (STORING,'done'):
        try:
            _operation(db,i)
        except ValueError as exc:
            if state!='approved_storage':
                raise
            error=str(exc)
    return evidence_view(item,data,row['signature'],error)


def inspect_original(db,item):
    """Read-only local rendering. This never grants download, search or approval rights."""
    i=item['id']
    with closing(open_managed(i)) as worker:
        authorize_desk(db,worker,i)
        p,r,_=proposal(db,item,worker,index=False,reassess=True,inspect_hold=True)
    L.require(p['agent_policy'] in agent_source.SUBJECT_CHECKS,'No authenticated original review.')
    # A blind scope check stops before classification. Its replay establishes
    # why the public capture was skipped without manufacturing a use decision.
    if r['state']=='skipped' and r['classification']=='outside':
        L.require(not r['scope'].get('unverified_year'),
                  'The year filter ended the review before use was verified. Preview stays locked.')
        return
    use=r['claims'].get('use',{}).get('value')
    readings=r['readings']
    values=[row['rows'].get('use',{}).get('value') for row in readings.values()]
    L.require('restricted' not in values and use!='restricted',
              'Use restriction flagged in the original. Preview is locked. Open the title for details.')
    L.require(use in ('clear','description_only') or
              (use is None and readings.get('independent',{}).get('stopped')=='Repeated inspection without progress'
               and readings['initial']['rows'].get('use',{}).get('value')=='clear'),
              'Use of this original is unresolved. Preview is locked.')


def held_review(db,item):
    """Read-only inspection. Authenticate original, packet, rendered requests and replies."""
    i=item['id']
    L.require(item['step']=='review_failed' and item['stage']=='held' and not item['doc'],
              'Not a completed source hold')
    with closing(open_managed(i)) as worker:
        authorize_desk(db,worker,i)
        # Fail closed before expensive image replay if no use judgment exists.
        # This shortcut can only deny a preview. Any release still requires proposal().
        if worker.execute('''SELECT 1 FROM docs WHERE id=? AND state='held'
                          AND json_extract(packet,'$.agent_policy')=?
                          AND json_extract(result,'$.claims.use.value') IS NULL''',(i,agent_source.V5)).fetchone():
            raise ValueError('The permitted use of this original is restricted or unresolved.')
        p,r,sources=proposal(db,item,worker,index=False,reassess=True,inspect_hold=True)
    L.require(p['agent_policy'] in agent_source.SUBJECT_CHECKS and r['state']!='skipped' and
              r['claims'].get('use',{}).get('value') in ('clear','description_only')
              and not any(row['rows'].get('use',{}).get('value')=='restricted' for row in r['readings'].values()),
              'The permitted use of this original is restricted or unresolved.')
    initial=next(v for k,v in sources.items() if k.endswith('/initial'))
    model=('codex:' if initial['mode']=='codex' else '')+initial['model']
    data=dict(model=model,effort=initial['effort'],topics=r['label']['topics'],
              field_review=dict(resolution=r,index=False,requests=sources,passages=[],
                                coordinates=r['proof']['coordinates']))
    view=evidence_view(item,data,None,None)
    view['hold_reason']=item['detail']
    if p['agent_policy'] in (agent_source.V3,agent_source.V4) and r['state']=='pending_approval' and (
            p['agent_policy']==agent_source.V3 or r['label']['relationship']=='hosted_only'):
        try:
            eligible(p,r)
        except ValueError as exc:
            view['issues']=[str(exc)]
        else:
            view['can_reassess']=True
    return view


def title_number_disagreement(readings):
    """Report a difference in reading order without deciding which title is correct."""
    return agent.review.swapped_title_numbers(
        [readings.get(stage,{}).get('rows',{}).get('title',{}) for stage in C.READS])


def evidence_view(item,data,signature,error):
    i,state=item['id'],item['step']
    proof=data['field_review']
    r=proof['resolution']
    history=(r['proof'] or {}).get('history',{})
    # Keep the resolver's historical wording in issues. Display current blockers
    # separately so its whole-text hold cannot contradict a completed import.
    optional=list(r['gates']['optional_metadata']['issues'])
    if (state=='merge' and r.get('catalogue_review',{}).get('text_first')
            and title_number_disagreement(r['readings'])):
        optional.append('Check the title against the original. The two readers put the same numbers in different orders.')
    remaining=dict(optional=optional,
                   text=r['gates']['searchable_text']['state'] if proof['index'] else 'original_only',
                   storage=error if state==STORING else None)
    costs=[v.get('cost') for v in proof.get('requests',{}).values()]
    return dict(item=i,model=data['model'],effort=data['effort'],classification=r['label'],claims=r['claims'],
                agent_policy=r.get('agent_policy'),archive_class=r['classification'],
                source_limits=[v['rows']['decision']['reason'] for v in r.get('readings',{}).values()
                               if v['rows'].get('decision',{}).get('context_only')] if r.get('agent_policy') else [],
                reassessment=proof.get('reassessment'),unresolved=r['gates'].get('classification_evidence',{}).get('unresolved',[]),
                checks=[dict(stage=stage,turns=sum(x['stage']==stage for x in r.get('inspections',[])),
                        corrections=sum(x['structural_correction'] for x in r.get('inspections',[]) if x['stage']==stage),
                        cautions=[dict(field=k,reason=row['reason']) for k,row in reading['rows'].items()
                                  if row['status']!='supported' and not k.startswith('topic/')])
                        for stage,reading in r.get('readings',{}).items()] if r.get('agent_policy') else [],
                blocked_decisions=bool(r.get('archive_policy') and not agent.review.source_review_allowed(r)),
                decision_status=(('Archive context only' if r['classification']=='context_only' else
                                  'Ineligible for decision processing') if r.get('archive_policy')
                                 and not agent.review.source_review_allowed(r) else decision_status(item)) if r.get('agent_policy') else None,
                approved_by=(json.loads(item.get('receipt') or '{}').get('approval') or {}).get('method'),
                cost=sum(costs) if costs and all(type(c) is int for c in costs) else None,
                withheld_reasons={k:r.get('judgments',{}).get('topic/'+k,{}).get('reason')
                                  for k in r.get('withheld_topics',[])},
                information_dates=r.get('information_dates',[]),
                coordinates=proof.get('coordinates',{}),date_notes=r['date_notes'],context_year=r.get('context_year'),
                observations=r.get('observations',[]),resolution_issues=r.get('resolution_issues',[]),
                signature=signature,revision=item['revision'],
                verified_topics=data['topics'],proposed_topics=r.get('excluded_proposals',r['proposals']),
                governing_date=r['date_context'],
                withheld_topics=r.get('withheld_topics',[]),topic_coverage=r.get('topic_coverage'),
                searchable=proof['passages'],withheld={k:v for k,v in history.items() if
                        not proof['index'] or v['status']!='verified' or v.get('search')=='withheld_context'},
                approval={'review_failed':'held','merge':'pending','rejected':'rejected',STORING:'approved','done':'approved'}[state],
                storage=state,recovery_pending=state==STORING,issues=r['issues'],remaining=remaining,document=item['doc'])
