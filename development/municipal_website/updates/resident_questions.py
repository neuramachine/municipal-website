"""Private, source-bound continuing questions on an existing Reader preview.

The coordinator proposes answers. The review file records independent judgments
and concise edited copy. Nothing here decides the meaning of a source or issues
a message, writes a subscription, changes an edition or launches research.
"""
from collections import defaultdict
from pathlib import Path
from threading import Lock
import os
import sqlite3
import sys

import archived_research as web
import content_export as export
import content_inventory as inventory
import content_jobs as jobs
import story_review
import story_worker_copy
import subject_preview
from inputs import WORK, check, digest, encode, read, sha
from municipal_research import permit
from municipal_research.stories import sources

PORTS = {'resident-questions': (32326, 32327)}


def decision(initial, blind, verdict=None):
    """A disagreement cannot silently become a notification."""
    check(blind.get('label') in ('supported', 'partial', 'unable_to_judge')
          and blind.get('reason') and blind.get('evidence') and initial.get('reason'),
          'Missing independent source judgment')
    if verdict is None:
        check(initial['notice'] == blind['notice'], 'Independent resolution required')
    else:
        check(verdict.get('reason') and verdict.get('evidence'), 'Incomplete adjudication')
    notice = (verdict or blind)['notice']
    check(notice in ('baseline', 'silent', 'hold', 'inform', 'correct'), 'Unreviewed alert')
    return notice


def announcements(projects):
    """One event per reviewed development. Silent siblings do not subscribe by proxy."""
    events = {}
    for project in projects:
        for q in project['questions']:
            for step, v in enumerate(q['versions'], 1):
                check((v['notice'] == 'baseline') == (step == 1), 'Wrong update baseline')
                if v['notice'] not in ('inform', 'correct'):
                    continue
                correction = v['message'] if v['notice'] == 'correct' else None
                event = digest([project['id'], v['development'], correction])
                notice = events.setdefault(event, dict(id=event, project=project['id'], step=step,
                    heading=project['label'], text=v['message'], questions=[]))
                if q['id'] in notice['questions'] and notice['text'] == v['message']:
                    continue
                check(notice['text'] == v['message'] and v['message'],
                      'Conflicting summaries for the same development')
                if step != notice['step']:
                    notice.setdefault('steps',{})[q['id']]=step
                notice['questions'].append(q['id'])
    return list(events.values())


def evidence_handles(packet, finding, copies, sections, held):
    """Map packet-local handles back to the exact PDF page or archived web section."""
    handles = {}
    check(set(packet['originals']) == set(finding['pages']), 'Incomplete independent source packet')
    for k, p in finding['pages'].items():
        page = packet['originals'][k]
        h, n = p['sha'], p['physical']
        check(h not in held and copies.get(h) == 'doc-'+h[:20]
              and (page['doc'], page['page'], page['image']) == ('d'+h[:7], n, p['image'])
              and (page['period'] == 'new') == (h == finding['original']),
              'Restricted, mismatched or stale original')
        handles[k] = dict(sha=h, page=n, doc=copies[h], image=p['image'], grant=p['grant'])
    for prefix, item in packet['sections'].items():
        h = item['version']
        check(prefix == 'W'+h[:7] and h not in held and copies.get(h) == 'doc-'+h[:20],
              'Unbound archived version')
        for i, text in item['sections'].items():
            witness = sections.get((h, int(i)))
            check(witness and witness['sectionText'] == text, 'Unreviewed archived section')
            handles[prefix+':'+i] = witness
    return handles


def reviewed_version(copy, original, blind, verdict, handles, previous, tag, label):
    notice = decision(original, blind, verdict)
    check(copy['notice'] == notice and copy['result'] in ('confirmed', 'corrected')
          and (verdict is None or copy['result'] == 'corrected'),
          'A draft or disputed change cannot enter a preview')
    check(copy.get('references') and all(copy.get(k, '').strip() for k in
          ('answer', 'missing', 'why', 'action', 'effect', 'lead', 'inquiry', 'heading'))
          and (not previous or copy.get('delta')), 'Incomplete resident review')
    validated = set(blind['evidence']) | set((verdict or {}).get('evidence', []))
    proof = []
    for k, note in copy['references'].items():
        check(k in handles and k in validated and note.strip(), 'Unreviewed citation '+tag+'/'+k)
        p = handles[k]
        proof.append(dict(p, title=label[p['sha']], note=note))
    check(any('page' in r for r in proof), 'Missing direct original support')
    if notice == 'hold':
        check(previous and copy['answer'] == previous['answer'], 'A held change replaced the answer')
    keys = ('heading', 'answer', 'effect', 'missing', 'action', 'lead', 'inquiry', 'delta',
            'more', 'why', 'notice', 'when', 'message', 'development', 'coverage')
    v = {k:copy[k] for k in keys if k in copy}
    v.update(proof=proof, previous=previous['revision'] if previous else None,
             scope=blind['label'], result=copy['result'], resolution=verdict['reason'] if verdict else None,
             review=digest([tag, original, blind, verdict, copy]))
    return dict(v, revision=digest(v))


def proof_index(parent, sources_seen, paths):
    refs = {}
    for item in sources_seen:
        job = web.HOME/'jobs'/item['job']
        result = web.current(job)
        check(digest(result) == item['digest'], 'Changed website review')
        paths.update({job/'case/research.sqlite3', job/'case/snapshot.json', job/'review/replay.json'})
        for card in result['cards']:
            for part in card['evidence']:
                h, n = part['sha'], part['section']
                if (h, n) in refs:
                    continue
                capture = web.capture(parent, h)
                check(part['text'] == capture['words'][str(n)], 'Missing original web section')
                refs[h, n] = dict(doc=capture['doc'], sha=h, section=n, sectionText=part['text'], url=capture['url'],
                                  captured=capture['captured'], receipt=digest(part))
                folder = parent/'site/resident'
                paths.add(folder/'web-copies'/(h+'.txt') if capture['media'] == 'text/plain'
                          else folder/'official-sources.zip')
    return refs


def load_reviews(root, spec, paths, findings, copies, sections, held):
    """Bind separate, blind reviews to the very pages that were supplied."""
    def checked(name):
        file = permit.private(root/'review'/name)
        paths.add(file)
        check(sha(file) == spec['reviewed'][name], 'Changed review '+name)
        return read(file)
    evidence = {}
    for i, batch in enumerate(spec['deliveries'], 1):
        packets = checked('slice'+str(i)+'.json')['items']
        blind = checked('independent'+str(i)+'.json')
        check(blind['human'] is False and set(packets) == set(blind['items']) == set(batch),
              'Different review coverage')
        for tag in batch:
            item, reviewed = packets[tag], blind['items'][tag]
            f = findings[tag]
            check(not f['held'] and set(item['questions']) == set(reviewed['answers']) ==
                  {a['key'] for a in f['proposal']['answers']}, 'Incomplete initial or independent review')
            for p in item['originals'].values():
                img = permit.private(Path(p['file']))
                check(img.parent == root/'originals' and sha(img) == p['image'], 'Changed physical image')
                paths.add(img)
            refs = evidence_handles(item, f, copies, sections, held)
            verdicts = {}
            if 'verdict-'+tag+'.json' in spec['reviewed']:
                dispute = checked('dispute-'+tag+'.json')
                arb = checked('verdict-'+tag+'.json')
                verdicts = arb['answers']
                check(arb['human'] is False and dispute['id'] == tag
                      and dispute['source']['originals'] == item['originals']
                      and set(verdicts) == set(dispute['views']), 'Different adjudication')
            evidence[tag] = (refs, reviewed, verdicts)
    return evidence


def present(spec, site, geo, findings, evidence, categories=None):
    projects, ids, latest, handled = [], {}, {}, set()
    issues = {x['id'] for x in site['issues']}
    questions = {q['id']:q['issue'] for q in site['questions']}
    records = {r['milestone']:r for r in site['records'] if r['is_decision']}
    for item in spec['projects']:
        topic, ident = item['topic'], item['id']
        check(ident in issues and topic not in latest, 'Missing or duplicate project')
        project = {k:item[k] for k in ('id', 'icon', 'label')}
        project['matches'] = list(item['matches'])
        if 'map' in item:
            m = item['map']
            feature = geo['features'][m['id']]
            check(digest([feature, geo['sources'][feature['source']]]) == m['binding']
                  and m['note'].strip(), 'Location changed or missing precision')
            project['map'] = m
        qs = {}
        for q in item['questions']:
            key, name = q['key'], q['id']
            check(key not in ids and name not in ids.values() and questions.get(name, ident) == ident,
                  'Conflicting question identity')
            ids[key] = name
            qs[key] = dict(id=name, title=q['title'], teaser=q['teaser'], versions=[])
        previous = None
        for step, row in enumerate(item['revisions'], 1):
            tag = row['tag']
            f = findings[tag]
            check(tag not in handled and f['subject'] == topic and f['previous'] == previous
                  and set(qs) == set(row['answers']), 'Repeated, missing or reordered development')
            previous = digest(f)
            handled.add(tag)
            refs, independent, arb = evidence[tag]
            first = {a['key']:a for a in f['proposal']['answers']}
            for key, q in qs.items():
                history = q['versions']
                copy = dict(row['answers'][key], when=row['when'], message=row.get('message', ''),
                            development=row['development'], coverage=row['coverage'])
                v = reviewed_version(copy, first[key], independent['answers'][key], arb.get(key), refs,
                                     history[-1] if history else None, tag, spec['labels'])
                linked = []
                for milestone in copy.get('decisions', []):
                    record, event = records[milestone], site['events'][milestone]
                    check(record['issue'] == ident and any(p['sha'] == event['source']['sha']
                          and p.get('page') in event['pages'] for p in v['proof']),
                          'Decision without matching primary evidence')
                    linked.append(dict(id=record['id'], milestone=milestone, title=event['heading']))
                v['decisions'] = linked
                history.append(v)
        project['questions'] = list(qs.values())
        # Reuse only the Reader's published relationships on a cited decision.
        for q in qs.values():
            for record in q['versions'][-1]['decisions']:
                for key, label in (categories or {}).get(record['id'], {}).items():
                    project['matches'].append(dict(key='topic:'+key, question=q['id'],
                        why=f'בחרתם לעקוב אחרי התחום ״{label}״. ההחלטה קשורה לשאלה הזו.'))
        projects.append(project)
        latest[topic] = item['revisions'][-1]['tag']
    check(handled == set(evidence) == set(findings), 'Unreviewed arrival')
    interests = []
    topics = {q['key']:item['topic'] for item in spec['projects'] for q in item['questions']}
    for entry in spec['interests']:
        picks = []
        for pick in entry['picks']:
            k = pick['key']
            tag = latest[topics[k]]
            initial = {a['interest']:a['value'] for a in findings[tag]['proposal']['recommend']}
            rating = evidence[tag][1]['audience'][entry['id']]
            check(initial[entry['id']] in ('high', 'medium') and 'skip' not in rating.values()
                  and pick['why'].strip(), 'Unconfirmed recommendation')
            picks.append(dict(question=ids[k], why=pick['why']))
        check(0 < len(picks) <= 3 and len({r['question'] for r in picks}) == len(picks),
              'Invalid selection for an interest')
        interests.append(dict(id=entry['id'], label=entry['label'], picks=picks))
    return dict(as_of=spec['as_of'], projects=projects, interests=interests,
                notices=announcements(projects))


def assemble(root):
    check(root.is_relative_to(WORK) and permit.private(root) == root, 'Expected private preview')
    final = permit.private(root/'review/final.json')
    pin = sha(final)
    spec = read(final)
    jobs22 = tuple(Path(s) for s in spec['base'])
    state, summary, prior = subject_preview.assemble(jobs22)
    check(spec['edition'] == summary['edition'] and not summary['installed']
          and spec['human'] is False and spec['publication'] is False, 'Changed private baseline')
    parent = jobs.latest()[1]
    job = permit.private(root/'jobs'/spec['job'])
    case = job/'case'
    paths = {final, job/'intake.json', job/'review/replay.json', job/'operator/files.json',
             case/'desk.json', case/'snapshot.json', case/'permissions.json', case/'research.sqlite3',
             parent/'site/resident/geography.json', parent/'site/resident/official-web.json'}
    desk = read(permit.private(case/'desk.json'))
    intake = read(permit.private(job/'intake.json'))
    receipt = story_worker_copy.audit_closed(case)
    check(receipt == read(permit.private(job/'review/replay.json')) and digest(receipt) == spec['receipt']
          and receipt['phase'] == 'resident questions' and receipt['state'] == 'requires_independent_review'
          and not receipt['publication'] and not receipt['decision_admission'] and not receipt['unassigned']
          and intake['mode'] == 'simulation' and desk['intake'] == digest(intake)
          and desk['prior_edition'] == intake['edition'] == summary['base']['edition']
          and jobs.same_release(intake['parent'],parent,scan=intake['scan']) == desk['parent'],
          'Changed or incomplete resident investigation')
    snapshot = read(permit.private(case/'snapshot.json'))
    needed = set(desk['documents'])
    held = jobs.text_holds()
    check(not held.keys() & needed and needed == set(snapshot['objects']), 'Unavailable original')
    sources.check(snapshot, case, needed)
    paths.update(case/(h+'.pdf') for h in needed)
    findings = {}
    with story_review.database(case) as db:
        for delivery in receipt['deliveries']:
            for t in delivery['topics']:
                tag = t['tag']
                row = story_review.stored(db, receipt['job'], tag)
                check(digest(row) == t['version'] == receipt['fields'][tag], 'Unbound investigation')
                findings[tag] = row
    check(spec['deliveries'] == [[t['tag'] for t in d['topics']] for d in receipt['deliveries']],
          'Different simulated arrivals')
    families = {case: needed}
    sections = proof_index(parent, spec['web'], paths)
    web_rights = []
    for w in spec['web']:
        folder = web.HOME/'jobs'/w['job']/'case'
        families[folder] = set(read(folder/'snapshot.json')['objects'])
        for source in read(folder/'snapshot.json')['objects'].values():
            grant = WORK/'web-rights'/(source['grant']+'.json')
            paths.add(grant)
            web_rights.append(grant.with_suffix('.revoked'))
        paths.add(folder/'permissions.json')
    site = state['site']
    reviews = load_reviews(root, spec, paths, findings, site['source_copies'], sections, held)
    geo = read(parent/'site/resident/geography.json')
    release = read(parent/'release.json')
    published = parent/'site/resident/presentation.json'
    check(sha(published) == release['files']['resident/presentation.json'], 'Changed topic graph')
    paths.add(published)
    graph = read(published)['topic_graph']
    names = {n['id']:n.get('label_he') or n.get('label') for n in graph['nodes'] if n['kind']=='category'}
    categories = {a['episode_id']:{i:names[i] for i in a['topic_ids'] if names.get(i)}
                  for a in graph['assignments'] if a.get('review_status') == 'independently_reviewed_codex'}
    data = present(spec, site, geo, findings, reviews, categories)
    watch = export.guard_for(paths, release, dict(roots=families, text_holds=held))
    def guard():
        prior()
        watch()
        check(not any(r.exists() for r in web_rights), 'Web access withdrawn')
    guard()
    check(pin == sha(final), 'Review changed during assembly')
    return dict(site, resident_questions=data), digest([summary['edition'], pin, data]), guard


def inventory_rows(data):
    """Only current answers have searchable metadata. An answer is never original evidence."""
    rows = {}
    for p in data['projects']:
        family = 'resident-topic:'+p['id']
        inventory.add(rows, 'resident-topic', p['id'], 'private_study',
                      dict(label=p['label'], location=p.get('map'), questions=[q['id'] for q in p['questions']]),
                      inventory.rights())
        for q in p['questions']:
            prior = None
            for v in q['versions']:
                deps, pages, parts = [family], defaultdict(set), []
                if prior:
                    deps.append('answer-version:'+prior)
                for s in v['proof']:
                    ident = s['sha']+(':'+str(s['page']) if 'page' in s else '#'+str(s['section']))
                    locator = {k:a for k,a in s.items() if k not in ('note','title','source_review')}
                    if 'source_review' in s:
                        # The same page can be rendered and granted independently
                        # under several scopes. Do not overwrite an earlier receipt.
                        ident += ':'+digest(locator)
                    evidence = 'locator:'+ident
                    if evidence not in rows:
                        inventory.add(rows, 'locator', ident, 'original_reference', dict(locator=locator),
                                      inventory.rights(evidence=True))
                    check(rows[evidence]['payload']['locator'] == locator, 'Conflicting original reference')
                    deps.append(evidence)
                    if 'page' in s:
                        pages[s['doc']].add(s['page'])
                    parts.append(dict(reference=evidence, purpose=s['note']))
                revision = v['revision']
                check(v['previous'] == prior, 'Broken revision history')
                context = dict(question=q['id'], project=p['id'], revision=revision,
                               previous=prior, scope=v['coverage'], date=v['when'], change=v.get('delta'),
                               unresolved=v['missing'], references=parts, decisions=v['decisions'],
                               review=v['review'], notification=v['notice'], support=v['scope'],
                               outcome=v['result'], adjudicated=bool(v['resolution']))
                if evidence:=v.get('knowledge'):
                    context.update(aliases=evidence['aliases'],views=evidence['views'],
                                   places=evidence['places'],claims=sorted(evidence['claims']))
                    for label,proof in evidence['claims'].items():
                        ref='resident-fact:'+label
                        entry=inventory.entry('resident-fact',label,'reviewed_source',proof,
                              inventory.rights(attributed=True,evidence=True),[
                              part['reference'] for part,s in zip(parts,v['proof'],strict=True)
                              if label in s.get('source_review',[])])[1]
                        check(entry['dependencies'] and rows.get(ref,entry)==entry,'Unbound reviewed fact')
                        rows[ref]=entry
                        deps.append(ref)
                inventory.add(rows, 'answer-version', revision, 'independent_review',
                              dict(context=context, answer=v['answer'], reason=v['why']),
                              inventory.rights(attributed=True), deps)
                prior = revision
            item = dict(title=q['title'], text=v['answer']+' '+v['missing'],
                        links=[[doc, sorted(nums)] for doc, nums in sorted(pages.items())],
                        metadata=dict(context, related=[a['id'] for a in p['questions'] if a != q],
                                      finding=v['answer'], next_evidence=v['lead'], action=v['action']))
            inventory.add(rows, 'question', q['id'], 'resident_review', item,
                          inventory.rights(attributed=True), ['answer-version:'+prior])
            if 'knowledge' in v:
                for kind in v['knowledge']['views']:
                    inventory.add(rows,'resident-'+kind,q['id'],'reviewed_view',
                        dict(revision=prior,question=q['id'],project=p['id'],answer=v['answer'],
                             limit=v['missing'],references=parts,when=v['when'],places=context['places']),
                        inventory.rights(attributed=True),['answer-version:'+prior])
    return rows


def affected(rows, changed):
    """Route archive changes (including same-PDF edits) for review, never decide significance."""
    before = export.revisions(rows)
    after = {k:v for k,v in before.items() if rows[k]['kind'] != 'locator'
             or rows[k]['payload']['locator']['sha'] not in changed}
    impact = export.compare(before, after, set())
    return sorted(rows[k]['id'] for k, change in impact.items() if change[3] and rows[k]['kind']=='question')


def verify(root, site, guard):
    dest = permit.private(root/'handoff')
    rows = inventory_rows(site['resident_questions'])
    database = dest/export.DB
    guard()
    if not database.exists():
        export.write_index(database, rows, {})
    export.verify_index(dest, jobs.latest()[1]/'site/resident', rows, {})
    guard()
    return len(rows)


def open_pair(root, parent, identity, name):
    check(name in PORTS and jobs.latest()[1] == parent and sha(parent/'release.json') == identity,
          'Different private Reader')
    site, edition, guard = assemble(root)
    # The Reader and the gateway request assets concurrently. A change in the
    # archive should trigger one revalidation at a time. Every request still
    # checks the current permissions, including withdrawals made while waiting.
    checking = Lock()
    def valid():
        try:
            with checking:
                guard()
            return True
        except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
            print('Resident preview withheld:', exc, file=sys.stderr)
            return False
    return dict(timeline=encode(site).encode(), edition=edition), valid


if __name__ == '__main__':
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ['--serve']:
        import reader
        folder = jobs.latest()[1]
        reader.serve(folder, 'resident-questions', sha(folder/'release.json'), registered_case=root)
    else:
        check(sys.argv[2:] in ([], ['--handoff']), 'Use PRIVATE_ROOT [--serve|--handoff]')
        site, edition, guard = assemble(root)
        data = site['resident_questions']
        count = None
        if sys.argv[2:]:
            (root/'handoff').mkdir(mode=0o700, exist_ok=True)
            count = verify(root, site, guard)
        guard()
        print(encode(dict(edition=edition, projects=len(data['projects']), alerts=len(data['notices']),
                          inventory=count, publication=False)))
