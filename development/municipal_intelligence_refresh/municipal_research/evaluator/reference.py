"""Evaluator-only records. Never imported by the researcher, retrieval or website processes."""
from pathlib import Path
import json
from ..contracts import require,digest,encode

def write_once(folder,name,value):
    path=folder/(name+'.json')
    with path.open('x') as f:
        f.write(encode(value))
    return digest(value)

def load(folder,name):
    return json.loads((folder/(name+'.json')).read_bytes())

def prepare(folder,case,scope,members,exclusions,rules):
    require(folder.resolve()==folder and case.resolve()==case and not folder.is_relative_to(case)
            and not case.is_relative_to(folder),'Separate evaluation directory required')
    require(scope in ('A','B') and rules and members and not members.keys() & exclusions.keys(),
            'Invalid reference scope')
    # Original-only packets. A fresh reviewer gets no prior response or selected interpretation.
    for ident,entry in members.items():
        require(ident.isalnum() and set(entry)=={'originals','objective'} and entry['objective'] and
                entry['originals'] and all(len(h)==64 and h.isalnum() for h in entry['originals']),
                'Unsafe reference packet')
    folder.mkdir(mode=0o700)
    return write_once(folder,'protocol',dict(scope=scope,members=members,excluded=exclusions,rules=rules))

def packet(folder,ident,role):
    protocol=load(folder,'protocol')
    require(role in ('initial','independent','adjudication'),'Unknown role')
    body=dict(protocol['members'][ident],rules=protocol['rules'],id=ident)
    if role=='adjudication':
        a,b=read_pair(folder,ident)
        require(disputed(a,b),'No dispute')
        body['alternatives']=sorted([{k:r[k] for k in ('label','proof','reason','uncertainty')} for r in [a,b]],key=encode)
    return body

def read_pair(folder,ident):
    return [load(folder,ident+'-'+role) for role in ('initial','independent')]

def disputed(a,b):
    return a['label']!=b['label'] or a['proof']!=b['proof'] or a['label']=='unable_to_judge'

def record(folder,ident,role,judgment):
    source=packet(folder,ident,role)
    prior=[] if role=='initial' else [load(folder,ident+'-initial')] if role=='independent' else read_pair(folder,ident)
    require(judgment['reviewer'] and judgment['context'] and judgment['method'] in ('ai','human','simulation')
            and all(judgment['context']!=v['context'] and judgment['reviewer']!=v['reviewer'] for v in prior)
            and judgment['reason'] and judgment['label'] and 'uncertainty' in judgment and judgment['proof']
            and all(v['sha'] in source['originals'] and type(v['page']) is int and v['page']>0
                    and v['locator'] for v in judgment['proof']),'Incomplete reference or reused reviewer')
    if role=='adjudication':
        require(judgment['label'] in [x['label'] for x in prior]+['unable_to_judge'],'No third interpretation')
    return write_once(folder,ident+'-'+role,dict(judgment,visible=digest(source)))

def freeze(folder,protocol_hash):
    protocol=load(folder,'protocol')
    require(digest(protocol)==protocol_hash,'Changed protocol')
    rows={}
    for ident in protocol['members']:
        a,b=read_pair(folder,ident)
        arb=load(folder,ident+'-adjudication') if disputed(a,b) else None
        final=arb or a
        status='unable_to_judge' if final['label']=='unable_to_judge' else (
               'confirmed' if final['label']==a['label'] else 'corrected')
        rows[ident]=dict(initial=a,independent=b,adjudication=arb,final=final,status=status)
    return write_once(folder,'sealed',dict(protocol=protocol,rows=rows))

def coverage(folder,seal,judged,revision):
    """Input is a separately reviewed comparison, never worker self-grading or free-text similarity."""
    data=load(folder,'sealed')
    require(digest(data)==seal and revision and set(judged)==set(data['rows']),'Incomplete comparison')
    counts={}
    for k,r in data['rows'].items():
        score=judged[k]
        require(score['revision']==revision and score['review'] and score['reason'],'Unverified comparison')
        outcome=score['outcome']
        require(outcome in ('met','missed','unsupported','unqualified') and
                (r['status']!='unable_to_judge' or outcome=='unqualified'),'Unscorable item')
        counts[outcome]=counts.get(outcome,0)+1
    return dict(counts=counts,total=len(judged),exclusions=data['protocol']['excluded'],
                eligible=len(judged)-counts.get('unqualified',0),reference=seal,revision=revision)
