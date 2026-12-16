"""Confirm the live preview, the approved evidence and the three reviewed changes."""
import csv, hashlib, io, json, os, subprocess, sys, zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
out = Path(__file__).resolve().parent
web = out.parents[1]
sys.path.insert(0, str(web/'weekly'))
from prepare import read
from check_reader import online
from official_web import load_release
from manage import snapshot_id, source_package

def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

lab = Path(os.environ['LAB'])
root = lab/'candidate'
prev = Path(os.environ['WK'])/'candidate'
special = out.parent/'specialists'
evidence = read(special/'validation.json')
build = read(lab/'2026-W51/build.json')
pkg = Path(build['package'])
meta = read(pkg/'release.json')
old = read(prev/'current/release.json')
approved = read(root/'run/ready.json')
previous_ready = read(prev/'run/ready.json')
assert old['release']==evidence['release'] and old['commit']==evidence['proposed_commit']
assert approved['models']==evidence['inputs']['models'] and approved['verification_only']
assert sha(evidence['inputs']['walkthrough'])==evidence['inputs']['sha256']
for key in ['answer_model','models','email_accounts','google_accounts','research_index_sha256','backend','ollama_version']:
    assert approved[key]==previous_ready[key]
assert meta['preview_only'] and not meta['resident_scope_approved']
assert meta['commit']==evidence['checkout_head']
assert online(root,32160,meta) and online(prev,32150,old)
assert meta['snapshot']==old['snapshot']==snapshot_id(meta['files'])==evidence['snapshot']
assert meta['citations']==old['citations']
assert set(meta['files'])==set(old['files'])
expected = {str(Path(k).relative_to(web.parents[1])):v for k,v in evidence['code_sha256'].items()}
assert all(sha(k)==v for k,v in evidence['code_sha256'].items())
assert {k:v for k,v in meta['files'].items() if old['files'][k]!=v}==expected
assert all(sha(pkg/'site'/k)==v for k,v in meta['files'].items())
assert all(sha(prev/'current/site'/k)==v for k,v in old['files'].items())
with zipfile.ZipFile(special/'task-outputs.zip') as z:
    rows=list(csv.DictReader(io.StringIO(z.read('manifest.csv').decode())))
    assert z.testzip() is None and sorted(z.namelist())==sorted(['manifest.csv']+[x['path'] for x in rows])
    for r in rows:
        assert sha(web.parents[1]/r['path'])==r['sha256']==hashlib.sha256(z.read(r['path'])).hexdigest()
try:
    source_package(pkg)
except RuntimeError as exc:
    assert 'approved resident-only' in str(exc)
else:
    raise AssertionError('Preview must stay unapproved')
owner=read(root/'owner.json')
pid=owner['pid']
assert owner['package']==str(pkg)
cmd=subprocess.check_output(['ps','-ww','-p',str(pid),'-o','command='],text=True).strip()
assert cmd.endswith(f"{web/'weekly/preview.py'} {lab/'config.json'} {pkg} {root} 32160")
assert subprocess.check_output(['lsof','-nP','-t','-iTCP:32163','-sTCP:LISTEN'],text=True).strip()==str(pid)
url='http://127.0.0.1:32163'
index=read(pkg/'site/resident/official-web.json')
state=lab/'state'/index['city']
approved_web=load_release(state,build['state'],index['signature'],index['city'],verify=True)
pages={p['sha']:p for p in approved_web['pages']}
assert len(pages)==len(index['pages'])
copies=[]
for p in index['pages']:
    source=pages[p['original_sha']]
    assert sha(state/'objects'/(p['original_sha']+'.html'))==p['original_sha']
    assert source['blocks']==p['blocks'] and source['proof']['review_digest']==p['receipt']
    with urlopen(url+'/context-api/corpus-source/'+p['doc'], timeout=10) as resp:
        raw=resp.read()
        assert resp.status==200 and hashlib.sha256(raw).hexdigest()==p['sha']
        assert resp.headers.get_content_type()=='text/plain' and resp.headers['X-Content-Type-Options']=='nosniff'
        assert all(t in raw.decode() for t in source['blocks'])
        copies.append(p['original_sha'])
denied={}
for route in ['/resident/official-web.json','/queue.json','/context-api/corpus-source/doc-'+'0'*20]:
    try: urlopen(url+route,timeout=4)
    except HTTPError as exc:
        assert exc.code in (403,404)
        denied[route]=exc.code
    else: raise AssertionError('Unexpectedly accessible private or unregistered route')
with urlopen(Request('http://127.0.0.1:29070/progress-timeline/',method='HEAD')) as resp:
    public=resp.headers['X-Municipal-Edition']
assert public==read(lab/'2026-W51/plan.json')['snapshot']
results=dict(url=url+'/progress-timeline/',pid=pid,release=meta['release'],code_base=meta['commit'],overlay=expected,release_manifest_sha256=sha(pkg/'release.json'),models=approved['models'],snapshot=meta['snapshot'],public_snapshot_unchanged=public,checks=approved['release_checks']['browser_checks'],approved_html_count=len(copies),blocked_routes=denied,installer_rejected=True,unchanged_files=len(meta['files'])-len(expected),matched_delivery_inputs=len(rows))
(out/'runtime.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
print('Verified active preview',pid,meta['release'],len(copies),'reviewed web sources',denied)
