"""Offline structural replay. Earlier cN votes are never applied to a changed dispute list."""
from collections import Counter
from contextlib import closing
import ledger as L
from . import comparison as X, contract as C, document as D, hold_review as H, store as S, workflow as W

ROOT=S.ROOT/'fidelity'
PREVIOUS=H.ROOT/'results.json'


def cases():
    for (old,answers,result,path),p in zip(H.cases(),X.packets(),strict=True):
        L.require(all(p[k]==old[k] for k in ('bound','spans','images','atoms','excerpts','proof_images','extraction'))
                  and {sid:s['keys'] for sid,s in old['sections'].items()}==
                      {sid:s['keys'] for sid,s in p['sections'].items()},'Source or subjects changed')
        yield old,p,answers,result,path


def disputes(p,answers):
    sections={}
    for sid,section in p['sections'].items():
        a=answers[sid]
        if section['metadata']:
            a=dict(a,_signals=D.signals(p,answers))
        audit=[]
        same,pairs,issues=C.compare(p,a,section,audit=audit)
        sections[sid]=dict(agreed=sorted(same),disputed=sorted(pairs),issues=issues,
                           recovered=[w for w in audit if w['kind']=='single passage'],
                           warnings=[w['id'] for w in audit if w.get('state')=='for adjudication'])
    return sections


def failed_paragraph(p,prior):
    """Prepare a single proof input only for a failed, uniquely printed Word excerpt."""
    proof=prior['proof']
    L.require(p['profile']==D.PROFILE and p['format']=='.docx' and proof and not proof['accept']
              and p['bound']['sha']==prior['sha256'] and p['bound']['id']==prior['id']
              and proof['text_sha256']==C.digest(p['excerpts']) and not p['defects']
              and proof['observations'].keys()==p['excerpts'].keys(),'Proof identity changed')
    failed=[k for k,v in proof['observations'].items() if v['finding'] not in ('faithful','format_only')]
    L.require(len(failed)==1,'Expected exactly one failed paragraph')
    k=failed[0]
    source=p['word_evidence'].get(k)
    L.require(source and source['printed'] and source['xml']==p['excerpts'][k],
              'Missing exact printed Word support')
    ref='p'+str(source['printed']['page'])+'.image'
    L.require(p['proof_images'][ref]==p['images'][ref],'Wrong original proof image')
    return dict(p,word_evidence={k:source},excerpts={k:p['excerpts'][k]},proof_images={ref:p['images'][ref]},
                original_text='',proof_focus={},proof_origin=proof['text_sha256'])


def replay():
    baseline=L.read(PREVIOUS)
    L.require(H.replay()==baseline,'Prior results changed')
    docs=[]
    for old,p,answers,result,path in cases():
        i=p['bound']['id']
        before=C.digest(answers)
        first=disputes(old,answers)
        second=disputes(p,answers)
        changed=Counter(w['collection'] for v in second.values() for w in v['recovered'])
        previous=next(d for d in baseline['documents'] if d['id']==i)
        doc=dict(id=i,original=previous['original'],sha=p['bound']['sha'],source=previous['saved_result'],
                 city=p['bound']['city'],assessment=previous['previous_assessment'],previous_profile=old['profile'],
                 previous_state=previous['result']['state'],before=first,after=second,bindings=changed,
                 proof_required=p['proof_needed'],prior_proof=result['proof'],focus=p.get('proof_focus',{}),
                 merge_authorized=False,publication_authorized=False,decision_extraction_authorized=False)
        if p['format']=='.docx':
            with closing(L.connect(path,'ro')) as db:
                last=X.pipeline_views(db,i,locate=True)[1]
            doc['previous_unlocated']=[v['field'] for v in last['claims'] if type(v['page'])!=int]
            doc['paragraph_citations']={k:dict(source=c['source'],page=p['print_locators'].get(c['source']),
                  quote=c['quote']) for k,c in result['claims'].items() if c['source'] in p['spans']}
            doc['paragraph_proof']={k:dict(matches_xml=p['excerpts'][k]==v['xml'],printed=v['printed'])
                                    for k,v in p['word_evidence'].items()}
            scoped=failed_paragraph(p,result)
            body=C.body(scoped,'proof',{},W.models(),render=True)
            doc['single_proof_plan']=dict(excerpts=list(scoped['excerpts']),images=list(scoped['proof_images']),
                body_sha256=C.digest(body),model=body['model'],effort=body['reasoning']['effort'],
                mode='standard',max_output=body['max_output_tokens'],fresh_count_required=True)
            # Use only the original reader pair. Old choices were for different alternatives.
            reads={sid:{stage:answers[sid][stage] for stage in C.READS} for sid in p['sections']}
            checked=C.resolve(p,dict(reads,document=answers['document']))
            L.require(checked['state']=='held' and not checked['date_gate_passed'],'Unexpected release')
            doc['coverage']={sid:{key:v['status'] for key,v in rows.items()}
                             for sid,rows in checked['coverage'].items()}
            doc['date_notes']=checked['date_notes']
            doc['unresolved_without_judgments']=checked['issues']
        L.require(C.digest(answers)==before,'Changed saved readings')
        docs.append(doc)
    return dict(profile=D.PROFILE,documents=docs,deferred=[27125],previous=str(PREVIOUS),
                historical_ledgers={str(k):v for k,v in H.HASHES.items()},human_review=False,
                scope='Mechanical citation and proof checks on saved Low inputs. No new classification score.',
                earlier_judgments_reapplied=False)
