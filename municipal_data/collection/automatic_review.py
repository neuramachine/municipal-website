"""One source-bound replacement for an unusable classification response."""
import json
import re
import time

import ledger as L
import review_model as model
import section_diagnosis as diagnosis

SUFFIX=' / reviewer'
SCHEMA="""
CREATE TABLE IF NOT EXISTS review_interventions(
 job INTEGER,step TEXT,cause TEXT,request TEXT,lost INTEGER,status TEXT,detail TEXT,
 PRIMARY KEY(job,step));
"""

class Failed(ValueError):
    """A replacement failed its checks. Never send it to another reviewer."""

class UnusableEvidence(Failed):
    """The reviewer returned a saved answer but its document evidence failed validation."""

class Ineligible(Exception):
    """Page coverage passed but a proposed topic set cannot be used."""

def report(db,job,event,step,detail=''):
    if job['run']:
        message=f"#{job['item']} · {step}"+(' · '+detail if detail else '')
        db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                   (job['run'],time.time(),event,message[:600]))

def legacy_issue(db,job):
    """Recover a paid archive request stranded before page-specific checks existed."""
    if job['status']!='needs review' or not job['message'].startswith('Missing page evidence for '):
        return ''
    row=db.execute('SELECT step,answer FROM section_reviews WHERE job=? ORDER BY rowid DESC LIMIT 1',
                   (job['id'],)).fetchone()
    match=row and re.fullmatch(r'topics (\d+)-(\d+) (initial|independent|adjudicate)',row['step'])
    if not match:
        return ''
    start,end=map(int,match.groups()[:2])
    if not 1<=start<=end<=1500 or end-start>=24:
        return ''
    issue=model.page_issue(json.loads(row['answer']),list(range(start,end+1)))
    return f'{row["step"]} · {issue}' if issue else ''

def page_notes(step,answer):
    """Only show observations for a complete, numbered section of an original."""
    match=re.fullmatch(r'topics (\d+)-(\d+) (?:(?:visual|cited|recovery) )?(?:adjudicate|diagnosis)',step)
    if not match:
        return []
    first,last=map(int,match.groups())
    if not 1<=first<=last or last-first>=24:
        return []
    pages=list(range(first,last+1))
    if model.page_issue(answer,pages):
        return []
    checks=answer['page_checks']
    return [dict(page=n,observation=checks[f'page_{n}'] if isinstance(checks,dict)
                 else checks[i]['observation']) for i,n in enumerate(pages)]

def history(db,item):
    """Read each call in order, including past jobs. Do not expose source payloads."""
    rows=db.execute("""SELECT j.id,j.run,j.status,j.message,
        coalesce(json_extract(s.receipt,'$.effort'),j.effort) effort,c.step,c.at,c.rowid call_id,
        coalesce(m.model,j.model) model,c.inputs,c.outputs,s.step saved,e.span extended,
        json_extract(s.answer,'$.choose') choice,json_extract(s.answer,'$.certain') certain,
        json_extract(s.answer,'$.accept') accepted,json_extract(s.answer,'$.decision') decision,
        json_type(s.answer,'$.transcriptions')='array' AND
            json_array_length(s.answer,'$.transcriptions')=0 empty_transcript,
        CASE WHEN json_extract(s.answer,'$.choose')='unable_to_judge'
            OR (j.status='held' AND json_extract(s.answer,'$.certain')=0)
            THEN s.answer END abstention,
        CASE WHEN s.step LIKE 'topics % diagnosis' THEN s.answer END diagnosis,
        substr(json_extract(s.answer,'$.reason'),1,500) reason,
        a.cause,a.status outcome,a.detail
        FROM verification_jobs j JOIN verification_calls c ON c.job=j.id
        LEFT JOIN review_rates m ON m.job=j.id AND m.step=c.step
        LEFT JOIN extended_review_calls e ON e.job=j.id AND e.step=c.step
        LEFT JOIN section_reviews s ON s.job=j.id AND
            s.step=CASE WHEN instr(c.step,' / retry ') THEN substr(c.step,1,instr(c.step,' / retry ')-1) ELSE c.step END
            AND c.rowid=(SELECT max(d.rowid) FROM verification_calls d WHERE d.job=j.id
                   AND (d.step=s.step OR instr(d.step,s.step||' / retry ')=1))
        LEFT JOIN review_interventions a ON a.job=j.id AND (a.step=c.step OR instr(c.step,a.step||' / reviewer')=1)
        WHERE j.item=? ORDER BY j.id DESC,c.rowid""",(item,))
    result=[]
    for row in rows:
        step=row['step'].split(' / retry ')[0]
        replacement=step.endswith(SUFFIX)
        base=step.removesuffix(SUFFIX)
        phase=base.split()[-1] if base.startswith(('topics ','document ')) else base.split()[0]
        if phase=='scan':
            phase='proof'
        outcome='Returned' if row['saved'] else 'In progress' if row['status']=='working' else 'No reply saved'
        reason=row['reason'] or ''
        if not row['saved'] and diagnosis.STEPS.fullmatch(base) and row['outputs'] in (
                diagnosis.OUTPUT_LIMIT,diagnosis.EXTENDED_LIMIT,6000 if phase=='diagnosis' else 8000):
            outcome='Response limit reached'
            reason=f"No usable reply after {row['outputs']:,} output tokens. The charge is recorded."
        evidence=''
        notes=[]
        finding=None
        if row['diagnosis']:
            answer=json.loads(row['diagnosis'])
            notes=page_notes(base,answer) if isinstance(answer,dict) else []
            try:
                finding=diagnosis.decision(answer,[n['page'] for n in notes])
            except (KeyError,ValueError,TypeError,AttributeError):
                outcome='Diagnosis incomplete'
            else:
                outcome=finding['cause']
                reason,evidence=finding['reason'],finding['evidence']
        if row['abstention']:
            # The decisive reason may follow a long account of the first
            # reading. Do not cut it off halfway through the disagreement.
            answer=json.loads(row['abstention'])
            reason=answer.get('reason') or reason
            evidence=answer.get('evidence') or ''
            notes=page_notes(base,answer)
        if row['choice']:
            outcome={'unable_to_judge':'Unresolved','initial':'Selected initial','independent':'Selected independent',
                     'resolved':'Resolved by field'}.get(row['choice'],'Unknown')
            if row['choice']=='resolved' and row['status']=='held':
                outcome='Field review returned · document held'
        elif row['certain']==0 or row['decision']=='unable_to_judge' or row['accepted']==0:
            outcome='Unconfirmed'
        elif row['accepted']==1:
            outcome='Text confirmed'
        elif row['decision']=='exclude':
            outcome='Excluded'
        if row['status']=='needs review' and row['message'].startswith('Missing page evidence for ') and not row['cause']:
            issue=legacy_issue(db,dict(id=row['id'],status=row['status'],message=row['message']))
            if issue.startswith(base+' · '):
                outcome,reason='Incomplete',issue.split(' · ',1)[1]
        if row['cause'] and not replacement:
            outcome,reason='Sent for review',reason if row['accepted']==0 and reason else row['cause']
        if replacement:
            if row['outcome'] in ('failed','ineligible'):
                outcome,reason=('Failed' if row['outcome']=='failed' else 'Proposal excluded'),row['detail']
            elif row['outcome']=='pending' and row['saved']:
                outcome='Reply saved · validation pending'
            elif row['outcome']=='checked' and outcome=='Returned':
                outcome='Evidence checks passed'
        # Until a receipt arrives this row would otherwise inherit the
        # original reader's effort, even for the stronger model.
        effort=diagnosis.effort(row) if not row['saved'] and diagnosis.STEPS.fullmatch(base) else row['effort']
        rate=model.OPTIONS.get(row['model'])
        cost=None
        if rate and not row['model'].startswith('codex') and None not in (row['inputs'],row['outputs']):
            cost=(row['inputs']*rate['input']+row['outputs']*rate['output'])/1e6
        result.append(dict(cost=cost,job=row['id'],callId=row['call_id'],run=row['run'],step=base,phase=phase,model=row['model'],effort=effort,
                           automatic=replacement,at=row['at'],result=outcome,reason=reason,evidence=evidence,pageNotes=notes,
                           emptyTranscript=bool(row['empty_transcript']),
                           extended=bool(row['extended']),inputs=row['inputs'],outputs=row['outputs'],
                           diagnosis=finding,cause=row['cause'] if replacement else None))
    return result

def check(db,job,send,step,body,pages,validate,visual,*,document=False,scan_fields=False):
    """Only model output errors are repairable. Source, claim, hash, grant and
    budget failures are deliberately outside the response-validation handler."""
    ident=job['id']
    entry=db.execute('SELECT * FROM review_interventions WHERE job=? AND step=?',(ident,step)).fetchone()
    digest=L.sha(L.encode(body).encode())
    if entry:
        L.require(entry['request']==digest,'Original review request changed. Check saved evidence.')
    def read(name,request):
        answer,receipt=send(name,request,pages)
        images=sum(c['type']=='input_image' for c in request['input'][0]['content'])
        try:
            if document:
                # Sampled archive metadata must cite pages opened by this agent.
                L.require(validate and receipt.get('provider')=='codex' and request['text']['format']['name']=='document_review',
                          'Missing Codex document validation.')
            else:
                answer=model.checked_pages(answer,receipt,pages,images)
            return validate(answer,receipt) if validate else (answer,receipt)
        except (ValueError,KeyError,IndexError,TypeError,AttributeError) as exc:
            # Only a returned, source-bound answer can end in a file hold.
            # Transport, billing, replay and original access errors still stop work.
            inspected=(receipt.get('provider')=='codex' and 1 in (receipt.get('opened') or [])
                       if document else receipt.get('rendered_pages')==images)
            error=UnusableEvidence if inspected and isinstance(answer,dict) else Failed
            raise error(str(exc) or 'Invalid source evidence') from exc

    # Record a real refusal separately from a malformed reply. A replacement
    # may repair a bad response but cannot overrule a substantiated rejection.
    proof=body['text']['format']['name'] in ('review_proof','archive_proof')
    refused=None
    if not entry:
        try:
            first=read(step,body)
            # A completed proof refusal cannot be reversed by another reading.
            if not proof or first['accept'] or scan_fields:
                return first
            refused=first
            raise Failed('Text evidence disputed. No import.')
        except (Failed,model.ServiceUnavailable,model.InvalidResponse) as exc:
            L.running()
            cause=str(exc)[:350]
            lost=not isinstance(exc,Failed)
            with db:
                db.execute('INSERT INTO review_interventions VALUES(?,?,?,?,?,?,?)',
                           (ident,step,cause,digest,int(lost),'pending',''))
                report(db,job,'Automatic review requested',step,'Reason for review · '+cause)
    elif not entry['lost']:
        # Rebuild the failed request too. A modified receipt or changed source
        # must reject the entire replay before any further API spending.
        if proof:
            try:
                first=read(step,body)
                if not first['accept']:
                    refused=first
            except Failed:
                pass  # The response was malformed. Its replacement still has to pass.
        else:
            send(step,body,pages)
    L.running()
    # The new reader receives no failed answer, hints about missing labels, or
    # previous model conclusions. Adjudication still sees the two frozen proposals.
    request=dict(body,model=job['model'],instructions=body['instructions']+"""
Perform a fresh source review. Account for each supplied page separately. Check
citations and table values against the original. If unsupported, abstain.""")
    if visual:
        request['input']=[dict(role='user',content=visual),*body['input'][1:]]
    def finish(status,detail,event):
        with db:
            db.execute('UPDATE review_interventions SET status=?,detail=? WHERE job=? AND step=?',
                       (status,detail[:400],ident,step))
            if not entry or entry['status']!=status:
                report(db,job,event,step,detail)
    try:
        result=read(step+SUFFIX,request)
    except Ineligible as exc:
        finish('ineligible',str(exc),'Automatic review · proposal excluded')
        raise
    except UnusableEvidence as exc:
        message=f'Incomplete evidence after automatic review at {step}. {exc}'
        finish('failed',message,'Document held after automatic review')
        raise UnusableEvidence(message) from exc
    except (Failed,model.ServiceUnavailable,model.InvalidResponse) as exc:
        message=f'Automatic reviewer failed at {step}. {exc}'
        finish('failed',message,'Automatic review failed')
        raise Failed(message) from exc
    if proof and (refused or not result['accept']):
        denial=refused if result['accept'] else result
        finish('checked',denial['reason'],'Text held after automatic review')
        return denial
    finish('checked','','Automatic review checks passed')
    return result
