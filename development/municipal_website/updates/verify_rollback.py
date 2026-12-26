"""Repeat the lot 511 change on a disposable private ledger and loopback Unified instance."""
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
from unittest.mock import patch
from urllib.request import urlopen
import json
import os
import shutil
import subprocess
import sys

import server
import admission
import editorial
import edition
import workflow
from inputs import WORK, PACKAGE, SITE, check, digest, encode, read, ro, sha
from playwright.sync_api import sync_playwright

LOT='intake-kz-licensing-6199-2-2026'
ORIGIN='http://127.0.0.1:32248'


@contextmanager
def preview(work,entry):
    code="""from pathlib import Path
import sys,inputs
inputs.WORK=Path(sys.argv[1])
import editorial
editorial.AUTHOR=inputs.WORK/"editorial.json"
import reader
reader.PORTS['candidate']=32247
reader.private_unified.PORTS['candidate']=32248
reader.serve(Path(sys.argv[2]),'candidate',sys.argv[3])"""
    log=work/'fixture.log'
    with log.open('wb') as output:
        child=subprocess.Popen([sys.executable,'-B','-u','-c',code,str(work),entry['path'],entry['manifest']],
                               env=server.ENV,stdout=output,stderr=output)
        try:
            for _ in range(250):
                check(child.poll() is None,log.read_text()[-1000:])
                if 'Ready candidate' in log.read_text():
                    break
                sleep(.2)
            else:
                raise TimeoutError('Temporary Reader startup')
            yield
        finally:
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=15)


@contextmanager
def comparison(result):
    class ReadOnly(server.Control):
        def do_POST(self):
            self.send_error(403)

        def log_message(self,*args):
            pass
    with server.ThreadingHTTPServer((server.HOST,0),ReadOnly) as http:
        origin=f'http://{server.HOST}:{http.server_port}'
        readers=dict(retained=dict(origin='http://127.0.0.1:32241',unified='http://127.0.0.1:32245'),
                     candidate=dict(origin='http://127.0.0.1:32247',unified=ORIGIN))
        status=dict(result=result,busy=False,error='',message='',readers=readers)
        with patch.object(server,'ORIGIN',origin),patch.object(server,'status',status),patch.object(
                server,'children',{k:(type('Ready',(),{'poll':lambda self:None})(),None) for k in readers}):
            Thread(target=http.serve_forever,daemon=True).start()
            try:
                yield origin
            finally:
                http.shutdown()


def show(playwright,out,stage,entry,expected,body,modified=None):
    edition_id=entry['summary']['snapshot']
    with urlopen(ORIGIN+'/api/resident-content') as response:
        check(response.headers['X-Municipal-Edition']==edition_id,'Wrong editorial edition')
        content=json.load(response)
        check(content['decision_briefs']==expected,'Browser served different briefs')
    with urlopen(ORIGIN+'/context-api/municipality-document-counts') as response:
        counts=json.load(response)
        total=counts['total']-counts['web_pages']
        check(total==entry['summary']['document_register']-entry['summary']['web_copies'],'Catalogue mismatch')
    result=dict(stage=stage,snapshot=edition_id,manifest=entry['manifest'],catalogue=total,briefs=digest(expected),
                content=digest(content),screens=[])
    for engine,mobile,profile in [(playwright.chromium,False,'desktop'),(playwright.webkit,True,'phone')]:
        browser=engine.launch()
        try:
            page=browser.new_page(viewport=dict(width=390,height=844) if mobile else dict(width=1376,height=832),
                                  locale='he-IL',is_mobile=mobile,has_touch=mobile)
            page.set_default_timeout(17000)
            page.route('**/*',lambda r:r.continue_() if r.request.url.startswith(ORIGIN+'/') else r.abort())
            page.goto(ORIGIN+'/?record='+LOT,wait_until='domcontentloaded')
            page.locator('.brief h1').wait_for()
            if LOT in expected:
                check(page.locator('.facts .what dd').inner_text().strip()==expected[LOT]['what'],'Wrong lot 511 wording')
            else:
                check(body in page.locator('.brief').inner_text(),'Original reviewed decision missing')
            page.evaluate('document.fonts.ready')
            page.wait_for_timeout(700)
            image=out/f'{profile}-{stage}.png'
            page.screenshot(path=image,animations='disabled')
            result['screens'].append(str(image))
            if modified:
                with comparison(modified) as url:
                    page.unroute('**/*')
                    page.goto(url)
                    page.locator('#ready').wait_for()
                    page.locator('nav button').nth(2).click()
                    card=page.locator('[data-brief="'+LOT+'"]')
                    card.locator('summary').click()
                    check(page.locator('[data-brief]').count()==1,'Wrong editorial change count')
                    diff=modified['editorial']['changes'][0]
                    check(diff['before']['what'] in card.inner_text() and body in card.inner_text(),
                          'Missing before or proposed wording')
                    check(len(card.locator('a').all())==4,'Missing source or decision links')
                    check(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Overflow in comparison')
                    card.evaluate('el=>el.scrollIntoView({block:"start"})')
                    page.screenshot(path=out/f'{profile}-difference.png',animations='disabled')
        finally:
            browser.close()
    print(stage,edition_id,total,flush=True)
    return result


def exercise(out,work):
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    with ro(WORK/'updates.sqlite3') as source, closing(workflow.database(work)) as db:
        source.backup(db)
        current=json.loads(db.execute("select result from scans where status='complete' order by id desc limit 1").fetchone()[0])
        with db:
            db.execute('delete from processing') # Only in the disposable copy. Force a clean rebuild.
    shutil.copyfile(WORK/'title-vectors.sqlite3',work/'title-vectors.sqlite3')
    book=read(editorial.AUTHOR)
    source=work/'editorial.json'
    source.write_text(encode(book))
    timeline=read(PACKAGE/'site/resident/timeline.json')
    body=timeline['events'][next(x for x in timeline['records'] if x['id']==LOT)['milestone']]['body']
    check(body==read(WORK.parent/'reader-briefs-1223/desktop-search-before.json')[LOT]['body'],
          'Historical example differs from the reviewed event')
    assets=list((SITE.parent/'municipal_unified').glob('*.js'))+list((SITE.parent/'municipal_reader/site').rglob('*.js'))
    frontend=lambda:digest({str(p):sha(p) for p in assets})
    front=frontend()
    rows=[]
    def record(stage,entry,expected,modified=None):
        with preview(work,entry):
            row=show(play,out,stage,entry,expected,body,modified)
            check(frontend()==front,'Frontend changed')
            rows.append(row)
            (out/'rollback.json').write_text(json.dumps(dict(fixture=True,frontend=front,stages=rows),
                                                        ensure_ascii=False,indent=2))
    with patch.object(workflow,'WORK',work),patch.object(admission,'WORK',work),patch.object(edition,'WORK',work),\
            patch.object(editorial,'AUTHOR',source),sync_playwright() as play:
        a=current['retained']
        original=editorial.resource(a)[0]['decision_briefs']
        record('A',a,original)
        b=workflow.scan()
        check(b['candidate']['manifest']==current['candidate']['manifest'] and not b['editorial']['changes'],
              'Independent reconstruction did not reproduce B')
        record('B',b['candidate'],original)
        book['decision_briefs'][LOT]['what']=body
        source.write_text(encode(book))
        c=workflow.scan()
        changed=editorial.resource(c['candidate'])[0]['decision_briefs']
        diff=c['editorial']['changes']
        check(not c['delta'] and len(diff)==1 and (diff[0]['id'],diff[0]['kind'])==(LOT,'modified')
              and len(changed)==10 and all(changed[k]==v for k,v in original.items() if k!=LOT),
              'Unexpected editorial differences')
        check(edition.compare.delta(read(Path(b['candidate']['path'])/'release.json')['files'],
              read(Path(c['candidate']['path'])/'release.json')['files'])==
              dict(added=[],removed=[],changed=['resident/content.json']),'Unexpected content-only rebuild')
        record('C',c['candidate'],changed,c)
        repeated=workflow.scan()
        check(repeated['reused'] and repeated['candidate']==c['candidate'],'Changed candidate not reused')
        # Restart B while the working authoring file still describes C.
        record('D',b['candidate'],original)
        source.write_text(encode(read(SITE.parents[1]/editorial.content.EDITORIAL)))
        rollback=workflow.scan()
        check(rollback['reused'] and rollback['candidate']==b['candidate'],'Exact B rollback failed')
        record('E',a,original)
        check(len({x['snapshot'] for x in rows})==3 and rows[0]['snapshot']==rows[4]['snapshot']
              and rows[1]['snapshot']==rows[3]['snapshot'],'Rollback identities differ')
        book=read(source)
        book['decision_briefs'][LOT]['decision_revision']='0'*64
        source.write_text(encode(book))
        withheld=workflow.scan()
        check([(x['id'],x['kind']) for x in withheld['editorial']['changes']]==[(LOT,'withheld')],
              'Stale brief remained active')
        record('withheld',withheld['candidate'],{k:v for k,v in original.items() if k!=LOT})


if __name__=='__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir=WORK) as scratch:
        exercise(Path(sys.argv[1]).resolve(),Path(scratch))
