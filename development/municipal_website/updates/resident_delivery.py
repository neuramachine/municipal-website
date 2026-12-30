"""Private delivery of closed Katzrin research. One edition pointer selects both outputs."""
from pathlib import Path

from inputs import CODE, WORK, check, digest, read
from municipal_research import permit
import resident_dispatch as dispatch
import resident_intake as intake
import resident_revision as revision
import resident_state as state


def study(home, case, *, audit):
    # The RAG receiver has a separately pinned, older projection implementation.
    # Always use the website's managed job checks for the local workflow.
    from updates import research_evidence as producer
    proposal=revision.proposal(home,case)
    job=dispatch.folder(home,case)
    check('screen' not in proposal and not proposal['publication'] and not proposal['admission']
          and read(permit.private(job/'intake.json'))['mode']=='live',
          'Expected a verified private resident delivery')
    def closed(_):
        return read(permit.private(job/'review/replay.json'))
    return producer.study(job,home,home/'views'/proposal['after']['view'],managed=True,
                          audit=producer.story_worker_copy.audit_closed if audit else closed)


def receipt(home, target, *, audit=False):
    base=intake.load(home,'editions',target)
    check(home.resolve()==home and home.is_relative_to(WORK) and base['mode']=='local'
          and base['code']==CODE and not base['publication'],'Wrong resident delivery')
    record=base['research'][-1]
    case=record['case']
    item=revision.proposal(home,case)
    check(item['target']==target and item['review']==record['review'],'Unrelated resident proposal')
    s=study(home,case,audit=audit)
    count=0
    for group in s['groups']:
        for rec in group['assertions'].values():
            atom=rec['semantics'].get('atom')
            check(atom and atom['property'] and atom['state'],'Missing independently reviewed property')
            count+=1
    return dict(code=CODE,edition=target,case=case,study=s['verified'],proposal=digest(item),
                properties=count,reader=item['after']['view'],publication=False),s


def stage(home, case):
    item=revision.proposal(home,case)
    data,_=receipt(home,item['target'],audit=True)
    with state.lock(home):
        check(state.pointer(home)==item['base'] and
              read(permit.private(home/'observed.json'))['case']==case and
              revision.proposal(home,case)==item,'Changed resident update')
        intake.put(state.private_folder(home/'deliveries'),item['target']+'.json',data)
    return data


def verify(home, target, *, studies=None):
    """Reconstruct the accepted chain. Never consult a newer unapproved proposal."""
    chain=[]
    seen=set()
    base=intake.load(home,'editions',target)
    expected=base.get('research',[])
    while expected:
        check(target not in seen and base['research']==expected,'Broken resident history')
        seen.add(target)
        data,s=receipt(home,target)
        check(read(permit.private(home/'deliveries'/(target+'.json')))==data,'Unbound knowledge receipt')
        chain.append(digest(data))
        if studies is not None:
            studies.append(s)
        target=base['prior']
        base=intake.load(home,'editions',target)
        expected=expected[:-1]
    check(not base.get('research'),'Missing predecessor')
    if studies is not None:
        studies.reverse()
    return digest(chain[::-1])
