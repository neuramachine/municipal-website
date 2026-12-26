"""Katzrin navigation from the signed Reader parent. No authority to publish or fetch new URLs."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import math
import re
import unicodedata

from inputs import CITY, SITE, check, digest, encode, read, sha
from municipal_research import permit


def words(text):
    return re.findall(r'[^\W_]+',unicodedata.normalize('NFKC',text or '').casefold())


def local_directory(parent,site):
    """Build source locators from exact package files. No raw contact or geometry export."""
    manifest=read(permit.private(parent/'release.json'))
    check(manifest.get('preview_only') and not manifest.get('synthetic') and
          not manifest.get('replay'),'Expected a genuine private Reader')
    files=manifest['files']
    root=parent/'site/resident'
    result={}
    def checked(path,key):
        check(sha(permit.private(path))==files.get(key),'Different source package: '+key)
        return read(path)
    def add(domain,identity,title,**links):
        if not title or not isinstance(title,str):
            return
        row=dict(kind=domain,id=identity,title=title,**links)
        key='R'+digest(row)[:14]
        check(key not in result or result[key]==row,'Ambiguous source locator')
        result[key]=row

    official=checked(root/'official-web.json','resident/official-web.json')
    geo=checked(root/'geography.json','resident/geography.json')
    check(official['city']==geo['city']==CITY and [x['id'] for x in site['cities']]==[CITY],
          'Different source municipality')
    for page in official['pages']:
        doc,h=page['doc'],page['sha']
        if not page['active'] or doc in official['hidden']:
            continue
        path=permit.private(root/'web-copies'/(h+'.txt'))
        check(page['city']==CITY and doc=='doc-'+h[:20] and page['receipt'] and
              files.get('resident/web-copies/'+path.name)==h==sha(path),
              'Unbound official website text')
        raw=path.read_text()
        check(page['blocks'] and all(s.strip() and s in raw for s in page['blocks']),
              'Changed official website passage')
        add('official_web',doc,page['title'],version=h,as_of=page['retrieved'],receipt=page['receipt'])
    for key,feature in geo['features'].items():
        source=geo['sources'][feature['source']]
        check(key==feature['id'] and source['title'],'Unbound geographic feature')
        add('geography',key,feature['name_he'],source=feature['source'],as_of=source.get('as_of'),
            version=digest([source,feature]))
    for domain,name,label in [('directory','municipal-directory','department'),
                              ('service','municipal-services','heading'),
                              ('tender','municipal-tenders','title'),
                              ('planning','construction-pages','title')]:
        key='development/municipal_website/data/'+name+'.json'
        path=SITE/'data'/(name+'.json')
        # Code and data are deployed separately. Never substitute a newer
        # directory or classification for the version in a retained release.
        if key not in files or not path.is_file() or path.resolve()!=path:
            continue
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=files[key]:
            continue
        catalog=json.loads(raw)
        check(catalog['city']==CITY,'Different municipal catalogue')
        for row in catalog['records']:
            doc,h=row['doc'],row['sha']
            if row.get('restricted') or row.get('city',CITY)!=CITY:
                continue
            if manifest['citations'].get(doc)!=h or site['source_copies'].get(h)!=doc:
                continue
            pages=row.get('pages',[row.get('page')])
            if not pages or not all(type(n) is int and n>0 for n in pages):
                continue
            add(domain,doc,row.get(label),original=h,pages=pages,version=digest(row))
    for record in site['records']:
        if not record.get('is_decision'):
            continue
        event=site['events'].get(record.get('milestone'))
        if not event or event['issue']!=record['issue']:
            continue
        h=event['source']['sha']
        if manifest['citations'].get(site['source_copies'].get(h))==h:
            add('decision',record['id'],event['heading'],original=h,pages=event['pages'],
                topic=record['issue'],version=digest([record,event]))
    # Use displayed finance, public office and insight headings with their real
    # source links. A background panel cannot corroborate a new proposal.
    import content_inventory as inventory
    presentation=checked(root/'presentation.json','resident/presentation.json')
    content=checked(root/'content.json','resident/content.json')
    view=inventory.project(site,presentation,content,files['resident/content.json'],digest(site))
    for name,item in view['panels'].items():
        domain,ident=name.split(':',1)
        refs=sorted({s['sha'] for f in item['fields']for s in f['sources'] if s.get('sha')
                    and manifest['citations'].get(site['source_copies'].get(s['sha']))==s['sha']})
        add(domain,ident,item['title'],originals=refs,version=digest(item))
    return result


def resolve(parent,site,anchors):
    """Read on demand only from a current, still-bound local reference."""
    book=local_directory(parent,site)
    check(all(book.get(key)==value for key,value in anchors.items()),'Recheck changed specialist sources')
    root=parent/'site/resident'
    pages={p['doc']:p for p in read(root/'official-web.json')['pages']}
    features=read(root/'geography.json')['features']
    result={}
    for key,entry in anchors.items():
        row=dict(locator=entry,publication=False,semantic_evidence=False)
        if entry['kind']=='official_web':
            page=pages[entry['id']]
            check(page['sha']==entry['version'] and page['receipt']==entry['receipt'],
                  'Changed web review')
            row.update(blocks=page['blocks'],url=page['final_url'],dates=page['dates'])
        elif entry['kind']=='geography':
            feature=features[entry['id']]
            row.update(feature=feature['id'],source=feature['source'],geometry_approved_for_update=False)
        result[key]=row
    return result


def rank(terms_by_key,terms):
    """Order optional navigation leads. A match grants no access and proves no connection."""
    frequencies=Counter(t for tokens in terms_by_key.values() for t in tokens)
    weights={t:math.log1p((len(terms_by_key)-n+0.5)/(n+0.5))**2 for t,n in frequencies.items()}
    scores={}
    for key,tokens in terms_by_key.items():
        score=sum(weights[t] for t in sorted(tokens & terms))
        total=sum(weights[t] for t in sorted(tokens))
        if score and total:
            scores[key]=score/math.sqrt(total)
    return sorted(scores,key=lambda k:(-scores[k],k))


def retrieve(directory,query,room,*,limit=None):
    """Rank navigation hints only, by a standard bag-of-words search on public titles."""
    terms_by_key={k:set(words(v['title'])) for k,v in directory.items()}
    selected={}
    for k in rank(terms_by_key,set(words(query))):
        length=len(encode(directory[k]))+len(k)+7
        if length<=room:
            selected[k]=directory[k]
            room-=length
        if room<1 or limit and len(selected)>=limit:
            break
    return selected


def suggestions(directory,groups,records,*,room=4100):
    """Use each intake independently. Later evidence must not leak to an earlier job."""
    result=[]
    for group in groups:
        candidates={}
        for h in group:
            doc=records[h]
            title=(doc.get('listing') or {}).get('title') or ''
            query=title+' '+' '.join(s for s in doc['words'].values() if s)
            direct={k:v for k,v in directory.items() if v.get('original')==h or h in v.get('originals',[])}
            # Keep both locator packet size and the survey prompt predictable
            # even for a document behind hundreds of decisions or services.
            share=room//len(group)
            for key,value in direct.items():
                size=len(key)+len(encode(value))+7
                if size<=share:
                    candidates[key]=value
                    share-=size
            candidates.update(retrieve(directory,query,share))
        result.append(candidates)
    return result


def owner_copies(entry,site):
    """Return local handles for a resolved lead. Only actual PDFs have page numbers."""
    if entry['kind']=='official_web':
        return [dict(doc=entry['id'],format='text/html',sha=entry['version'])]
    result=[]
    for h in ([entry['original']] if 'original' in entry else entry.get('originals',[])):
        doc=site['source_copies'].get(h)
        media=site['source_formats'].get(doc)
        if doc=='doc-'+h[:20] and media in ('text/html','application/pdf'):
            copy=dict(doc=doc,format=media,sha=h)
            if media=='application/pdf':
                copy['pages']=entry.get('pages',[])
            result.append(copy)
    return result


def selected(job,site):
    """Private audit of source choices. Support still comes only from independently read originals."""
    import story_review as review
    intake=read(permit.private(job/'intake.json'))
    if 'navigation' not in intake:
        return []
    case=job/'case'
    receipt=read(permit.private(job/'review/replay.json'))
    desk=read(permit.private(case/'desk.json'))
    parent=Path(intake['parent'])
    check(sha(parent/'release.json')==desk['parent'] and digest(intake)==desk['intake']
          and digest(desk['navigation'])==intake['navigation'] and
          receipt['ledger']==sha(permit.private(case/'research.sqlite3')),'Changed review directory')
    routes=[]
    bound={}
    with review.database(case) as db:
        identity,scope,state=review.job_info(db)
        check(identity==receipt['job'] and state=='review' and scope['desk']==digest(desk),
              'Different signed research case')
        for i,directory in enumerate(desk['navigation'],1):
            tag='delivery'+str(i)+'.survey'
            answer=review.stored(db,identity,tag)
            check(digest(answer)==receipt['fields'][tag],'Unbound research survey')
            for row in answer['inspections']:
                for key in dict.fromkeys(row.get('consult',[])):
                    entry=directory[key]
                    bound[key]=entry
                    routes.append(dict(delivery=i,subject=row['topic'],handle=key,kind=entry['kind'],
                                       title=entry['title'],semantic_evidence=False))
    resolve(parent,site,bound)
    for row in routes:
        row['copies']=owner_copies(bound[row['handle']],site)
    return routes
