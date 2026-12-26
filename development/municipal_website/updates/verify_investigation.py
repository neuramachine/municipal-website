"""Run the frozen synthetic transport exercise or reopen its sealed previews. Never an inference launcher."""
import argparse
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from inputs import WORK,CITY,check,digest,read,encode
import research_editions as ed
import research_preview
from cedar import research_knowledge as cedar
from municipal_research import ledger,coordinator,evidence,contracts
from municipal_research.fixtures import transit
from municipal_research.cedar import scenario

BASE=WORK/'phase6b1'
FOLDER=BASE/'inputs'

def parent(root):
    # Materialize the unrelated, previously reviewed synthetic website only after source review.
    with TemporaryDirectory() as d:
        p=Path(d)/'parent'
        s,_=scenario.seed(p)
        timeline,presentation=cedar.website(s['objects'],None)
        timeline['issues'].append(dict(id='transit',city=CITY,title='הסעות קהילתיות · תרגול',place='',
            why='',affected='',gap='',status='מידע ממסמכים',council_questions=[],history_stages=[]))
        x=s['objects']['minutes']
        h=x['sha']
        shutil.copyfile(p/(h+'.pdf'),root/(h+'.pdf'))
    grant=dict(city=4100,revision=1,uses=dict(inspect=True,display=True,include=True))
    x.update(grant=digest(grant),rights=grant['uses'])
    grants=read(root/'permissions.json')
    grants[h]=grant
    (root/'permissions.json').write_text(encode(grants))
    (root/'website.json').write_text(encode(dict(timeline=timeline,presentation=presentation,
                    placements={'047/23':'transit'},retained={h:x})))
    (root/'.exercise').write_text('synthetic')

def project(root,rev):
    with ledger.db(root) as c:
        binding=ed.bindings(c,root,rev)[0]
    ed.approve(root,rev,binding,'editorial')
    ed.approve(root,rev,binding,'include')
    return ed.build(root,rev)

def run(root):
    s,addition=transit.seed(root,FOLDER)
    ledger.initialize(root)
    result={}
    rev=None
    for mode in 'AB':
        if mode=='B':
            s['objects']['extension']=addition
        ledger.observe(root,s)
        job=ledger.plan(root,transit.OBJECTIVE,mode,rev)
        provider=transit.Provider(FOLDER)
        revision=coordinator.run(root,job,simulation=provider)
        check(revision,'No reviewed result')
        with ledger.db(root) as c:
            data=ledger.seal(c,revision)
            data['judgments']={k:json.loads(v) for k,v in c.execute('select field,data from findings where job=?',(job,))}
        if not rev:
            parent(root)
        count=len(provider.seen)
        check(job==ledger.plan(root,transit.OBJECTIVE,mode,rev)
              and revision==coordinator.run(root,job,simulation=provider) and len(provider.seen)==count,'Replay')
        rev=revision
        key=project(root,rev)
        question=next(q for q in read(root/key/'timeline.json')['questions'] if q['issue']=='transit')
        retained=read(root/'website.json')['timeline']
        t=read(root/key/'timeline.json')
        check(retained['records']==t['records'] and retained['questions'][0]==t['questions'][0] and
              retained['events']['vote']==t['events']['vote'],'Changed unrelated content')
        with ledger.db(root) as c:
            manifest=json.loads(c.execute('select files from editions where id=?',(key,)).fetchone()[0])
        report=root/(mode+'.json')
        report.write_text(json.dumps(dict(data,manifest=manifest,status=ledger.status(root,job)),ensure_ascii=False,indent=2))
        packet=root/(mode+'-retrieval.json')
        packet.write_text(json.dumps(ed.lookup(root,key,'047/23'),ensure_ascii=False,indent=2))
        result[mode]=dict(edition=key,revision=rev,job=job,question=question['id'],report=str(report),packet=str(packet),
                          turns=count,replay_turns=0,objects=len(data['objects']),holds=len(data['holds']),
                          provider=data['provider'],url='http://127.0.0.1:'+('32271' if mode=='A' else '32272')+
                          '/?question='+question['id']+'&layer=2')
    check(result['A']['question']==result['B']['question'],'Unstable intent')
    (root/'results.json').write_text(json.dumps(result,indent=2))
    return result

def serve(root,ports=(('A',32271),('B',32272))):
    result=read(root/'results.json')
    with ExitStack() as stack:
        for mode,port in ports:
            key=result[mode]['edition']
            with ledger.db(root) as c:
                ed.resolve(c,root,key,'display')
            handler=research_preview.handler(root,key,resolve=ed.resolve,original=evidence.original,page=evidence.page)
            server=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',port),handler))
            print(result[mode]['url'],key,flush=True)
            if mode!=ports[-1][0]:
                Thread(target=server.serve_forever,daemon=True).start()
            else:
                server.serve_forever()

if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['inputs','run','serve'])
    parser.add_argument('--example',default='transit')
    args=parser.parse_args()
    check(args.example.isalnum() and (BASE/args.example).resolve().parent==BASE,'Exercise folder required')
    if args.action=='inputs':
        FOLDER.mkdir()
        py=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3'
        subprocess.run([str(py),str(Path(transit.__file__).with_name('originals.py')),str(FOLDER)],check=True)
        transit.originals(FOLDER)
    elif args.action=='run':
        print(run(BASE/args.example))
    else:
        serve(BASE/args.example)
