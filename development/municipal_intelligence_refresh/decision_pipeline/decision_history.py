"""Read-only Website Updates receipt. Keep history policy outside the processing contract."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re

import decision_transfer as transfer
import desk_scope as scope
import pipeline
from store import STAGES, digest, dump, require, sha


def rejected_attempt(db, work, doc):
    """Prove the last assignment failed before admission, including the zero-outcome seal."""
    key = doc['key']
    require(not scope.busy(db) and doc['kind'] == 'original'
            and doc['meeting'] is None and doc['summary'] is None
            and not db.execute("select 1 from meta where name='register_seal'").fetchone()
            and not db.execute("select 1 from records").fetchone()
            and not db.execute("select 1 from verdicts where phase not in ('source','page')").fetchone()
            and not db.execute("select 1 from events where event=?", (STAGES['done'],)).fetchone()
            and not (work/'exports').exists(), 'Prior admission or unresolved work')
    require(db.execute("select 1 from issues where key=? and blocking=1 and closed is null", (key,)).fetchone(),
            'Missing unresolved failure record')
    jobs = list(db.execute("select * from jobs order by rowid"))
    attempts = list(db.execute("select * from attempts order by seq"))
    require(jobs and len(attempts) == len(jobs) and jobs[-1]['stage'] == doc['stage']
            and doc['stage'] in ('extract', 'check_extract', 'resolve_extract')
            and jobs[-1]['state'] == 'released' and jobs[-1]['response'] is None and attempts[-1]['error'],
            'No complete rejected submission')
    pages = pipeline.manifest(doc, work, True)['pages']
    english = pipeline.english(db, doc)
    require(len(pages) == doc['physical'] and db.execute(
        "select count(*) from verdicts where phase='page' and final is not null").fetchone()[0] == len(pages)
        and db.execute("select final from verdicts where phase='source'").fetchone()[0] == dump('original'),
        'Incomplete prior source review')
    steps = list(db.execute("select * from batch_steps order by id"))
    if steps or db.execute("select 1 from batch_runs").fetchone():
        require([r['state'] for r in db.execute('select state from batch_runs')] == ['failed']
                and [(r['key'], r['state'], r['stage'], r['outcomes']) for r in db.execute('select * from batch_files')]
                == [(key, 'failed', doc['stage'], 0)]
                and [(r['token'], r['state']) for r in steps if r['token']] ==
                [(j['token'], 'failed' if j == jobs[-1] else 'done') for j in jobs]
                and all(r['ended'] and r['state'] in ('done','failed') for r in steps),
                'Ambiguous prior batch')
    for job, attempt in zip(jobs, attempts):
        token = job['token']
        require(re.fullmatch('[a-f0-9]{32}', token) and job['key'] == key and attempt['token'] == token
                and json.loads(attempt['raw'])['token'] == token, 'Unbound assignment')
        folder = work/'packets'/token
        packet = json.loads(job['packet'])
        require(json.loads((folder/'request.json').read_bytes()) == packet and packet['task'] == job['stage']
                and packet['token'] == token and packet['contract'] == doc['rules'], 'Damaged assignment')
        if job != jobs[-1]:
            require(job['state'] == 'accepted' and attempt['error'] is None
                    and job['response'] == attempt['raw'], 'Incomplete prior review')
        if job['stage'].endswith('extract'):
            require(all((folder/f'{n}.txt').read_text() == v for n, v in english.items()), 'Missing evidence')
        if steps:
            require((folder/'reply.json').read_text() == attempt['raw']
                    and (folder/'provider.txt').stat().st_size, 'Missing batch response')
    return attempts[-1]['error']


def recovery(work, current, entries):
    """Only a direct, automatically retired selection of the same source can qualify."""
    link = current['previous']
    require(len(entries) == 2 and link == dict(binding=entries[0][1], processing_revision=None),
            'Earlier admission or complex selection history')
    prior = Path(entries[0][0])
    require(prior.is_absolute() and prior.resolve(strict=True) == prior and prior != work,
            'Invalid predecessor workspace')
    path = prior/'desk.sqlite3'
    marker = prior/'.single-source'
    require(not path.is_symlink() and not marker.is_symlink() and marker.read_text() == link['binding'],
            'Invalid predecessor marker')
    stamp = scope.stamp(path)
    with closing(scope.readonly(path)) as db:
        require(db.execute('pragma quick_check').fetchone()[0] == 'ok'
                and not db.execute('pragma foreign_key_check').fetchone(), 'Damaged predecessor')
        old, doc = scope.selected(db)
        before, after = old['selected'], current['selected']
        reason = scope.changes(before, after)
        source = before['source']
        require(not doc['active'] and old['binding'] == link['binding'] and old['key'] == current['key']
                and old['paths'] == current['paths'] and old['synthetic'] is current['synthetic']
                and old['previous'] is None and old['links'] == []
                and old['grant']['binding'] == old['binding'] and old['grant']['approval'].strip()
                and old['grant']['scope'] == current['grant']['scope']
                and old['invalid'] == reason and reason in ('rules_changed','evidence_changed')
                and source['contract']['rules'] == doc['rules']
                and dict(source, contract=after['source']['contract'], evidence=after['source']['evidence'])
                == after['source'], 'Different original, retirement or processing lineage')
        error = rejected_attempt(db, prior, doc)
        events = list(db.execute('select event,detail from events order by seq'))
        log = [(r['event'], r['detail']) for r in events]
        require(log[:2] == [('Isolated source selected', old['binding']),
                            ('Owner authorization recorded', dump(old['grant']))]
                and log[-1] == ('Isolated processing invalidated', dump(reason))
                and [v for k,v in log if k == 'Submission rejected'] == [error[:240]]
                and [k for k,v in log if k in ('Submission rejected','Released','Isolated processing invalidated')]
                == ['Submission rejected','Released','Isolated processing invalidated']
                and [x['change'] for r in db.execute('select summary from syncs')
                     if (x := json.loads(r[0])).get('retired')] == [reason], 'Missing retirement or rejection trail')
        proof = scope.fingerprint([entries, digest(path)])
        require(scope.stamp(path) == stamp and marker.read_text() == old['binding'], 'Prior evidence changed')
    return dict(workspace=str(prior), binding=old['binding'], proof=proof, retirement=reason)


def validate(work, file):
    receipt = transfer.validate(work, file)
    raw = file.read_bytes()
    require(sha(raw) == receipt['sha256'], 'Changed transfer')
    data = json.loads(raw)
    with transfer.workspace(work) as db:
        record, doc = scope.selected(db)
        index = scope.selection_log(record['paths'], record['key'])
        require(not index.is_symlink(), 'Unexpected selection log')
        original = index.read_bytes()
        entries = [json.loads(line) for line in original.splitlines()]
        require(entries[-1] == [str(work), record['binding']] and record['previous'] == data['prior_processing']
                and record['binding'] == data['source']['input_binding'] and record['synthetic'] is data['synthetic']
                and doc['active'] and not record['invalid'] and not scope.busy(db), 'Invalid current selection')
        if record['previous'] is None:
            require(len(entries) == 1, 'Incomplete processing history')
        else:
            # A current verified transfer can still need historical reconciliation.
            try:
                receipt['recovery'] = recovery(work, record, entries)
            except transfer.ERRORS:
                receipt['recovery'] = None
            require(transfer.canonical(db, work) == raw, 'Current selection changed')
        require(index.read_bytes() == original and file.read_bytes() == raw, 'Selection changed')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--file', type=Path, required=True)
    args = parser.parse_args()
    print(dump(validate(args.work, args.file)))
