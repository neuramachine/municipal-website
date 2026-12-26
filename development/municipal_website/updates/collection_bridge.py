"""Recheck Collection originals for a single requested, private Katzrin study."""
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import inputs
from inputs import WORK, check, digest, read, ro, sha
import story_approval
import story_inbox
from municipal_research import evidence, permit, qualification
from municipal_research.stories import sources


def can_refresh(change,before,after,grant):
    """A new review of the same bytes cannot lift a restriction or a file change."""
    if not after.get('reader'):
        return False
    if not grant:
        return change=='first_seen' and before is None
    return bool(change=='reclassified' and before and after['classification'] and
                before.get('reader') and grant.get('city')==4100 and not grant.get('withdrawn')
                and not grant.get('pages') and grant.get('uses',{}).get('publication') is False
                and all(grant['uses'].get(u) is True for u in evidence.PROCESS)
                and grant.get('file')==before.get('file')==after['file'])


def receipts(parent,scan,now,keys):
    """No new approval from a document title, a catalogue-only admission or an old search hit."""
    if not keys:
        return {}
    stamp,site,manifest=story_inbox.baseline(parent)
    check(now['parent']==stamp,'Collection scan and Reader differ')
    eligible=set(story_inbox.preview.eligible_originals(site,manifest))
    verified=story_inbox.classifications(WORK/'updates.sqlite3',scan,stamp)
    with ro(WORK/'updates.sqlite3') as db:
        completed,=db.execute("select json_extract(result,'$.checked') from scans where id=? and status='complete'",
                              (scan,)).fetchone()
    observed=datetime.fromisoformat(completed).date().isoformat()
    live=sources.available()
    rows=inputs.observe(parent/'site/resident',hashes=set(keys))[0]
    result={}
    for h in keys:
        doc='doc-'+h[:20]
        current=now['rows'].get(h,{})
        entry=rows.get(doc,{})
        record=live.get(h)
        proof=entry.get('proof',{})
        approval=proof.get('admission') or {}
        prior=verified.get(h)
        if (not record or h not in eligible or not current.get('reader') or
                digest(record)!=current.get('owner') or entry.get('sha')!=h or entry.get('actual')!=h or
                entry.get('error') or entry.get('restricted',True) or entry.get('retrieval')!='native_text_indexed'
                or proof.get('format')!='.pdf' or proof.get('relationship')!='municipal'
                or approval.get('use')!='clear' or approval.get('validation')!='independently_reviewed'
                or not proof.get('receipt') or not approval.get('pages') or
                current.get('classification',{})!=(prior['after'] if prior else {}) or
                (prior and any(prior[k]!=proof.get(k) for k in ('item','run','receipt')))):
            continue
        pages=sorted(set(approval['pages']))
        if not all(type(n) is int and 1<=n<=record['pages'] for n in pages):
            continue
        result[h]=dict(item=proof['item'],run=proof['run'],receipt=proof['receipt'],
          approval=digest(approval),review=approval['review'],pages=pages,observed=observed,
          source=record['publisher'],count=record['pages'],title=approval['meta']['catalog_title'])
    return result


def check_current(setup,report,old,now,selected):
    chosen={r['sha']:r['collection'] for r in report.get('items',[]) if r['sha'] in selected and r.get('collection')}
    if not chosen:
        return {}
    check(not setup['simulation'] and setup['mode']=='live' and story_approval.policy(setup['registration']),
          'Current private Collection research approval required')
    bank=permit.private(Path(setup['bank']))
    grants=read(permit.private(bank/'permissions.json'))
    original=read(permit.private(bank/'snapshot.json'))['objects']
    delta=story_inbox.changes(old,now)
    for h in chosen:
        grant=grants.get(h)
        check((not grant and h not in original or grant and digest(grant)==original[h]['grant']) and
              can_refresh(delta[h]['kind'],old['rows'].get(h),now['rows'][h],grant),
              'Different or restricted original')
    check(receipts(Path(report['parent']),report['scan'],now,chosen)==chosen,
          'Collection changed before preparation')
    return chosen


@contextmanager
def study_sources(home,setup,report,old,now,selection,references):
    """A disposable subset for new approvals. Preserve both the archive and the original bank."""
    chosen=check_current(setup,report,old,now,selection)
    bank=permit.private(Path(setup['bank']))
    if not chosen:
        yield bank,{}
        return
    with TemporaryDirectory(dir=home) as tmp:
        dst=Path(tmp)/'bank'
        records={h:dict(sha=h,hold=False,city=4100,original=True,family=h,paid=False,
                   publisher=r['source'],pages=r['count'],publisher_date=None,observed_on=r['observed'])
                 for h,r in chosen.items()}
        owner=digest([setup['registration'],report['scan'],now['version'],chosen,selection])
        fresh=sources.prepare(dst,records,{},max(r['observed'] for r in chosen.values()),owner)
        additions=qualification.load_catalogue(dst,fresh)
        check(all(any(t.strip() for t in doc['words'].values()) for doc in additions.values()),
              'Scanned original requires separate review')
        snap=read(permit.private(bank/'snapshot.json'))
        grants=read(permit.private(bank/'permissions.json'))
        existing=qualification.load_catalogue(bank,snap)
        keys=(set(selection)|set(references))-set(chosen)
        if keys:
            sources.check(snap,bank,keys)
            rights=read(permit.private(dst/'permissions.json'))
            for h in sorted(keys):
                path=dst/(h+'.pdf')
                shutil.copyfile(permit.private(bank/path.name),path)
                path.chmod(0o600)
                check(sha(path)==h,'Original changed during enrollment')
                rights[h]=grants[h]
                fresh['objects'][h]=snap['objects'][h]
                additions[h]=existing[h]
            horizon=max(fresh['horizon'],snap['horizon'])
            latest=qualification.save_catalogue(dst,dict(fresh,horizon=horizon),additions)
            for name,value in [('permissions',rights),('snapshot',latest)]:
                sources.save(dst/(name+'.pending'),value)
                (dst/(name+'.pending')).replace(dst/(name+'.json'))
            sources.check(latest,dst,keys|set(chosen))
        yield dst,chosen
