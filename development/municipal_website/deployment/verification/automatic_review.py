"""Qualification for trusted, unsigned Mac Reader packages. Never provisions G1."""
import argparse
from urllib.parse import urlsplit
import importlib.util
import os
import runpy
import shutil
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import sys
from PIL import Image
import g1
from g1 import require

HERE = Path(__file__).resolve().parent
READER = HERE.parents[2]/'municipal_reader/verification'
ROLES = ('candidate','rollback')
PROFILES = {'desktop':'chromium','mobile':'chromium','webkit':'webkit'}
LAYOUTS = {('chromium',1365,1),('chromium',390,2),('chromium',320,2),
           ('webkit',390,2),('webkit',320,2)}
SUPPLEMENTARY = {'physical_ios','physical_android','screen_reader','google'}

def load(path):
    return g1.load(path.read_bytes())

def lines(path):
    return [g1.load(x) for x in path.read_bytes().splitlines()]

def digest(path):
    with path.open('rb') as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda:stream.read(1048576),b''):
            h.update(chunk)
        return h.hexdigest()

def luminance(rgb):
    return sum(w*(v/3294.6 if v<=10 else ((v/255+.055)/1.055)**2.4)
               for v,w in zip(rgb,(.2126,.7152,.0722)))

def contrast(folder, target):
    # Use the original paired screenshots with and without text, including gradients.
    name = target['file']
    require(Path(name).name==name,'Invalid contrast sample')
    ink, background = [Image.open(folder/(name+s+'.png')).convert('RGB') for s in ('','-bg')]
    require(ink.size==background.size,'Changed contrast geometry')
    light = luminance(tuple(map(int,re.findall('[0-9]+',target['color'])))[:3])
    values = []
    for a,b in zip(ink.getdata(),background.getdata()):
        if max(abs(x-y) for x,y in zip(a,b))>12:
            lo,hi = sorted((light,luminance(b)))
            values.append((hi+.05)/(lo+.05))
    require(values and min(values)>=4.5,'Missing or low contrast '+name)
    return min(values)

class LayoutFailure(ValueError):
    def __init__(self, overflow, log, measured):
        super().__init__('Responsive overflow '+str(overflow)+' in '+str(log))
        self.overflow=overflow
        self.mobile={}
        for engine in ('chromium','webkit'):
            actual=[(r['engine'],r['width'],r['scale']) for r in measured if r['engine']==engine]
            if any(f[0]==engine for f in overflow):
                self.mobile['mobile_'+engine]='FAIL'
            elif len(actual)==len(set(actual)) and set(actual)=={v for v in LAYOUTS if v[0]==engine}:
                self.mobile['mobile_'+engine]='PASS'


def navigation_contrast(folder, item, *, unified=False):
    tabs=['area','topics','finance','insights','officials','projects'] if unified else ['area','topics','projects']
    rows=lines(folder/'tabs.jsonl')
    matrix(rows,3,item,'Missing navigation contrast profiles')
    ratios=[]
    for r in rows:
        require(r['id']=='G5.tabs' and r['engine']==PROFILES[r['profile']] and
                not r.get('error') and not r['network'],'Navigation evidence mismatch')
        if unified:
            quiet=r.get('quiet',[])
            require(len(quiet)==2 and all(q['started']==q['ended']>0 and 500<=q['idle']<=q['elapsed']<=5500
                    for q in quiet) and quiet[0]['started']<=quiet[1]['started'],
                    'Missing navigation network activity or quiet interval')
        require([t['tab'] for t in r['targets']]==tabs,'Missing navigation action')
        for t in r['targets']:
            tab=t['tab']
            selector=('#reader-home #rh-content button.rh-directory-link' if unified and tab=='projects'
                      else '#reader-home .rh-tabs button[data-tab="'+tab+'"]')
            require(t['sel']==selector and
                    t['file']==r['profile']+'-tab-'+tab and t['text'].strip() and
                    t['scale']==1 and type(t['duplicate']) is bool,'Invalid navigation sample')
            ratio=contrast(folder,t)
            if not t['duplicate']:
                ratios.append(ratio)
    return ratios


def browser(profile_rows, close, zoom, log, pin, snapshot, targets, *, navigation=()):
    require(len(profile_rows)==3 and {r['profile'] for r,_ in profile_rows}==set(PROFILES),'Missing profile')
    ratios = []
    for r,folder in profile_rows+[close,zoom]:
        require(r['identity']==pin and r['edition']==snapshot and r['attempt']==1 and
                r['engine']==PROFILES[r['profile']] and not r.get('error') and not r['errors']
                and not r['network'] and r['status'] in ('REVIEW','PASS'),'Browser evidence mismatch')
        for t in r['targets']:
            require(not t.get('error') and t.get('name'),'Missing accessible target')
            if t.get('file'):
                ratios.append(contrast(folder,t))
            else:
                require('"' in t['name'] and t['controls'] and all(n==1 for _,n in t['controls']),'ARIA reference')
    for r,_ in profile_rows:
        expected=[(stage,t['target'][0],t['id']) for stage in ('home','dialog')
                  for t in targets[r['profile']][stage]['rows']]
        actual=[(t['stage'],t['sel'],'color-contrast' if t.get('file') else 'aria-valid-attr-value')
                for t in r['targets']]
        require(actual==expected,'Missing follow-up for axe target')
        require(r['group'][0]=='group' and r['group'][1].strip() and r['dialog'].startswith('- dialog "'),'Dialog or group')
        require(len(r['popups'])==3 and all(p['focus'] and p['returned'] and p['name'].startswith('- dialog "')
                                          for p in r['popups']),'Popup focus or name')
        if r['profile']!='desktop':
            require(r['returned'],'Mobile focus return')
    require(close[0]['profile']=='desktop' and close[0]['restored'] and close[0]['closed'],'Keyboard Close')
    require(zoom[0]['profile']=='webkit' and len(zoom[0]['targets'])==2,'WebKit enlargement')
    for target in zoom[0]['targets']:
        visible=zoom[0][target['sel']]
        require(visible[0] and visible[1] and visible[2].strip(),'Unreachable enlarged control')
    ratios.extend(navigation)
    require(len(ratios)>=26,'Contrast sample count')
    layouts(log)
    print('PASS saved Chromium and WebKit, focus, ARIA, 5 layouts,',len(ratios),'contrast samples, minimum',round(min(ratios),3))


def layouts(log):
    sizes=[json.loads(x) for x in log.read_text().splitlines() if x.startswith('{"engine"')]
    overflow=[(x['engine'],x['width'],x['scale'],x['details']['overflow']) for x in sizes if x['details']['overflow']]
    if overflow:
        raise LayoutFailure(overflow,log,sizes)
    require(len(sizes)==5 and {(r['engine'],r['width'],r['scale']) for r in sizes}==LAYOUTS
            and all(not r['details']['overflow'] for r in sizes),'Responsive layouts')

def keyboard(rows, pin):
    tests=[r for r in rows if r['id'] in ('G5.keyboard','G5.zoom','G5.reflow')]
    require(len(tests)==9 and {(r['profile'],r['id']) for r in tests}==
            {(p,'G5.'+k) for p in PROFILES for k in ('keyboard','zoom','reflow')},'Keyboard matrix')
    for r in tests:
        layout=r['layout']
        require(not r.get('error') and not r.get('reason') and
                (r['id']!='G5.zoom' or float(r['scale'])==2) and
                (r['id']!='G5.reflow' or layout['width']==320),'Incomplete keyboard evidence')
        require(r['identity']==pin and r['attempt']==1 and r['engine']==PROFILES[r['profile']]
                and not r['errors'] and not r['network'] and r['status'] in ('PASS','BLOCKED')
                and r['skip']['focused'] and r['active']==r['skip']['target']=='rh-query'
                and r['dismissed'] and r['restored'] and r['tabStops'] and all(x[1] for x in r['tabStops'])
                and layout['rtl'] and not layout['overflow'] and not layout['small'],'Keyboard journey')
        for stage in ['home','dialog']:
            require(not r[stage]['violations'] and all(x['id'] in ('color-contrast','aria-valid-attr-value')
                    for x in r[stage]['incomplete']),'Unresolved accessibility rule')

def regression(report, facts):
    tests=report['tests']
    require(report['status']=='pass' and report['execution']=='complete' and not report['errors']
            and len(tests)==len({r['id'] for r in tests})==51 and sum(r['control'] for r in tests)==24
            and all(r['attempt']==1 and r['status']=='pass' for r in tests),'Regression coverage')
    require(len(facts)==18 and 'R12' in facts and all(x['status']=='PASS' for x in facts.values()),'Factual coverage')

def locked(root, group):
    entry=load(HERE/'qa_inputs.json')[group]
    observed={n:digest(root/n) for n in entry['paths']}
    require(g1.digest(g1.canonical(observed))==entry['sha256'],'Changed independent QA '+group)
    return entry['sha256']


def package(folder, expected):
    raw=g1.read(folder/'release.json')
    require(digest(folder/'release.json')==g1.digest(raw)==expected['pin'],'Manifest mismatch')
    final,manifest,inventory=g1.check_package(folder,proposal=True)
    require(final==g1.projected_manifest(raw) and manifest['commit']==expected['commit']
            and manifest['snapshot']==expected['snapshot'] and manifest['google_accounts'] is True
            and manifest['email_accounts'] is True,'Wrong package or account configuration')
    return dict(pin=expected['pin'],commit=manifest['commit'],snapshot=manifest['snapshot'],
                inventory=inventory,projected=g1.digest(final))


def matrix(rows, count, item, label):
    require(len(rows)==count and len({(r['profile'],r['id']) for r in rows})==count
            and {r['profile'] for r in rows}==set(PROFILES) and all(
                r['status']=='PASS' and r['attempt']==1 and r['identity']==item['pin']
                and r['edition']==item['snapshot'] and not r.get('errors') for r in rows),label)


def journeys(folder, item, timings):
    for name,count in [('witness',63),('focused',9),('search',3)]:
        matrix(lines(folder/(name+'.jsonl')),count,item,name)
    previews=[r for r in lines(folder/'access.jsonl') if r['id'].startswith('U6.')]
    matrix(previews,6,item,'PDF preview and recovery')
    matrix(timings,18,item,'User-visible timing coverage')
    budgets=dict(P1=3000,P2=2000,P3=1000,P4=1000,P5=3000,P6=3000)
    for r in timings:
        require(0<r['ms']<=budgets[r['id']],r['id']+' latency '+str(r['ms']))
    require(all(0<r['ms']<=3000 for r in previews if r['id']=='U6.preview'),'Preview budget')
    print('PASS 72 navigation, 3 search, 6 preview and 18 timing observations')


def account_results(folder):
    rows=lines(folder/'events.jsonl')
    for name,count in [('U2',12),('U3',5),('G6',10)]:
        batch=[r for r in rows if r['id'].startswith(name+'.')]
        require(len(batch)==len({r['id'] for r in batch})==count and all(
                r['attempt']==1 and r['status']=='PASS' and not r.get('errors') for r in batch),name)
    for r in rows:
        if r['id'] in ('U3.R17','U3.W05','U3.R25'):
            require(0<r['observed']['attempts'][0]['display_ms']<=15000,'Search latency')


def switch_pair(items, folders):
    # Code-only builds share an edition. The pinned manifests and actual
    # inventories must still distinguish the two independently checked releases.
    candidate, rollback = items['candidate'], items['rollback']
    require(all(candidate[k] != rollback[k] for k in ('pin','projected','inventory')),
            'Switch requires two distinct releases')
    if candidate['snapshot'] == rollback['snapshot']:
        manifests = [load(folders[role]/'release.json') for role in ROLES]
        require(manifests[0]['citations'] == manifests[1]['citations'],
                'Code-only release changed its citation register')


def transitions(data, pair, *, archived=False):
    if archived:
        # Only the locked historical pair predates the release field.
        require(pair['candidate']['snapshot']!=pair['rollback']['snapshot'],'Ambiguous archive')
    require(set(data)=={'promote','rollback','failed-start'} and data['failed-start']['held_previous']
            and all(x['status']=='PASS' and x['same_user'] and x['answered']==6 and not x['http_errors']
                    and x['edition']==pair['candidate' if key=='promote' else 'rollback']['snapshot']
                    and ((archived and 'pin' not in x) or
                         x.get('pin')==pair['candidate' if key=='promote' else 'rollback']['pin'])
                    and not x['destination_mismatches'] and x['browser_samples']>0
                    and all(x['phases'][phase]>0 for phase in ('before','during','after'))
                    for key,x in data.items()),'Pair transition evidence')


def history(root, items):
    """One-time import of independently reviewed Step 3 and 4B sources only."""
    qa=root/'reader-rollback-acceptance'
    first=root/'reader-step3'
    final=root/'reader-step3-final'
    devices=root/'reader-step4b'
    proof=locked(root,'archive')
    targets={r['profile']:r for r in lines(final/'browser/accessible.jsonl')}
    regression(load(first/'regression/results.json'),load(first/'facts.json')['items'])
    require(max(r['ms'] for r in load(first/'facts.json')['items'].values())<=15000,'Weekly latency')
    print('PASS reused 51 historical regressions, 24 controls, 18 factual cases')
    keyboard(lines(final/'browser/access.jsonl'),items['candidate']['pin'])
    earlier=load(first/'results.json')
    journeys(first/'browser',earlier['identity']['candidate'],
             lines(first/'browser/timing.jsonl')+lines(first/'remaining/timing.jsonl'))
    account_results(first/'accounts')
    require(max(earlier['timing_ms']['P8_controls_only'])<=10000,'Map controls')
    records={}
    for role in ROLES:
        item=items[role]
        record=final/'acceptance.json' if role=='candidate' else qa/'rollback.acceptance.json'
        for path,h in load(record)['historical_evidence_sha256'].items():
            require(digest(Path(path))==h,'Changed acceptance evidence '+path)
        old=load(qa/(role+'.checks.json'))
        require(old['manifest_sha256']==item['pin'] and old['acceptance_sha256']==digest(record)
                and old['decision']=='NO-GO' and old['status']==dict(
                    release_qa='PASS',manual_accessibility='PASS',recovery='PASS',rollback='PASS',
                    **dict.fromkeys(SUPPLEMENTARY,'BLOCKED')),'Invalid historical reuse')
        if role=='candidate':
            base=devices/'candidate'
            close=(lines(devices/'forward/manual.jsonl')[0],devices/'forward')
            zoom=(lines(devices/'keys/manual.jsonl')[1],devices/'keys')
            log=final/'run.log'
        else:
            base=qa/'rollback'
            close,zoom=[(r,base) for r in lines(base/'extra.jsonl')]
            log=qa/'rollback.log'
            for key,n in [('witness',63),('focused',9)]:
                matrix(lines(base/(key+'.jsonl')),n,item,key)
            menu=lines(base/'menu.jsonl')
            require(len(menu)==6 and all(r['passage'] and r['status']=='PASS' for r in menu),'Fallback')
        browser([(r,base) for r in lines(base/'manual.jsonl')],close,zoom,log,item['pin'],item['snapshot'],targets)
        records[role]=record.read_bytes()
    transitions(load(qa/'transitions.json'),items,archived=True)
    print('PASS prior recovery and pair rehearsal')
    return proof,records


def save(path,value):
    with path.open('xb') as stream:
        stream.write(g1.canonical(value)+b'\n')


def reviewed_pair(items, baseline):
    return all(all(items[role][k]==baseline[key][k] for k in ('pin','snapshot','commit','inventory'))
               for role,key in zip(ROLES,('candidate','previous')))


def issue(out, folders, items, report, records):
    """Write a complete pair only after all checks. Output has no trust privileges."""
    pair={role:items[role]['projected'] for role in ROLES}
    result=load(report)
    require(set(result['status'])==g1.REQUIRED_QA and set(result['status'].values())=={'PASS'} and
            result['decision']=='GO' and not result['errors'] and result['packages']==items
            and result['policy']==g1.QA_POLICY and result['production_authorized'] is False,
            'No complete qualification')
    regression_result = result.get('reader_regression', {})
    log = 'reader-regression.log'
    require(regression_result.get('status') == 'PASS'
            and regression_result.get('candidate') == items['candidate']['pin']
            and regression_result.get('sha256') == result.get('files', {}).get(log)
            == digest(report.parent/log), 'Missing or changed Reader regression evidence')
    proof=digest(report)
    stage=out/'unverified'
    stage.mkdir()
    for role,pin in pair.items():
        item=items[role]
        raw=(folders[role]/'release.json').read_bytes()
        require(g1.digest(raw)==item['pin'],'Package changed')
        record=records.get(role) or g1.canonical(dict(manifest_sha256=item['pin'],commit=item['commit'],
            historical_evidence_sha256={str(report):proof},application='GO',production_authorized=False))
        (stage/(pin+'.pending.json')).write_bytes(raw)
        (stage/(pin+'.acceptance.json')).write_bytes(record)
        save(stage/(pin+'.checks.json'),dict(policy=g1.QA_POLICY,pair=pair,qualification_sha256=proof,
             manifest_sha256=item['pin'],acceptance_sha256=g1.digest(record),decision='GO',errors=[],
             status=result['status']))
    for pin in pair.values():
        g1.check_pair(pin,lambda name:g1.read(stage/name))
    stage.rename(out/'handoff')


def history_map_replacements(log, edition):
    # The locked observer identifies outgoing top-level goto/reload actions.
    # In-page history can replace the child map while the dashboard stays open.
    actions, documents, transfers, responses = {}, {}, {}, {}
    finished, failed, replaced, retired = {}, set(), {}, {}
    teardown = float('inf')
    for seq, _time, action, _generation, event, *record in lines(log):
        if event == 'action' and record[0] in ('goBack', 'goForward'):
            actions[action] = seq
        elif event == 'start' and record[3] == 'GET' and record[5] == 'document':
            request, frame, owner, _method, url, *_fields = record
            transfers[request] = seq, action, frame, owner, url
        elif event == 'response':
            responses[record[0]] = seq, record[1], record[4]
        elif event == 'finished':
            finished[record[0]] = seq
        elif event == 'failed':
            failed.add(record[0])
        elif event == 'detach':
            retired.setdefault(record[1], seq)
        elif event == 'teardown':
            teardown = min(teardown, seq)
        elif event == 'commit':
            frame, old, new, parent, url, request = record
            retired.setdefault(old, seq)
            current = urlsplit(url)
            documents[new] = frame, parent, current
            if (retired[old] != seq or action not in actions or old not in documents or parent not in documents
                    or request not in transfers):
                continue
            old_frame, old_parent, prior = documents[old]
            dashboard = documents[parent][2]
            origin = current.scheme, current.netloc
            started, transfer_action, transfer_frame, owner, requested_url = transfers[request]
            if (actions[action] < started < seq and transfer_action == action
                    and transfer_frame == old_frame == frame and owner == old and requested_url == url
                    and old_parent == parent
                    and current.path == prior.path == '/govmap-focus.html'
                    and dashboard.path == '/municipalities/ask'
                    and origin == (prior.scheme, prior.netloc) == (dashboard.scheme, dashboard.netloc)):
                replaced[old, seq] = actions[action], origin, request, started, new, parent
    verified = {}
    for key, (action, origin, request, started, viewer, dashboard) in replaced.items():
        response, status, response_edition = responses.get(request, (0, None, None))
        end = min(teardown, retired.get(viewer, teardown), retired.get(dashboard, teardown))
        if (started < response <= key[1] < finished.get(request, 0) < end
                and request not in failed and (status, response_edition) == (200, edition)):
            verified[key] = action, origin
    return verified


def replaced_map_read(r, replacements, edition):
    replaced = replacements.get((r['own'], r['document_end']))
    if not replaced:
        return False
    action, origin = replaced
    url = urlsplit(r['url'])
    failed = r.get('fail', 0)
    correct_response = ('http' not in r or (r['http'], r.get('edition')) == (200, edition))
    return (r['start'] < failed and action <= failed <= r['document_end']
            and (r['parent_end'] is None or r['document_end'] < r['parent_end'])
            and (url.scheme, url.netloc) == origin
            and url.path in ('/local-osm.json', '/context-api/resident-geography')
            and r['typ'] == 'fetch' and r.get('error') in ('net::ERR_ABORTED', 'cancelled')
            and correct_response)


def network(root,out,item,*,unified_reader=False):
    # Use the passive observer's document ownership, not the current page URL.
    locked(root,'fixtures')
    spec=importlib.util.spec_from_file_location('observer',root/'reader-rollback-acceptance/qa/net.py')
    observer=importlib.util.module_from_spec(spec)
    os.environ.update(Z=str(out),SNAP=item['snapshot'])
    spec.loader.exec_module(observer)
    logs=list(out.glob('browser/*-watch/network/*.jsonl'))
    require(logs,'Missing request observer')
    interrupted=outgoing=unfinished=map_cancellations=0
    for f in logs:
        replacements = (history_map_replacements(f, item['snapshot'])
                        if unified_reader and f.parent.parent.name == 'witness-watch' else {})
        for r in observer.extract(f):
            path=urlsplit(r['url']).path
            require(r['method']=='GET' and r.get('http',0)<400,'Required request failed '+path)
            if r.get('fail') and r['navigation'] and r['parent_end'] and r['navigation'][0]<=r['fail'] and (
                    r['start']<r['parent_end'] and r['error'] in ('net::ERR_ABORTED','cancelled')):
                outgoing+=1
            elif replaced_map_read(r, replacements, item['snapshot']):
                map_cancellations+=1
            elif f.parent.parent.name=='access-watch' and path=='/question-source-page' and (
                    r.get('error') in ('net::ERR_FAILED','Blocked by Web Inspector')):
                interrupted+=1
            elif not r.get('fail') and not r.get('done') and r['teardown']<10**10 and (
                    f.parent.parent.name in ('keys-watch','search-delivery-watch') and
                    path in ('/_account/session','/context-api/resident-geography')):
                # These journeys end on keyboard focus, not on a map or account operation.
                unfinished+=1
            else:
                require(r['replacement'] and r.get('error') in ('net::ERR_ABORTED','cancelled'),
                        'Unresolved required request '+path)
    require(interrupted==3,'Missing injected preview failures')
    print('Request observations',outgoing,'outgoing cancellations,',interrupted,
          'injected interruptions,',map_cancellations,'outgoing map cancellations,',
          unfinished,'background reads unfinished at teardown')


def evaluate_browser(out,item,*,current=True,unified=False):
    base=out/'browser'
    run=load(base/'run.json')
    require(run['cleanup'] and not run['identity']['development'] and
            run['identity']['manifest_sha256']==item['pin'],'Private browser identity or cleanup')
    def rows(name):
        return lines(base/(name+'.jsonl'))
    journeys(base,item,rows('timing'))
    keyboard(rows('access'),item['pin'])
    close,zoom=rows('extra')
    audit=rows('accessible')
    require(len(audit)==3 and all(r['identity']==item['pin'] and not r['errors']
            and all(t['group']=='incomplete' for k in ('home','dialog') for t in r[k]['rows'])
            for r in audit),'Targeted axe follow-up missing or failed')
    browser([(r,base) for r in rows('manual')],(close,base),(zoom,base),out/'run.log',
            item['pin'],item['snapshot'],{r['profile']:r for r in audit},
            navigation=navigation_contrast(base,item,unified=unified) if current else ())
    require(not run['failures'],'Incomplete browser tasks '+str(run['failures']))


def govmap_warning(warning):
    """Only direct SDK responses with an independently observed working map."""
    kind,code=warning.get('kind'),warning.get('status')
    require(warning.get('host')=='www.govmap.gov.il' and
            kind in ('public','authenticated','provider account','national layer','address autocomplete','other provider')
            and type(code) is int and 500<=code<600, 'Unexpected provider warning')
    require(warning.get('provider')=='govmap' and type(warning.get('background')) is int
            and warning['background'] in (0,1) and all(warning.get(k) is True for k in ('image','geometry','layers')),
            'Missing native map or selection')
    gets=warning.get('catalogue')
    require(type(gets) is list and all(type(status) is int for status in gets) and 200 in gets,
            'Missing successful catalogue response')
    if kind in ('public','authenticated'):
        require(code==502 and warning.get('rejection') is True and
                gets==([502,200] if kind=='public' else [200,502]),'Unverified catalogue HTTP failure')
    else:
        require(warning.get('rejection') is False,'Unrelated exception')
    return kind,code


def nearby_evidence(row, item):
    attempts=row['attempts']
    require(row['status']=='PASS' and row['workflow'] and row['injected'] and
            row['identity']==item['pin'] and row['edition']==item['snapshot'] and
            1<=len(attempts)<=2 and not row['unresolved'],'SDK recovery or unresolved map failure')
    require('recovery' not in row,'Unexpected HTTP replay')
    for n,a in enumerate(attempts,1):
        require(a['attempt']==n and a['injected'] and not a['errors'] and not a['unresolved']
                and 0<a['controls']<=10000 and a['street']>a['streetBeforeReopen']>0
                and (a['replaced'] or a['cache']),'Incomplete SDK attempt')
        proofs=a['proofs']
        details=list(a['errorsDetail'])
        for req in a['requests']:
            if 'warning' not in req:
                continue
            kind,code=govmap_warning(req['warning'])
            require(req.get('kind')==kind and req.get('status')==code and req.get('complete') and
                    'failure' not in req,'Detached GovMap warning')
            if kind not in ('public','authenticated'):
                continue
            rejected=[e for e in details if e in (['AxiosError','HTTP 502'],['Unhandled Promise Rejection','HTTP 502'])]
            require(rejected,'Missing GovMap HTTP error')
            details.remove(rejected[0])
        require(len(proofs)==len(details) and all(e in (
            ['CanceledError','canceled'],['Unhandled Promise Rejection','CanceledError: canceled'])
            for e in details),'Unexpected map exception')
        require((None in proofs)==(n<len(attempts)),
                'Unproven catalogue cancellation or unexpected replay')
        for i,proof in enumerate(proofs):
            if proof is None:
                continue
            public=[v for v in a['requests'] if v.get('cancellation')==i]
            require(len(public)==1 and public[0]['kind']=='public' and 'status' not in public[0]
                    and public[0]['failure'] and proof['public']=='cancelled'
                    and 200<=proof['authenticated']<300 and proof['provider']=='govmap'
                    and proof['background']=='street','Missing catalogue replacement evidence')
        for req in a['requests']:
            status=req.get('status',0)
            diagnostic=status==401 and req.get('kind') in ('provider account','connectivity probe')
            require(status<400 or diagnostic or 'warning' in req,'Unexpected map HTTP failure')
            if not req.get('failure'):
                continue
            if diagnostic and req['failure'] in ('net::ERR_ABORTED','cancelled'):
                continue
            if 'cancellation' in req:
                require(req.get('kind')=='public' and 'status' not in req and
                        0<=req['cancellation']<len(proofs),'Unmatched public cancellation')
                continue
            require(any(v.get('responseOrder',0)>req['failureOrder'] and v['pathHash']==req['pathHash']
                        and v.get('kind')==req.get('kind') and 200<=v.get('status',0)<300
                        and v.get('complete') and not v.get('failure') for v in a['requests']),
                    'Missing successful response after request failure')


def layer_evidence(row,item):
    require(row['identity']==item['pin'] and row['edition']==item['snapshot'] and
            row['end']['provider']=='govmap' and row['pin']['center'] and
            len(row['proofs'])==len(row['exceptions'])==row['publicFailures'],
            'Missing GovMap layer identity or cancellation evidence')
    require(all(name in ('CanceledError','Unhandled Promise Rejection') for name in row['exceptions'])
            and all(proof and proof['public']=='cancelled' and proof['provider']=='govmap'
                    and proof['background']=='street' and 200<=proof['authenticated']<300
                    for proof in row['proofs']),'Unproven layer catalogue replacement')


def national_journey(row,item):
    require(row.get('pass') is True and 'error' not in row and 'discarded' not in row,
            'Incomplete national layer journey')
    if 'first' in row or 'rechecked' in row:
        first=row.get('first')
        require(isinstance(first,dict) and not {'pass','error','first','rechecked','proofs'} & first.keys()
                and first.get('discarded')==row.get('rechecked') and row.get('rechecked') in [
                    dict(phase=phase,completed=[200,200],background='street',geometry=True,layers=True,
                         provider='govmap',activeSelection=phase=='area')
                    for phase in ('records','area')]
                and len(first['exceptions'])==1 and first['exceptions'][0] in ('CanceledError','Unhandled Promise Rejection')
                and not row['exceptions'] and not row['publicFailures'] and not row['proofs']
                and all(first[key]==row[key] for key in ('profile','mode','mapSha','identity','edition'))
                and first['pin']['center']==row['pin']['center'], 'Unverified catalogue replay')
        for attempt in (first,row):
            require(not attempt.get('warnings') and attempt['end']['provider']=='govmap'
                    and attempt['end']['status']=='rendered' and attempt['end']['sdk']
                    and attempt['navigation']==1 and attempt['events']
                    and all(type(e[2]) is int or e[3] in ('directory replacement','diagnostic','injected')
                            for e in attempt['events']), 'Other failure during catalogue replay')
        check_national_actions(first,item,discarded=True)
    check_national_actions(row,item)


def check_national_actions(row,item,*,discarded=False):
    warnings=[govmap_warning(w) for w in row.get('warnings',[])]
    errors=list(row['exceptions'])
    for kind,code in warnings:
        if kind in ('public','authenticated'):
            require('catalogue HTTP 502' in errors,'Missing SDK HTTP rejection')
            errors.remove('catalogue HTTP 502')
    if discarded:
        require(row['identity']==item['pin'] and row['edition']==item['snapshot'] and row['pin']['center'],
                'Different discarded map')
    else:
        layer_evidence(dict(row,exceptions=errors),item)
    require(row['same'] and row['pin']['center']==row['end']['center'] and
            row['end']['layers']==['michrazim'] and row['selected']=='true','Map restoration')
    if row['mode']=='recovery':
        require(row['blocked'] and row['failed']['center']==row['pin']['center'] and
                'michrazim' not in row['failed']['layers'] and row['warning'],'Missing controlled layer outage')
    for host,key,code,reason,*order in row['events']:
        if host=='127.0.0.1':
            require(type(code) is int and code<400, 'Reader request failed')
            continue
        require(host.endswith('.gov.il'),'Unexpected map host')
        if type(code) is int:
            if code<400 or (code==401 and reason in ('provider account','connectivity probe')):
                continue
            require(host=='www.govmap.gov.il' and (reason,code) in warnings,'Unexpected map HTTP failure')
            warnings.remove((reason,code))
        elif reason=='directory replacement':
            require(host=='www.govmap.gov.il' and key==hashlib.sha256(b'/api/layers-catalog/catalog').hexdigest()
                    and code in ('net::ERR_ABORTED','cancelled') and len(order)==2 and
                    all(type(n) is int for n in order) and 0<order[0]<order[1], 'Unproven directory replacement')
        elif reason=='directory recovery':
            require(host=='www.govmap.gov.il' and key==hashlib.sha256(b'/api/layers-catalog/catalog').hexdigest()
                    and code in ('net::ERR_ABORTED','cancelled') and len(order)==3
                    and all(type(n) is int for n in order) and 0<order[0]<order[1]<order[2]
                    and row['events'].count([host,key,502,'other provider'])==1
                    and sum(e[3]==reason for e in row['events'])==1,'Unproven directory recovery')
        elif row.get('warnings'):
            require(reason in ('diagnostic','catalogue cancellation','injected'), 'Unrelated request failure')
    require(not warnings,'Unmatched map warning')
    if row.get('warnings'):
        require(sorted(e[1] for e in row['events'] if e[3]=='injected')==sorted(row['blocked']),
                'Unmatched outage')


def fresh_maps(out,item):
    folder=out/'browser'
    docs=lines(folder/'dashboard.jsonl')
    require(len(docs)==3 and {r['profile'] for r in docs}==set(PROFILES) and all(
        r['status']=='PASS' and r['attempt']==1 and not r['errors'] and r['identity']==item['pin']
        and sorted(x['pages'] for x in r['pdf'])==[0,15] for r in docs),'Dashboard links')
    maps=lines(folder/'map.jsonl')
    require(len(maps)==6 and {(r['profile'],r['mode']) for r in maps}==
            {(p,k) for p in PROFILES for k in ('normal','recovery')},'Map matrix')
    for r in maps:
        national_journey(r,item)
    nearby=lines(folder/'nearby.jsonl')
    require(len(nearby)==3 and {r['profile'] for r in nearby}==set(PROFILES),'Missing SDK journey')
    for r in nearby:
        nearby_evidence(r,item)
    controls=re.findall(r'map controls ms \w+ (\d+)',(out/'run.log').read_text())
    require(len(controls)>=3 and max(map(int,controls))<=10000,'Map controls budget')


def launch(log,command,env,allowed=(0,),*,cwd=None,timeout=None):
    print('Running',log,flush=True)
    with log.open('xb') as stream:
        result=subprocess.run(command,env=env,stdout=stream,stderr=subprocess.STDOUT,
                              cwd=cwd,timeout=timeout)
    require(result.returncode in allowed,'Execution failed, see '+str(log))


def packaged_tests(out, folders, python):
    # Run production's discovery command in the sealed site, without the
    # development checkout or a connected service in its environment.
    # Keep the nested test sockets within macOS's Unix socket path limit.
    with TemporaryDirectory(prefix='reader-package-tests-', dir='/tmp') as scratch:
        env = dict(HOME=scratch,TMPDIR=scratch,PATH='/usr/bin:/bin:/usr/sbin:/sbin',PYTHONUTF8='1')
        for role, folder in folders.items():
            site = folder/'site'
            deploy = site/'development/municipal_website/deployment'
            launch(out/(role+'-packaged-tests.log'),[python,'-B','-m','unittest','discover',
                   '-s',deploy,'-p','test_*.py'],env,cwd=site,timeout=60)


def reader_regression(root, out, candidate, item):
    """Run the full preview suite once per candidate, before either QA path."""
    checkout = HERE.parents[3]
    manifest = load(candidate/'release.json')
    files = manifest['files']
    assets = {'development/municipal_reader/site/'+name for name in
              ('reader.js', 'reader.css', 'ask-layout.js')}
    assets.update('development/municipal_website/site/'+name for name in
                  ('map-focus.js', 'govmap-focus.js', 'govmap-focus.html'))
    unified = manifest.get('unified_reader') is True
    if unified:
        # Use the QA checkout's published route list, never import candidate code.
        assets.update(runpy.run_path(str(HERE.parent/'macos/unified_site.py'))['PUBLIC'].values())

    def verify_assets():
        require(digest(candidate/'release.json') == item['pin'], 'Changed Reader candidate')
        for path in sorted(assets):
            require(path in files and digest(checkout/path) == files[path],
                    'Reader regression checkout differs from candidate: '+path)

    verify_assets()
    log = out/'reader-regression.log'
    fixture = Path(os.environ.get('MUNICIPAL_READER_QUESTIONS_FIXTURE',''))
    require(fixture.is_absolute() and fixture.is_file() and load(fixture).get('approved') is True,
            'Set MUNICIPAL_READER_QUESTIONS_FIXTURE to an approved Reader response')
    fixture_sha = digest(fixture)
    env = dict(os.environ, NODE_OPTIONS='', NODE_PATH=subprocess.check_output(
        ['npm','root','-g'], text=True).strip())
    env.setdefault('MUNICIPAL_PYTHON', str(root.parent/'katzrin-mac-8b/bf21-candidate-venv/bin/python'))
    env.setdefault('MUNICIPAL_READER_PREVIEW_CHECKOUT', str(root/'website-updates'))
    launch(log, ['node',checkout/'development/municipal_unified/check-regression.cjs','--full'], env)
    verify_assets()
    require(digest(fixture) == fixture_sha, 'Reader response fixture changed')
    output = log.read_text()
    passed = re.search(r'^Full Reader regression passed ([a-f0-9]{64}) ([a-f0-9]{64}) ([a-f0-9]{64})\n?\Z',
                       output, re.MULTILINE)
    require(passed and re.search(r'^[1-9]\d* matched approved references$', output, re.MULTILINE),
            'Incomplete Reader regression or missing approved comparison')
    source, version, edition = passed.groups()
    return dict(candidate=item['pin'], preview_source=source, preview_version=version,
                preview_edition=edition, unified_reader=unified, log=log.name,
                sha256=digest(log), questions_fixture_sha256=fixture_sha, status='PASS')


def private_environment(root):
    independent=root.parent/'reader-phase3b/municipal-website'
    def git(*args):
        return subprocess.check_output(['git','-C',independent,*args],text=True).strip()
    require(git('rev-parse','HEAD')=='db4c184db0934462a403de99221f33ec91a41906'
            and not git('status','--porcelain','--untracked-files=all','--','development/municipal_reader/verification',
                        'development/municipal_website/verification/weekly/questions.json'),'Changed independent tests')
    source=independent/'development/municipal_reader/verification'
    locked(root,'fixtures')
    return dict(os.environ,B=str(root),J=str(source/'p0'),K=str(source/'p1'),
                NODE_PATH=subprocess.check_output(['npm','root','-g'],text=True).strip(),
                NODE_OPTIONS='',RUNTIME=str(root/'specialist-preview/config.json'),PYTHONDONTWRITEBYTECODE='1')


def references(root,folder,item,out):
    # Independent QA controls the per-edition reference directory. Never take
    # reference answers from the package, or infer new abstentions from a run.
    previous=load(root/'reader-rollback-acceptance/identity.json')
    if item['snapshot'] in {previous[k]['snapshot'] for k in ('candidate','previous')}:
        cases=load(root/'reader-step3/qa/cases-step3.json')
        baseline=Path(previous['candidate']['path'])
        require(digest(baseline/'release.json')==previous['candidate']['pin'],'Missing factual baseline')
        original=load(baseline/'release.json')
        current=load(folder/'release.json')
        require(current['citations']==original['citations'],'Changed citation rules')
        if item['snapshot']!=cases['edition']:
            # The reviewed fallback has only surrounding JSON whitespace changes.
            key='resident/publishers.json'
            require((folder/'site'/key).read_bytes().strip()==(baseline/'site'/key).read_bytes().strip()
                    and digest(baseline/'site'/key)==original['files'][key],'Different publisher evidence')
            cases['edition']=item['snapshot']
        save(out/'cases.json',cases)
        return root/'factual-repair'
    # Future source editions need independently validated judgments. No CLI
    # override by a release author. Check the QA administrator's locked inputs.
    ref=g1.TRUST/'references'/item['snapshot']
    receipt=load(g1.trusted('references-'+item['snapshot']+'.json'))
    require(receipt['edition']==item['snapshot'] and receipt['files']==g1.inventory(ref)
            and receipt['decision']=='confirmed' and receipt['citations']==g1.digest(g1.canonical(
                load(folder/'release.json')['citations'])),'Independent source review required')
    require(load(ref/'cases.json')['edition']==item['snapshot'],'Incorrect reference edition')
    shutil.copyfile(ref/'cases.json',out/'cases.json')
    return ref


def fresh(root,folder,item,out,python,env):
    out.mkdir()
    refs=references(root,folder,item,out)
    env=dict(env,F=str(folder),Z=str(out),PIN=item['pin'],REFERENCES=str(refs))
    common=['--candidate',folder,'--runtime',env['RUNTIME']]
    cmd=[python,'-IB']
    # Always exercise the supplied standalone package, without an overlay.
    launch(out/'regression.log',[python,'-B',READER/'regression/run.py',*common,
           '--cases',out/'cases.json','--output',out/'regression'],env)
    report=load(out/'regression/results.json')
    require(report['identity']['manifest_sha256']==item['pin'] and not report['identity']['development']
            and report['identity']['models']==g1.MODELS and report['cases_sha256']==digest(out/'cases.json'),
            'Wrong regression inputs')
    # Claims deliberately exit 2 with REVIEW until independently scored below.
    launch(out/'weekly.log',cmd+[Path(env['K'])/'lab.py',*common,'--sha256',item['pin'],
           '--output',out/'weekly','claims'],env,(0,2))
    week=load(out/'weekly/run.json')
    require(all(week['cleanup'].values()) and not week['execution_errors'] and
            week['identity']['manifest_sha256']==item['pin'],'Incomplete factual execution')
    launch(out/'facts.log',cmd+[HERE/'fresh_suite.py','facts'],env)
    claims=lines(out/'weekly/claims.jsonl')
    require(max(r['ms'] for r in claims)<=15000,'Weekly performance')
    regression(report,load(out/'facts.json'))
    launch(out/'accounts.log',cmd+[HERE/'fresh_suite.py','accounts'],env)
    account_results(out/'accounts')
    launch(out/'run.log',cmd+[HERE/'browser_lab.py',*common,'--output',out/'browser','--sha256',
           item['pin'],'--workspace',root,'--reader',READER,'--full'],env)
    network(root,out,item,unified_reader=load(folder/'release.json').get('unified_reader') is True)
    from browser_lab import unified_topics
    evaluate_browser(out,item,current=True,unified=unified_topics(folder))
    fresh_maps(out,item)
    legacy=root/'reader-dec16/candidate'
    recovery=load(root.parent/'reader-rc/safeguards/recovery.json')
    expected=recovery['previous_backend']['manifest_sha256']
    require(digest(legacy/'release.json')==expected,'Missing independent backend recovery target')
    g1.check_package(legacy,proposal=True)
    launch(out/'restore.log',cmd+[HERE/'recovery_lab.py',out,folder,legacy,env['RUNTIME'],item['pin'],expected],env)
    result=load(out/'recovery.json')
    require(result['restored_candidate']['manifest_sha256']==item['pin'] and
            result['verified_restored_models']==g1.MODELS and all(result.values()),'Recovery failure')


def verified_rollback(root, item, evidence, *, unified=False, unified_reader=False):
    """Only reuse a former candidate backed by its enrolled, complete QA pair."""
    # Later editions have their own independently managed reference files.
    # The original report records only the locked baseline reference digest.
    baseline=load(root/'reader-rollback-acceptance/identity.json')
    if item['snapshot'] not in {baseline[k]['snapshot'] for k in ('candidate','previous')}:
        return None
    pin=item['projected']
    if not (g1.TRUST/(pin+'.checks.json')).is_file():
        return None
    if g1.mandatory_qa(pin)['candidate']!=pin:
        return None
    record=g1.load(g1.evidence(pin,pin+'.acceptance.json'))
    proof=g1.load(g1.evidence(pin,pin+'.checks.json'))['qualification_sha256']
    sources=record['historical_evidence_sha256']
    # Never import legacy archive results or choose a convenient local run.
    if len(sources)!=1 or proof not in sources.values():
        return None
    path=Path(next(iter(sources)))
    if path.name!='qualification.json' or root not in path.parents or not path.is_file():
        return None
    raw=g1.read(path)
    require(g1.digest(raw)==proof,'Changed prior qualification')
    prior=g1.load(raw)
    if ('archive' in prior or prior['packages']['candidate']!=item or
            any(prior[k]!=evidence[k] for k in ('policy','models','references'))):
        return None
    require(prior['decision']=='GO' and not prior['errors'] and prior['production_authorized'] is False
            and prior['status']==dict.fromkeys(g1.REQUIRED_QA,'PASS'),'Incomplete prior qualification')
    # If the test inputs or browser observers changed, exercise them again.
    if subprocess.run(['git','diff','--quiet',item['commit'],'--',str(READER),'qa_inputs.json',
                       'browser_lab.py','journeys_v2','disclosure_v2','timing.cjs','fresh_suite.py',
                       'recovery_lab.py'],cwd=HERE).returncode:
        return None
    saved=path.parent/'candidate'
    expected={k[len('candidate/'):]:v for k,v in prior['files'].items() if k.startswith('candidate/')}
    if not saved.is_dir() or not expected:
        return None
    require(g1.inventory(saved)==expected,'Changed rollback evidence')
    # Re-score the original observations. Only the slow browser and model
    # executions are reused. Both packages still run in the live rehearsal.
    regression(load(saved/'regression/results.json'),load(saved/'facts.json'))
    account_results(saved/'accounts')
    network(root,saved,item,unified_reader=unified_reader)
    evaluate_browser(saved,item,unified=unified)
    fresh_maps(saved,item)
    recovery=load(saved/'recovery.json')
    require(recovery['restored_candidate']['manifest_sha256']==item['pin'] and
            recovery['verified_restored_models']==evidence['models'] and all(recovery.values()),
            'Prior recovery incomplete')
    print('Reused verified rollback checks',item['commit'],proof,flush=True)
    return proof


def switch(root,folders,items,out,python,env):
    locked(root,'fixtures')
    locked(HERE,'switch_v2')
    observer=HERE/'switch_v2'
    source=root/'reader-step3/qa'
    dest=out/'qa/monitor'
    dest.mkdir(parents=True)
    for name in ['switches.py','stable.py','transition.cjs','fixture.py']:
        folder=observer if name in ('switches.py','transition.cjs') else source/'monitor'
        shutil.copyfile(folder/name,dest/name)
    save(out/'identity.json',dict(candidate=items['candidate'],previous=items['rollback']))
    # Supply only the independently pinned partner for the two-worker rehearsal.
    # The rollback checks the raw pages against its own edition and reference.
    env=dict(env,Z=str(out),F=str(folders['candidate']),H=str(folders['rollback']),
             MUNICIPAL_ARCHIVE_PARTNER=json.dumps([str(folders['candidate']),items['candidate']['pin']]))
    launch(out/'rehearsal.log',[python,'-IB',source/'rehearse.py'],env)
    launch(out/'receipts.log',[python,'-IB',observer/'receipts.py'],env)
    transitions(load(out/'receipts.log'),items)


def followup(root,items,folders,out,python,evidence):
    # A later scored attempt outranks the earlier positive record. Reconcile
    # it even when the same package is offered in a different role.
    entry=load(HERE/'qa_inputs.json')['followup']
    folder=root/entry['directory']
    paths={str(p.relative_to(root)):digest(p) for p in folder.rglob('*') if p.is_file()}
    require(g1.digest(g1.canonical(paths))==entry['sha256'],'Changed follow-up evidence')
    for role,item in items.items():
        if item['inventory']!=load(root/'reader-rollback-acceptance/identity.json')['candidate']['inventory']:
            continue
        print('Checking subsequent scored observations',folder)
        network(root,folder,item)
        try:
            evaluate_browser(folder,item,current=False)
        except LayoutFailure as original:
            # Only this immutable probe measured mid-zoom. Never catch a
            # failure from a current run or substitute an earlier passing log.
            if (original.overflow!=[('webkit',390,2,['HTML'])] or
                    load(folder/'browser/run.json')['failures']!=['check-reader-reflow.cjs']):
                raise
            evidence['reflow']=dict(original_failure=str(original),probe_sha256=entry['sha256'],
                                    investigation_sha256=locked(root,'reflow'),role=role)
            if 'archive' in evidence:
                env=private_environment(root)
                log=out/'reflow.log'
                launch(log,[python,'-IB',HERE/'browser_lab.py','--reflow-only','--candidate',folders[role],
                       '--runtime',env['RUNTIME'],'--output',out/'reflow','--sha256',item['pin'],
                       '--workspace',root,'--reader',READER],env)
                run=load(out/'reflow/run.json')
                require(run['cleanup'] and not run['failures'] and not run['identity']['development']
                        and run['identity']['manifest_sha256']==item['pin'],'Incomplete reflow check')
            else:
                # fresh() already required the complete current browser run.
                log=out/role/'run.log'
            layouts(log)
            evidence['reflow']['scored_log']=str(log)
            print('PASS five corrected reflow profiles. Preserved original failure:',original)


def qualify(args):
    root=args.workspace.resolve(strict=True)
    folders={k:getattr(args,k).resolve(strict=True) for k in ROLES}
    out=args.output.resolve()
    require(not any(f==out or f in out.parents for f in folders.values()),'Output inside package')
    require(all(not getattr(args,k).is_symlink() for k in ROLES),'Indirect package')
    out.mkdir(parents=True,exist_ok=False)
    evidence=dict(policy=g1.QA_POLICY,production_authorized=False,errors=[],packages={},
                  authentication='simulated provider',devices='Chromium and WebKit emulation')
    status=evidence['status']=dict.fromkeys(g1.REQUIRED_QA,'INCOMPLETE')
    path=out/'qualification.json'
    try:
        expected=load(args.identity)
        items=evidence['packages']
        for role in ROLES:
            items[role]=package(folders[role],expected['previous' if role=='rollback' else role])
            print(role,items[role]['pin'],'inventory verified',flush=True)
        switch_pair(items,folders)
        python=root.parent/'katzrin-mac-8b/bf21-candidate-venv/bin/python'
        packaged_tests(out,folders,python)
        models=Path(load(root/'specialist-preview/config.json')['models']).resolve(strict=True)
        evidence['models']=g1.model_inventory(models)
        evidence['references']=locked(root,'references')
        evidence['switch_v2']=locked(HERE,'switch_v2')
        evidence['reader_regression']=reader_regression(root,out,folders['candidate'],items['candidate'])
        baseline=load(root/'reader-rollback-acceptance/identity.json')
        records={}
        for role in ROLES:
            log=out/(role+'-oauth.log')
            launch(log,[python,'-IB',HERE/'oauth_fixture.py',
                   folders[role]/'site/development/municipal_website/deployment/macos'],os.environ)
            require(log.read_text().count('PASS browser and HTTP simulated')==2,'Missing provider host')
            print(role,'PASS simulated authentication on both test hosts')
        status['oauth_integration']='PASS'
        if reviewed_pair(items,baseline):
            evidence['archive'],records=history(root,items)
        else:
            env=private_environment(root)
            # Catch a failed switch before spending time on either standalone suite.
            switch(root,folders,items,out,python,env)
            fresh(root,folders['candidate'],items['candidate'],out/'candidate',python,env)
            from browser_lab import unified_topics
            proof=verified_rollback(root,items['rollback'],evidence,
                                    unified=unified_topics(folders['rollback']),
                                    unified_reader=load(folders['rollback']/'release.json').get('unified_reader') is True)
            if proof:
                evidence['rollback_qualification_sha256']=proof
            else:
                fresh(root,folders['rollback'],items['rollback'],out/'rollback',python,env)
        status.update(release_qa='PASS',recovery='PASS',rollback='PASS')
        if any(item['inventory']==baseline['candidate']['inventory'] for item in items.values()):
            followup(root,items,folders,out,python,evidence)
        status.update(mobile_chromium='PASS',mobile_webkit='PASS',automated_accessibility='PASS')
        for role in ROLES:
            require(package(folders[role],items[role])==items[role],'Package changed during qualification')
        evidence['files']=g1.inventory(out)
        require(set(status)==g1.REQUIRED_QA and set(status.values())=={'PASS'},'Missing mandatory result')
        evidence['decision']='GO'
        save(path,evidence)
        issue(out,folders,items,path,records)
    except Exception as exc:
        if isinstance(exc,LayoutFailure):
            status['automated_accessibility']='FAIL'
            if 'archive' in evidence:
                status.update(exc.mobile)
        evidence.update(decision='NO-GO',errors=[type(exc).__name__+' '+str(exc)])
        if path.exists():
            path.rename(out/'unissued.json')
        save(path,evidence)
        raise


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','rollback','identity','output'):
        parser.add_argument('--'+name,required=True,type=Path)
    parser.add_argument('--workspace',type=Path,default=HERE.parents[4])
    args=parser.parse_args()
    try:
        require(__debug__ and os.geteuid()!=0,'Run unprivileged with assertions enabled')
        qualify(args)
    except Exception as exc:
        print('NO-GO |',type(exc).__name__,exc)
        sys.exit(2)
    print('GO | automated pre-install QA only | no production authorization')
