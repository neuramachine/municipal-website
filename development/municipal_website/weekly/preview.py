"""Run one actual packaged service on isolated loopback ports, with no tunnel."""
import json
import logging
import os
from pathlib import Path
import signal
import sys
import hashlib

config,package,root=map(lambda v:Path(v).resolve(),sys.argv[1:4])
first=int(sys.argv[4])
assert 31000<=first<=64000
os.umask(0o077)
settings=json.loads(config.read_bytes())
manifest=json.loads((package/'release.json').read_bytes())
support=package/'site/development/municipal_website/deployment/macos'
sys.path[:0]=[str(support),str(support.parent)]
import service
from manage import snapshot_id

if snapshot_id(manifest['files'])!=manifest['snapshot']:
    raise ValueError('Mismatched data snapshot')
for name,expected in manifest['files'].items():
    path=package/'site'/name
    if not path.is_relative_to(package/'site') or path.resolve()!=path:
        raise ValueError('Invalid release path')
    with path.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=expected:
            raise ValueError('Package integrity failure '+name)
for name in ('config','home','logs','run','state','models','releases'):
    (root/name).mkdir(exist_ok=True,parents=True)
for name in ('cloudflared.json','google.json'):
    if (root/'config'/name).exists():
        raise ValueError('Use a clean preview directory')
(root/'config/gateway.json').write_text('{"anonymous":true}\n')
links={'config/govmap-key':settings['key'],'Ollama.app':'/Applications/Ollama.app','current':package}
for item in ('blobs','manifests'):
    links['models/'+item]=Path(settings['models'])/item
for name,dest in links.items():
    p=root/name
    if not p.is_symlink():
        p.symlink_to(dest)
    if p.resolve(strict=True)!=Path(dest).resolve(strict=True):
        raise ValueError('Use a new staging directory')
for name in ('manifests-v2','metadata'):
    (root/'models'/name).mkdir(exist_ok=True)
service.BASELINE,service.RESEARCH,service.WEBSITE,service.GATEWAY,service.OLLAMA=range(first,first+5)
logging.basicConfig(level=logging.INFO,format='%(levelname)s %(message)s')
def stop(*args):
    raise SystemExit()
signal.signal(signal.SIGTERM,stop)
service.run(root,verification=True)
