"""Build the immutable local sidecar from a completed visual comparison."""
from select_pages import folder,site,read,save,check,select,inspect,sys,Path,Counter
from compare import batches,differences
from enrichment import digest
from construction import passage,compatible


def build(root,research):
    sources=read(folder/'sources.json')
    check(sources==inspect(root,select(root)),'Changed approved scope')
    initial,blind=batches('initial'),batches('independent')
    disputes=read(folder/'disagreements.json')
    decisions=read(folder/'adjudication.json')
    check(disputes==differences() and disputes.keys()==decisions.keys(),'Incomplete adjudication')
    previous=read(folder/'prior.json')
    inventory=read(folder.parent/'pdf-recovery'/'inventory.json')
    city,=read(root/'municipalities.json')['municipalities']
    records=[]
    validation={}
    for doc,src in sources.items():
        a,b=initial[doc],blind[doc]
        check(b['reason'] and b['evidence'] and src['page_count']==1 and not src['native_chars'],doc)
        # Validate the existing research lineage against the parent fingerprint.
        # It cannot supply masked fields on the approved resident rendition.
        for ref in previous.get(doc,[]):
            item=read(research/ref['file'])['items'][ref['item']]
            check(item['result']==ref['result'] and item['result'] in ('confirmed','corrected')
                  and item.get('independent') and src['publisher']==ref['publisher']
                  and src['publisher'] in str(item['evidence']),doc)
        fields={k:v for k,v in a.items() if k!='reason'}
        decision=decisions.get(doc)
        withheld=[]
        if decision:
            check(decision['fields'].keys()==disputes[doc]['fields'].keys()
                  and decision['reason'] and decision['evidence'],doc)
            for k,v in decision['fields'].items():
                if v is None:
                    withheld.append(k)
                fields[k]=v if v is not None or k in ('units','buildings') else ''
        result='confirmed' if all(v==a[k] for k,v in fields.items()) else 'corrected'
        check(all(fields[k] for k in ('kind','permit','scope','role','date')) and b['kind']==a['kind'],doc)
        validation[doc]=dict(initial=a,independent=b,final=fields,result=result,adjudication=decision,
            reason=(decision or b)['reason'],uncertainty=(decision or b).get('uncertainty',''),
            withheld=withheld,prior=previous.get(doc,[]),
            evidence=dict(sha=src['sha'],member=src['member'],physical_page=1,locator=b['evidence']))
        body=passage(fields)
        check(body==' '.join(body.split()) and len(body)<1400,doc)
        records.append(dict(doc=doc,sha=src['sha'],pages=[1],status=inventory[doc]['status'],
                            title=src['title'],review=result,body=body,**fields))
    data=dict(city=city,records=records)
    data['digest']=digest(data)
    return dict(method='Codex visual judgments, no human review. Initial batches saved first. Two isolated blind reviewers each saw only the approved page 1 images for their disjoint batch, stable locators, hashes and field rules. Separate adjudicator saw only disputed values, rules and original pages. Compact core work descriptions retain common evidence. Ancillary details, punctuation and equivalent field labels can differ. Parent research links are provenance only.',items=validation),data


def counts(review,data,root):
    stats={}
    selected=select(root,stats)
    check(set(selected)==set(review['items']),'Unexpected document set')
    rows=data['records']
    groups={}
    for row in rows:
        groups.setdefault(row['permit'],[]).append(row)
    return dict(inventory=dict(**stats,approved_pages=len(rows),
                 titles=Counter(r['title'].split()[0] for r in rows),remaining=stats['missing_before']-len(rows)),
        prior_linked=sum(bool(r['prior']) for r in review['items'].values()),
        review=Counter(r['review'] for r in rows),documents=Counter(r['kind'] for r in rows),
        date_roles=Counter(r['role'] for r in rows),
        fields={k:sum(r.get(k) not in (None,'') for r in rows) for k in
                ('permit','application','online','lot','block','parcel','address','date','authority',
                 'scope','units','buildings','condition')},
        pairs=[n for n,g in groups.items() if compatible(g)],
        unjoined=[n for n,g in groups.items() if len(g)>1 and not compatible(g)],
        contrasting_lots=[r['permit'] for r in rows if r.get('lot_text')],
        withheld={k:r['withheld'] for k,r in review['items'].items() if r['withheld']})


if __name__=='__main__':
    review,data=build(Path(sys.argv[1]),Path(sys.argv[2]))
    stats=counts(review,data,Path(sys.argv[1]))
    print(stats)
    save(folder/'validation.json',review)
    save(folder/'coverage.json',stats)
    save(site/'data/construction-pages.json',data)
