"""Supervised, private decisions directly from the Hebrew originals of searchable proceedings."""
from pathlib import Path

import agent_desk as desk
import agent_review as ar
from agent_review import TEXT, IDS, obj, array, options
from batch_candidate import archive_locations
from desk_scope import fingerprint as fp
import record_decisions as dc
import record_review as rr
from store import require

TASK='private_hebrew_review'
FORMAT='decision-desk.hebrew-source.v1'
SOURCE=obj(kind=options('original','other','uncertain'),meeting=TEXT,date_lines=IDS,
           pages=IDS,unreliable_lines=IDS,reason=TEXT,limits=array(TEXT))
READING=obj(source=SOURCE,actions=array(dc.ACTION),coverage=TEXT,unresolved=array(TEXT))
MATCH=obj(first=IDS,second=IDS,choose=options('first','second','revise','withhold'),
          corrections=array(dc.ACTION),reason=TEXT,uncertainty=TEXT)
RESOLUTION=obj(source=SOURCE,groups=array(MATCH))

READ="""Read the original Hebrew page images yourself. Work directly in Hebrew without translation.
Use Hebrew for all substantive text, including names and reasons. The numbered native lines are
locators. The images govern. Under source give physical page numbers inspected (pages), whether
these are original proceedings, the meeting date YYYY-MM-DD only if established (else empty),
and its numbered date_lines. Distinguish the service period, later signature, publication,
earlier meeting or deadline from the actual meeting. Flag misleading native lines that must
not be used as evidence in unreliable_lines. Ignore cosmetic wrapping, check names and digits.
Reconstruct what the body actually did. Preserve distinct dispositions, joint actions,
recommendations, scope, practical terms, votes, exceptions, reasons and conditions. Check
continuations. Distinguish proposals from recorded actions and implementation. Use a concrete
subject, the actual body's designation and a concise act. If necessary retain just the narrower
supported finding and explain what is unresolved. Use unclassified when no category fits.
In evidence cite the numbered lines establishing the subject, authority, disposition, applicable
context and all material qualifications. A separate meeting heading may serve date_lines for
all actions. Give individual line numbers, never a range or a page number as a line number.
Inspect all pages, consider the strongest competing interpretation and account for omissions.
Record unresolved or unsupported matters separately. Do not reproduce the document."""
RESOLVE="""Compare the two independent readings with the Hebrew page images. Rule on differences
only. Verify dates, quoted scope and coverage personally. Return a resolved source record with
limits. Match every action number exactly once, starting from 1 in each account separately.
A group may compare a joint action to several related actions. Never match unrelated acts.
Select the strongest faithful account using first or second. Use revise if a corrected version
of their shared finding is necessary, e.g. to narrow a claim or repair a citation. Give complete
replacements in corrections for revise, otherwise []. Use only facts independently established
and visible in the original. Withhold one-sided or unresolved actions. Retain ordinary limitations
without discarding supported findings. Explain each decision, never choose by vote."""


class Native(rr.Review):
    def make_request(self,stage,payload,schema,pages):
        task=READ+(' '+RESOLVE if stage=='compare' else '')
        delivery="""\nAll full pages are attached. Inspect them and enlarge only details that need it.
Check cited line numbers before submitting. Return one complete answer in the given schema
even if withholding all findings. No draft or patch step. Give concise reasons and limits."""
        return dict(stage=stage,profile=desk.SOL_MEDIUM,instructions=ar.COMMON+'\n'+task+delivery,
                    input=payload,schema=schema,pages=pages)


def source(work):
    rec,doc,live=rr.current(work)
    require(doc['rules']==desk.store.RULES and doc['sha']==live['sha256'] and not live['editions'],
            'Original selection requires edition review')
    info=desk.render.manifest(doc,work,True)
    document=desk.navigation_document(doc,info)
    result=desk.collection_result(rec['paths'],live,document)
    packet,locations=archive_locations.source_lines(result,document)
    return document,packet,locations


def plan(work,out):
    document,packet,locations=source(work)
    binding=dict(source=dict(fresh=str(work)),language='he',index=document.binding(),
                 locations=fp(list(locations.values())),navigation=fp(packet))
    files=[Path(__file__).resolve(),Path(__file__).resolve().with_name('efficient_review.py'),
           Path(dc.__file__).resolve(),Path(archive_locations.__file__).resolve()]
    return rr.prepare(work,out,TASK,binding,implementation=files,turns=3)


def check_source(value,locations,count):
    require(sorted(value['pages'])==list(range(1,count+1)),'Inspect and list every physical page')
    require(value['reason'].strip(),'Explain the source identification')
    require(set(value['date_lines']+value['unreliable_lines'])<=locations.keys(),
            'Use supplied line numbers for dates and limitations')
    require(not set(value['date_lines'])&set(value['unreliable_lines']),'Unusable meeting evidence')
    require(bool(value['meeting'])==bool(value['date_lines']),'Supply date and citation together')


def evidence(value,locations,expected,views):
    count=len(views)
    check_source(value,locations,count)
    passages,links,limited={},{},{}
    for i,loc in locations.items():
        p=loc['page']
        ident=f"{p}.{loc['line']}"
        page=views['P'+str(p)]
        date=i in value['date_lines']
        passages[ident]=dict(id=ident,page=p,line=loc['line'],quote=loc['text'].strip(),
                             start=loc['start'],end=loc['end'])
        links[ident]=dict(date_role='meeting' if date else 'none',iso=value['meeting'] if date else None,
                          original=loc['text'].strip(),requires=[],
                          observation_only=i in value['unreliable_lines'],evidence=[page])
        if links[ident]['observation_only']:
            limited[ident]='Unreliable native locator'
    return dict(language='he',kind=value['kind'],source=value,meeting=value['meeting'],
                discrepancy=value['meeting']!=expected,passages=passages,evidence=links,
                order=list(passages),
                limited=limited,missing=[],risks={},dates=[dict(role='meeting',value=value['meeting'],
                evidence=[k for k,x in links.items() if x['date_role']=='meeting'])])


def compare(accounts,ruling,locations,expected,views):
    book=evidence(ruling['source'],locations,expected,views)
    # An independent reading cannot be replaced by a third account. The existing
    # Collection meeting is corroboration only after the blind readings are sealed.
    problems=[]
    for side,a in enumerate(accounts,1):
        try:
            check_source(a['source'],locations,len(views))
            require(a['coverage'].strip(),'Missing coverage')
        except ValueError as exc:
            problems.append(f'Reader {side}: {exc}')
    if book['kind']!='original' or not book['meeting'] or book['discrepancy']:
        problems.append('Unconfirmed original or governing meeting')
    if not any(a['source']['meeting']==expected and a['source']['kind']=='original' for a in accounts):
        problems.append('Missing independent source confirmation')
    if problems:
        return book,dict(private={},accounts=accounts,review=ruling,held=[dict(problems=problems)],admitted=False)
    result=dc.reconcile(accounts,ruling,book)
    for action in result['private'].values():
        action['limits']=list(dict.fromkeys(action['limits']+book['source']['limits']))
    return book,result


def investigate(reader,packet,locations):
    request=dict(numbered_lines_by_physical_page=packet)
    accounts=[]
    views=None
    for role in ('read','check_read'):
        a,full=reader.dispatch(role,request,READING,None)
        full={key:full[key] for key in ('P'+k for k in packet)}
        require(views is None or views==full,'Different original pages')
        views=full
        accounts.append(a)
    expected=reader.source['review']['dates']['meeting']
    if accounts[0]==accounts[1]:
        ruling=dict(source=accounts[0]['source'],groups=[dict(first=[i],second=[i],choose='first',
                    reason='קריאות בלתי תלויות זהות',uncertainty='',corrections=[])
                    for i in range(1,len(accounts[0]['actions'])+1)])
    else:
        ruling,_=reader.dispatch('compare',dict(request,first=accounts[0],second=accounts[1]),
                                 RESOLUTION,None)
    return compare(accounts,ruling,locations,expected,views)


def execute(spec,permit,*,replay=False):
    work,out=Path(spec['work']),Path(spec['destination'])
    actual=plan(work,out)
    expected=actual
    if replay:
        require(rr.replay_files(spec['code'],actual['code']),'Different source review implementation')
        expected=dict(rr.replay_plan(spec,actual),code=spec['code'])
    require(expected==spec,'Changed native source or plan')
    r=rr.open_review(Native,spec,permit,replay=replay)
    r.document,packet,locations=source(work)
    book,result=investigate(r,packet,locations)
    require(plan(work,out)==actual,'Changed inputs or implementation')
    desk.freeze(r.folder/'checked.json',book,replay)
    selected=sorted({k for row in result['private'].values() for k in row['evidence_ids']})
    seal=dict(format=FORMAT,selection=spec['selection'],original=spec['original'],index=r.document.binding(),
              evidence=fp(book),eligible=selected,chain=r.chain,whole_document=False,publication=False)
    desk.freeze(r.folder/'checked.seal.json',seal,replay)
    output=rr.finish(r,permit,dict(result,source=spec['original'],checked=fp(book),meeting=book['meeting'],
                       language='he',reference=fp(seal)))
    return r,book,output


def verified(out):
    spec=desk.read(out/'plan.json')
    require(spec['task']==TASK and spec['destination']==str(out),'Different private study')
    return execute(spec,out/'permit.json',replay=True)
