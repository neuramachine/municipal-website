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
import answer_timing
import source_passages as sp

# The comparison harness can capture one request without sharing traces between users.
trace = ContextVar('selection_trace', default=None)


def trace_packet(channel, locations):
    """Request-local provenance for the offline comparison, never model input."""
    record=trace.get()
    if record is not None:
        record.setdefault('packets',[]).append(dict(
            step=len(record.get('model_steps',())),channel=channel,locations=list(locations)))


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
    heading_text = ''
    date_page = None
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
                heading_text, date, date_page = '', '', None
            last = page
            heading_text = ''  # A heading quoted with a turn must be on its physical page.
            blocks = pdf[page-1].get_text('blocks', sort=True)
            for pos,block in enumerate(blocks):
                text = sp.compact(block[4])
                if not text or not re.search(r'[a-zA-Zא-ת]', text):
                    continue
                if block[1] < pdf[page-1].rect.height * .18 and sp.date_context(text):
                    date, date_page = text, page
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
                    for number,turn,topic in turns:
                        # A numbered motion heading disambiguates otherwise
                        # identical subjects. Never transfer its value to a
                        # different numbered resolution on the same subject.
                        keys = identifiers(topic)
                        if keys and not keys <= identifiers(text):
                            continue
                        common = overlap(subject,turn)
                        if topic:
                            turn = topic+' '+turn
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
                        elif date_page:
                            used.add(date_page)
                        if options:
                            # Equally strong turns with different figures need
                            # review, not a tie broken by position in the file.
                            strongest = max(n for n,_,_ in options)
                            candidates = [(p,t) for n,p,t in options if n==strongest]
                            if len({tuple(NUMBER.findall(t)) for _,t in candidates})>1:
                                turns.clear()
                                heading_text = ''
                                continue
                            number,turn = candidates[0]
                            used.add(number)
                            # Open the amount page first. Preserve the vote and
                            # original cover as supporting physical pages.
                            yield [number, *sorted(used - {number})], ' '.join((header,turn,'…',text)).strip()
                        elif len(subject)>=2 and re.search(r'\d',text):
                            # The resolution can state the amount itself.
                            yield sorted(used), ' '.join((header,text)).strip()
                    turns.clear()
                    heading_text = ''
                elif re.match(r'^\s*:|^[^:]{1,45}:',text):
                    turns.append((page,text,heading_text))
                elif (identifiers(text) and len(overlap(words,text))>=2
                      and len(text)<140 and re.search(r'\d\s*[-–—]',text)):
                    heading_text = text
                    turns.clear()
                elif turns and turns[-1][0]==page:
                    turns[-1]=(page,turns[-1][1]+' '+text,turns[-1][2])


def number_index(db):
    numbers = defaultdict(set)
    for i,title,body in db.execute("SELECT rowid,title,body FROM items WHERE kind='source'"):
        for value in identifiers(title+' '+body):
            numbers[value].add(i-1)
    return numbers


def complete_blocks(body, original):
    """Extract whole sentences that intersect this window, including its edges."""
    text, window = sp.compact(original), sp.compact(body)
    start = text.find(window)
    if start < 0 or not window or text.find(window,start+1)>=0:
        return []
    end = start + len(window)
    # Keep decimals, dates and numbered headings intact. A source boundary
    # also completes a sentence, including a page without final punctuation.
    edges = [0, *(m.end() for m in re.finditer(r'(?<!\b\w)[.!?]\s+(?!\d+[.)])',text)), len(text)]
    return [text[a:b].strip() for a,b in zip(edges,edges[1:])
            if a<end and b>start and text[a:b].strip()]


def original_blocks(catalog, hit):
    """Recheck the two edges of a retrieved window against its own physical pages."""
    path, mime, _ = catalog.source(hit['ident'])
    if mime=='application/pdf':
        with pymupdf.open(path) as pdf:
            text=' '.join(pdf[n-1].get_text() for n in hit['pages'])
    elif mime=='text/html':
        parsed=sp.source_html.read(path.read_text(errors='replace'))
        text=parsed['text'] if parsed else ''
    elif mime=='text/plain':
        text=path.read_text(encoding='utf-8-sig')
    else:
        return []
    return complete_blocks(hit['body'],text)


HASH = re.compile(r'(?i)\b[0-9a-f]{64}\b')
QUARTER = re.compile(r'Q([1-4])[/.-](\d{4}|\d{2})(?!\d)', re.I)


def phrase(name, text):
    """Whole place/publisher phrase, allowing an attached Hebrew preposition."""
    parts, words = sp.tokens(name), sp.tokens(text)
    return bool(parts) and any(parts[0] in sp.forms(word) and
                               words[i+1:i+len(parts)] == parts[1:]
                               for i, word in enumerate(words))


def clean_excerpt(path, body, version):
    """Intersect an indexed window with the content region of a signed text export."""
    raw = path.read_text(encoding='utf-8')
    digest = version.get('publisher_sha256')
    if not digest or not HASH.fullmatch(digest) or raw.count(digest) != 1:
        return '', ''
    before, after = raw.split(digest)
    publisher = ''
    if version['kind'] == 'publisher_text_excerpt':
        header = before.splitlines()
        publisher = header[1].strip() if len(header)>1 else ''
        content = sp.compact(after)
    else:
        content = sp.compact(before.split('\n\n', 1)[0])
    if body in content:
        return publisher, body
    if digest in body:
        text = body.split(digest, 1)[1].strip() if after.strip() else content
        if text in content and text in body:
            return publisher, text
    return '', ''


def record_key(name):
    # Schema labels only. A count or date containing a number cannot be a key.
    return bool(re.search(r'(?:^|[_-])(?:id|code|key|number|no)$|(?:Id|ID|Code|Number)$|מזהה|מספר', name))


def records(path, version, exact, words, limit=4):
    """Read complete publisher rows, never the receipt or a fragment of JSON."""
    raw=path.read_text(encoding='utf-8-sig')
    key=version.get('publisher_sha256','')
    if not HASH.fullmatch(key) or raw.count(key)!=1:
        return
    header, data=raw.split(key)
    if not header.strip() or not data.startswith(('\n','\r')) or HASH.search(data):
        return
    try:
        obj=json.loads(data)
    except ValueError:
        return
    if isinstance(obj,dict):
        arrays=[v for v in obj.values() if isinstance(v,list)]
        if len(arrays)>1:
            return
        obj=arrays[0] if arrays else [obj]
    if not isinstance(obj,list):
        return
    found=[]
    keyed=0
    for row in obj:
        if not isinstance(row,dict):
            continue
        row=row.get('properties',row)
        if not isinstance(row,dict):
            continue
        if exact and not exact <= {normalize(str(v)) for k,v in row.items()
                                   if record_key(k) and type(v) in (str,int)}:
            continue
        keyed+=1
        fields=[json.dumps({k:v},ensure_ascii=False)[1:-1] for k,v in row.items()
                if not isinstance(v,(dict,list)) and v is not None and v!='']
        text=', '.join(fields)
        if not text or len(text)>sp.PASSAGE_CHARS or not exact<=identifiers(text):
            continue
        if not all(f in data for f in fields):
            continue
        found.append((len(overlap(words,text)),text,fields))
    if exact and keyed!=1:
        return
    for _,text,fields in sorted(found,key=lambda r:-r[0])[:limit]:
        yield text,fields


def vote_sections(path,pages,words):
    """Bound a vote by the next speaker, agenda item or separate appropriation."""
    from decision_synthesis import MONEY
    with pymupdf.open(path) as pdf:
        for number in pages:
            page=pdf[number-1]
            blocks=[sp.compact(b[4]) for b in page.get_text('blocks',sort=True)]
            for i,line in enumerate(blocks):
                if not DECISION.match(line.lstrip('. ')):
                    continue
                parts=[line]
                for part in blocks[i+1:]:
                    if not part:
                        continue
                    if (DECISION.match(part) or re.match(r'^(?:[:\[]|.{1,35}:\s|נוצר על ידי|מ שם תפקיד|עמוד\s*\d)',part)
                            or re.match(r'^\d+\s+[^\d]+(?:מועצה|בעד|נגד)',part)):
                        break
                    parts.append(part)
                body=' '.join(parts)
                # Keep non-financial resolutions and the roll call together.
                # Monetary evidence must use minutes() and its motion guards.
                if 32<=len(body)<=700 and not MONEY.search(body) and len(overlap(words,body))>=2:
                    yield number,body


def report_blocks(page, names, body):
    """Bind a metric to the caption below it in the same column and page scope."""
    blocks = page.get_text('blocks')
    if not blocks:
        return
    first = page.get_text('dict', flags=0)['blocks'][0]
    spans = [s for line in first.get('lines', []) for s in line['spans']]
    if not spans:
        return
    size = max(s['size'] for s in spans)
    heading = sp.compact(' '.join(s['text'] for s in spans if s['size'] >= .85*size))
    if len(heading)>120 or heading not in body or not any(phrase(n, heading) for n in names):
        return
    fields = []
    for prev, block in zip(blocks, blocks[1:]):
        value, label = sp.compact(prev[4]), sp.compact(block[4])
        quarter = QUARTER.search(value)
        height = block[3]-block[1]
        if (quarter and quarter.end()==len(value) and 2<=len(label.split())<=8
                and not re.search(r'[\d%₪]',label) and -height/2<=block[1]-prev[3]<=height
                and prev[0] <= (block[0]+block[2])/2 <= prev[2]):
            fact = quarter.group()+' '+label
            if fact in body:
                fields.append(('period', fact))
        elif 8<=len(label.split()) and len(label)<=320 and label in body and not re.search(r'[%₪\d]',label):
            fields.append(('clause', label))
    if any(kind=='period' for kind,_ in fields):
        return dict(heading=heading, fields=fields)


def complete_cell(page, window, words):
    """A cut-off paragraph may continue in the same cell, never across columns."""
    text = sp.compact(page.get_text())
    start = text.find(window)
    if start < 0 or text.count(window) != 1:
        return None
    end = start + len(window)
    matches = []
    for table in page.find_tables().tables:
        answer_deadline.remaining()
        for row in table.rows:
            for cell in row.cells:
                if not cell:
                    continue
                value = sp.compact(page.get_text(clip=cell))
                if not 80 <= len(value) <= 700 or text.count(value) != 1:
                    continue
                a = text.index(value)
                if (start <= a <= end-60 and end < a+len(value)
                        and len(overlap(words,text[a:end])) >= 2
                        and not HASH.search(value) and not re.search(r'(?i)(?:^|\s):?(?:החלטה|decision)\b',value)):
                    matches.append(value)
    return matches[0] if len(matches)==1 else None


def passage_layout(catalog, hit, words):
    """Preserve original line and column boundaries before composing a raw answer."""
    focus = hit['focus']
    path, mime, _ = catalog.source(hit['ident'])
    text = hit['body']
    if mime == 'text/plain':
        # Search only within the selected content. A repeated site title near
        # the end must not advance the cursor past earlier lines in this window.
        raw = path.read_text(encoding='utf-8-sig')
        content = sp.compact(raw)
        if content.count(text)==1:
            start = content.index(text)
            cursor = 0
            focus['lines'] = []
            for line in raw.splitlines():
                value = sp.compact(line)
                if not value:
                    continue
                if start<=cursor and cursor+len(value)<=start+len(text):
                    focus['lines'].append(value)
                cursor += len(value)+1
    elif mime == 'application/pdf' and hit['pages']==[hit['page']] and hit['unit']=='original':
        with pymupdf.open(path) as pdf:
            page = pdf[hit['page']-1]
            if QUARTER.search(text):
                # Never offer flattened slide text alongside a layout-bound field.
                focus['metrics'] = report_blocks(page, words, text) or {}
            elif len(text)>sp.PASSAGE_CHARS-80 and any(len(b)>700 for b in focus['blocks']):
                cell = complete_cell(page,text,words)
                if cell:
                    hit['body'] = cell
                    focus.update(blocks=[cell],cell=True)


def dated_pages(index, db, query, years, months, verify, projects=()):
    # A place can be shared by unrelated issues. Follow only that issue's own
    # signed document links, then require a matching heading on the physical page.
    candidates = {}
    for event, links in getattr(index, 'reports', ()):
        date = event.get('observed','')
        if not date or not re.fullmatch(r'\d{4}-\d\d-\d\d',date) or not event.get('issuer'):
            continue
        if years and int(date[:4]) not in years or months and (int(date[:4]),int(date[5:7])) not in months:
            continue
        place = index.places.get(event.get('issue'),'')
        names = [n.strip() for n in place.split('·') if 2<=len(sp.tokens(n))<=6]
        if event.get('issue') not in projects and not any(phrase(n,query) for n in names):
            continue
        # A page about a neighbourhood cannot identify a particular unit within it.
        if set(NUMBER.findall(normalize(query))) - set(NUMBER.findall(normalize(place+' '+date[:4]))):
            continue
        for doc, pages in links:
            for i in index.documents.get(doc,()):
                row = index.rows[i]
                if (row['unit']=='original' and len(row['pages'])==1 and row['pages'][0] in pages
                        and row['sha']==(event.get('source') or {}).get('sha')):
                    candidates[i] = (date, event, names, place)
    for i in sorted(candidates, key=lambda j:candidates[j][0], reverse=True)[:12]:
        date, event, names, place = candidates[i]
        row = index.rows[i]
        doc, page = row['doc'], row['pages'][0]
        body, = db.execute('SELECT body FROM items WHERE rowid=?',(i+1,)).fetchone()
        if not sp.eligible(index.catalog,doc,[page]) or len(body)>sp.PASSAGE_CHARS or not QUARTER.search(body) or not any(phrase(n,body[:120]) for n in names):
            continue
        path,mime = verify(doc)
        if mime != 'application/pdf':
            continue
        with pymupdf.open(path) as pdf:
            if 1<=page<=len(pdf):
                focus = report_blocks(pdf[page-1], names, body)
                if focus:
                    focus.update(date=date,issuer=event['issuer'],place=place,issue=event.get('issue'))
                    yield i, doc, page, body, focus


def competing_answer(best, choices, words):
    """A bounded motion is precise about the vote, not every subject it mentions."""
    if best['unit']!='decision':
        return False
    matched = overlap(words,best['body'])
    return any(len(overlap(words,c['body']))>len(matched)
               for c in choices if c['unit']!='decision')


def prefer_instructions(valid, choices, words):
    """Resolve a cross-family tie only for the same published contact channel."""
    if not valid:
        return valid
    first = choices[valid[0]-1]
    if first['unit'] not in ('html','official_candidate'):
        return valid
    def addresses(text):
        return contacts(text) | set(re.findall(r'[\w.+-]+@[\w.-]+\.[a-z]+',text.casefold()))
    common = addresses(first['body'])
    if not common:
        return valid
    for number in valid[1:]:
        other = choices[number-1]
        if (other['unit']=='refreshed_web' and not other['focus']['history']
                and len(overlap(words,other['title']))>len(overlap(words,first['title']))
                and any('(https://' in block and common & addresses(block)
                        for block in other['focus']['blocks'])):
            # A URL is only a ranking cue. Only the gateway can authorize an action.
            return [number, *[i for i in valid if i!=number]]
    return valid


def admitted_pool(index, dense, lexical, scores, exact):
    """Every way into the shortlist must honor the same excluded passages.

    Ranking the raw embedding and exact-number lists independently of the
    final score used to put suppressed rows back into the limited pool.
    """
    valid = np.isfinite(scores)
    candidates = np.flatnonzero(valid[index.split:]) + index.split
    def order(values, count):
        return candidates[np.argsort(-values[candidates],kind='stable')[:count]].tolist()
    pool = dict.fromkeys(order(scores,48)+order(dense,12)+order(lexical+.2*dense,12))
    matching = None
    if exact:
        matches = set.intersection(*(index.numbers.get(v,set()) for v in exact))
        matching = {i for i in matches if valid[i]}
        pool.update(dict.fromkeys(sorted(matching,key=lambda i:(-scores[i],i))[:40]))
    return pool, matching, valid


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

    pool, matching, admitted = admitted_pool(index, dense, lexical, scores, exact)
    # Reserve original passages from the strongest research links independently
    # of the global shortlist. Reference text is never returned as a passage.
    linked = defaultdict(list)
    anchors = []
    linked_terms = defaultdict(set)
    anchored = set()
    # Include optional decision-to-question routing when selecting citation anchors.
    research_scores = (scores[:index.split] if getattr(index, 'enrichment', None) is not None
                       else dense[:index.split]+.22*lexical[:index.split])
    context = getattr(index,'context',None)
    shortlist = context.expand(research_scores) if context else np.argsort(-research_scores,kind='stable')[:8]
    for rank,n in enumerate(shortlist):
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
            if kind in ('decision','event') and pages and (rank<3 or strength>=3 or exact & identifiers(title+' '+body)):
                anchors.append((doc,pages,date,key))
                anchored.update((doc,p) for p in pages)
            if pages and rank<3 and kind in ('question','part'):
                # Only question words shared by a linked title may help the
                # selector disambiguate scope. Do not copy any research prose.
                for page in pages:
                    linked_terms[doc,page].update(overlap(words,title))
            for j in sorted((i for i in ids if admitted[i]),key=lambda i:-scores[i])[:24]:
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

    if context:
        reviewed = context.collect(index,db,query,scores,years,months,verify)
        if reviewed is not None:
            report.update(outcome='reviewed research',final=reviewed)
            return reviewed

    web_index=getattr(index,'web',None)
    units = {}
    def add(doc,pages,body,unit,score,via,structured=False,*,title='',focus=None):
        if not sp.eligible(index.catalog,doc,pages) or HASH.search(body):
            reject(via,'source or page ineligible')
            return
        if web_index and doc in web_index.hidden:
            reject(via,'superseded or withdrawn web evidence')
            return
        title = title or index.catalog.rows[doc]['title'][:90]
        text = ' '.join(body.split())
        if not text or len(text)>sp.PASSAGE_CHARS:
            reject(via,'unit exceeds answer budget')
            return
        key = (doc,tuple(pages),text)
        item = dict(ident=doc,title=title,page=pages[0],pages=pages,body=text,unit=unit,score=float(score))
        if focus:
            item['focus'] = focus
        if key not in units or units[key][0]['score'] < score:
            units[key] = (item,via,structured)

    if not exact:
        for i,doc,page,body,focus in dated_pages(index,db,query,years,months,verify):
            title = ' · '.join([focus['date'],focus['issuer'],focus['place']])
            add(doc,[page],body,'report',1.8,i+1,title=title,focus=focus)

    # Reviewed additions compete in the same compact shortlist. Date, ID,
    # original bytes and municipal ownership stay bound to each candidate.
    if web_index:
        for hit in web_index.candidates(query,scope):
            add(hit['ident'],hit['pages'],hit['body'],hit['unit'],hit['score'],
                'approved refresh',False,title=hit['title'],focus=hit['focus'])

    # Optional offline indexes can nominate local originals, never free-form
    # answers or external URLs. Reuse the edition, ranking and citation gates.
    if (select_sources and getattr(index,'enrichment',None) is not None and
            not NUMBER.search(normalize(query)) and not months):
        from official_pages import related
        providers = (lambda q,terms: related(index.enrichment.pointers,terms),
                     *getattr(index,'passage_providers',()))
        for provider in providers:
            for doc,sha,page,quote in provider(query,words):
                row = index.catalog.rows.get(doc,{})
                if row.get('sha256')!=sha or row.get('retrieval_status','').startswith(('sealed','excluded')):
                    continue
                add(doc,[page],quote,'official_candidate',.64+.38*len(overlap(words,quote))/max(1,len(words)),'reviewed web listing')

    # Reuse the regular selector and its byte verification. Research links can
    # improve rank, but the candidate contains only the reviewed page text.
    recovered = getattr(getattr(index,'pdfs',None),'construction',None)
    if recovered and words and recovered.searchable(query):
        related_pages = {doc for item in report['linked'] for doc,pages in item['links'] if pages and 1 in pages}
        for r in recovered.rows:
            doc,body = r['doc'],r['body']
            src = index.catalog.rows.get(doc,{})
            if (src.get('sha256')!=r['sha'] or src.get('title')!=r['title']
                    or src.get('retrieval_status')!=r['status'] or src.get('media_type')!='application/pdf'
                    or not exact.issubset(identifiers(body))):
                continue
            if years and not years.issubset({int(y) for y in YEAR.findall(body)}):
                continue
            if months and not months.issubset(set(sp.date_context(body))):
                continue
            matched = len(overlap(words,body))
            strength = matched/len(words)
            if matched>=2 and strength>=.6 and overlap(words,r['scope']+' '+r['address']):
                add(doc,r['pages'],body,'reviewed_pdf',1+strength*.55+.1*(doc in related_pages),
                    'reviewed construction page')

    # A vote can also be retrieved directly, without a linked research entry.
    # Only look one page back for a preceding turn in the same document.
    for i in list(pool)[:16]:
        row = index.rows[i]
        # Pages outside an explicit file identifier cannot supply this
        # vote. Reject them before opening a potentially large drawing.
        if (row['unit'] != 'text' or (matching is not None and i not in matching)
                or not sp.eligible(index.catalog,row['doc'],row['pages'])):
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
        if not sp.eligible(index.catalog,doc,[1,*pages]):
            reject(key,'ineligible cover or vote page')
            continue
        path,mime = verify(doc)
        if path.suffix.lower()=='.pdf' or mime=='application/pdf':
            if not exact:
                for page,section in vote_sections(path,pages,words):
                    # Date constraints require the meeting date, not a year
                    # mentioned in the motion or a neighboring decision.
                    cited=[page]
                    if months or years:
                        with pymupdf.open(path) as pdf:
                            stamp=sp.query_months(sp.compact(pdf[page-1].get_text()[:180]))
                            if not stamp and page!=1:
                                stamp=sp.query_months(sp.compact(pdf[0].get_text()[:180]))
                                cited.append(1)
                    else:
                        stamp=set()
                    if months and not months & stamp or years and not years & {y for y,m in stamp}:
                        continue
                    add(doc,cited,section,'decision',1+.12*min(4,len(overlap(words,section))),key,
                        focus=dict(blocks=[section]))
            for used,body in minutes(path,pages,words,exact,months,years,index.catalog.rows[doc]['title']):
                add(doc,used,body,'decision',2+len(overlap(words,body))/max(1,len(words)),key,True)

    processed=set()
    for i in pool:
        row = index.rows[i]
        doc = row['doc']
        report['shortlist'].append(dict(row=i+1,doc=doc,pages=row['pages'],score=float(scores[i]),
            dense=float(dense[i]),lexical=float(lexical[i]),via=[l[3] for l in linked[i]]))
        if matching is not None and i not in matching:
            reject(i+1,'missing exact identifier')
            continue
        if not sp.eligible(index.catalog,doc,row['pages']):
            reject(i+1,'source or page ineligible')
            continue
        title,body = db.execute('SELECT title,body FROM items WHERE rowid=?',(i+1,)).fetchone()
        version = getattr(index,'versions',{}).get(doc,{})
        publisher = ''
        if version.get('kind')=='publisher_structured_data':
            if doc in processed:
                continue
            processed.add(doc)
            path,_=verify(doc)
            for text,fields in records(path,version,exact,words):
                context_text=title+' '+text
                if (years and not years<={int(y) for y in YEAR.findall(context_text)}
                        or months and not months<=sp.date_context(context_text)):
                    continue
                count=len(overlap(words,context_text))
                if exact or count>=2 and (overlap(words,text) or count>=len(words)*.65):
                    add(doc,[1],text,'record',scores[i]+.09*min(4,count)+.2*bool(exact),i+1,
                        focus=dict(blocks=fields))
            continue
        if version.get('kind') in ('publisher_text_excerpt','publisher_text_view'):
            path,_ = verify(doc)
            if path.suffix.lower()=='.txt':
                publisher,body = clean_excerpt(path,body,version)
        if not body or HASH.search(body):
            reject(i+1,'technical metadata or incomplete excerpt')
            continue
        dates = sp.date_context(body)
        observed = {int(t) for t in YEAR.findall(title+' '+body)} | {y for y,m in dates}
        if (years and not years & observed) or (months and not months & dates):
            reject(i+1,'requested date absent')
            continue
        web = row['web'] and row['unit']=='html'
        heading=overlap(words,title)
        boost = max((.14/(1+rank) for rank,*_ in linked[i]),default=0)
        contact = False
        if web and not years and not exact and not getattr(index,'directory',None):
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
                phrase_match = any((a,b) in pairs and a in hits and b in hits
                             for a,b in zip(asked,asked[1:]))
                weight = sum(weights.get(w,1) for w in hits)
                quality = weight/max(1,sum(weights.get(w,1) for w in words))
                add(doc,row['pages'],line,'directory',
                    1.12 + quality + .4*phrase_match + .05*direct + .1*dense[i],i+1)
                contact = True
            if contact:
                continue
            if service and contacts(body):
                reject(i+1,'unrelated contact row')
                continue
        if exact and not exact <= identifiers(body):
            reject(i+1,'identifier in metadata only')
            continue
        matched = overlap(words,body) | heading
        coverage = len(matched)/max(1,len(words))
        if not exact and (len(matched)<min(2,len(words)) or coverage<.35 and len(matched)<3):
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
            register_rows = re.findall(r'\[[^\[\]]+\]',body)
            rows = [r for r in register_rows if exact and exact <= identifiers(r)]
            if len(rows)!=1:
                reject(i+1,'ambiguous or fragmented register rows')
                continue
            body = rows[0]
            structured = False
        if row['unit'] in ('text','original') and re.search(r'(?i)(?:^|\s):?(?:החלטה|decision)\b',body):
            reject(i+1,'unbounded decision')
            continue
        if row['unit']=='text':
            if len(row['pages'])>1 and any(b!=a+1 for a,b in zip(row['pages'],row['pages'][1:])):
                reject(i+1,'unverified page gap')
                continue
        if not body or not exact <= identifiers(body):
            reject(i+1,'no intact evidence unit')
            continue
        if not exact and len(words)>=3:
            distinctive = sorted(words,key=lambda w:(-weights.get(w,7),w))[:2]
            # A specific question heading and its own numbered instructions
            # can be stronger evidence than rare words in a resident's preamble.
            if (web and heading and not years and not exact and not months and
                    '?' in body.splitlines()[0] and len(overlap(words,body.splitlines()[0]))>=2):
                section = []
                for line in body.splitlines()[1:]:
                    if not re.match(r'^\d+[.)]\s',line):
                        break
                    section.append(line)
                if len(section)>=2 and len(overlap(words,' '.join(section)))>=3:
                    add(doc,row['pages'],' '.join([body.splitlines()[0],*section]),'html',
                        scores[i]+.16*coverage+.075*min(3,len(heading)),i+1,
                        title=title,focus=dict(blocks=[body.splitlines()[0],*section]))
            if not overlap(distinctive,title+' '+body) and coverage < .6:
                reject(i+1,'distinctive subject absent')
                continue
        if not exact and len(overlap(words,body)|heading)<min(2,len(words)):
            reject(i+1,'subject lost at unit boundary')
            continue
        if publisher and phrase(publisher,query):
            boost += .1
        boost += .075*min(3,len(heading))
        if row['unit']=='html' and '\n' in body:
            boost += .04
        add(doc,row['pages'],body,row['unit'],scores[i]+boost+.16*coverage,i+1,structured,
            title=publisher or title,focus=dict(blocks=body.splitlines()) if row['unit']=='html' else None)

    ordered = sorted(units.values(),key=lambda u:-u[0]['score'])
    report['units'] = [dict(doc=u['ident'],via=via,unit=u['unit'],score=u['score'],structured=strong)
                       for u,via,strong in ordered]
    if context and select_sources and getattr(index,'synthesis',False):
        from decision_synthesis import broad, assemble
        if broad(query) or getattr(select_sources,'multiple',False) is True:
            with answer_timing.span('assembly'):
                combined = assemble(index,db,query,scores,shortlist,years,months,verify,ordered,report)
            if combined:
                report.update(outcome='decision synthesis',final=combined)
                return combined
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
        # Two non-overlapping sections of the same original can cover different
        # parts. Keep overlapping sliding windows and alternate versions out.
        siblings = [c for c in choices if c['ident']==item['ident']]
        distinct = (getattr(index,'answers',None) and len(siblings)==1 and
                    item['unit']==siblings[0]['unit'] and
                    (not set(item['pages']).intersection(siblings[0]['pages'])
                     or item['unit']=='refreshed_web' and not set(item['focus']['blocks']).intersection(
                         siblings[0]['focus']['blocks'])))
        if ((item['ident'] in seen and not distinct and item['unit'] not in ('directory','report','record'))
                or item['body'] in {c['body'] for c in choices}):
            reject(origin,'duplicate or less specific unit')
            continue
        if len(choices)>=4 or (choices and sum(len(c['body']) for c in choices)+len(item['body'])>3950):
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
    elif (strong and not (select_sources and not exact and competing_answer(best,choices,words))
          and all(u['body']==best['body'] or u['score']<best['score']-.04 for u,_,_ in ordered)):
        report['outcome']='structured unit'
        for item in choices[1:]:
            reject(item['ident'],'lower ranked than a structured match')
        result = [best]
    elif select_sources:
        candidates = [[i,c['title'],c['focus'] if c['unit']=='report' else c['body']] for i,c in enumerate(choices,1)]
        report['selector_input']=candidates
        chosen=select_sources(query,candidates)
        report['raw_selector_output']=chosen
        valid = [i for i in chosen if type(i) is int and 1<=i<=len(choices)] if isinstance(chosen,list) else []
        valid = prefer_instructions(valid,choices,words)
        if valid and choices[valid[0]-1]['unit']=='report':
            # Keep the sibling scopes together for field selection. Each keeps
            # its own physical page and quote, even within a single document.
            doc = choices[valid[0]-1]['ident']
            valid = [i for i,c in enumerate(choices,1) if c['unit']=='report' and c['ident']==doc]
        else:
            # Never send a specialist unit through a generic path. Preserve
            # every selected row in the winning family, even on one page.
            ordinary = {'html','text','original','table','official_candidate'}
            if valid:
                first=choices[valid[0]-1]['unit']
                family=ordinary if first in ordinary else {first}
                valid=[i for i in valid if choices[i-1]['unit'] in family]
        for i in range(1,len(choices)+1):
            if i not in valid:
                reject(i,'not selected by model')
        result = [choices[i-1] for i in dict.fromkeys(valid)][:4]
        report['outcome']='model selection' if result else 'selector abstained'
    else:
        report['outcome']='ranked sources'
        result=choices
    if select_sources and not exact:
        for h in result:
            if h['unit'] not in ('original','text'):
                continue
            blocks=original_blocks(index.catalog,h)
            # Retain the exact blocks on both sides, provided they fit the
            # passage budget. Do not reattach receipts or unbounded votes.
            blocks=[b for b in blocks if not HASH.search(b) and not DECISION.match(b)]
            if sum(len(b)+1 for b in blocks)>sp.PASSAGE_CHARS+1:
                blocks=[b for b in blocks if b in sp.compact(h['body']) or overlap(words,b)]
            h['focus']=dict(blocks=blocks)
            if blocks and len(' '.join(blocks))<=sp.PASSAGE_CHARS:
                h['body']=' '.join(blocks)
            passage_layout(index.catalog,h,words)
            if h['pages']==[h['page']] and h['unit']=='original':
                h['focus']['routing'] = sorted(linked_terms.get((h['ident'],h['page']),()))
    report['final']=result
    return result
