"""Compare release content, source identities and evidence links, not only database files."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
import json
import sqlite3
import sys

from prepare import baseline, check, read, save, week
from build_resident import sha
from manage import LOOKUPS, web_sources, check_lookups, snapshot_id
from official_web import digest, encoded


def db(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True))


def delta(before,after):
    return dict(added=sorted(after.keys()-before.keys()),removed=sorted(before.keys()-after.keys()),
                changed=sorted(k for k in before.keys() & after.keys() if before[k]!=after[k]))


def inspect(folder):
    manifest = read(folder/'release.json')
    site = folder/'site'
    files = manifest['files']
    check(all((site/k).resolve()==site/k and (site/k).is_relative_to(site) and sha(site/k)==v
              for k,v in files.items()),'Broken package hash or unsafe file')
    check(snapshot_id(files)==manifest['snapshot'],'Wrong snapshot')
    resident = site/'resident'
    citations = manifest['citations']
    publishers = read(resident/'publishers.json')
    check(citations=={k:v['sha256'] for k,v in publishers.items()},'Unbound publisher')
    copies = web_sources(site,manifest)
    index = read(resident/'official-web.json') if copies else dict(hidden=[],pages=[])
    sources = defaultdict(list)
    counts = Counter()
    relations = {}
    if 'resident/content.json' in files:
        from resident_content import packaged
        content = json.loads(packaged(site, manifest))
        for key, brief in content['decision_briefs'].items():
            relations['decision_brief:'+key] = brief['revision']
        if content['format']==2:
            from decision_comparisons import visible, revision
            relations.update({'editorial:'+k:revision(v) for k,v in visible(content['comparisons']).items()})
    duplicates = Counter()
    with db(resident/'research.sqlite3') as research:
        settings = json.loads(research.execute('select data from settings').fetchone()[0])
        sig = settings['signature']
        check(all(files['resident/'+k]==v for k,v in sig.items() if k not in ('city','format')),
              'Stale research files')
        check(not copies or index['signature']==digest(encoded(sig)), 'Different web edition')
        check(dict(research.execute('select id,sha from documents'))==citations,'Stale document bindings')
        check_lookups(site,citations,sig['city'])
        for kind,key,title,body,raw in research.execute('select * from items'):
            details = json.loads(raw)
            counts[kind]+=1
            if kind=='source':
                doc = details['doc']
                check(citations[doc]==details['sha'],'Stale passage')
                sources[doc].append(digest(encoded([details['pages'],details['unit'],title,' '.join(body.split())])))
            else:
                relations[kind+':'+key] = digest(encoded([title,body,details]))
    tables = {}
    for path in LOOKUPS:
        tables[path.stem] = [digest(encoded(row)) for row in read(site/path)['records']]
    with db(resident/'reviewed-search.sqlite3') as reviewed:
        for name in ('pointers','decisions','links','sightings'):
            tables[name] = [digest(encoded(row)) for row in reviewed.execute('select * from '+name)]
    web = {}
    today = date.today().isoformat()
    for page in index['pages']:
        dates = page['dates']
        if (not page['active'] or (dates['expires'] or today)<today or
                (dates['effective'] or dates['published'] or '')>today):
            continue
        url = page['final_url']
        check(url not in web and page['original_sha'] not in citations.values(),'Repeated public identity')
        blocks = [digest(' '.join(t.split()).encode()) for t in page['blocks']]
        duplicates.update(blocks)
        web[url] = dict(title=page['title'],source=page['original_sha'],copy=page['sha'],
                        meaning=page['meaning'],passages=len(blocks),dates=dates,blocks=blocks)
    for doc in index['hidden']:
        sources.pop(doc,None)
    storage = sum((site/name).stat().st_size for name in files
                  if name in ('resident/research.sqlite3','resident/reviewed-search.sqlite3',
                              'resident/official-web.json') or Path(name) in LOOKUPS or name.startswith('resident/web-copies/'))
    summary = dict(snapshot=manifest['snapshot'],release=manifest['release'],commit=manifest['commit'],
                   research_sha=files['resident/research.sqlite3'], reviewed_sha=files['resident/reviewed-search.sqlite3'],
                   index_and_web_bytes=storage,document_register=len(citations)+len(copies),
                   indexed_documents=len(sources)+len(web),passages=sum(map(len,sources.values()))+
                   sum(v['passages'] for v in web.values()),active_web=len(web),web_copies=len(copies),
                   hidden=index['hidden'],duplicate_web_blocks=sum(n-1 for n in duplicates.values()),
                   research_counts=dict(counts),tables={k:len(v) for k,v in tables.items()})
    return summary, sources, relations, tables, web, files


def compare(work):
    run = work/week()
    built, plan = read(run/'build.json'),read(run/'plan.json')
    package = Path(built['package'])
    base, live = baseline(read(work/'config.json'))
    check(plan['snapshot']==live['snapshot'],'Public release changed')
    old,docs,links,tables,web,files = inspect(base)
    new,updated,routes,lookups,proposed,staged = inspect(package)
    check(new['snapshot']==built['snapshot'],'Candidate changed')
    proof = work/'state'/plan['city']/'editions'
    seed = {p['sha'] for p in read(proof/(plan['prior']+'.json'))['pages']}
    approved = read(proof/(built['state']+'.json'))
    evidence = {p['sha']:p for p in approved['pages']}
    check(all(v['source'] in evidence and v['meaning']==evidence[v['source']]['meaning'] and
              v['blocks']==[digest(' '.join(b.split()).encode()) for b in evidence[v['source']]['blocks']]
              for v in proposed.values()),'Proposed passages differ from approved evidence')
    changes = delta(web,proposed)
    affected = []
    for action,urls in changes.items():
        for url in urls:
            a,b = web.get(url,{}),proposed.get(url,{})
            affected.append(dict(action=action,url=url,title=(b or a)['title'],original=(b or a)['source'],
                   previously_reviewed=(b or a)['source'] in seed,old_passages=a.get('passages',0),
                   new_passages=b.get('passages',0),lost=len(set(a.get('blocks',()))-set(b.get('blocks',()))),
                   gained=len(set(b.get('blocks',()))-set(a.get('blocks',())))))
    base_changes = delta(docs,updated)
    routing = delta(links,routes)
    structured = delta(tables,lookups)
    file_delta = delta(files,staged)
    unexpected = [k for names in file_delta.values() for k in names
                  if k!='resident/official-web.json' and not k.startswith('resident/web-copies/')
                  and not k.endswith('.py')]
    reasons = [label for label,changed in (
        ('Public records changed or disappeared',changes['removed'] or changes['changed']),
        ('Base evidence or routing changed',any(base_changes.values()) or any(routing.values()) or any(structured.values())),
        ('Other release data changed',unexpected),('Hidden sources changed',old['hidden']!=new['hidden']),
        ('New duplicate web passages',new['duplicate_web_blocks']>old['duplicate_web_blocks'])) if changed]
    result = dict(before=old,after=new,web=affected,base_documents=base_changes,routing=routing,
                  reviewed_tables=structured,files=file_delta,unrelated=unexpected,review=reasons,
                  status='needs_review' if reasons else 'compared',pending=len(read(run/'pending.json')),
                  candidate_only=True)
    save(run/'diff.json',result)
    print(result['status'],len(affected),'URLs, passages',old['passages'],'to',new['passages'],reasons)
    return result


if __name__=='__main__':
    compare(Path(sys.argv[1]).resolve())
