"""Local Reader, isolated state, no generation during verification."""
from http.server import ThreadingHTTPServer
import argparse
import json
import os
from pathlib import Path
import sys
from threading import Thread
from time import perf_counter

here = Path(__file__).resolve().parent
web = here.parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('resident',type=Path)
parser.add_argument('runtime',type=Path)
parser.add_argument('port',type=int)
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--ordinary',action='store_true')
mode.add_argument('--local-suggestions',action='store_true')
mode.add_argument('--catalogue',type=Path)
parser.add_argument('--sha256')
parser.add_argument('--accounts',action='store_true',help='Use disposable email-only account state')
args = parser.parse_args()
if bool(args.catalogue)!=bool(args.sha256):
    parser.error('Supply both --catalogue and --sha256')
resident = args.resident.resolve()
runtime = args.runtime.resolve()
runtime.mkdir(exist_ok=True,mode=0o700)
port = args.port
manifest = json.loads((resident.parents[1]/'release.json').read_bytes())
os.environ.pop('MUNICIPAL_ANSWER_INDEX',None)
os.environ.pop('MUNICIPAL_ANSWER_VERIFIER_API',None)
os.environ.update(MUNICIPAL_SEARCH_STATE=str(runtime/'state'),MUNICIPAL_GEO_CACHE=str(runtime/'geo.sqlite3'),
    MUNICIPAL_RESEARCH_INDEX=str(resident/'research.sqlite3'),
    MUNICIPAL_REVIEWED_ENRICHMENT=str(resident/'reviewed-search.sqlite3'),
    MUNICIPAL_WEB_DIGEST=manifest['files']['resident/official-web.json'],
    MUNICIPAL_ANSWER_RECOVERY='1', MUNICIPAL_DECISION_SYNTHESIS='1',
    MUNICIPAL_REVIEWED_QUESTIONS=str(args.catalogue or here/'catalogue.json'),
    MUNICIPAL_REVIEWED_QUESTIONS_SHA256=args.sha256 or '99e1d365e48bbc30526b522d2ec88972896c89c81c598eca257f2ac0dabdb1ac')
sys.path[:0] = [str(web/'deployment/macos'),str(web/'deployment')]
import gateway, resident_server as rs
from manage import web_sources, source_package
if args.ordinary:
    source_package(resident.parents[1])
    del os.environ['MUNICIPAL_REVIEWED_QUESTIONS']
    del os.environ['MUNICIPAL_REVIEWED_QUESTIONS_SHA256']
from answer_records import fingerprint
import local_answers, research_index, retrieval_vectors

def refuse(*args,**kwargs):
    print('MODEL_ATTEMPT',flush=True)
    raise OSError('No inference in this preview')

# Keep the ordinary route and deterministic specialists. Block any model I/O.
local_answers.chat = research_index.ResearchIndex.embed = retrieval_vectors.Store._embed = refuse
def audit(event,args):
    if event=='urllib.Request' and '/api/' in str(args[0]):
        refuse()
sys.addaudithook(audit)
rs.DATA = resident
started = perf_counter()
edition = rs.Edition(local_suggestions=args.local_suggestions)
index = edition.catalog.research
assert index.answers is None and index.synthesis
if __name__=='__main__':
    register = {**manifest['citations'], **web_sources(resident.parent,manifest)}
    resources = {route:(resident/name).read_bytes() for route,name in gateway.RESIDENT_RESOURCES.items()}
    with ThreadingHTTPServer((rs.LOCAL,0),rs.Handler) as origin, gateway.Gateway(
            (rs.LOCAL,port),origin.server_port,dict(anonymous=True,reader_only=True),register,resources,
            json.loads((resident/'evidence-aliases.json').read_bytes()),local_reader=True,resident=resident,
            snapshot=manifest['snapshot']) as reader:
        if args.accounts:
            from accounts import Accounts
            reader.accounts = Accounts(runtime/'accounts',email_only=True)
        origin.edition = edition
        Thread(target=origin.serve_forever,daemon=True).start()
        reader.ready = True
        info = dict(pid=os.getpid(), url=f'http://127.0.0.1:{reader.server_port}/progress-timeline/',
                    checkout=str(web),resident=str(resident),snapshot=manifest['snapshot'],
                    answers=len(edition.reviewed.cards) if edition.reviewed else 0,
                    catalogue=edition.reviewed.version if edition.reviewed else None,
                    approximate=args.local_suggestions, accounts=args.accounts, seconds=perf_counter()-started,
                    code={f:fingerprint(web/f) for f in ('../municipal_reader/site/ask-layout.js','../municipal_reader/site/reader.css',
                        '../municipal_reader/site/progress-timeline/question-header.js',
                        '../municipal_reader/site/progress-timeline/shell.js','../municipal_reader/site/welcome.css',
                        'reviewed_questions.py','research_index.py','deployment/macos/gateway.py',
                        'deployment/macos/resident_server.py','local_answers.py')})
        print(json.dumps(info),flush=True)
        (runtime/'ready.json').write_text(json.dumps(info,indent=2))
        reader.serve_forever()
