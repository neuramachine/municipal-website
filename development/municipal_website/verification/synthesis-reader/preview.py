"""Loopback-only Reader overlay. Use the existing checkout with the immutable approved data."""
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.request import urlopen

out = Path(__file__).resolve().parent
web = out.parents[1]
release, runtime = (Path(s).resolve(strict=True) for s in sys.argv[1:3])
site = release/'site'
resident = site/'resident'
manifest = json.loads((release/'release.json').read_bytes())
prior = json.loads((out.parent/'synthesis-repair/repaired-config.json').read_bytes())
api = 'http://127.0.0.1:32272/api/'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


if not (manifest['reader_only'] and manifest['resident_scope_approved']
        and manifest['snapshot']==prior['edition'] and manifest['commit']==prior['base']):
    raise ValueError('Unexpected source edition')
for name, expected in manifest['files'].items():
    if name.startswith('resident/') and digest(site/name)!=expected:
        raise ValueError('Changed source '+name)
models = {m['name']:m['digest'] for m in json.load(urlopen(api+'tags',timeout=5))['models']}
if models!=prior['models'] or json.load(urlopen(api+'version',timeout=5))['version']!=prior['version']:
    raise ValueError('Wrong local inference runtime')

os.environ.update(MUNICIPAL_SEARCH_STATE=str(runtime/'state'),
    MUNICIPAL_GEO_CACHE=str(runtime/'state/geo.sqlite3'),
    MUNICIPAL_RESEARCH_INDEX=str(resident/'research.sqlite3'),
    MUNICIPAL_REVIEWED_ENRICHMENT=str(resident/'reviewed-search.sqlite3'),
    MUNICIPAL_WEB_DIGEST=manifest['files']['resident/official-web.json'],
    MUNICIPAL_DECISION_SYNTHESIS='1', MUNICIPAL_OLLAMA_API=api,
    MUNICIPAL_KEEP_ENCODER_LOADED='1', MUNICIPAL_AI_MAX_CONCURRENT='1',
    MUNICIPAL_AI_SHARE_REQUESTS='0')
support = web/'deployment/macos'
sys.path[:0] = [str(support),str(support.parent)]
import gateway
import resident_server as rs
from manage import web_sources
import decision_synthesis
import local_answers

rs.DATA = resident
edition = rs.Edition()
index = edition.catalog.research
if not index.synthesis or not hasattr(decision_synthesis,'bounded_money'):
    raise ValueError('Guarded synthesis missing')
loaded = {}
for name, expected in prior['code'].items():
    source = Path(sys.modules[Path(name).stem].__file__).resolve()
    loaded[name] = digest(source)
    if source!=web/name or (name!='decision_synthesis.py' and loaded[name]!=expected):
        raise ValueError('Unexpected module '+name)
register = {**manifest['citations'],**web_sources(site,manifest)}
resources = {route:(resident/name).read_bytes() for route,name in gateway.RESIDENT_RESOURCES.items()}
with ThreadingHTTPServer((rs.LOCAL,32270),rs.Handler) as origin, gateway.Gateway(
        (rs.LOCAL,32271),32270,dict(anonymous=True,reader_only=True),register,resources,
        json.loads((resident/'evidence-aliases.json').read_bytes()),local_reader=True,
        snapshot=manifest['snapshot']) as reader:
    origin.edition = edition
    Thread(target=origin.serve_forever,daemon=True).start()
    reader.ready = True
    info = dict(pid=os.getpid(),url='http://127.0.0.1:32271/progress-timeline/',
                checkout=str(web),resident=str(resident),snapshot=manifest['snapshot'],
                synthesis=index.synthesis,reviewed_decisions=len(index.context.decisions),
                models=models,answer_model=local_answers.MODEL,modules=loaded)
    (runtime/'ready.json').write_text(json.dumps(info,indent=2)+'\n')
    reader.serve_forever()
