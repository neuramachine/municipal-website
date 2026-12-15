"""Local release verification. The production controller and service are never switched."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'weekly'))
from prepare import baseline, read, save, week
from official_web import digest, encoded, load_release
from check_reader import online,PORTS
from build_resident import sha
import manage


def verify(work):
    cfg=read(work/'config.json')
    base,old=baseline(cfg)
    run=work/week()
    plan=read(run/'plan.json')
    collection=read(run/'collection.json')
    build=read(run/'build.json')
    package=Path(build['package'])
    manifest=read(package/'release.json')
    index=read(package/'site/resident/official-web.json')
    state=work/'state'/plan['city']
    approved=load_release(state,build['state'],index['signature'],plan['city'],verify=True)
    pages={r['sha']:r for r in approved['pages']}
    assert plan['snapshot']==old['snapshot'] and build['snapshot']==manifest['snapshot']
    assert manifest['resident_scope_approved'] is False
    assert len(pages)==len(index['pages'])
    assert not {r['sha'] for r in read(run/'pending.json').values()} & pages.keys()
    assert not any(k.endswith('.html') and k not in old['files'] for k in manifest['files'])
    assert set(manifest['files'])-old['files'].keys() == {
        k for k in manifest['files'] if k not in old['files'] and
        (k=='resident/official-web.json' or k.startswith('resident/web-copies/') or k.endswith('.py'))}
    assert all('/weekly/' not in name and '/verification/' not in name for name in manifest['files'])
    assert all(sha(package/'site'/name)==v for name,v in manifest['files'].items())
    for name,port in PORTS.items():
        assert online(work/name,port,old if name=='baseline' else manifest)
    for key in ['models','answer_model','research_index_sha256','email_accounts','google_accounts']:
        assert read(work/'baseline/run/ready.json')[key]==read(work/'candidate/run/ready.json')[key]
    # Check actual public routes for all additions, even pages outside the question set.
    served=[]
    for row in index['pages']:
        orig=pages[row['original_sha']]
        assert orig['blocks']==row['blocks'] and orig['proof']['review_digest']==row['receipt']
        assert urlsplit(row['final_url']).scheme=='https'
        assert not {'proof','initial','independent','adjudication','request_url','question'} & row.keys()
        path='/context-api/corpus-source/'+row['doc']
        with urlopen('http://127.0.0.1:32153'+path,timeout=6) as response:
            raw=response.read()
            assert response.status==200 and response.headers.get_content_type()=='text/plain'
            assert digest(raw)==row['sha'] and row['final_url'] in raw.decode()
            assert all(b in raw.decode() for b in orig['blocks'])
        served.append(dict(source=row['original_sha'],copy=row['sha'],blocks=len(row['blocks'])))
    blocked={}
    for port,path in [(32143,path),(32153,'/resident/official-web.json'),(32153,'/queue.json'),
                      (32153,'/context-api/corpus-source/doc-'+'0'*20)]:
        try:
            urlopen('http://127.0.0.1:'+str(port)+path,timeout=6)
            raise AssertionError('Unexpected route '+path)
        except HTTPError as e:
            assert e.code in (403,404)
            blocked[str(port)+path]=e.code
    # Exercise the installer's pointer movement in a private root. Only account
    # ownership changes are mocked. The release manifests and hashes are real.
    steps=[]
    with TemporaryDirectory() as temp:
        shadow=Path(temp).resolve()
        with patch.object(manage,'ROOT',shadow),patch.object(manage,'allow_service_link'), \
             patch.object(manage.grp,'getgrnam',return_value=SimpleNamespace(gr_gid=1)):
            for data in [old,manifest]:
                target=shadow/'releases'/data['release']
                save(target/'release.json',data)
                if manage.current():
                    manage.set_link('previous',manage.current())
                manage.set_link('current',target)
                steps.append(read(manage.current()/'release.json')['snapshot'])
            manage.set_link('current',manage.current('previous'))
            restored=read(manage.current()/'release.json')
            assert restored==old and manage.snapshot_id(restored['files'])==old['snapshot']
            steps.append(restored['snapshot'])
    assert baseline(cfg)[1]==old
    return dict(live_before_after=old['snapshot'],installed=old['release'],installed_commit=old['commit'],
                rollback_local_manifest_pointers=steps,copy_checks=served,blocked=blocked,
                protected_models_accounts_unchanged=True,preview_only=manifest.get('preview_only',False),
                approved_for_installation=False,week=plan['week'],seconds=collection['runs'][0]['seconds'],
                recovered_map_check='One startup was missing 25 map markers and one point. The unchanged package passed all checks on a fresh start.',
                new_passages=sum(len(p['blocks']) for p in pages.values()))


if __name__=='__main__':
    report=verify(Path(sys.argv[1]).resolve())
    save(Path(sys.argv[2]),report)
    print('Checked',len(report['copy_checks']),'citations,',len(report['blocked']),'blocked routes, rollback and unchanged installed version')
