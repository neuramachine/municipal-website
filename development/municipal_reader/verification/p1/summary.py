"""Require complete observations, correct identities and functional acceptance independently."""
from collections import Counter
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit
from catalogue import digest, load

DEVICES=('desktop','mobile','webkit')
MODES=('click','direct','selected','fragment','back','forward','refresh')


def rows(path):
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def judge(actual,required):
    counts=Counter(r.get('status','INCOMPLETE') for r in actual)
    keys=Counter((r.get('profile'),r['id']) for r in actual)
    wanted=Counter(required)
    complete=bool(wanted) and keys==wanted
    status=('FAIL' if counts['FAIL'] else 'INCOMPLETE' if not complete or counts['INCOMPLETE']
            else 'PASS' if set(counts)=={'PASS'} else 'BLOCKED')
    return dict(status=status,expected=sum(wanted.values()),observed=len(actual),
                missing=list((wanted-keys).elements()),unexpected=list((keys-wanted).elements()),counts=counts)


def summarize(candidate,root):
    pin=digest(candidate/'release.json')
    edition=load(candidate/'release.json')['snapshot']
    resident=candidate/'site/resident'
    t=load(resident/'timeline.json')
    results={}
    issues=[]
    def browser(folder,task):
        run=root/folder/'run.json'
        if not run.exists():
            issues.append('missing receipt '+folder)
            return []
        receipt=load(run)
        if (receipt['identity']['manifest_sha256']!=pin or not all(receipt['cleanup'].values())
                or receipt['execution_errors'] or task not in receipt['tasks']):
            issues.append('wrong receipt or execution error '+folder)
        observation=rows(root/folder/(task+'.jsonl'))
        if any(r['identity']!=pin or r['edition']!=edition for r in observation):
            issues.append('wrong browser edition '+folder)
        return observation
    def ids(names):
        return [(p,name) for p in DEVICES for name in names]
    def group(key,values,inventory):
        results[key]=judge([r for r in values if r['id'].startswith(key+'.')],inventory)

    navigation=browser('navigation','routes')+browser('focused','focused')
    targets={q['records'][0] for q in t['menu_questions'] if q['audience']=='decision' and q['records']}
    group('U4',navigation,ids(['U4.'+mode+'.'+k for mode in MODES for k in sorted(targets)]+['U4.history','U4.multiple']))
    addressable={m['kind']+'~'+m['id']:m['kind'] for m in t['menu_questions']}
    addressable.update({'question~'+q['id']:'question' for q in t['questions']})
    links=list(addressable)
    sample=list({v:k for k,v in addressable.items()}.values())
    records=[r['id'] for r in t['records']]
    scope=ids(['U7.optional'])
    for p in DEVICES:
        scope.extend((p,'U7.record.'+v) for v in (records if p=='desktop' else records[:3]))
        scope.extend((p,'U7.link.'+v) for v in (links if p=='desktop' else sample))
    group('U7',navigation,scope)
    group('U1',browser('devices','nearby'),ids(['U1.nearby']))
    access=browser('access','access')
    group('G5',access,ids(['G5.keyboard','G5.reflow','G5.zoom','G5.physical']))
    group('U6',access,ids(['U6.preview','U6.interrupted']))
    pages=rows(root/'pages.jsonl')
    publishers=load(resident/'publishers.json')
    inventory={(k,v['sha256']) for k,v in publishers.items()}
    archives={(r['doc'],r['sha']) for r in pages if r.get('doc')}
    warning_pages=[r for r in pages if r.get('page') and r['status']!='PASS']
    results['U6'].update(archives=len(archives),rendered=sum('render' in r for r in pages),
                         flagged=len(warning_pages),independent_pairs=len(rows(root/'pairs.jsonl')))
    if inventory!=archives:
        issues.append('incomplete archive')
    if any(r['status']=='FAIL' for r in pages):
        results['U6']['status']='FAIL'
    elif warning_pages and results['U6']['status']=='PASS':
        results['U6']['status']='BLOCKED'

    observations=browser('tasks','forms')
    form_ids=['G4.link.'+q['id'] for q in t['questions'] if any(p.get('service_link') for p in q['parts'])]
    form_ids.extend('G4.link.'+q['id'] for q in t['menu_questions'] if q['kind']=='service-question')
    group('G4',[r for r in observations if '.replay.' not in r['id']],ids(form_ids)+[('desktop','G4.submit')])
    results['G4']['replays']=Counter(r['status'] for r in observations if '.replay.' in r['id'])
    external=rows(root/'external/external.jsonl')
    path=root/'external/placements.json'
    destinations=load(path) if path.exists() else {}
    if not destinations or Counter(r['url'] for r in external)!=Counter(destinations.keys()):
        issues.append('incomplete destinations')
    # Cross-check the set of expected fallbacks separately from the browser.
    by_url={r['url']:r for r in external}
    dead,restricted={},{}
    for event in t['events'].values():
        source=event['source']
        if source.get('format')!='pdf' or not event.get('pages'):
            continue
        url=source.get('original_url','').split('#')[0]
        target=by_url.get(url,{})
        if target.get('status')=='FAIL':
            dead[url]=event['id']
        if not event.get('record') and target.get('status')=='BLOCKED' and any(
                code in target['reason'] for code in ('403','429')):
            restricted[urlsplit(url).netloc]=event['id']
    sample=ids(['U5.fallback.'+i for i in (*dead.values(),*restricted.values())])
    copies=judge(browser('fallback','fallback'),sample) if sample else None
    status='BLOCKED'
    if copies and copies['status']!='PASS':
        status=copies['status']
    results['U5']=dict(status=status,fallbacks=copies,checks=Counter(r['status'] for r in external),
                        attempted=sum(bool(r.get('attempt')) for r in external),destinations=len(destinations),
                        reason='Body matches attest transport only. Require reviewed content and fallback coverage.')
    claims=browser('weekly','claims')
    catalog=root/'catalogue.json'
    results['G7']=dict(status='INCOMPLETE')
    if catalog.exists():
        c=load(catalog)
        if c['manifest']!=pin or Counter(r['id'] for r in claims)!=Counter(c['controls'].keys()):
            issues.append('unbound reference comparison')
        if c['graph']['status']!='PASS':
            results['U7']['status']='FAIL'
        results['U7']['graph']=c['graph']['status']
        results['G7']=dict(status=c['status'],controls=Counter(r['status'] for r in c['controls'].values()))
    return dict(candidate=pin,edition=edition,requirements=results,inventory_errors=issues,
                decision='NO-GO' if issues or any(r['status']!='PASS' for r in results.values()) else 'PASS')


if __name__=='__main__':
    candidate,root=map(Path,sys.argv[1:])
    report=summarize(candidate,root)
    with (root/'p1.json').open('x') as f:
        json.dump(report,f,indent=2)
    print(report['decision'],report['inventory_errors'])
    for key,row in report['requirements'].items():
        print(key,row['status'],row.get('counts') or row.get('checks') or row.get('controls'))
    sys.exit(2 if report['decision']!='PASS' else 0)
