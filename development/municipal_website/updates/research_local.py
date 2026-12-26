"""Synthetic-only Website Updates entry point. Never import this module from an ordinary scan."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Thread,Lock
from urllib.parse import parse_qs,urlsplit
import re
from inputs import HERE, WORK, REFRESH, check, read, encode, digest, sha
from cedar import research_editions as editions
from cedar import research_knowledge as knowledge
from municipal_research.cedar import scenario,ledger,coordinator,contracts,evidence
sys.path.insert(0,str(HERE))
import server
import research_preview
import workflow

HOST='127.0.0.1'
BASE=WORK/'phase6b'
lock=Lock()

def version():
    paths=[*HERE.glob('research*.py'),HERE/'updates.js',HERE/'research.js',
           *(REFRESH/'municipal_research').rglob('*.py'),*(HERE/'cedar').glob('*.py')]
    return digest({str(p):sha(p) for p in paths})

def watch_transfers(root):
    # Explicit qualification fixtures only. No monitoring of the operating Desk.
    import desk_fixtures as desk
    for name in ('ordinary','recovery'):
        file=desk.fixtures()[name]
        source=desk.reference(file)['doc']
        run='ordinary/work' if name=='ordinary' else 'recovery/successor'
        ledger.watch_decisions(root,source+'@'+run,file,desk)

def observe_archive(root,snapshot,rows,grants):
    """Adapt selected inputs.observe rows to research. Catalogue access confers no research rights."""
    check(snapshot['synthetic'] is True,'Synthetic observations only')
    for doc,row in rows.items():
        h=row['sha']
        check(re.fullmatch('[0-9a-f]{64}',h),'Invalid source hash')
        file=root/(h+'.pdf')
        actual=sha(file) if file.is_file() and not file.is_symlink() else None
        allowed=grants.get((doc,h),{})
        meta=row['meta']
        old=snapshot['objects'].get(doc)
        check(not old or old['kind']=='source','Source collision')
        snapshot['objects'][doc]=dict(kind='source',sha=h,metadata=meta,
            role=meta.get('document_type'),date=meta.get('catalog_date'),
            historical=bool(row.get('historical')),terms=sorted(set(meta.get('source_topics',[]))),
            evidence=digest([row.get(k) for k in ('pages','reviews','passages')]),
            available=actual==row['actual']==h and not row.get('error'),
            withdrawn=bool(row['restricted']),grant=allowed.get('revision'),rights=allowed.get('uses',{}),
            grant_binding=digest(allowed))
    return ledger.scan(root,snapshot)

def setup(root):
    data,incoming=scenario.seed(root)
    meta=dict(incoming['metadata'],catalog_date=incoming['date'],document_type=incoming['role'],
              source_topics=incoming['terms'])
    row=dict(sha=incoming['sha'],actual=incoming['sha'],restricted=False,meta=meta,historical=True)
    (root/'arrival.json').write_text(encode(dict(audit=row)))
    (root/'permissions.json').write_text(encode(dict(revision=incoming['grant'],uses=incoming['rights'],
                                                     sha=incoming['sha'])))
    ledger.initialize(root)
    ledger.scan(root,data)
    editions.build(root,editions.BASE)
    watch_transfers(root)
    (root/'owner.key').write_text(secrets.token_urlsafe(32))
    (root/'contract.json').write_text(encode(dict(id=contracts.CONTRACT,roles=contracts.ROLES,
        rules=contracts.RULES,schema=contracts.SCHEMA,policy=contracts.POLICY,questions=contracts.QUESTIONS)))
    (root/'.synthetic').write_text('4100')

def action(root,name,revision=''):
    with ledger.db(root) as c:
        s=ledger.current(c)
        job=c.execute("select id from jobs where state in ('queued','paused','running') order by rowid limit 1").fetchone()
    if name=='check':
        watch_transfers(root)
    if name in ('arrival','check','withdraw'):
        if name=='arrival':
            check('audit' not in s['objects'],'Already arrived')
            rows=read(root/'arrival.json')
            check(workflow.observe_delta({},rows)=={'audit':'addition'},'Unexpected inventory')
            g=read(root/'permissions.json')
            return observe_archive(root,s,rows,{('audit',g['sha']):g})
        if name=='withdraw':
            s['objects']['audit'].update(withdrawn=True,grant=2)
        if name=='check' and 'audit' in s['objects'] and not s['objects']['audit'].get('withdrawn'):
            g=read(root/'permissions.json')
            return observe_archive(root,s,read(root/'arrival.json'),{('audit',g['sha']):g})
        return ledger.scan(root,s)
    if name=='run' and job:
        return coordinator.run(root,job[0],knowledge.bind)
    if name in ('editorial','include'):
        return editions.grant(root,revision,name)
    if name=='build' and revision!=editions.BASE:
        return editions.build(root,revision)
    if name=='rollback':
        return editions.rollback(root)
    raise ValueError('Unavailable operation')

def state(root,port,loaded,owner):
    with ledger.db(root) as c:
        def rows(q):
            return [dict(r) for r in c.execute(q)]
        active=c.execute('select id from active').fetchone()[0]
        data=ledger.current(c)['objects']
        present='audit' in data
        withdrawn=present and data['audit'].get('withdrawn',False)
        jobs=rows('select * from jobs order by rowid')
        for j in jobs:
            j['scope']=json.loads(j['scope'])
        turns=rows('select seq,packet,state,result from turns order by rowid')
        findings=[]
        rev=None
        previews={}
        for side,num in [('retained',1),('candidate',2),('active',0)]:
            try:
                key,_=editions.resolve(c,root,side,'inspect','display')
                if num:
                    previews[side]=dict(edition=key,url=f'http://{HOST}:{port+num}/?question=library-status&layer=2')
                else:
                    previews[side]=key
            except (ValueError,OSError):
                pass
        readable=False
        try:
            editions.permissions(root,data,'inspect','research','model')
            readable=True
        except (ValueError,OSError):
            pass
        for t in turns:
            p=json.loads(t.pop('packet'))
            result=json.loads(t.pop('result') or '{}')
            t.update(role=p['role'],phase=p['phase'],request=result.get('action'),query=result.get('query') if readable else '',
                     assignment=p['assignment'],why=result.get('reason') if readable else '')
        if readable and jobs and jobs[-1]['state']=='proposed':
            row=c.execute('select * from revisions where job=?',(jobs[-1]['id'],)).fetchone()
            if row:
                rev,objects=editions.reviewed(c,row['id'])
                rev.update(id=row['id'],grants=[r[0] for r in c.execute('select action from grants where revision=?',(row['id'],))])
                for field,raw in c.execute('select field,data from findings where job=?',(row['job'],)):
                    findings.append(dict(field=field,**json.loads(raw)))
        name='Withdrawn' if withdrawn else 'Paired preview' if 'candidate' in previews else 'Review complete' if rev else (
            jobs[-1]['state'] if jobs else 'Retained edition')
        private=sum(len(json.loads(x[0])) for x in c.execute('select bindings from desk'))
        info=dict(private=private,version=loaded,owner=owner,jobs=jobs,turns=turns,findings=findings,present=present,
            withdrawn=withdrawn,rev=rev,previews=previews,active=active,stage=name,before=data['question']['answer'],
            question=data['question']['title'],history=rows('select at,stage from history order by rowid desc limit 20'))
        return dict(research=info,message=name,result=dict(checked='2025-01-01',delta={},items=[],holds=[]),
                    busy=False,error='')

def control(root,port,loaded):
    class Control(server.Control):
        def log_message(self,*args):
            pass

        def do_GET(self):
            if not self.scoped() or self.headers.get('Sec-Fetch-Site')=='cross-site':
                return self.send_error(403)
            if self.path=='/':
                html=server.STATIC['/'].read_text().replace('<script defer src="/updates.js">',
                    '<script defer src="/research.js"></script><script defer src="/updates.js">')
                return self.send(html.encode(),server.MIME['.html'])
            if self.path in server.STATIC:
                return super().do_GET()
            try:
                url=urlsplit(self.path)
                if self.path=='/research.js':
                    return self.send((HERE/'research.js').read_bytes(),server.MIME['.js'])
                if self.path=='/state':
                    return self.send(encode(state(root,port,loaded,self.owner())).encode())
                if url.path=='/evidence':
                    q=parse_qs(url.query)
                    with ledger.db(root) as c:
                        src=ledger.current(c)['objects'][q['source'][0]]
                        raw=evidence.original(root,src,'inspect')
                        return self.send(evidence.page(raw,int(q['page'][0]))[1],'image/png')
                if url.path=='/lookup':
                    q=parse_qs(url.query)
                    res=editions.lookup(root,q['side'][0],q['q'][0],subject=q.get('subject',['approval'])[0],
                                        field=q.get('field',['bundle'])[0])
                    return self.send(encode(res).encode())
            except (ValueError,KeyError,IndexError,OSError):
                return self.send(b'{}',code=409)
            self.send_error(404)

        def do_POST(self):
            if (not self.scoped() or self.headers.get('Origin')!=server.ORIGIN or
                    self.headers.get('X-Updates')!='local' or not self.owner() or
                    self.path not in ('/check','/exercise')):
                return self.send_error(403)
            try:
                with lock:
                    check(loaded==version(),'Restart required')
                    size=int(self.headers.get('Content-Length','0'))
                    check(0<=size<1024,'Invalid request')
                    body=json.loads(self.rfile.read(size)) if size else {}
                    action(root,'check' if self.path=='/check' else body['action'],body.get('revision',''))
                self.send(b'{}',code=200)
            except Exception as e:
                self.send(encode(dict(error=str(e))).encode(),code=409)
    return Control

def main():
    os.umask(0o077)
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--workspace',default='local')
    cli.add_argument('--port',type=int,choices=[32260,32270],default=32260)
    args=cli.parse_args()
    check(re.fullmatch('(local|verify[0-9]+)',args.workspace),'Unknown fixture')
    root=BASE/args.workspace
    check(root.resolve()==root,'Unsafe workspace')
    if not root.exists():
        setup(root)
    check((root/'.synthetic').read_text()=='4100','Synthetic workspace required')
    server.OWNER_KEY=(root/'owner.key').read_text()
    server.ORIGIN=f'http://{HOST}:{args.port}'
    loaded=version()
    with ExitStack() as stack:
        for offset,side in [(1,'retained'),(2,'candidate')]:
            http=stack.enter_context(ThreadingHTTPServer((HOST,args.port+offset),research_preview.handler(root,side)))
            Thread(target=http.serve_forever,daemon=True).start()
        app=stack.enter_context(ThreadingHTTPServer((HOST,args.port),control(root,args.port,loaded)))
        print('Synthetic Website Updates',server.ORIGIN,root,loaded,flush=True)
        app.serve_forever()

if __name__=='__main__':
    main()
