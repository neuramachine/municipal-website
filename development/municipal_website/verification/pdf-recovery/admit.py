"""Join stable, visually validated sections. No raw OCR or candidates go to search."""
from recover import Path, sys, read, save, check, prepare, folder, site
from enrichment import digest


def build(root,library):
    selection=read(folder/'selection.json')
    inventory=read(folder/'inventory.json')
    pages=prepare(root,library,inventory,selection)
    check(pages==read(folder/'candidates.json'),'Changed recovery input')
    proposals=read(folder/'initial.json')
    initial=proposals['items']
    blind=read(folder/'independent.json')
    disputes=read(folder/'disagreements.json')
    decisions=read(folder/'adjudication.json')
    check(initial.keys()==blind.keys()==pages.keys() and decisions.keys()==disputes.keys(),
          'Incomplete visual review')
    records={}
    reviews={}
    for key, page in pages.items():
        doc=key.split('/')[0]
        n=page['page']
        a,b=initial[key],blind[key]
        result='confirmed'
        decision=decisions.get(key)
        final=a.copy()
        if decision:
            check(disputes[key]==dict(sha=page['sha'],headings=[a['heading'],b['heading']])
                  and decision['heading'] and decision['reason'],'Unresolved header')
            final['heading']=decision['heading']
            result='corrected' if a['heading']!=final['heading'] else 'confirmed'
        for field in a:
            if field=='heading' and decision:
                continue
            left,right=a[field],b[field]
            if field=='issuer':
                left,right=left.replace(',',''),right.replace(',','')
            check(left==right,'Unresolved field '+key+' '+field)
        check(b['reason'] and b['evidence'],'Missing independent evidence')
        review=dict(initial=a,independent=b,result=result,final=final,adjudication=decision,
                    reason=(decision or b)['reason'],uncertainty=b['uncertainty'],
                    evidence=dict(member=page['member'],sha=page['sha'],physical_page=n,locator=b['evidence']),
                    reused=proposals['reuse'][key])
        reviews[key]=review
        row=records.setdefault(doc,dict(doc=doc,sha=page['sha'],title=inventory[doc]['title'],
              status=inventory[doc]['status'],pages=[],tables=[],review='confirmed'))
        row['pages'].append(n)
        if result=='corrected':
            row['review']=result
        part=dict(final,page=n)
        if 'rows' in a:
            check(all(label and type(value) is int for label,value in final['rows']),'Incomplete table')
            for i,(label,value) in enumerate(final['rows']):
                # Retain ordinal position: a row label alone is not a unique identifier.
                reviews[f'{key}/{i+1}']=dict(initial=a['rows'][i],independent=b['rows'][i],
                    result='confirmed',final=[label,value],adjudication=None,uncertainty=b['uncertainty'],
                    reason='Both visual readings agree on the printed row and aligned amount.',
                    evidence=dict(page_key=key,row_from_top=i+1,side=final['heading'],unit=final['unit']))
            row['tables'].append(part)
        elif 'total' in a:
            check(page['reviewed'] and f"{a['total']:,}" in page['reviewed'][0],
                  'Letter differs from the prior reviewed text')
            row['letter']=part
        else:
            check(final['number'] and final['condition'] and final['scope'],'Incomplete permit')
            row['permit']=part
    for row in records.values():
        if 'letter' in row:
            letter=row['letter']
            for section in [letter,*row['tables']]:
                check(section['approved'] is True and section['actual'] is False
                      and section['unit']=='שקלים חדשים'
                      and (section['year'],section['update'])==(letter['year'],letter['update']),
                      'Conflicting fiscal scope')
    city,=read(root/'municipalities.json')['municipalities']
    review=dict(method='Codex visual readings of original rendered PDF pages. Independent reviewer received '
                'only approved IDs, hashes, physical pages and field rules. Separate adjudicator saw only '
                'the competing headings and originals. Issuer punctuation normalized. No human validation.',
                prior='rag-coverage/references.json and katzrin_connections/validation.json stages, '
                      'reused at unchanged hashes, pages and scope. Same-hash OCR from municipal_data/database.',
                items=reviews)
    data=dict(city=city,records=list(records.values()),review_digest=digest(review))
    data['digest']=digest(data)
    return review,data


if __name__=='__main__':
    review,data=build(*map(Path,sys.argv[1:]))
    save(folder/'validation.json',review)
    save(site/'data/reviewed-pdfs.json',data)
    print(len(data['records']),'documents,',len(review['items']),'page and row reviews')
