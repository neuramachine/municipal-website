"""Select original source units for the opt-in resident index. No resident query log."""
from collections import defaultdict
from contextvars import ContextVar
from hashlib import file_digest
import json
import re
import unicodedata

import numpy as np
import pymupdf

import answer_deadline
import source_passages as sp

# The comparison harness can capture one request without sharing traces between users.
trace = ContextVar('selection_trace', default=None)
DASHES = str.maketrans('־‐‑‒–—−⁄', '-------/')
NUMBER = re.compile(r'(?<![a-z0-9])(?:[a-z]+[-/])?\d+(?:[-/]\d+)*(?:[-/][a-z]+)?(?![a-z0-9])')
CONTACT = re.compile(r'(?<!\d)(?:\*\d{3,6}|\d{3,6}\*|(?:\d[- ]?){8,11})(?!\d)')
YEAR = re.compile(r'(?:19|20)\d{2}')
# The existing passage index recognizes these structural markers in meeting minutes.
DECISION = re.compile(r'^\s*:?\s*(?:החלטה|decision)\b', re.I)


def normalize(text):
    text = unicodedata.normalize('NFKC',text).casefold().translate(DASHES)
    return re.sub(r'(?<=\d)\s*([/-])\s*(?=\d)', r'\1', text)


def identifiers(text):
    # Match whole fields. Neither a component nor a substring can replace a file number.
    return {v for v in NUMBER.findall(normalize(text))
            if ('/' in v or '-' in v or len(v) >= 3) and not YEAR.fullmatch(v)}


def contacts(text):
    return {re.sub(r'\D','',m.group()) for m in CONTACT.finditer(text)}


def terms(text, scope=()):
    return {w for w in sp.tokens(text) if len(w)>1 and w.isalpha()
            and w not in sp.QUESTION_WORDS and w not in scope and w not in sp.MONTHS and w[1:] not in sp.MONTHS
            and not sp.forms(w).intersection(scope)}


def overlap(words, text):
    tokens = sp.vocabulary(text)
    return {w for w in words if sp.forms(w) & tokens}


def original_lines(text):
    """Use rows, not overlapping directory blocks. Preserve field labels within a row."""
    for line in text.splitlines():
        if ' | ' in line:
            yield line
            continue
        # Some directories flatten successive cards into one line. An email ends
        # a card. Without emails, retain the words preceding each phone number.
        card = re.sub(r'(\S+@\S+)\s+', r'\1\n', line)
        for entry in card.splitlines():
            start = 0
            for number in CONTACT.finditer(entry):
                value = entry[start:number.end()].strip()
                if any(c.isalpha() for c in value):
                    yield value
                start = number.end()
            if not start:
                yield entry


def minutes(path, pages, words, exact, months, years, title=""):
    """Pair a subject-bearing numeric turn and its own vote, never the next motion."""
    turns, date, last = [], '', None
    with pymupdf.open(path) as pdf:
        # Some minutes date only the cover. Cite it when it supplies the date.
        cover = sp.compact(pdf[0].get_text()[:180])
        cover_months = sp.query_months(cover)
        # A meeting identifier belongs to the document only if the original
        # cover confirms the catalogue title. Other IDs must occur in the vote.
        heading = cover[:100].rsplit(' ', 1)[0]
        document_ids = exact & identifiers(title) & identifiers(heading)
        for page in sorted(set(pages)):
            if not 1 <= page <= len(pdf):
                continue
            if last is not None and page != last+1:
                turns.clear()
            last = page
            blocks = pdf[page-1].get_text('blocks', sort=True)
            for pos,block in enumerate(blocks):
                text = sp.compact(block[4])
                if not text or not re.search(r'[a-zA-Zא-ת]', text):
                    continue
                if block[1] < pdf[page-1].rect.height * .18 and sp.date_context(text):
                    date = text
                    continue
                if DECISION.match(text):
                    # A trailing short final line may be a separate PDF block.
                    if pos+1 < len(blocks):
                        end = sp.compact(blocks[pos+1][4])
                        if end.startswith('.') and len(end)<60 and ':' not in end:
                            text += ' ' + end
                    # A turn can wrap onto several physical lines. The vote and
                    # the amount must share the topic, in this order, on linked pages.
                    subject = overlap(words,text)
                    options = []
                    for number,turn in turns:
                        common = overlap(subject,turn)
                        if len(common) >= 2 and re.search(r'\d',turn):
                            options.append((len(common), number, turn))
                    context = sp.date_context(date) or cover_months
                    header = date or (cover if cover_months else '')
                    if document_ids:
                        header = heading
                    if (exact <= (identifiers(text) | document_ids) and (not months or months & context)
                            and (not years or years & {y for y,m in context})):
                        used = {page}
                        if document_ids or (not date and header):
                            used.add(1)
                        if options:
                            _,number,turn = max(options,key=lambda x:x[0])
                            used.add(number)
                            # Open the amount page first. Preserve the vote and
                            # original cover as supporting physical pages.
                            yield [number, *sorted(used - {number})], ' '.join((header,turn,'…',text)).strip()
                        elif len(subject)>=2 and re.search(r'\d',text):
                            # The resolution can state the amount itself.
                            yield sorted(used), ' '.join((header,text)).strip()
                    turns.clear()
                elif re.match(r'^\s*:|^[^:]{1,45}:',text):
                    turns.append((page,text))
                elif turns and turns[-1][0]==page:
                    turns[-1]=(page,turns[-1][1]+' '+text)


def number_index(db):
    numbers = defaultdict(set)
    for i,title,body in db.execute("SELECT rowid,title,body FROM items WHERE kind='source'"):
        for value in identifiers(title+' '+body):
            numbers[value].add(i-1)
    return numbers


def compact_unit(body, words):
    """Prefer a complete numbered paragraph or sentence over a character cut."""
    if len(body) <= 1440:
        return body
    parts = re.split(r'(?<=\.)\s+(?=\d+\.\d+\s)|(?<=[.!?])\s+(?=[^\d])',body)
    if len(parts)==1:
        return ''
    # The trailing fragment of an overlapping window can be incomplete.
    complete = parts[:-1]
    pivot = max(range(len(complete)),key=lambda i:len(overlap(words,complete[i])))
    if not overlap(words,complete[pivot]):
        return ''
    return complete[pivot]


def select(index, db, query, scope, ranked, select_sources):
    dense, lexical, scores, weights = ranked
    report = trace.get()
    if report is None:
        report = {}
    words = terms(query,scope)
    exact = identifiers(query)
    years = {int(v) for v in NUMBER.findall(normalize(query)) if YEAR.fullmatch(v)}
    months = sp.query_months(query)
    report.update(identifiers=sorted(exact),years=sorted(years),linked=[],rejections=[],
                  shortlist=[],selector_input=[],raw_selector_output=None,final=[])
    def reject(item,reason):
        report['rejections'].append([item,reason])

    def order(values):
        return [int(n)+index.split for n in np.argsort(-values[index.split:],kind='stable')[:48]]
    pool = dict.fromkeys(order(scores)+order(dense)[:12]+order(lexical+.2*dense)[:12])
    if exact:
        matching = set.intersection(*(index.numbers.get(v,set()) for v in exact))
        pool.update(dict.fromkeys(sorted(matching,key=lambda i:(-scores[i],i))[:40]))
    else:
        matching = None
    # Reserve original passages from the strongest research links independently
    # of the global shortlist. Reference text is never returned as a passage.
    linked = defaultdict(list)
    anchors = []
    anchored = set()
    # Include optional decision-to-question routing when selecting citation anchors.
    research_scores = (scores[:index.split] if getattr(index, 'enrichment', None) is not None
                       else dense[:index.split]+.22*lexical[:index.split])
    for rank,n in enumerate(np.argsort(-research_scores,kind='stable')[:8]):
        kind,key,title,body,details = db.execute(
            'SELECT kind,id,title,body,details FROM items WHERE rowid=?',(int(n)+1,)).fetchone()
        metadata = json.loads(details)['metadata']
        date = metadata.get('observed') or metadata.get('date') or ''
        strength = len(overlap(words,title+' '+body))
        links = index.links[n]
        report['linked'].append(dict(kind=kind,id=key,score=float(research_scores[n]),links=links,date=date))
        if not strength or len(links)>16:
            continue
        for doc,pages in links:
            ids = [j for j in index.documents.get(doc,()) if not pages or set(pages)&set(index.rows[j]['pages'])]
            if not ids:
                continue
            if kind in ('decision','event') and pages and (rank<3 or exact & identifiers(title+' '+body)):
                anchors.append((doc,pages,date,key))
                anchored.update((doc,p) for p in pages)
            for j in sorted(ids,key=lambda i:-scores[i])[:24]:
                linked[j].append((rank,kind,contacts(body),key))
                pool[j]=None

    service = any(rank==0 and kind=='service-question'
                  for entries in linked.values() for rank,kind,*_ in entries)
    verified = {}
    def verify(doc):
        if doc not in verified:
            answer_deadline.remaining()
            path, mime, digest = index.catalog.source(doc)
            with path.open('rb') as stream:
                if digest != index.catalog.rows[doc]['sha256'] or file_digest(stream,'sha256').hexdigest()!=digest:
                    raise ValueError('Changed original')
            verified[doc] = path,mime
        return verified[doc]

    units = {}
    def add(doc,pages,body,unit,score,via,structured=False):
        title = index.catalog.rows[doc]['title'][:90]
        text = ' '.join(('[עמודים '+', '.join(map(str,pages))+'] '+body).split())
        if not body or len(text)>1500:
            reject(via,'unit exceeds answer budget')
            return
        key = (doc,tuple(pages),text)
        item = dict(ident=doc,title=title,page=pages[0],pages=pages,body=text,unit=unit,score=float(score))
        if key not in units or units[key][0]['score'] < score:
            units[key] = (item,via,structured)

    # A different formulation can suggest an official excerpt, but only the
    # ordinary source selector and grounded answer model may accept it.
    if (select_sources and getattr(index,'enrichment',None) is not None and
            not NUMBER.search(normalize(query)) and not months):
        from official_pages import related
        for doc,sha,page,quote in related(index.enrichment.pointers,words):
            if index.catalog.rows[doc]['sha256']==sha:
                add(doc,[page],quote,'official_candidate',1.65,'reviewed web listing')

    # A vote can also be retrieved directly, without a linked research entry.
    # Only look one page back for a preceding turn in the same document.
    for i in list(pool)[:16]:
        row = index.rows[i]
        if row['unit'] != 'text' or (matching is not None and i not in matching):
            continue
        body, = db.execute('SELECT body FROM items WHERE rowid=?',(i+1,)).fetchone()
        if not re.search(r'(?i)(?:^|\s):?(?:החלטה|decision)\b',body):
            continue
        if len(overlap(words,body))<2:
            continue
        doc = row['doc']
        for p in row['pages']:
            if (doc,p) not in anchored:
                anchors.append((doc,[p-1,p] if p>1 else [p],'',i+1))
                anchored.add((doc,p))

    for doc,pages,date,key in anchors:
        if len(pages)>8 or (years and date and date[:4].isdigit() and int(date[:4]) not in years):
            reject(key,'outside date or page scope')
            continue
        path,mime = verify(doc)
        if path.suffix.lower()=='.pdf' or mime=='application/pdf':
            for used,body in minutes(path,pages,words,exact,months,years,index.catalog.rows[doc]['title']):
                add(doc,used,body,'decision',2+len(overlap(words,body))/max(1,len(words)),key,True)

    for i in pool:
        row = index.rows[i]
        doc = row['doc']
        report['shortlist'].append(dict(row=i+1,doc=doc,pages=row['pages'],score=float(scores[i]),
            dense=float(dense[i]),lexical=float(lexical[i]),via=[l[3] for l in linked[i]]))
        if matching is not None and i not in matching:
            reject(i+1,'missing exact identifier')
            continue
        title,body = db.execute('SELECT title,body FROM items WHERE rowid=?',(i+1,)).fetchone()
        dates = sp.date_context(body)
        observed = {int(t) for t in YEAR.findall(title+' '+body)} | {y for y,m in dates}
        if (years and not years & observed) or (months and not months & dates):
            reject(i+1,'requested date absent')
            continue
        web = row['web'] and row['unit']=='html'
        boost = max((.14/(1+rank) for rank,*_ in linked[i]),default=0)
        contact = False
        if web and not years and not exact:
            for line in original_lines(body):
                phones = contacts(line)
                if not phones:
                    continue
                direct = any(rank < 3 and kind=='service-question' and phones & refs
                             for rank,kind,refs,_ in linked[i])
                # Use content words rather than the repeated column headings.
                content = re.sub(r'(?:^|\|)\s*[^|=]+? = ', ' ', line)
                hits = overlap(words,content)
                if not hits or (not direct and len(hits)<2):
                    continue
                # A matching number in research is a pointer only. The original
                # row must independently include both the target and the number.
                # A match on an adjacent pair of query terms (often a name)
                # outranks research references to general numbers on this page.
                tokens = sp.tokens(content)
                pairs = set(zip(tokens,tokens[1:]))
                asked = sp.tokens(query)
                phrase = any((a,b) in pairs and a in hits and b in hits
                             for a,b in zip(asked,asked[1:]))
                weight = sum(weights.get(w,1) for w in hits)
                quality = weight/max(1,sum(weights.get(w,1) for w in words))
                add(doc,row['pages'],line,'directory',
                    1.12 + quality + .4*phrase + .05*direct + .1*dense[i],i+1)
                contact = True
            if contact:
                continue
            if service and contacts(body):
                reject(i+1,'unrelated contact row')
                continue
        if exact and not exact <= identifiers(body):
            reject(i+1,'identifier in metadata only')
            continue
        matched = overlap(words,body)
        coverage = len(matched)/max(1,len(words))
        if not exact and (len(matched)<min(2,len(words)) or coverage<.35):
            reject(i+1,'insufficient subject coverage')
            continue
        if not exact and not years and not web and service:
            reject(i+1,'historical or undated archive for a current service')
            continue
        # A registered excerpt or table row is already an indivisible source
        # record. Do not follow it with an arbitrarily longer block.
        structured = bool(exact and row['unit'] in ('original','table','html') and matched and
                          (coverage>=.45 or len(exact)>=2))
        if structured and exact & identifiers(title):
            boost += .25
        if row['unit']=='html' and ' | ' in body:
            lines = [l for l in body.splitlines() if ' | ' in l and exact <= identifiers(l)]
            if not lines:
                reject(i+1,'no single matching table row')
                continue
            body = max(lines,key=lambda l:len(overlap(words,l)))
        if row['unit']=='original' and '], [' in body:
            # Register exports may include many adjacent records in one window.
            records = re.findall(r'\[[^\[\]]+\]',body)
            rows = [r for r in records if exact and exact <= identifiers(r)]
            if len(rows)!=1:
                reject(i+1,'ambiguous or fragmented register rows')
                continue
            body = rows[0]
            structured = False
        if row['unit']=='text' and re.search(r'(?i)(?:^|\s):?(?:החלטה|decision)\b',body):
            reject(i+1,'unbounded decision')
            continue
        if row['unit']=='text':
            body = compact_unit(body, words)
        if not body or not exact <= identifiers(body):
            reject(i+1,'no intact evidence unit')
            continue
        if not exact and len(words)>=3:
            distinctive = sorted(words,key=lambda w:(-weights.get(w,7),w))[:2]
            if not overlap(distinctive,body) and coverage < .6:
                reject(i+1,'distinctive subject absent')
                continue
        if not exact and len(overlap(words,body))<min(2,len(words)):
            reject(i+1,'subject lost at unit boundary')
            continue
        add(doc,row['pages'],body,row['unit'],scores[i]+boost+.1*coverage,i+1,structured)

    ordered = sorted(units.values(),key=lambda u:-u[0]['score'])
    report['units'] = [dict(doc=u['ident'],via=via,unit=u['unit'],score=u['score'],structured=strong)
                       for u,via,strong in ordered]
    if not ordered:
        report['outcome']='no eligible source unit'
        return []
    best,_,strong = ordered[0]
    choices = []
    seen = set()
    for item,origin,_ in ordered:
        # Never reintroduce a broad window around a more specific unit.
        if best['unit']=='directory' and item['unit']!='directory':
            reject(origin,'not a directory row')
            continue
        if ((item['ident'] in seen and item['unit']!='directory')
                or item['body'] in {c['body'] for c in choices}):
            reject(origin,'duplicate or less specific unit')
            continue
        if len(choices)>=4 or (choices and sum(len(c['body']) for c in choices)+len(item['body'])>3100):
            reject(origin,'selector budget')
            continue
        verify(item['ident'])
        seen.add(item['ident'])
        choices.append(item)
    if best['unit']=='directory':
        # The answer call arbitrates between complete rows, including rows in
        # the same document. Never ask a second model to rewrite the contact.
        report['outcome']='directory choices'
        result=choices
    elif strong and all(u['body']==best['body'] or u['score']<best['score']-.04 for u,_,_ in ordered):
        report['outcome']='structured unit'
        for item in choices[1:]:
            reject(item['ident'],'lower ranked than a structured match')
        result = [best]
    elif select_sources:
        candidates = [[i,c['title'],c['body']] for i,c in enumerate(choices,1)]
        report['selector_input']=candidates
        chosen=select_sources(query,candidates)
        report['raw_selector_output']=chosen
        valid = [i for i in chosen if type(i) is int and 1<=i<=len(choices)] if isinstance(chosen,list) else []
        for i in range(1,len(choices)+1):
            if i not in valid:
                reject(i,'not selected by model')
        result = [choices[i-1] for i in dict.fromkeys(valid)][:4]
        report['outcome']='model selection' if result else 'selector abstained'
    else:
        report['outcome']='ranked sources'
        result=choices
    report['final']=result
    return result
