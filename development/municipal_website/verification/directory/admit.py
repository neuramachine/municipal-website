"""Join blind review and adjudication against the original approved captures."""
from collections import Counter
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile

from extract import folder, main_node, read, save
from enrichment import digest

def build(root):
    initial, independent, decisions, pages = [
        read(folder / (name+'.json')) for name in ('initial','independent','adjudication','pages')]
    assert initial.keys() == independent.keys()
    conflicts = {k for k,v in independent.items() if v['fields'] != initial[k]['fields']}
    assert decisions.keys() == conflicts
    sources = {}
    with ZipFile(root/'official-sources.zip') as archive:
        for doc,page in pages.items():
            raw = archive.read(page['member'])
            assert hashlib.sha256(raw).hexdigest() == page['sha']
            sources[doc] = main_node(raw).text('')
    records, review = [], {}
    city, = {v['city'] for v in initial.values()}
    for key, row in initial.items():
        other = independent[key]
        resolution = decisions.get(key, other)
        final = resolution['fields']
        doc = row['doc']
        assert row['sha'] == pages[doc]['sha']
        assert row['department'] == other['department'] == pages[doc]['title']
        assert sources[doc][row['start']:row['end']] == row['quote']
        assert final and all(v and v in row['quote'] for v in final.values())
        assert resolution['reason'] and resolution['evidence']
        status = 'confirmed' if final == row['fields'] else 'corrected'
        restricted = set()
        flags = set(other['flags'])
        if flags & {'unusual_domain','shared_contact','shared_mailbox'}:
            restricted.add('email')
        if 'short_fax' in flags:
            restricted.add('fax')
        review[key] = dict(initial=row['fields'], independent=other['fields'],
                           result=status, final=final, reason=resolution['reason'],
                           evidence=resolution['evidence'], uncertainty=resolution['uncertainty'],
                           flags=sorted(flags), restricted=sorted(restricted),
                           adjudication=decisions.get(key))
        payload = {k:row[k] for k in ('city','department','doc','page','sha','quote','start','end')}
        records.append(dict(payload,id=key,fields=final,review=status,restricted=sorted(restricted)))
    # Preserve separate citations even where different departments repeat the same listing.
    distinct = {digest(r['fields']) for r in records}
    stats = dict(pages=len(sources), listings=len(records), distinct=len(distinct),
                 prior_excerpts=sum(bool(r['reused']) for r in initial.values()),
                 decisions=len(decisions), results=dict(Counter(r['review'] for r in records)))
    print(stats)
    save('validation.json',dict(method='Codex judgments. Separate blind reviewer received original HTML, source IDs, offsets and rules without initial judgments. A different adjudicator reviewed the disputed interpretations against originals. No human review.',stats=stats,records=review))
    save(folder.parents[1]/'data'/'municipal-directory.json',dict(city=city,records=records,digest=digest(records)))

if __name__ == '__main__':
    build(Path(sys.argv[1]))
