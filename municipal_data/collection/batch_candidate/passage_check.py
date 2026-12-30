"""Read-only investigation-5 reproduction and an unanswered passage planning diagnostic."""
from contextlib import closing
import json
from unittest.mock import patch

import ledger as L
from . import contract as C, evidence as E, feedback_check as F, investigation as I
from . import passage_proof as P, store as S, worker_result as V, workflow as W


def estimate(body):
    n=W.estimate(body)
    cap=body['max_output_tokens']
    return dict(body_sha256=C.digest(body),local_input_estimate=n,output_limit=cap,
                views=sum(v['type']=='input_image' for v in body['input'][0]['content']),
                estimated_reservation_usd=W.reserve(body['model'],n,cap,'standard')/W.pricing.DOLLAR)


def run():
    root=S.ROOT/'approval-5-832'
    old,groups,saved,auth=F.authenticate(root,12)
    trace=L.read(root/'trace.json')
    assessment=L.read(root/'assessment.json')
    blind=L.read(root/'source/blind.json')
    boundary=L.read(root/'source/adjudication.json')
    assert auth['result_sha256']==trace['result_sha256']==assessment['result_sha256']
    assert old['bound']['sha']==assessment['sha256']==L.read(root/'result.json')['sha256']
    assert not boundary['literal_faithful'] and boundary['id']=='C10'
    for key,part in [('C10','t123'),('C08','t124')]:
        assert assessment['sites'][key]['text']==P.original(old,part)
        assert assessment['sites'][key]['independent']==blind['entries'][key]
    assert blind['entries']['C08']['faithful'] and not blind['entries']['C08']['standalone']
    assert old['investigation_policy']==C.X.FEEDBACK
    original=I.Investigation(old,groups)
    original.investigate()
    assert not original.pending
    answers={s:v['proof'] for s,v in groups.items() if 'proof' in v}
    before=P.assess(old,answers,set(),required=set(saved['required_parts']),preview=True)
    assert before['pending']==trace['pending_before_stop']==saved['proof']['skipped']
    assert before['history']['t64']['status']=='pending' and saved['proof']['history']['t64']['status']=='skipped'
    assert before['history']['t123']['readings']['proof']['finding']=='format_only'
    assert not P.unverified(old,{'date':original.claims['date']},before)
    assert not saved['date_gate_passed'] and saved['prior_date_context']['date']=='2022-05-16'
    assert not saved['gates']['decision_extraction']['authorized']
    # Project the exact historical sites only. No classification or proof response
    # is decoded, copied into a request ledger or validated as a new answer.
    p=dict(old,investigation_policy=I.POLICY)
    assert S.current_contract(p) and C.digest(p)!=auth['seal']
    projection=I.Investigation(p,{})
    projection.claims=original.claims
    projection.dependencies=original.dependencies
    projection.candidates=original.candidates
    locations={}
    sites=[*original.claims.values(),*original.dependencies.values()]
    subjects={}
    for pairs in original.candidates.values():
        for b,q in pairs:
            sites.append(b)
            key=q['id']
            entry=original.history[key][-1]
            d=entry['answer']
            assert d['choice']=='supported' and d['quote']==b['quote'] and d['source']==b['source']
            assert not I.F.direct(d)
            subjects[key]=dict(site=b,required=P.citation_parts(p,{key:b}),historical_request=entry['request'],
                               substance_check='pending',essential=q['essential'])
    targets=P.citation_parts(p,dict(enumerate(sites)),locations=locations)
    assert all(targets.values())
    required=set().union(*targets.values())
    assert required.issuperset(saved['required_parts'])
    selected=subjects['s0002/topic/planning.rights']
    assert selected['site']['site'] and selected['required']=={'u12.1.1.7':['t123','t124']}
    assert 't124' in before['accepted'] and P.detached(p,'t124',locations)
    # Project the old unresolved finding, never a successful answer. Even t3 and
    # t124 need the new context/standalone fields for any fresh worker.
    ordinary=required-{'t123'}
    proof=P.assess(p,{},set(),required=ordinary,locations=locations,preview=True)
    proof['history']['t123'].update(status='needs_review',reason=before['history']['t123']['reason'])
    P.recover(p,proof,projection.required_sites(proof),{})
    projection.prioritize_proof(proof,{},ordinary)
    assert not proof.get('skipped') and not proof['accepted']
    assert set(proof['pending'])==set(before['pending'])|{'proof.1','proof.13','range.t123'}
    assert proof['history']['t64']['status']=='pending'
    focused=proof['recovery']['range.t123']
    r,=focused['ranges'].values()
    assert r['literal'].rstrip().endswith('וכן להגביל') and 'חלקה31' not in r['context']
    assert 'חלקה31' in P.original(p,'t123') and r['end']==r['citation']['start']
    assert r['literal']==p['excerpts']['12'][r['start']:r['end']]
    assert r['context'].endswith('בשיתוף עם המועצה.')
    assert focused['states']=={'r0':'recovery_required'}
    body=C.body(P.range_scope(p,focused['ranges']),'proof',{},W.models())
    with (patch.object(L,'STATE',root),patch.object(L,'ARCHIVE',root/'corpus.sqlite3'),
          closing(L.connect(root/'field-reviews/832.sqlite3','ro')) as db):
        _,bound=E.origin(832)
        rendered=V.rendered(dict(p,bound=bound),body)
        assert S.setting(db,'config')==W.models() and W.mode(db)=='standard'
    estimate_range=estimate(body)
    assert estimate_range['views']==5 and C.digest(rendered)!=C.digest(body)
    calls={}
    for name in proof['pending']:
        if name.startswith('proof.'):
            scope=P.scope(dict(p,proof_keys=ordinary,proof_locations=locations),name,{})
            calls[name]=dict(parts=scope['proof_scope']['keys'],state='pending',
                             **estimate(C.body(scope,'proof',{},W.models())))
    social='s0001/topic/social_services'
    site=assessment['sites']['C18']
    assert site['text']==subjects[social]['site']['quote'] and site['independent']==blind['entries']['C18']
    assert 'social_services' not in site['independent']['topics']
    task=next(q for q in original.tasks if q['id']==social)
    review=I.body(p,[task],W.models())
    assert {'substance','basis'}<=review['text']['format']['schema']['properties']['q0']['properties'].keys()
    return dict(document=832,historical=auth,original_result=str(root/'result.json'),
        historical_trace=str(root/'trace.json'),historical_ai_assessment=str(root/'assessment.json'),
        policy=I.POLICY,scope='Offline projection of historical sites. No responses to changed requests.',
        estimated_cost_basis='Local standard Sol Low estimate with maximum output and longest cache write. No count or quote.',
        pending_original_groups=before['pending'],pending_proof=calls,
        extra_context_parts=sorted(required-set(saved['required_parts'])),
        range_check=dict(**focused,**estimate_range,rendered_sha256=C.digest(rendered)),
        historical_recovery={k:v for k,v in original.history.items() if len(v)>1},
        projected_subjects=subjects,
        procedural_mention=dict(site='C18',independent=site['independent'],subject=social,
            outcome='No authority to retain. Needs direct support or a separate omission-impact judgment.',
            single_subject_estimate=estimate(review)),
        t123=dict(historical=before['history']['t123'],adjudication=boundary,searchable=False),
        t124=dict(historical=before['history']['t124'],independent=blind['entries']['C08'],
                  detached=True,searchable=False),
        t64=dict(historical='skipped',projected='pending',omission_site=original.dependencies),
        date=dict(historical=saved['prior_date_context'],historical_proof=before['history']['t3'],
                  downstream_authorized=False),
        authorized_reuse=0,new_judgments=0,external_counts=0,spent_usd=0,
        eligible=False,stored=False,assigned=False)


if __name__=='__main__':
    print(json.dumps(run(),ensure_ascii=False,indent=2))
