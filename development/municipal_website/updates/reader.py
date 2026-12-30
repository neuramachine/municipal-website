"""Isolated real Reader and gateway. No account, publishing, model or Desk services."""
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import sys
from threading import Thread, Lock
from urllib.parse import unquote, urlsplit, parse_qs

from inputs import SITE, WORK, DOCS, check, read, sha, stamp, live_epoch as checkpoint, read_attempts
import private_unified
sys.path.append(str(SITE.parent/'municipal_reader/dev'))
import sources
import gateway
import manage

HOST = '127.0.0.1'
PORTS = {'retained':32241,'candidate':32242,'replay-before':32243,'replay-after':32244}


def fingerprint():
    return sources.fingerprint({rel:sha(sources.ROOT/rel) for rel in sources.files(sources.ROOT)})

def preview_resources(root,manifest):
    import editorial
    editorial.validate(root.parents[1],manifest)
    resources={url:(root/file).read_bytes() for url,file in gateway.RESIDENT_RESOURCES.items()}
    resources[editorial.content.ROUTE]=(root.parent/editorial.content.FILE).read_bytes()
    return resources


def current_sources(manifest):
    """A commit to another record does not revoke an identical, reviewed source."""
    import admission
    import inputs
    import workflow
    approved,_=admission.approvals()
    hashes={v['sha'] for v in manifest['preview_admissions'].values()}
    with inputs.ro(WORK/'updates.sqlite3') as db:
        exposures=workflow.exposures(db)
        history=workflow.history(db)
    base=dict(identity=manifest['preview_origin']['retained_manifest'],approved=approved,
              exposures=exposures,catalogue={},hidden=set())
    with inputs.owner_snapshot() as snapshot:
        rows,_,_,epoch=inputs.observe(inputs.PACKAGE/'site/resident',hashes=hashes,snapshot=snapshot)
        for doc,bound in manifest['preview_admissions'].items():
            check([k for k,v in rows.items() if v['sha']==bound['sha']]==[doc],"Missing or ambiguous source")
            review=admission.evaluate(doc,rows[doc],base,history.get(doc,[]),snapshot=snapshot)
            check(review['proposal']==bound,"Changed source or approval")
        current=inputs.pinned_epoch(inputs.FILES,epoch)
        check(current is not None,"Owner changed during check")
        return current


def access_guard(manifest):
    """An older preview must stop serving immediately after a private withdrawal."""
    from admission import verify_selection, APPROVALS
    records=manifest['preview_admissions']
    if not records or manifest.get('replay'):
        return lambda: True
    renewable=bool(manifest.get('preview_origin')) and not manifest.get('synthetic')
    epoch=None if renewable else checkpoint()
    lock=Lock()
    previous=None
    def permissions():
        return checkpoint([WORK/'updates.sqlite3']),stamp(APPROVALS) if APPROVALS.exists() else None
    def verify_current():
        nonlocal previous,epoch
        live=checkpoint()
        token=permissions()
        if live!=epoch and not renewable:
            return False
        if token!=previous or live!=epoch:
            for doc,r in records.items():
                verify_selection(doc,r)
            if live!=epoch:
                live=current_sources(manifest)
            elif live!=checkpoint():
                return False
            if token!=permissions():
                return False
            previous=token
            epoch=live
        return True
    def allowed():
        # Only re-read a racing snapshot. A stable rejection stays rejected.
        with lock:
            for _ in read_attempts():
                try:
                    before=checkpoint()
                except (ValueError,OSError):
                    continue
                try:
                    if verify_current():
                        return True
                except Exception:
                    pass
                try:
                    if before==checkpoint():
                        return False
                except (ValueError,OSError):
                    continue
        return False
    return allowed


def bind_preview(catalog, manifest, extra=None):
    from admission import STATUS, CAPABILITIES, verify_selection
    records=manifest.get('preview_admissions',{})
    ids={k for k,v in catalog.rows.items() if v['retrieval_status']==STATUS}
    check(ids==records.keys() | (extra or {}).keys(),'Preview admission register differs')
    if not ids:
        return
    check(manifest.get('preview_only') and manifest['resident_scope_approved'] is False,
          'Private originals cannot be installed')
    for doc,r in records.items():
        verify_selection(doc,r,replay=manifest.get('replay',False))
        check(r['permissions']==CAPABILITIES and r['sha']==manifest['citations'][doc]==catalog.rows[doc]['sha256']
              and not catalog.eligible(doc,[1]) and doc not in catalog.research.documents
              and doc not in getattr(catalog.web,'hidden',()),'Unsafe preview permission')
    catalog.preview={doc:r['sha'] for doc,r in records.items()}
    if extra:
        catalog.preview.update(extra)


def serve(folder, name, identity, *, register=None, registered_case=None):
    os.umask(0o077)
    check(sha(folder/'release.json')==identity,'Wrong preview manifest')
    manifest = read(folder/'release.json')
    check(bool(manifest.get('replay'))==name.startswith('replay-'),'Wrong replay scope')
    from compare import inspect
    inspect(folder)
    allowed=access_guard(manifest)
    restricted={}
    extra=None
    if manifest.get('decision_admissions'):
        from decision_import import Register
        register=register or Register()
        active=register.guard(manifest,identity)
        document_access=allowed
        allowed=lambda: document_access() and active()
        restricted={'citizen-source:'+b['resident']:b['identity']['citation']['pages']
                    for b in manifest['decision_admissions'].values()}
        extra=register.test_catalogue(manifest) if manifest.get('synthetic') else None
    else:
        check(not manifest.get('synthetic') and not manifest.get('decision_parent'),'Missing decision grant')
    check(allowed(),'Preview selection is no longer active')
    overlay = None
    if registered_case is not None:
        if name=='resident-questions':
            import resident_questions as registered_preview
        elif name=='resident-continuing':
            import resident_updates as registered_preview
        elif name.startswith('resident-local-'):
            import resident_preview as registered_preview
        elif name in ('subject-preview','subject-comparison','subject-studies'):
            import subject_preview as registered_preview
        elif name.startswith('content-'):
            import content_editions as registered_preview
        elif name.startswith("stories-"):
            import story_preview as registered_preview
        else:
            import registered_preview
        check(name in registered_preview.PORTS and not restricted and not manifest.get('replay')
              and manifest.get('preview_only') and not manifest.get('synthetic'),
              'Expected a genuine private parent')
        overlay, active = registered_preview.open_pair(registered_case, folder, identity, name)
        parent_allowed = allowed
        allowed = lambda: parent_allowed() and active()
        check(allowed(),'Changed research input')
        PORTS[name],private_unified.PORTS[name] = registered_preview.PORTS[name]
    site = folder/'site'
    root = site/'resident'
    snapshot = overlay['edition'] if overlay else manifest['snapshot']
    state = WORK/'cache'/snapshot
    state.mkdir(parents=True,exist_ok=True)
    os.environ.update(GOVMAP_KEY_FILE=str(DOCS/'development/municipal_website/.local/govmap-key'),
                      MUNICIPAL_SEARCH_STATE=str(state),MUNICIPAL_RESEARCH_INDEX=str(root/'research.sqlite3'),
                      MUNICIPAL_REVIEWED_ENRICHMENT=str(root/'reviewed-search.sqlite3'),
                      MUNICIPAL_WEB_DIGEST=manifest['files']['resident/official-web.json'],
                      MUNICIPAL_AI_SHARE_REQUESTS='0',MUNICIPAL_OLLAMA_API='http://127.0.0.1:0/api/')
    import resident_server as resident
    resident.DATA = root
    class Preview(resident.Handler):
        def do_GET(self):
            if restricted and not allowed():
                return self.send_error(409)
            super().do_GET()

        def do_POST(self):
            if restricted and not allowed():
                return self.send_error(409)
            if self.path!='/context-api/search-suggestions':
                return self.send_error(403,'Generation disabled in private preview')
            super().do_POST()

    with ExitStack() as stack:
        backend = stack.enter_context(ThreadingHTTPServer((HOST,0),Preview))
        app = backend.edition = resident.Edition()
        bind_preview(app.catalog,manifest,extra)
        resources = preview_resources(root,manifest)
        if overlay:
            resources['/progress-timeline/reviewed.json'] = overlay['timeline']
        citations = {**manifest['citations'],**manage.web_sources(site,manifest)}
        proxy = stack.enter_context(gateway.Gateway((HOST,PORTS[name]),backend.server_port,
            {'anonymous':True,'reader_only':True},citations,resources,app.aliases,
            local_reader=True,resident=root,snapshot=snapshot))
        class PrivateProxy(gateway.Proxy):
            def send_header(self,key,value):
                super().send_header(key,private_unified.local_policy(key,value) if registered_case else value)

            def forward(self):
                if not allowed() or self.headers.get('X-Municipal-Edition',snapshot)!=snapshot:
                    return self.reply(409)
                if self.headers.get('Origin',self.request_origin())!=self.request_origin():
                    return self.reply(403)
                if restricted:
                    url=urlsplit(self.path)
                    query=parse_qs(url.query)
                    if url.path.startswith(gateway.NARRATIVE_SOURCE) or url.path=='/municipalities/api/source':
                        ref=unquote(url.path[len(gateway.NARRATIVE_SOURCE):]) if url.path.startswith(
                            gateway.NARRATIVE_SOURCE) else query.get('id',[''])[0]
                        if ref in restricted and ('raw' in query or query.get('page') not in
                                                  [[str(n)] for n in restricted[ref]]):
                            return self.reply(403)
                if self.command=='POST' and self.path!='/context-api/search-suggestions':
                    return self.reply(403)
                super().forward()
        proxy.RequestHandlerClass=PrivateProxy
        if name in private_unified.PORTS:
            private_unified.start(stack,HOST,private_unified.PORTS[name],PORTS[name],snapshot,allowed,
                                  offline=registered_case is not None,
                                  answer=overlay.get('answer') if overlay else None,
                                  questions=name.startswith('resident-'))
        proxy.ready = True
        Thread(target=backend.serve_forever,daemon=True).start()
        print('Ready',name,snapshot,fingerprint(),SITE,flush=True)
        proxy.serve_forever()


if __name__=='__main__':
    serve(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
