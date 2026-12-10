"""Publish reviewed Katzrin resident services, decision histories, and evidence links."""

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVIEW = HERE.parents[2] / 'municipal_website/verification/katzrin-narratives'
CITY = 'municipality-katzrin'
RECEIPT = 'katzrin-narratives/services/'
RECORDED_ROOT = Path('/Users/igor/Desktop/projects/DocSegmantation')


def load(path):
    return json.loads(path.read_bytes())


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def asset(path):
    """Find reviewed files in this checkout or in its attached source archive."""
    path = Path(path)
    if path.is_relative_to(RECORDED_ROOT):
        relative = path.relative_to(RECORDED_ROOT)
        checkout = HERE.parents[3]
        for base in (checkout, (checkout / 'municipal_data/sources').resolve().parents[1]):
            if (base / relative).exists():
                return base / relative
    return path


def node(db, key, kind, title):
    db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?,?)', (key, CITY, kind, title))


def edge(db, issue, src, dst, role, text):
    db.execute('INSERT OR IGNORE INTO edges VALUES(?,?,?,?,?)', (issue, src, dst, role, text))


def catalog(db, edition, judgments):
    stories = {row['item_id']: row for row in load(REVIEW / 'review.json')['stories']}
    result = {}
    for key, row in edition['sources'].items():
        sha = row['sha']
        if 'story' in row:
            story = stories[row['story']]
            if story['comparison'] not in ('confirmed', 'corrected'):
                raise ValueError('Incomplete narrative review: ' + key)
            (source,) = (s for s in story['sources'] if s['sha256'] == sha)
            path, url, pages = asset(source['original_path']), source['public_url'], source['pages']
        else:
            check = judgments[row['review_id']]
            if row.get('original_sha', sha) not in check['source_hashes'] or check['result'] not in (
                'confirmed',
                'corrected',
            ):
                raise ValueError('Unverified external source: ' + key)
            if row.get('existing'):
                path = asset(db.execute('SELECT path FROM sources WHERE sha=?', (sha,)).fetchone()[0])
            else:
                path = HERE / 'evidence' / row['file']
            if 'original_sha' in row:
                # The local copy shows only Katzrin's provider card from the national list.
                extract = load(path)
                verified = check['reviewed_extract']
                if (
                    verified['sha256'] != sha
                    or extract['original_sha256'] != row['original_sha']
                    or any(extract.get(k) != v for k, v in verified['fields'].items())
                ):
                    raise ValueError('Provider excerpt differs from the reviewed directory entry')
            url, pages = row['url'], []
        if sha256(path) != sha:
            raise ValueError('Original differs from reviewed bytes: ' + str(path))
        db.execute(
            'INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)', (sha, str(path), path.suffix[1:], url, '')
        )
        node(db, 'doc:' + sha, 'document', row['title'])
        result[key] = dict(
            sha=sha,
            url=url,
            publisher=row['publisher'],
            title=row['title'],
            copy_label=row.get('copy_label', 'העותק שנבדק'),
            reviewed_pages=pages,
        )
    return result


def split_history(db, split):
    # Keep the old milestone IDs for existing bookmarks and graph evidence.
    old, new = split['from'], split['to']
    for stage in split['moved_stages']:
        if (
            db.execute('UPDATE milestones SET issue=? WHERE id=? AND issue=?', (new, stage, old)).rowcount
            != 1
        ):
            raise ValueError('Missing stage to move: ' + stage)
        db.execute('UPDATE records SET issue=? WHERE milestone=?', (new, stage))
        db.execute('UPDATE links SET issue=? WHERE src=?', (new, stage))
        # Keep cross-topic background attached to its original source stage.
        db.execute('UPDATE edges SET issue=? WHERE issue=? AND a=?', (new, old, stage))
        db.execute(
            'UPDATE edges SET issue=?,a=? WHERE issue=? AND a=? AND b=?',
            (new, 'issue:' + new, old, 'issue:' + old, stage),
        )
    db.execute('UPDATE issues SET latest=?,status=?,gap=? WHERE id=?', (*split['prior_status'], old))
    db.execute(
        'UPDATE published_preview_histories SET stages_json=? WHERE issue=?',
        (encode(split['prior_history']), old),
    )
    for src, dst in split['background_pair_directions']:
        db.execute('DELETE FROM preview_pairs WHERE src=? AND dst=?', (src, dst))


def publish_stage(db, stage, sources, docs, judgments, review_file='services-validation.json'):
    source = sources[stage['source']]
    issue, sid, record = stage['issue'], stage['id'], stage['record']
    pages = stage['pages']
    if not set(pages).issubset(source['reviewed_pages']):
        raise ValueError('Unreviewed event page: ' + sid)
    seq = db.execute('SELECT coalesce(max(seq),0)+1 FROM milestones WHERE issue=?', (issue,)).fetchone()[0]
    selector = 'עמ׳ ' + ', '.join(map(str, pages)) if pages else source['title']
    # Several accounts can share a single physical page in an audited table.
    if stage.get('section'):
        selector += ' · ' + stage['section']
    db.execute(
        'INSERT INTO milestones VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (
            sid,
            issue,
            seq,
            record,
            stage['kind'],
            stage['title'],
            stage['body'],
            stage['date'],
            '.'.join(reversed(stage['date'].split('-'))),
            stage['date_role'],
            source['sha'],
            encode(pages),
            source['title'],
            source['publisher'],
            'מקור שנבדק במחקר',
            selector,
        ),
    )
    node(db, sid, 'record' if record else 'evidence', stage['title'])
    edge(db, issue, 'issue:' + issue, sid, 'החלטה בפרוטוקול' if record else 'מסמך משלים', stage['body'])
    edge(db, issue, sid, 'doc:' + source['sha'], 'מקור', selector)
    if not record:
        return
    check = judgments[stage['review_id']]
    doc = docs[source['sha']]
    if (
        stage['kind'] != 'vote'
        or doc['authority'] != 'official_protocol'
        or doc['municipality_id'] != CITY
        or check['final'] != stage['action']
        or check['date'] != stage['date']
        or check['excerpt'] != stage['excerpt']
        or source['sha'] not in check['source_hashes']
    ):
        raise ValueError('Decision differs from the independent reading: ' + record)
    for path, sha in [
        (doc['text_path'], doc['text_sha256']),
        *[(doc['images'][str(p)]['path'], doc['images'][str(p)]['sha256']) for p in pages],
    ]:
        if sha256(asset(path)) != sha:
            raise ValueError('Decision viewer asset changed: ' + path)
    card = dict(
        id=record,
        record_key=record,
        municipality_id=CITY,
        source_id=doc['id'],
        date=stage['date'],
        date_role=stage.get('record_date_role', 'meeting_date'),
        action=stage['action'],
        topic_ids=stage['topics'],
        title_he=stage['title'],
        summary_he=stage['body'],
        source_text_he=stage['excerpt'],
        pages=pages,
        review_status='independently_reviewed_codex',
        review_ref=str(REVIEW / review_file) + '#' + stage['review_id'],
        evidence_id='citizen-source:' + doc['id'] + ':' + record,
    )
    db.execute('INSERT INTO records VALUES(?,?,?,?,?,?)', (record, issue, sid, 1, 1, stage.get('role', 'החלטת ועדת המכרזים')))
    db.execute(
        'INSERT INTO published_preview_decisions VALUES(?,?,?,?)',
        (record, CITY, stage['review_id'], encode(card)),
    )
    db.execute(
        'INSERT INTO protocol_decision_types VALUES(?,?,?,?,?)',
        (record, stage['action'], source['sha'], encode(pages), 'vote'),
    )


def install_maps(db, edition, sources):
    pack = json.loads(db.execute('SELECT pack FROM resident_geography WHERE city=?', (CITY,)).fetchone()[0])
    for key, item in edition['geo'].items():
        x, y = item['coords']
        geometry = dict(crs=2039, type='point', wkts=[f'POINT ({x} {y})'], bounds=[x, y, x, y])
        pack['features'][key] = dict(
            id=key, name_he=item['name'], kind='poi', source=key, geometry=geometry
        )
        node(db, item['provider_id'], 'place', item['name'])
    for row in edition['maps']:
        for key in row['sources']:
            src = sources[key]
            pack['sources'][key] = dict(
                title=src['title'],
                url=src['url'],
                origin=src['publisher'],
                copy='http://127.0.0.1:8794/source?id=' + src['sha'],
            )
        pack['questions'].append(dict(row, layers=[], label_each_feature=True))
    db.execute('UPDATE resident_geography SET pack=? WHERE city=?', (encode(pack), CITY))
    for record, keys in edition['record_places'].items():
        rid, issue = db.execute('SELECT milestone,issue FROM records WHERE id=?', (record,)).fetchone()
        places = []
        for key in keys:
            place = edition['geo'][key]
            reason = next(m['limit'] for m in edition['maps'] if m['id'] == edition['record_maps'][record])
            src = sources[key]
            places.append(
                dict(
                    pack['features'][key],
                    id=place['provider_id'],
                    provider='GovMap',
                    kind='poi',
                    limit_he=reason,
                    source_sha=src['sha'],
                    viewer_url=src['url'],
                    map_url=src['url'],
                )
            )
            edge(db, issue, rid, place['provider_id'], 'נקודת ייחוס במפה', reason)
            edge(db, issue, place['provider_id'], 'doc:' + src['sha'], 'מקור למיקום', place['name'])
        db.execute('INSERT INTO published_preview_locations VALUES(?,?)', (record, encode(places)))


def publish_question(db, q, sources, map_questions, geography):
    parts, records = [], q['records']
    anchor = None
    for record in records:
        row = db.execute(
            """SELECT r.milestone,m.observed FROM records r JOIN milestones m ON m.id=r.milestone
                          WHERE r.id=? AND r.issue=? AND r.is_decision=1 AND r.original_live=1""",
            (record, q['issue']),
        ).fetchone()
        if not row:
            raise ValueError('Question destination is missing: ' + record)
        if not anchor or row[1] > anchor[1]:
            anchor = row
    for bit in q['parts']:
        part = dict(
            basis=bit['basis'], text=bit['text'], refs=bit['refs'], kind='source_update', sources=[]
        )
        for key, pages in bit['cites'].items():
            source = sources[key]
            if not set(pages).issubset(source['reviewed_pages']):
                raise ValueError('Unreviewed citation: ' + key)
            part['sources'].append(
                {k: v for k, v in source.items() if k != 'reviewed_pages'} | {'pages': pages}
            )
        if 'action' in bit:
            key, label = bit['action']
            if key not in bit['cites']:
                raise ValueError('An action needs a cited publisher')
            part['service_link'] = dict(label=label, url=sources[key]['url'])
        if 'map' in bit:
            mapped = map_questions[bit['map']]
            part['map_question'] = dict(id=mapped['id'], title=mapped['title'])
        parts.append(part)
    new_parts = list(parts)
    retained = q.get('retain_parts_sha256')
    if retained:
        # A dated update can supplement a previously sourced answer and keep
        # its verified map action, original citations and graph relationships.
        old = db.execute('SELECT parts,records FROM questions WHERE id=? AND issue=? AND city=?',
                         (q['id'], q['issue'], CITY)).fetchone()
        if (not q['revise'] or not old or json.loads(old[1]) != records or
                hashlib.sha256(old[0].encode()).hexdigest() != retained):
            raise ValueError('Earlier answer or its destinations have changed: ' + q['id'])
        parts.extend(json.loads(old[0]))
    refs = list(dict.fromkeys(ref for part in parts for ref in part['refs']))
    milestones = {r[0] for r in db.execute('SELECT id FROM milestones WHERE issue=?', (q['issue'],))}
    if not set(refs) <= milestones:
        raise ValueError('Question evidence crosses an unreviewed issue: ' + q['id'])
    record_json = encode(records)
    if q['graph_entity'] != 'q:' + q['id']:
        raise ValueError('Question graph destination differs: ' + q['id'])
    graph_detail = encode({'graph_entity': q['graph_entity']})
    fields = (
        CITY,
        q['issue'],
        'guidance' if q['audience'] == 'decision' else 'resident',
        q['title'],
        '\n\n'.join(p['text'] for p in parts),
        encode(parts),
        record_json,
        encode(refs),
    )
    if q['revise']:
        if (
            db.execute(
                'UPDATE questions SET city=?,issue=?,category=?,title=?,answer=?,parts=?,records=?,citations=? WHERE id=?',
                (*fields, q['id']),
            ).rowcount
            != 1
        ):
            raise ValueError('Missing existing question: ' + q['id'])
        db.execute(
            'UPDATE menu_questions SET title=?,rank=?,terms=?,records=?,detail=json_patch(detail,?) WHERE city=? AND kind=? AND id=?',
            (q['title'], q['rank'], q['terms'], record_json, graph_detail, CITY, 'question', q['id']),
        )
        # Only replace this question's own evidence assertions. Other graph evidence survives.
        if not retained:
            db.execute('DELETE FROM edges WHERE a=?', ('q:' + q['id'],))
        db.execute('UPDATE nodes SET label=? WHERE id=?', (q['title'], 'q:' + q['id']))
    else:
        db.execute('INSERT INTO questions VALUES(?,?,?,?,?,?,?,?,?)', (q['id'], *fields))
        db.execute(
            'INSERT INTO menu_questions VALUES(?,?,?,?,?,?,?,?,?)',
            (
                CITY,
                'question',
                q['id'],
                q['title'],
                q['audience'],
                q['rank'],
                q['terms'],
                record_json,
                graph_detail,
            ),
        )
    if q['audience'] == 'decision':
        record = db.execute('SELECT record FROM milestones WHERE id=?', (anchor[0],)).fetchone()[0]
        year = int(anchor[1][:4])
        basis = dict(
            year=year, date=anchor[1], kind='decision', id=record, role='מועד ההחלטה האחרונה בשאלה'
        )
        db.execute(
            'INSERT OR REPLACE INTO menu_question_years VALUES(?,?,?,?,?)',
            (CITY, 'question', q['id'], year, encode(basis)),
        )
    qnode = 'q:' + q['id']
    node(db, qnode, 'question', q['title'])
    for rid in records:
        sid = db.execute('SELECT milestone FROM records WHERE id=?', (rid,)).fetchone()[0]
        if sid not in refs:
            raise ValueError('Answer must cite each linked decision: ' + rid)
        edge(db, q['issue'], qnode, sid, 'החלטה שנוגעת לשאלה', q['title'])
    for part in new_parts:
        for src in part['sources']:
            edge(db, q['issue'], qnode, 'doc:' + src['sha'], part['basis'], part['text'])
        if 'map_question' in part:
            for key in map_questions[part['map_question']['id']]['features']:
                place = geography[key]
                edge(db, q['issue'], qnode, place['provider_id'], 'מיקום ביחס לשאלה', place['limit'])
                edge(
                    db,
                    q['issue'],
                    place['provider_id'],
                    'doc:' + sources[key]['sha'],
                    'מקור למיקום',
                    place['name'],
                )


def apply(db):
    edition = load(HERE / 'edition.json')
    validation = load(REVIEW / 'services-validation.json')
    files = {
        'edition.json': HERE / 'edition.json',
        'source-registry.json': HERE / 'source-registry.json',
        'validation.json': REVIEW / 'services-validation.json',
        **{name: REVIEW / name for name in validation['reviews']},
    }
    for name, digest in validation['reviews'].items():
        if sha256(files[name]) != digest:
            raise ValueError('Review bytes changed: ' + name)
    previous = db.execute(
        'SELECT sha256 FROM research_results WHERE name=?', (RECEIPT + 'edition.json',)
    ).fetchone()
    if previous:
        if any(
            db.execute('SELECT sha256 FROM research_results WHERE name=?', (RECEIPT + key,)).fetchone()[0]
            != sha256(p)
            for key, p in files.items()
        ):
            raise ValueError('Rebuild to install a different services edition')
        return
    sources = catalog(db, edition, validation['items'])
    reg = HERE / 'source-registry.json'
    prior = asset(
        db.execute('SELECT registry_path FROM published_preview_cities WHERE city=?', (CITY,)).fetchone()[0]
    )
    old = load(prior)['sources']
    docs = load(reg)['sources']
    if docs[: len(old)] != old or len(docs) != len(old) + sum(
        s['record'] is not None for s in edition['stages']
    ):
        raise ValueError('New registry must extend the existing registered documents')
    for i in edition['issues']:
        db.execute(
            'INSERT INTO issues VALUES(?,?,?,?,?,?,?,?,?,?)',
            (
                i['id'],
                CITY,
                *[i[k] for k in ('title', 'seed', 'latest', 'status', 'place', 'affected', 'gap', 'why')],
            ),
        )
        node(db, 'issue:' + i['id'], 'issue', i['title'])
    split_history(db, edition['history_split'])
    for stage in edition['stages']:
        publish_stage(db, stage, sources, {s['sha256']: s for s in docs}, validation['items'])
    db.execute('UPDATE published_preview_cities SET registry_path=? WHERE city=?', (str(reg), CITY))
    for issue, stages in edition['decision_histories'].items():
        db.execute('INSERT INTO published_preview_histories VALUES(?,?)', (issue, encode(stages)))
    for a, b, why in edition['decision_pairs']:
        for src, dst in ((a, b), (b, a)):
            sid, issue = db.execute('SELECT milestone,issue FROM records WHERE id=?', (src,)).fetchone()
            target, title = db.execute(
                'SELECT r.milestone,i.title FROM records r JOIN issues i ON i.id=r.issue WHERE r.id=? AND r.issue=?',
                (dst, issue),
            ).fetchone()
            gap = db.execute('SELECT gap FROM issues WHERE id=?', (issue,)).fetchone()[0]
            db.execute('INSERT INTO links VALUES(?,?,?,?,?,?)', (issue, sid, target, 1, 'history', why))
            db.execute(
                'INSERT INTO preview_pairs VALUES(?,?,?,?,?,?,?)',
                (src, dst, 1, why, gap, title, RECEIPT + 'validation.json'),
            )
            edge(db, issue, sid, target, 'שלב באותו מכרז', why)
    for record, ids in edition['contexts'].items():
        last = db.execute(
            'SELECT coalesce(max(rank),0) FROM preview_context_documents WHERE record_id=?', (record,)
        ).fetchone()[0]
        for rank, sid in enumerate(ids, last + 1):
            row = db.execute(
                'SELECT m.body,i.gap FROM milestones m JOIN issues i ON i.id=m.issue WHERE m.id=?', (sid,)
            ).fetchone()
            db.execute('INSERT INTO preview_context_documents VALUES(?,?,?,?,?)', (record, sid, rank, *row))
    install_maps(db, edition, sources)
    for q in edition['questions']:
        publish_question(db, q, sources, {m['id']: m for m in edition['maps']}, edition['geo'])
    for rev in edition['answer_edits']:
        revise_answer(db, rev)
    for key, p in files.items():
        db.execute('INSERT INTO research_results VALUES(?,?,?)', (RECEIPT + key, sha256(p), p.read_text()))


def revise_answer(db, rev):
    # These are editorial cuts of unchanged, previously reviewed answers. Keep provenance
    # attached to the corresponding original passage and guard its identity before editing.
    current = db.execute('SELECT parts FROM questions WHERE id=? AND city=?', (rev['id'], CITY)).fetchone()[
        0
    ]
    if hashlib.sha256(current.encode()).hexdigest() != rev['prior_sha']:
        raise ValueError('Original answer changed: ' + rev['id'])
    old = json.loads(current)
    parts = []
    for edit in rev['parts']:
        part = dict(old[edit['source_part']], text=edit['text'], basis=edit['basis'])
        if 'sources' in edit:
            part['sources'] = [part['sources'][i] for i in edit['sources']]
        if 'refs' in edit:
            part['refs'] = [part['refs'][i] for i in edit['refs']]
        parts.append(part)
    refs = list(dict.fromkeys(ref for part in parts for ref in part['refs']))
    db.execute(
        'UPDATE questions SET parts=?,answer=?,citations=? WHERE id=?',
        (encode(parts), '\n\n'.join(p['text'] for p in parts), encode(refs), rev['id']),
    )
