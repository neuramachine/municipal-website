"""Structural checks and a fail-closed comparison to a reviewed Reader edition."""
import argparse
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]/'municipal_website'))
from reader_relationships import check_topics

# Approval belongs to the exact historical review, never to a new snapshot.
REVIEW='2f37d7e4535728ade0e437b88db8cff8c3ce5e647607902368b3ffe0f9807a15'


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as f:
        return file_digest(f,'sha256').hexdigest()


def issue_errors(q,records,issues,decision=False):
    # A resident-only answer may cite a decision belonging to its own project.
    # A project navigation action always needs a resolvable project.
    errors=[]
    issue=q.get('issue')
    if not issue and decision:
        errors.append('project required for progress navigation')
    elif issue and (issue not in issues or issues[issue]['city']!=q['city']):
        errors.append('unknown or foreign project')
    for record in q['records']:
        target=records.get(record,{}).get('issue')
        if not target or target not in issues or issues[target]['city']!=q['city']:
            errors.append('invalid record or project '+record)
    return errors


def graph(t,p):
    errors=[]
    def index(rows):
        ids={r['id']:r for r in rows}
        if len(ids)!=len(rows):
            errors.append('duplicate id')
        return ids
    issues=index(t['issues'])
    records=index(t['records'])
    questions=index(t['questions'])
    episodes=index(p['episodes'])
    try:
        check_topics(p['topic_graph'],{k:v['municipality_id'] for k,v in episodes.items()})
    except (ValueError,KeyError) as e:
        errors.append(str(e))
    for key,r in records.items():
        e=t['events'].get(r['milestone'],{})
        if (r['issue'] not in issues or e.get('issue')!=r['issue'] or e.get('record')!=key or
                key not in episodes or episodes[key]['municipality_id']!=issues[r['issue']]['city']):
            errors.append('invalid milestone '+key)
    for link in t['links']:
        for endpoint in ('src','dst'):
            if link[endpoint] not in t['events'] or link['issue'] not in issues:
                errors.append('invalid history edge '+link[endpoint])
    rows={};optional=[]
    for m in t['menu_questions']:
        k=m['kind']+'~'+m['id']
        if k in rows:
            errors.append('duplicate menu '+k)
        rows[k]=m
        if m['kind']=='question' and m['id'] not in questions:
            errors.append('no question '+k)
        errors.extend(k+' '+s for s in issue_errors(m,records,issues))
    for key,q in questions.items():
        m=rows.get('question~'+key,{})
        errors.extend(key+' '+s for s in issue_errors(q,records,issues,m.get('audience')=='decision'))
        if not q['issue']:
            optional.append(dict(id=key,records=q['records'],audience=m.get('audience')))
        if m and (m['city']!=q['city'] or m['title']!=q['title']):
            errors.append('menu identity '+key)
    return dict(questions=len(questions),menu=len(rows),records=len(records),issues=len(issues),
                question_records=sum(len(q['records']) for q in questions.values()),
                menu_records=sum(len(m['records']) for m in rows.values()),optional=optional,
                rule='An issue may be null only without a project action. Every record must resolve to a same-city issue.',
                status='FAIL' if errors else 'PASS',errors=errors)


def normalized_nav(items):
    return [[name,urlsplit(url).path,urlsplit(url).query,urlsplit(url).fragment] for name,url in items]


def compare(actual,ref):
    def sources(r):
        return [(s['doc'],s['page'],s['hash']) for s in r['sources']]
    return dict(query=actual.get('q')==ref['q'],answer=actual.get('answers')==ref['answers'],
                state=actual.get('state')==ref['status'],sources=sources(actual)==sources(ref),
                bindings=actual.get('statements')==ref['statements'],
                navigation=normalized_nav(actual.get('nav',[]))==normalized_nav(ref['nav']))


def evaluate(args):
    pins=load(HERE.parent/'regression/cases-v2.json')
    if any(digest(args.audit/name)!=pins['review']['audit'][name] for name in ('references.json','weekly.jsonl')):
        raise ValueError('Unreviewed audit references')
    if digest(args.acceptance/'validation.json')!=REVIEW:
        raise ValueError('Unknown abstention review')
    review=load(args.acceptance/'validation.json')
    cases=load(args.audit/'references.json')['items']
    def verified(folder,pin):
        if digest(folder/'release.json')!=pin:
            raise ValueError('Wrong package')
        m=load(folder/'release.json')
        files={k:v for k,v in m['files'].items() if k.startswith('resident/')}
        for k,h in files.items():
            if digest(folder/'site'/k)!=h:
                raise ValueError('Resident file drift '+k)
        return m,files
    m,files=verified(args.candidate,args.sha256)
    baseline,before=verified(args.baseline,args.baseline_sha256)
    if baseline['snapshot']!=review['edition'] or review['edition']!=pins['edition']:
        raise ValueError('Unknown baseline edition')
    changes=[k for k in sorted(files.keys()|before.keys()) if files.get(k)!=before.get(k)]
    root=args.candidate/'site/resident'
    t,p=load(root/'timeline.json'),load(root/'presentation.json')
    diff={}
    for file in ('presentation','timeline','geography','publishers','official-web','local-map','question-coverage'):
        a,b=[load(folder/'site/resident'/(file+'.json')) for folder in (args.baseline,args.candidate)]
        diff[file]=dict(keys=len(b),changed=[k for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)])
    summary=dict(manifest=args.sha256,edition=m['snapshot'],baseline=args.baseline_sha256,
                 changed_files=changes,sections=diff,inventory=len(files),
                 graph=graph(t,p),claims=len(p['claims']),evidence=len(p['evidence']),controls={})
    old={r['id']:r for r in map(json.loads,(args.audit/'weekly.jsonl').read_text().splitlines())}
    if set(old)!=set(cases) or len(old)!=18:
        raise ValueError('Reference set incomplete')
    answers=list(map(json.loads,args.claims.read_text().splitlines()))
    for key,ref in old.items():
        result=dict(status='BLOCKED',expected=ref['status'])
        rows=[r for r in answers if r['id']==key]
        ok=all(cases[key]['checks'].values()) and cases[key]['question']==ref['q']
        if ref['status']=='insufficient_evidence':
            ok=ok and any(i['query']==ref['q'] and i['final']=='abstain' for i in review['items'])
        if len(rows)==1 and rows[0]['identity']==args.sha256 and rows[0]['edition']==m['snapshot']:
            r=rows[0]
            if r['status']=='FAIL':
                result.update(status='FAIL',reason='delivery failure')
            else:
                matches=compare(r,ref)
                result.update(matches=matches,observed=r.get('state'))
                if not all(matches.values()):
                    result.update(reason='changed claim, binding or display requires independent review')
                elif ok and not changes and m['snapshot']==review['edition'] and not r['errors'] and not r['network']:
                    result.update(status='PASS',reason='unchanged reviewed case')
        summary['controls'][key]=result
    summary['status']='PASS' if (not changes and len(answers)==len(old) and
        all(v['status']=='PASS' for v in summary['controls'].values())) else 'BLOCKED'
    with args.output.open('x') as f:
        json.dump(summary,f,ensure_ascii=False,indent=2)
    print('Graph',summary['graph']['status'],len(summary['graph']['errors']),'errors. Changes',changes)
    print(Counter(r['status'] for r in summary['controls'].values()))
    return int(summary['status']!='PASS' or summary['graph']['status']!='PASS')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ('audit','acceptance','candidate','baseline','claims','output','sha256','baseline-sha256'):
        parser.add_argument('--'+field,required=True,type=str if 'sha256' in field else Path)
    sys.exit(evaluate(parser.parse_args()))
