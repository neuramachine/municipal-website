"""One local command from reviewed Collection minutes to independently registered actions.

Only a local owner can start a run. A source-specific authorization covers both
stages. A second invocation verifies the existing result, even when it is empty.
"""
import argparse
import os
from pathlib import Path
import re
import time

import agent_desk as desk
import desk_scope as scope
import materiality
import native_actions
import record_register
import store
from store import require

ROOT=store.ROOT/'runs/website-updates/formal-actions'


def location(original):
    require(re.fullmatch('[0-9a-f]{64}',original),'Supply a complete original PDF digest')
    return ROOT/original


def private(path):
    require(path.is_dir() and path.resolve()==path and path.stat().st_uid==os.getuid()
            and not path.stat().st_mode & 0o077,'Expected a private local directory')
    return path


def preview(edition,original):
    """No selection, model activity or new permit."""
    home=location(original)
    paths=dict(scope.inputs(edition),research=True)
    doc='doc-'+original[:20]
    found=scope.observe(paths,4100,doc,original,verify_bytes=True)
    s=found['source']
    require(not s['reason'],s['reason'])
    require(s['review']['dates'].get('meeting') and s['pages']==found['text_pages']
            and not s['editions'] and s['relevance']=='potential','Need reviewed, searchable minutes')
    from municipal_research.stories.visibility import require_visible
    require_visible(Path(found['path']),original)
    key=scope.fingerprint([s['municipality']['desk'],original])[:24]
    require(not scope.selection_log(paths,key).exists(),'Existing selection. Reconcile instead of repeating.')
    plan=desk.plan(s,home/'decisions','private_sol_medium',native=True)
    return dict(source=original,doc=doc,paths=paths,binding=found['binding'],pages=s['pages'],
                model=plan['base'],limits=plan['limits'],private_actions=True,
                whole_document=False,website=False,retries=0,paid_api=False)


def permit(folder,spec,approval):
    expected='private_hebrew_review' if folder.name=='decisions' else 'assess_recorded_actions'
    require(folder.name in ('decisions','register','pending')
            and (folder.name=='pending')==('previous_register' in spec)
            and spec['task']==expected and spec['original']==approval['source']
            and spec['binding']==approval['binding'] and spec['limits']==approval['limits']
            and spec['destination']==str(folder) and spec['work']==str(folder.parent/'desk')
            and spec['maximum_new_turns']==3 and not spec['retries']
            and not any(spec.get(k) for k in ('website','paid','sharing','whole_document'))
            and spec['signed_in_only'] and spec['base']==spec['difficult']==approval['model']==desk.SOL_MEDIUM
            and spec['register']==(folder.name in ('register','pending')),'Different approved scope')
    folder.mkdir(mode=0o700)
    desk.save(folder/'plan.json',spec)
    path=folder/'permit.json'
    desk.save(path,dict(plan=spec,issued=approval['issued'],expires=approval['expires'],
                        owner_reference=approval['owner_reference'],authorize_signed_in=True))
    desk.approval(path,spec)
    return path


def current(original):
    home=private(location(original))
    initial=desk.read(home/'authorization.json')
    rec,_,source=materiality.rr.current(home/'desk')
    require(source['sha256']==initial['source']==original and rec['binding']==initial['binding']
            and rec['grant'].get('private_actions') and rec['grant']['approval']==scope.fingerprint(initial)
            and rec['paths']==initial['paths'],'Different or revoked selection')
    _,book,findings=native_actions.verified(home/'decisions')
    pending=materiality.citations.pending(book,findings)
    result=dict(original=original,meeting=findings['meeting'],turns=findings['turns'],
                tokens=findings['tokens'],private=len(findings['private']),registered=0,
                website=False,whole_document=False,decisions=[],initial_holds=len(findings['held']),
                citation_conflicts=len(pending))
    if not result['private'] and not pending:
        return dict(result,state='held',reason='No independently supported action')
    folder=private(home/'register')
    register=record_register.live(folder)
    proof=desk.read(folder/'research/findings.json')
    inputs=register['verification']['inputs']['source']
    base=dict(decisions=str(home/'decisions'))
    require(register['source']==source and proof['source']==original
            and inputs in (base,dict(base,citation_review='include'))
            and register['permissions']==dict(whole_document=False,publication=False,register=True)
            and len(register['decisions'])+register['coverage']['held']==len(materiality.proposals_for(inputs,book,findings))
            and proof['turns']+result['turns']<=initial['limits']['turns'],'Different private register')
    result.update(held=register['coverage']['held'],decisions=register['decisions'],revision=register['revision'],
                  turns=result['turns']+proof['turns'],tokens=result['tokens']+proof['tokens'],
                  unassessed=len(pending) if inputs==base else 0)
    extra=home/'pending'
    if extra.exists():
        require(inputs==base and pending,'Unexpected supplemental review')
        checked=record_register.live(private(extra))
        evidence=desk.read(extra/'research/findings.json')
        require(checked['source']==source and checked['verification']['inputs']['source']==dict(base,citation_review='pending')
                and checked['permissions']==register['permissions'] and len(evidence['actions'])==len(pending)
                and desk.read(extra/'plan.json')['previous_register']==register['revision'],
                'Unverified supplemental register')
        result['decisions']+=checked['decisions']
        result.update(unassessed=0,supplement=checked['revision'],held=result['held']+checked['coverage']['held'],
                      turns=result['turns']+evidence['turns'],tokens=result['tokens']+evidence['tokens'])
    rows=result['decisions']
    require(len({v['register_id'] for v in rows})==len(rows),'Duplicate actions')
    return dict(result,state='registered' if rows else 'held',registered=len(rows))


def assess_pending(original,owner_reference):
    """Only for a completed earlier version with genuinely unassessed citation conflicts."""
    home=private(location(original))
    result=current(original)
    if not result.get('unassessed'):
        return result
    require(owner_reference.strip(),'Local owner authorization required')
    folder=home/'pending'
    spec=materiality.plan(dict(decisions=str(home/'decisions'),citation_review='pending'),folder)
    now=time.time()
    approval=dict(desk.read(home/'authorization.json'),issued=now,expires=now+7200,owner_reference=owner_reference)
    permit(folder,spec,approval)
    record_register.run(folder)
    return current(original)


def run(edition,original,owner_reference):
    home=location(original)
    if home.exists():
        # Never restart an interrupted intent or silently inherit a different archive.
        require(desk.read(private(home)/'authorization.json')['paths']==dict(scope.inputs(edition),research=True),
                'Different source archive')
        return current(original)
    require(owner_reference.strip(),'Local owner authorization required')
    plan=preview(edition,original)
    with desk.evidence.isolated(lambda:None) as (client,_):
        desk.evidence.require_profiles(client,(desk.SOL_MEDIUM,))
    ROOT.mkdir(mode=0o700,exist_ok=True)
    private(ROOT)
    home.mkdir(mode=0o700)
    now=time.time()
    approval=dict(plan,owner_reference=owner_reference.strip(),issued=now,expires=now+7200)
    desk.save(home/'authorization.json',approval)
    work=home/'desk'
    scope.select(work,plan['paths'],4100,plan['doc'],original,plan['binding'])
    with store.connect(work) as db:
        scope.authorize(db,plan['binding'],scope.fingerprint(approval),private_actions=True)
        desk.pipeline.prepare(db,scope.selected(db)[0]['key'],work)
    findings=home/'decisions'
    spec=native_actions.plan(work,findings)
    _,book,result=native_actions.execute(spec,permit(findings,spec,approval))
    inputs=dict(decisions=str(findings))
    if materiality.citations.pending(book,result):
        inputs.update(citation_review='include')
    if result['private'] or 'citation_review' in inputs:
        register=home/'register'
        review=materiality.plan(inputs,register)
        require(review['prior_tokens']==result['tokens'],'Different initial usage')
        permit(register,review,approval)
        record_register.run(register)
    return current(original)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=['preview','run','verify','assess-pending'])
    cli.add_argument('original')
    cli.add_argument('--edition',type=Path)
    cli.add_argument('--owner-reference')
    args=cli.parse_args()
    if args.action=='verify':
        result=current(args.original)
    elif args.action=='assess-pending':
        result=assess_pending(args.original,args.owner_reference or '')
    else:
        require(args.edition,'Supply the local Reader source edition')
        result=(preview(args.edition,args.original) if args.action=='preview' else
                run(args.edition,args.original,args.owner_reference or ''))
    print(store.dump({k:v for k,v in result.items() if k!='decisions'}))
