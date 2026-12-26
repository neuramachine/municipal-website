"""Exercise owner controls on temporary loopback desks. Never send actions to the real desk."""
from contextlib import contextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
import json
from verify_rollback import preview
import os
import shutil
import sys

import server
import admission
import inputs
import workflow
from playwright.sync_api import sync_playwright
from test_review import Reviews


@contextmanager
def desk(result):
    # The real reader is checked independently. These disposables may not touch its ports.
    with server.ThreadingHTTPServer((server.HOST,0),server.Control) as http:
        origin=f'http://{server.HOST}:{http.server_port}'
        status=dict(result=result,error='',busy=False,readers={},message='Ready')
        def simulated_launch(name,*_):
            status['readers'][name]=dict(source='test')
        with patch.object(server,'ORIGIN',origin),patch.object(server,'status',status),patch.object(server,'launch',simulated_launch):
            Thread(target=http.serve_forever,daemon=True).start()
            try:
                yield origin
            finally:
                http.shutdown()
                with server.gate:
                    pass


def operate(page,origin,doc,actions,profile):
    page.set_default_timeout(8000)
    page.on('dialog',lambda d:d.accept())
    page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
    page.goto(origin+'/#owner='+server.OWNER_KEY)
    page.locator('#ready').wait_for()
    assert '#' not in page.url
    page.goto(origin+'/#'+doc)
    card=page.locator('#'+doc)
    for action,expected in actions:
        button=card.locator(f'[data-action="{action}"]')
        button.wait_for()
        assert button.is_enabled()
        if action!='request review':
            card.locator('input[name=reviewer]').fill('Isolated QA simulation')
            card.locator('input[name=reason]').fill('Disposable test only')
        if action=='approve':
            for name in ('listing','original','metadata','checked'):
                card.locator(f'input[name={name}]').check()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        previous=button.element_handle()
        with page.expect_response(origin+'/review') as response:
            button.click()
        assert response.value.status==202
        previous.wait_for_element_state('hidden',timeout=90000)
        assert not server.status['error'],server.status['error']
        card.locator('h3').filter(has_text='Website admission · '+expected).wait_for()
        result=server.status['result']
        item=next(x for x in result['items'] if x['doc']==doc)
        assert item['history'][-1]['action']==action and item['state']==expected
        print(profile,action,expected,len(result['admissions']),flush=True)
    return result


def controls(browser,mobile):
    fixture=Reviews()
    try:
        fixture.setUp()
        with desk(fixture.result) as origin:
            page=browser.new_page(viewport=dict(width=390,height=844) if mobile else dict(width=1365,height=900),
                                  is_mobile=mobile,has_touch=mobile)
            x=fixture.item()
            bad=dict(doc=x['doc'],scan=fixture.result['scan'],action='approve',binding=x['review']['binding'])
            headers={'Origin':origin,'X-Updates':'local'}
            assert page.request.post(origin+'/review',data=bad,headers=headers).status==403
            headers['X-Owner-Key']=server.OWNER_KEY
            assert page.request.post(origin+'/review',data=bad,headers=headers).status==400
            actions=[('request review','pending'),('hold','held'),('reopen','pending'),('reject','rejected'),
                     ('reopen','pending'),('approve','eligible'),('include','proposed'),('exclude','eligible'),
                     ('include','proposed'),('revoke','revoked')]
            operate(page,origin,x['doc'],actions,'phone' if mobile else 'desktop')
    finally:
        fixture.doCleanups()


def revoke_copy(browser,folder):
    with inputs.ro(inputs.WORK/'updates.sqlite3') as source,closing(workflow.database(folder)) as db:
        source.backup(db)
        scan,raw=db.execute('select id,result from scans order by id desc limit 1').fetchone()
        result=json.loads(raw)
    doc=next(x['doc'] for x in result['items'] if x['item']==5117 and x['state']=='proposed')
    old=result['admissions']
    assert len(old)==12
    shutil.copyfile(inputs.WORK/'title-vectors.sqlite3',folder/'title-vectors.sqlite3')
    with patch.object(workflow,'WORK',folder),patch.object(admission,'WORK',folder),patch.object(workflow.edition,'WORK',folder),desk(result) as origin:
        page=browser.new_page()
        urls=('http://127.0.0.1:32247','http://127.0.0.1:32248')
        with preview(folder,result['candidate']):
            for url in urls:
                assert page.request.get(url+'/context-api/reader-source/'+doc).status==200
            result=operate(browser.new_page(),origin,doc,[('revoke','revoked')],'isolated full copy')
            for url in urls:
                for path in ('/context-api/reader-source/'+doc,'/context-api/corpus-source/'+doc,'/context-api/corpus'):
                    assert page.request.get(url+path).status==409
        print('Older active Reader and Unified stopped serving revoked data.')
        assert result['admissions']=={k:v for k,v in old.items() if k!=doc} and result['changes']==29
        try:
            admission.verify_selection(doc,old[doc])
        except ValueError:
            pass
        else:
            raise AssertionError('Old manifest still usable')
        candidate=result['candidate']
        workflow.candidate_ok(candidate)
        with preview(folder,candidate):
            for url in urls:
                counts=page.request.get(url+'/context-api/municipality-document-counts')
                assert counts.headers['x-municipal-edition']==candidate['summary']['snapshot']
                assert counts.json()['total']-counts.json()['web_pages']==2352
                for endpoint in ('/context-api/reader-source/','/context-api/corpus-source/'):
                    assert page.request.get(url+endpoint+doc).status==404
                remaining=next(iter(result['admissions']))
                assert page.request.get(url+'/context-api/corpus-source/'+remaining).status==200
                assert len(page.request.get(url+'/api/resident-content').json()['decision_briefs'])==10
            print('Disposable Reader and Unified verified 2,352 documents and 10 briefs.')


if __name__=='__main__':
    os.umask(0o077)
    with sync_playwright() as p:
        for engine,mobile in [(p.chromium,False),(p.webkit,True)]:
            browser=engine.launch()
            try:
                if '--revoke-copy' in sys.argv and not mobile:
                    with TemporaryDirectory(dir=inputs.WORK) as tmp:
                        revoke_copy(browser,Path(tmp))
                elif '--revoke-copy' not in sys.argv:
                    controls(browser,mobile)
            finally:
                browser.close()
