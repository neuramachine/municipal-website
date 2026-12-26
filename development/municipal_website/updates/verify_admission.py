"""Check run 270 and an isolated replay against their running local Readers."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

from inputs import PACKAGE, check, encode, read, ro, sha
import admission
import archive_pages
import edition
import reader
import workflow
from resident_catalog import ResidentCatalog

DESK='http://127.0.0.1:32240'


def http(origin,path,expected=200,data=None):
    headers={'Origin':origin,'Content-Type':'application/json'}
    try:
        with urlopen(Request(origin+path,headers=headers,data=data),timeout=15) as res:
            code,body=res.status,res.read()
    except HTTPError as exc:
        code,body=exc.code,b''
    check(code==expected,f'{origin}{path} returned {code}')
    return body


def inspect_reader(origin,manifest,held):
    """Read every catalogue page. Direct original and preview access are separate routes."""
    ids=[]
    for page in range(1,301):
        response=json.loads(http(origin,'/context-api/corpus?page='+str(page)))
        ids.extend(row['id'] for row in response['results'])
        if page==response['pages']:
            break
    check(len(ids)==len(set(ids))==response['total'] and set(ids)==manifest['citations'].keys(),
          'Reader catalogue mismatch')
    check(not held.intersection(ids),'Restricted or pending document listed')
    for doc in held:
        for path in ('/context-api/corpus-source/','/context-api/reader-source/'):
            http(origin,path+doc,404)
    http(origin,'/context-api/ask',403,encode(dict(scope='city',query='452022')).encode())
    return dict(catalogue=len(ids),blocked_originals=len(held),blocked_viewer=len(held),generation='disabled')


def verify(root=None):
    state=json.loads(http(DESK,'/state'))
    result=state['result']
    check(not state['busy'] and not state['error'] and result['reused'] and not result['delta'],'Repeat scan required')
    check(all(entry['source']==reader.fingerprint() for entry in state['readers'].values()),'Reader code mismatch')
    candidate=result['candidate']
    workflow.candidate_ok(candidate)
    path=Path(candidate['path'])
    old=read(Path(result['retained']['path'])/'release.json')
    check(old['preview_origin']['retained_manifest']==sha(PACKAGE/'release.json')
          and old['citations']==read(PACKAGE/'release.json')['citations'],'Wrong retained edition')
    new=read(path/'release.json')
    selected=result['admissions']
    check(new['preview_admissions']==selected and not selected.keys() & old['citations'].keys()
          and new['citations']=={**old['citations'],**{k:r['sha'] for k,r in selected.items()}},
          'Unexpected source changes')
    for k in ('timeline','presentation','geography','answers','evidence-aliases'):
        name='resident/'+k+'.json'
        check(old['files'][name]==new['files'][name],'Edition dependency changed '+name)
    check(result['totals']['website only']==734 and result['totals']['versions']==69,'Inventory drift')
    def catalogue(folder):
        with ro(folder/'site/resident/corpus.sqlite3') as db:
            return {k:json.loads(v) for k,v in db.execute('select id,metadata_json from documents')}
    changed=edition.compare.delta(catalogue(PACKAGE),catalogue(path))
    run=[x for x in result['items'] if x['run']==270]
    corrections={x['doc'] for x in run if x['after'] and x['state']!='proposed'}
    check(len(corrections)==29 and set(changed['changed'])==corrections,'Changed corrections')
    held={x['doc'] for x in run if not x['exact'] and x['doc'] not in selected}
    check(len(held)+len(selected)==33 and not held.intersection(new['citations']),'Pending originals changed')
    for x in run:
        if x['doc'] not in held|selected.keys():
            continue
        endpoint='/original/'+x['doc']+'/'+x['sha']
        if x['state']=='restricted':
            http(DESK,endpoint,404)
        else:
            check(sha256(http(DESK,endpoint)).hexdigest()==x['sha'],'Collection evidence mismatch')
    with ro(path/'site/resident/research.sqlite3') as db:
        docs={json.loads(raw)['doc'] for raw, in db.execute("select details from items where kind='source'")}
        check(not (held|selected.keys()).intersection(docs),'Unapproved research passages')
    readers={name:inspect_reader(state['readers'][name]['origin'],manifest,held|selected.keys() if name=='retained' else held)
             for name,manifest in [('retained',old),('candidate',new)]}
    for name,manifest in [('retained',old),('candidate',new)]:
        origin=state['readers'][name]['unified']
        readers[name+'-unified']=inspect_reader(origin,manifest,held|selected.keys() if name=='retained' else held)
        for route in ('/_account/login','/_account/tracking/preferences'):
            http(origin,route,403,b'{}')
        for server in (origin,state['readers'][name]['origin']):
            http(server,'/progress-timeline/change-cases.js',404)
        for endpoint,file in [('/api/resident-content','resident/content.json'),
                              ('/progress-timeline/reviewed.json','resident/timeline.json'),
                              ('/api/presentation?research=1&progress_preview=1','resident/presentation.json')]:
            with urlopen(origin+endpoint,timeout=20) as response:
                check(response.headers['X-Municipal-Edition']==manifest['snapshot']
                      and sha256(response.read()).hexdigest()==manifest['files'][file],
                      'Mixed or altered Unified data '+endpoint)
        other=new if name=='retained' else old
        try:
            urlopen(Request(origin+'/api/resident-content',headers={'X-Municipal-Edition':other['snapshot']}))
        except HTTPError as exc:
            check(exc.code==409,'Wrong mixed edition failure')
        else:
            raise ValueError('Mixed edition request succeeded')
    origin=state['readers']['candidate']['origin']
    matches={}
    resident=path/'site/resident'
    with TemporaryDirectory() as scratch, ro(resident/'research.sqlite3') as db:
        catalog=ResidentCatalog(resident,Path(scratch),'Katzrin')
        settings=json.loads(db.execute('select data from settings').fetchone()[0])
        catalog.research=SimpleNamespace(documents=docs,catalog=catalog,settings=settings)
        reader.bind_preview(catalog,new)
        pubs=read(resident/'publishers.json')
        check(archive_pages.build(catalog,settings['signature'],{doc:pubs[doc] for doc in selected})=={},
              'Native text indexed')
        for doc,r in selected.items():
            def find(**dates):
                q=urlencode(dict(q=r['meta']['catalog_title'],**dates))
                rows=json.loads(http(origin,'/context-api/corpus?'+q))['results']
                return next((x for x in rows if x['id']==doc),None)
            row=find()
            check(row and row['text_pages']==0 and not row.get('snippet') and not row.get('match_page'),
                  'Missing metadata or unauthorized text '+doc)
            day=r['meta'].get('catalog_date')
            if day:
                check(find(date_from=day,date_to=day)==row,'Exact date skipped '+doc)
            check(not find(date_from='1990-01-01',date_to='1990-01-01'),'Wrong date hit '+doc)
            if not day:
                check(not find(date_from='2023-01-01',date_to='2023-12-31'),'Year interpreted as day')
            viewer=json.loads(http(origin,'/context-api/reader-source/'+doc))
            check(viewer['pages']==len(r['pages']) and viewer['original']==r['url'],'Wrong preview')
            check(sha256(http(origin,'/context-api/corpus-source/'+doc)).hexdigest()==r['sha'],'Wrong PDF')
            check(not catalog.eligible(doc,[1]),'Evidence permission leak')
            try:
                catalog.source(doc)
            except KeyError:
                pass
            else:
                raise ValueError('Research loader obtained restricted text')
            matches[doc]=dict(row=row,exact_date=day,viewer=viewer,sha=r['sha'])
    import published_reading
    from inputs import CITY
    prior=published_reading.published(PACKAGE/'site/resident',CITY)
    current=published_reading.published(resident,CITY)
    check(current.cards==prior.cards and current.timeline==prior.timeline,'Changed visible readings')
    context=dict(identical_reading_cards=len(current.cards),timeline_sha256=new['files']['resident/timeline.json'])
    if '/api/resident-content' in getattr(reader.gateway,'RESOURCE_PATHS',()):
        content=[]
        comparisons=[]
        for name,manifest in [('retained',old),('candidate',new)]:
            resource=state['readers'][name]['origin']+'/api/resident-content'
            with urlopen(resource,timeout=15) as res:
                check(res.headers.get('X-Municipal-Edition')==manifest['snapshot'],'Editorial edition mismatch')
                data=json.load(res)
            check(all(manifest['files']['resident/'+k]==v for k,v in data['inputs'].items()),'Editorial source mismatch')
            content.append(data['decision_briefs'])
            comparisons.append(data['comparisons'])
        check(comparisons[0]==comparisons[1],'Comparisons changed')
        context['identical_comparisons']={k:len(v) for k,v in comparisons[0].items()}
        check(content[0]==content[1],'Briefs changed')
        context['identical_briefs']=len(content[0])
    replay={}
    if root:
        demo=read(root/'result.json')
        doc=demo['document']
        for side in ('before','after'):
            folder=root/side
            check(sha(folder/'release.json')==demo[side+'_manifest'],'Replay manifest mismatch')
            manifest=read(folder/'release.json')
            origin='http://127.0.0.1:'+str(reader.PORTS['replay-'+side])
            check(manifest['replay'] and manifest['preview_only'],'Wrong replay edition')
            readers[side]=inspect_reader(origin,manifest,held)
            q=urlencode(dict(q=demo['record']['meta']['catalog_title'],date_from='2022-08-10',date_to='2022-08-10'))
            matches=json.loads(http(origin,'/context-api/corpus?'+q))['results']
            check([v['id'] for v in matches]==([doc] if side=='after' else []),'Replay Hebrew title or date mismatch')
            readers[side]['result']=matches
        resident=root/'after/site/resident'
        with TemporaryDirectory() as scratch, ro(resident/'research.sqlite3') as db:
            catalog=ResidentCatalog(resident,Path(scratch),'Katzrin')
            settings=json.loads(db.execute('select data from settings').fetchone()[0])
            check(not db.execute("select 1 from items where instr(details,?)>0",(doc,)).fetchone(),
                  'Replay leaked into semantic retrieval')
            catalog.research=SimpleNamespace(documents={},catalog=catalog,settings=settings)
            check(not catalog.browse(dict(q='452022'))['total'],'Metadata visible without preview permission')
            reader.bind_preview(catalog,manifest)
            check(not catalog.eligible(doc,[1]) and sha(catalog.view_source(doc)[0])==demo['record']['sha'],
                  'Original or evidence permission mismatch')
            try:
                catalog.source(doc)
            except KeyError:
                pass
            else:
                raise ValueError('Research loader obtained restricted text')
            pubs=read(resident/'publishers.json')
            check(archive_pages.build(catalog,settings['signature'],{doc:pubs[doc]})=={},'Native text indexed')
            check(archive_pages.catalog_matches(catalog.research,'452022')==({},{}),'Native match leaked')
        replay=dict(replay_identity=edition.compare.delta(read(root/'before/release.json')['citations'],manifest['citations']),
                    replay_text='no native entries, research rows, or evidence access')
    return dict(scan=result['scan'],retained=result['retained'],original=result['original_snapshot'],
                editorial=result['editorial'],processor=result['processor'],readers=readers,
                approval_file=result['approval_file'],approval_sha256=result['approval_id'],
                candidate=candidate,baseline=result['baseline'],metadata=changed,
                identities=edition.compare.delta(old['citations'],new['citations']),
                verified_private_sources=matches,context=context,**replay,
                documents=[{k:x.get(k) for k in ('doc','sha','item','title','state','reason','receipt',
                           'format','fields','duplicates','copies','revisions','review','history')} for x in run])


if __name__=='__main__':
    import sys
    print(json.dumps(verify(Path(sys.argv[1]) if len(sys.argv)>1 else None),ensure_ascii=False,indent=2))
