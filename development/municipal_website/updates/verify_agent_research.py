"""Project a sealed, independently checked synthetic investigation. Serves no owner data."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from tempfile import TemporaryDirectory
from inputs import CITY,WORK,check,read,encode,digest,ro
# A later contract must never re-interpret the sealed proposal. Use exactly the recorded source
# modules for this private replay and verify every byte before importing them.
if __name__=='__main__':
    import sys
    from hashlib import sha256
    recorded=WORK/'phase6c2'
    package=recorded/'frozen/municipal_research'
    receipt=read(recorded/'started.json')
    from inputs import REFRESH
    hashes={Path(p).name:h for p,h in receipt['inputs'].items() if Path(p).parent==REFRESH/'municipal_research'}
    check(hashes and hashes=={p.name:sha256(p.read_bytes()).hexdigest() for p in package.glob('*.py')},'Frozen module drift')
    # These projection modules are also part of the original edition binding.
    prior=WORK/'phase6c3'/'prior'
    expected={'research_editions.py':'8a80e1457159bf1abda214658d1788b9fbd6f111c65e8934f5d46336a70e72af',
              'research_knowledge.py':'8fb146dbe4da327d51f9bdaf56802e15a96d577c24d546b3ecf9f279d6ae9e92',
              'research_targets.py':'2c7f6845381c45d2e0cd4eb1efd390bb2e3d7026d62dc0d6896242a199d9fd24'}
    check(expected=={p.name:sha256(p.read_bytes()).hexdigest() for p in prior.glob('*.py')},'Frozen projection drift')
    sys.path.insert(0,str(prior))
    sys.path.insert(0,str(package.parent))
    import municipal_research
    municipal_research.__path__=[str(package),str(REFRESH/'municipal_research')]
    from municipal_research import contracts
    check(contracts.CONTRACT==receipt['contract'],'Preview contract drift')
import research_editions as ed
import research_preview
from municipal_research import ledger,evidence,coordinator
import shutil
import sys
import json

BASE=WORK/'phase6c2'
ROOT=BASE/'private'

def parent():
    issues=[dict(id=k,city=CITY,title=title,place='',why='',affected='',gap='',status='הדגמה',
                 council_questions=[],history_stages=[]) for k,title in (
                 ('originals','מחקר מסמכים · תרגיל בדיוני'),('elsewhere','מידע נוסף · הדגמה'))]
    t=dict(cities=[dict(id=CITY,label='הדגמה')],issues=issues,records=[],events={},questions=[],
           menu_questions=[],links=[],web=[],source_copies={},source_formats={})
    # Build the city catalogue even when there are no council decisions. This is an
    # unlisted, non-decision exercise label, absent from records, evidence and routes.
    context=dict(id='private-exercise',municipality_id=CITY,subject='תרגיל בדיוני',date='',summary='',
                 evidence_ids=[],claim_ids=[],uncertainty_ids=[],is_protocol_decision=False)
    p=dict(municipalities=[dict(id=CITY,name='קצרין')],episodes=[context],evidence=[],meetings=[],claims=[],
           uncertainties=[],topic_graph=dict(nodes=[],assignments=[],scenarios=[]),
           hebrew_presentation=dict(municipalities={CITY:'הדגמה'},records={},topics={},statuses={}),resident_context_cities=[],resident_city_questions={},
           citizen_questions=[],resident_decision_context={},item_source_passages={},source_highlights={},
           research_mode={},question_subjects={},inactive_question_subjects={})
    return t,p

def build(root,rev):
    with ledger.db(root) as c:
        data=ledger.seal(c,rev)
    check(data['synthetic'] and not data['publication_eligible'],'Synthetic only')
    t,p=parent()
    graph=data['objects']
    base=dict(timeline=t,presentation=p,placements={x['subject']:'originals' for x in graph.values()},retained={})
    path=root/'website.json'
    if not path.exists():
        path.write_text(encode(base))
        (root/'.exercise').write_text('synthetic')
        (root/'before').mkdir()
        for name,value in [('timeline',t),('presentation',p)]:
            (root/'before'/(name+'.json')).write_text(encode(value))
    check(read(path)==base,'Different synthetic parent')
    with ledger.db(root) as c:
        binding=ed.bindings(c,root,rev)[0]
    # These are exercise-only gates. No human approval or publication.
    for action in ('editorial','include'):
        ed.approve(root,rev,binding,action)
    key=ed.build(root,rev)
    check(ed.build(root,rev)==key,'Edition replay drift')
    with ledger.db(root) as c:
        manifest=json.loads(c.execute('select files from editions where id=?',(key,)).fetchone()[0])
    settings=manifest['settings']
    site=read(root/key/'timeline.json')
    check(site['issues']==t['issues'] and site['records']==t['records'] and not settings['held']
          and not manifest['resident_scope_approved'] and not settings['generation'],'Changed base or eligibility')
    knowledge=root/key/'knowledge.sqlite3'
    with ro(knowledge) as db:
        import sqlite3
        db.row_factory=sqlite3.Row
        inputs=[dict(r) for r in db.execute('select * from vector_inputs')]
        edges=[dict(r) for r in db.execute('select * from knowledge_edges')]
        check(len(edges)==sum(x['kind']=='relation' for x in graph.values()),'Edge mismatch')
        check(inputs and settings['embedding_state']=='pending','Missing encoder inputs')
    packets={s:ed.lookup(root,key,s) for s in sorted({x['subject'] for x in graph.values() if x['kind']!='answer'})}
    hits={x['item']['id']:x for v in packets.values() for x in v['hits']}
    check(set(hits)==set(settings['objects']),'Lost reviewed fact')
    for ident,hit in hits.items():
        x=graph[ident]
        check(all(hit['item'][k]==x[k] for k in ('value','revision','support','stage','money','subject','target'))
            and {p['id'] for p in hit['originals']}==set(x['support']),'Changed fact or locator')
    questions={}
    for q in site['questions']:
        x=graph[settings['projected'][q['id']]]
        check(q['answer']==x['value'] and q['title']==x['title'] and x['claims']
              and {u for k in x['claims'] for u in hits[k]['item']['support']}==set(x['support'])
              and all(hits[k]['item']['revision']==r for k,r in x['claims'].items()),'Unpaired claim')
        original_pages={(p['sha'],p['physical']) for p in x['evidence']}
        check({(r['sha'],n) for r in q['parts'][0]['sources'] for n in r['pages']}==original_pages,'Citation drift')
        questions[q['id']]=dict(title=q['title'],answer=q['answer'],claims=x['claims'],originals=x['evidence'])
    check(questions and set(questions)==set(settings['projected']),'Unplaced answer')
    check(not ed.lookup(root,key,'__unknown__')['hits'],'Unexpected match')
    return dict(edition=key,revision=rev,questions=questions,knowledge=str(knowledge),packets=packets,
                encoder_inputs=inputs,edges=edges,settings=settings,originals_verified=True,unrelated_unchanged=True)

def rollback_checks(root,result):
    # Isolated copy. Revoking the sole proposal must also withdraw its retrieval pair.
    with TemporaryDirectory() as d:
        isolated=Path(d)/'case'
        shutil.copytree(root,isolated)
        key=result['edition']
        with ledger.db(isolated,True) as c:
            c.execute('delete from active')
        ed.rollback(isolated,key)
        subject=next(iter(result['packets']))
        check(ed.lookup(isolated,'active',subject)==result['packets'][subject],'Rollback drift')
        with ledger.db(isolated) as c:
            binding=ed.bindings(c,isolated,result['revision'])[0]
        ed.approve(isolated,result['revision'],binding,'revoke')
        for op in [lambda:ed.lookup(isolated,'active',subject),lambda:ed.rollback(isolated,key)]:
            try:
                op()
            except ValueError:
                continue
            raise ValueError('Revoked pair remained accessible')
    return dict(reselection=True,revocation=True,revoked_rollback_denied=True,environment='disposable copy')

def prepare():
    closed=read(BASE/'closed.json')
    audit=read(BASE/'evaluator'/'final.json')
    check(not closed['problem'] and closed['revision']==audit['revision'] and audit['private_preview']
          and audit['human_review'] is False,'Unverified proposal')
    rev=closed['revision']
    if not ROOT.exists():
        case=BASE/'case'
        ROOT.mkdir(mode=0o700)
        for name in ['research.sqlite3','permissions.json','inventory.json',*(p.name for p in case.glob('*.pdf'))]:
            shutil.copyfile(case/name,ROOT/name)
    check(coordinator.run(ROOT,closed['job'])==rev,'Changed research replay')
    result=build(ROOT,rev)
    result['controls']=rollback_checks(ROOT,result)
    for name in ['packets','encoder_inputs']:
        path=BASE/(name+'.json')
        path.write_text(json.dumps(result.pop(name),ensure_ascii=False,indent=2))
        result[name]=str(path)
    result['urls']={q:'http://127.0.0.1:32283/?question='+q+'&layer=2' for q in result['questions']}
    result['before']='http://127.0.0.1:32282/?layer=2'
    (BASE/'preview.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(result['urls'])

def private_dashboard(parent_handler,counts=None):
    """Same static Reader shell and assets. All document and presentation requests stay in the exercise."""
    from base64 import b64encode
    from hashlib import sha256
    import re
    from urllib.parse import urlsplit
    from inputs import SITE,PACKAGE
    from municipal_reader.reader_dashboard import archive_availability
    shell=(PACKAGE/'site/resident/dashboard.html').read_bytes()
    check(sha256(shell).hexdigest()=='1a63d6a719225814630b7613acdff06b20d654b8ae2b30ef4d136a5c99a7a5b2'
          and shell.count(b'id="decision-collection">null</script>')==1,'Unexpected dashboard template')
    extras=(b'<script defer src="/source-viewer.js"></script><link rel="stylesheet" href="/source-viewer.css">'
            b'<script defer src="/reader.js"></script><link rel="stylesheet" href="/reader.css">'
            b'<link rel="stylesheet" href="/desk.css">')
    body=archive_availability(shell).replace(b'</head>',extras+b'</head>',1)
    script,=re.findall(b'<script>(.*?)</script>',body,re.S)
    signature=b64encode(sha256(script.replace(b'\r\n',b'\n')).digest()).decode()
    policy=("default-src 'self'; script-src 'self' 'sha256-"+signature+"'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'self'; object-src 'none'; base-uri 'none'")
    class Private(parent_handler):
        def relay(self):
            path=urlsplit(self.path).path
            if path=='/municipality-menu.json':
                return self.json(dict(municipalities={CITY:dict(authority_code=4100,name_he='הדגמה')}))
            if path=='/municipalities/ask':
                return self.reply(200,body,'text/html; charset=utf-8',[('Content-Security-Policy',policy)])
            if path in ('/context-assets/protocol-map.js','/context-assets/protocol-map.css'):
                file=SITE.parent/'municipal_context_map/web'/Path(path).name
                return self.reply(200,file.read_bytes(),'text/javascript' if path.endswith('.js') else 'text/css')
            if path=='/govmap-focus.html':
                # No geographic services in the isolated exercise.
                return self.reply(204,b'','text/html')
            if path=='/context-api/context':
                return self.json(dict(municipalities=[],results=[]))
            if path=='/context-api/municipality-document-counts':
                return self.json(dict(total=len(self.objects),by_publisher={'municipal':len(self.objects)}))
            if path=='/context-api/corpus':
                from urllib.parse import parse_qs
                query=parse_qs(urlsplit(self.path).query)
                rows=[]
                for h,item in self.objects.items():
                    if query.get('q') or query.get('date_from') or query.get('date_to'):
                        continue
                    rows.append(dict(id=ed.knowledge.doc(h),title='מסמך תרגול · '+item['publisher_date'],
                                     format='PDF',text_pages=(counts or {}).get(h,(1,1))[0],pages=(counts or {}).get(h,(1,1))[1]))
                return self.json(dict(results=rows,total=len(rows),page=1,pages=1))
            if path=='/mark.svg':
                return self.reply(200,(SITE.parent/'municipal_reader/site/mark.svg').read_bytes(),'image/svg+xml')
            return super().relay()
    return Private

def serve():
    key=read(BASE/'preview.json')['edition']
    def resolve(c,root,side,*uses):
        if side=='before':
            t,p=parent()
            check(read(root/side/'timeline.json')==t and read(root/side/'presentation.json')==p,'Parent drift')
            return side,{}
        return ed.resolve(c,root,side,*uses)
    with ExitStack() as stack:
        for port,side in [(32282,'before'),(32283,key)]:
            handler=research_preview.handler(ROOT,side,resolve=resolve,original=evidence.original,page=evidence.page)
            server=stack.enter_context(ThreadingHTTPServer(('127.0.0.1',port),private_dashboard(handler)))
            if side=='before':
                Thread(target=server.serve_forever,daemon=True).start()
            else:
                server.serve_forever()

if __name__=='__main__':
    {'build':prepare,'serve':serve}[sys.argv[1]]()

