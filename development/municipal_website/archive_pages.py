"""Offline native-text search keys for the physical pages of the signed resident archive.

Run with --edition and --state in the Reader Python environment. No questions,
annotations or expected answers enter this build. The index can locate a page,
never supply a quote. Serving code must re-open the original and check visibility.
"""
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import unicodedata

import numpy as np
import pymupdf

import paper_records as paper
import source_passages as sp
import source_html

MEDIA = ('application/pdf', 'image/png', 'image/jpeg')
VERSION = 3


def key(signature):
    data = [VERSION, signature['corpus.sqlite3'], signature['official-sources.zip']]
    return sha256(json.dumps(data).encode()).hexdigest()


def destination(catalog, signature):
    return catalog.cache.parent / ('archive-pages-' + key(signature) + '.sqlite3')


def record_key(row):
    return sha256(json.dumps([row.doc, row.page, row.heading, row.kind, row.text],
                             ensure_ascii=False).encode()).hexdigest()


def native_terms(index,exceptions,reviews):
    """Count literal page occurrences for spelling and rare-name lookup.

    Only routing uses these keys. As with FTS hits, the reader must open
    and verify the original page before it may supply any evidence.
    """
    empty=(0,{},{})
    signature=getattr(index,'settings',{}).get('signature')
    catalog=getattr(index,'catalog',None)
    if not signature or not hasattr(catalog,'cache'):
        return empty
    path=destination(catalog,signature)
    if not path.is_file() or path.is_symlink():
        return empty
    hidden=getattr(getattr(index,'web',None),'hidden',())
    allowed={d:m['sha256'] for d,m in catalog.rows.items()
             if d not in hidden and d not in exceptions and m.get('media_type')=='application/pdf'
             and not m['retrieval_status'].startswith(('sealed','excluded'))}
    total=0
    counts=Counter()
    rare={}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if db.execute('SELECT binding FROM metadata').fetchall()!=[(key(signature),)]:
                return empty
            db.create_function('admitted',3,lambda d,n,h:int(d in allowed and allowed[d]==h and (d,n) not in reviews))
            for d,n,body in db.execute("""SELECT p.doc,p.number,l.body FROM pages p
                    JOIN files f ON p.doc=f.doc JOIN lookup l ON p.rowid=l.rowid
                    WHERE p.kind='native' AND p.number BETWEEN 1 AND f.pages
                    AND admitted(p.doc,p.number,f.sha) ORDER BY p.doc,p.number"""):
                total+=1
                for term in {w for w in body.split() if len(w)>=3 and w.isalpha()}:
                    counts[term]+=1
                    if len(term)>=4 and counts[term]<=6:
                        rare.setdefault(term,[]).append((d,n))
                    elif counts[term]==7:
                        rare.pop(term,None)
    except sqlite3.Error:
        return empty
    return total,counts,rare


def catalog_matches(index, query):
    """Exact local search in verified files. No OCR or routing text in the response."""
    catalog=index.catalog
    signature=index.settings['signature']
    path=destination(catalog,signature)
    if path.is_symlink() or not path.is_file():
        return {},{}
    words=searchable([query])
    hits={}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if db.execute('SELECT binding FROM metadata').fetchall()!=[(key(signature),)]:
                return {},{}
            # The Reader uses this count to say whether a document can
            # be searched. An admitted native page can have no legacy row.
            # For sources managed by a separate reader keep its own count.
            totals="""SELECT f.doc,f.sha,f.pages,
                       CASE WHEN SUM(p.kind='separate_reader')=0 THEN SUM(p.words>0) END
                       FROM files f JOIN pages p ON p.doc=f.doc
                       GROUP BY f.doc HAVING COUNT(*)=f.pages"""
            counts={d:(n,readable) for d,h,n,readable in db.execute(totals)
                    if catalog.rows.get(d,{}).get('sha256')==h}
            if not words:
                return counts,{}
            rows=db.execute("""SELECT p.doc,p.number FROM lookup AS l JOIN pages AS p ON p.rowid=l.rowid
                               WHERE lookup MATCH ? ORDER BY p.doc,p.number""",('body:"'+words+'"',))
            for d,n in rows:
                if d in counts and d not in hits and 1<=n<=counts[d][0] and sp.eligible(catalog,d,[n]):
                    hits[d]=n
    except sqlite3.Error:
        return {},{}
    return counts,hits


def add_keys(db, doc, n, kind, title, body):
    rid=db.execute('INSERT INTO pages VALUES(?,?,?,?)',(doc,n,kind,len(body.split()))).lastrowid
    if body:
        exact=set((title+' '+body).split())
        extra=sorted({v for word in exact for v in sp.forms(word) if len(v)>=3}-exact)
        db.execute('INSERT INTO lookup(rowid,title,body,variants) VALUES(?,?,?,?)',
                   (rid,title,body,' '.join(extra)))


def navigation_labels(raw):
    """Some exported pages contain only a list of links under main."""
    tree=source_html.Document()
    tree.feed(raw.decode('utf-8',errors='replace'))
    roots=[n for n in tree.root.walk() if n.tag=='main' or n.attrs.get('role')=='main']
    if len(roots)!=1:
        return
    for node in roots[0].walk():
        if (node.tag in ('script','noscript','style','template','form','iframe') or
                'hidden' in node.attrs or node.attrs.get('aria-hidden')=='true'):
            node.children.clear()
        elif node.tag=='a' and node.attrs.get('href'):
            # Extract visible labels only. Never follow or index a URL.
            del node.attrs['href']
    for node in roots[0].walk():
        if node.tag=='a' and (label:=node.text('')) and not re.search(r'(?i)https?://|@',label):
            yield label


def export_terms(raw, mime):
    """Local lookup only. Separate values before filtering a flattened export.

    Never give these keys to a reader or use them to bind a field to a value.
    An export can have a signed text header above a JSON payload.
    """
    text = raw.decode('utf-8-sig')
    if mime == 'text/plain':
        if match := re.search(r'(?im)[a-f0-9]{64}\s*\n(?=\s*[\[{])',text):
            text = text[match.end():]
    try:
        data = json.loads(text)
    except ValueError:
        if mime != 'text/plain':
            return
        # A single very long line may contain the page, links and footer.
        # Keep complete neighbouring phrases apart from unsafe fields.
        for line in text.splitlines():
            line = re.sub(r'(?i)https?://\S+', ' | ', line)
            if re.search(r'(?i)[a-f0-9]{32,}',line):
                continue
            for part in re.split(r'\S*@\S*|\S*\d{9,}\S*|_{3,}|[|•]',line):
                if part.strip() and not paper.SENSITIVE.search(part):
                    yield part
        return

    def values(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                # Drop the complete field, including arrays of identifiers.
                k = re.sub(r'([a-z])([A-Z])',r'\1 \2',k).casefold().replace('_',' ')
                if re.search(r'\b(id|uid|uuid|sha\d*|hash|url|href|email|phone|mobile|password|token|user)\b',k):
                    continue
                yield from values(v)
        elif isinstance(obj,list):
            for v in obj:
                yield from values(v)
        elif type(obj) in (str,int,float):
            value = str(obj)
            if (not re.search(r'(?i)https?://|@|[a-f0-9]{32,}|\d(?:[ \-]?\d){8}',value)
                    and not paper.SENSITIVE.search(value)):
                yield value
    yield from values(data)


def add_publications(index, path, *, originals=None):
    """Finish the offline catalog with signed public fields and text, including
    the parts of a text export useful to locate it but unsafe to quote alone.
    Refreshed websites stay in their separately versioned, reloadable index.
    """
    catalog=index.catalog
    fields=defaultdict(list)
    rows=index.public.rows[:index.public.base]
    if originals is not None:
        # Reuse the signed field parser without adding catalog-only keys to
        # the answer reader. Preserve the same repeated-menu filter as search.
        from public_records import indexed_files
        source_rows=list(indexed_files(originals,index,catalog_fields=True))
        counts=Counter(r.text for r in source_rows if r.kind in ('page','excerpt'))
        rows=[r for r in source_rows if counts[r.text]<3]+[r for r in rows if r.kind=='service']
    for row in rows:
        if row.kind!='extract':
            fields[row.doc].append(row.text)
    with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(
            catalog.database.as_uri()+'?mode=ro&immutable=1',uri=True)) as source:
        if db.execute('SELECT binding FROM metadata').fetchall()!=[(key(index.settings['signature']),)]:
            raise ValueError('Wrong archive edition')
        present=dict(db.execute('SELECT doc,sha FROM files'))
        with db:
            for d,h in source.execute('SELECT id,sha256 FROM documents ORDER BY id'):
                meta=catalog.rows[d]
                if meta['retrieval_status'].startswith(('sealed','excluded')):
                    continue
                if d in present:
                    if present[d]!=h:
                        raise ValueError('Changed publication')
                    continue
                original,mime,digest=catalog.source(d)
                if mime in MEDIA or digest!=h or h!=meta['sha256'] or not sp.eligible(catalog,d,[1]):
                    raise ValueError('Incomplete or ineligible publication')
                raw=original.read_bytes()
                if sha256(raw).hexdigest()!=h:
                    raise ValueError('Changed publication bytes')
                values=list(dict.fromkeys(fields[d]))
                kind='record' if values else 'empty'
                if mime=='text/html':
                    if row:=source.execute('SELECT raw_text FROM pages WHERE document_id=? AND page=1',(d,)).fetchone():
                        values.extend(t for t in (row[0] or '').splitlines() if t.strip())
                    if not values:
                        values.extend(navigation_labels(raw))
                    if not values and b'<iframe' in raw.lower():
                        kind='external_frame'
                elif mime=='text/plain' and index.versions[d].get('kind') in (
                        'publisher_text_view','publisher_text_excerpt'):
                    for line in raw.decode('utf-8-sig').splitlines():
                        # A flattened publication may contain both captions
                        # and target URLs on its only line. Strip the targets.
                        if not re.search(r'(?i)[a-f0-9]{32,}',line):
                            values.append(re.sub(r'(?i)https?://\S+',' ',line))
                elif mime=='application/json' and not values:
                    obj=json.loads(raw)
                    if isinstance(obj,dict) and all(isinstance(obj.get(k),str) for k in ('name','provider','url')):
                        # A search result label cannot establish a locality, address or distance.
                        values.append(obj['name'])
                    if isinstance(obj,dict) and obj.get('features')==[]:
                        kind='empty_collection'
                body=searchable(values)
                if body and kind!='record':
                    kind='navigation'
                if not body and kind!='empty_collection' and (
                        mime=='application/json' or mime=='text/plain' and
                        index.versions[d].get('kind') in ('publisher_structured_data',
                                                         'publisher_text_view','publisher_text_excerpt')):
                    body=searchable(export_terms(raw,mime))
                    if body:
                        kind='export'
                add_keys(db,d,1,kind,searchable([meta['title']]),body)
                db.execute('INSERT INTO files VALUES(?,?,1)',(d,h))
            db.execute("INSERT INTO lookup(lookup) VALUES('integrity-check')")
        if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):
            raise ValueError('Damaged publication index')
        return dict(db.execute('SELECT kind,count(*) FROM pages GROUP BY kind'))


def field_inputs(index):
    """Keep verified public rows and displayed fields in separate search spaces."""
    provider=index.public
    known=set()
    for r in provider.rows:
        if (r.kind not in ('office','decision','scan','image','ocr') and
                (r.kind=='extract' or sp.eligible(index.catalog,r.doc,[r.page]))):
            known.add(record_key(r))
            for _,_,part in sp.chunks(r.text,size=1200,step=1000):
                yield (r.doc,r.page,'field',record_key(r)), provider.title(r)[:140]+' '+r.heading[:110]+' '+part
    yield from additional_fields(index,known)
    # Each published screen is its own search space. A hit can also
    # nominate existing links, never become an original publication.
    readings=getattr(getattr(index,'context',None),'readings',None)
    for card,(title,parts,refs) in getattr(readings,'cards',{}).items():
        for name,rows in (('card',parts),('references',refs)):
            stamp=screen_key(title,rows)
            for n,(_,heading,text) in enumerate(rows,1):
                for _,_,part in sp.chunks(text,size=1200,step=1000):
                    yield (card,n,name,stamp), ' '.join((title[:140],heading[:110],part))


def additional_fields(index,known):
    """Include the typed archive rows also used by the offline reader."""
    reader=getattr(index,'reader',None)
    if reader is None:
        return
    reader.sync()
    for r in reader.rows:
        key=record_key(r)
        if key not in known and sp.eligible(index.catalog,r.doc,[r.page]):
            for _,_,part in sp.chunks(r.text,size=1200,step=1000):
                yield (r.doc,r.page,'field',key),index.public.title(r)[:140]+' '+r.heading[:110]+' '+part


def passage_key(text):
    # The enclosing key already binds document and page. Keep identical
    # strings identifiable across publications to discount common headers.
    return sha256(text.encode()).hexdigest()


def passage_inputs(index, doc, number):
    """Use exactly the physical rows the reader can later bind to this page."""
    from source_reader import page_rows
    reader=getattr(index,'reader',None)
    if (reader is None or doc in getattr(getattr(index,'web',None),'hidden',())
            or doc in reader.exceptions or (doc,number) in reader.public.reviews
            or index.catalog.rows[doc].get('retrieval_status','').startswith(('sealed','excluded'))
            or not sp.eligible(index.catalog,doc,[number])):
        return
    seen=set()
    for row in page_rows(index,doc,number):
        digest=passage_key(row.text)
        if digest not in seen:
            seen.add(digest)
            yield (doc,number,'passage',digest),row.text


def vector_inputs(index, pages):
    """Bind embeddings to each admitted body, including pages previously indexed only in part."""
    yield from field_inputs(index)
    with closing(sqlite3.connect(pages.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        if db.execute('SELECT binding FROM metadata').fetchall()!=[(key(index.settings['signature']),)]:
            raise ValueError('Page keys and edition differ')
        query="""SELECT p.doc, p.number, p.kind, f.sha, l.title, l.body FROM pages AS p
                 JOIN files AS f ON f.doc=p.doc JOIN lookup AS l ON l.rowid=p.rowid ORDER BY p.rowid"""
        for d,n,kind,digest,title,body in db.execute(query):
            if kind != 'native':
                continue
            if index.catalog.rows[d]['sha256']!=digest or not sp.eligible(index.catalog,d,[n]):
                raise ValueError('Unverified page in the archive index')
            for _,_,part in sp.chunks(body, size=1300, step=1080):
                yield (d,n,kind,digest), title[:140]+' '+part
            yield from passage_inputs(index,d,n)


def screen_key(title,rows):
    return sha256(json.dumps([title,rows],ensure_ascii=False).encode()).hexdigest()


class SemanticPages:
    """Complement the existing body index. Vectors are always navigation hints."""
    def __init__(self, index):
        self.index=index
        self.items=[]
        self.screens=defaultdict(dict)
        self.routing=None
        self.by_field=defaultdict(list)
        self.passages=[]
        self.by_page=defaultdict(list)
        self.frequency=Counter()
        path=destination(index.catalog,index.settings['signature']).with_suffix('.npz')
        if not path.is_file() or path.is_symlink():
            return
        try:
            with np.load(path,allow_pickle=False) as data:
                if (str(data['binding'])!=key(index.settings['signature'])
                        or str(data['encoder'])!=index.settings['encoder']):
                    return
                items=json.loads(str(data['items']))
                matrix=data['vectors'].astype('f')
                if (not isinstance(items,list) or matrix.shape!=(len(items),index.matrix.shape[1])
                        or not np.isfinite(matrix).all() or any(not isinstance(item,list) or len(item)!=4
                        or type(item[1]) is not int or item[1]<1 or
                        any(not isinstance(item[n],str) for n in (0,2,3)) for item in items)):
                    return
        except (OSError,KeyError,TypeError,ValueError):
            return
        originals=[]
        physical=[]
        for i,item in enumerate(items):
            d,n,kind,digest=item
            if kind in ('card','references'):
                self.screens[d,kind,digest].setdefault(n,[]).append(matrix[i].copy())
            elif kind=='passage':
                self.by_page[d,n].append(len(self.passages))
                self.passages.append((d,n,digest))
                self.frequency[digest]+=1
                physical.append(i)
            else:
                if kind=='field':
                    self.by_field[digest].append(len(self.items))
                self.items.append(item)
                originals.append(i)
        self.matrix=matrix[originals] if len(originals)!=len(matrix) else matrix
        if physical:
            self.passage_matrix=matrix[physical]
            self.common=np.asarray([min(.28,.04*math.log2(self.frequency[h]))
                                    for _,_,h in self.passages],dtype='f')
        context=getattr(index,'context',None)
        cards=getattr(getattr(context,'readings',None),'cards',{})
        owners,fields=[],[]
        for i,(kind,item_id,_) in enumerate(getattr(context,'entities',())):
            card=kind+':'+item_id
            if card not in cards or not 1<=len(index.links.get(i,()))<=4:
                continue
            title,rows,_=cards[card]
            group=self.screens.get((card,'card',screen_key(title,rows)))
            if group and set(group)==set(range(1,len(rows)+1)):
                for vectors in group.values():
                    owners.extend([i]*len(vectors))
                    fields.extend(vectors)
        if owners:
            self.routing=np.asarray(owners,dtype=np.intp),np.asarray(fields)

    def linked_scores(self,scores,vector):
        """A displayed field may strengthen only its own signed research entity."""
        if self.routing is not None:
            owners,matrix=self.routing
            np.maximum.at(scores,owners,matrix @ vector)

    def linked_pages(self,vector,limit=8):
        """Locate original pages through the edition's entity links.

        This returns locations only. A title, an event description and a
        published explanation never substitute for the source at that location.
        """
        index=self.index
        if not getattr(index,'split',0) or limit<=0:
            return {}
        scores=index.matrix[:index.split] @ vector
        self.linked_scores(scores,vector)
        hidden=getattr(getattr(index,'web',None),'hidden',())
        nominated={}
        for i in np.argsort(-scores,kind='stable'):
            score=float(scores[i])
            if score<.46:
                break
            links=index.links.get(i,())
            if (not np.isfinite(score) or not 1<=len(links)<=4 or
                    any(d in hidden or not pages or d not in index.catalog.rows or
                        index.catalog.rows[d].get('retrieval_status','').startswith(('sealed','excluded'))
                        for d,pages in links)):
                continue
            # Keep the primary page of every linked item ahead of any
            # lengthy attachment. Repeated links cannot accumulate votes.
            for n in range(min(3,max(len(p)for _,p in links))):
                for d,pages in links:
                    if n<len(pages) and type(pages[n]) is int and pages[n]>0:
                        nominated.setdefault((d,pages[n]),score)
                        if len(nominated)>=limit:
                            return nominated
        return nominated

    def screen_scores(self,query,card,references,title,rows):
        vectors=self.screens.get((card,'references' if references else 'card',screen_key(title,rows)))
        if not vectors or set(vectors)!=set(range(1,len(rows)+1)):
            return {}
        query_vector=self.index.embed(query)
        return {n:max(float(v@query_vector) for v in group) for n,group in vectors.items()}

    def passage_scores(self,vector,locations,*,scoped,limit=6,subjects=()):
        """Rank the printed rows separately from fields and broad page matches.

        A viewer only compares its own locations. City search can also nominate
        new pages. The caller must re-read each row and match its digest.
        """
        if not self.passages:
            return {}
        hidden=getattr(getattr(self.index,'web',None),'hidden',())
        pages=dict.fromkeys(loc for loc in locations if loc in self.by_page and loc[0] not in hidden)
        if scoped:
            if not pages:
                return {}
            positions=[i for loc in pages for i in self.by_page[loc]]
            scores=dict(zip(positions,self.passage_matrix[positions] @ vector))
        else:
            # Recurring captions still accompany the selected evidence.
            # Do not spend all city nominations on copies of a heading.
            scores=self.passage_matrix @ vector-self.common
            # A user can name more than one publication. Preserve the
            # best page in each alongside the ordinary citywide matches,
            # even if an unrelated publication dominates the global top k.
            if subjects:
                named=defaultdict(list)
                for loc,indices in self.by_page.items():
                    if loc[0] in subjects and loc[0] not in hidden:
                        named[loc[0]].append((max(scores[i] for i in indices),loc))
                for choices in named.values():
                    _,loc=max(choices,key=lambda p:p[0])
                    pages[loc]=None
            per_doc=defaultdict(int)
            nominated=set()
            new=0
            for i in np.argsort(-scores,kind='stable'):
                if new>=limit or scores[i]<.46:
                    break
                d,n,digest=self.passages[i]
                if d in hidden or (d,n) in pages or per_doc[d]>=2 or digest in nominated:
                    continue
                pages[d,n]=None
                nominated.add(digest)
                per_doc[d]+=1
                new+=1
        ranked={}
        for loc in pages:
            rows={}
            for i in self.by_page[loc]:
                digest=self.passages[i][2]
                rows[digest]=max(rows.get(digest,0.),float(scores[i]))
            ranked[loc]=rows
        return ranked

    def field_scores(self,query,rows,eligible,*,vector=None):
        """Rank within an open source, even when other documents dominate city results."""
        if not self.by_field:
            return {}
        hidden=getattr(getattr(self.index,'web',None),'hidden',())
        positions={}
        for i in eligible:
            row=rows[i]
            if row.doc in hidden:
                continue
            for j in self.by_field.get(record_key(row),()):
                if self.items[j][:2]==[row.doc,row.page]:
                    positions[j]=i
        if not positions:
            return {}
        values=self.matrix[list(positions)] @ (self.index.embed(query) if vector is None else vector)
        scores={}
        for i,v in zip(positions.values(),values):
            scores[i]=max(scores.get(i,0.),float(v))
        return scores

    def search(self, vector, provider):
        if not self.items:
            return [],{}
        ranks=self.matrix @ vector
        order=np.argsort(-ranks,kind='stable')
        fields={}
        pages={}
        hidden=getattr(getattr(self.index,'web',None),'hidden',())
        checked=0
        threshold=.46
        per_page=defaultdict(int)
        for i in order:
            if checked==64 or ranks[i]<threshold:
                break
            d,n,kind,digest=self.items[i]
            if d in hidden:
                continue
            if per_page[d,n]>=8:
                continue
            if kind=='field':
                j=provider.field_keys.get(digest)
                if j is None:
                    continue
                if getattr(provider,'rows',None) and getattr(provider.rows[j],'document_only',False):
                    continue
                fields.setdefault(j,float(ranks[i]))
            elif self.index.catalog.rows.get(d,{}).get('sha256')==digest and kind == 'native':
                pages.setdefault((d,n,kind),float(ranks[i]))
            else:
                continue
            if not checked:
                threshold=max(threshold,ranks[i]-.13)
            per_page[d,n]+=1
            checked+=1
        # Include existing dense-only matches too, independently of exact term counts.
        original=self.index.matrix[self.index.split:] @ vector
        withheld=getattr(self.index,'withheld_ordinals',())
        checked=0
        for j in np.argsort(-original,kind='stable'):
            if original[j]<.46:
                break
            if self.index.split+j in withheld:
                continue
            if checked==32:
                break
            row=self.index.rows[self.index.split+j]
            d=row['doc']
            if d in hidden:
                continue
            checked+=1
            if self.index.catalog.rows[d]['media_type']=='application/pdf':
                for n in row['pages']:
                    pages.setdefault((d,n,'native'),float(original[j]))
        return sorted(pages,key=lambda p:-pages[p])[:5],fields


def copy_for_comparison(edition, state, cache):
    """Give the standalone paired CLI the same archive as the managed Reader."""
    with closing(sqlite3.connect((edition/'research.sqlite3').resolve().as_uri()+
                                 '?mode=ro&immutable=1',uri=True)) as db:
        settings = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])
    stem = 'archive-pages-' + key(settings['signature'])
    checksums = {}
    for ext in ('.sqlite3', '.npz'):
        source = state / (stem + ext)
        if source.is_symlink():
            raise ValueError('Unexpected archive link')
        if not source.exists():
            continue
        target = Path(cache) / source.name
        with source.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src,dst)
        with target.open('rb') as f:
            checksums[ext] = file_digest(f,'sha256').hexdigest()
    return checksums


def withheld_ordinals(index):
    """Exclude legacy passages intersecting refused pages before shortlist limits.

    An ordinary source may straddle several physical pages. If one is
    withheld the combined passage cannot be cited. Independently indexed
    visible pages of the same file remain discoverable. This is exclusion
    only. Every proposed citation still has to pass the live source checks.
    """
    signature = getattr(index, 'settings', {}).get('signature')
    if not signature or not hasattr(index.catalog, 'cache'):
        return frozenset()
    path = destination(index.catalog, signature)
    if path.is_symlink() or not path.is_file():
        return frozenset()
    blocked = defaultdict(set)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            if db.execute('SELECT binding FROM metadata').fetchall() != [(key(signature),)]:
                return frozenset()
            for doc, n, digest in db.execute("""SELECT p.doc,p.number,f.sha FROM pages p
                        JOIN files f ON f.doc=p.doc WHERE p.kind='withheld'"""):
                if index.catalog.rows.get(doc,{}).get('sha256') == digest:
                    blocked[doc].add(n)
    except sqlite3.Error:
        return frozenset()
    return frozenset(i for doc, pages in blocked.items() for i in index.documents.get(doc, ())
                     if not pages.isdisjoint(index.rows[i]['pages']))


def page_gap(index, doc, number):
    """Describe a limitation of the selected page without reading its search keys."""
    signature = getattr(index, 'settings', {}).get('signature')
    catalog = getattr(index, 'catalog', None)
    if not signature or not hasattr(catalog, 'cache') or type(number) is not int or number < 1:
        return
    meta = catalog.rows.get(doc)
    if (not meta or meta['retrieval_status'].startswith(('sealed', 'excluded'))
            or doc in getattr(getattr(index, 'web', None), 'hidden', ())):
        return
    path = destination(catalog, signature)
    if path.is_symlink() or not path.is_file():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)) as db:
            if db.execute('SELECT binding FROM metadata').fetchall() != [(key(signature),)]:
                return
            row = db.execute("""SELECT p.kind FROM pages p JOIN files f ON p.doc=f.doc
                                WHERE p.doc=? AND p.number=? AND p.number<=f.pages AND f.sha=?""",
                             (doc, number, meta['sha256'])).fetchone()
    except sqlite3.Error:
        return
    if not row:
        return
    if row[0] == 'withheld' or not sp.eligible(catalog, doc, [number]):
        return 'page_verification'
    return {'external_frame':'external_frame', 'empty_collection':'empty_collection',
            'blank':'blank_page', 'navigation':'navigation_only', 'no_searchable_text':'page_unreadable',
            'no_text_layer':'page_unreadable', 'separate_reader':'page_unreadable'}.get(row[0])


def locate(index, words, *, subject=None, limit=8, publications=False):
    """Distinct, untrusted locations only. Relevance cannot confer admission."""
    catalog = index.catalog
    signature = getattr(index, 'settings', {}).get('signature')
    if not signature or not hasattr(catalog, 'cache'):
        return []
    path = destination(catalog, signature)
    if path.is_symlink() or not path.is_file():
        return []
    def literal_word(w):
        # Keep the punctuation of printed amounts and decimal quantities.
        # Only complete numbers and words may enter an FTS expression.
        return w.isalnum() or re.fullmatch(r'\d+(?:[.,]\d+)+',w)
    sequence = [w for w in words if literal_word(w) and len(w)<=48 and (len(w)>1 or w.isdigit())][:40]
    words = list(dict.fromkeys(sequence))
    forms = {w:{v for v in sp.forms(w) if literal_word(v) and (len(v)>=3 or v==w)} for w in words}
    if not words:
        return []
    expression = ' OR '.join('"'+v+'"' for v in sorted(set.union(*forms.values())))
    sql = """SELECT p.doc, p.number, p.kind, f.sha, l.title, l.body, l.variants, rank
             FROM lookup AS l JOIN pages AS p ON p.rowid=l.rowid JOIN files AS f ON f.doc=p.doc
             WHERE lookup MATCH ?
             AND rank MATCH 'bm25(1.25,1,0.22)'"""
    sql+=(" AND p.kind IN ('record','navigation','export')" if publications else " AND p.kind='native'")
    # The title and expanded forms are useful in a broad search. For a
    # quoted name, clause or reference, also look for the printed sequence
    # in the body itself before truncating a large set of lexical matches.
    literal = ' '.join(sequence)
    hidden = getattr(getattr(index,'web',None),'hidden',())
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            if db.execute('SELECT binding FROM metadata').fetchall() != [(key(signature),)]:
                return []
            if hidden:
                db.create_function('admitted',1,lambda doc:int(doc not in hidden))
                sql+=' AND admitted(p.doc)'
            rows = db.execute(sql+' ORDER BY rank LIMIT 64',(expression,)).fetchall()
            if subject:
                rows += db.execute(sql+' AND p.doc=? ORDER BY rank LIMIT 6',(expression,subject)).fetchall()
            if len(words)>=2 and len(rows)>=64:
                rows += db.execute(sql+' ORDER BY rank LIMIT 12',('body:"'+literal+'"',)).fetchall()
    except sqlite3.Error:
        # A missing or damaged local accelerator cannot make evidence.
        return []
    ranked = {}
    for doc,n,kind,digest,title,body,extra,rank in rows:
        record = catalog.rows.get(doc, {})
        if (not record or record.get('sha256') != digest or not record.get('media_type')
                or (record['media_type'] in MEDIA)==publications
                or doc in hidden or record.get('retrieval_status','').startswith(('sealed','excluded'))):
            continue
        printed = set(body.split())
        caption = set(title.split())
        broad = printed | caption | set(extra.split())
        matched = {w for w,v in forms.items() if not v.isdisjoint(broad)}
        # A title locates the publication. A match in the body locates the page.
        field = {w for w in matched if not forms[w].isdisjoint(printed)}
        lexical = {w for w in matched if w in printed or w in caption}
        number = any(w[0].isdigit() and len(w)>=3 and not re.fullmatch(r'(19|20)\d\d',w) for w in lexical)
        if not field or (len(matched)<2 and not number):
            continue
        text, heading = ' '+body+' ', ' '+title+' '
        phrase = sum((' '+a+' '+b+' ') in text or (' '+a+' '+b+' ') in heading
                     for a,b in zip(sequence,sequence[1:]) if a in lexical and b in lexical)
        quoted = len(words)>1 and ' '+literal+' ' in text
        score = (math.log1p(max(0,-rank)) + len(matched) + len(lexical)
                 + .7*len(field) + 2*phrase + 2*number + 4*(doc==subject) + len(words)*quoted)
        ranked[doc,n,kind] = max(score,ranked.get((doc,n,kind),0))
    counts = Counter()
    locations = []
    for loc in sorted(ranked, key=lambda item:(-ranked[item],item)):
        d,n,kind = loc
        if counts[d] >= (3 if d==subject else 2):
            continue
        counts[d] += 1
        locations.append(loc)
        if len(locations) == limit:
            break
    return locations


def searchable(lines):
    # Keep discovery local. Exclude form blanks, personal identifiers and
    # e-mail addresses even from the index. Keys cannot be used as evidence.
    def tokens(line):
        text=unicodedata.normalize('NFKC',line).casefold()
        if paper.SENSITIVE.search(text) or '@' in text:
            return ()
        text=re.sub(r'[\u0591-\u05bd\u05bf-\u05c2\u05c4-\u05c5\u05c7]', '', text)
        # Match the reader's Hebrew word boundaries and retain single
        # digits, including the number in an address, clause or table.
        text=re.sub(r"""(?<=[א-ת])["'׳״’](?=[א-ת])""",'',text)
        return re.findall(r'[^\W\d_]+|\d+(?:[.,]\d+)*',text)
    return ' '.join(w for line in lines for w in tokens(line)
                    if len(w)<=48 and not (w.isdigit() and len(w)>=9))


def separate_reader(info):
    """The signed edition may carry reviewed excerpts produced elsewhere."""
    return (info.get('media_type','').startswith('image/') or
            info.get('retrieval_status') in ('image_only_needs_text', 'reviewed_ocr_excerpt_indexed'))


def read_keys(page):
    """Read only visible native glyphs. Never decode images or infer their contents."""
    operations = page.get_bboxlog()
    if not operations:
        return 'blank', ''
    if any(kind == 'fill-image' for kind,_ in operations) and len(page.get_text().strip()) < 25:
        # A page number or short caption is not a usable text layer.
        return 'no_text_layer', ''
    def lines():
        for _,s in paper.lines(page):
            if '@' not in s:
                yield s
            elif ' · ' in s and not paper.SENSITIVE.search(s):
                # Public headings and roles in a widely spaced table row
                # remain searchable. Never index the contact or number cells.
                for cell in s.split(' · '):
                    if '@' not in cell and not any(c.isdigit() for c in cell):
                        yield cell
    body = searchable(lines())
    if body:
        return 'native', body
    if not any(kind == 'fill-text' for kind,_ in operations):
        return 'no_text_layer', ''
    return 'no_searchable_text', ''


def build(catalog, signature, publications):
    path = destination(catalog, signature)
    if path.exists():
        raise FileExistsError(path)
    work = path.with_suffix('.building')
    with closing(sqlite3.connect(work)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS files(doc TEXT PRIMARY KEY, sha TEXT, pages INTEGER);
            CREATE TABLE IF NOT EXISTS pages(doc TEXT, number INTEGER, kind TEXT, words INTEGER,
                                             PRIMARY KEY(doc,number));
            CREATE VIRTUAL TABLE IF NOT EXISTS lookup USING fts5(title, body, variants);
        """)
        done = dict(db.execute('SELECT doc,sha FROM files'))
        docs = {d:p['sha256'] for d,p in publications.items() if p['mime'] in MEDIA
                and catalog.rows[d]['retrieval_status']!='excluded_preview_metadata'}
        if any(docs.get(d) != digest for d,digest in done.items()):
            raise ValueError('Unfinished index belongs to another publication')
        for d,digest in sorted(docs.items(), key=lambda item: catalog.rows[item[0]]['retrieval_status'] == 'image_only_needs_text'):
            if d in done:
                continue
            info = catalog.rows[d]
            if digest != info['sha256'] or info['retrieval_status'].startswith(('excluded','sealed')):
                raise ValueError('Source not admitted')
            original, media, actual = catalog.source(d)
            with original.open('rb') as f:
                if media not in MEDIA or actual != digest or file_digest(f,'sha256').hexdigest() != digest:
                    raise ValueError('Changed original')
            separate = separate_reader(info) or media != 'application/pdf'
            title = searchable([info['title']])
            with db, pymupdf.open(original) as pdf:
                # The catalog checks every page once and caches the decisions
                # against the verified file. Refused pages are never decoded.
                if media == 'application/pdf':
                    catalog.eligible(d, list(range(1, len(pdf)+1)))
                for n in range(1, len(pdf)+1):
                    kind, body = 'withheld', ''
                    if catalog.eligible(d, [n]):
                        if separate:
                            kind = 'separate_reader'
                        else:
                            try:
                                kind, body = read_keys(pdf[n-1])
                            except (OSError, RuntimeError, ValueError) as exc:
                                kind = 'failed_' + type(exc).__name__
                    add_keys(db,d,n,kind,title,body)
                db.execute('INSERT INTO files VALUES(?,?,?)', (d,digest,len(pdf)))
            done[d] = digest
            print(json.dumps({'files':len(done),'total':len(docs),'pages':db.execute(
                'SELECT count(*) FROM pages').fetchone()[0]}),flush=True)
        if done != docs or db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise ValueError('Incomplete page index')
        db.execute("INSERT INTO lookup(lookup) VALUES('integrity-check')")
        db.execute('CREATE TABLE metadata(binding TEXT)')
        db.execute('INSERT INTO metadata VALUES(?)',(key(signature),))
        db.commit()
        counts = dict(db.execute('SELECT kind,count(*) FROM pages GROUP BY kind'))
    os.replace(work,path)
    return counts


def main():
    import argparse
    import sys
    sys.path.insert(0, str(Path(__file__).parent/'deployment/macos'))
    from resident_catalog import ResidentCatalog
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--edition', type=Path, required=True)
    parser.add_argument('--state', type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    root = args.edition.resolve()
    with closing(sqlite3.connect((root/'research.sqlite3').as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        sig = json.loads(db.execute('SELECT data FROM settings').fetchone()[0])['signature']
    for name in ('corpus.sqlite3','official-sources.zip'):
        with (root/name).open('rb') as f:
            if file_digest(f,'sha256').hexdigest() != sig[name]:
                raise ValueError('Research index and originals differ')
    with closing(sqlite3.connect((root/'corpus.sqlite3').as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        city, = db.execute('SELECT DISTINCT municipality FROM documents').fetchall()
    cat = ResidentCatalog(root, args.state.resolve(), city[0])
    print(json.dumps(build(cat, sig, json.loads((root/'publishers.json').read_bytes()))), flush=True)


if __name__ == '__main__':
    main()
