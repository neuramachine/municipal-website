"""Private Mac lab adapters. Use one process at a time, no deployment credentials."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace


def account_journeys(original, current):
    # Retain the reviewed follow, isolation, restart and unfollow assertions.
    # Only the two clicks that open the featured projects have moved.
    old = b"locator('[data-tab=projects]')"
    new = b"locator('[data-tab=topics]')"
    if (hashlib.sha256(original).hexdigest() != '5b206ee8ee6536f5775f89dc540a4061419a7244130f90744051b4b287aabc6f'
            or original.count(old) != 2 or current != original.replace(old, new)):
        raise ValueError('Unreviewed project follow observer')
    return current


def run():
    b, out, candidate, pin = Path(os.environ['B']), Path(os.environ['Z']), Path(os.environ['F']), os.environ['PIN']
    mode = sys.argv[1]
    j = Path(os.environ['J'])
    sys.path.insert(0,str(j))
    import run_p0 as p
    if mode == 'facts':
        sys.path.insert(0,os.environ['K'])
        import catalogue
        def claims(file):
            rows = list(map(json.loads,file.read_bytes().splitlines()))
            assert len(rows)==len({r['id'] for r in rows})==18
            return {r['id']:r for r in rows}
        references=Path(os.environ['REFERENCES'])
        old=claims(references/'weekly/claims.jsonl')
        review=p.load(references/'validation.json')['items']
        cases=p.load(references/'results.json')['cases']
        actual=claims(out/'weekly/claims.jsonl')
        assert actual.keys()==cases.keys()==old.keys()
        edition=p.load(candidate/'release.json')['snapshot']
        scored={}
        for key,r in old.items():
            a=actual[key]
            assert review[key]['final']==cases[key]['judgment']=='supported'
            assert cases[key]['q']==r['q'] and cases[key]['after']['answers']==r['answers']
            assert cases[key]['after']['status']==r['state'] and all(s['ok'] for s in r['sources'])
            assert a['identity']==pin and a['edition']==edition and a['attempt']==1 and a['status']=='REVIEW'
            assert a['http']==200 and not a['errors'] and not a['network'] and all(s['ok'] for s in a['sources'])
            assert all(catalogue.compare(a,dict(r,status=r['state'])).values()),key
            if key=='R12':
                assert a['state']=='insufficient_evidence' and not a['statements'] and not a['sources']
            else:
                assert a['state']=='answered' and a['sources']
            scored[key]=dict(status='PASS',state=a['state'],ms=a['ms'],source_count=len(a['sources']))
            print(key,a['state'],len(a['sources']),a['ms'])
        p.save(out/'facts.json',scored)
        return
    assert mode=='accounts'
    args=SimpleNamespace(output=out/'accounts',runtime=Path(os.environ['RUNTIME']),sha256=pin,attestation=None)
    args.output.mkdir()
    with tempfile.TemporaryDirectory(prefix='reader-accounts-') as tmp:
        here=Path(__file__).resolve().parent
        sys.path.insert(0,str(here))
        from browser_lab import unified_topics
        if unified_topics(candidate):
            # A private copy of the browser entry points only. Never write to J.
            scripts=Path(tmp)/'topics'
            scripts.mkdir()
            for name in ('fixture.py','controls.json','direct.cjs'):
                (scripts/name).symlink_to(j/name)
            current=here.parents[2]/'municipal_reader/verification/p0/journeys.cjs'
            script=account_journeys((j/'journeys.cjs').read_bytes(),current.read_bytes())
            (scripts/'journeys.cjs').write_bytes(script)
            print('Topics follow observer',hashlib.sha256(script).hexdigest(),flush=True)
            p.HERE=scripts
        lab=p.Lab(Path(tmp).resolve(),args)
        try:
            lab.stage('candidate',candidate,pin)
            lab.start('candidate')
            lab.identity()
            for phase in ('navigation','direct','concurrent','accounts'):
                lab.browser(phase)
            lab.stop()
            lab.start('candidate')
            lab.browser('return')
        finally:
            lab.stop()
    assert not Path(tmp).exists() and not any(p.regression.listening(lab.first+i) for i in range(5))
    rows=list(map(json.loads,lab.events.read_bytes().splitlines()))
    expected={'G1.service'}|{k+'.'+name for k in ('U2','U3','G6') for name in p.EXPECTED[k]}
    # Installed attestation is a separate post-install condition, never credited here.
    required=[r for r in rows if r['id']!='G1.attestation']
    assert {r['id'] for r in required}==expected and len(required)==len(expected)
    assert all(r['status']=='PASS' and r['attempt']==1 and not r.get('errors') for r in required)
    print('PASS isolated accounts, concurrency, interrupted downloads and restart',len(required))

if __name__=='__main__':
    if not __debug__:
        sys.exit('Assertions required')
    run()
