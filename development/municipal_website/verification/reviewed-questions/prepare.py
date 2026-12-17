"""Offline import of trusted prior reviews and one reconciled wording batch."""
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

HERE = Path(__file__).resolve().parent
WEB = HERE.parents[1]
sys.path[:0] = [str(WEB), str(WEB/'deployment/macos')]
from answer_enrichment import reviewed, ResearchIndex, ResidentCatalog
from answer_records import bind, dependencies, fingerprint
from enrichment import check, digest, encode
from manage import source_package, web_sources


def compile_catalogue(index, manifest, registered, inputs_root):
    # Read only the earlier ID and version receipts. No vectors or experimental selector.
    prior = inputs_root/'answer-expansion'
    for name, expected in {
        'answer-expansion/freeze.json':'1bbde1527e3c63dc010d6d31fdaffea9905721319d5f339a0e5d705e4a050394',
        'answer-enrichment/reviews.jsonl':'2b154dfb31735d31b23284aa638def43d8b39994aa09c5a5bd3673f7df4c8bc7',
        'answer-expansion/reviews.jsonl':'c772bbe953957ddcfb8f2725c2a5b118ec019f35eea6ca8c1f9047098f62a56e',
    }.items():
        check(fingerprint(inputs_root/name)==expected, 'Changed review input: '+name)
    frozen = json.loads((prior/'freeze.json').read_bytes())
    path = prior/'answers.sqlite3'
    check(manifest['snapshot'] == frozen['snapshot'] and fingerprint(path) == frozen['answer_sha256'],
          'Different approved snapshot or prior answer inventory')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
        inputs = json.loads(db.execute('SELECT inputs FROM edition').fetchone()[0])
        check(inputs == dependencies(index), 'Stale indexes or specialist receipts')
        old = {}
        for raw, in db.execute('SELECT card FROM answers'):
            card = json.loads(raw)
            old[digest([card['spans'], card['scope']])] = card
    cards, ids, stats = {}, {}, Counter()
    for directory in (inputs_root/'answer-enrichment', prior):
        for line in (directory/'reviews.jsonl').read_text().splitlines():
            c = reviewed(json.loads(line))
            if not c or not (c['scope']=='public' and c['family'] in ('service','web')
                             or c['family'] in ('decision','research') and c['related']):
                stats['out_of_scope'] += 1
                continue
            original = c['id']
            canonical = old[digest([c['spans'],c['scope']])]
            key = canonical['id']
            check(key not in cards and original not in ids and c['questions']==canonical['questions'],
                  'Duplicate or changed questions')
            if key != original:
                check(key.startswith('section:') and any(valid and r['mode']=='direct' and
                      key=='section:'+digest(r) for r,valid,*_ in index.services.sections),
                      'Missing original service authority')
                c['id'] = key
            else:
                check(c['receipt']==canonical['receipt'], 'Changed answer receipt')
            check(all(registered.get(s['doc'])==s['sha'] for s in c['spans']), 'Unregistered citation')
            bind(index,c)
            ids[original] = key
            cards[key] = c
            stats[c['family']] += 1
    batch = set()
    for line in (HERE/'reviews.jsonl').read_text().splitlines():
        review = json.loads(line)
        proof = review.pop('proof')
        other = review['independent']
        check(proof==digest(review) and review['id']==other['id'] and other['reviewer']
              and other['reason'] and other['reference'] and other['uncertainty']
              and review['result']=='confirmed' and review['initial']['label']==other['label']==review['final'],
              'Unverified question association')
        c = cards[ids[review['record']]]
        batch.add(c['id'])
        check(len(batch)<=20 and c['family'] in ('service','web') and c['receipt']==review['receipt']
              and any(all(s[k]==v for k,v in review['source'].items()) for s in c['spans']),
              'Unbound question or outside batch')
        if review['final']=='include':
            c['questions'].append(review['question'])
            stats['added'] += 1
    return dict(snapshot=manifest['snapshot'], inputs=inputs, cards=list(cards.values()),
                merged={k:v for k,v in ids.items() if k!=v}, counts=dict(stats))


def open_index(root, manifest, temp):
    base = root/'research.sqlite3'
    os.environ.pop('MUNICIPAL_ANSWER_INDEX',None)
    os.environ.update(MUNICIPAL_RESEARCH_INDEX=str(base),
                      MUNICIPAL_REVIEWED_ENRICHMENT=str(root/'reviewed-search.sqlite3'),
                      MUNICIPAL_WEB_DIGEST=manifest['files']['resident/official-web.json'])
    with closing(sqlite3.connect((root/'corpus.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
        (name,), = db.execute('SELECT DISTINCT municipality FROM documents')
    with closing(sqlite3.connect(base.as_uri()+'?mode=ro',uri=True)) as db:
        city = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])['city']
    return ResearchIndex(base,root,city,ResidentCatalog(root,Path(temp),name))


if __name__=='__main__':
    start = perf_counter()
    root = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2])
    folder, manifest = source_package(root.parents[1])
    check(root==folder/'site/resident' and manifest['reader_only'], 'Approved Reader data required')
    registered = {**manifest['citations'], **web_sources(folder/'site',manifest)}
    with TemporaryDirectory() as temp:
        index = open_index(root,manifest,temp)
        inputs_root = Path(sys.argv[3]).resolve() if len(sys.argv)>3 else HERE.parent
        result = compile_catalogue(index,manifest,registered,inputs_root)
    with output.open('x') as stream:
        print(encode(result), file=stream)
    print(encode(dict(counts=result['counts'], merged=result['merged'], sha256=fingerprint(output),
                      seconds=perf_counter()-start, bytes=output.stat().st_size)))
