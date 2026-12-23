"""Run each Reader question through both local models, outside the serving process.

Use the managed Mac Reader and its Python environment. Arguments are an input
JSON with a 'cases' list (unique id, query, optional record or context and legacy flag)
and a new output path. Both modes use the same edition, encoder and deadline.
Only the legacy flag adds an unscoped run. No reference answers enter retrieval.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / 'deployment/macos'
sys.path[:0] = [str(ROOT), str(ROOT.parent), str(MAC)]
import local_rag

BASE = 'http://127.0.0.1:31984/api/'


def read(url):
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def installed(api, endpoint):
    return {m['name']: m['digest'] for m in read(api + endpoint)['models']}


def dev():
    state = read('http://127.0.0.1:31982/_dev/reader')
    if state['status'] != 'ready' or state['disk']['source'] != state['loaded']['source']:
        raise RuntimeError('Managed Reader is reloading or stale')
    return state['loaded']


def prepare_model(worker, port, api, name, digest, context):
    for _ in range(80):
        owner = subprocess.run(['/usr/sbin/lsof', '-nP', '-t', f'-iTCP:{port}', '-sTCP:LISTEN'],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        if owner or worker.poll() is not None:
            break
        time.sleep(.15)
    if owner != str(worker.pid) or installed(api, 'tags').get(name) != digest:
        raise RuntimeError('Unexpected worker or missing pinned model')
    if read(api+'version') != read(BASE+'version'):
        raise RuntimeError('Ollama versions differ')
    payload = dict(model=name, messages=[], stream=False, options=dict(num_ctx=context), keep_alive=-1)
    request = Request(api+'chat', data=json.dumps(payload).encode(), headers={'Content-Type':'application/json'})
    with urlopen(request, timeout=150) as response:
        if json.load(response)['model'] != name or installed(api, 'ps').get(name) != digest:
            raise RuntimeError('Unexpected loaded model')


def run_case(case, city, scope, model, api):
    import answer_timing
    import evidence_selection
    import local_answers as answers
    original = answers.chat
    calls, trace = [], {}

    def capture(instruction, content, shape, maximum, keep, **options):
        packet = [instruction, content, shape, maximum, options]
        event = dict(input_sha256=sha256(json.dumps(packet, ensure_ascii=False).encode()).hexdigest(),
                     evidence=content, max_tokens=maximum, **options)
        calls.append(event)
        event['reply'] = original(instruction, content, shape, maximum, keep, **options)
        return event['reply']

    token = evidence_selection.trace.set(trace)
    try:
        with (patch.object(answers, 'MODEL', model), patch.object(answers, 'OLLAMA', api),
              patch.object(answers, 'chat', capture), answer_timing.request(lambda *_: None) as timing):
            start = time.monotonic()
            result = answers.ask(case['query'], city, case.get('record', ''), scope=scope,
                                 selection=case.get('context') if scope == 'context' else None)
            elapsed = round(1000 * (time.monotonic() - start))
    finally:
        evidence_selection.trace.reset(token)
    if result['model'] != model:
        raise RuntimeError('Unexpected answer model')
    return dict(status=result['status'], ms=elapsed, calls=calls, specialist=trace.get('specialist'),
                **{k:result[k] for k in ('reason','observed','observation','reading','map_reading',
                                          'arithmetic','partial','public_only','extracts') if k in result},
                timings=timing['spans'], statements=result['statements'], warnings=result['warnings'],
                results=[{k:h[k] for k in ('ident','unit','pages','page','focus','body','source') if k in h}
                         for h in result['results']])


def differences(pairs):
    """Trace observable differences only. Agreement cannot establish correctness."""
    def sources(result):
        rows = [(r['ident'], r.get('pages'), r.get('body')) for r in result['results']]
        observation = result.get('observation') or {}
        if item := result.get('reading'):
            if 'timeline' in item:
                rows.append(('timeline',item['timeline']))
            else:
                rows.append((item['card'],item['references'],item['indices']))
        if item := result.get('map_reading'):
            rows.append((item['panel'],item['part'],item['record']))
        rows.extend((r['source'],r['index'],r['receipt']) for r in result.get('extracts',()))
        return rows+[(s['source'], s['original_sha'], observation['extract_sha'])
                     for s in observation.get('sources', ())]

    def answer(result):
        return (result['status'], result['statements'], result.get('reason'),
                result.get('observed'), (result.get('observation') or {}).get('text'),
                result.get('reading'), result.get('map_reading'), result.get('arithmetic'),
                result.get('partial'), result.get('public_only'),result.get('extracts'))

    groups = dict(no_chat=[], same_inputs=[], different_inputs=[], different_decisions=[],
                  different_answers=[], different_sources=[], service_errors=[])
    for row in pairs:
        a,b = row['8B'],row['27B']
        key = row['id']
        if not a['calls'] and not b['calls']:
            groups['no_chat'].append(key)
        elif row['matching_inputs']:
            groups['same_inputs'].append(key)
            if [c.get('reply') for c in a['calls']] != [c.get('reply') for c in b['calls']]:
                groups['different_decisions'].append(key)
        else:
            groups['different_inputs'].append(key)
        if answer(a) != answer(b):
            groups['different_answers'].append(key)
        if sources(a) != sources(b):
            groups['different_sources'].append(key)
        if any(r['status'] in ('timed_out','busy','model_unavailable','unavailable') for r in (a,b)):
            groups['service_errors'].append(key)
    times = {}
    for model in ('8B','27B'):
        samples = [p[model]['ms'] for p in pairs if p['matching_inputs'] and p['id'] not in groups['service_errors']]
        times[model] = median(samples) if samples else None
    return dict(**groups, median_request_ms_same_inputs=times)


def compare(cases, output, cache):
    edition, manifest = local_rag.development_data()
    os.environ.update(MUNICIPAL_SEARCH_STATE=cache, MUNICIPAL_RESEARCH_INDEX=str(edition/'research.sqlite3'),
                      MUNICIPAL_REVIEWED_ENRICHMENT=str(edition/'reviewed-search.sqlite3'),
                      MUNICIPAL_OLLAMA_API=BASE, MUNICIPAL_KEEP_ENCODER_LOADED='1', MUNICIPAL_AI_SHARE_REQUESTS='0')
    import answer_deadline
    import answer_verifier
    import local_answers
    import official_web
    import resident_server
    import retrieval_vectors
    resident_server.DATA = edition
    app = resident_server.Edition()
    index = app.catalog.research
    index.web = index.catalog.web = official_web.WebIndex(local_rag.weekly/'state'/index.city, index,
                                                         {k:v['sha256'] for k,v in app.publications.items()})
    loaded = dev()
    if loaded['snapshot'] != manifest['snapshot'] or loaded['web'] != index.web.key:
        raise RuntimeError('Edition mismatch')
    small, large = local_answers.MODEL, answer_verifier.MODEL
    expected = {small:local_rag.digest(MAC/'instruct.json'), retrieval_vectors.MODEL:index.settings['encoder']}
    running = installed(BASE, 'ps')
    if any(running.get(k) != v for k,v in expected.items()):
        raise RuntimeError('Managed models differ from pinned versions')
    report = dict(loaded=loaded, edition=str(edition), models={**expected, large:answer_verifier.DIGEST},
                  runtime=read(BASE+'version'), context=local_answers.CONTEXT, temperature=0, think=False,
                  deadline=answer_deadline.ANSWER_SECONDS, cases=cases, comparisons=[])
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    other = f'http://127.0.0.1:{port}/api/'
    with local_rag.model_service(port) as worker:
        print('Isolated 27B worker', worker.pid, port, flush=True)
        prepare_model(worker, port, other, large, answer_verifier.DIGEST, local_answers.CONTEXT)
        for case in cases:
            scope = 'context' if 'context' in case else 'decision' if case.get('record') else 'city'
            for mode in (['', scope] if case.get('legacy') else [scope]):
                pair = dict(id=case['id'], scope=mode or 'legacy')
                for key, model, api in [('8B',small,BASE), ('27B',large,other)]:
                    pair[key] = run_case(case, index.city, mode, model, api)
                a, b = ([c['input_sha256'] for c in pair[k]['calls']] for k in ('8B','27B'))
                pair['matching_inputs'] = a == b if a or b else None
                report['comparisons'].append(pair)
                print(case['id'], pair['scope'], pair['matching_inputs'],
                      [(pair[k]['status'],pair[k]['ms']) for k in ('8B','27B')], flush=True)
                if index.web.key != loaded['web'] or dev()['source'] != loaded['source']:
                    raise RuntimeError('Reader changed during comparison')
    report['diagnostics'] = {}
    for mode in ('resident','legacy'):
        rows = [p for p in report['comparisons'] if (p['scope']=='legacy') == (mode=='legacy')]
        if rows:
            report['diagnostics'][mode] = differences(rows)
            print(mode, report['diagnostics'][mode])
    output.write(json.dumps(report, ensure_ascii=False, indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    cases = [{k:c[k] for k in ('id','query','record','context','legacy') if k in c}
             for c in json.loads(args.input.read_bytes())['cases']]
    if not cases or len({c['id'] for c in cases}) != len(cases) or not all(c.get('query') for c in cases):
        parser.error('Provide at least one query with a unique id per case')
    with args.output.open('x') as output, TemporaryDirectory() as cache:
        from archive_pages import copy_for_comparison
        archive = copy_for_comparison(local_rag.development_data()[0], local_rag.state, cache)
        print('Offline archive checksums', archive or 'no supplemental archive', flush=True)
        compare(cases, output, cache)
