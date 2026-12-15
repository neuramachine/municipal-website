"""Private, per-release job. The production runtime never imports the Desk."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo

SITE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SITE),str(SITE/'deployment/macos'),str(SITE.parent)]
from official_web import check, digest, encoded, verified_object, version
from refresh_official import Desk, publish, save, now

def read(path):
    return json.loads(path.read_bytes())

def week():
    return datetime.now(ZoneInfo('Asia/Jerusalem')).strftime('%G-W%V')

def baseline(config):
    from manage import source_package
    base,data=source_package(Path(config['package']))
    with urlopen(Request(config['gateway'],method='HEAD'),timeout=8) as response:
        check(response.status==200 and response.headers.get('X-Municipal-Edition')==data['snapshot'],
              'Live snapshot differs. Select the matching retained release.')
    receipts=[json.loads(line) for line in Path(config['receipt']).read_text().splitlines()
              if line.startswith('{"ready": true,')]
    check(any(r.get('snapshot')==data['snapshot'] and r['commit']==data['commit']
          and not r['verification_only'] and r['research_index_sha256']==data['files']['resident/research.sqlite3']
          for r in receipts),'No matching installed Ready receipt')
    return base,data

def remaining(plan,runs):
    done={row['url'] for batch in runs[plan['start']:] for row in batch['items']
          if row['status']!='deferred'}
    return [u for u in plan['urls'] if u not in done]

def seed(d,origin):
    # Never copy an old edition pointer. Recheck every receipt against its
    # original capture, the target municipality and the current registry.
    from refresh_official import route
    import ledger as L
    with L.exclusive(origin.parent/'operation.lock'):
        original=read(origin/'queue.json')
        staged=d.root.parent/'seed'
        if staged.exists():
            shutil.rmtree(staged)
        staged.mkdir()
        for r in original['history']:
            check(r['city']==d.city and route(r['url'],d.hosts) and route(r['final_url'],d.hosts),
                  'Origin is outside the edition authority')
            src=verified_object(origin,r['sha'])
            save(staged/'objects'/src.name,src.read_bytes())
            if r['change']!='decoration':
                check(len(r['key'])==64 and r['key'].isalnum(),'Invalid review ID')
                name=r['key']+'.json'
                save(staged/'candidates'/name,(origin/'candidates'/name).read_bytes())
            proof=original['reviews'].get(r['key'])
            if proof and proof['sha']==r['sha']:
                version(staged,r,proof)
                check(r['sha'] not in d.base_hashes and d.alias(r['url']) not in d.aliases,
                      'An imported addition overlaps the target catalogue. Reconcile the sources first.')
        # Retain the provenance of the seed and its checks. Ignore stale
        # delivery state for URLs where the underlying edition has changed.
        if original['signature']!=d.signature:
            for url in list(original['routes']):
                if d.alias(url) in d.aliases:
                    del original['routes'][url]
            original['history']=[r for r in original['history'] if r['url'] in original['routes']]
            original['seed_signature']=original['signature']
            original['signature']=d.signature
        save(staged/'queue.json',original)
        staged.rename(d.root)

def collect(work,config,limit):
    import ledger as L
    from refresh_official import route
    base,manifest=baseline(config)
    period=week()
    run=work/period
    run.mkdir(exist_ok=True)
    edition=base/'site/resident'
    opts=SimpleNamespace(state=work/'state',city=None,edition=edition,research=edition/'research.sqlite3',
                         limit=limit,url=[],retry=False,saved=False,delay=2,index_hours=168,page_hours=168,
                         intervals={},reviews=None,action='publish',base=False)
    opts.state.mkdir(exist_ok=True)
    with L.exclusive(opts.state/'operation.lock'):
        d=Desk(opts)
        if not d.file.exists():
            seed(d,Path(config['approved'])/d.city)
            d=Desk(opts)
        planfile=run/'plan.json'
        if not planfile.exists():
            # Freeze the exact batch before the first GET. All retries use this list.
            publish(d)
            prior=L.read(d.root/'current.json')['active']
            path=work/(period+'-urls.json')
            opts.url=read(path) if path.exists() else []
            links=d.schedule()
            if opts.url:
                check(set(opts.url)==set(links),'Only due, registered or discovered public pages may be selected')
            save(planfile,dict(week=period,started=now(),release=manifest['release'],snapshot=manifest['snapshot'],
                 city=d.city,start=len(d.queue['runs']),history=len(d.queue['history']),prior=prior,urls=links,
                 routes=len(d.routes),base=manifest['commit'],limit=limit))
        plan=read(planfile)
        check(plan['snapshot']==manifest['snapshot'] and plan['base']==manifest['commit'],'Release changed during preparation')
        opts.url=remaining(plan,d.queue['runs'])
        opts.limit=plan['limit']
        if opts.url:
            with L.exclusive('.worker.lock'):
                d.run()
        check(not remaining(plan,d.queue['runs']),'Deferred requests remain. Resume after the publisher recovers.')
        # New approvals enter only via the independent review receipt format.
        review=run/'approvals.json'
        if review.exists():
            opts.reviews=review
        publish(d)
        pending={}
        for r in d.queue['history'][plan['history']:]:
            if r['change'] in ('new','changed') and r['key'] not in d.queue['reviews']:
                pending[r['key']]=dict(owner=d.city,url=r['url'],final=r['final_url'],sha=r['sha'],
                    original=str(verified_object(d.root,r['sha'])))
        save(run/'pending.json',pending)
        save(run/'collection.json',dict(pending=len(pending),runs=d.queue['runs'][plan['start']:],
             discoveries=sorted(u for u,r in d.routes.items() if r['origin'] in plan['urls']),
             latest=read(d.root/'current.json')['active'],finished=now()))
        print('Weekly review queue',len(pending),run/'pending.json')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('workspace',type=Path)
    parser.add_argument('--week',default=week())
    parser.add_argument('--limit',type=int,default=10,choices=range(1,31))
    args=parser.parse_args()
    os.umask(0o077)
    work=args.workspace.resolve()
    cfg=read(work/'config.json')
    sys.path.insert(0,cfg['desk'])
    import ledger
    check(args.week==week(),'Wrong release week')
    collect(work,cfg,args.limit)
