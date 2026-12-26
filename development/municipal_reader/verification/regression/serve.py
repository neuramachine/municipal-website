"""Private regression fixture, derived from weekly/preview and synthesis-reader/preview.

Exercise the candidate's actual HTTP handlers. No tunnel, deployment readiness,
production configuration, shared account store or replacement of application code.
"""
from contextlib import ExitStack
import hashlib
import inspect
import json
import os
from pathlib import Path
import signal
import sys
from threading import Thread


def main(root, first):
    os.umask(0o077)
    if not 31000 <= first <= 63995 or not (root/'config.json').is_file():
        raise ValueError('Expected private regression workspace')
    package = root/'releases/candidate'
    manifest = json.loads((package/'release.json').read_bytes())
    site, resident = package/'site', package/'site/resident'
    support = site/'development/municipal_website/deployment/macos'
    sys.path[:0] = [str(support), str(support.parent), str(support.parents[1])]
    import service
    import cloud_preview as preview
    from manage import snapshot_id, web_sources
    from gateway import Gateway, RESIDENT_RESOURCES
    from answer_model import MODEL
    if snapshot_id(manifest['files']) != manifest['snapshot']:
        raise ValueError('Data snapshot mismatch')
    for name, sha in manifest['files'].items():
        p = site/name
        if p.resolve()!=p or not p.is_relative_to(site):
            raise ValueError('Unexpected payload path')
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=sha:
                raise ValueError('Changed runtime file '+name)
    for name in ('state','logs','run','home'):
        (root/name).mkdir()
    host = '127.0.0.1'
    config = json.loads((root/'config.json').read_bytes())
    models, state = root/'models', root/'state'
    preview.RUNTIME = f'http://{host}:{first+4}'
    preview.SITE = f'http://{host}:{first+2}'
    service.check_models(preview, root, support)
    if MODEL!=preview.MODEL:
        raise ValueError('Unexpected runtime model')
    env = dict(PATH='/usr/bin:/bin:/usr/sbin:/sbin', HOME=str(root/'home'), TMPDIR=str(root/'run'),
               PYTHONUTF8='1', PYTHONHASHSEED='0', MUNICIPAL_SEARCH_STATE=str(state),
               MUNICIPAL_BASELINE_PORT=str(first), MUNICIPAL_RESEARCH_PORT=str(first+1),
               MUNICIPAL_GEO_CACHE=str(state/'geo.sqlite3'), GOVMAP_KEY_FILE=config['key'],
               MUNICIPAL_OLLAMA_API=preview.RUNTIME+'/api/', MUNICIPAL_KEEP_ENCODER_LOADED='1',
               MUNICIPAL_AI_MAX_CONCURRENT='1', MUNICIPAL_AI_SHARE_REQUESTS='0',
               OLLAMA_HOST=f'{host}:{first+4}', OLLAMA_MODELS=str(models),
               OLLAMA_NUM_PARALLEL='1', OLLAMA_MAX_LOADED_MODELS='2', OLLAMA_NOPRUNE='1', OLLAMA_NO_CLOUD='1')
    for key,name in [('MUNICIPAL_RESEARCH_INDEX','research.sqlite3'),
                     ('MUNICIPAL_REVIEWED_ENRICHMENT','reviewed-search.sqlite3')]:
        if (resident/name).is_file():
            env[key] = str(resident/name)
    if (resident/'official-web.json').is_file():
        env['MUNICIPAL_WEB_DIGEST'] = manifest['files']['resident/official-web.json']
    register = {**manifest['citations'], **web_sources(site, manifest)}
    resources = {route:(resident/name).read_bytes() for route,name in RESIDENT_RESOURCES.items()
                 if (resident/name).is_file()}
    if 'resident/content.json' in manifest['files']:
        import resident_content
        resources[resident_content.ROUTE] = resident_content.packaged(site, manifest)
    aliases = json.loads((resident/'evidence-aliases.json').read_bytes())
    options = dict(snapshot=manifest['snapshot'])
    if 'resident' in inspect.signature(Gateway).parameters:
        options['resident'] = resident
    with ExitStack() as stack:
        # Bind the private gateway before launching workers. Keep it unready
        # until the candidate origin and both model identities are verified.
        app = stack.enter_context(Gateway((host,first+3),first+2,dict(reader_only=True,anonymous=True),
                                          register,resources,aliases,**options))
        if manifest.get('email_accounts'):
            from accounts import Accounts
            app.accounts = Accounts(state/'accounts',email_only=True)
        def launch(command,name):
            return service.start_worker(stack,command,name,root,env,site,True)
        model = launch(['/usr/bin/arch','-arm64','/Applications/Ollama.app/Contents/Resources/ollama','serve'],'ollama')
        version = preview.wait_for(lambda:preview.fetch(preview.RUNTIME+'/api/version')['version'],45)
        tags = preview.fetch(preview.RUNTIME+'/api/tags')['models']
        if version!=service.OLLAMA_VERSION or {m['name']:m['digest'] for m in tags}!=preview.DIGESTS:
            raise ValueError('Local runtime or model digests differ')
        server = launch([sys.executable,'-B','-u',str(support/'resident_server.py'),'--port',str(first+2)],'web')
        preview.fetch(preview.RUNTIME+'/api/generate',dict(model=MODEL,stream=False,keep_alive=-1,options=dict(num_ctx=4096)),timeout=135)
        preview.fetch(preview.RUNTIME+'/api/embed',dict(model=preview.ENCODER,input=['warmup'],keep_alive=-1,
                                                       options=dict(num_ctx=2048)),timeout=135)
        preview.require_models()
        def serving():
            if model.poll() is not None or server.poll() is not None:
                raise RuntimeError('Private worker unavailable')
            return preview.probe(preview.SITE+service.PAGE)
        preview.wait_for(serving,120)
        app.ready = True
        thread = Thread(target=app.serve_forever,daemon=True)
        thread.start()
        stack.callback(thread.join)
        stack.callback(app.shutdown)
        receipt = dict(ready=True,verification_only=True,google_accounts=False,
                       commit=manifest['commit'],snapshot=manifest['snapshot'],
                       models=preview.DIGESTS,ollama_version=version,workers=[model.pid,server.pid])
        pending=root/'run/ready.tmp'
        pending.write_text(json.dumps(receipt))
        pending.replace(root/'run/ready.json')
        while model.poll() is None and server.poll() is None:
            thread.join(1)
            if not thread.is_alive():
                break
        raise RuntimeError('The isolated service stopped unexpectedly')


if __name__=='__main__':
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    main(Path(sys.argv[1]).resolve(),int(sys.argv[2]))
