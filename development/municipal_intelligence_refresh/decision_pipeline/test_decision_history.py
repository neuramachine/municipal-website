"""Single-source recovery with the existing two-page example. Only scripted replies."""
from copy import deepcopy
import json
from pathlib import Path

import pytest
import decision_history as history
import decision_transfer as tx
import desk_scope as scope
import pipeline
import store
from test_decision_transfer import Example, AGENDA, ITEM, DECISIONS
from test_evidence import continuation, pick


def rejected(f, selected=False):
    _, agenda = continuation()
    # Negative input only. Drop the second page from the independent item's facts
    # so the Desk must resolve the disagreement, then submit an invalid proof index.
    other = deepcopy(agenda)
    other['items'][1]['facts'] = []
    if not selected:
        f.select()
    for stage, response in [(None, f.reading), ('check_read', f.reading), ('extract', agenda), ('check_extract', other)]:
        result = f.send(stage, response)
    assert result == 'resolve_extract'
    malformed = deepcopy(agenda['items'][1])
    malformed['facts'][0]['proof'] = 7
    with pytest.raises(ValueError):
        f.send('resolve_extract', dict(resolutions={'2': pick(malformed)}))
    with store.connect(f.work) as db, db:
        job = db.execute("select token,key from jobs where state='open' and stage='resolve_extract'").fetchone()
        attempt = db.execute("select error from attempts where token=?", (job['token'],)).fetchone()
        assert attempt and attempt[0]
        for page in (1, 2):
            store.issue(db, job['key'], 'Note', f'Synthetic rejected proof, page {page}',
                        origin='manual', page=page, block=True)
        pipeline.release(db, job['token'], 'Preserve rejected synthetic submission for audit')
        assert not scope.busy(db) and not db.execute('select 1 from records').fetchone()
        assert not db.execute("select 1 from meta where name='register_seal'").fetchone()
    with pytest.raises(ValueError):
        tx.export(f.work)
    assert not list((f.work/'exports').glob('*'))


def select_next(f, name):
    prior = f.work
    f.work = prior.parent/name
    # Same immutable PDF, a different archive evidence binding. The real sync
    # invalidates the grant just as it does after a processing contract change.
    f.sql("update pages set raw_text=raw_text||char(10) where page=(select max(page) from pages)")
    binding = f.observe()['binding']
    with store.connect(prior) as db:
        assert store.sync(db)['retired'] == 1
    scope.select(f.work, f.paths, '4100', f.doc, f.sha, binding, synthetic=True, previous=prior)
    assert tx.status(f.work)['action'] == 'await_permission'
    with store.connect(f.work) as db:
        scope.authorize(db, binding, 'Fresh synthetic successor grant')


def successor(f, name='successor'):
    select_next(f, name)
    reading = f.reading
    agenda = continuation()[1] if len(reading['pages']) == 2 else DECISIONS
    for stage, reply in [(None, reading), ('check_read', reading), ('extract', agenda), ('check_extract', agenda)]:
        last = f.send(stage, reply)
    assert last == 'done'
    return Path(tx.export(f.work)['file'])


def recover(root):
    f = Example(root, continuation()[0])
    rejected(f)
    prior = f.work
    result = successor(f)
    receipt = tx.validate(f.work, result)
    assert receipt['synthetic'] is True
    with tx.workspace(prior) as db:
        old, doc = scope.selected(db)
        failure = dict(workspace=str(prior), binding=old['binding'], retired=old['invalid'],
                       stage=doc['stage'], busy=scope.busy(db), active=bool(doc['active']),
                       error=db.execute('select error from attempts where error is not null').fetchone()[0],
                       blockers=db.execute('select count(*) from issues where blocking and closed is null').fetchone()[0],
                       records=db.execute('select count(*) from records').fetchone()[0],
                       exports=len(list((prior/'exports').glob('*'))))
    data = json.loads(result.read_bytes())
    assert data['prior_processing'] == dict(binding=old['binding'], processing_revision=None)
    assert [x['page'] for x in data['decisions'][1]['proof']] == [1,2]
    return dict(previous=failure, successor=receipt, doc=f.doc, sha=f.sha,
                authorization=data['permissions']['authorization_digest'], revision=data['processing_revision'],
                audit=data['verification']['audit'], processor=data['verification']['processor'])


if __name__ == '__main__':
    root = store.ROOT/'runs/decision-5d1-synthetic'
    root.mkdir(mode=0o700)
    print(json.dumps(recover(root), indent=2))


def test_first_transfer(tmp_path):
    f = Example(tmp_path)
    f.finish()
    path = Path(tx.export(f.work)['file'])
    assert history.validate(f.work, path) == tx.validate(f.work, path)


@pytest.mark.parametrize('outcome', ['decision', 'verified_zero', 'failed_after_decision'])
def test_admission_always_requires_reconciliation(tmp_path, outcome):
    if outcome == 'failed_after_decision':
        reading, agenda = continuation()
        f = Example(tmp_path, reading)
        assert f.finish(agenda) == 'done'
        select_next(f, 'intermediate')
        rejected(f, selected=True)
    else:
        f = Example(tmp_path)
        if outcome == 'verified_zero':
            assert f.finish(dict(AGENDA, items=[dict(ITEM, type='context')])) == 'done'
            assert tx.status(f.work)['verified_decisions'] == 0
        else:
            assert f.finish() == 'done'
        assert tx.status(f.work)['register_admitted']
    file = successor(f)
    assert tx.validate(f.work, file)['valid']
    assert history.validate(f.work, file)['recovery'] is None


@pytest.fixture
def recovered(tmp_path):
    f = Example(tmp_path, continuation()[0])
    rejected(f)
    old = f.work
    file = successor(f)
    receipt = history.validate(f.work, file)
    assert receipt['recovery']['workspace'] == str(old)
    return f, old, file


@pytest.mark.parametrize('defect', [
    'missing_workspace', 'missing_marker', 'damaged_packet', 'missing_page', 'unretired', 'forged_link',
    'replaced_original', 'earlier_revision', 'grant', 'no_failure', 'missing_retirement', 'unsettled',
    'accepted_zero_seal', 'withdrawn', 'new_job', 'other_authority', 'missing_blocker', 'foreign_record',
])
def test_prior_evidence_required(recovered, defect):
    f, old, file = recovered
    if defect == 'missing_workspace':
        old.rename(old.parent/'lost')
    elif defect == 'missing_marker':
        (old/'.single-source').unlink()
    elif defect == 'damaged_packet':
        next((old/'packets').glob('*/request.json')).write_text('{}')
    elif defect == 'missing_page':
        (old/'pages'/f.sha/'page-2.png').unlink()
    elif defect == 'forged_link':
        with tx.workspace(f.work) as db:
            current, _ = scope.selected(db)
        index = scope.selection_log(current['paths'], current['key'])
        index.write_text(index.read_text().replace(current['previous']['binding'], '0'*64))
    else:
        with store.connect(old) as db, db:
            prior, d = scope.selected(db)
            if defect in ('earlier_revision','withdrawn','grant'):
                if defect == 'earlier_revision':
                    prior['previous'] = dict(binding='a'*64, processing_revision='b'*64)
                elif defect == 'withdrawn':
                    prior['invalid'] = 'revoked: withdrawn'
                else:
                    prior['grant'] = None
                db.execute("update meta set value=? where name='single_source'", (store.dump(prior),))
            else:
                db.execute({
                    'unretired': "update docs set active=1",
                    'replaced_original': "update docs set sha='different'",
                    'other_authority': "update docs set city='other'",
                    'no_failure': "delete from attempts where error is not null",
                    'missing_retirement': "delete from events where event='Isolated processing invalidated'",
                    'unsettled': "insert into batch_steps(state,charge) values('interrupted',30)",
                    'accepted_zero_seal': "insert into meta values('register_seal','{}')",
                    'new_job': "update jobs set state='open' where state='released'",
                    'missing_blocker': "delete from issues",
                    'foreign_record': "insert into records(id) values('admitted')",
                }[defect])
    assert tx.validate(f.work, file)['valid']
    assert history.validate(f.work, file)['recovery'] is None


@pytest.mark.parametrize('defect', ['revoked','contract','incomplete','competing','changed_pdf','restricted','history'])
def test_current_transfer_must_still_validate(recovered, defect, monkeypatch):
    f, _, file = recovered
    with store.connect(f.work) as db, db:
        if defect == 'revoked':
            scope.revoke(db, 'Retire successor')
        elif defect == 'contract':
            monkeypatch.setattr(store, 'RULES', 'changed')
        elif defect == 'incomplete':
            db.execute("update docs set stage='extract'")
        elif defect == 'competing':
            meta = dict(verified_source_dates=dict(meeting_date='2025-01-01'))
            f.sql("update documents set metadata_json=? where id='old'", store.dump(meta))
        elif defect == 'changed_pdf':
            f.pdf.write_bytes(b'changed')
        elif defect == 'restricted':
            f.sql("insert into context_document_exclusions values(?,?)", f.doc, f.sha)
        else:
            current, _ = scope.selected(db)
            current['previous'] = None
            db.execute("update meta set value=? where name='single_source'", (store.dump(current),))
    with pytest.raises(ValueError):
        history.validate(f.work, file)
