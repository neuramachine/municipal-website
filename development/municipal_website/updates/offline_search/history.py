"""Open the same approved Reader as the managed Mac, in a disposable offline process.

The Updates simulation is a second, narrower grant. Its existence never makes a
preview-only document or a changed website field eligible for the old Reader.
"""
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
import os
import json
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlsplit

from inputs import CITY, check, digest, read, ro, sha, stamp
import archive_pages
import content_inventory as inventory
import content_editions as editions
import gateway
import local_answers as llm
import local_rag
import official_web
import published_reading
import retrieval_vectors


@contextmanager
def open_reader(search, directory, export, archive_pins=None):
    """Single-use CLI. No HTTP listener. Never use the shared writable caches."""
    import resident_server
    check(export.manifest["edition"] == search.edition["edition"], "Different export edition")
    with TemporaryDirectory(dir=directory) as tmp:
        cache = Path(tmp)
        config = local_rag.weekly/'config.json'
        config_stamp = stamp(config)
        with redirect_stdout(sys.stderr):
            root, manifest = local_rag.development_data()
        check(manifest['reader_only'] and stamp(config) == config_stamp, 'Reader changed')
        archive_state = local_rag.state
        if archive_pins is not None:
            dirs = {Path(k).parent for k in archive_pins}
            check(len(dirs)==1 and len(archive_pins)==2, 'Expected a pinned archive pair')
            archive_state = dirs.pop()
        archive = archive_pages.copy_for_comparison(root, archive_state, cache)
        if archive_pins is not None:
            check({str(archive_state/p.name):archive[p.suffix] for p in cache.iterdir()}==archive_pins,
                  'Changed archive keys or semantic vectors')
        check('.sqlite3' in archive, 'Missing edition-bound archive')
        settings = dict(MUNICIPAL_SEARCH_STATE=str(cache),
                        MUNICIPAL_RESEARCH_INDEX=str(root/'research.sqlite3'),
                        MUNICIPAL_REVIEWED_ENRICHMENT=str(root/'reviewed-search.sqlite3'))
        check(not any(os.getenv(k) for k in ('MUNICIPAL_WEB_DIGEST','MUNICIPAL_ANSWER_INDEX',
                  'MUNICIPAL_ANSWER_VERIFIER_API','MUNICIPAL_ANSWER_RECOVERY','MUNICIPAL_REVIEWED_QUESTIONS'))
              and not llm.SHARE_REQUESTS, 'Use an isolated Reader configuration')
        old = {k:os.getenv(k) for k in settings}
        original = resident_server.DATA
        try:
            os.environ.update(settings)
            resident_server.DATA = root
            with redirect_stdout(sys.stderr):
                app = resident_server.Edition()
                history = History(root, manifest, app, search, export)
            history.stats['archive'] = archive
            check(stamp(config) == config_stamp, 'Reader changed during loading')
            history.guard()
            yield history
        finally:
            resident_server.DATA = original
            for k,v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def compatible_panels(pins, cards, inventory_rows):
    """An export cannot widen the old grant, even if the new field looks plausible."""
    valid = {}
    for key, pin in pins.items():
        row = inventory_rows['panel:'+key]
        if key not in cards or row['revision'] != pin or not row['uses']['attributed']:
            continue
        title, fields, _ = cards[key]
        if [title, [[h,t] for _,h,t in fields]] == inventory.panel_card(row['payload']):
            valid[key] = row
    return valid


def unchanged(base, active, blocked):
    """Retire changes transitively, without suppressing an unchanged sibling."""
    gone = set(blocked)
    gone.update(k for k,v in base.items() if k not in active or active[k]['revision']!=v['revision'])
    while True:
        more = {k for k,v in base.items() if k not in gone and gone.intersection(v['dependencies'])}
        if not more:
            return base.keys()-gone
        gone.update(more)


def update_neighbors(rows, historical, blocks):
    """Map research navigation to eligible endpoints, never to a new evidence item."""
    neighbors = {}
    active = set()
    def claims(cards):
        return {k for card in cards if card.startswith('card:') and card in rows
                for k, rev in rows[card]['payload']['binding']['claims'].items()
                if k in blocks and blocks[k].revision == rev}
    for key,row in rows.items():
        if row['kind']!='update_link' or not row['uses']['index']:
            continue
        link = row['payload']
        versions = link['versions']
        if (set(row['dependencies']) != {link['prior'],*link['cards'],*link['outputs']} or
                versions.keys()!=set(row['dependencies']) or
                any(k not in rows or not rows[k]['uses']['index'] or rows[k]['revision']!=version
                    for k,version in versions.items())):
            continue
        prior = link['prior']
        left = claims(rows[prior]['dependencies'])
        if prior in historical:
            left.add(prior)
        right = claims(link['cards'])
        if not left or not right:
            continue
        active.add(key)
        for old in left:
            neighbors.setdefault(old,set()).update(right-{old})
        for new in right:
            neighbors.setdefault(new,set()).update(left-{new})
    return neighbors, active


def restricted_originals(citations, state, manifest):
    """An older archive copy cannot bypass a current private source restriction."""
    governed=set(state['bank'])
    for study in manifest.get('studies',()):
        governed.update(study.get('index_only',{}))
    return {doc for doc,h in citations.items() if h in governed and h not in state['model_access']}


class History:
    def __init__(self, root, manifest, app, search, export):
        self.export = export
        self.root, self.search = root, search
        self.snapshot = manifest['snapshot']
        index = self.index = app.catalog.research
        check(index.reader and index.city == CITY,
              'Wrong Reader archive')
        import content_rag
        check(index.settings['encoder']==content_rag.models()[retrieval_vectors.MODEL], 'Different encoder')
        parent = editions.parent_for(search.edition['parent'])
        resident = parent/'site/resident'
        release = read(parent/'release.json')
        web = local_rag.weekly/'state'/CITY
        files = {root.parents[1]/'release.json', parent/'release.json',
                 local_rag.weekly/'config.json', web/'current.json'}
        files.update(root.parent/k for k in manifest['files'] if k.startswith('resident/'))
        for name in ('timeline.json','geography.json','presentation.json','content.json','packing-parity.json',
                     'research.sqlite3','corpus.sqlite3','official-web.json'):
            path = resident/name
            check(not path.is_symlink() and sha(path)==release['files']['resident/'+name],
                  'Unverified Reader parent file '+name)
            files.add(path)
        self.watched = {p:stamp(p) for p in files}
        citations = dict(manifest['citations'])
        check(all(release['citations'].get(k)==v for k,v in citations.items()), 'Changed archive identity')
        index.web = app.catalog.web = official_web.WebIndex(web,index,citations)
        self.web = index.web.key
        check(self.web == read(web/'current.json')['active'], 'Stale web capture')
        companion = read(resident/'official-web.json')
        check({p['original_sha']:p['blocks'] for p in companion['pages'] if p['active']} ==
              {p['sha']:p['blocks'] for p in index.web.pages if p['active']} and
              set(companion['hidden'])==index.web.hidden, 'Different web visibility or text')
        self.server = SimpleNamespace(records=app.records,citations=citations,
                                      reader_sources=gateway.ReaderSources(root,citations))
        self.hidden = set(index.web.hidden)
        self.retired = {p['target'] for p in search.state['retirements']}
        self.retired_pages = {(doc, page) for r in search.state['retirements'] for h,page in r['retired']
                              for doc in [search.state['site']['source_copies'].get(h,h)]}
        self.hidden.update(restricted_originals(citations,search.state,export.manifest))
        self.retired_pages.update(search.withdrawn_pages)
        self.blocked_originals = self.retired_pages | search.held_pages
        index.web.hidden = frozenset(self.hidden)
        index.reader.sync()
        self.cards = index.context.readings.cards
        self.stats = dict(snapshot=self.snapshot, web=self.web, source_rows=len(index.rows)-index.split,
                          withheld_rows=len(index.withheld_ordinals), entities=index.split)
        self.bind(resident,release,parent)

    def bind(self, resident, release, parent):
        base = read(resident/'timeline.json')
        presentation = read(resident/'presentation.json')
        geo = read(resident/'geography.json')
        docs = inventory.catalogue(resident,base,release)
        versions = editions.preview.citation_versions(parent)
        old = inventory.website_rows(base,presentation,geo,versions,docs)
        inventory.validate_history(resident,old)
        pins = self.export.manifest['panels']
        held = self.export.manifest['held_panels']
        new = {}
        for r in self.export.db.execute("select * from entries where kind!='source'"):
            item = dict(r)
            for field in ('payload','dependencies','uses'):
                item[field] = json.loads(item[field])
            new[item.pop('key')] = item
        check({k[5:] for k,v in new.items() if v['kind']=='fact' and v['uses']['local_reviewed_quote']}
              == {k for k in self.search.blocks if not k.startswith('page/')}, 'Different reviewed facts')
        check({v['payload']['review'] for v in new.values() if v['kind']=='reading'
               and v['uses']['local_reviewed_quote']} == self.search.additions.keys(), 'Review grant mismatch')
        self.stats['export'] = self.export.manifest['index']
        self.active = self.export.reading
        # Membership is not evidence. The retained source ID, locator, body and
        # permissions must agree with the active inventory before any fallback.
        signed = {k:json.loads(v) for k,v in self.export.db.execute(
            "select id,payload from entries where kind='source' and json_extract(uses,'$.evidence')=1")}
        self.titles = {}
        with ro(self.root/'research.sqlite3') as db:
            for ident,title,text,details in db.execute("select id,title,body,details from items where kind='source'"):
                row = signed.pop(ident,None)
                check(row and row['locator']==json.loads(details), 'Different source or pages')
                if row['content']!=digest([title,text]):
                    # A catalogue title can be edited without changing what the file says.
                    # Require the same body, location and byte-level source identity.
                    active_title,body = self.export.db.execute(
                        "select title,body from items where kind='source' and id=?",(ident,)).fetchone()
                    check(body==text and digest([active_title,body])==row['content'],'Changed source text')
                    self.titles[row['locator']['doc']] = active_title
        check(not signed, 'Missing source rows')
        self.stats['export_counts'] = self.export.manifest['counts']
        old.update({k:v for k,v in new.items() if v['kind']=='panel'})
        blocked = {'document:'+d for d in self.hidden}
        blocked.update(k for k,v in old.items() if v['id'] in self.retired or
                       v['payload'].get('metadata',{}).get('awaiting_source_review'))
        # Appending an independently reviewed event changes an issue's links, not
        # its historical explanation. Recover the explanation only when its text
        # and the entire previous dependency set survive.
        for k,v in old.items():
            if (v['kind']=='issue' and k in new and v['origin']==new[k]['origin'] and
                    v['payload']['metadata']==new[k]['payload']['metadata'] and
                    set(v['dependencies'])<=set(new[k]['dependencies'])):
                old[k]=new[k]
        current = unchanged(old,new,blocked)
        self.panels = {k:v for k,v in compatible_panels(pins,self.cards,new).items() if 'panel:'+k in current}
        self.rows = {k:new[k] for k in sorted(current)
                     if new[k]['uses']['index'] and new[k]['uses']['attributed']}
        self.neighbors, active_links = update_neighbors(new,self.rows,self.search.blocks)
        self.stats['navigation'] = sorted(active_links)
        self.available = set(self.panels)
        active = self.active.index
        for key,fields in self.cards.items():
            if active.cards.get(key)==fields and key.split('~')[0] in self.rows:
                self.available.add(key)
        self.ordinals = {}
        for i,(kind,ident,meta) in enumerate(self.index.context.entities):
            key = kind+':'+ident
            item = self.rows.get(key)
            if not item:
                continue
            data = item['payload']
            if kind=='issue' and meta==data['metadata']:
                self.index.links[i] = data['links']
            if digest(meta)==digest(data.get('metadata')) and digest(self.index.links[i])==digest(data['links']):
                self.ordinals[i] = key
        for i in self.index.links.keys()-self.ordinals.keys():
            self.index.links[i] = []  # obsolete card vectors cannot promote an original
        # The retained research index may include a changed map explanation.
        # The old embedding must not locate or substantiate the replacement.
        self.unranked = set(self.rows)-set(self.ordinals.values())
        self.stats.update(current_rows=len(self.rows), bound_entities=len(self.ordinals),
                          approved_cards=len(self.cards), active_cards=len(self.available),
                          panels=len(self.panels), panel_fields=sum(len(self.cards[k][1]) for k in self.panels),
                          held_panels=len(held), by_kind={k:sum(x.startswith(k+':') for x in self.rows)
                          for k in sorted({v['kind'] for v in self.rows.values()})})
        self.guard()

    def guard(self):
        self.search.guard()
        check(self.index.web.key==self.web and all(not p.is_symlink() and stamp(p)==v
              for p,v in self.watched.items()), 'Reader or field dependencies changed; reopen the session')

    def blocked_citation(self,row):
        for part in (row,*row.get('sources',())):
            doc = part.get('ident',row.get('ident'))
            url = urlsplit(part.get('source') or part.get('href') or '')
            linked = gateway.CORPUS_SOURCE.fullmatch(url.path)
            if linked:
                if doc and doc != linked[1]:
                    return True
                doc = linked[1]
            if doc in self.hidden:
                return True
            pages = [part.get('page'),*part.get('pages',())]
            if url.fragment.startswith('page=') and url.fragment[5:].isdecimal():
                pages.append(int(url.fragment[5:]))
            if any((doc,n) in self.blocked_originals for n in pages):
                return True
        return False

    def approve(self, answer, query):
        # Check every original locator before the display filter can collapse a
        # multi-page citation to a single page.
        if any(map(self.blocked_citation,answer.get('results',()))):
            return dict(status='insufficient_evidence',statements=[],results=[])
        raw = answer.get('reading')
        if raw:
            card = raw.get('card')
            if card and card not in self.available:
                return dict(status='insufficient_evidence',statements=[],results=[])
            current = published_reading.approved_reading(self.active,CITY,raw,query=query)
            if not current or current != published_reading.approved_reading(self.root,CITY,raw,query=query):
                return dict(status='insufficient_evidence',statements=[],results=[])
        approved = gateway.Proxy.approved_results(self,answer,'/context-api/ask',query=query)
        if any(map(self.blocked_citation,approved.get('results',()))):
            return dict(status='insufficient_evidence',statements=[],results=[])
        return approved

    def bound_selection(self, context):
        """A client can name a registered field, never attach unrelated evidence to it."""
        key = context.get('card')
        if not key:
            return context
        if key not in self.available:
            return
        if context.get('record_pages'):
            context = self.active.index.restore_record_pages(context)
            if not context:
                return
        if key.startswith('event:'):
            return context if context.get('links')==self.active.index.event_pages.get(key) else None
        if not (context.get('records') or context.get('links')):
            return context
        card = self.panels.get(key) or self.rows.get(key.split('~')[0])
        if not card:
            return
        item=card['payload']
        meta=item.get('metadata',{})
        records=set(item.get('records',())) | set(meta.get('records',()))
        records.update((meta.get('menu') or {}).get('records',()))
        pairs={(d,n) for d,pages in item.get('links',()) for n in pages}
        for ident in records:
            if row:=self.rows.get('decision:'+ident):
                pairs.update((d,n) for d,pages in row['payload']['links'] for n in pages)
        if not set(context['records'])<=records or any(tuple(v) not in pairs for v in context.get('links',())):
            # The card remains readable, but its unbound client-supplied follow-up is not.
            return dict({k:v for k,v in context.items() if k not in ('records','links')},records=[])
        return context

    def legacy(self, query, scope, record='', context=None):
        if scope=='context' and not gateway.valid_context(context,self.server.records,self.server.citations):
            return
        if record and 'decision:'+record not in self.rows:
            return
        if context:
            context=self.bound_selection(context)
            if not context:
                return
            if any('decision:'+r not in self.rows for r in context.get('records',[])):
                return
        self.guard()
        result = llm.ask(query,CITY,record,scope=scope,selection=context)
        result = self.approve(result,query)
        self.guard()
        return result
