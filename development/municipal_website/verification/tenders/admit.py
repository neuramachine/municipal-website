"""Join reviewed tender spans and earlier verified evidence. Never infer an open status."""
from collections import Counter,defaultdict
from hashlib import sha256
import re
from urllib.parse import urlsplit
from zipfile import ZipFile
from extract import folder, site, read, save, parse, Path, sys, TITLE, PUBLISHED, CLOSING
from enrichment import check,digest
from tender_pages import identifiers


def compare(a,b,limits,locations):
    disputes={}
    check(a.keys()==b.keys()==locations.keys()==limits.keys(),'Missing blind validation')
    for doc,v in b.items():
        f=a[doc]['fields']
        check(set(v['fields'])=={'number','title','published','closing'} and
              all(f[k]==t for k,t in v['fields'].items()),'Resolve table disagreements before admission')
        if a[doc]['spans']!=v['spans'] or set(limits[doc])!=set(v['blocked']):
            disputes[doc]=dict(source=locations[doc],interpretations=[
                dict(spans=a[doc]['spans'],blocked=list(limits[doc]),reason=limits[doc]),
                dict(spans=v['spans'],blocked=v['blocked'],reason=v['reason']+' '+v['uncertainty'])])
    return disputes


def validate(root,references):
    data,proposed,blind,limits,locations,decisions=[read(folder/(name+'.json')) for name in
        ('initial','proposals','independent','restrictions','locations','adjudication')]
    disputes=compare(proposed,blind,limits,locations)
    check(disputes==read(folder/'disputes.json') and disputes.keys()==decisions.keys(),'Incomplete adjudication')
    prior=defaultdict(dict)
    for key,v in read(references)['items'].items():
        doc=v['member'].removesuffix('.html')
        if (doc in proposed and v['result'] in ('corrected','confirmed') and v['independent']
                and v['sha256']==data[doc]['sha'] and v['page']==1):
            prior[doc][key]=v['final']
    review={}
    with ZipFile(root/'official-sources.zip') as archive:
        for doc,prop in proposed.items():
            item=data[doc]
            raw=archive.read(item['member'])
            check(sha256(raw).hexdigest()==item['sha']==locations[doc]['sha'],'Incorrect HTML version')
            heads,text,rows,_=parse(raw)
            check(rows==item['rows'] and len(rows)==1 and heads==item['headings'],'Changed layout')
            other=blind[doc]
            result=decisions.get(doc,other)
            fields=other['fields'].copy()
            cells=rows[0]['cells']
            check([fields[k] for k in ('title','published','closing')]==[cells[k] for k in (TITLE,PUBLISHED,CLOSING)]
                  and identifiers(cells[TITLE])==[fields['number']],'Unbound table field')
            for key,initial,(start,end) in zip(result['spans'],prop['spans'],locations[doc]['spans'],strict=True):
                value=text[start:end]
                check(value==prop['fields'][initial] and value,'Unbound span')
                if key!='unsupported':
                    check(key not in fields,'Duplicate reviewed field')
                    fields[key]=value
            check(result['reason'] and result['evidence'],'Missing semantic review')
            status='confirmed' if fields==prop['fields'] and set(result['blocked'])==set(limits[doc]) else 'corrected'
            review[doc]=dict(initial=prop,initial_restrictions=limits[doc],independent=other,
                adjudication=decisions.get(doc),result=status,final=fields,blocked=result['blocked'],
                evidence=result['evidence'],reason=result['reason'],uncertainty=result['uncertainty'],
                reused=prior.get(doc,{}))
    return data,review


def publication_kind(title,layout):
    # Inventory triage only. This provisional tag never enables an answer.
    if layout!='detail':
        return layout
    for kind,pattern in [('test',r'לבדיקת סליקה|דוגמא '), ('minutes',r'פרוטוקול מכרז'),
                         ('cancel_notice',r'מבוטל|בוטל המכרז'), ('freeze_notice',r'מוקפא'),
                         ('extension_notice',r'^(?:הארכ[הת])|\(הארכה\)'),
                         ('other_call',r'קול קורא|RFI|בקשה לקבלת מידע'),
                         ('employment',r'כ["״]א|כוח אדם|דרוש[יה/]')]:
        if re.search(pattern,title):
            return kind
    return 'tender_title' if 'מכרז' in title else 'other_board_post'


def build(root,references):
    data,review=validate(root,references)
    city,={r['city'] for r in data.values()}
    records=[]
    versions=defaultdict(list)
    board={}
    pages={}
    for doc,r in data.items():
        layout=r['layout']
        pages[doc]=dict(layout=layout,triage=publication_kind(r['catalog'],layout),
                        state='reviewed' if doc in review else 'validation_not_run')
        if layout=='listing':
            for n,row in enumerate(r['rows']):
                href=urlsplit(row['links'][0]).path.lstrip('.')
                board.setdefault(href,[]).append((doc,n,row))
        if layout not in ('detail','notice'):
            continue
        title=r['fields']['title']
        record=dict(doc=doc,sha=r['sha'],page=1,url=r['urls'][0],title=title,layout=layout)
        if doc in review:
            v=review[doc]
            record.update(fields=v['final'],blocked=v['blocked'],review=v['result'])
        records.append(record)
    details=defaultdict(list)
    for r in records:
        details[urlsplit(r['url']).path].append(r)
    for path,links in board.items():
        for doc,n,row in links:
            if path in details:
                for detail in details[path]:
                    cells=data[detail['doc']]['rows'][0]['cells']
                    if row['cells']!=cells:
                        detail['listing_conflict']=True
                continue
            # Use the registered listing page, never the unverified linked destination.
            if (doc,n,row)==links[0] or row['cells']!=links[0][2]['cells']:
                records.append(dict(doc=doc,sha=data[doc]['sha'],page=1,url=data[doc]['urls'][0],
                                    title=row['cells'][TITLE],layout='listing',row=n))
    for r in records:
        for key in identifiers(r['title']):
            versions[key].append(dict(doc=r['doc'],row=r.get('row')))
    stats=dict(captures=len(data),layouts=dict(Counter(r['layout'] for r in data.values())),
        title_mentions=dict(Counter(r['layout'] for r in data.values() if 'מכרז' in r['catalog'])),
        board_destinations=len(board),listing_only=len(board.keys()-details.keys()),
        listing_conflicts=sum(bool(r.get('listing_conflict')) for r in records),
        full_number_year_keys=sum(bool(re.fullmatch(r'\d{1,3}/20\d\d',k)) for k in versions),
        reviewed_pages=len(review),reviewed_numbers=len({r['final']['number'] for r in review.values()}),
        pending_detail=sum(r['layout']=='detail' and 'fields' not in r for r in records),
        reviewed_fields=dict(Counter(k for v in review.values() for k in v['final'])),
        adjudicated=sum(bool(v['adjudication']) for v in review.values()))
    print(stats)
    save(folder/'inventory.json',dict(stats=stats,pages=pages,versions=versions,
         basis='Layout and number/year counts are structural observations. Triage and unreviewed candidates are pending. Shared numbers can describe unrelated subjects.'))
    save(folder/'validation.json',dict(method='Codex source judgments. Blinded review received only original HTML, IDs, hashes, unlabeled locations and rules. Separate adjudication received competing readings for disputes only. No human adjudication. Prior reviewed claims retained where source bytes match.',records=review))
    body=dict(city=city,records=records)
    save(site/'data'/'municipal-tenders.json',dict(**body,digest=digest(body)))


if __name__=='__main__':
    build(Path(sys.argv[1]),Path(sys.argv[2]))
