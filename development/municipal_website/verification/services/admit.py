"""Rebuild from preserved source reviews. All changes require a new review."""
from service_sources import inventory, folder, site, read, save, check, Path, sys
from enrichment import digest


def admit(root, references):
    pages = inventory(root)
    check(pages==read(folder/'inventory.json'),'Changed service captures')
    initial, locations, other, disagreements, decisions, terms = [
        read(folder/(name+'.json')) for name in
        ('initial','locations','independent','disagreements','adjudication','terms')]
    check(initial.keys()==locations.keys()==other.keys()==terms.keys(),'Incomplete review')
    check(decisions.keys()==disagreements.keys()=={k for k in initial if initial[k]['mode']!=other[k]['mode']},
          'Missing adjudication')
    refs = read(references)['items']
    city, = read(root/'municipalities.json')['municipalities']
    records, items = [], {}
    for key, label in initial.items():
        doc = key.split('/')[0]
        page, location, blind = pages[doc], locations[key], other[key]
        decision = decisions.get(key)
        quote = page['text'][location['start']:location['end']]
        check(page['status']=='native_text_indexed' and quote==label['quote']
              and 0<len(quote)<=750 and quote==' '.join(quote.split())
              and all(page[k]==location[k] for k in ('member','sha','title'))
              and blind['evidence'] and blind['evidence'] in page['text'], 'Unbound review '+key)
        if decision:
            check(disagreements[key]==dict(location=location,first=label,second=blind)
                  and decision['evidence']==quote,'Changed dispute '+key)
        previous = {}
        for ref in label['reuse']:
            v = refs[ref]
            check(v['member']==page['member'] and v['sha256']==page['sha'] and v['page']==1
                  and v['independent'] and v['result'] in ('confirmed','corrected'),'Stale reference')
            previous[ref] = v['final']
        ruling = decision or blind
        check(ruling['mode'] in ('direct','source') and ruling['reason'],'Unresolved review')
        # Adjudication may support a separate contact use. Keep that in the
        # directory. A status question stays limited to the reviewed source.
        mode = ruling['mode'] if terms[key]['request'] else 'source'
        check(mode==label['mode'] and (mode=='source' or label['focus']==quote or
              (previous and all(t in quote for t in label['focus'].split() if '://' in t))),
              'Changed reviewed answer')
        items[key] = dict(initial=label, independent=blind, adjudication=decision, result='confirmed',
                          final=dict(mode=mode,heading=label['heading'],focus=label['focus']),
                          evidence=location, prior=previous, reason=ruling['reason'],
                          uncertainty=ruling['uncertainty'])
        records.append(dict(doc=doc, page=1, **location, **terms[key], heading=label['heading'],
                            quote=quote, focus=label['focus'], mode=mode, review='confirmed'))
    review = dict(method='Codex judgments, not human ground truth. A blind reviewer received only original '
                  'archive references, offsets, catalog titles and rules. A separate blind-context '
                  'adjudicator saw both interpretations for disputed spans. Reviewed scopes compared '
                  'by meaning against sources. No external forms followed.',items=items)
    payload = dict(city=city, records=records, review_digest=digest(review))
    payload['digest'] = digest(payload)
    return review,payload


if __name__=='__main__':
    review, payload = admit(Path(sys.argv[1]),Path(sys.argv[2]))
    save(folder/'validation.json',review)
    save(site/'data/municipal-services.json',payload)
    print(len(review['items']),'sections on',len(set(r['doc'] for r in payload['records'])),'pages')
