"""A confirmed action with disputed locators needs independent, evidence-bound wording.

This module never decides whether a vote happened. It presents the conflict to
the two materiality reviewers, then accepts only a formulation they verified.
"""
import agent_review as ar
import record_decisions as dc
from agent_review import INT, IDS, TEXT, array, obj, options
from desk_scope import fingerprint as fp
from store import require

COPY=obj(body=TEXT,subject=TEXT,claim=TEXT)
CHECK=obj(items=array(obj(item=INT,decision=options('register','hold'),wording=COPY,
                          basis=IDS,reason=TEXT,limits=array(TEXT))))
PICK=obj(items=array(obj(item=INT,select=options('first','second','hold'),
                         basis=IDS,reason=TEXT,limits=array(TEXT))))

GUIDE="""Inspect the original meeting images independently. These proposed actions
have not yet passed final review. Some citations were found unreliable (excluded).
Read the original wording and the numbered Hebrew lines. A prior proposal, heading,
speaker's remark or rejected locator cannot prove the outcome. Resolve the problem
yourself. Which exact proposition is supported even after setting aside every
unreliable line? Preserve the subject, collective or individual authority, actual vote,
material terms and conditions. Distinguish a discrete act, an explanation, a proposal,
implementation and a separate action. Prefer the narrow complete disposition that
survives, omitting speculative explanations and unverified detail. Never change the
meaning or broaden the proposed action. If essential context remains unresolved, hold.
Use only the supplied at numbers in basis. Cite the disposition itself, date, authority
and necessary context. Do not cite unrelated debate. A number in a footer is not a
line number. List actual remaining limits concisely. Use Hebrew for substantive text.
Respond once per supplied item number, even if holding. No draft or patch step."""
WRITE=""" In wording give the exact public body, concrete title in subject and
precise recorded action in claim. Make that wording independently intelligible.
No new actions. Return empty wording and basis for hold."""
RESOLVE=""" Adjudicate only the differences supplied. Neither interpretation is
preferred. Select first or second only for the exact supported wording of a register
verdict. Check that its cited basis and limitations are reliable. Cite your own
decisive lines. If neither survives intact, hold. Explain why from the source."""


def pending(book,result):
    """Keep the failed evidence visible. No observation-only passage becomes proof."""
    if book.get('language')!='he' or book['kind']!='original' or book['discrepancy']:
        return []
    rows=[]
    for held in result['held']:
        g=held.get('review') or {}
        if g.get('choose') not in ('first','second','revise') or not g.get('first') or not g.get('second'):
            continue
        accounts=[[side['actions'][i-1] for i in g[key]]
                  for side,key in zip(result['accounts'],('first','second'),strict=True)]
        selected=(g['corrections'] if g['choose']=='revise'
                  else accounts[ar.choose(g,allow_limits=True)])
        # Restrict recovery to paired claims with real in-range references where
        # a conflicting reading made some line unusable. Never repair a missing
        # independent reading or overrule an explicit withhold.
        acts=[a for group in accounts for a in group]+list(g.get('corrections',[]))
        if not all(a['evidence'] and all(type(n) is int and 1<=n<=len(book['order'])
                                         for n in a['evidence']) and
                   all(a[k].strip() for k in ('subject','act','authority','reason')) for a in acts):
            continue
        excluded=sorted({n for a in acts for n in a['evidence']
                         if book['evidence'][book['order'][n-1]].get('observation_only')})
        if not excluded:
            continue
        for a in selected:
            proposal=dict(subject=a['subject'],body=a['authority'],claim=a['act'])
            rows.append(dict(item=len(result['private'])+len(rows)+1,
                             key=fp([result['chain'],held['group'],a]),
                             **proposal,evidence=[],excluded=excluded,limits=[]))
    return rows


def different(a,b):
    return (a['decision']!=b['decision'] or a['decision']=='register'
            and a.get('wording')!=b.get('wording'))


def assess(review,book,rows):
    """Use the materiality pass for re-anchoring. The arbiter cannot author a new act."""
    lines=[dict(at=i,page=book['passages'][k]['page'],text=book['passages'][k]['quote'])
           for i,k in enumerate(book['order'],1) if not book['evidence'][k].get('observation_only')]
    eligible={l['at'] for l in lines}
    def request(role,group,alternatives=None):
        payload=dict(language='he',passages=lines,citation_review=True,
                     items=[{k:v for k,v in r.items() if k not in ('key','evidence','limits')} for r in group])
        if alternatives:
            payload['alternatives']=alternatives
        answer,_=review.dispatch(role,payload,PICK if alternatives else CHECK,None)
        items={v['item']:v for v in answer['items']}
        require(len(items)==len(answer['items']) and set(items)=={r['item'] for r in group},
                'Missing or duplicate reviewed action')
        for v in items.values():
            require(v['reason'].strip() and set(v['basis'])<=eligible,'Missing reason or unverified source')
            if v['basis']:
                dc.closure(book,v['basis'])
            if alternatives:
                choice=v['select']
                v=dict(v,decision='hold' if choice=='hold' else 'register')
                if choice!='hold':
                    a=alternatives[str(v['item'])][int(choice=='second')]
                    require(a['decision']=='register','Cannot adopt a hold as an action')
                    v['wording']=a['wording']
                items[v['item']]=v
            if v['decision']=='register':
                require(v['basis'] and all(v['wording'][k].strip() for k in ('body','claim','subject')),
                        'Missing independent action or evidence')
        return items
    first=request('assess',rows)
    second=request('independent',rows)
    disputes=[r for r in rows if different(first[r['item']],second[r['item']])]
    resolved=request('resolve',disputes,
        {str(r['item']):[first[r['item']],second[r['item']]] for r in disputes}) if disputes else {}
    proposals,actions=[],[]
    for r in rows:
        n=r['item']
        a,b,c=first[n],second[n],resolved.get(n)
        verdict=c or a
        kept=verdict['decision']=='register'
        approved=([a,b] if not c else [a if c['select']=='first' else b,c]) if kept else []
        basis=list(dict.fromkeys(i for v in approved for i in v['basis']))
        ids=dc.closure(book,basis) if kept else []
        limits=list(dict.fromkeys(x for v in (approved or [verdict]) for x in v['limits'] if x.strip()))
        output=dict(r,original={k:r[k] for k in ('subject','body','claim')},evidence=basis,limits=limits)
        if kept:
            output.update(verdict['wording'])
        proposals.append(output)
        actions.append(dict(item=n,key=r['key'],status=verdict['decision'],initial=a,independent=b,
                         adjudication=c,evidence=ids,limits=limits,
                         result='corrected' if kept else 'unable_to_judge'))
    return proposals,actions
