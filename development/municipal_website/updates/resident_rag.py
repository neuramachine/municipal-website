"""Load the privately included resident edition into the local atomic RAG receiver.

Run in the existing isolated RAG environment. No request controls the store, the
history, the approved base or the inclusion pointer. A pending proposal is invisible.
"""
from copy import copy
from pathlib import Path

from inputs import WORK, CODE, check, decisions, digest, live_epoch, read, read_attempts, sha, stamp
from municipal_research import permit
from municipal_research.stories import sources
import resident_delivery as delivery
import resident_dispatch as dispatch
import resident_intake as intake
import resident_state as state


def remains_current(recorded,included,current):
    """Reviewed catalogue edits can preserve the same checked page and grant."""
    if not recorded or not current or not current['reader']:
        return False
    if recorded==current:
        return True
    return (included==current and
            {k:v for k,v in recorded.items() if k!='classification'}==
            {k:v for k,v in current.items() if k!='classification'})


def _revalidate(ledgers, epoch, edition, project, rows):
    """An unrelated Collection commit must not invalidate an entire RAG build."""
    for _ in read_attempts():
        now=live_epoch(ledgers)
        if now==epoch:
            return epoch
        check(dispatch.jobs.latest()==edition,'The Reader scan changed')
        candidate=project()
        if live_epoch(ledgers)==now:
            check(candidate==rows,'Source access or evidence changed')
            return now
    raise ValueError('Could not verify stable source rights')


def additions(history, home, *, lookup=False):
    import research_evidence_auto as auto
    watched={}
    screened=[]
    def watch(path,*,private=True):
        current=stamp(permit.private(path) if private else path)
        check(watched.setdefault(path,current)==current,"Evidence changed while opening the edition")
        return path
    pointer=read(watch(home/'current.json'))
    key,base=intake.current(home)
    watch(home/'editions'/(key+'.json'))
    check(base['mode']=='local' and pointer['edition']==key,'Wrong private edition')
    ledgers=[decisions.CORPUS,WORK/'updates.sqlite3']
    epoch=live_epoch(ledgers)
    scan,parent=dispatch.jobs.latest()
    holds=dispatch.jobs.text_holds()
    release=parent/'release.json'
    watched[release]=stamp(release)
    def project():
        return _project(history,home,current,base,scan,parent,watch,holds,lookup=lookup) if current else {}

    def guard():
        nonlocal epoch
        history.guard()
        now=_revalidate(ledgers,epoch,(scan,parent),project,rows)
        if now!=epoch:
            history.guard()
            epoch=now
        check(all(not p.is_symlink() and stamp(p)==s for p,s in watched.items()) and
              not any(p.exists() or p.is_symlink() for p in screened) and
              holds==dispatch.jobs.text_holds(),'Reopen the changed Reader and evidence')
    current=[]
    rows={}
    if not base.get('research'):
        check('knowledge' not in pointer,'Missing resident studies')
        guard()
        return key,{},guard
    # Watch each signed predecessor, even if it contributes no currently visible facts.
    for record in base['research']:
        ref=record['case']
        proposal=read(watch(home/'proposals'/(ref+'.json')))
        screened.append(home/'screened'/(ref+'.json'))
        for field in ('base','target','scope'):
            check(len(proposal[field])==64 and all(c in '0123456789abcdef' for c in proposal[field]),
                  'Invalid predecessor')
            watch(home/('observations' if field=='scope' else 'editions')/(proposal[field]+'.json'))
        watch(home/'deliveries'/(proposal['target']+'.json'))
        job=dispatch.folder(home,ref)
        for rel in ('intake.json','review/replay.json','case/research.sqlite3','case/desk.json',
                    'case/snapshot.json','case/permissions.json'):
            watch(job/rel)
    studies=[]
    check(delivery.verify(home,key,studies=studies)==pointer.get('knowledge'),
          'Missing or superseded knowledge approval')
    packet=home/'views'/pointer['view']
    info=state.verify_packet(permit.private(packet),packet.name)
    body=info['body']
    check(body['review']['edition']==key and body['code']==CODE and not body['review']['publication']
          and body['review']['reader']==base['archive']['parent']==sha(parent/'release.json')
          ==history.export.manifest['parent'],'Reader and research versions differ')
    watch(packet/'receipt.json')
    watch(packet/state.export.DB)
    watch(home/'editions'/(key+'.json'))
    versions={q['id']:(v['review'],v['revision']) for q in intake.follow.all_questions(body['data']).values()
              for v in q['versions'][-1:]}
    # Re-examining a PDF alone does not retract all prior pages. Suppress stale
    # answers by reviewed revision and stale passages by the exact source grant.
    current=auto.active(studies,versions,{r['case']:[] for r in base['research']},
                        reader=base['archive']['parent'])
    rows=project()
    guard()
    return key,rows,guard


def indexed_original(history,ref,path):
    """Verify native text separately indexed from an otherwise metadata-only PDF."""
    import json
    import pymupdf
    from source_passages import compact
    doc,h,n=ref['doc'],ref['sha'],ref['page']
    row=history.index.catalog.rows[doc]
    if (row.get('media_type')!='application/pdf' or row.get('sha256')!=h or
            row.get('retrieval_status')!='metadata_only' or type(n) is not int or n<1):
        return False
    # History.bind already joins export IDs to the current research index. Require
    # the indexed body itself on the exact physical page, never an OCR or title hit.
    texts=[]
    for raw,title,body in history.export.db.execute("""
        select e.payload,i.title,i.body from entries e join items i
          on e.id=i.id and e.kind=i.kind
        where e.kind='source' and json_extract(e.uses,'$.index')=1
          and json_extract(e.uses,'$.evidence')=1 and json_extract(e.payload,'$.locator.doc')=?
        """,(doc,)):
        entry=json.loads(raw)
        if (entry['locator']==dict(doc=doc,sha=h,pages=[n],unit='original',web=False)
                and body.strip() and entry['content']==digest([title,body])):
            texts.append(body)
    if not texts:
        return False
    with pymupdf.open(path) as pdf:
        if n>len(pdf):
            return False
        text=compact(pdf[n-1].get_text())
        return all(fragment in text for fragment in texts)


def _project(history,home,current,base,scan,parent,watch,holds,*,lookup=False):
    from continuing_evidence import page_grants
    import research_evidence_auto as auto
    import atomic_evidence as ae
    from updates import research_evidence as producer
    seen,number,folder=intake.observe(base)
    check((number,folder)==(scan,parent),'Catalogue moved while opening knowledge')
    bank=permit.private(Path(dispatch.bank()['bank']))
    rights=read(watch(bank/'permissions.json'))
    snap=read(watch(bank/'snapshot.json'))
    live=sources.available()
    levels={}
    for study in current:
        b=study['binding']
        job=dispatch.folder(home,b['case'])
        req=read(watch(job/'intake.json'))
        original=read(watch(job/'case/permissions.json'))
        locations,bound=producer._locations([study])
        valid={}
        registered=req['observations']|req['references']
        for h,grant_id in bound.items():
            row=seen['archive']['rows'].get(h)
            grant=original.get(h)
            if (not row or not row['reader'] or h in seen['denied'] or h in holds
                    or not remains_current(registered.get(h),base['archive']['rows'].get(h),row)
                    or not grant or digest(grant)!=grant_id
                    or grant['city']!=CODE or grant.get('withdrawn') or grant.get('pages')
                    or not all(grant['uses'].get(u) is True for u in ('research','inspect','model'))
                    or grant['uses'].get('publication') is not False
                    or grant['owner']!=row['owner'] or grant['file']!=row['file']):
                continue
            if h in req.get('collection',{}):
                from collection_bridge import receipts
                # A job-specific enrollment is not a permanent research grant.
                current_receipt=receipts(parent,scan,seen['archive'],[h]).get(h)
                if not current_receipt or any(current_receipt[k]!=v for k,v in req['collection'][h].items()
                                              if k!='observed'):
                    continue
            elif (rights.get(h)!=grant or snap['objects'].get(h,{}).get('grant')!=grant_id):
                continue
            path=Path(live[h]['path'])
            check(path.resolve()==path,'Untrusted original path')
            watch(path,private=False)
            if digest(live[h])==grant['owner'] and sha(path)==h:
                valid[h]=grant_id
        access,files=page_grants(history,locations,seen['archive'],valid,linked_pdf=indexed_original)
        for path,s in files.values():
            check(stamp(watch(path,private=False))==s,'Changed physical source')
        for token,item in locations.items():
            loc=item['payload']['locator']
            p=(loc['doc'],loc['page'])
            grant=access.get(loc['sha'],{})
            levels[token]=(2 if p in grant.get('admitted_pages',()) else
                           1 if p in grant.get('reviewed_pages',()) else 0)
    rows,_=auto.project(current,levels,lookup=lookup)
    ae.directory(rows)
    return rows


def _edition(history,key,rows,validate,*,lookup=False,base=None):
    import atomic_evidence as ae
    check(not lookup or base is None,'Keep model and reviewed-only views separate')
    class Edition(ae.Automatic):
        def __init__(self):
            self.mode='lookup' if lookup else 'local'
            self._history=history
            self._rows=dict(base._rows) if base else {}
            for name,row in rows.items():
                check(self._rows.setdefault(name,row)==row,'Conflicting evidence revisions')
            identity=[self.mode,key,base.pin if base else None,self.inventory()]
            if getattr(history,'resident_projection',None) is not None:
                identity.append(history.export.manifest['index'])
            self.pin=digest(identity)
        def guard(self):
            if base:
                base.guard()
            validate()
        def checkpoint(self):
            status=base.checkpoint() if base else 'current'
            validate()
            return status
    return Edition()


def reviewed_lookup(history,home=intake.HOME):
    """Exact properties only. Never attach this view to Research or a model."""
    import atomic_search
    atomic_search.producer('atomic-auto')
    return _edition(history,*additions(history,home,lookup=True),lookup=True)


def labels(view):
    from atomic_search import display_allowed
    return {k:f['subject']+' · '+f['property'] for k,f in view.groups()['facts'].items()
            if f['property'] and display_allowed(f['subject']+' · '+f['property'])}


def reviewed_exact(view,names,query):
    from atomic_search import display_allowed
    from inputs import encode
    view.guard()
    keys=[k for k,v in names.items() if v==query]
    if len(keys)!=1:
        return dict(status='ambiguous' if keys else 'no_exact_match')
    item=view.fact(keys[0])
    check(item['mode']=='lookup' and item['citations'] and not item['external_model']
          and not item['publication'] and not item['quotations'],'Unbound reviewed property')
    view.guard()
    if not display_allowed(encode(item['meaning'])):
        return dict(status='unavailable')
    return dict(status='reviewed_lookup',result=item)


def attach(history, *, cache=None, home=intake.HOME, baseline=True):
    """Rebuild route membership from current grants. Reuse only exact cache inputs."""
    import atomic_search
    import research_packages
    atomic_search.producer('atomic-auto')
    base=None
    if baseline:
        import attach_full
        base=attach_full.full.View(attach_full.ROOT,attach_full.PIN,history)
    key,rows,validate=additions(history,home)
    view=_edition(history,key,rows,validate,base=base)
    packages=research_packages.Research(view,view.pin,history)
    for name,row in packages.rows.items():
        if row['kind']=='checked-passage' and row['payload'].get('locator_only'):
            packages.routes.pop(name,None)
    if cache is not None:
        check(cache.parent==home/'cache' and cache.parent==permit.private(cache.parent),
              'Expected a private resident cache')
        packages.index(cache)
    scoped=copy(history)
    scoped.research=packages
    scoped.guard=packages.guard
    return atomic_search.Prepared(scoped)


def main():
    import argparse
    from contextlib import nullcontext
    from inputs import CITY, encode
    from resident_history import current
    from lookup import exact
    from search import saved
    parser=argparse.ArgumentParser(description='Private Katzrin research, current included edition only')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--list',action='store_true')
    mode.add_argument('--exact',nargs='+',metavar='SUBJECT · PROPERTY')
    mode.add_argument('--ask',nargs='+',metavar='QUESTION')
    mode.add_argument('--index',action='store_true')
    args=parser.parse_args()
    indexed=args.ask or args.index
    cache=state.private_folder(intake.HOME/'cache')/'resident.offline.sqlite3' if indexed else None
    with current() as history, (saved.offline() if indexed else nullcontext()):
        engine=attach(history,cache=cache)
        if args.list or args.exact:
            reviewed=reviewed_lookup(history)
            names=labels(reviewed)
            available={k:engine.facts[k]['subject']+' · '+engine.facts[k]['property']
                       for k in engine.eligible(None)}
            merged=available|names
            def lookup(q):
                if sum(v==q for v in merged.values())>1:
                    return dict(status='ambiguous')
                if q in available.values():
                    return exact(engine,q)
                return reviewed_exact(reviewed,names,q)
            result=sorted(merged.values()) if args.list else [lookup(q) for q in args.exact]
            reviewed.guard()
        elif args.ask:
            result=[engine.answer(dict(query=q,municipality=CITY,scope='city'),{}) for q in args.ask]
        else:
            result=engine.research.stats
        version=engine.view.pin if indexed else digest([engine.view.pin,reviewed.pin])
        output=encode(dict(version=version,results=result,publication=False))
        if not indexed:
            reviewed.guard()
        engine.guard()
    print(output)


if __name__=='__main__':
    main()
