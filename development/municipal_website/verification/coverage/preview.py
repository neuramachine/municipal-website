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
    MUNICIPAL_ANSWER_RECOVERY='1', MUNICIPAL_DECISION_SYNTHESIS='1', MUNICIPAL_OLLAMA_API=api,
    MUNICIPAL_KEEP_ENCODER_LOADED='1', MUNICIPAL_AI_MAX_CONCURRENT='1',
    MUNICIPAL_AI_SHARE_REQUESTS='0')
support = web/'deployment/macos'
sys.path[:0] = [str(support),str(support.parent)]
# Pin the code on disk before imports, including the source and gateway
# modules used by this development checkout. Keep release receipts separate.
names = [*prior['code'],'answer_recovery.py','municipal_directory.py','source_passages.py',
         'deployment/macos/resident_catalog.py','deployment/macos/gateway.py',
         'deployment/macos/reader_sources.py','deployment/macos/resident_server.py']
expected = {name:digest(web/name) for name in names}
import gateway
import resident_server as rs
from manage import web_sources
import decision_synthesis
import local_answers
import answer_recovery
import answer_timing
import evidence_selection

# Capture only the supervised evaluation. No HTTP debug endpoint, query plan,
# answers or evaluation labels are loaded by the Reader.
normal_ask=local_answers.ask
def traced_ask(query,city,record):
    if not (runtime/'capture').is_file():
        return normal_ask(query,city,record)
    log={}
    token=evidence_selection.trace.set(log)
    try:
        with answer_timing.request(lambda *_:None) as timing:
            result=normal_ask(query,city,record)
        calls=[s['phase'] for s in timing['spans']]
        units=[h.get('unit') for h in result['results'] if h.get('unit')]
        info=dict(query=query,units=units,chat=calls.count('ollama_chat'),
                  embeddings=calls.count('ollama_embedding'),recovery=calls.count('recovery'),
                  timing=timing['spans'],evidence={k:log[k] for k in
                  ('coverage','specialist','shortlist','rejections','units','model_steps','selector_input','raw_selector_output','construction','synthesis','final','outcome')
                  if k in log})
        with (runtime/'trace.jsonl').open('a') as stream:
            stream.write(json.dumps(info,ensure_ascii=False,default=str)+'\n')
        return result
    finally:
        evidence_selection.trace.reset(token)
local_answers.ask=traced_ask

rs.DATA = resident
edition = rs.Edition()
index = edition.catalog.research
if not index.synthesis or not hasattr(decision_synthesis,'bounded_money'):
    raise ValueError('Guarded synthesis missing')
loaded = {}
for name, fingerprint in expected.items():
    source = Path(sys.modules[Path(name).stem].__file__).resolve()
    loaded[name] = digest(source)
    if source!=web/name or loaded[name]!=fingerprint:
        raise ValueError('Unexpected module '+name)
for name in ('reviewed_search.py','answer_prompt.py'):
    if loaded[name]!=prior['code'][name]:
        raise ValueError('Unexpected stable dependency '+name)
register = {**manifest['citations'],**web_sources(site,manifest)}
resources = {route:(resident/name).read_bytes() for route,name in gateway.RESIDENT_RESOURCES.items()}
with ThreadingHTTPServer((rs.LOCAL,32273),rs.Handler) as origin, gateway.Gateway(
        (rs.LOCAL,32274),32273,dict(anonymous=True,reader_only=True),register,resources,
        json.loads((resident/'evidence-aliases.json').read_bytes()),local_reader=True,resident=resident,
        snapshot=manifest['snapshot']) as reader:
    origin.edition = edition
    Thread(target=origin.serve_forever,daemon=True).start()
    reader.ready = True
    info = dict(pid=os.getpid(),url='http://127.0.0.1:32274/progress-timeline/',
                checkout=str(web),resident=str(resident),data_commit=manifest['commit'],snapshot=manifest['snapshot'],
                synthesis=index.synthesis,reviewed_decisions=len(index.context.decisions),
                recovery=True,api=api,models=models,answer_model=local_answers.MODEL,modules=loaded)
    (runtime/'ready.json').write_text(json.dumps(info,indent=2)+'\n')
    reader.serve_forever()
