"""Edition-bound research retrieval. Only original passages can become evidence."""
from collections import defaultdict
from contextlib import closing
from enum import Enum, auto
from hashlib import file_digest
import json
import math
import os
import re
import sqlite3
from urllib.request import urlopen

import numpy as np

import answer_deadline
import answer_timing
import evidence_selection
import factual_answers
import retrieval_vectors
import source_passages as sp


class Resolution(Enum):
    DIRECT = auto()
    SEARCH = auto()
    ABSTAIN = auto()


def resolution(hits):
    """Adapt specialist results without treating every empty lookup as a miss."""
    if hits is None or (len(hits)==1 and hits[0]['unit']=='service_result' and hits[0].get('topic_only')):
        return Resolution.SEARCH
    if hits and all(h['unit'] in ('official_pdf','official_contact','official_tender',
                                  'official_service','official_excerpt','public_line') for h in hits):
        return Resolution.DIRECT
    # Conflicts ([]) and evidence-only cards must never invite generation.
    return Resolution.ABSTAIN


def signature(root, city):
    result = {'format': 1, 'city': city}
    for name in ('presentation.json','timeline.json','geography.json','corpus.sqlite3',
                 'source-text-cache.zip','official-sources.zip','packing-parity.json'):
        with (root / name).open('rb') as stream:
            result[name] = file_digest(stream,'sha256').hexdigest()
    return result


class ResearchIndex:
    """Immutable side index for full submissions. Suggestions use the regular routes."""

    strict_selection = True
    synthesis = os.getenv('MUNICIPAL_DECISION_SYNTHESIS') == '1'
    render_answer = staticmethod(factual_answers.answer)

    def __init__(self, path, root, city, catalog):
        self.uri = path.resolve().as_uri() + '?mode=ro&immutable=1'
        self.catalog, self.city = catalog, city
        self.links = defaultdict(list)
        self.rows = []
        self.documents = defaultdict(list)
        self.places, self.reports = {}, []
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            self.settings = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])
            if self.settings['signature'] != signature(root, city):
                raise ValueError('Stale research index')
            self.enrichment = None
            self.directory = None
            if sidecar := os.getenv('MUNICIPAL_REVIEWED_ENRICHMENT'):
                from reviewed_search import ReviewedSearch
                self.enrichment = ReviewedSearch(sidecar,db,self.settings)
                from municipal_directory import Directory
                self.directory = Directory(root,city,catalog)
                from municipal_tenders import Tenders
                self.tenders = Tenders(city,catalog,self.directory.municipality)
                from municipal_services import Services
                self.services = Services(city,catalog,self.directory.municipality)
                from reviewed_pdfs import ReviewedPDFs
                self.pdfs = ReviewedPDFs(city,self.directory.municipality)
            if fingerprint := os.getenv('MUNICIPAL_WEB_DIGEST'):
                from official_web import WebIndex
                if self.directory is None:
                    raise ValueError('Web evidence requires the reviewed edition')
                catalog.web = self.web = WebIndex(root, self, {}, package=fingerprint)
            entities = []
            self.context = None
            for kind, key, details in db.execute('SELECT kind, id, details FROM items ORDER BY rowid'):
                i = len(self.rows)
                data = json.loads(details)
                if kind == 'source':
                    doc = data['doc']
                    row = catalog.rows[doc]
                    if (row['sha256'] != data['sha'] or
                            row['retrieval_status'].startswith(('sealed', 'excluded'))):
                        raise ValueError('Stale source')
                    self.documents[doc].append(i)
                    self.rows.append(data)
                else:
                    self.links[i] = data['links']
                    self.rows.append(None)
                    # These are routing keys only. Never use an event summary as evidence.
                    meta = data.get('metadata', {})
                    if i!=len(entities):
                        raise ValueError('Research entity ordering')
                    entities.append((kind,key,meta))
                    if kind == 'issue' and meta.get('place'):
                        self.places[meta['id']] = meta['place']
                    elif kind == 'event' and meta.get('date_role') in (
                            'document_date', 'report_signed', 'publication_date'):
                        self.reports.append((meta, data['links']))
            self.split = len(self.links)
            if self.directory and self.directory.municipality:
                from research_context import Context
                self.context = Context(root,self,entities)
            self.versions = {doc: json.loads(meta).get('source_version') or {}
                             for doc, meta in db.execute('SELECT id,metadata FROM documents')}
            self.numbers = evidence_selection.number_index(db)
            # Include source titles even when the original export is a table of
            # opaque identifiers. Titles guide ranking only.
            self.headings={doc:sp.vocabulary(catalog.rows[doc]['title']) for doc in self.documents}
            chunks = db.execute('SELECT vectors FROM embeddings ORDER BY start')
            self.matrix = np.frombuffer(b''.join(v for v, in chunks), dtype='<f2').reshape(len(self.rows), -1).astype('f')
            if not np.isfinite(self.matrix).all() or not self.split or not self.documents:
                raise ValueError('Incomplete research index')

        self.public = None
        self.reader = None
        if self.context is not None:
            from public_search import PublicSearch
            self.public = PublicSearch(root,self)
            import archive_pages
            path = archive_pages.destination(catalog, self.settings['signature'])
            if path.is_file() and not path.is_symlink():
                from source_reader import Reader
                self.withheld_ordinals = archive_pages.withheld_ordinals(self)
                self.reader = Reader(root,self)
        self.answers = None
        if answer_path := os.getenv('MUNICIPAL_ANSWER_INDEX'):
            from answer_records import AnswerRecords
            if self.context is None:
                raise ValueError('Answer records require the reviewed resident edition')
            self.answers = AnswerRecords(answer_path, os.getenv('MUNICIPAL_ANSWER_SHA256'), self)

    def embed(self, query):
        return self.embed_many([query])[0]

    def embed_many(self, queries):
        # Never persist a query. Compare the installed encoder to the one that
        # built the offline matrix before mixing embedding spaces.
        with urlopen(retrieval_vectors.API + 'tags', timeout=answer_deadline.remaining(3)) as response:
            models = json.load(response)['models']
        if not any(m['name'] == retrieval_vectors.MODEL and m['digest'] == self.settings['encoder']
                   for m in models):
            raise ValueError('Wrong research encoder')
        return retrieval_vectors.Store._embed(queries)

    def scores(self, db, query, scope_words, *, vector=None):
        if vector is None:
            vector = self.embed(query)
        dense = self.matrix @ vector
        reader=getattr(self,'reader',None)
        if reader:
            reader.semantic.linked_scores(dense[:self.split],vector)
        scope = sp.vocabulary(' '.join(scope_words))
        lexical = np.zeros(len(self.rows))
        total = 0
        terms = {}
        for word in dict.fromkeys(sp.tokens(query)):
            # FTS detail=none cannot execute multi-token phrases for decimals.
            variants = {v for v in sp.forms(word) if v.isalnum()}
            if not variants:
                continue
            if len(word) < 2 or word in sp.QUESTION_WORDS or variants & scope:
                continue
            expr = ' OR '.join('"' + v + '"' for v in sorted(variants))
            ids = [i-1 for i, in db.execute('SELECT rowid FROM terms WHERE terms MATCH ?', (expr,))]
            weight = min(7, math.log(1 + len(self.rows)/max(1,len(ids))))
            if ids:
                if word.isdigit() and len(word) >= 3:
                    weight *= 2
                lexical[ids] += weight
                total += weight
                terms[word] = weight
        lexical /= total or 1
        # All source kinds compete before any shortlist. Duplicate questions or
        # multiple copies of the same citation cannot multiply their influence.
        scores = dense + .22 * lexical
        boosts = np.zeros(len(self.rows))
        hidden=getattr(getattr(self,'web',None),'hidden',())
        promoted=0
        for i in np.argsort(-scores[:self.split], kind='stable'):
            if not self.links[i] or any(d in hidden for d,_ in self.links[i]):
                continue
            if promoted>=32:
                break
            promoted+=1
            strength = max(0, scores[i] - .48) / math.sqrt(max(1,len(self.links[i])))
            for doc, pages in self.links[i]:
                for j in self.documents.get(doc, ()):
                    if pages and not set(pages).intersection(self.rows[j]['pages']):
                        continue
                    affinity = float(self.matrix[i] @ self.matrix[j])
                    boosts[j] = max(boosts[j], strength * max(0, affinity-.3))
        if self.enrichment is not None:
            self.enrichment.boost(query, scope_words, boosts)
        if getattr(self, 'answers', None):
            self.answers.boost(scores[:self.split], boosts)
        forms=[(sp.forms(t),w) for t,w in terms.items()]
        for doc,vocab in self.headings.items():
            matched=sum(w for variants,w in forms if not variants.isdisjoint(vocab))
            if matched:
                boosts[self.documents[doc]]+=.19*matched/(total or 1)
        ranked = scores + boosts
        if blocked := getattr(self,'withheld_ordinals',()):
            ranked[list(blocked)] = -np.inf
        return dense, lexical, ranked, terms

    def query(self, query, scope_words, select_sources=None):
        web = getattr(self,'web',None)
        if web:
            web.reload()
        facts = getattr(select_sources, 'facts', None)
        public = getattr(select_sources, 'public', None)
        if getattr(select_sources, 'scope', '') == 'context':
            if not self.context:
                return []
            from decision_claims import within
            selection = select_sources.selection
            if selection.get('contact') and hasattr(select_sources,'cited_contact'):
                return select_sources.cited_contact(self)
            result = self.structured(query, scope_words, supplement_tenders=False, selection=selection, public=public)
            # A citywide PDF navigation card for one year cannot answer
            # a comparison of the two decisions in view. Preserve vetoes.
            if ((result is None or result and all(r['unit']=='pdf_result' for r in result))
                    and len(selection.get('records',()))==2 and
                    callable(compare:=getattr(getattr(self.context,'claims',None),'budget_pair',None))):
                if pair:=compare(self,query,selection):
                    return pair
            directory = selection.get('directory')
            if directory and result and len(result) == 1 and result[0]['unit'] == 'official_contact':
                if directory == 'map' or directory in self.directory.publications.get(result[0]['ident'], ()):
                    result = [dict(result[0], directory=directory)]
            # If the city service selected a different publication, it
            # cannot answer this page. Read only the selected page. Keep
            # conflict vetoes, contacts, decisions and same-source blocks.
            pages=set(map(tuple,selection.get('pages') or selection.get('links') or ()))
            if selection.get('doc') and not selection.get('records'):
                pages.add((selection['doc'],selection['page']))
            opened={d for d,_ in pages}
            def outside(hit):
                doc=hit.get('ident')
                if doc not in opened:
                    return True
                # A verified direct answer on a different page isn't a veto.
                # Navigation-only results and overlapping citations still are.
                return (hit.get('unit') in ('official_pdf','official_excerpt')
                        and bool(hit.get('pages')) and
                        all((doc,n) not in pages for n in hit['pages']))
            if (pages and not selection.get('contact') and not selection.get('parent')
                    and public and getattr(self,'public',None)
                    and result and all(outside(h) for h in result)
                    and all(h.get('unit') in ('official_contact','official_pdf','official_service',
                                               'official_excerpt','service_result','pdf_result') for h in result)):
                local=public(self.public)
                if local and all(within(selection,h) for h in local):
                    return local
                return []
            if resolution(result) is Resolution.ABSTAIN:
                return []
            if resolution(result) is Resolution.DIRECT and all(within(selection, h) for h in result):
                return result
            if (selection.get('doc') and not selection['records'] and selection.get('page') == 1
                    and not selection.get('contact') and getattr(self, 'services', None)
                    and sp.eligible(self.catalog, selection['doc'], [1])):
                service = self.services.page_link(query, self.catalog, selection['doc'])
                if service:
                    return service
            if resolution(result) is Resolution.DIRECT:
                return []
            if facts and (answer := facts(self)) is not None:
                return answer
            return select_sources.claims(self, None) or []
        if getattr(select_sources, 'scope', '') == 'decision':
            # An explicit decision scope never widens to a specialist answer
            # or an ordinary city search. Respect specialist vetoes as well.
            if not self.context or resolution(self.structured(
                    query, scope_words, supplement_tenders=False,
                    selection=dict(records=[getattr(select_sources, 'record', '')], scoped_vote=True))) is not Resolution.SEARCH:
                return []
            if facts and (answer := facts(self)) is not None:
                return answer
            return select_sources.claims(self, None) or []
        assembled = public and getattr(self,'public',None)
        if assembled:
            # Try to cover independent records together before splitting a
            # shared subject. Existing specialist vetoes stay in force.
            result=self.structured(query,scope_words,selection={},public=public)
            if result and result[0]['unit']=='public_line':
                return result
            if public.blocked:
                return []
        # Split only independent questions with their own interrogative. Shared
        # subjects or identifiers must be resolved as a unit by a single provider.
        if getattr(self,'context',None):
            parts = re.split(r'\?\s*(?:ו)?(?=מה |מי |כמה |איך |מתי )', query.strip().rstrip('?'))
            if len(parts)==2 and all(len(sp.tokens(part))>=3 for part in parts):
                groups = [self.structured(part,scope_words) for part in parts]
                matched = []
                for part, group in zip(parts, groups):
                    if resolution(group) is Resolution.DIRECT and len(group)==1:
                        matched.append(group[0])
                    elif (getattr(select_sources, 'scope', '') == 'city' and group is None
                          and not getattr(self, 'answers', None)):
                        # Keep each independent question with its own evidence.
                        # Never replace a protected refusal or merge a partial history.
                        claims = select_sources.claims(self, None, part)
                        if claims and len(claims)==1:
                            matched.append(claims[0])
                if len(matched)==2 and matched[0]['ident']!=matched[1]['ident']:
                    return matched
                if len(matched)==1:
                    hit = matched[0]
                    if hit['unit']=='reviewed_claim':
                        focus = dict(hit['focus'])
                        focus['limit'] = (focus.get('limit','') + ' לשאלה הנוספת לא נמצא מענה מאומת.').strip()
                        return [dict(hit, focus=focus)]
                    return [dict(hit,unit='official_partial',focus=hit.get('focus',hit['body'])+
                                 ' לשאלה הנוספת לא נמצא מענה מאומת.')]
                return []
        if not assembled:
            result = self.structured(query,scope_words,selection={} if getattr(select_sources,'scope','') == 'city' else None)
        recovery = getattr(select_sources,'recovery',None)
        if evidence_selection.trace.get() is not None:
            evidence_selection.trace.get()['specialist']=dict(route=resolution(result).name,
                    units=[r['unit'] for r in result or []])
        if recovery is not None:
            recovery.observe(self,scope_words,result)
        # An absent tender key may already have been resolved to one matching
        # web passage. It still goes through normal web answer validation.
        if result and result[0]['unit']=='refreshed_web':
            return result
        if resolution(result) is not Resolution.SEARCH:
            return result
        if facts and getattr(self, 'context', None) and (answer := facts(self)) is not None:
            return answer
        return self.ranked_pages(query, scope_words, select_sources) or result or []

    def structured(self, query, scope_words, *, supplement_tenders=True, selection=None, public=None):
        result=self._structured(query,scope_words,supplement_tenders=supplement_tenders,selection=selection,public=public)
        if result and any('ident' in r and not sp.eligible(self.catalog,r['ident'],r.get('pages',[1])) for r in result):
            return []
        if getattr(self,'web',None) and result and any(r['ident'] in self.web.hidden for r in result):
            return [] if resolution(result) is Resolution.ABSTAIN else None
        return result

    def _structured(self, query, scope_words, *, supplement_tenders=True, selection=None, public=None):
        if self.enrichment is not None:
            from official_pages import lookup
            def additional(result,kind):
                # Only an independently supported answer can replace a
                # navigation card. Preserve the specialist's scope.
                candidates = [r['ident'] for r in result]
                answer = public(self.public,candidates,kind)
                return result if answer is None else answer
            available=public and getattr(self,'public',None)
            claims = getattr(getattr(self,'context',None),'claims',None)
            # A selected vote is a specific source. Only that vote may be
            # considered, and it must still pass the identity and page checks
            # in DecisionClaims.bind. A citywide directory is not its scope.
            vote = (selection and selection.get('scoped_vote') and claims and
                    claims.candidates(query,selection['records'][0],None))
            directory = getattr(self, 'directory', None)
            # Keep the full approved Hebrew name together, even for multi-word towns.
            names = {directory.municipality} if directory and directory.municipality else set()
            verified = lookup(self.enrichment.pointers,query,set(scope_words) | names,self.catalog)
            if resolution(verified) is not Resolution.SEARCH:
                return verified
            tenders = getattr(self, 'tenders', None)
            if tenders:
                related = (lambda: self.ranked_pages(query,scope_words,None)) if supplement_tenders else None
                result = tenders.lookup(query,self.catalog,related)
                if result==[] and getattr(self,'web',None):
                    # Only fill an absent registry key. Existing version
                    # conflicts and invalid receipts stay terminal.
                    from municipal_tenders import identifiers
                    keys=identifiers(query)
                    if len(keys)==1 and not any(k in tenders.by_key for k in keys):
                        candidates=list(self.web.candidates(query,scope_words))
                        if len(candidates)==1 and keys==identifiers(candidates[0]['body']):
                            return candidates
                    if (available and getattr(self,'reader',None) and keys
                            and all(k not in tenders.by_key for k in keys)):
                        # Unregistered publications may still exist as signed
                        # originals. Only an exact printed key may identify one.
                        from municipal_tenders import ORIGINAL, STATUS
                        if not ORIGINAL.search(query) and not STATUS.search(query):
                            found=public(self.public,(), 'unregistered')
                            if found is not None:
                                return found
                if resolution(result) is not Resolution.SEARCH:
                    if (available or vote) and result and all(r['unit']=='tender_result' for r in result):
                        from municipal_tenders import identifiers, intent, ORIGINAL, STATUS
                        keys=identifiers(query)
                        if available and selection=={} and callable(notices:=getattr(tenders,'dated_notices',None)):
                            if dated:=notices(query,self.catalog):
                                return dated
                        versions=[tenders.by_key.get(k,()) for k in keys]
                        if (vote and len(keys)==1 and len(versions[0])==1
                                and not ORIGINAL.search(query) and not STATUS.search(query)):
                            entry=versions[0][0]
                            if (entry['valid'] and not entry.get('listing_conflict')
                                    and intent(query) not in (entry.get('blocked') or ())):
                                return None
                        if (available and keys and not ORIGINAL.search(query) and not STATUS.search(query)
                                and all(len({v['doc'] for v in group})<=1 for group in versions)
                                and all(v['valid'] and not v.get('blocked') and not v.get('listing_conflict')
                                        for group in versions for v in group)):
                            return additional(result,'tender')
                    return result
            pdfs = getattr(self, 'pdfs', None)
            if pdfs:
                project = vote or (selection is not None and claims and (not selection or selection.get('records'))
                           and claims.project(query,selection.get('records',())))
                if project:
                    recovered = pdfs.lookup(query,self.catalog,project=True)
                else:
                    recovered = pdfs.lookup(query,self.catalog)
                if resolution(recovered) is not Resolution.SEARCH:
                    if vote and recovered and all(r['unit']=='pdf_result' for r in recovered):
                        return None
                    if available and all(r['unit']=='pdf_result' for r in recovered):
                        # A project appropriation or protocol can be distinct
                        # from the annual report or administrative form.
                        if self.public.project_evidence(query,selection):
                            return additional(recovered,'project')
                    return recovered
            services = getattr(self, 'services', None)
            procedure = services.lookup(query,self.catalog) if services else None
            if resolution(procedure) is not Resolution.SEARCH:
                if available and procedure and all(h['unit']=='service_result' for h in procedure):
                    return additional(procedure,'procedure')
                return procedure
            if directory:
                page = (selection and selection.get('doc') and selection.get('page') == 1
                        and not selection.get('contact') and not selection.get('records'))
                row = self.catalog.rows.get(selection['doc'],{}) if page else {}
                if row.get('media_type') == 'text/html':
                    contact = directory.lookup(query,self.catalog,page_title=row['title'])
                else:
                    contact = directory.lookup(query,self.catalog)
                if public and getattr(self,'public',None) and not contact:
                    preferred = [hit['ident'] for hit in procedure or [] if hit.get('topic_only')]
                    assembled=public(self.public,preferred)
                    if assembled is not None:
                        return assembled
                if resolution(contact) is not Resolution.SEARCH:
                    return contact
            return procedure
        return None

    def ranked_pages(self, query, scope_words, select_sources):
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            records = getattr(self, 'answers', None)
            select = getattr(select_sources, 'answer_selection', None)
            selection = None
            if records and select:
                # One embedding for both indexes. No additional call on a
                # specialist answer, conflict or protected abstention.
                vector = self.embed(query)
                ranked = self.scores(db, query, scope_words, vector=vector)
                with answer_timing.span('answer_records'):
                    options = records.lookup(self, query, scope_words, vector, select, ranked)
                verifier = getattr(select_sources, 'verifier', None)
                if options:
                    from answer_records import Selection, OrdinarySearch
                    selection = select_sources.enriched = Selection(query, options, select, verifier)
                    try:
                        return self._select_pages(db, query, scope_words, ranked, select_sources, selection)
                    except OrdinarySearch:
                        del select_sources.enriched
                if verifier is not None:
                    # Request-local view only. Undo the optional ranking boost and
                    # duplicate-page policy without copying or mutating shared data.
                    from copy import copy
                    ordinary = copy(self)
                    ordinary.answers = None
                    select_sources.ordinary_only = True
                    ranked = ordinary.scores(db, query, scope_words, vector=vector)
                    return ordinary._select_pages(db, query, scope_words, ranked, select_sources, None)
            else:
                ranked = self.scores(db, query, scope_words)
            return self._select_pages(db, query, scope_words, ranked, select_sources, None)

    def _select_pages(self, db, query, scope_words, ranked, select_sources, selection):
        if (getattr(select_sources, 'scope', '') == 'city' and self.context
                and not getattr(self, 'answers', None)):
            # Use the same hybrid scores and the same local model budget as
            # ordinary retrieval. Only a miss may continue to raw passages.
            claims = select_sources.claims(self, ranked[2])
            if claims is not None:
                return claims
        if selection:
            from official_pages import canonical
            if any(canonical(query)==canonical(q) for q in selection.options[0][0]['questions']):
                selection.select()
                if selection.direct:
                    return selection.hits
                if selection.state.get('blocked'):
                    return []
        with answer_timing.span('evidence_selection'):
            hits = evidence_selection.select(self, db, query, scope_words, ranked, select_sources)
        if selection:
            # Structured units and decision synthesis bypass the ordinary
            # selector. Preserve them and keep a checked alternate for a miss.
            if not selection.state:
                selection.select()
            if selection.state.get('blocked'):
                return []
            if selection.hits and (not hits or selection.direct and
                    not any(h['unit'] in ('synthesis','reviewed_context','report','record') for h in hits)):
                return selection.hits
        return hits
