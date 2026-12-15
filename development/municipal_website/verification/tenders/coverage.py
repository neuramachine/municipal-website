"""Count admitted fields after ambiguity, cancellation and conflict guards."""
from collections import Counter
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from extract import folder, read, save
from municipal_tenders import Tenders, render, TIME
from resident_catalog import ResidentCatalog


def coverage(root):
    city,=read(root/'municipalities.json')['municipalities']
    name=read(root/'municipalities.json')['municipalities'][city]['name_he']
    with TemporaryDirectory() as tmp:
        catalog=ResidentCatalog(root,Path(tmp),'Katzrin')
        directory=Tenders(city,catalog,name)
        counts=Counter()
        access={}
        for row in directory.items:
            if 'fields' not in row:
                continue
            fields=row['fields']
            number=fields['number']
            if len(directory.by_key[number])!=1:
                access[row['doc']]=dict(number=number,mode='sources_only',reason='Multiple publications or identities')
                continue
            assert row['valid'] and not row.get('listing_conflict')
            served=[k for k in fields if k not in ('number','price_terms') and render(row,k,'')]
            if 'meeting' in served and render(row,'meeting','איפה'):
                served.append('venue')
            served.extend(k+'_time' for k in ('published','closing','meeting','clarification')
                          if k in served and TIME.search(fields[k]))
            assert served
            counts.update(served)
            access[row['doc']]=dict(number=number,mode='direct',fields=served)
    stats=read(folder/'inventory.json')['stats']
    return dict(archive=stats,reviewed_access=dict(Counter(r['mode'] for r in access.values())),
                eligible_fields=dict(counts),records=access)


if __name__=='__main__':
    result=coverage(Path(sys.argv[1]))
    save(folder/'coverage.json',result)
    print(result['reviewed_access'],result['eligible_fields'])
