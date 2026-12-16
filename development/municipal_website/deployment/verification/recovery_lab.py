import sys, os, tempfile, json, time, subprocess, sqlite3, secrets, shutil
from pathlib import Path
from contextlib import closing
from playwright.sync_api import sync_playwright
# Use the existing deployment backup tool and the packaged account schema.
out, candidate, legacy, runtime = map(Path,sys.argv[1:5])
pins={candidate:sys.argv[5],legacy:sys.argv[6]}
d=Path(__file__).resolve().parent.parent
reg=d.parents[1]/'municipal_reader/verification/regression'
backup=Path(os.environ['B'])/'municipal-website/development/municipal_website/deployment/verification'
sys.path[:0]=list(map(str,[d/'verification',backup,candidate/'site/development/municipal_website/deployment/macos',reg]))
import account_copy, accounts, handoff, run as lab, g1
if not __debug__:
    sys.exit('Assertions required')
cfg=lab.load(runtime)
results={}
def record(name,value=True):
    results[name]=value
    print(name,value,flush=True)
    (out/'recovery.json').write_text(json.dumps(results,indent=2))
def dbhash(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        return g1.digest('\n'.join(db.iterdump()).encode())
def reject(action,reason):
    try: action()
    except (sqlite3.DatabaseError,FileExistsError,ValueError) as exc:
        assert reason in str(exc),str(exc)
        return
    raise AssertionError('Damage not rejected')
with tempfile.TemporaryDirectory(dir='/private/tmp',prefix='reader-recovery-') as t, sync_playwright() as pw:
    root=Path(t)
    port=lab.isolated_ports()
    url=f'http://127.0.0.1:{port+3}'
    record('available_GiB',handoff.capacity()//1024**3)
    fixture=root/'serve.py'
    # Permit pre-existing private state for recovery. No changes to either payload.
    src=(reg/'serve.py').read_text()
    assert src.count('(root/name).mkdir()')==1
    fixture.write_text(src.replace('(root/name).mkdir()',"(root/name).mkdir(exist_ok=name=='state')"))
    models=root/'models'
    models.mkdir()
    for name in ('blobs','manifests'):lab.copy_private((Path(cfg['models'])/name).resolve(),models/name)
    lab.save(root/'config.json',dict(models=str(models),key=cfg['key']))
    user=accounts.Accounts(root/'state/accounts',email_only=True)
    token=secrets.token_hex(32)
    password=secrets.token_urlsafe(24)
    email='recovery@example.invalid'
    with closing(user.db()) as db,db:
        fields=user.password(db,'register',dict(email=email,password=password))
        db.execute('insert into users(identity,email,salt,password) values(?,?,?,?)',fields)
        db.execute("insert into users(identity,email) values('google:fixture','stub@example.invalid')")
        db.execute("insert into memberships values(1,'paid')")
        db.execute("insert into memberships values(2,'requested')")
        later=int(time.time())+3600
        db.execute("insert into sessions values(?,1,?)",(accounts.digest(token),later))
        accounts.membership.key_for(db,token,True,time.time())
        db.execute("insert into usage(subject,feature,expires) values('user:1','ai_search',?)",(later,))
    pristine=dbhash(user.path)
    backup=root/'safe.sqlite3'
    assert account_copy.checked_copy(user.path,backup)==lab.digest(backup)
    assert dbhash(backup)==pristine
    reject(lambda:account_copy.checked_copy(user.path,backup),'fresh destination')
    record('verified_non_overwriting_sqlite_backup')
    bad,identity=lab.stage(candidate,root,False)
    assert identity['manifest_sha256']==pins[candidate]
    for item in ('development/municipal_website/deployment/macos/resident_server.py','resident/corpus.sqlite3'):
        changed=bad/'site'/item
        with changed.open('r+b') as f:f.write(b'bad')
        reject(lambda:g1.check_package(bad,proposal=True),'inventory differs')
        shutil.copyfile(candidate/'site'/item,changed)
        record('rejected '+item)
    marker=models/'manifests/registry.ollama.ai/library/bge-m3/latest'
    marker.write_bytes(b'bad')
    command=[sys.executable,'-I','-B',str(fixture),str(root),str(port)]
    failed=subprocess.run(command,timeout=90,capture_output=True)
    assert failed.returncode!=0 and b'installed manifest for bge-m3:latest differs' in failed.stderr,failed.stderr[-300:]
    assert not (root/'run/ready.json').exists() and not any(lab.listening(i) for i in range(port,port+5))
    record('bad_model_startup_blocked_before_ready')
    shutil.copyfile(Path(cfg['models'])/marker.relative_to(models),marker)
    record('verified_restored_models',g1.model_inventory(models))
    user.path.write_bytes(b'corrupt disposable accounts')
    reject(lambda:account_copy.checked_copy(user.path,root/'invalid.sqlite3'),'not a database')
    user.path.rename(root/'quarantined.sqlite3')
    account_copy.checked_copy(backup,user.path)
    assert dbhash(user.path)==pristine
    record('all_sqlite_rows_restored')
    browser=pw.chromium.launch()
    context=browser.new_context()
    context.add_cookies([dict(name='municipal_local_sid',value=token,url=url)])
    page=context.new_page()
    page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(url+'/') else route.abort())
    for label,package in [('previous_backend',legacy),('restored_candidate',candidate)]:
        for name in ('releases','run','home','logs'):shutil.rmtree(root/name)
        copy,ident=lab.stage(package,root,False)
        assert ident['manifest_sha256']==pins[package]
        data=lab.load(copy/'release.json')
        assert g1.check_package(copy,proposal=True)[1]['snapshot']==data['snapshot']
        handoff.capacity()
        with (root/'log').open('w') as stream:
            proc=subprocess.Popen(command,stdout=stream,stderr=stream)
        try:
            for _ in range(300):
                if (root/'run/ready.json').exists():break
                assert proc.poll() is None,(root/'log').read_text()[-400:]
                time.sleep(.5)
            ready=lab.load(root/'run/ready.json')
            assert ready['verification_only'] and ready['ready'] and ready['models']==g1.MODELS
            assert all(ident[k]==ready[k] for k in ('commit','snapshot'))
            for route,file in [('/api/presentation','presentation.json'),('/progress-timeline/reviewed.json','timeline.json')]:
                resp=context.request.get(url+route,timeout=30000)
                assert resp.status==200 and g1.digest(resp.body())==data['files']['resident/'+file],(route,resp.status)
            session=context.request.get(url+'/_account/session').json()
            assert session['email']==email and session['tier']=='paid' and session['search']==dict(limit=100,remaining=99)
            assert page.goto(url+'/progress-timeline/',wait_until='domcontentloaded').status==200
            saved=page.evaluate("""async set => {
              const path=performance.getEntriesByType('resource').find(x=>x.name.includes('/question-header.js'))?.name || '/progress-timeline/question-header.js';
              const store=(await import(path)).subscriptions('municipality-katzrin');
              if(set)store.save('test-follow','1');
              return store.has('test-follow')&&!store.changed('test-follow','1')
            }""",package==legacy)
            assert saved
            record(label,dict(**ident,ready=True,data_hashes=2,session=True,paid_remaining=99,follow=True,free_GiB=handoff.capacity()//1024**3))
        finally:
            lab.stop(proc)
            assert not any(lab.listening(i) for i in range(port,port+5))
    browser.close()
    with closing(user.db()) as db:
        assert user.password(db,'login',dict(email=email,password=password))==fields
    record('password_login')
assert not root.exists()
record('workers_stopped_ports_closed_scratch_removed')
