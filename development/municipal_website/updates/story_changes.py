"""Read-only change detection for private, independently reviewed Katzrin editions."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from inputs import CITY, check, digest, encode, live_epoch, read_attempts, read, ro, sha
from research_targets import source_set
import story_preview as preview
from municipal_research import ledger, permit
from municipal_research.stories import sources
import store


def dependencies(root, pin):
    """Read identities and dependencies even if a source can no longer be displayed."""
    info = read(permit.private(root/'edition.json'))
    check(info['edition'] == pin == digest(info['files']) and info['scope'] == preview.NOTICE
          and info['publication'] is False and set(info['files']) == set(preview.FILES)
          and all(sha(permit.private(root/f)) == h for f, h in info['files'].items()),
          'Different private edition')
    case = Path(info['case'])
    grants = read(permit.private(case/'permissions.json'))
    snapshot = read(permit.private(case/'snapshot.json'))
    with preview.review.database(case) as db:
        job, scope, state = preview.review.job_info(db)
        check(state in ('review', 'submission_unknown') and scope['snapshot'] == digest(snapshot)
              and digest(ledger.source_slice(snapshot)) == scope['inventory'], 'Changed study')
        start, = db.execute("select detail from history where job=? and stage='started'", (job,)).fetchone()
        binding = preview.review.signature(job, json.loads(start))['binding']
        check(binding['workspace'] == str(case) and binding['job'] == job and binding['city'] == 4100
              and binding['permissions'] == sha(case/'permissions.json'), 'Changed study permission')
    selected = read(root/'permissions.json')
    for h, row in selected.items():
        check(row['source'] == snapshot['objects'][h]['grant'] == digest(grants[h])
              and row['parent'] == info['parent'] and row['city'] == grants[h]['city'] == 4100,
              'Different Reader permission')
    data = read(root/'study.json')
    records = {}
    with ro(root/'knowledge.sqlite3') as db:
        for key, kind, revision, h in db.execute(
            'select o.id,o.kind,o.revision,l.sha from knowledge_objects o '
            'join knowledge_support s on o.id=s.object join knowledge_locators l on s.evidence=l.id'):
            check(h in selected, 'Unknown original in knowledge index')
            records.setdefault(key, dict(kind=kind, revision=revision, sources=set()))['sources'].add(h)
        check(len(records) == db.execute('select count(*) from knowledge_objects').fetchone()[0],
              'Missing knowledge support')
        questions = {k:json.loads(raw) for k,raw in
                     db.execute("select id,json_extract(details,'$.claims') from items where kind='question'")}
    links = data['links']
    for card in links.values():
        claims = card['claims']
        check(claims and all(records[k]['revision'] == v for k,v in claims.items())
              and {s['sha'] for s in card['sources']} == set().union(*(records[k]['sources'] for k in claims)),
              'Unpaired claim or original')
    check(questions == {x['reader']:x['claims'] for x in links.values() if x['kind']=='answer'},
          'Unpaired question route')
    return {h:grants[h] for h in selected}, links, records


def inventory(used):
    """Use the owner's permission-filtered inventory. Keep additions outside the old study."""
    for _ in read_attempts():
        epoch = live_epoch([store.CORPUS])
        current = _inventory(used)
        if live_epoch([store.CORPUS]) == epoch:
            return current
    raise ValueError('Owner database changed during scan')


def _inventory(used):
    owner = sources.available()
    current = {}
    for h, row in owner.items():
        path = Path(row['path'])
        st = path.stat()
        file = [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns]
        item = dict(owner=digest(row), file=file)
        if h in used:
            item['bytes'] = sha(path)
            end = path.stat()
            check(file == [end.st_dev, end.st_ino, end.st_size, end.st_mtime_ns], 'Original changed during scan')
        current[h] = item
    return current


def plan(edition, used, links, records, current, previous=None):
    """Membership suggests work for a researcher. Exact dependencies determine stale evidence."""
    if previous is not None:
        check(previous['edition'] == edition and previous['observation'] == digest(previous['inventory']),
              'Unrelated or damaged earlier observation')
    index = {h:digest(v) for h,v in current.items()}
    old = previous['inventory'] if previous is not None else index
    holds = {}
    for h, row in used.items():
        now = current.get(h)
        if now is None:
            holds[h] = 'unavailable or no longer permitted'
        elif now['bytes'] != h:
            holds[h] = 'original bytes changed'
        elif now['owner'] != row['owner']:
            holds[h] = 'owner record changed on the same original'
        elif now['file'] != row['file']:
            holds[h] = 'file binding changed'
    stale = {key:sorted(r['sources'].intersection(holds)) for key,r in records.items()
             if r['sources'].intersection(holds)}
    affected = {}
    topics = defaultdict(list)
    for key, card in links.items():
        reasons = {s['sha'] for s in card['sources'] if s['sha'] in holds}
        if reasons:
            check(reasons == {h for k in card['claims'] for h in stale.get(k, [])},
                  'Reader and knowledge dependencies disagree')
            affected[key] = dict(kind=card['kind'], subject=card['subject'], originals=sorted(reasons),
                                 reader=card.get('reader'), placement=card.get('placement'))
            topics[card['subject']].append(key)
    return dict(edition=edition, observation=digest(index), inventory=index,
                baseline=previous is None, newly_available=sorted(index.keys()-old.keys()),
                unavailable=sorted(old.keys()-index.keys()),
                changed=sorted(h for h in index.keys() & old.keys() if index[h]!=old[h]),
                holds=holds, content=affected, knowledge=stale, review_subjects=dict(topics),
                question_routes=sorted(x['reader'] for x in affected.values() if x['kind']=='answer'),
                unaffected_cards=len(links)-len(affected), publication=False, model_calls=0)


def scan(root, pin, previous=None):
    used, links, records = dependencies(root, pin)
    return plan(pin, used, links, records, inventory(used), previous)


def shared_pages(base, links):
    """List every previous item citing a common physical page. Never infer topic identity."""
    issues = {r['id']:r['title'] for r in base['issues'] if r['city']==CITY}
    pages = defaultdict(list)
    for kind, rows in [('event', base['events'].values()), ('question', base['questions'])]:
        for row in rows:
            if row.get('city', CITY) != CITY or (row['issue'] not in issues and row['issue']):
                continue
            for ref in source_set(row):
                pages[ref].append((kind, row))
    result = {}
    for key, item in links.items():
        subject = result.setdefault(item['subject'], dict(cards={}, prior={}))
        matches = []
        for source in item['sources']:
            for n in source['pages']:
                before = pages[source['sha'], n]
                if not before:
                    continue
                ids = []
                for kind, row in before:
                    ref = kind+'/'+row['id']
                    ids.append(ref)
                    subject['prior'].setdefault(ref, dict(id=row['id'], kind=kind, before=digest(row),
                        heading=row['title'] if kind=='question' else row['heading'],
                        issue=row['issue'], title=issues.get(row['issue'])))
                matches.append(dict(sha=source['sha'], page=n, previous=sorted(ids)))
        subject['cards'][key] = dict(kind=item['kind'], review=item['review'], pages=matches)
    return result


def compare_pages(root, pin, parent):
    """Keep the previous website on the evaluation side of a completed review."""
    identity = sha(parent/'release.json')
    info, _, _ = preview.verify(root, parent, identity)
    check(info['edition']==pin, 'Changed comparison edition')
    prior = parent/'site/resident/timeline.json'
    content = (root/'study.json').read_bytes()
    previous = prior.read_bytes()
    check(sha256(content).hexdigest() == info['files']['study.json']
          and sha256(previous).hexdigest() == read(parent/'release.json')['files']['resident/timeline.json']
          and sha(parent/'release.json') == identity, 'Changed comparison input')
    subjects = shared_pages(json.loads(previous), json.loads(content)['links'])
    stories, _, _ = preview.reviewed(Path(info['case']), Path(info['review']), info['stage'])
    for story in stories:
        if story['id'] not in subjects:
            continue
        subject = subjects[story['id']]
        subject['title'] = story['title']
        latest = {r['id']:r for r in story['cards']}
        for key, card in subject['cards'].items():
            check(latest[key]['review']==card['review'], 'Changed proposal during comparison')
            card['heading'] = latest[key]['heading']
    check(all('title' in row for row in subjects.values()), 'Unpaired reviewed subject')
    return dict(edition=pin, parent=identity, targets_approved=False,
                scope='Common PDF bytes and physical pages only. Neither identity nor an update is inferred.',
                subjects=subjects)


def restricted_copy(root, pin, parent, destination):
    """Prepare a narrower copy only. A return or new original still needs separate review."""
    report = scan(root, pin)
    if not report['holds']:
        return None
    info = read(root/'edition.json')
    prior = read(root/'study.json')
    check(info['edition'] == pin and sha(parent/'release.json') == info['parent']
          and destination.resolve() == destination and not destination.exists(),
          'Choose the matching parent and an unused private destination')
    removed = set(report['holds']).union(prior.get('excluded', []))
    with TemporaryDirectory(dir=destination.parent) as temp:
        new = Path(temp)/'restricted'
        data = preview.build(Path(info['case']), Path(info['review']), parent, new, info['stage'],
                             excluded=removed)
        validated, bank, _ = preview.verify(new, parent, info['parent'])
        after = read(new/'study.json')
        check(data == validated and set(bank) == set(read(root/'permissions.json'))-removed
              and set(after['links']) <= prior['links'].keys()-report['content'].keys()
              and all(after['links'][k] == prior['links'][k] for k in after['links']),
              'Unexpected content in restricted copy')
        check(scan(root, pin)['holds'] == report['holds'] and not destination.exists(),
              'Source changes during preparation')
        new.rename(destination)
    return dict(edition=data['edition'], previous=pin, excluded=sorted(removed), activated=False,
                retained=len(after['links']), removed=sorted(prior['links'].keys()-after['links'].keys()))


def describe(result):
    """Summarize changes against a fixed edition without accepting an updated baseline."""
    lines = ['Katzrin · private reviewed stories',
             f"{len(result['inventory'])} eligible archive files. "
             f"{len(result['newly_available'])} newly available, {len(result['changed'])} changed, "
             f"{len(result['unavailable'])} unavailable since the saved scan.",
             f"{result['unaffected_cards']} unaffected story items. "
             f"{len(result['content'])} items, {len(result['question_routes'])} saved answers and "
             f"{len(result['knowledge'])} index entries require review."]
    for name, group in (('Available','newly_available'),('Changed','changed'),('Unavailable','unavailable')):
        for h in result[group]:
            lines.append(f"{name}   {preview.knowledge.doc(h)}   {result['holds'].get(h, '')}".rstrip())
    for subject, cards in sorted(result['review_subjects'].items()):
        lines.append(subject)
        for k in cards:
            row = result['content'][k]
            lines.append('  '+row['kind']+'   '+(row['reader'] or k)+'   '+
                         ', '.join(preview.knowledge.doc(h) for h in row['originals']))
    lines.append('No content was changed, no model was called and nothing was published.')
    return '\n'.join(lines)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('view', type=Path)
    parser.add_argument('edition')
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--save', type=Path)
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--restrict', type=Path, metavar='NEW_VIEW')
    parser.add_argument('--overlap', type=Path, metavar='COMPARISON')
    parser.add_argument('--parent', type=Path)
    args = parser.parse_args()
    if args.overlap:
        if not args.parent or args.restrict or args.save or args.summary or args.previous:
            parser.error('Use --overlap COMPARISON with --parent PARENT as a separate operation')
        matches = compare_pages(args.view.resolve(), args.edition, args.parent.resolve())
        sources.save(args.overlap, matches)
        for key, row in matches['subjects'].items():
            print(key, len(row['prior']), 'earlier items with common pages')
        raise SystemExit
    if args.restrict or args.parent:
        if not (args.restrict and args.parent) or args.save or args.summary or args.previous:
            parser.error('Use --restrict NEW_VIEW with --parent PARENT as a separate operation')
        copy = restricted_copy(args.view.resolve(), args.edition, args.parent.resolve(), args.restrict.absolute())
        print(encode(copy) if copy else 'No documents to withdraw. No copy prepared.')
        raise SystemExit
    if args.summary and not args.previous:
        parser.error('A summary requires a previous observation')
    if not args.save and not args.summary:
        parser.error('Use --save for a new observation or --summary to inspect changes')
    result = scan(args.view.resolve(), args.edition,
                  read(permit.private(args.previous.resolve())) if args.previous else None)
    if args.save:
        sources.save(args.save, result)
    print(describe(result) if args.summary else encode({k:v for k,v in result.items() if k != 'inventory'}))
