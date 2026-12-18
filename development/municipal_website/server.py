"""Serve the shared layout and its separate, read-only geographic context store.

Original application APIs still pass through unchanged. The context API reads
only admitted locations and the explicitly unreviewed full-inventory index.
"""
import argparse
from copy import deepcopy
import json
import re
import sqlite3
import sys
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, unquote, urlencode

SITE = Path(__file__).resolve().parent / 'site'
sys.path.insert(0, str(SITE.parent.parent))
from municipal_context_map import store as context_store
from municipal_intelligence_refresh import corpus_api
from municipal_intelligence_refresh.answers import question_priority
from municipal_intelligence_refresh.decision_relevance import website as resident_decisions
from municipal_intelligence_refresh.resident_research import website as civic
from municipal_intelligence_refresh.resident_overview import website as resident_overview
from municipal_intelligence_refresh.progress_expansion import preview as progress_preview
import context_mode
import citizen_semantics
import prepared_menu
import question_answers
import map_config
import map_objects
import geo_cache
import research_identity
import decision_geography
import answer_timing
import local_answers
import search_index
import question_subjects
CONTEXT_ASSETS = SITE.parent.parent / 'municipal_context_map/web'
SERVICES = {'municipalities': context_mode.BASELINE_PORT, 'contextual-research': context_mode.RESEARCH_PORT}
WEBSITE_PAGE_ALIASES = {
    '/index.html': '/',
    '/municipalities': '/',
    '/municipalities/': '/',
    '/contextual-research.html': '/',
    '/ask': '/municipalities/ask',
    '/municipalities/ask/': '/municipalities/ask',
}
LAYOUT = ('<link rel="stylesheet" href="/ask-layout.css?v=24">'
          '<script defer src="/ask-layout.js?v=81"></script>'
          '<script defer src="/research-mode.js?v=2"></script>'
          '<script defer src="/municipality-menu.js?v=3"></script>'
          '<script defer src="/citizen-guidance.js?v=20"></script>'
          '<link rel="stylesheet" href="/question-answers.css?v=6">'
          '<script defer src="/question-answers.js?v=22"></script>'
          '<link rel="stylesheet" href="/context-assets/protocol-map.css?v=12">'
          '<script defer src="/map-focus.js?v=26"></script>'
          '<script defer src="/context-assets/protocol-map.js?v=38"></script>'
          '<link rel="stylesheet" href="/ask-typography.css?v=2">'
          '<link rel="stylesheet" href="/ask-mobile.css?v=11">')


def decision_outcome_layout(body, research=False):
    """Add source browsing and decision paging only to this website's UI.

    Source services, stored labels, original matching and APIs remain intact.
    Require the expected UI hooks instead of silently serving a partial filter.
    """
    if b'id="rag-dashboard"' not in body:
        return body
    extension = (SITE / 'decision-outcomes.js').read_bytes()
    if research:
        extension += (SITE / 'research-corpus.js').read_bytes() + (SITE / 'resident-decisions.js').read_bytes()
    adapted_scripts = 0

    def adapt(match):
        nonlocal adapted_scripts
        script = match.group(1)
        if b'function renderPicker(items)' not in script:
            return match.group(0)
        adapted_scripts += 1
        hooks = [
            (b'  function renderPicker(items){', extension + b'  function renderPicker(items){'),
            (b'renderPicker(sets[state.view]);', b'renderDecisionPicker(sets.records);'),
            (b"    const viewId=event?.record_kind==='reported_prior_event'?'event:'+event.id:'record:'+e.id;",
             b"    const viewId=sourceViewId(e.id,event);"),
            (b'b.dataset.episodeId=eid;b.setAttribute(',
             b'b.dataset.episodeId=eid;b.dataset.sourceViewId=sourceViewId(eid,event);b.setAttribute('),
            (b'  function sourceButton(eid,event){',
             b"  function sourceViewId(id,event){return event?.context_only?'':event?.record_kind==='reported_prior_event'?'event:'+event.id:'record:'+id;}\n"
             b'  function sourceButton(eid,event){'),
        ]
        for old, new in hooks:
            if script.count(old) != 1:
                raise ValueError('Decision outcome UI hook changed')
            script = script.replace(old, new, 1)
        # Replace only the old view-tab row, preserving the rest of the source
        # context renderer, including its counts and date-filter controls.
        script, count = re.subn(rb"    const modes=\$\('narrative-modes'\);[^\n]+", b'    renderDecisionOutcomes();', script)
        if count != 1:
            raise ValueError('Decision outcome tab hook changed')
        # Document dates are independent of the topic-filtered decision list.
        script, count = re.subn(rb"    const filters=el\('details',null,'nMore'\);[^\n]+", b'    renderSourceDocuments();', script)
        if count != 1:
            raise ValueError('Source document date hook changed')
        if research:
            # Admit registered source collections without fabricating reviewed
            # episodes, and expose the corpus in the existing controls only.
            temporal = (SITE.parent.parent / 'municipal_intelligence_refresh/archive/temporal.js').read_bytes()
            hooks=[
                (b'e.subject,e.summary,e.date,e.procedural_label,...e.claim_ids',
                 b'e.subject,e.summary,e.date,e.procedural_label,e.decision_type?.label_he,e.decision_subject?.label_he,...e.claim_ids',1),
                ("box.append(el('p',`${formatDate(event.date)} · ${prior?'שלב קודם המדווח בפרוטוקול מאוחר':e.procedural_label}`,'nDate'));".encode(),
                 "box.append(el('p',[formatDate(event.date),prior?'שלב קודם המדווח בפרוטוקול מאוחר':additionalVoteLabel(e),!prior&&e.decision_type?.label_he].filter(Boolean).join(' · '),'nDate'));".encode(),1),
                (b'function choose(kind,id){const item=itemFor(kind,id);if(!item||item.municipality_id!==state.city)return;',
                 b"function choose(kind,id,single=false){const item=itemFor(kind,id);if(!item||item.municipality_id!==state.city)return;singleDecisionId=single?id:'';",1),
                (b"const b=button('',()=>choose(kind,item.id),'nStoryChoice');b.dataset.itemKind=kind;",
                 b"const b=button('',()=>chooseDecisionCard(b,kind,item.id),'nStoryChoice');b.dataset.itemKind=kind;",1),
                (b'    if(state.selected.id)fields[state.selected.kind]=state.selected.id;',
                 b"    if(singleDecisionView())fields.timeline='single';else singleDecisionId='';\n    if(state.selected.id)fields[state.selected.kind]=state.selected.id;",1),
                (b'    const contains=new Set(ids),out=[];', b'    if(ids.length===1){const scope=residentScope(ids);if(scope)return [scope];}\n    const contains=new Set(ids),out=[];',1),
                (b'    const scope=choices.find(s=>s.key===state.scope)||preferred;',
                 "    const resident=residentSelection(selectedItem);\n"
                 "    const onlySelected=singleDecisionView()?{...(resident||own),ids:own.ids,label:'ההחלטה שנבחרה',limits:''}:null;\n"
                 "    if(onlySelected||resident)choices=[onlySelected||resident];\n"
                 "    const scope=onlySelected||resident||choices.find(s=>s.key===state.scope)||preferred;".encode(),1),
                (b'    shown=[...shown].sort(', b'    if(!scope.resident)shown=[...shown].sort(',1),
                (b"const b=button('',()=>activateTimeline(position),'nTimelineEvent');",b'const b=decisionTimelineCard(scope,shown.length,position);',1),
                (b'chapter.append(b);timelineEntries.push({event,node:b});',
                 b'if(scope.resident)residentCard(b,scope,position,shown.length);'
                 b'chapter.append(b);timelineEntries.push({event,node:b});',1),
                (b'readingMode(true);selectEvent(event,false);setPanel',
                 b'readingMode(true);selectEvent(event,false);syncDecisionSelection(event);setPanel',1),
                (b'  function related(ids){',b'  function related(ids){if(activeTimelineScope?.resident){residentRelated(activeTimelineScope);return;}',1),
                (b'if(item){const expanded=itemIds(state.selected.kind,item)',b'if(item&&residentSelection(item)){renderRecord(residentSelection(item).item);}else if(item){const expanded=itemIds(state.selected.kind,item)',1),
                (b'renderTree();if(state.focus)activateTimeline',b'renderTree();if(activeTimelineScope?.resident||state.focus)activateTimeline',1),
                (b'  const formatDate=date=>date?new Date', temporal + b'  const formatDate=date=>/^\\d{4}$/.test(date||\'\')?date:/^\\d{4}-\\d{2}$/.test(date||\'\')?date:date?new Date', 1),
                (b'    history.replaceState(null,\'\',url);\n  }\n  function focusAnswer',
                 b'    clearForeignCitizenQuestion(url);\n    history.replaceState(null,\'\',url);\n  }\n  function focusAnswer', 1),
                (b'const inDates=e=>(!state.from||e.date>=state.from)&&(!state.to||e.date<=state.to);', b'const inDates=e=>researchInDates(e.date,state.from,state.to);', 1),
                (b'(!documentFilters.from || e.date >= documentFilters.from) &&\n      (!documentFilters.to || e.date <= documentFilters.to)', b'researchInDates(e.date, documentFilters.from, documentFilters.to)', 1),
                # Reviewed forms/notices may have no issue date. Adapt only
                # research rendering; retain nulls in the semantic payload.
                (b'a.date.localeCompare(b.date)', b'researchCompareDates(a.date,b.date)', 3),
                (b'episodes.get(a.episode_id).date.localeCompare(episodes.get(b.episode_id).date)', b'researchCompareDates(episodes.get(a.episode_id).date,episodes.get(b.episode_id).date)', 1),
                (b'b[1][0].date.localeCompare(a[1][0].date)', b'researchCompareDates(b[1][0].date,a[1][0].date)', 1),
                (b'b.item.date.localeCompare(a.item.date)', b'researchCompareDates(b.item.date,a.item.date)', 1),
                (b'm.archive_count||data.episodes.some(e=>e.municipality_id===m.id)',b'm.source_count||m.archive_count||data.episodes.some(e=>e.municipality_id===m.id)',2),
                (b'!rs.length&&!m.archive_count',b'!rs.length&&!m.archive_count&&!m.source_count',1),
                ('rs.length?`${rs.length} רישומים · ${new Set(rs.map(e=>e.document_id)).size} מסמכים`:`${m.archive_count} קטעי ארכיון שטרם נבדקו`'.encode(),
                 'm.source_count?`${m.source_count} מסמכי מקור במאגר · ${rs.length} רישומים שנבדקו`:(rs.length?`${rs.length} רישומים · ${new Set(rs.map(e=>e.document_id)).size} מסמכים`:`${m.archive_count} קטעי ארכיון שטרם נבדקו`)'.encode(),1),
                (b'placeRows:result.place_results||[],error:false',b'placeRows:result.place_results||[],corpusRows:result.corpus_results||[],corpusTotal:result.corpus_total||0,error:false',1),
            ]
            for old,new,expected in hooks:
                if script.count(old)!=expected:raise ValueError('Research corpus UI hook changed')
                script=script.replace(old,new)
        return b'<script>' + script + b'</script>'

    result = re.sub(rb'<script>(.*?)</script>', adapt, body, flags=re.S)
    if adapted_scripts != 1:
        raise ValueError('Decision outcome renderer not found')
    return result


def research_question_answers(collection):
    guidance = citizen_semantics.guidance(collection)
    answers = resident_decisions.answer_overlay(question_priority.answers(collection, guidance), collection, guidance)
    return resident_overview.answers(civic.answers(answers, collection, guidance), collection, guidance)


def research_json(value):
    return json.dumps(research_identity.project(value), ensure_ascii=False).encode()


class WebsiteServer(ThreadingHTTPServer):
    # Hold one full visitor burst while the server accepts the connections.
    request_queue_size = 128


class Handler(SimpleHTTPRequestHandler):
    frozen_resources = {}
    frozen_map_data = None

    @classmethod
    def prepare_frozen_preview(cls):
        presentation = research_identity.project(cls.presentation({'progress_preview': '1'}))
        collection = context_mode.collection()
        guidance = question_priority.guidance(citizen_semantics.guidance(collection))
        answers = research_question_answers(collection)
        # This mode serves a fixed release whose code and data are verified at startup.
        cls.frozen_resources = {
            '/api/presentation': json.dumps(presentation, ensure_ascii=False).encode(),
            '/citizen-guidance.json': research_json(guidance),
            '/question-answers.json': research_json(answers),
        }
        cls.frozen_map_data = presentation
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE), **kwargs)

    def local_hosts(self):
        port = self.server.server_port
        return {f'127.0.0.1:{port}', f'localhost:{port}'}

    def do_POST(self):
        # A lookup candidate can be cached by this local UI, but this endpoint
        # cannot validate a source match or change the reviewed source DB.
        hosts = self.local_hosts()
        if self.headers.get('Host') not in hosts or self.headers.get('Origin') not in {f'http://{host}' for host in hosts}:
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path not in {'/context-api/geo-lookup','/context-api/ask','/context-api/search-suggestions'}:
            return self.send_error(404)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=100000 or self.headers.get('Content-Type','').split(';')[0]!='application/json':
                return self.send_error(400)
            data=json.loads(self.rfile.read(size))
            if path != '/context-api/geo-lookup':
                if not isinstance(data,dict):
                    return self.send_error(400,'Invalid search')
                query, city, record = (data.get(k,'') for k in ('query','municipality','record'))
                if not all(isinstance(v,str) for v in (query,city,record)) or not 1 <= len(query.strip()) <= 500 or max(len(city),len(record)) > 200:
                    return self.send_error(400,'Invalid search')
                city = research_identity.params({'municipality':city})['municipality']
                if path == '/context-api/ask':
                    return self.send_answer(query.strip(), city, record)
                else:
                    hits, warnings = search_index.retrieve(query.strip(),city)
                    value = {'results':hits,'warnings':warnings}
                return self.send_context(value)
            return self.send_context(geo_cache.save_govmap(data['query'],data.get('municipality',''),data['data']))
        except (KeyError,ValueError,TypeError):
            return self.send_error(400,'Invalid local request')
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError,sqlite3.Error):
            return self.send_error(503,'Local source search unavailable')

    def send_answer(self, query, city, record):
        if not answer_timing.ENABLED:
            return self.send_context(local_answers.ask(query, city, record))
        with answer_timing.request(self.log_message) as trace:
            answer = local_answers.ask(query, city, record)
            trace['status'] = answer.get('status', 'unknown')
            self.send_context(answer, timing_id=trace['id'])

    def menu_edition(self):
        try:
            body, tag = prepared_menu.snapshot()
        except (OSError, ValueError, KeyError):
            return self.send_error(503, 'Reviewed menu unavailable')
        unchanged = self.headers.get('If-None-Match') == tag
        self.send_response(304 if unchanged else 200)
        self.send_header('ETag', tag)
        self.send_header('Cache-Control', 'no-cache')
        if not unchanged:
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if not unchanged and self.command != 'HEAD':
            self.wfile.write(body)

    def do_HEAD(self):
        if urlsplit(self.path).path == '/progress-timeline/reviewed.json':
            return self.do_GET()
        return super().do_HEAD()

    def do_GET(self):
        if self.headers.get('Host') not in self.local_hosts():
            return self.send_error(403, 'Local website only')
        path = urlsplit(self.path).path
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        if path == '/progress-timeline/reviewed.json':
            return self.menu_edition()
        # Use the research view for every website entry, including old links
        # to the previous view. Internal requests still use the existing flag.
        page = WEBSITE_PAGE_ALIASES.get(path, path)
        # Katzrin's published decisions live in the research timeline collection.
        if page in {'/', '/municipalities/ask'} and not (query.keys() - {'research'}):
            self.send_response(302)
            self.send_header('Location', '/progress-timeline/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if page in {'/', '/municipalities/ask'}:
            public_query = research_identity.params({**query, 'research': '1'})
            if page != path or public_query != query:
                self.send_response(302)
                self.send_header('Location', page + '?' + urlencode(public_query))
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
        # Bookmarked evidence links work in a new tab, even without a page referrer.
        api = path.removeprefix('/municipalities') if path.startswith('/municipalities/api/') else path
        identifier = query.get('id','') if api=='/api/source' else unquote(api.rsplit('/',1)[-1]) if api.startswith('/api/ui/rag-dashboard/narratives/source/') else ''
        if identifier.startswith(progress_preview.PREFIX):
            try:
                file,mime=progress_preview.source_file(identifier,query.get('page'),raw=(query.get('raw')=='1' or api!='/api/source' and not query.get('page')))
                return self.send_context(file.read_bytes(),mime)
            except (ValueError,OSError,KeyError):
                return self.send_error(404,'Reviewed source unavailable')
        if path.startswith('/research-answer-source/'):
            try:
                identifier = unquote(path.rsplit('/', 1)[-1])
                if identifier.startswith('city-source-'):
                    file, mime = resident_overview.source_file(identifier, query.get('page'))
                    return self.send_context(file.read_bytes(), mime)
                provider = civic if identifier.startswith('civic-doc-') else resident_decisions if identifier.startswith('resident-doc-') else question_priority
                try:
                    file, mime = provider.source_file(identifier, query.get('page'))
                except KeyError:
                    file, mime = civic.recovered_page(identifier, query.get('page'))
                return self.send_context(file.read_bytes(), mime)
            except (KeyError, OSError, ValueError):
                return self.send_error(404, 'Reviewed research answer evidence unavailable')
        if path == '/question-source-format':
            try:
                return self.send_context(dict(kind=question_answers.archived_format(
                    progress_preview.PILOT,query.get('sha',''))))
            except (ValueError,sqlite3.Error):
                return self.send_error(404)
        if path == '/question-source-page':
            try:
                image = question_answers.archived_page(progress_preview.PILOT, query.get('sha', ''), query.get('page', ''))
                return self.send_context(image, 'image/png')
            except (KeyError, OSError, RuntimeError, ValueError, sqlite3.Error):
                return self.send_error(404, 'Reviewed source page unavailable')
        if path.startswith('/question-answer-source/'):
            try:
                file, mime = question_answers.source_file(unquote(path.rsplit('/', 1)[-1]), query.get('page'))
                return self.send_context(file.read_bytes(), mime)
            except (KeyError, OSError, ValueError):
                return self.send_error(404, 'Reviewed answer evidence unavailable')
        if self.research_request(query):
            # Existing components request the same resources in both modes.
            # Select semantic content per request, never through shared state.
            try:
                if path in {'/citizen-guidance.json', '/question-answers.json'} and path in self.frozen_resources:
                    return self.send_context(self.frozen_resources[path])
                if path == '/citizen-guidance.json':
                    return self.send_context(question_priority.guidance(citizen_semantics.guidance(context_mode.collection())))
                if path == '/question-answers.json':
                    return self.send_context(research_question_answers(context_mode.collection()))
                api = path[len('/municipalities'):] if path.startswith('/municipalities/api/') else path
                if api == '/api/source' and query.get('id', '').startswith('citizen-source:'):
                    file, mime = citizen_semantics.source_file(query['id'], query.get('page'), query.get('raw') == '1')
                    return self.send_context(file.read_bytes(), mime)
                if api.startswith('/api/ui/rag-dashboard/narratives/source/'):
                    identifier = unquote(api.rsplit('/', 1)[-1])
                    if identifier.startswith('citizen-source:'):
                        file, mime = citizen_semantics.source_file(identifier, query.get('page'), raw=not query.get('page'))
                        return self.send_context(file.read_bytes(), mime)
                if api == '/api/search':
                    query = research_identity.params(query)
                    original = json.loads(context_mode.fetch(context_mode.RESEARCH_PORT, '/api/search?' + urlencode(query)))
                    return self.send_context(corpus_api.enrich_search(citizen_semantics.search(original, query, research_identity.project(context_mode.collection())),query))
            except (OSError, ValueError, KeyError):
                return self.send_error(502, 'Reviewed citizen research unavailable')
        if path.rstrip('/') in {'/contextual-research', '/contextual-research/ask'}:
            destination = context_mode.mode_route({**query, 'enabled': '1'})['href']
            self.send_response(302)
            self.send_header('Location', destination)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if path in {'/context-assets/protocol-map.js', '/context-assets/protocol-map.css'}:
            file = CONTEXT_ASSETS / path.rsplit('/', 1)[-1]
            return self.send_context(file.read_bytes(), 'text/javascript; charset=utf-8' if file.suffix == '.js' else 'text/css; charset=utf-8')
        if path.startswith('/context-api/'):
            return self.context_api(path)
        section = path.split('/')[1]
        if section in SERVICES:
            target = self.path[len(section) + 1:] or '/'
            if section == 'municipalities' and query.get('research') == '1' and path.endswith('/ask'):
                section = 'contextual-research'
            elif section == 'municipalities' and target.startswith('/api/'):
                referrer = urlsplit(self.headers.get('Referer', ''))
                if self.research_request(query):
                    if target.split('?', 1)[0] == '/api/presentation':
                        return self.send_presentation(query)
                    section = 'contextual-research'
                    if target.startswith('/api/ui/rag-dashboard/narratives/source/') and not unquote(target.split('?', 1)[0].rsplit('/', 1)[-1]).startswith('research-source:'):
                        section = 'municipalities'
            return self.forward(section, target)

        # The original research UI uses a few root-relative URLs. Its document
        # referrer selects the service; this also keeps simultaneous tabs apart.
        if path.startswith('/api/'):
            referrer = urlsplit(self.headers.get('Referer', ''))
            section = referrer.path.split('/')[1] if referrer.path else ''
            if referrer.netloc != self.headers.get('Host') or section not in SERVICES:
                return self.send_error(404, 'Open this link from its website page')
            if self.research_request(query):
                if path == '/api/presentation':
                    try:
                        return self.send_presentation(query)
                    except (OSError, ValueError, KeyError):
                        return self.send_error(502, 'Saved research unavailable')
                section = 'contextual-research'
                if path.startswith('/api/ui/rag-dashboard/narratives/source/') and not unquote(path.rsplit('/', 1)[-1]).startswith('research-source:'):
                    section = 'municipalities'
            return self.forward(section, self.path)
        return super().do_GET()

    def progress_map_request(self,query):
        ref=urlsplit(self.headers.get('Referer',''))
        return query.get('progress_preview')=='1' or (ref.netloc==self.headers.get('Host') and ref.path=='/municipalities/ask' and parse_qs(ref.query).get('progress_preview')==['1'])

    def send_presentation(self, query):
        if query.get('progress_preview') == '1' and '/api/presentation' in self.frozen_resources:
            return self.send_context(self.frozen_resources['/api/presentation'])
        return self.send_context(self.presentation(query))

    @staticmethod
    def presentation(query):
        collection=context_mode.collection()
        if query.get('progress_preview')=='1':
            collection = progress_preview.project(collection)
        return question_subjects.apply_subjects(collection)

    def research_request(self, query):
        if 'research' in query:
            return query['research'] == '1'
        ref = urlsplit(self.headers.get('Referer', ''))
        return (ref.netloc == self.headers.get('Host')
                and parse_qs(ref.query).get('research') == ['1'])

    def send_context(self, body, kind='application/json; charset=utf-8', *, timing_id=None):
        if not isinstance(body, bytes):
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            if self.research_request(query):
                body = research_identity.project(body)
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if timing_id is not None:
            self.send_header('X-Municipal-Timing-Id', timing_id)
        self.end_headers()
        self.wfile.write(body)

    def context_api(self, path):
        q = {key: values[0] for key, values in parse_qs(urlsplit(self.path).query).items()}
        if self.research_request(q) and path in {'/context-api/places', '/context-api/place', '/context-api/context'}:
            q = research_identity.params(q)
        try:
            if path.startswith('/context-api/corpus-source/') and self.research_request(q):
                file, mime, fingerprint = corpus_api.source(unquote(path.rsplit('/',1)[-1]),
                    live=q.get('live')=='1', municipality=q.get('municipality',''))
                if (mime.split(';')[0]=='text/plain' and q.get('raw')!='1' and
                        'text/html' in self.headers.get('Accept','')):
                    from deployment.macos.reader_sources import ReaderSources, POLICY
                    params = {k:q[k] for k in ('live','municipality','research') if k in q}
                    body = ReaderSources(None,{}).document(path+'?'+urlencode(params),fingerprint,file.read_bytes())
                    self.send_response(200)
                    self.send_header('Content-Type','text/html; charset=utf-8')
                    self.send_header('Content-Security-Policy',POLICY)
                    self.send_header('Content-Length',str(len(body)))
                    self.send_header('Cache-Control','no-store')
                    self.end_headers()
                    self.wfile.write(body)
                    return
                # Saved web pages are source text, never executable site HTML.
                if mime == 'text/html':mime = 'text/plain; charset=utf-8'
                self.send_response(200);self.send_header('Content-Type',mime)
                self.send_header('Content-Length',str(file.stat().st_size))
                self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store')
                self.send_header('ETag','"'+fingerprint+'"');self.end_headers()
                with file.open('rb') as stream:
                    for block in iter(lambda:stream.read(1024*1024),b''):self.wfile.write(block)
                return
            elif path == '/context-api/corpus' and self.research_request(q):
                value = corpus_api.search(q, live=q.get('live')=='1')
            elif path == '/context-api/municipality-document-counts' and self.research_request(q):
                try:
                    value = corpus_api.municipality_document_counts(q.get('municipality', ''))
                except sqlite3.Error:
                    return self.send_error(503, 'Municipal document counts unavailable')
            elif path == '/context-api/intelligence' and self.research_request(q):
                value = {'cards':corpus_api.cards(),'corpus':corpus_api.stats(),
                         'connections':corpus_api.accepted_connections(q.get('municipality',''))}
            elif path == '/context-api/map-config':
                value = map_config.browser_config()
            elif path == '/context-api/resident-geography' and self.research_request(q) and self.progress_map_request(q):
                value = progress_preview.resident_geography(q.get('municipality',''))
            elif path == '/context-api/map-center':
                value = map_config.itm_center(q)
            elif path == '/context-api/map-object':
                value = map_objects.lookup(q, capture=getattr(self.server, "archive_capture", None))
            elif path == '/context-api/map-circle-points':
                value = map_objects.circle_points(q, capture=getattr(self.server, "archive_capture", None))
            elif path == '/context-api/geo-search':
                value = geo_cache.search_plan(q.get('q',''),q.get('municipality',''))
            elif path == '/context-api/geo-status':
                value = geo_cache.summary()
            elif path == '/context-api/mode-route':
                value = context_mode.mode_route(q)
            elif path == '/context-api/places':
                value = context_store.search_places(q.get('q', ''), q.get('municipality', ''))
                if self.research_request(q):
                    data = research_identity.project(context_mode.collection())
                    value = citizen_semantics.search_places(value, q.get('q', ''), q.get('municipality', ''), data)
                    value = decision_geography.search(value, q.get('q', ''), q.get('municipality', ''), data)
                value['places'] = [geo_cache.decorate_place(p) for p in value['places']]
            elif path == '/context-api/place':
                value = None
                if self.research_request(q):
                    if q['id'].startswith('preview-plan:') and self.progress_map_request(q):
                        data=research_identity.project(self.presentation({'progress_preview':'1'}))
                        return self.send_context(progress_preview.place_for(q['id'].split(':',1)[1], data))
                    data = research_identity.project(context_mode.collection())
                    if q['id'].startswith('decision-map:'):
                        value = decision_geography.place(q['id'], data)
                    else:
                        value = citizen_semantics.place_detail(q['id'], data)
                value = geo_cache.decorate_place(value if value is not None else context_store.place_detail(q['id'], q.get('section', 'contextual-research')))
            elif path == '/context-api/context':
                if self.research_request(q):
                    preview=self.progress_map_request(q)
                    if preview and self.frozen_map_data is not None:
                        data = deepcopy(self.frozen_map_data)
                    else:
                        data = research_identity.project(self.presentation({'progress_preview':'1'}) if preview else context_mode.collection())
                    city_overview = decision_geography.overview(q.get('municipality',''))
                    if preview and not city_overview:
                        city_overview = progress_preview.city_overview(q.get('municipality',''))
                    selected = decision_geography.selection(q, data, city_overview)
                    value = citizen_semantics.map_context(context_store.context(selected), selected, data, context_store)
                    value = corpus_api.decorate_context(value,q.get('municipality',''))
                    value = decision_geography.context(value, q, data, city_overview)
                    if preview: value=progress_preview.map_context(value,data)
                else:
                    value = context_store.context(q)
                value = geo_cache.decorate_context(value)
            elif path == '/context-api/archive':
                value = (corpus_api.archive(q.get('q',''),q.get('municipality',''),int(q.get('offset','0')))
                         if self.research_request(q) else
                         context_store.archive_search(q.get('q', ''), q.get('municipality', ''), offset=int(q.get('offset', '0'))))
            elif path.startswith('/context-api/archive-source/'):
                file = context_store.archive_source(unquote(path.rsplit('/', 1)[-1]))
                return self.send_context(file.read_bytes(), 'application/pdf')
            else:
                return self.send_error(404)
            return self.send_context(value)
        except (KeyError, ValueError, OSError):
            return self.send_error(404, 'Requested source or context unavailable')
        except sqlite3.Error:
            return self.send_error(503, 'Local document database unavailable')

    def forward(self, section, target):
        connection = HTTPConnection('127.0.0.1', SERVICES[section], timeout=30)
        try:
            connection.request('GET', target)
            response = connection.getresponse()
            body = response.read()
            content_type = response.getheader('Content-Type', 'application/octet-stream')
            layout_page = response.status == 200 and content_type.startswith('text/html')
            if layout_page:
                # Add this site's presentation and independent source filters
                # to the rendered page. Source files and collection stay intact.
                body = body.replace(b'</head>', LAYOUT.encode() + b'</head>', 1)
                options={k:v[0] for k,v in parse_qs(urlsplit(self.path).query).items()}
                body = decision_outcome_layout(body, self.research_request(options))
                if options.get('progress_preview')=='1' and urlsplit(self.path).path=='/municipalities/ask':
                    # This preview uses the optional indexed-question search controls.
                    body=body.replace(b'/ask-layout.js?v=77', b'/ask-layout.js?v=81', 1)
                    fetch=b"fetch('/api/presentation')"
                    if body.count(fetch)!=1: raise ValueError('Preview collection hook changed')
                    body=body.replace(fetch,b"fetch('/api/presentation?research=1&progress_preview=1')",1)
            self.send_response(response.status)
            for name in ['Content-Type', 'Content-Security-Policy', 'X-Content-Type-Options', 'Content-Disposition']:
                if response.getheader(name):
                    value = response.getheader(name)
                    if name == 'Content-Security-Policy' and layout_page:
                        # The original narrative page has no embedded map.
                        # Allow the local SDK host and official GovMap frame;
                        # keep its script and other policies intact.
                        directives = [part.strip() for part in value.split(';') if part.strip()]
                        directives = [part for part in directives if part.split()[0] != 'frame-src']
                        # User-selected addresses may use GovMap's public
                        # lookup for navigation. Limit that access to its one
                        # search endpoint; no geographic results are stored.
                        lookup = 'https://www.govmap.gov.il/api/search-service/autocomplete'
                        connections = next((part for part in directives if part.split()[0] == 'connect-src'), None)
                        if connections:
                            directives[directives.index(connections)] = connections + ' ' + lookup
                        else:
                            directives.append("connect-src 'self' " + lookup)
                        value = '; '.join(directives + ["frame-src 'self' https://www.govmap.gov.il"])
                    self.send_header(name, value)
            location = response.getheader('Location')
            if location:
                self.send_header('Location', '/' + section + location if location.startswith('/') else location)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
        except ValueError:
            self.send_error(502, 'The decision layout needs an update')
        except (OSError, TimeoutError):
            self.send_error(502, 'The original page is temporarily unavailable')
        finally:
            connection.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Serve the local municipal website.')
    parser.add_argument('--port', type=int, default=8769)
    parser.add_argument('--archive-release', type=Path, help='Verified package for the private reviewed-origin comparison')
    parser.add_argument('--prepare-catalog', type=int, metavar='STARTUP_TIMEOUT')
    parser.add_argument('--frozen-preview', action='store_true',
                        help='Prepare reviewed preview data once for a fixed release')
    args = parser.parse_args()
    if args.prepare_catalog:
        from municipal_intelligence_refresh.snapshot_catalog import startup_deadline
        with startup_deadline(args.prepare_catalog):
            search_index.snapshot()
    if args.frozen_preview:
        Handler.prepare_frozen_preview()
    geo_cache.initialize()
    # Purge expiring Google coordinates even when no browser requests arrive.
    import threading
    def expire_geo_coordinates():
        import time
        while True:
            time.sleep(60)
            geo_cache.purge_expired()
    threading.Thread(target=expire_geo_coordinates,daemon=True).start()
    server = WebsiteServer(('127.0.0.1', args.port), Handler)
    if args.archive_release:
        from deployment.macos import archive_capture
        server.archive_capture = archive_capture.load(args.archive_release / 'site')
    print(f'Municipal website: http://127.0.0.1:{server.server_port}/', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
