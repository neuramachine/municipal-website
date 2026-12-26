"""Browser and package verification against verify_decisions.py serve only."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from playwright.sync_api import sync_playwright

from inputs import sha, check, read, digest, ro, SITE
from verify_decisions import TEST, OUTPUT, REF, REAL, RECOVERY

DESK='http://127.0.0.1:32250'
UNIFIED='http://127.0.0.1:32256'
READER='http://127.0.0.1:32252'
BASE=REAL/'candidates/31-bdbddb098e97'
KEY=(TEST/'owner.key').read_text()
SAMPLE='intake-kz-licensing-6199-2-2026'
OUT=OUTPUT/'workflow.json'
PROFILES=('desktop','phone')
ORIGINAL=read(BASE/'site/resident/content.json')


def get(url,code=200,edition=None,headers=None):
    try:
        with urlopen(Request(url,headers=headers or {}),timeout=15) as res:
            check(res.status==code and (not edition or res.headers.get('X-Municipal-Edition')==edition),url)
            return res.read()
    except HTTPError as e:
        check(e.code==code,url+' '+str(e.code))


def state():
    for _ in range(250):
        s=json.loads(get(DESK+'/state',headers={'X-Owner-Key':KEY}))
        if not s['busy']:
            check(not s['error'] and s['readers']['candidate']['unified']==UNIFIED,s['error'] or 'Wrong fixture')
            return s
        time.sleep(.5)
    raise TimeoutError('Fixture rebuild')


def screen(page,name):
    page.evaluate('document.fonts.ready')
    page.wait_for_timeout(360)
    page.screenshot(path=OUTPUT/(name+'.png'),animations='disabled')
    check(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Overflow '+name)


def desk(page,tab):
    page.goto("about:blank")
    page.goto(DESK+'/#owner='+KEY,wait_until='domcontentloaded')
    page.locator('#ready').wait_for()
    page.locator('nav button').nth(tab).click()


def command(page,op):
    if op!='check':
        subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('verify_decisions.py')),op],check=True)
    desk(page,0)
    with page.expect_response(lambda r:r.url==DESK+'/check') as response:
        page.locator('#check').click()
    check(response.value.status==202,'Scan rejected')
    return state()


def action(page,i,op):
    desk(page,1)
    card=page.locator('[data-register]').nth(i)
    card.locator('summary').first.click()
    card.locator('[name=reviewer]').fill('Isolated synthetic reviewer')
    card.locator('[name=reason]').fill('Synthetic admission and rollback verification only')
    if op=='approve':
        for field in card.locator('[type=checkbox]').all():
            field.check()
    with page.expect_response(lambda r:r.url==DESK+'/decision') as response:
        card.locator('[data-op='+op+']').click()
    check(response.value.status==202,'Action rejected '+op)
    s=state()
    print(op,i,[r['state'] for r in s['result']['decisions']],flush=True)
    return s


def operator(page,label,stage,rows):
    for tab,name in enumerate(('changes','processing','differences','preview')):
        desk(page,tab)
        if rows:
            check(page.locator('[data-register]').count()==2,'Expected both decisions')
            card=page.locator('[data-register]').nth(1 if stage in ('D','G') else 0)
            if tab in (1,2):
                card.locator('summary').first.click()
                if tab==1 and RECOVERY:
                    notice=card.locator('[data-predecessor]')
                    check('No outcome was admitted' in notice.inner_text()
                          and rows[0]['predecessor']['binding'] in notice.inner_text(),'Missing predecessor evidence')
                if tab==1:
                    card.locator('[data-evidence]').last.click()
                    card.locator('canvas').wait_for()
                    check(card.locator('canvas').evaluate('e=>e.width>500'),'Missing original image')
                card.evaluate("e=>e.scrollIntoView({block:'start'})")
            if tab==2:
                for x in rows:
                    pane=page.locator('[data-register="'+x['id']+'"]')
                    if x['active']:
                        check(x['active']['summary'] in pane.text_content() and
                              pane.locator('a[href*="?record="]').count()==1,'Missing proposed difference')
        screen(page,label+'-'+stage+'-'+name)


def resident(page,label,stage,rows,active):
    live=[rows[i] for i in active]
    for row in live:
        key=row['resident']
        copy=row['active']
        page.goto(UNIFIED+'/?record='+key,wait_until='domcontentloaded')
        page.locator('.brief h1').wait_for()
        check(copy['title'] in page.locator('.brief').inner_text() and
              copy['summary']==page.locator('.facts .what dd').inner_text().strip(),'Wrong summary')
        if row['item']['reference']=='0411':
            check('בכפוף למימון' in copy['summary'],'Lost funding condition')
        screen(page,label+'-'+stage+'-'+row['item']['reference'])
        q=page.locator('#top textarea')
        q.fill(copy['title'])
        choice=page.locator('.suggestions .choice[data-key="record:'+key+'"]')
        choice.first.wait_for()
        check(choice.count()==1,'Duplicate result')
        q.fill('')
        q.press('Escape')
        hit=page.locator('.quick-source').first
        check(hit.get_attribute('data-doc')==REF['doc'] and hit.get_attribute('data-page')=='1','Wrong PDF')
        hit.click()
        image=page.locator('#panel[open] .page-image img').first
        image.wait_for()
        image.evaluate('e=>e.decode()')
        if stage in ('C','D'):
            screen(page,label+'-'+stage+'-original')
        if row['item']['reference']=='0411':
            page.locator('#panel[open] .toolbar select').select_option(label='2')
            continuation=page.locator('#panel[open] .page-image img[src$="?page=2"]')
            continuation.wait_for()
            continuation.evaluate('e=>e.decode()')
            screen(page,label+'-'+stage+'-condition')
        page.locator('#panel .close').first.click()
        page.locator('#panel[open]').wait_for(state='hidden')
        page.locator('.explain').first.click()
        page.locator('.go-deep:visible').first.click()
        page.locator('#investigation.ready').wait_for()
        f=page.frame_locator('#investigation')
        selected=f.locator('#narrative-timeline .pt-selected-decision')
        selected.wait_for()
        check(copy['summary'] in selected.inner_text() and
              f.locator('#narrative-timeline-detail').get_attribute('data-episode-id')==key,'Timeline mismatch')
        screen(page,label+'-'+stage+'-reader-'+row['item']['reference'])
        if stage=='C':
            if label=='phone':
                f.locator('[data-section=discovery]').first.click()
            elif f.locator('#narrative-toggle-discovery').get_attribute('aria-expanded')=='false':
                f.locator('#narrative-toggle-discovery').click()
            f.locator('.layoutCollectionOverview>summary').first.click()
            search=f.locator('#municipal-document-search')
            with page.expect_response(lambda r:'/context-api/corpus?' in r.url and 'q=' in r.url):
                search.fill('פרוטוקול ועדה 007')
                search.press('Enter')
            result=f.locator('[data-document-id="'+REF['doc']+'"]')
            result.first.wait_for()
            f.locator('.layoutDocumentDates>summary').click()
            f.locator('#municipal-document-from').fill('2025-01-01')
            with page.expect_response(lambda r:'date_to=2025-01-01' in r.url):
                f.locator('#municipal-document-to').fill('2025-01-01')
            f.locator('#municipal-document-results[data-corpus-state=ready]').wait_for()
            check(result.count()==1,'Date filter missed synthetic PDF')
            screen(page,label+'-'+stage+'-date')
            with page.expect_response(lambda r:'date_from=2025-01-02' in r.url):
                f.locator('#municipal-document-from').fill('2025-01-02')
            result.first.wait_for(state='hidden')
        page.go_back()
        page.locator('body[data-layer="2"]').wait_for()
        check(page.locator('.go-deep:visible').first.get_attribute('data-key')=='record:'+key,'Wrong return')
    if stage in ('A','B','D','G','H'):
        page.goto(UNIFIED+'/?record='+SAMPLE,wait_until='domcontentloaded')
        page.locator('.brief h1').wait_for()
        check(ORIGINAL['decision_briefs'][SAMPLE]['what'] in page.locator('.brief').inner_text(),'Existing decision changed')
        screen(page,label+'-'+stage+'-existing')
        for i,row in enumerate(rows):
            if i in active:
                continue
            q=page.locator('#top textarea')
            q.fill(row['copy']['title'] if row['copy'] else 'הדגמה בלבד')
            page.wait_for_timeout(350)
            check(page.locator('.choice[data-key="record:'+row['resident']+'"]').count()==0,'Withdrawn search hit')
            q.fill('')
    if stage=='D':
        for key in ORIGINAL['comparisons']['conflicts']:
            page.goto(READER+'/progress-timeline/?municipality=municipality-katzrin&view=records&record='+key,
                      wait_until='domcontentloaded')
            f=page.frame_locator('main > iframe')
            f.locator('.pt-selected-decision .rc-conflict').first.wait_for()
            page.goto(UNIFIED+'/?record='+key,wait_until='domcontentloaded')
            page.locator('.brief .check p').first.wait_for()


def verify(stage,active,s,profiles,results):
    r=s['result']
    rows=r.get('decisions',[])
    entry=r['candidate']
    folder=Path(entry['path'])
    root=folder/'site/resident'
    m=read(folder/'release.json')
    snap=m['snapshot']
    check(sha(folder/'release.json')==entry['manifest'] and m['preview_only'] and
          m['resident_scope_approved'] is False and snap==s['readers']['candidate']['snapshot'],'Wrong manifest')
    check([i for i,x in enumerate(rows) if x['active']]==active,'Wrong selected set')
    t=read(root/'timeline.json')
    p=read(root/'presentation.json')
    book=read(root/'content.json')
    counts=dict(decisions=len(t['records']),events=len(t['events']),issues=len(t['issues']),links=len(t['links']),
                answers=len(t['questions']),briefs=len(book['decision_briefs']),conflicts=len(book['comparisons']['conflicts']),
                groups=len(book['comparisons']['groups']),chains=len(book['comparisons']['chains']),
                steps=len(book['comparisons']['steps']),documents=len(m['citations']))
    check(counts==dict(decisions=331+len(active),events=871+len(active),issues=180+int(1 in active),
          links=527,answers=983,briefs=10,conflicts=5,groups=7,chains=9,steps=24,documents=2353+int(bool(active))),counts)
    check(book['decision_briefs']==ORIGINAL['decision_briefs'] and book['comparisons']==ORIGINAL['comparisons'],
          'Prior content changed')
    ids=[rows[i]['resident'] for i in active]
    for i in active:
        row=rows[i]
        key=row['resident']
        pages=[1,2] if i==1 else [1]
        event=next(x for x in t['events'].values() if x.get('record')==key)
        view=p['item_source_passages']['views']['record:'+key]
        check(event['pages']==pages==[x['page'] for x in view['passages']],'Lost physical page')
        check(('בכפוף למימון' in event['body'])==(i==1),'Funding condition changed action')
    check([r['id'] for r in t['records'] if r['id'].startswith('desk-')]==ids and
          [r['id'] for r in p['episodes'] if r['id'].startswith('desk-')]==ids,'Decision identity mismatch')
    with ro(root/'research.sqlite3') as db:
        check(db.execute("select count(*) from items where kind='decision'").fetchone()[0]==len(t['records'])
              and not db.execute("select 1 from items where kind='source' and instr(details,?)",(REF['doc'],)).fetchone(),
              'Source passage leak')
        for i,row in enumerate(rows):
            hits=db.execute("select id from items join terms on items.rowid=terms.rowid where terms match ? and kind='decision'",
                         (row['item']['reference'],)).fetchall()
            check(hits.count((row['resident'],))==int(i in active),'Research term mismatch')
    for origin in (READER,UNIFIED,'http://127.0.0.1:32251','http://127.0.0.1:32255'):
        before=origin.endswith(('51','55'))
        other=s['readers']['retained']['snapshot'] if before else snap
        data=get(origin+'/progress-timeline/reviewed.json',edition=other)
        check(data==((BASE/'site/resident' if before else root)/'timeline.json').read_bytes(),'Wrong timeline')
        get(origin+'/api/resident-content',409,headers={'X-Municipal-Edition':'0'*64})
        uri=origin+'/context-api/corpus-source/'+REF['doc']
        if before or not active:
            get(uri,404)
        else:
            check(sha256(get(uri)).hexdigest()==REF['sha'],'Wrong PDF')
            for i,row in enumerate(rows):
                alias='/municipalities/api/ui/rag-dashboard/narratives/source/citizen-source:'+row['resident']
                get(origin+alias+'?page=1',200 if i in active else 404)
                if i in active:
                    get(origin+alias+'?page=2',200 if i==1 else 403)
                    for forbidden in ('?page=3','?page=1&page=2','?raw=1&page=1',''):
                        get(origin+alias+forbidden,403)
        try:
            with urlopen(Request(origin+'/context-api/ask',data=b'{}',
                         headers={'Content-Type':'application/json','Origin':origin}),timeout=10):
                raise AssertionError('Answer generation permitted')
        except HTTPError as e:
            check(e.code==403,'Generation route must be disabled')
    for name,page in profiles.items():
        if stage in ('A','B','C','D','F','G','H'):
            operator(page,name,stage,rows)
        if stage not in ('E',):
            resident(page,name,stage,rows,active)
    evidence=dict(snapshot=snap,manifest=entry['manifest'],folder=str(folder),counts=counts,
        weekly=entry.get('weekly',[]),residents=ids,reused=r['reused'],states=[x['state'] for x in rows],
        content=sha(root/'content.json'),search=sha(root/'research.sqlite3'),timeline=sha(root/'timeline.json'),
        decisions={x['resident']:digest(x['active']) for x in rows if x['active']},profiles=list(profiles))
    if rows and RECOVERY:
        evidence['reconciliation']=[x['predecessor'] for x in rows]
        evidence['proof']=rows[0]['identity']['predecessor_proof']
    for prior in {'B':['A'],'E':['D'],'D':['C'],'F':['D'],'H2':['D'],'H':['A']}.get(stage,[]):
        if stage=='D':
            check(results[prior]['decisions'][ids[0]]==evidence['decisions'][ids[0]],'First decision changed')
        elif stage=='F':
            check(results[prior]['decisions'][ids[1]]==evidence['decisions'][ids[1]]
                  and results[prior]['decisions'][ids[0]]!=evidence['decisions'][ids[0]],'Wrong correction')
        else:
            check(all(results[prior][k]==evidence[k] for k in ('manifest','snapshot','content','search','timeline','decisions')),
                  'Rollback mismatch')
    if stage=='E':
        check(evidence['folder']==results['D']['folder'] and evidence['reused'],'Rebuilt unchanged input')
    if stage=='F':
        check(rows[0]['previous'] and rows[0]['previous']['title']!=rows[0]['active']['title'],'Missing prior title')
    if stage=='B':
        check(not json.loads(get(DESK+'/state'))['result']['decisions'],'Inspection requires owner')
        url=DESK+'/decision-evidence/'+rows[0]['id']+'/'
        get(url+'1',403)
        get(url+'2',409,headers={'X-Owner-Key':KEY})
        url=DESK+'/decision-evidence/'+rows[1]['id']+'/'
        get(url+'2',403)
        get(url+'2',200,headers={'X-Owner-Key':KEY})
        get(url+'3',409,headers={'X-Owner-Key':KEY})
    results[stage]=evidence
    OUT.write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print(stage,snap,counts,flush=True)


def shadow_action(page,i,op):
    # Leave a second, independent instance of the superseded edition alive through the change.
    before=state()['result']['candidate']
    origins=['http://127.0.0.1:32253','http://127.0.0.1:32254']
    with (OUTPUT/'shadow.log').open('ab') as log:
        child=subprocess.Popen([sys.executable,'-B','-u',str(Path(__file__).with_name('verify_decisions.py')),
                                'shadow',before['path'],before['manifest']],stdout=log,stderr=log)
        try:
            for _ in range(120):
                check(child.poll() is None,'Shadow stopped')
                try:
                    for url in origins:
                        get(url+'/api/resident-content',edition=before['summary']['snapshot'])
                    break
                except OSError:
                    time.sleep(.25)
            else:
                raise TimeoutError('Shadow not ready')
            result=action(page,i,op)
            for url in origins:
                get(url+'/api/resident-content',409)
                get(url+'/context-api/corpus-source/'+REF['doc'],409)
            print('Old Reader and Unified blocked after',op,before['manifest'],flush=True)
            return result
        finally:
            child.terminate()
            child.wait(timeout=15)


def main():
    os.umask(0o077)
    state()
    results=read(OUT) if OUT.exists() else {}
    with sync_playwright() as play:
        profiles={}
        errors=[]
        browsers=[]
        for label,engine,mobile in [('desktop',play.chromium,False),('phone',play.webkit,True)]:
            browser=engine.launch()
            browsers.append(browser)
            page=browser.new_page(locale='he-IL',viewport=dict(width=390,height=844) if mobile else dict(width=1376,height=832),
                                  is_mobile=mobile,has_touch=mobile,reduced_motion='reduce')
            page.on('dialog',lambda dialog:dialog.accept())
            page.set_default_timeout(14000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            def local(route):
                url=route.request.url
                if url.startswith((DESK+'/',UNIFIED+'/',READER+'/')):
                    return route.continue_()
                if url.startswith('http://127.0.0.1'):
                    errors.append('Wrong origin '+url)
                route.abort()
            page.route('**/*',local)
            profiles[label]=page
        a,b=profiles.values()
        try:
            for stage in sys.argv[1:]:
                op=stage.removeprefix('view-')
                if stage.startswith('view-') or stage=='A':
                    s=state()
                elif stage=='B':
                    s=command(a,'inspect')
                    check(len(s['result']['decisions'])==2 and all(not x['actions'] for x in s['result']['decisions']),'Auto-approval')
                elif stage=='C':
                    s=command(a,'pending')
                    check(s['result']['decisions'][0]['state']=='awaiting issue assignment','Missing pending state')
                    command(a,'prepare')
                    action(a,0,'approve')
                    s=action(a,0,'include')
                elif stage=='D':
                    action(b,1,'approve')
                    s=action(b,1,'include')
                elif stage=='E':
                    cache=TEST/'title-vectors.sqlite3'
                    before=sha(cache)
                    s=command(b,'check')
                    check(sha(cache)==before,'Repeated processing changed vector cache')
                    check(s['result']['reused'],'Candidate not reused')
                elif stage=='F':
                    command(a,'revise')
                    action(b,0,'approve')
                    s=action(a,0,'include')
                elif stage=='G':
                    s=shadow_action(b,0,'withdraw')
                elif stage=='H2':
                    command(a,'restore')
                    s=action(a,0,'include')
                elif stage=='H':
                    earlier=shadow_action(b,1,'revoke')
                    check(earlier['result']['candidate']['manifest']==results['C']['manifest'],'Wrong prior edition')
                    s=action(a,0,'withdraw')
                else:
                    raise ValueError(stage)
                verify(op,{'A':[],'B':[],'C':[0],'D':[0,1],'E':[0,1],'F':[0,1],'G':[1],'H2':[0,1],'H':[]}[op],
                       s,profiles,results)
                check(not errors,errors[:3])
        except Exception:
            for name,page in profiles.items():
                page.screenshot(path=OUTPUT/(name+'-failure.png'))
            raise
        finally:
            for b in browsers:
                b.close()


if __name__=='__main__':
    main()
