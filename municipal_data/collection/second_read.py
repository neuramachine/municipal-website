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
        return sorted(set(normalized(x) for x in v))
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
            before={k:v['date_field'] for k,v in before.items()}
            observed=[{k:v['date_field'] for k,v in obj.items()} for obj in observed]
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
        answer=model.submission(packet,raw,doc,receipt)
        L.require(answer['source_only'] is True,'Reviewer did not attest to a source-only reading.')
        review.valid_label(answer,item)
        answers.append(answer)
    L.original(item)
    L.require(L.get(db,'items',item['id'])==item,'Proposal changed during review.')
    changes=compare(proposal,answers)
    initial=initial_fields(db,control,item,proposal)
    initial_changes=[c for c in compare(initial,answers) if c not in changes]
    if initial.get('decision','retain')!='retain':
        initial_changes.append(dict(field='decision',original=initial['decision'],reviewer=answers[0]['decision']))
    uncertain=any(a['decision']=='unable_to_judge' for a in answers)
    state='uncertain' if uncertain else 'differences' if changes or initial_changes else 'agreement'
    result=dict(changes=changes,initialChanges=initial_changes,evidence=[dict(section=i+1,reason=a['reason'],evidence=a['evidence'],
                uncertainty=a['uncertainty'],decision=a['decision']) for i,a in enumerate(answers)])
    with control:
        control.execute('UPDATE verification_jobs SET comparison_result=? WHERE id=?',(L.encode(result),job['id']))
    return state,('Reviewer could not confirm the source.' if uncertain else
                  f'{len({c["field"] for c in changes+initial_changes})} differing field(s).' if changes or initial_changes else 'Compared fields agree.')

def attach(control,rows,detail=False):
    for row in rows:
        job=control.execute("""SELECT id,status,message,model,effort,comparison_result FROM verification_jobs
            WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(row['item'],row['signature'])).fetchone()
        if job:
            row['comparison']={k:job[k] for k in ('id','status','message','model','effort')}
            if detail and job['comparison_result']:
                row['comparison'].update(json.loads(job['comparison_result']))

def guard(control,body):
    job=control.execute("""SELECT id,status FROM verification_jobs
        WHERE item=? AND comparison=? ORDER BY id DESC LIMIT 1""",(body.get('item'),body.get('signature'))).fetchone()
    if job:
        L.require(job['status'] not in ('queued','working'),'Wait for the independent review to finish.')
        L.require(body.get('comparison')==job['id'],'New reviewer result available. Reopen this proposal.')
        if body.get('decision')=='merge' and job['status']!='agreement':
            L.require(body.get('acknowledge') is True,'Acknowledge the review warning before merging the original.')
