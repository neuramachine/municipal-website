"""Private, on-demand source evidence for an existing selection or research case.

Read-only. Never open a detached response, create a grant, run a model or publish.
Use the whole-document workflows for completeness, absence and admission.
"""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import json
from pathlib import Path
import sys

import pymupdf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'decision_pipeline'))
try:
    import agent_desk as desk
    import direct_reading
    import efficient_review
    import native_actions
    from batch_candidate import review_evidence,archive_locations
    import passage_request
    from store import digest, dump, require, sha
finally:
    sys.path.pop(0)


def collection(work):
    """Private navigation only. No review notes are sent to either blind reader."""
    require(work.resolve(strict=True) == work, 'Use the canonical workspace')
    with desk.transfer.workspace(work) as db:
        version = db.execute('pragma data_version').fetchone()[0]
        record, doc = desk.scope.selected(db)
        source = record['selected']['source']
        require(record['paths'].get('research') and not record['previous'], 'Expected a research selection')
        desk.pipeline.current(db, doc)
        raw = Path(doc['path']).read_bytes()
        require(sha(raw) == source['sha256'], 'Changed original')
        with pymupdf.open(stream=raw, filetype='pdf') as pdf:
            require(len(pdf) == source['pages'], 'Changed physical pages')
            document = desk.evidence.investigation.Document.from_pdf(doc['sha'], pdf, pages=range(1, len(pdf)+1))
        with desk.scope.snapshot(record['paths']) as (_, _, col, _):
            receipt=source['review']
            view=archive_locations.project(review_evidence.approved(col,receipt,document),document)
            view['approval']={k:receipt[k] for k in ('item','run','signature','review_sha256','merged_at')}
        desk.pipeline.current(db, doc)
        require(digest(doc['path']) == doc['sha'], 'Changed original')
        db.rollback()
        require(db.execute('pragma data_version').fetchone()[0] == version, 'Changed selection')
        return dict(view, selection=record['binding'], synthetic=record['synthetic'])


@contextmanager
def reading(work):
    path=work/'research/checked.seal.json'
    if desk.read(path).get('format')!=direct_reading.FORMAT:
        with desk.replay_reading(work) as (reader,book):
            yield reader,book,set(book['limited'])
        return
    reader,book=efficient_review.checked_source(work)
    seal=direct_reading.seal(reader,book)
    desk.freeze(path,seal,True)
    require(seal['eligible'],'Source unavailable for reuse')
    held={pid for p in book['pages'] for g in p['regions'] for pid in g.get('passages',[])
          if direct_reading.disposition(book['evidence'][pid],g) not in ('confirmed','corrected')}
    yield reader,book,held
    reader.guard()
    desk.freeze(path,seal,True)


def native_selection(book,actions,*,requested_pages=(),passages=()):
    """Return complete source groups only. Overlapping groups may share a heading."""
    pages={key:v['page']for key,v in book['passages'].items()}
    chosen,targets=set(requested_pages),set(passages)
    require(bool(chosen)!=bool(targets) and all(type(n)is int and n>0 for n in chosen)
            and chosen<=set(pages.values()) and targets<=pages.keys(),'Specify existing pages or passage IDs')
    selected=set()
    requests=[]
    groups=[]
    # A comparison can relate several clauses from one account to one joint
    # action in the other. Keep the adjudicator's grouping and all dependencies.
    linked=defaultdict(list)
    for key,a in actions.items():
        linked[desk.fingerprint(a.get('adjudication',key))].append(a)
    for group in linked.values():
        ids={k for a in group for k in a['evidence_ids']}
        required={pages[k]for k in ids}
        if not (chosen&required or targets&ids):
            continue
        require(not any(book['evidence'][k]['observation_only']for k in ids),'Unverified source')
        if chosen and required-chosen:
            gap=dict(action='request_checked_pages',pages=sorted(required-chosen))
            if gap not in requests:
                requests.append(gap)
            continue
        selected.update(ids)
        groups.append(dict(passages=[k for k in pages if k in ids],
                           limits=list(dict.fromkeys(x for a in group for x in a['limits']))))
    if targets-selected or chosen-{pages[k]for k in selected}:
        missing=chosen-{pages[k]for k in selected}
        if not requests or targets-selected:
            requests.append(dict(action='independent_source_review',pages=sorted(missing),
                                 regions=sorted(targets-selected)))
    return [k for k in pages if k in selected],groups,requests


def native_decision(work,*,requested_pages=(),passages=()):
    reader,book,findings=native_actions.verified(work)
    require(not book['discrepancy'] and book['kind']=='original','Unresolved collection discrepancy')
    ids,groups,requests=native_selection(book,findings['private'],requested_pages=requested_pages,
                                         passages=passages)
    seal=work/'research/checked.seal.json'
    lines=[]
    handles=[]
    order={k:n for n,k in enumerate(book['order'],1)}
    for key in ids:
        p=book['passages'][key]
        lines.append(dict(passage=key,at=order[key],page=p['page'],text=p['quote'],line=p['line']))
        handles.append(dict(passage=key,page=p['page'],render=reader.info['pages'][p['page']-1]['image_sha'],
                            start=p['start'],end=p['end']))
    reader.guard()
    require(desk.fingerprint(desk.read(seal))==findings['reference'],'Changed evidence seal')
    return dict(original=reader.doc['sha'],binding=digest(seal),scope='same_private_selection',
                synthetic=reader.grant['synthetic'],publication=False,whole_document=False,language='he',
                text_origin='native line locators, physical image governs',checked_hebrew=lines,
                contexts=groups,handles=handles,requests=requests)


def decision(work, *, requested_pages=(), passages=()):
    """Reconstruct the sealed review with current permissions before disclosing evidence."""
    file=work/'research/checked.seal.json'
    if file.is_file() and desk.read(file).get('format')==native_actions.FORMAT:
        return native_decision(work,requested_pages=requested_pages,passages=passages)
    with reading(work) as (reader,book,held):
        require(not book['discrepancy'], 'Unresolved collection discrepancy')
        pages = {k:p['page'] for k,p in book['passages'].items()}
        requires = {}
        gaps = defaultdict(list)
        for key, risk in book['risks'].items():
            require(risk['kind'] in ('material', 'date_only', 'detached'), 'Unknown scope of uncertainty')
            gaps[int(key.partition('.')[0])].append(key)
            held.update(risk['affected'])
        for key, p in book['passages'].items():
            u = book['evidence'][key]
            if u.get('observation_only'):
                held.add(key)
            requires[key] = set(u.get('requires', []))
            requires[key].update(x for x in (p.get('header'), u.get('annotation_of')) if x and x != key)
        selected, requests = passage_request.select(pages, requires, held, gaps,
                                                   requested_pages=requested_pages, passages=passages)
        lines = dict(zip(pages, desk.review.neutral(book)['passages'], strict=True))
        handles = [dict(at=lines[k]['at'], passage=k, render=reader.info['pages'][pages[k]-1]['image_sha'],
                        requires=sorted(requires[k])) for k in selected]
        for h in handles:
            roles = book['evidence'][h['passage']].get('collection_date_roles')
            if roles:
                h['collection_date_roles'] = roles
        return dict(original=reader.doc['sha'], binding=digest(work/'research/checked.seal.json'),
                    synthetic=reader.grant['synthetic'], scope='same_private_selection', publication=False,
                    whole_document=False, handles=handles, checked_english=[lines[k] for k in selected],
                    requests=requests)


def research(root, revision, original, *, requested_pages=(), passages=()):
    """Reopen only reviewed units within their own current private research case."""
    from municipal_research import contracts as c, evidence, ledger, permit
    permit.private(root)
    dbfile = root/'research.sqlite3'
    require(dbfile.resolve(strict=True) == dbfile and not (root/'permissions.json').is_symlink(),
            'Unexpected private case')
    with ledger.db(root) as db:
        version = db.execute('pragma data_version').fetchone()[0]
        layer = ledger.validate_revision(db, revision, c.CONTRACT)
        state, raw = db.execute('select state,scope from jobs where id=?', (layer['job'],)).fetchone()
        scope = json.loads(raw)
        snap = ledger.current(db)
        require(state == 'proposed' and scope['mode'] == 'target' and not scope.get('catalogue')
                and c.digest(snap) == layer['snapshot'] and not snap.get('catalogue')
                and db.execute("select 1 from history where job=? and stage='proposed' and detail=?",
                               (layer['job'], c.encode(revision))).fetchone(), 'Inactive private case')
        item = ledger.source_slice(snap)[original]
        require(any(snap['objects'][k].get('sha') == original and snap['objects'][k]['kind'] == 'source'
                    for k in scope['targets']), 'Unselected original')
        units = {k:u for k,u in layer['units'].items() if u['sha'] == original}
        pages = {k:u['physical'] for k,u in units.items()}
        needs = {k:layer['requires'][k] for k in units}
        gaps = {}
        blocked = set()
        extra = []
        for n, detail in layer['coverage'][original]['passages'].items():
            n = int(n)
            if not detail['complete']:
                if detail.get('required_pages') and n in requested_pages:
                    extra.append(dict(page=n, action='request_checked_pages', pages=detail['required_pages']))
                gaps[n] = detail.get('review_regions', []) if detail.get('shared') else (
                    detail['held'] + detail['withheld'] or ['incomplete'])
            # This view has no claim-specific qualification step. Withhold any
            # unit which needs one, including its dependent rows.
            for warning in detail.get('limitations', []):
                blocked.update(k for k,page in pages.items() if warning['scope']=='document' or page==n)
        selected, requests = passage_request.select(pages, needs, blocked, gaps,
                                                   requested_pages=requested_pages, passages=passages)
        # A page request cannot reveal even the existence of denied source regions.
        allowed = set(requested_pages) | {pages[k] for k in selected} | {pages[k] for k in passages}
        raw = evidence.original(root, item, *evidence.PROCESS, pages=allowed)
        images = {n:sha(evidence.page(raw,n)[1]) for n in {pages[k] for k in selected}}
        for key in selected:
            u = units[key]
            require(u['grant'] == item['grant'] and u['renderer'] == evidence.RENDER
                    and u['image'] == images[pages[key]], 'Stale reading grant or render')
        db.rollback()
        require(db.execute('pragma data_version').fetchone()[0] == version, 'Changed case')
        return dict(original=original, binding=revision, synthetic=snap['synthetic'], scope='same_private_case',
                    publication=False, whole_document=False, requests=requests+extra,
                    checked_english=[dict(id=k, page=pages[k], text=units[k]['english'], requires=needs[k],
                                          render=units[k]['image'], box=units[k]['box'], cells=units[k]['cells'],
                                          **{field:units[k]['shared'][field] for field in
                                             ('choice','state','date_role','iso','finance','source_dates')
                                             if field in units[k].get('shared',{})}) for k in selected])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_subparsers(dest='mode', required=True)
    for name in ('collection','gaps','decision','research'):
        cmd = mode.add_parser(name)
        cmd.add_argument('workspace', type=Path)
        if name == 'research':
            cmd.add_argument('revision')
            cmd.add_argument('original')
        if name in ('decision','research'):
            target = cmd.add_mutually_exclusive_group(required=True)
            target.add_argument('--page', type=int, action='append', default=[])
            target.add_argument('--passage', action='append', default=[])
    args = parser.parse_args()
    if args.mode == 'collection':
        return collection(args.workspace)
    if args.mode == 'gaps':
        return desk.reading_gaps(args.workspace)
    selection = dict(requested_pages=args.page, passages=args.passage)
    if args.mode == 'research':
        return research(args.workspace, args.revision, args.original, **selection)
    return decision(args.workspace, **selection)


if __name__ == '__main__':
    print(dump(main()))
