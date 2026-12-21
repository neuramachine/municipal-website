"""Optional source-only classification comparison. Never publishes or edits proposals."""
from contextlib import closing
import json
import ledger as L
import merge_queue
import process
import reader
import review
import review_model as model
import review_source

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

def compare(source,answers):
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
    for index in range(count):
        L.running()
        pages=list(range(1+index*WIDTH,min(total,(index+1)*WIDTH)+1))
        numbers=([1]+pages if index else pages)
        doc=dict(extension=extension,sections={})
        original=review_source.prepare(item,doc,total,numbers)
        packet=dict(id=item['id'],step='independent',sha256=item['sha'])
        body=model.request_body(packet,item['city'],doc,original,job['model'],job['effort'])
        if count>1:
            body['instructions']+=f"""
This is part of a {total}-page PDF. The physical page numbers in image order are {numbers}.
Use local image numbering for page_checks, absolute numbers in evidence. Page 1 provides document
identity. Give document-level role, title, dates and publisher. Report topics specific to pages
{pages[0]} through {pages[-1]}. Abstain when the original does not support a conclusion."""
        raw,receipt=ask(f"comparison {index+1}/{count}",body)
        try:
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
    changes=compare(proposal,answers) if answers else []
    initial=initial_fields(db,control,item,proposal) if answers else {}
    initial_changes=[c for c in compare(initial,answers) if c not in changes]
    if initial.get('decision','retain')!='retain':
        initial_changes.append(dict(field='decision',original=initial['decision'],reviewer=answers[0]['decision']))
    uncertain=bool(issues) or any(a['decision']=='unable_to_judge' for a in answers)
    state='uncertain' if uncertain else 'differences' if changes or initial_changes else 'agreement'
    result=dict(changes=changes,initialChanges=initial_changes,evidence=[dict(section=a['section'],reason=a['reason'],evidence=a['evidence'],
                uncertainty=a['uncertainty'],decision=a['decision']) for a in answers])
    if issues:
        result['issues']=issues
    message=(f'Incomplete opinion. {len(answers)} of {count} sections passed validation.' if issues else
                  'Reviewer could not confirm the source.' if uncertain else
                  f'{len({c["field"] for c in changes+initial_changes})} differing field(s).' if changes or initial_changes else 'Compared fields agree.')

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
        job=control.execute("""SELECT id,status,message,model,effort,comparison_result,units,revision,
            (SELECT count(*) FROM verification_calls WHERE job=verification_jobs.id) calls FROM verification_jobs
            WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(row['item'],row['signature'])).fetchone()
        if job:
            row['comparison']={k:job[k] for k in ('id','status','message','model','effort','calls')}
            if job['comparison_result']:
                result=json.loads(job['comparison_result'])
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
    L.require(compare(proposal,answers)==c['changes'] and c['evidence']==[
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
    job=control.execute("""SELECT id,status FROM verification_jobs
        WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(body.get('item'),body.get('signature'))).fetchone()
    if job:
        L.require(job['status'] not in ('queued','working'),'Wait for the independent review to finish.')
        L.require(body.get('comparison')==job['id'],'New reviewer result available. Reopen this proposal.')
        if body.get('decision')=='merge' and job['status']!='agreement':
            L.require(body.get('acknowledge') is True,'Acknowledge the review warning before merging.')
