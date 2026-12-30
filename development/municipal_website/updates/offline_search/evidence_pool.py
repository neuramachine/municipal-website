"""Collect complete, attributable material before selecting a short model context."""
from collections import defaultdict, Counter
from copy import copy
import re
from dataclasses import dataclass
import json

import numpy as np
import archive_pages
import source_reader
import source_passages
from inputs import check, digest, ro
from search import packets, knowledge


@dataclass(frozen=True)
class Passage:
    kind: str
    key: str
    title: str
    text: str
    version: str
    pages: tuple = ()
    notes: tuple = ()
    blocks: tuple = ()
    values: tuple = ()
    sections: tuple = ()

    def prompt(self):
        data = dict(basis=self.kind, title=self.title, text=self.text)
        if self.notes:
            data['context'] = self.notes
        return data

    def citation(self, history):
        if self.kind=='website':
            row = history.rows[self.key]
            ref = dict(kind='website',ident=self.key,title=self.title,revision=self.version,
                       edition=history.search.edition['edition'], snapshot=history.snapshot,
                       origin=row['origin'],passage=digest([self.text,self.notes]))
            if row.get('kind')=='relationship':
                check(explanation(self.key,row,history.rows)==self,'Changed linked events')
                ref['events']={k:history.rows[k]['revision'] for k in row['dependencies']}
            return ref
        if self.kind in ('conclusion','finding'):
            item=history.search.interpretations[self.key]
            row=history.export.get(self.key)
            check(self==interpretation(item,history.search) and row['revision']==self.version
                  and row['uses']['index'] and row['uses']['attributed'],
                  'Changed interpretation')
            links=[dict(ident=d,sha=h,page=n) for d,h,n in self.pages]
            extra={}
            if self.kind=='finding':
                for link,handle in zip(links,sorted(row['payload']['pages']),strict=True):
                    link['handle']=handle
                if self.notes:
                    extra['details']=json.loads(self.notes[0])
            return dict(kind=self.kind,ident=self.key,revision=self.version,title=self.title,
                        origin=item.origin,review=item.status,receipt=item.receipt,
                        edition=history.search.edition['edition'],index=history.export.manifest['index'],
                        sources=links,claims={b.key:b.revision for b in self.blocks},**extra)
        links = [dict(ident=d,sha=h,page=p,title=self.title,
                      href=f'/context-api/corpus-source/{d}#page={p}') for d,h,p in self.pages]
        result = dict(links[0],kind='document',sources=links,basis=self.kind)
        if self.blocks:
            result['claims'] = {b.key:b.revision for b in self.blocks if not b.key.startswith('page/')}
            result['readings'] = [b.revision for b in self.blocks if b.key.startswith('page/')]
        return result


def interpretation(item,search):
    return Passage('conclusion' if item.claims else 'finding',item.key,item.title,item.text,
                   item.revision,item.pages,item.notes,tuple(search.blocks[k] for k in item.claims),item.values)


def explanation(key,row,rows):
    """Only the historical author's written reason can be cited, never a bare edge."""
    item=row['payload']
    if (row['kind']!='relationship' or row['origin']!='registered_relationship'
            or not item.get('reason','').strip()):
        return
    endpoints=['event:'+item[k] for k in ('src','dst')]
    if set(row['dependencies'])!=set(endpoints) or any(k not in rows for k in endpoints):
        return
    if any(not (r['uses']['index'] and r['uses']['attributed'])
           for r in [row,*(rows[k] for k in endpoints)]):
        return
    events=[website(k,rows[k]) for k in endpoints]
    if not all(events):
        return
    title=' · '.join(e.title for e in events)
    # Preserve the two underlying accounts. The link by itself need not
    # repeat the amounts, conditions or dates that are being compared.
    notes=tuple(' · '.join([e.title,*e.notes,e.text]) for e in events)
    return Passage('website',key,title,item['reason'].strip(),row['revision'],notes=notes)


def website(key,row,field=None):
    item = row['payload']
    kind = row['kind']
    meta = item.get('metadata',{})
    body = item.get('text','')
    title = item['title']
    notes = []
    if kind=='question':
        body = meta.get('answer','')
    elif kind=='panel':
        body = '\n'.join(' · '.join(filter(None,(f['heading'],f['text']))) for f in
                         (item['fields'] if field is None else [item['fields'][field]]))
    elif kind=='part':
        if meta.get('basis'):
            notes.append(meta['basis'])
    elif kind=='decision':
        if meta.get('date') and meta.get('date_role'):
            notes.append(meta['date_role']+' · '+meta['date'])
        for claim in item.get('support',{}).get('claims',()):
            notes.extend(c for c in claim.get('qualifications',()) if isinstance(c,str))
    elif kind=='event':
        body = meta.get('body','')
        if meta.get('observed') and meta.get('date_role'):
            notes.append(meta['date_role']+' · '+(meta.get('display_date') or meta['observed']))
    elif kind=='issue':
        body = '\n'.join(dict.fromkeys(meta[k] for k in ('status','why','affected','gap') if meta.get(k)))
    elif kind=='council-question':
        return
    elif kind in ('service-question','comparison-question'):
        body = '\n'.join(filter(None,(body,meta.get('detail',{}).get('record_note'))))
    if body and body.strip():
        return Passage('website',key,title,body.strip(),row['revision'],notes=tuple(notes))


def update_rows(search, scores):
    for group in packets(search.blocks,scores,search.dates,budget=12000):
        title=group[0].title
        notes=tuple(dict.fromkeys(s for b in group for s in [*search.dates[b.key],b.limits] if s))
        limits=list(dict.fromkeys(limit for b in group for limit in search.notes[b.key]))
        # Use the signed section boundaries. An ellipsis *inside* a source
        # does not grant permission to split a quotation or a table.
        sections=tuple(s for b in group for s in (
            search.additions[b.revision]['passages'] if b.key.startswith('page/') else [b.quote]))
        text='\n…\n'.join(b.quote for b in group)
        check('\n…\n'.join(sections)==text,'Changed reviewed sections')
        pages=tuple((knowledge.doc(h),h,n) for h,n in group[0].pages)
        if limits:
            notes+=tuple('Qualification only: '+s for s in limits)
        yield max(scores[b.key] for b in group),Passage('reviewed',group[0].key,title,text,
              digest([b.revision for b in group]),pages,notes,tuple(group),sections=sections)


def safe_page(history, doc, number):
    index = history.index
    r = index.catalog.rows.get(doc)
    return (r and r['sha256']==history.server.citations.get(doc) and doc not in history.hidden and doc not in index.reader.exceptions and
            (doc,number) not in history.blocked_originals and (doc,number) not in index.public.reviews and
            not r['retrieval_status'].startswith(('sealed','excluded','image_only','reviewed_ocr')) and
            index.catalog.eligible(doc,[number]))


def originals(history, rows):
    """Rows come from Reader.packet or Reader.candidates, never raw search text."""
    grouped = defaultdict(list)
    for r in rows:
        if not source_reader.readable(r) or r.document_only:
            continue
        if r.kind=='web':
            web=history.index.web
            if not any(p['doc']==r.doc and p['active'] and not p.get('conflict')
                       and any(r.text in b for b in p['blocks']) for p in web.pages):
                continue
        # Preserve structured records and table captions, rather than merging
        # unrelated cells, people or registers into a single source.
        label = r.heading or ''
        if r.fields in ('ruled_grid','printed_columns'):
            label = r.text.partition(' · ')[0]
        if r.kind in ('record','registry','sheet','feature','statistic'):
            label = digest(r.text)
        grouped[r.doc,r.page,label].append(r)
    for (doc,n,_),lines in grouped.items():
        if not safe_page(history,doc,n):
            continue
        meta = history.index.catalog.rows[doc]
        h = meta['sha256']
        title = history.titles.get(doc,meta['title'])
        chunks = []
        for r in lines:
            text = r.text
            if r.heading and r.heading not in text:
                text = r.heading+' · '+text
            if text not in chunks:
                chunks.append(text)
        if chunks:
            text = '\n…\n'.join(chunks)
            yield Passage('original',doc+'/'+str(n),title,text,digest([h,n,text]),((doc,h,n),),
                          sections=tuple(chunks))


def identified_pages(history, query, notices, entries):
    """An ambiguous number is never a license to search arbitrary attachments.

    A reviewed original can identify itself by printing the complete title of
    one validated publication. Also require a distinct subject in the request.
    Do not rank conflicting records into a winner.
    """
    import municipal_tenders as registry
    keys=registry.identifiers(query)
    if len(keys)!=1 or len(notices)<2:
        return set()
    index=history.index
    rows=index.tenders.by_key.get(keys[0],())
    if (len(rows)!=len(notices) or len(set(notices))!=len(rows)
            or {r['doc'] for r in rows}!=set(notices)
            or any(not r['valid'] or r.get('blocked') or r.get('listing_conflict') or
                   r['layout']!='detail' or r['doc'] in history.hidden or
                   (r['doc'],1) in history.blocked_originals for r in rows)):
        return set()
    def phrases(text):
        words=source_passages.tokens(text)
        return {(a,b) for a,b in zip(words,words[1:]) if a.isalpha() and b.isalpha()}
    mentioned=phrases(query)
    titles=[r['title'] for r in rows]
    matches=[i for i,t in enumerate(titles) if mentioned & (
        phrases(t)-set().union(*(phrases(u) for j,u in enumerate(titles) if j!=i)))]
    if len(matches)!=1:
        return set()
    i=matches[0]
    if registry.identifiers(titles[i])!=keys:
        return set()
    registry.checked(rows[i],index.catalog)
    printed=source_passages.tokens(titles[i])
    pages=set()
    for _,p in entries:
        if p.kind!='reviewed' or len(p.pages)!=1:
            continue
        for b in p.blocks:
            if (b.key.startswith('page/') and b.quote.strip() and registry.identifiers(b.quote)==keys
                    and source_passages.tokens(b.quote.splitlines()[0])==printed):
                pages.add(p.pages[0])
    return pages


def focus(question, entries, budget=5100, maximum=8, neighbors=None, *, ranked=False):
    """Prefer complementary sources, including separate documents in a shared story."""
    def years(s):
        return set(re.findall(r'(?<![0-9])(?:19|20)[0-9]{2}(?![0-9])',s))
    requested=years(getattr(question,'text',''))
    candidates=[]
    for prior,p in entries:
        if not p.text or len(p.text)>budget:
            continue
        context=p.title+' '+p.text
        terms,lexical=question.features(context)
        ids=source_reader.references(context)
        if (question.ids and ids and not question.ids.intersection(ids)
                and not getattr(question,'secondary',None)):
            continue
        period=years(context)
        score=prior+(.12 if ranked else .46)*lexical+(.08 if ranked else .28)*len(question.ids & ids)
        if requested:
            score+=.16*len(requested&period)-.20*bool(period and not requested&period)
        # An entire reviewed section has heading, purpose and limits that can
        # disappear when raw cells on that page are read independently.
        if p.blocks and any(b.key.startswith('page/') for b in p.blocks):
            score+=.12
        tokens=frozenset(source_passages.tokens(p.text))
        candidates.append((score,p,terms,tokens))
    chosen,seen,covered,docs,subjects=[],[],set(),Counter(),set()
    unique=set()
    adjacent = set()
    first_ids = set()
    def keys(p):
        return {p.key,*(b.key for b in p.blocks)}
    while candidates and len(chosen)<maximum:
        def gain(candidate):
            score,p,terms,tokens=candidate
            fresh=sum(question.weights[w] for w in sorted(terms-covered))/question.total
            similarity=max((len(tokens & other)/max(1,len(tokens)) for other in seen),default=0)
            doc=p.pages[0][0] if p.pages else p.key
            linked=any(b.subject in subjects for b in p.blocks)
            if adjacent:
                # A proposal may be filed under a broad topic. Do not encourage
                # jumping between different printed notices from that topic.
                refs=source_reader.references(p.title+' '+p.text)
                linked=(not adjacent.isdisjoint(keys(p)) and
                        not (refs and first_ids and first_ids.isdisjoint(refs)))
            linked=linked and not docs[doc]
            return score+.34*fresh-.38*similarity-.14*docs[doc]+.2*linked
        best=max(candidates,key=gain)
        candidates.remove(best)
        score,p,terms,tokens=best
        cost=prompt_cost(p)
        # Token-set containment loses negation, changed dates and row order.
        signature=(p.title,' '.join(p.text.split()),p.notes)
        if cost>budget or signature in unique:
            continue
        if not chosen and neighbors:
            first_ids=source_reader.references(p.title+' '+p.text)
            for key in keys(p):
                adjacent.update(neighbors.get(key,()))
        chosen.append(p)
        unique.add(signature)
        seen.append(tokens)
        docs[p.pages[0][0] if p.pages else p.key]+=1
        subjects.update(b.subject for b in p.blocks)
        covered.update(terms)
        budget-=cost
    return chosen


def reading_order(items, rows):
    """Read each matched explanation before a fragment copied from it.

    Order only evidence already in the permitted packet. A similar title
    cannot import a parent, join different versions or erase a short reply.
    """
    parents={p.key:p for p in items if p.kind=='website' and rows[p.key]['kind']=='question'}
    reviewed={page for p in items if p.kind=='reviewed' for page in p.pages}
    ordered={}
    for p in items:
        if p.kind=='website' and rows[p.key]['kind']=='part':
            key=rows[p.key]['payload'].get('metadata',{}).get('parent')
            parent=parents.get('question:'+key) if key else None
            if (parent and parent.title==p.title and parent.text!=p.text
                    and p.text in parent.text.split('\n\n')):
                ordered[parent]=None
        ordered[p]=None
    # Bring the intact review ahead of automatic fragments of the same page.
    return sorted(ordered,key=lambda p:p.kind=='original' and any(page in reviewed for page in p.pages))


def prompt_cost(passage):
    return len(json.dumps(passage.prompt(),ensure_ascii=False))+12


def packet_budget(entries,parts):
    # Do not discard a complete high-ranking table or procedure merely
    # because an earlier short fragment left a slightly smaller remainder.
    # This remains bounded by the original Reader evidence allowance.
    leaders=sorted(entries,key=lambda item:-item[0])[:2]
    needed=sum(prompt_cost(p) for _,p in leaders)
    return min(5100,max(4800 if parts else 3900,needed))


def read_pages(index, question, locations, embeddings):
    """A private request-local facade. Reuse query embeddings; keep Reader's page checks."""
    if not locations:
        return []
    reader=copy(index.reader)
    reader.index=copy(index)
    reader.index.embed_many=lambda texts:[embeddings[t] for t in texts]
    reader.index.embed=embeddings.__getitem__
    return reader.packet(question,locations)


def shortlist(index, question, vector, pages):
    """Union independent nomination methods before opening expensive original files."""
    reader=index.reader
    words=[question.approximate.get(w,w) for w in question.words]
    names=reader.names.find(question.text)
    precise=list(question.rare_pages)[:5]
    for key in sorted(question.ids):
        precise.extend((reader.rows[i].doc,reader.rows[i].page) for i in reader.by_reference.get(key,()))
    native=archive_pages.locate(index,words,limit=6)
    other=archive_pages.locate(index,words,limit=4,publications=True)
    semantic,fields=reader.semantic.search(vector,reader)
    passages=reader.semantic.passage_scores(vector,(),scoped=False,limit=5,subjects=set(names))
    typed=[(reader.rows[i].doc,reader.rows[i].page) for i in fields]
    voted=Counter()
    for group in (sorted(pages,key=pages.get,reverse=True),precise,passages,typed,
                  [(d,n) for d,n,_ in native],[(d,n) for d,n,_ in other],
                  [(d,n) for d,n,_ in semantic],[(d,1) for d in names]):
        for rank,loc in enumerate(dict.fromkeys(group)):
            voted[loc]+=1/(rank+2)
    locs=[]
    counts=Counter()
    for loc,_ in voted.most_common():
        if counts[loc[0]]>=3:
            continue
        locs.append(loc)
        counts[loc[0]]+=1
        if len(locs)==12:
            break
    return locs


class Pool:
    def __init__(self, history, ranker=None):
        self.history=history
        self.index=history.index
        self.search=history.search
        self.ranker=ranker
        self.exact=defaultdict(list)
        self.other_titles=defaultdict(list)
        self.panels=[]
        self.explanations={}
        self.by_ref=defaultdict(set)
        self.anchors=defaultdict(set)
        described=set()
        for key,row in history.rows.items():
            if row['kind']=='relationship' and (p:=explanation(key,row,history.rows)):
                # A reciprocal link can repeat the exact explanation. Never
                # deduplicate on shared keywords or on the endpoints alone.
                identity=(frozenset(row['dependencies']),p.text)
                if identity not in described:
                    described.add(identity)
                    self.explanations[key]=(p,source_passages.vocabulary(p.title+' '+p.text),row['dependencies'])
            if row['kind'] in ('event','question','part','decision') and (p:=website(key,row)):
                for ref in source_reader.references(p.title+' '+p.text):
                    self.by_ref[ref].add(key)
        for ref,keys in self.by_ref.items():
            for key in keys:
                self.anchors[key].add(ref)
        for key,row in history.rows.items():
            # A number in one signed event can locate the site's answer even
            # if that answer uses a name instead of repeating the number.
            if row['kind'] in ('question','part','decision'):
                for dep in row.get('dependencies',()):
                    if dep.startswith('event:'):
                        for ref in self.anchors.get(dep,()):
                            self.by_ref[ref].add(key)
            if row['kind']=='question':
                self.exact[knowledge.title_key(row['payload']['title'])].append(key)
            # The export authorizes attributed search independently of whether
            # the current interface exposes a card for the same entry.
            if row['kind'] in (
                    'service-question','map-question','renter-question','comparison-question'):
                self.other_titles[knowledge.title_key(row['payload']['title'])].append(key)
            if row['kind']=='panel' and row['id'] in history.panels:
                for i in range(len(row['payload']['fields'])):
                    if p:=website(key,row,i):
                        self.panels.append((p,source_passages.vocabulary(p.title+' '+p.text)))
            elif key in history.unranked and row['kind'] in (
                    'map-question','comparison-question','service-question','renter-question','topic'):
                # A private index entry is independent of public card registration.
                if p:=website(key,row):
                    self.panels.append((p,source_passages.vocabulary(p.title+' '+p.text)))

    def headings(self,title,card=None):
        primary = self.exact.get(title,[])
        secondary = self.other_titles.get(title,[])
        if card is not None:
            return [card] if card in self.history.available and card in primary+secondary else []
        # Keep the site's own canonical question when a map mirrors its heading.
        return primary or secondary

    def validate(self, ev, allowed, pinned):
        """Apply the same permission and scope checks before *either* model."""
        seen=set()
        for p in ev:
            if allowed is not None and p!=pinned:
                check(p.pages and all((d,n) in allowed for d,_,n in p.pages), 'Out-of-scope evidence')
            if p.kind=='website':
                row=self.history.rows[p.key]
                check(row['revision']==p.version and row['uses']['attributed'] and row['uses']['index'],
                      'Outdated website text')
                if row['kind']=='relationship':
                    check(explanation(p.key,row,self.history.rows)==p,'Changed linked events')
            if p.kind in ('conclusion','finding'):
                item=self.search.interpretations[p.key]
                check(item.local and p==interpretation(item,self.search) and item.in_scope(allowed)
                      and all(h in self.search.state['model_access'] for _,h,_ in p.pages)
                      and self.history.export.get(p.key)['revision']==p.version,
                      'Unapproved interpretation')
            for block in p.blocks:
                if block.key not in seen:
                    self.search.verify(block)
                    seen.add(block.key)
            if p.kind=='original':
                for doc,h,n in p.pages:
                    check(safe_page(self.history,doc,n) and self.index.catalog.source(doc)[2]==h,
                          'Changed publication or page')
        self.history.guard()

    def limited_readings(self,query,allowed):
        """Index-only statements are accessible as related texts, never fed to a model."""
        ids=source_reader.references(query)
        words=set(source_reader.words(query))
        if not words and not ids:
            return
        candidates=[]
        for item in self.search.interpretations.values():
            if item.local or not item.in_scope(allowed):
                continue
            body=item.title+' '+item.text
            if ids and not ids<=source_reader.references(body):
                continue
            # Score each query term once, including matches on the reviewed
            # date roles, units and relationship descriptions. A reference
            # can locate readings but cannot establish an answer.
            material=source_passages.vocabulary(' '.join((body,*item.notes)))
            hits=sum(bool(source_passages.forms(w)&material) for w in words)
            exact=knowledge.title_key(query)==knowledge.title_key(item.title)
            if ids or exact or hits>=max(2,len(words)*.5):
                candidates.append(((exact,hits),item))
        if candidates:
            self.history.guard()
            related=dict(mode='related',generated=False,statements=[],results=[])
            for _,item in sorted(candidates,key=lambda x:x[0],reverse=True)[:3]:
                p=interpretation(item,self.search)
                related['results'].append(p.citation(self.history))
                related['statements'].append(dict(reference=len(related['results']),
                    text='ממצא קשור שנבדק · '+p.title+'\n'+p.text,context=p.notes))
            self.history.guard()
            return related

    def gather(self,query,allowed,log,*,pinned=None,related=(),notices=(),restricted=False,preferred=()):
        index=self.index
        question=source_reader.Question(query,index.reader)
        if not question.words and not question.ids:
            if pinned:
                self.validate([pinned],allowed,pinned)
            return [pinned] if pinned else []
        clauses=source_reader.clauses(query)
        sentences=[s.strip() for s in re.split(r'[?;؟\n]+',query) if s.strip()]
        parts=list(dict.fromkeys([*(sentences if len(sentences)>1 else clauses),*question.facets()]))[:4]
        phrases=list(dict.fromkeys([query,*clauses,*parts]))
        vectors=index.embed_many(phrases)
        embeddings=dict(zip(phrases,vectors,strict=True))
        site,pages,updates,readings={},{},{},{}
        nominations=defaultdict(dict)
        by_id=set().union(*(self.by_ref.get(ref,set()) for ref in question.ids))
        def nominate(target,key,score):
            target[key]=max(target.get(key,-1.),score)
        for q in dict.fromkeys([query,*parts,*clauses]):
            v=embeddings[q]
            hits={}
            primary=self.search.scores(q,allowed,v,readings=hits)
            for target,source in ((updates,primary),(readings,hits)):
                for key,score in source.items():
                    nominate(target,key,score-.04*(q!=query))
                    nominations[q][key]=score
            if allowed is not None:
                continue
            with ro(self.history.root/'research.sqlite3') as db:
                dense,lexical,scores,_=index.scores(db,q,index.public.scope,vector=v)
            for j in np.argsort(-scores[:index.split],kind='stable')[:40]:
                if np.isfinite(scores[j]) and (key:=self.history.ordinals.get(j)):
                    nominate(site,key,float(scores[j])-.04*(q!=query))
                    nominations[q][key]=float(scores[j])
            for j in np.argsort(-scores[index.split:],kind='stable')[:15]+index.split:
                if not np.isfinite(scores[j]):
                    continue
                ref=index.rows[j]
                for page in ref['pages']:
                    loc=(ref['doc'],page)
                    nominate(pages,loc,float(dense[j]+.22*lexical[j])-.04*(q!=query))
        for key in related:
            if key in readings:
                readings[key]+=.34
                for fact in self.search.interpretations[key].claims:
                    if fact in updates:
                        updates[fact]+=.2
        entries=list(update_rows(self.search,updates))
        for k in sorted(readings,key=lambda k:(-readings[k],k))[:12]:
            entries.append((readings[k],interpretation(self.search.interpretations[k],self.search)))
        if allowed is None:
            for k in sorted(by_id):
                nominate(site,k,max(.63,site.get(k,0))+.22)
            for key in sorted(site,key=lambda k:(-site[k],k))[:36]:
                row=self.history.rows[key]
                if p:=website(key,row):
                    entries.append((site[key],p))
                    if row['kind'] in ('question','part','event','decision'):
                        for d,ns in row['payload']['links'][:4]:
                            for n in ns[:2]:
                                nominate(pages,(d,n),site[key]-.06)
            words=source_passages.vocabulary(query)
            for hits,p in sorted(((len(words&t),p) for p,t in self.panels if words&t),
                                 key=lambda x:-x[0])[:8]:
                entries.append((.47+.34*hits/max(1,len(words)),p))
            # Reuse each event's semantic nomination and the explanation's own
            # vocabulary. An event match alone never certifies the explanation.
            explanations=[]
            for p,terms,events in self.explanations.values():
                hits=len(words & terms)
                score=max((site[k] for k in events if k in site),default=None)
                if hits or score is not None:
                    explanations.append((max(.47,(score or 0)-.1)+.34*hits/max(1,len(words)),p))
            entries.extend(sorted(explanations,key=lambda x:-x[0])[:4])
        if allowed is None:
            for loc in preferred:
                nominate(pages,loc,.9)
        locations=sorted(allowed) if allowed is not None else shortlist(index,question,embeddings[query],pages)
        # A specialist's navigation rows are never used as generation evidence.
        locations=[loc for loc in locations if loc not in self.history.blocked_originals
                   and loc[0] not in self.history.hidden and loc[0] not in notices]
        if restricted:
            # No unsigned or unbound attachment may enter from this path.
            locations=[]
            verified=identified_pages(self.history,query,notices,entries)
            entries=[(s,p) for s,p in entries
                     if (p.kind=='website' and p.key in by_id)
                     or (p.pages and set(p.pages)<=verified and p.kind in ('reviewed','conclusion'))]
        material=read_pages(index,question,locations,embeddings)
        raw=list(originals(self.history,material))
        for p in raw:
            d,_,n=p.pages[0]
            nominate(pages,(d,n),.61)
        for i,(prior,p) in enumerate(entries):
            if p.kind=='reviewed':
                support=max((pages.get((d,n),0) for d,_,n in p.pages),default=0)
                entries[i]=(max(prior,support),p)
        for p in raw:
            d,_,n=p.pages[0]
            entries.append((pages[d,n],p))
        neighbors=self.history.neighbors if allowed is None else None
        if pinned:
            entries.insert(0,(2.,pinned))
        log['candidates']=len(entries)
        if self.ranker and len(entries)>1:
            def recover(text):
                if restricted or allowed is not None:
                    return []
                return self.additional(text,embeddings,locations,notices)
            entries=self.rerank(question,entries,parts,nominations,neighbors,allowed,pinned,log,recover)
        result=focus(question,entries,neighbors=neighbors,ranked=bool(self.ranker),
                     budget=packet_budget(entries,parts),maximum=6 if parts else 5)
        if pinned and pinned not in result:
            result=focus(question,[(10.,pinned),*entries],ranked=True,maximum=4)
        result=reading_order(result,self.history.rows)
        log['evidence']=[p.key for p in result]
        log['pages']=[p.pages for p in result]
        self.validate(result,allowed,pinned)
        return result

    def additional(self,text,embeddings,opened,notices):
        """Open at most four previously unseen locations for one unresolved request."""
        q=source_reader.Question(text,self.index.reader)
        if not q.words and not q.ids:
            return []
        locations=[loc for loc in shortlist(self.index,q,embeddings[text],{})
                   if loc not in opened and loc not in self.history.blocked_originals
                   and loc[0] not in self.history.hidden and loc[0] not in notices][:4]
        if not locations:
            return []
        missing=[s for s in source_reader.clauses(text) if s not in embeddings]
        if missing:
            embeddings.update(zip(missing,self.index.embed_many(missing),strict=True))
        material=read_pages(self.index,q,locations,embeddings)
        raw=[(.61,p) for p in originals(self.history,material)]
        return focus(q,raw,maximum=4,budget=10000)

    def rerank(self, question, entries, parts, nominations, neighbors, allowed, pinned, log,recover):
        """A bounded second reading. Each explicit part can nominate its own evidence."""
        prior={p:s for s,p in entries}
        def best(q,group,n):
            return focus(q,group,budget=100000,maximum=n,neighbors=neighbors)
        # Preserve chances for an original or an account without a winning vector.
        leaders=best(question,entries,15)
        sides=[]
        for kind in dict.fromkeys(p.kind for s,p in entries):
            sides+=best(question,[(s,p) for s,p in entries if p.kind==kind],2)
        branches={}
        for part in parts:
            if not source_passages.vocabulary(part):
                continue
            q=source_reader.Question(part,self.index.reader)
            votes=nominations[part]
            options=[(votes.get(p.key,s),p) for s,p in entries]
            branches[part]=best(q,options,6)
        union=list(dict.fromkeys([*leaders[:8],*(p for b in branches.values() for p in b[:2]),
                                  *sides,*leaders[8:],*(p for b in branches.values() for p in b)]))[:24]
        if not union:
            return []
        self.validate(union,allowed,pinned)
        def rank(query,items):
            passages=['\n'.join((p.title,p.text,*p.notes)) for p in items]
            values=self.ranker(query,passages)
            return sorted(zip(items,values,strict=True),key=lambda t:-t[1])
        scored=rank(question.text,union)
        branch_scores={}
        for part,options in branches.items():
            options=list(dict.fromkeys([*(p for p in options if p in union),*(p for p,v in scored[:3])]))[:7]
            branch_scores[part]=rank(part,options)
        # A negative yes/no margin invites one additional lookup. It never
        # suppresses a candidate or authorizes broadening a selected scope.
        weakest,margin=min([(k,v[0][1]) for k,v in branch_scores.items()]
                           or [(question.text,scored[0][1])],key=lambda x:x[1])
        if margin<=0:
            extra=[p for p in recover(weakest) if p not in prior]
            log['additional']=[p.key for p in extra]
            if extra:
                self.validate(extra,allowed,pinned)
                prior.update({p:.61 for p in extra})
                scored.extend(rank(question.text,extra))
                scored.sort(key=lambda t:-t[1])
                if weakest in branch_scores:
                    branch_scores[weakest].extend(rank(weakest,extra))
                    branch_scores[weakest].sort(key=lambda t:-t[1])
        # Use relative order, not a yes/no cutoff. The head is a retrieval
        # signal, never a proof that a claim is true or an answer complete.
        weighted={p:.36*prior[p]+1.1/(1+i/3) for i,(p,v) in enumerate(scored)}
        trace=[]
        for branch in branch_scores.values():
            trace.append([p.key for p,v in branch])
            for i,(p,v) in enumerate(branch[:3]):
                weighted[p]+=(.66,.26,.12)[i]
        if pinned in weighted:
            weighted[pinned]+=1.5
        log['ranked']=[[p.key,round(v,4)] for p,v in scored]
        log['parts']=trace
        return [(score,p) for p,score in weighted.items()]
