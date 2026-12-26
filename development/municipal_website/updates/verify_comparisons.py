"""Reorder two existing sentences in a disposable proposal and restore its exact edition."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import urlopen
import json
import os
import shutil
import sys

from playwright.sync_api import sync_playwright

from verify_rollback import comparison, preview, ORIGIN
from inputs import WORK, SITE, check, digest, encode, read, ro, sha
import admission
import edition
import editorial
import workflow

GROUP='lot-900'
RECORD='intake-kz-planning-4902-4-2023'
READER='http://127.0.0.1:32247'


def frontend():
    return digest({str(p):sha(p) for tree in ['municipal_reader/site','municipal_unified','municipal_resident',
                                             'municipal_website/site'] for p in (SITE.parent/tree).rglob('*')
                   if p.suffix in ('.html','.css','.js') and 'node_modules' not in p.parts})


def display(play,out,stage,result,expected):
    entry=result['candidate']
    snapshot=entry['summary']['snapshot']
    for origin in (READER,ORIGIN):
        with urlopen(origin+'/api/resident-content') as response:
            check(response.headers['X-Municipal-Edition']==snapshot and json.load(response)==expected,
                  'Preview edition differs from candidate')
    book=expected['comparisons']
    screens=[]
    for engine,phone in ((play.chromium,False),(play.webkit,True)):
        browser=engine.launch()
        try:
            page=browser.new_page(viewport=dict(width=390,height=844) if phone else dict(width=1366,height=850),
                                  is_mobile=phone,has_touch=phone,locale='he-IL',reduced_motion='reduce')
            page.route('**/*',lambda r:r.continue_() if r.request.url.startswith('http://127.0.0.1:') else r.abort())
            page.set_default_timeout(15000)
            page.goto(READER+'/progress-timeline/?municipality=municipality-katzrin&view=records&record='+RECORD,
                      wait_until='domcontentloaded')
            card=page.frame_locator('main > iframe').locator('.pt-selected-decision')
            table=card.locator('.rc-change')
            table.locator('summary').click()
            check(table.locator('p').first.text_content()==book['groups'][GROUP]['lead'] and
                  card.locator('.rc-conflict p').text_content()==book['steps'][RECORD]['warning'],
                  'Wrong lead or warning')
            path=out/(('phone' if phone else 'desktop')+'-'+stage+'.png')
            table.evaluate('el=>el.ownerDocument.fonts.ready')
            if phone:
                # The expanded table is taller than a phone. Capture the actual
                # changed wording between the fixed navigation bars.
                lead=table.locator('p').first
                lead.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
                lead.screenshot(path=path,animations='disabled')
            else:
                table.screenshot(path=path,animations='disabled')
            screens.append(dict(path=str(path),sha256=sha(path)))
            if stage=='edited':
                with comparison(result) as url:
                    page.goto(url)
                    page.locator('#ready').wait_for()
                    page.locator('nav button').nth(2).click()
                    diff=page.locator('[data-comparison="'+GROUP+'"]')
                    diff.locator('summary').click()
                    value=result['editorial']['comparisons']['changes'][0]
                    check(page.locator('[data-comparison]').count()==1 and all(
                          value[k]['lead'] in diff.inner_text() for k in ('before','after')),
                          'Wrong before and after in Website Updates')
                    check(all(any(a.startswith(origin+'/') for a in diff.locator('a').evaluate_all(
                        'links=>links.map(a=>a.href)')) for origin in (READER,ORIGIN)),
                        'Missing proposal links')
                    check(page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),'Overflow')
                    diff.evaluate('el=>el.scrollIntoView({block:"start"})')
                    page.screenshot(path=out/('phone-difference.png' if phone else 'desktop-difference.png'))
        finally:
            browser.close()
    return dict(stage=stage,snapshot=snapshot,manifest=entry['manifest'],content=digest(expected),
                briefs=digest(expected['decision_briefs']),frontend=frontend(),screens=screens)


def exercise(out,work):
    out.mkdir(exist_ok=True,parents=True)
    with ro(WORK/'updates.sqlite3') as original, closing(workflow.database(work)) as db:
        original.backup(db)
        current=json.loads(db.execute("select result from scans where status='complete' order by id desc limit 1").fetchone()[0])
        # The copied cache points outside the disposable candidate root.
        with db:
            db.execute('delete from processing')
    shutil.copyfile(WORK/'title-vectors.sqlite3',work/'title-vectors.sqlite3')
    source=work/'editorial.json'
    authored=editorial.AUTHOR.read_bytes()
    source.write_bytes(authored)
    baseline=read(source)
    front=frontend()
    report=dict(stages=[])
    def record(stage,result,expected):
        with preview(work,result['candidate']):
            row=display(play,out,stage,result,expected)
        check(row['frontend']==front,'Frontend changed')
        report['stages'].append(row)
        (out/'rollback.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(stage,row['snapshot'],flush=True)
    with patch.object(workflow,'WORK',work), patch.object(admission,'WORK',work), patch.object(edition,'WORK',work), \
            patch.object(editorial,'AUTHOR',source), sync_playwright() as play:
        a=workflow.scan()
        check(a['candidate']['manifest']==current['candidate']['manifest'] and not a['editorial']['comparisons']['changes'],
              'Different starting proposal')
        original=editorial.resource(a['candidate'])[0]
        record('original',a,original)
        group=baseline['comparisons']['groups'][GROUP]
        first,rest=group['lead'].split('. ',1)
        group['lead']=rest+' '+first+'.'
        source.write_text(encode(baseline))
        folder=work/'candidates'
        with patch.object(edition,'compare_candidate',side_effect=InterruptedError('fixture interruption')):
            try:
                workflow.scan()
            except InterruptedError:
                check(list(folder.iterdir())==[Path(a['candidate']['path'])] and editorial.resource(a['candidate'])[0]==original,
                      'Incomplete candidate escaped staging')
                report['interrupted_before_rename']=True
            else:
                raise AssertionError('Interruption not exercised')
        b=workflow.scan()
        diff=b['editorial']['comparisons']['changes']
        check(not b['delta'] and not b['editorial']['changes'] and
              [(x['id'],x['kind'],x['reason']) for x in diff]==[(GROUP,'modified','Changed lead')],
              'Unexpected semantic differences')
        report['difference']=diff[0]
        left,right=(edition.compare.inspect(Path(v['candidate']['path'])) for v in (a,b))
        report['files']=edition.compare.delta(left[5],right[5])
        report['weekly']=edition.compare.delta(left[2],right[2])
        check(report['files']==dict(added=[],removed=[],changed=['resident/content.json']) and
              report['weekly']==dict(added=[],removed=[],changed=['editorial:comparison:'+GROUP]),
              'Unexpected package or relationship changes')
        changed=json.loads(encode(original))
        changed['comparisons']['groups'][GROUP]['lead']=group['lead']
        check(editorial.resource(b['candidate'])[0]==changed,'Other resident content changed')
        record('edited',b,changed)
        again=workflow.scan()
        check(again['reused'] and again['candidate']==b['candidate'],'Edited proposal not reused')
        report['reused_edited']=True
        source.write_bytes(authored)
        restored=workflow.scan()
        check(restored['reused'] and restored['candidate']==a['candidate'],'Exact rollback failed')
        report['reused_original']=True
        record('restored',restored,original)
        check(all(a['sha256']!=b['sha256'] for a,b in zip(
              report['stages'][0]['screens'],report['stages'][1]['screens'],strict=True)),
              'The screenshot must show the changed wording on both devices')
        check([s['sha256'] for s in report['stages'][0]['screens']]==
              [s['sha256'] for s in report['stages'][-1]['screens']],'Rendered rollback differs')
    check(authored==editorial.AUTHOR.read_bytes(),'Working proposal changed')


if __name__=='__main__':
    os.umask(0o077)
    with TemporaryDirectory(dir=WORK) as scratch:
        exercise(Path(sys.argv[1]).resolve(),Path(scratch))
