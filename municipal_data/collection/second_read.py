"""Optional source-only classification comparison. Never publishes or edits proposals."""
from contextlib import closing
from datetime import date
import json
import ledger as L
import merge_queue
import process
import reader
import review
import review_model as model
import large_pdf

WIDTH=12
SECTION_SCOPE="""
This independent reading covers only the images supplied in this section. Set all_pages_inspected
to true only if you actually inspected every image supplied in this request, including the cover.
Pages assigned to other sections are outside this check. Never claim to have read those pages.
Report uncertainty about the document's meaning separately in decision and uncertainty."""

def inspect(db,entry):
    item,row,data=merge_queue.load(db,entry['id'])
    L.require(item['step']=='merge' and item['revision']==entry['revision']
              and row['signature']==entry.get('signature'),'Proposal changed. Refresh the review queue.')
    with closing(L.connect(L.ARCHIVE,'ro')) as arc:
        L.require(reader.visible(arc,item),'Document on hold.')
    if item['doc']:
        total=data['update']['total']
        extension='.pdf'
        if data['update'].get('reclassify'):
            import sections
            extension=sections.archive_format(item)
            if extension!='.pdf':
                total=0
    else:
        doc=process.candidate(item)
        extension=doc['extension']
        total=len(doc['sections']) if extension=='.pdf' else 0
    return item,data,extension,total,max(1,(total+WIDTH-1)//WIDTH)

def cost(db,entries):
    return [inspect(db,e)[-1] for e in entries]

def normalized(v):
    if isinstance(v,str):
        return ' '.join(v.casefold().split())
    if isinstance(v,list):
        # Sections can disagree on structured values such as dates or coverage.
        # Compare canonical keys only. Preserve the original objects and section order for display.
        return sorted({L.encode(normalized(x)) for x in v})
    if isinstance(v,dict):
        return {k:normalized(val) for k,val in v.items()}
    return v

# These are field names in structured review replies. Do not guess a date's
# meaning from a title, the order of dates, matching years or a substring.
DATE_ROLES={
    'meeting':'meeting','meeting_date':'meeting',
    'issued':'issued','issue_date':'issued','issued_date':'issued','document_date':'issued',
    'reporting':'reporting','reporting_year':'reporting',
    'fiscal_year':'fiscal_year',
    'publication':'publication','publication_date':'publication',
}
DATE_RULES="""
Use stable date field names for this document. Use meeting for the actual sitting,
issued for the document's own issue date or printed dateline, fiscal_year for
a budget year, reporting for the year reported on, and publication for a
publication date. Use the same field name in year_field and
coverage references. A tax applicability year, deadline,
prior or scheduled meeting or expiry is not interchangeable with any of these.
Give such dates their own descriptive fields only when supported. Choose the
basis of this work, not an incidental reference. Explain uncertainty if absent.
Never use a certificate's validity or expiry to date a measurement."""


def date_role(key):
    return DATE_ROLES.get(key,key) if review.nonempty(key) else None


def date_map(fields):
    """A conflicting alias or malformed value cannot establish agreement."""
    if not isinstance(fields,dict):
        return None
    result={}
    for key,value in fields.items():
        # Older archive entries keep review notes alongside numeric year values.
        if (key=='separately_reviewed_source_dates' and isinstance(value,dict)
                and value.keys()<={'authority_relationship','date_evidence','issuer','uncertainty'}):
            continue
        if type(value) is int and 1000<=value<=2999:
            value=str(value)
        role=date_role(key)
        if (not role or not isinstance(value,str) or value[:1] not in ('1','2')
                or result.setdefault(role,value)!=value):
            return None
        try:
            if len(value)==4 and value.isascii() and value.isdigit():
                date(int(value),1,1)
            elif date.fromisoformat(value).isoformat()!=value:
                return None
        except ValueError:
            return None
    return result


def coverage_map(fields):
    return {kind:{date_role(k) for k in (v if isinstance(v,list) else [v])}
            for kind,v in fields.items()}


def date_differences(changes,bases,context):
    """Remove only proved equivalences. Keep additional dates visible separately."""
    result=[]
    for change in changes:
        field=change['field']
        before,after=change['original'],change['reviewer']
        sections=after if isinstance(after,list) else [after]
        if field=='coverage' and isinstance(before,dict) and sections and all(
                isinstance(s,dict) and coverage_map(s)==coverage_map(before) for s in sections):
            continue
        if field=='dates' and (original:=date_map(before)) and sections:
            readings=[date_map(s) for s in sections]
            if all(s==original for s in readings):
                context['matched']=original
                continue
            # Only the same single governing role, confirmed in every section,
            # can make other dates supplementary. Conflicting sections stay flagged.
            role=next(iter(original))
            if (len(original)==1 and role in DATE_ROLES and bases and all(b==role for b in bases)
                    and all(s and s.get(role)==original[role] for s in readings)):
                extra={}
                if all(extra.setdefault(k,v)==v for s in readings for k,v in s.items() if k!=role):
                    # Keep the reviewer's labels for the supporting dates.
                    labels={date_role(k):k for s in sections for k in s}
                    context.update(matched=original,additional={labels[k]:v for k,v in extra.items()})
                    continue
        result.append(change)
    return result


def compare(source,answers,context=None):
    bases=[date_role(a.get('year_field')) for a in answers]
    changes=date_differences(raw_compare(source,answers),bases,context if context is not None else {})
    # A change of governing basis matters even when both readings list identical dates.
    resolution=source.get('field_review',{}).get('resolution',{})
    basis=source.get('year_field') or (resolution.get('label') or {}).get('year_field')
    if basis and any(b and b!=date_role(basis) for b in bases):
        changes.append(dict(field='year_field',original=basis,reviewer=[a.get('year_field') for a in answers]))
    return changes


def difference_message(changes,initial):
    count=len({c['field'] for c in changes+initial})
    return f'{count} differing field(s).' if count else 'Compared fields agree.'


def displayed(control,job):
    """Project legacy differences without editing receipts, hashes or review history."""
    result=json.loads(job['comparison_result'])
    state,message=job['status'],job['message']
    if result.get('dateComparison') or state not in ('differences','uncertain'):
        return state,message,result
    changes=result.get('changes',[])
    initial=result.get('initialChanges',[])
    if not any(c.get('field') in ('dates','coverage') for c in changes+initial):
        return state,message,result
    bases=[date_role(r[0]) for r in control.execute("""SELECT json_extract(answer,'$.year_field')
        FROM section_reviews WHERE job=? AND step LIKE 'comparison %' AND json_valid(answer)""",(job['id'],))]
    if len(bases)!=job['units']:
        bases=[]
    context={}
    result['changes']=date_differences(changes,bases,context)
    result['initialChanges']=date_differences(initial,bases,{})
    if context:
        result['dateContext']=context
    if state=='differences' and (result['changes']!=changes or result['initialChanges']!=initial):
        message=difference_message(result['changes'],result['initialChanges'])
        if not result['changes'] and not result['initialChanges']:
            state='agreement'
    return state,message,result


def raw_compare(source,answers):
    # Flag differences, including alternative phrasing. Agreement is not proof.
    fields=['title','role','dates','topics','publisher','relationship','coverage']
    changes=[]
    for field in fields:
        if field not in source:
            continue
        before=source[field]
        observed=[a[field] for a in answers]
        if field=='topics':
            after=sorted({t for topics in observed for t in topics})
        elif field=='coverage':
            before=review.coverage_fields(before)
            observed=[review.coverage_fields(obj) for obj in observed]
            after=observed[0] if all(v==observed[0] for v in observed) else observed
        elif field=='dates' and isinstance(before,str):
            values=sorted({v for dates in observed for v in dates.values()})
            after=values[0] if len(values)==1 else values
        else:
            after=observed[0] if all(v==observed[0] for v in observed) else observed
        if normalized(before)!=normalized(after):
            changes.append(dict(field=field,original=before,reviewer=after))
    if any(a['decision']!='retain' for a in answers):
        changes.insert(0,dict(field='decision',original='retain',reviewer=[a['decision'] for a in answers]))
    return changes

def initial_fields(db,control,item,proposal):
    # The built-in adjudicator may have selected a different proposal. Keep
    # the first model's assertions distinct from the version awaiting merge.
    if not item['doc']:
        if 'field_review' in proposal:
            # Compare the final supported fields. There is no whole-document winner.
            return {}
        return review.record(db,item['id'])['initial']['body']
    parts=[json.loads(r[0]) for r in control.execute(
        """SELECT coalesce(a.answer,s.answer) FROM section_reviews s LEFT JOIN section_reviews a
           ON a.job=s.job AND a.step=s.step||' / reviewer'
           WHERE s.job=? AND (s.step LIKE 'topics % initial' OR s.step='document initial') ORDER BY s.rowid""",
        (proposal['update']['job_id'],))]
    fields={}
    if parts and 'topics' in proposal['changes']:
        fields['topics']=sorted({t['label'] for part in parts for t in part['topics']})
    for k in ('title','role','date'):
        if k in proposal['changes']:
            values=sorted({p[k]['value'] for p in parts if k in p and p[k]['value']})
            fields['dates' if k=='date' else k]=values[0] if len(values)==1 else values
    return fields

def run(db,control,job,ask):
    item,proposal,extension,total,count=inspect(db,dict(id=job['item'],revision=job['revision'],signature=job['comparison']))
    L.require(count==job['units'],'Page count changed.')
    process.capture(db,item)
    answers=[]
    issues=[]
    # Reproduce the exact question on local receipt replay, without granting storage.
    attest=bool(job.get('archiveConfirmed') or control.execute(
        "SELECT 1 FROM section_reviews WHERE job=? AND json_type(answer,'$.confirmation')='object'",
        (job['id'],)).fetchone()) and 'field_review' in proposal and not item['doc']
    confirmations=[]
    for index in range(count):
        L.running()
        pages=list(range(1+index*WIDTH,min(total,(index+1)*WIDTH)+1))
        numbers=([1]+pages if index else pages)
        doc=dict(extension=extension,sections={})
        original=large_pdf.prepare(item,doc,total,numbers)
        packet=dict(id=item['id'],step='independent',sha256=item['sha'])
        body=model.request_body(packet,item['city'],doc,original,job['model'],job['effort'])
        if attest:
            import pending_review
            fmt=body['text']['format']
            schema=model.obj(**fmt['schema']['properties'],confirmation=pending_review.SCHEMA)
            body=dict(body,text=dict(format=dict(fmt,schema=schema)))
            body['instructions']+='''
For confirmation, independently substantiate your reading with continuous verbatim quotes
and absolute page numbers from the supplied images. Use the printed issuer and title,
short municipality name, and the same role code as your classification. Cite at least
eight letters establishing the role. Use meeting:YYYY-MM-DD, issued:YYYY-MM-DD or
reporting:YYYY for the governing date. If absent use empty value and quote and page 0.
Return uncertain on conflicting or insufficient evidence, including unclear jurisdiction.'''
        if count>1:
            body['instructions']+=f"""
This is part of a {total}-page PDF. The physical page numbers in image order are {numbers}.
Use local image numbering for page_checks, absolute numbers in evidence. Page 1 provides document
identity. Give document-level role, title, dates and publisher. Report topics specific to pages
{pages[0]} through {pages[-1]}. Abstain when the original does not support a conclusion."""
        raw,receipt=ask(f"comparison {index+1}/{count}",body)
        try:
            if attest:
                raw=dict(raw)
                confirmation=raw.pop('confirmation')
                if (not isinstance(confirmation,dict) or any(confirmation[k]['page'] not in numbers
                        for k in ('municipality','issuer','role','title','date') if k!='date' or confirmation[k]['page'])):
                    raise ValueError('Confirmation cites a page outside this section.')
                confirmations.append(confirmation)
            answer=model.submission(packet,raw,doc,receipt)
            L.require(answer['source_only'] is True,'Reviewer did not attest to a source-only reading.')
            review.valid_label(answer,item)
        except (ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
            # A reply is already saved. Do not repeat it or lose unrelated readings.
            issues.append(dict(section=index+1,problem=str(exc)[:240]))
            continue
        answer['section']=index+1
        answers.append(answer)
    L.original(item)
    L.require(L.get(db,'items',item['id'])==item,'Proposal changed during review.')
    context={}
    changes=compare(proposal,answers,context) if answers else []
    initial=initial_fields(db,control,item,proposal) if answers else {}
    initial_changes=[c for c in compare(initial,answers) if c not in changes]
    if initial.get('decision','retain')!='retain':
        initial_changes.append(dict(field='decision',original=initial['decision'],reviewer=answers[0]['decision']))
    uncertain=bool(issues) or any(a['decision']=='unable_to_judge' for a in answers)
    state='uncertain' if uncertain else 'differences' if changes or initial_changes else 'agreement'
    result=dict(dateComparison=1,dateContext=context,changes=changes,initialChanges=initial_changes,evidence=[dict(section=a['section'],reason=a['reason'],evidence=a['evidence'],
                uncertainty=a['uncertainty'],decision=a['decision']) for a in answers])
    if attest:
        result['confirmations']=confirmations
    if issues:
        result['issues']=issues
    message=(f'Incomplete opinion. {len(answers)} of {count} sections passed validation.' if issues else
                  'Reviewer could not confirm the source.' if uncertain else
                  difference_message(changes,initial_changes))

    with control:
        if job.get('repairComparison'):
            L.require(not issues,'Saved response still incomplete')
            result['priorIssues']=json.loads(job['comparison_result'])['issues']
            changed=control.execute("""UPDATE verification_jobs SET status=?,message=?,comparison_result=?
                WHERE id=? AND status='uncertain' AND comparison_result=?""",
                (state,message,L.encode(result),job['id'],job['comparison_result']))
            L.require(changed.rowcount==1,'Opinion changed during recovery')
        else:
            control.execute('UPDATE verification_jobs SET comparison_result=? WHERE id=?',(L.encode(result),job['id']))
    return state,message

def attach(control,rows,detail=False):
    for row in rows:
        job=control.execute("""SELECT id,status,message,model,effort,comparison_result,units,revision,updated,
            (SELECT count(*) FROM verification_calls WHERE job=verification_jobs.id) calls FROM verification_jobs
            WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(row['item'],row['signature'])).fetchone()
        if job:
            row['comparison']={k:job[k] for k in ('id','status','message','model','effort','calls','updated')}
            if job['comparison_result']:
                state,message,result=displayed(control,job)
                row['comparison'].update(status=state,message=message)
                if job['revision']!=row['revision']:
                    row['comparison']['previousRevision']=True
                if any(e.get('decision')=='exclude' for e in result.get('evidence',[])):
                    row['comparison']['excludes']=True
            if detail and job['comparison_result']:
                row['comparison'].update(result)
                scope=opinion_scope(row['proposal'],row['comparison']) if row.get('step')=='merge' else None
                if scope and job['revision']==row['revision']:
                    row['comparison']['scope']=scope
                    row['comparison']['digest']=L.sha(job['comparison_result'].encode())
                # Show the original agent's explanation without accepting unverified fields.
                for issue in row['comparison'].get('issues',[]):
                    saved=control.execute("""SELECT json_extract(answer,'$.reason') FROM section_reviews
                        WHERE job=? AND step=? AND json_valid(answer)""",
                        (job['id'],f"comparison {issue['section']}/{job['units']}")).fetchone()
                    if saved and isinstance(saved[0],str):
                        issue['reason']=saved[0]

def opinion_scope(proposal,c):
    if (c['status'] not in ('agreement','differences') or c.get('issues') or not c.get('evidence')
            or any(e['decision']!='retain' for e in c['evidence'])):
        return None
    if proposal.get('changes'):
        return 'topics' if 'topics' in proposal['changes'] else None
    if any(d['field'] in ('role','title') and not isinstance(d['reviewer'],str) for d in c['changes']):
        return None
    return 'classification'

def selection(db,control,body):
    choice=body.get('choice','original')
    L.require(choice in ('original','additional') and 'opinionFields' not in body,'Choose one reading.')
    if choice=='original':
        L.require('opinionDigest' not in body,'Conflicting opinion choice.')
        return None
    L.require(body.get('decision')=='merge' and body.get('checkedOriginal') is True,
              'Confirm the additional opinion against the original.')
    item,row,proposal=merge_queue.load(db,body['item'])
    job=control.execute('SELECT * FROM verification_jobs WHERE id=?',(body.get('comparison'),)).fetchone()
    L.require(job and job['item']==item['id'] and job['comparison']==row['signature']
              and job['revision']==item['revision'] and job['status'] in ('agreement','differences')
              and job['comparison_result'] and L.sha(job['comparison_result'].encode())==body.get('opinionDigest'),
              'Opinion or proposal changed. Reopen the comparison.')
    c=json.loads(job['comparison_result'])
    scope=opinion_scope(proposal,dict(c,status=job['status']))
    L.require(scope,'This opinion cannot replace the proposal.')
    # Rebuild the comparison from the saved source readings, never from browser values.
    answers=[]
    for n in range(1,job['units']+1):
        saved=control.execute('SELECT * FROM section_reviews WHERE job=? AND step=?',
                              (job['id'],f"comparison {n}/{job['units']}")).fetchone()
        L.require(saved and saved['digest']==item['sha'],'Missing or changed source reading.')
        receipt=json.loads(saved['receipt'])
        a=model.submission(dict(id=item['id'],step='independent',sha256=item['sha']),
                           json.loads(saved['answer']),{},receipt)
        review.valid_label(a,item)
        name=job['model']
        L.require(a['decision']=='retain' and a['source_only'] is True and
                  (receipt['model']==name or name in model.SNAPSHOTS and receipt['model']==name+'-'+model.SNAPSHOTS[name]),
                  'Opinion did not confirm the source.')
        answers.append(a)
    replay=compare if c.get('dateComparison') else raw_compare
    L.require(replay(proposal,answers)==c['changes'] and c['evidence']==[
        dict(section=i,reason=a['reason'],evidence=a['evidence'],uncertainty=a['uncertainty'],decision=a['decision'])
        for i,a in enumerate(answers,1)],'Opinion evidence changed.')
    topics=sorted({t for a in answers for t in a['topics']})
    selected=dict(topics=topics)
    if scope=='classification':
        L.require(all((a['title'],a['role'])==(answers[0]['title'],answers[0]['role']) for a in answers),
                  'No single reviewer classification.')
        selected.update(title=answers[0]['title'],role=answers[0]['role'])
    else:
        L.require(topics,'No reviewer topics to store.')
    # Preserve the complete alternative reading separately from verified dates and provenance.
    readings=[{k:a[k] for k in ('title','role','topics','dates','year_field','publisher','relationship','decision')}
              for a in answers]
    return dict(job=job['id'],model=job['model'],digest=body['opinionDigest'],proposal=row['signature'],
                sha256=item['sha'],scope=scope,readings=readings,
                original={f:proposal[f] for f in selected},selected=selected)

def guard(control,body):
    job=control.execute("""SELECT id,status,message,units,comparison_result FROM verification_jobs
        WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(body.get('item'),body.get('signature'))).fetchone()
    if job:
        L.require(job['status'] not in ('queued','working'),'Wait for the independent review to finish.')
        L.require(body.get('comparison')==job['id'],'New reviewer result available. Reopen this proposal.')
        state=displayed(control,job)[0] if job['comparison_result'] else job['status']
        if body.get('decision')=='merge' and state!='agreement':
            L.require(body.get('acknowledge') is True,'Acknowledge the review warning before merging.')
