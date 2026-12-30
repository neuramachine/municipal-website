"""Offline by default. The comparison owns a private, single-use SQLite ledger."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import secrets
import sqlite3
import time

import ledger as L
from . import contract as C, document as D, direct_agent as A, pricing, recovery, store as S, workflow as W

IDS=(32453,31850,12602,30445,32334,32335,32775)
ROOT=S.ROOT/'comparison'
CAP=3_500_000_000
REMAINING=IDS[2:]
REMAINING_CAP=2_000_000_000
REMAINING_ROOT=S.ROOT/'remaining'
OPENING_RESULTS='f6c7b36e0bd0a03a88ba23c147a886da04d2dea9594ee28f7d9a539be5311c5e'
RULES=Path(__file__).with_name('COMPARISON.md')


def packets(*,profile=D.PROFILE):
    path=S.ROOT/'holdout.sqlite3'
    L.require(L.digest(path)==recovery.FROZEN,'Historical evidence changed')
    with closing(L.connect(path,'ro')) as db:
        states=dict(db.execute('SELECT id,state FROM docs'))
        L.require(states=={**dict.fromkeys(IDS,'held'),27125:'deferred'},'Unexpected sample')
        for i in IDS:
            p=D.organize(S.packet(db,i),profile=profile)
            W.recheck(p)
            if profile==D.PROFILE:
                p=S.fidelity.enrich(p,L.original(W.E.origin(i)[0]))
            yield p


def estimate():
    plans={}
    for p in packets():
        pf=W.preflight(p,W.models(),transport='standard')
        i=p['bound']['id']
        plans[i]=dict(sha=p['bound']['sha'],seal=C.digest(p),city=p['bound']['city'],
            pages=p['coverage']['print_pages'] or p['coverage']['units'],
            reads=2*len(p['sections']),max_calls=len(pf['limits']),inputs=pf['inputs'],
            reservation=pf['ceiling'],illustrative=pf['illustrative_without_disputes'])
    return dict(documents=plans,totals=dict(sum((Counter({k:v for k,v in d.items() if type(v) is int})
                for d in plans.values()),Counter())),protocol=L.digest(RULES),model=A.MODEL,
                effort=A.EFFORT,cap=CAP,mode='standard',approved=False)


def initialize(db,items,api,*,verify=W.recheck,remaining=False):
    """One fresh count of each fixed input. No inference until the entire set fits."""
    S.init(db)
    L.require(not db.execute('SELECT 1 FROM docs').fetchone() and not S.setting(db,'config'),'Already counted')
    ids,cap=(REMAINING,REMAINING_CAP) if remaining else (IDS,CAP)
    L.require([p['bound']['id'] for p in items]==list(ids),'Wrong sample or order')
    if remaining:
        L.require(all(p.get('profile') in D.ROUTING for p in items)
                  and L.digest(S.ROOT/'sol-trial/results.json')==OPENING_RESULTS,'Opening evidence changed')
    L.require(pricing.INDIVIDUAL['standard']==(2000,10000,100),'Recheck tariff')
    total=0
    with db:
        S.setting(db,'protocol',L.digest(RULES))
        if remaining:
            S.setting(db,'opening',OPENING_RESULTS)
            S.setting(db,'profile',D.PROFILE)
        for p in items:
            verify(p)
            i=p['bound']['id']
            plan=W.preflight(p,W.models(),api,'standard')
            total+=plan['ceiling']
            L.require(total<=cap,'Fresh counts exceed comparison ceiling')
            db.execute("INSERT INTO docs VALUES(?,?,?,'locked',NULL,NULL)",(i,C.digest(p),L.encode(p)))
            db.execute('INSERT INTO allocations VALUES(?,?,?)',(i,plan['ceiling'],L.encode(plan['limits'])))
    W.plan(db,W.models(),'standard')
    W.authorize(db,cap,272000)
    return total


def check_scope(db,i):
    remaining=S.setting(db,'opening') is not None
    ids,cap=(REMAINING,REMAINING_CAP) if remaining else (IDS,CAP)
    L.require(i in ids and S.setting(db,'protocol')==L.digest(RULES) and W.mode(db)=='standard'
              and S.setting(db,'limit')==cap and S.setting(db,'config')==W.models()
              and set(r[0] for r in db.execute('SELECT id FROM docs'))==set(ids),'Comparison changed')
    if remaining:
        L.require(S.setting(db,'opening')==OPENING_RESULTS==L.digest(S.ROOT/'sol-trial/results.json')
                  and S.packet(db,i)['profile']==(S.setting(db,'profile') or D.VERIFIED),'Opening evidence or profile changed')
        for j in ids[:ids.index(i)]:
            L.require(S.setting(db,'checked/'+str(j))==C.digest(L.read(REMAINING_ROOT/str(j)/'assessment.json')),
                      'Previous blind assessment missing or changed')
    return ids


def activate(db,i):
    ids=check_scope(db,i)
    pos=ids.index(i)
    for j in ids[:pos]:
        prev=db.execute("SELECT state,result,detail FROM docs WHERE id=?",(j,)).fetchone()
        # Both diagnostic cases are assigned. A terminal local rejection after two
        # fully receipted readings stops that case. It can never open the extension.
        if ids==IDS and pos==1 and prev['state']=='held' and prev['detail'] and prev['result'] is None:
            reads={(s,t) for s,t in db.execute("SELECT section,stage FROM requests WHERE doc=? "
                       "AND state='done' AND answer IS NOT NULL AND response IS NOT NULL AND cost IS NOT NULL",(j,))}
            L.require(all((s,t) in reads for s in S.packet(db,j)['sections'] for t in C.READS),
                      'Previous readings incomplete')
            continue
        L.require(prev['result'] and prev['state'] in ('held','pending_approval','excluded'),'Previous case incomplete')
    if ids==IDS and pos>=2:
        L.require(all(S.setting(db,'checked/'+str(k)) for k in IDS[:2]),'First two evaluations pending')
    L.require(not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone()
              and not db.execute("SELECT 1 FROM requests WHERE state!='done' OR cost IS NULL").fetchone(),
              'Prior receipt missing or failed')
    with db:
        L.require(db.execute("UPDATE docs SET state='ready' WHERE id=? AND state='locked'",(i,)).rowcount==1,
                  'Already started')
    W.advance(db)


def pipeline(db,i,api,*,verify=W.recheck):
    activate(db,i)
    return execute(db,i,api,verify=verify)


def execute(db,i,api,*,verify=W.recheck):
    for _ in range(4): # two reads, one possible dispute and one possible proof
        start=time.monotonic()
        errors=W.tick(db,api,run=True,verify=verify,retry=False)
        if S.setting(db,'opening'):
            L.require(not db.execute("SELECT 1 FROM events WHERE kind='preflight interrupted'").fetchone(),
                      'Interrupted count. Stop without retry.')
        with db:
            S.event(db,'comparison wave',dict(doc=i,seconds=time.monotonic()-start))
        L.require(not errors and not S.setting(db,'paused') and W.spent(db)<=S.setting(db,'limit')<=CAP and
                  not db.execute("SELECT 1 FROM jobs WHERE state!='received'").fetchone() and
                  not db.execute("SELECT 1 FROM requests WHERE state='error' OR (job IS NOT NULL AND cost IS NULL)").fetchone(),
                  'Stop for failure, budget or missing usage. No resubmission.')
        row=db.execute('SELECT state,result,detail FROM docs WHERE id=?',(i,)).fetchone()
        if row['result']:
            result=json.loads(row['result'])
            L.require(not result['merge_authorized'] and not result['decision_extraction_authorized'],'Unexpected release')
            return result
        L.require(row['state']=='waiting','Missing pipeline output: '+str(row['detail'])[:200])
    raise ValueError('Incomplete workflow. No extra rounds.')


def create_ledger(approval,api):
    L.require(approval=='standard-350-and-signed-in' and not ROOT.is_symlink(),'Explicit approval required')
    ROOT.mkdir(mode=0o700,exist_ok=True)
    path=ROOT/'standard.sqlite3'
    path.touch(mode=0o600,exist_ok=False)
    with closing(sqlite3.connect(path)) as db:
        return initialize(db,list(packets()),api)


def save(path,data):
    with path.open('x',encoding='utf8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)


def blind(folder,name,records):
    """Only the public half goes to the evaluator. Keep the mapping outside its tools."""
    L.require(len(records)==2 or set(records)=={'direct','low','medium'},'Unexpected comparison')
    order=list(records)
    secrets.SystemRandom().shuffle(order)
    keys=dict(zip(('X','Y','Z'),order))
    public={k:neutral(records[v]) for k,v in keys.items()}
    # Do not reveal which initial answer omitted the unrequested downstream gate.
    for field in ('disposition','decision_eligibility'):
        if any(v[field] is None for v in public.values()):
            for v in public.values():
                v[field]=None
    save(folder/(name+'-key.json'),dict(order=keys,digest=C.digest(public)))
    save(folder/(name+'-pair.json'),public)
    return public


def pipeline_claim(p,c):
    ref=c['source']
    if ref=='publisher':
        page=0
        quote=C.sources(p).get(ref,'')
    elif ref in p['images']:
        page=int(ref[1:-6])
        quote=c['quote']
    else:
        page=next((a['unit'] for a in p['atoms'].values() if ref in a['refs']),None)
        quote=c.get('quote') or p['spans'].get(ref,'')
        if p['format']!='.pdf' and page is not None:
            page=p.get('print_locators',{}).get(ref,'paragraph '+str(page))
    reason=(c['detail']+'. ' if c.get('detail') else '')+c['reason']
    return dict(field=c['field'],value=c['value'],page=page,quote=quote,reason=reason)


def print_locators(spans,pages):
    """Match a complete passage to exactly one print location. Never rewrite its quote."""
    import re
    def compact(text):
        # Print conversion can join letters to an adjacent number. Keep number boundaries.
        return re.sub(r'(?<=[^\W\d_]) (?=\d)','',C.norm(text))
    text=[compact(value) for value in pages]
    found={}
    for ref,value in spans.items():
        needle=compact(value)
        if sum(c.isalnum() for c in needle)<4:
            continue
        pattern=r'(?<!\w)'+re.escape(needle)+r'(?!\w)'
        hits=[i for i,page in enumerate(text,1) for _ in re.finditer(pattern,page)]
        if len(hits)==1:
            found[ref]=hits[0]
    return found


def pipeline_views(db,i,*,locate=False):
    p=S.packet(db,i)
    if locate and p['format']=='.docx' and 'print_locators' not in p:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            source=A.Original(p,tmp)
            try:
                images=source.read(dict(mode='image',pages=[],query='',box=[]))[1::2]
                if len(images)==len(p['images']) and all(
                        p['images'].get(f'p{n}.image')==v['imageUrl'].partition(',')[2]
                        for n,v in enumerate(images,1)):
                    p['print_locators']=print_locators(p['spans'],[page.get_text() for page in source.doc])
            finally:
                source.doc.close()
    r=json.loads(db.execute('SELECT result FROM docs WHERE id=?',(i,)).fetchone()[0])
    a=[json.loads(row[0]) for row in db.execute("SELECT answer FROM requests WHERE doc=? "
       "AND stage='initial' AND state='done' ORDER BY section",(i,))]
    L.require(len(a)==len(p['sections']),'Missing first reading')
    initial=[c for v in a for c in v['claims']]
    final=[]
    for c in r['claims'].values():
        for v in [c,*c.get('other_sections',[])]:
            final.append(v)
            if 'corroboration' in v:
                final.append(v['corroboration'])
            for row in v.get('supporting_rows',[]):
                final.extend([row,row['corroboration']])
    def notes(rows):
        return [dict(role=n['role'],value=n['value'],quote=n['quote'],
                     page=pipeline_claim(p,dict(n,field='date',reason=''))['page']) for n in rows]
    uncertainty=list(r['issues'])
    eligible=r['date_gate_passed']
    proof=(r.get('proof') or {}).get('observations',{})
    changes=(r.get('proof') or {}).get('corrections',{})
    if 'passage_plan' in p:
        defects=[k+' '+row['observation'] for k,part in (r.get('proof') or {}).get('history',{}).items()
                 if part['status']!='verified' for row in part['readings'].values()]
    else:
        defects=[v['observation'] for k,row in proof.items() if changes.get(k,{}).get('status')!='verified'
                 for v in (row,*row.get('checks',{}).values())
                 if v['finding'] not in ('faithful','format_only')]
    if p.get('profile') in D.ROUTING:
        gates=r['gates']
        if (r.get('proof') or {}).get('original_mismatches'):
            defects.extend(gates['searchable_text']['issues'])
        eligible=eligible and gates['decision_extraction']['state']=='needs_source_review'
        uncertainty.extend(w['reason'] for notes_for_section in r['audit'].values()
                           for w in notes_for_section if w.get('impact') in ('decision_only','informational'))
    return [dict(claims=[pipeline_claim(p,c) for c in initial],
                 date_notes=notes([n for v in a for n in v.get('date_notes',[])]),
                 uncertainty=[u['reason'] for v in a for u in v['uncertain']+v.get('signals',[])],
                 defects=[u['reason'] for v in a for u in v['uncertain'] if u['kind'].endswith('_defect')],
                 disposition=None,decision_eligibility=None),
            dict(claims=[pipeline_claim(p,c) for c in final],date_notes=notes(r['date_notes']),
                 uncertainty=uncertainty,defects=defects,
                 disposition='hold' if r['state']=='held' else 'exclude' if r['state']=='excluded' else 'pending_approval',
                 decision_eligibility=eligible)]


def usage(db,i):
    rows=db.execute('SELECT * FROM requests WHERE doc=? AND job IS NOT NULL',(i,)).fetchall()
    totals=pricing.totals(rows,'standard')
    sections=Counter()
    for row in rows:
        body=W.message(db,i,row['stage'],row['section'])
        for part in body['input'][0]['content']:
            if part['type']=='input_image':
                sections[C.digest(part['image_url'])]+=1
    reasoning=[json.loads(r['response'])['response']['body'].get('usage',{}).get(
               'output_tokens_details',{}).get('reasoning_tokens') for r in rows if r['response']]
    return dict(standard=totals,stages={s:pricing.totals([r for r in rows if r['stage']==s],'standard')
                for s in C.LIMIT},reasoning=sum(reasoning) if len(reasoning)==len(rows) and None not in reasoning else None,
                image_occurrences=sum(sections.values()),repeated_images=sum(sections.values())-len(sections),
                discounted_estimate=pricing.totals(rows,'8h')['cost'])


def neutral(view):
    """Whitelist the common fields. Keep duplicate claims and evidence for audit."""
    import re
    def clean(value):
        return re.sub(r'^s\d{4}\s+(?:(?:initial|independent|adjudicate)\s+)?','',str(value)).strip()
    def select(rows,fields):
        return sorted([{k:v[k] for k in fields} for v in rows],key=L.encode)
    return dict(claims=select(view['claims'],('field','value','page','quote','reason')),
                date_notes=select(view['date_notes'],('role','value','page','quote')),
                defects=[clean(d['evidence'] if isinstance(d,dict) else d) for d in view['defects']],
                uncertainty=[clean(v) for v in view['uncertainty']],disposition=view['disposition'],
                decision_eligibility=None if view['decision_eligibility'] is None else str(view['decision_eligibility']))


def rates(counts):
    """Pool validated opportunities only. No credit or penalty for unresolved references."""
    def ratio(a,b):
        return a/b if b else None
    tp=counts['covered']
    supported=tp+counts['supported_extra']
    prec=ratio(supported,supported+counts['unsupported'])
    rec=ratio(tp,tp+counts['missed'])
    f1=None if prec is None or rec is None else (2*prec*rec/(prec+rec) if prec+rec else 0)
    return dict(precision=prec,recall=rec,f1=f1,
                metadata=ratio(counts['metadata_correct'],counts['metadata_total']),
                citation_validity=ratio(counts['valid'],counts['citations']),
                citation_completeness=ratio(counts['cited'],counts['assertions']),
                defect_recall=ratio(counts['detected'],counts['defects']))


def record_evaluation(db,i,folder,assessment):
    """Bind the two stage comparisons to their saved source, pair and private order."""
    p=S.packet(db,i)
    L.require(assessment['sha']==p['bound']['sha'] and assessment['visual_pages']
              and assessment['reviewer_method'] and assessment['reference_ids'],'Incomplete source evaluation')
    for stage in ('initial','final'):
        public=L.read(folder/(stage+'-pair.json'))
        key=L.read(folder/(stage+'-key.json'))
        result=assessment[stage]
        L.require(C.digest(public)==key['digest']==result['digest'] and
                  set(key['order'].values())=={'direct','pipeline'},'Changed pair')
        for letter in ('X','Y'):
            rows=result[letter]['claims']
            L.require(sorted(row['index'] for row in rows)==list(range(len(public[letter]['claims'])))
                      and all(row['verdict'] in ('supported','unsupported','unresolved') and row['reason']
                              for row in rows),'Incomplete claim accounting')
    save(folder/'assessment.json',assessment)
    with db:
        S.setting(db,'checked/'+str(i),C.digest(assessment))


if __name__=='__main__':
    print(json.dumps(estimate(),indent=2))
