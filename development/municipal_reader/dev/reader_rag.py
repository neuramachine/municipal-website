"""Development-only adapter. No model, prompts, answer cache or private data in the site."""
from collections import defaultdict
from hashlib import file_digest
import json
import os
import re
import select
import socket
from time import monotonic

import answer_deadline
import gateway
import local_answers

BASE = '0c351dd01ed87e9c1b53cbc748cba10e6187ff3b'
ADAPTER = '65ff943858eae8ad0b30585344a3daf50485b23c1003ba73e55bda462cbe5c70'
WORKER = 'b7ea9352876ac0ed856f4af1765de7254ddce85cf2b90fc6b50718619443f7de'
INDEX = '4d3260e4b21d00f363aafa26857c487a41d63e4968ddd7313338c80f54c1cdb4'
HEX = re.compile('[a-f0-9]{64}')


def require(ok):
    if not ok:
        raise ValueError('Unverified Reader selection')


def empty(status):
    return dict(status=status, statements=[], results=[])


class Directory:
    """One immutable, municipal edition. Only provenance supplied by its publishers."""
    def __init__(self, server, edition, city):
        self.server, self.catalog, self.city = server, edition.catalog, city
        timeline = json.loads(server.resources['/progress-timeline/reviewed.json'])
        self.direct = defaultdict(set)
        self.related = defaultdict(set)
        self.public = {}
        projects = {'issue:'+x['id']:x for x in timeline['issues'] if x['city']==city}
        for key, row in projects.items():
            self.direct[key].add(key)
            self.public[key] = ('project:'+row['id'], row['title'])
        records = {}
        for e in timeline['events'].values():
            project, event = 'issue:'+e['issue'], 'event:'+e['id']
            if project not in projects:
                continue
            self.direct[event].add(event)
            self.public[event] = ('project:'+e['issue'], e['heading'])
            self.direct[project].add(event)
            self.related[event].add(project)
            if e.get('record') in server.records:
                record = e['record']
                decision = 'decision:'+record
                records[record] = project
                self.direct[decision].update((event, decision))
                self.direct[project].add(decision)
                self.related[decision].add(project)
                self.public[decision] = self.public[event] = ('record:'+record, e['heading'])
        for link in timeline['links']:
            src, dst = 'event:'+link['src'], 'event:'+link['dst']
            if src in self.direct and dst in self.direct and link.get('reason'):
                self.related[src].add(dst)
                self.related[dst].add(src)
        for q in timeline['menu_questions']:
            if q['city'] != city or q.get('detail',{}).get('awaiting_source_review'):
                continue
            key = q['kind']+':'+q['id']
            self.public[key] = (key, q['title'])
            self.direct[key].add(key)
            for record in q.get('records', []):
                if record in records:
                    self.related[key].update(self.direct['decision:'+record])
                    self.related['decision:'+record].add(key)
        for q in timeline['questions']:
            if not q.get('issue'):
                continue
            key, project = 'question:'+q['id'], 'issue:'+q['issue']
            if key in self.public and project in projects and q['city']==city:
                self.related[project].add(key)
                self.related[key].add(project)
                for n, part in enumerate(q.get('parts', []),1):
                    for event in part.get('refs', []):
                        if 'event:'+event in self.direct:
                            self.related['event:'+event].add('part:'+q['id']+'#'+str(n))
        for a in edition.collection.get('topic_graph',{}).get('assignments', []):
            if a['episode_id'] in records:
                for topic in a['topic_ids']:
                    self.direct['topic:'+topic].update(self.direct['decision:'+a['episode_id']])
        geo = edition.geography
        require(geo['city']==city)
        groups = geo.get('local_map',{}).get('drawing_groups',{})
        for record, places in geo.get('decision_places',{}).get('records',{}).items():
            if record not in records:
                continue
            for place in places:
                if any(place.get(f) for f in ('context_for','fallback','orientation_only')):
                    continue
                site = place.get('site_id')
                for value in {site, groups.get(site), place.get('object')} - {None, ''}:
                    self.direct['place:'+value].update(self.direct['decision:'+record])
        for q in geo.get('questions', []):
            key = 'map-question:'+q['id']
            if key in self.public:
                for feature in q.get('features', []):
                    if feature in geo['features']:
                        self.direct['place:'+feature].add(key)

    def verify_pages(self, pages):
        """Verify the original as a viewer target. No page text is read here.

        The worker separately authorizes each signed visual excerpt or reviewed
        finding. A viewer grant alone never permits extracting or quoting text.
        """
        grouped = defaultdict(set)
        for doc, page in pages:
            require(type(page) is int and page > 0)
            grouped[doc].add(page)
        for doc, numbers in grouped.items():
            path, mime, digest = self.catalog.source(doc)
            require(digest == self.server.citations[doc] and not path.is_symlink())
            with path.open('rb') as stream:
                require(file_digest(stream, 'sha256').hexdigest() == digest)
            if mime == 'application/pdf':
                import pymupdf
                with self.catalog.page_lock, pymupdf.open(path) as pdf:
                    require(max(numbers) <= len(pdf))
            else:
                require(numbers == {1})

    def resolve(self, data):
        """Preserve hard scope. A preference exists only on a city request."""
        city = dict(municipality=self.city, query=data['query'].strip(), scope='city')
        hard = data['scope'] != 'city'
        preference = data.get('prefer')
        require(data.get('rag') in ('selector','context') and data['municipality']==self.city)
        require('prefer' not in data or (not hard and data['rag']=='context' and preference))
        if not hard and not preference:
            return dict(resident=city)
        if data['scope']=='decision':
            preference = 'decision:'+data['record']
        if data['scope']=='context':
            preference = data['context']
        focus, pages, geographic = set(), [], False
        if isinstance(preference, str):
            require(preference in self.direct)
            focus.add(preference)
            geographic = preference.startswith('place:')
        else:
            selection = gateway.resolve_context(preference, self.server.records, self.server.citations)
            require(selection and not selection.get('contact') and selection.get('directory') in (None,'map'))
            if 'doc' in selection:
                pages = [[selection['doc'],selection['page']]]
            elif 'pages' in selection or selection.get('references') or not selection['records'] and 'links' in selection:
                pages = selection.get('pages') or selection.get('links',[])
                require(pages and not selection.get('record_pages'))
            elif selection.get('card'):
                focus.add(selection['card'])
            else:
                ids = selection['records']
                geographic = selection.get('directory')=='map' or bool(selection.get('map_panel'))
                if selection.get('focus') and not hard:
                    ids = [selection['focus']]
                focus.update('decision:'+ident for ident in ids)
            if pages:
                require(all(doc in self.server.citations for doc,page in pages))
                if hard:
                    value = dict(doc=pages[0][0], page=pages[0][1]) if len(pages)==1 else dict(links=pages)
                    return dict(resident=dict(city, scope='context', context=value))
        require((focus or pages) and focus <= self.direct.keys())
        keys = {k for entity in focus for k in self.direct[entity]}
        related = set() if hard else {v for k in keys|focus for v in self.related.get(k,())}-keys
        return dict(resident=city, navigation=dict(direct=sorted(keys),related=sorted(related),
                    pages=pages,only=hard,geographic=geographic))


def exchange(path, city, snapshot, data, end):
    folder = path.parent
    require(not folder.is_symlink() and folder.stat().st_uid==os.getuid() and not folder.stat().st_mode & 0o077)
    require(not path.is_symlink() and path.is_socket() and path.stat().st_uid==os.getuid())
    payload = json.dumps(dict(city=city,snapshot=snapshot,data=data,deadline=end),
                         ensure_ascii=False,allow_nan=False).encode()+b'\n'
    require(len(payload)<=65536)
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(answer_deadline.remaining())
        client.connect(str(path))
        client.sendall(payload)
        raw=bytearray()
        while not raw.endswith(b'\n'):
            client.settimeout(answer_deadline.remaining())
            block=client.recv(65536)
            if not block and monotonic()>=end-.01:
                raise TimeoutError()
            require(block and len(raw)+len(block)<=4_000_000)
            raw.extend(block)
    return json.loads(raw)


def approved(proxy, directory, identity, frame, result):
    """Admit a whole verified answer, retaining every role, condition and warning."""
    issued, reading = result['issued'], result['reading']
    status = issued['status']
    partial_private = (status=='insufficient_evidence' and issued.get('reason')=='private'
                       and issued.get('warnings') and issued['results'] and
                       all(row['kind']=='website' for row in issued['results']))
    if status!='answered' and not partial_private:
        require(not issued['results'] and not issued['statements'])
        return empty('needs_context' if issued.get('reason') in ('ambiguous','split') else 'insufficient_evidence')
    rows, claims = issued['results'], issued['statements']
    require(rows and len(rows)==len(claims)==len(reading['display']) and
            issued.get('current_status_verified') is not True)
    nav = frame.get('navigation')
    ctx = frame['resident'].get('context')
    limit = set()
    if ctx:
        limit = {tuple(p) for p in ctx['links']} if 'links' in ctx else {(ctx['doc'],ctx['page'])}
    roles = result['retrieval']['relation']
    require(len(roles)==(len(rows) if nav else 0))
    accepted, references = [], []
    for i, (row, claim, text) in enumerate(zip(rows, claims, reading['display'])):
        require(type(claim['reference']) is int and claim['reference']==i+1 and text and
                text in (claim['text'],row['title']+'\n'+claim['text']) and HEX.fullmatch(row['revision']))
        kind = row['kind']
        relation = roles[i] if nav else 'scoped' if limit else 'municipal'
        require(relation in ('selected','related','municipal','scoped'))
        if nav and nav['only']:
            require(relation=='selected' and row['ident'] in nav['direct'])
        item = dict(basis=kind, title=row['title'], text=text, relation=relation, links=[])
        if kind=='website':
            require(not limit and row['snapshot']==identity['snapshot'] and HEX.fullmatch(row['passage'])
                    and row['origin'] in ('historical_referenced','historical_unlinked','registered_relationship'))
            entry = directory.public.get(row['ident'])
            if entry and entry[1]==row['title'] and row['origin']!='historical_unlinked':
                item['key'] = entry[0]
        else:
            require(kind in ('document','research'))
            if kind=='document':
                require(row['sources'] and row['basis']=='reviewed' and claim.get('quote') and
                        claim['quote'] in text and row['sha']==directory.server.citations.get(row['ident']))
            else:
                require(row['index']==identity['index'] and HEX.fullmatch(row['fact_binding']) and
                        (row['sources'] or row.get('restricted_original') and not limit))
            for part in row['sources']:
                if kind=='document':
                    require(part['role']=='reviewed_quote' and part['review']==row['review']
                            and part['grant'] and part['image'] and HEX.fullmatch(part['text_digest']))
                doc, page = part['ident'], part['page']
                require(type(page) is int and page>0 and directory.server.citations.get(doc)==part['sha']
                        and (not limit or (doc,page) in limit))
                href = f'/context-api/corpus-source/{doc}#page={page}'
                # Rebuild only canonical local document links. Ask the managed
                # gateway to re-admit each locator, without running arithmetic.
                references.append(dict(ident=doc, page=page, title=row['title'], source=href))
                item['links'].append(len(references)-1)
        accepted.append(item)
    directory.verify_pages((row['ident'],row['page']) for row in references)
    checked = proxy.approved_results(dict(results=references), '/context-api/ask')['results']
    require(len(checked)==len(references))
    for item in accepted:
        item['links'] = [checked[i] for i in dict.fromkeys(item['links'])]
    return dict(status=status, catalog=accepted, results=[], statements=[],
                partial=bool(partial_private or reading.get('partial',False)),
                warnings=reading['warnings'],
                current_status_verified=False)


class Reader:
    def __init__(self, state, server, edition, snapshot):
        self.directory = Directory(server, edition, gateway.CITY)
        self.path = state/'mlx/reader.sock'
        self.snapshot = snapshot

    def dispatch(self, proxy, data, started):
        trace = {}
        value = self.answer(proxy, data, started, trace)
        if trace:
            steps = [dict(phase='catalog_lookup',ms=round(trace['resolve_ms'])),
                     dict(phase='retrieval',ms=round(trace['worker']['pre'])),
                     dict(phase='verification',ms=round(trace['worker']['post']+trace['verify_ms']))]
            for item in trace['usage']:
                steps.append(dict(phase='source_selection',ms=round(item['seconds']*1000),
                                  model='mlx:Qwen3-VL-8B-Instruct:'+ADAPTER,
                                  input=item['prompt_tokens'],output=item['generated']))
            proxy.diagnostic_steps = steps
        return 200, json.dumps(value, ensure_ascii=False).encode(), value['status']

    def answer(self, proxy, data, started, trace):
        with answer_deadline.budget(started):
            try:
                frame = self.directory.resolve(data)
                context = frame['resident'].get('context')
                if context:
                    self.directory.verify_pages(context['links'] if 'links' in context else [(context['doc'],context['page'])])
                elif frame.get('navigation',{}).get('pages'):
                    self.directory.verify_pages(frame['navigation']['pages'])
                ready = monotonic()
                if not local_answers._slot.acquire():
                    return empty('busy')
                try:
                    if getattr(proxy,'connection',None) and select.select([proxy.connection],[],[],0)[0]:
                        return empty('unavailable')
                    sent = monotonic()
                    packet = exchange(self.path, self.directory.city, self.snapshot, frame,
                                      started+answer_deadline.ANSWER_SECONDS)
                    received = monotonic()
                    identity, result = packet['identity'], packet['result']
                    require(identity['ready'] and identity['base']==BASE and identity['adapter']==ADAPTER
                            and identity['city']==self.directory.city and identity['snapshot']==self.snapshot
                            and identity['budget_s']==answer_deadline.ANSWER_SECONDS and identity['index']==INDEX
                            and identity['private'] and identity['code']==WORKER)
                    if not result['ok']:
                        return empty('timed_out' if result.get('error')=='timeout' else 'unavailable')
                    require(len(result['usage'])==int(result['diagnostics']['would_call'])<=1)

                    trace.update(identity=identity, usage=result['usage'], retrieval=result['retrieval'],
                                 worker=result['timings_ms'], resolve_ms=round((ready-started)*1000,2),
                                 queue_ms=round((sent-ready)*1000,2), verify_ms=0)
                    value = approved(proxy, self.directory, identity, frame, result)
                    trace['verify_ms'] = round((monotonic()-received)*1000,2)
                    answer_deadline.remaining()
                    return value
                finally:
                    local_answers._slot.release()
            except TimeoutError:
                return empty('timed_out')
            except (ValueError,KeyError,TypeError,IndexError,AttributeError,OSError,RuntimeError):
                return empty('unavailable')
