"""Rank source pages by query coverage and retain the supporting source context."""
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
from html.parser import HTMLParser
import math
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata

import pymupdf
import retrieval_vectors
import source_html


PASSAGE_CHARS = 1500
SELECTOR_CANDIDATES = 8


def clear_web_match(semantic_first, strongest_blocks, block_scores, word_coverage):
    """Use one original passage only when independent ranking signals agree."""
    best = strongest_blocks[0]
    if best != semantic_first or word_coverage[best] < .5 or word_coverage[best] < max(word_coverage.values()):
        return False
    # Compare distinct pages. Overlapping blocks in one document are not rivals.
    return len(strongest_blocks) == 1 or block_scores[best] - block_scores[strongest_blocks[1]] >= .04

CACHE = Path(os.environ.get(
    "MUNICIPAL_SEARCH_STATE", Path(__file__).resolve().parents[2] / ".local"
)) / "source-text-v2"
# Grammatical question words, shared across subjects and municipalities.
QUESTION_WORDS = set('מה מי מתי איפה כיצד איך מדוע איזה איזו אילו האם כמה לכמה למי מהו מהי ומה ומי של את עם על אל או זה זו לי שלי אם the what who when where how why which of to for in at and'.split())
MONTHS = {
    word: number for number, pair in enumerate(zip(
        'ינואר פברואר מרץ אפריל מאי יוני יולי אוגוסט ספטמבר אוקטובר נובמבר דצמבר'.split(),
        'january february march april may june july august september october november december'.split()), 1)
    for word in pair
}
# A final full stop is punctuation. A dot followed by another number
# continues the same token and cannot terminate the date.
DATE_PATTERN = r'(?<![\d./-])(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2}|\d{2})(?![\d/-]|\.\d)'


def date_context(text):
    dates = set()
    for day, month, year in re.findall(DATE_PATTERN, text):
        year = int(year)
        year += (2000 if year < 70 else 1900) if year < 100 else 0
        if 1 <= int(day) <= 31 and 1 <= int(month) <= 12:
            dates.add((year, int(month)))
    return dates


def query_months(query):
    """Keep the dates in a comparison separate from one another and from file numbers."""
    text=re.sub(r'(?<=[א-ת])[-־](?=\d)', ' ', query)
    dates=date_context(text)
    iso=r'(?<![\d./-])((?:19|20)\d\d)-(0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?![\d/-]|\.\d)'
    dates.update((int(y),int(m)) for y,m in re.findall(iso,text))
    # Neither a complete date nor an instrument number supplies the year
    # of a different month elsewhere in the question.
    text=re.sub(iso,' ',re.sub(DATE_PATTERN,' ',text))
    text=re.sub(r'(?<!\d)((?:19|20)\d\d)[-/]((?:19|20)\d\d)(?![\d/-])',r'\1 \2',text)
    words=tokens(re.sub(r'\d+(?:[-/]\d+)+',' ',text))
    years={i:int(w) for i,w in enumerate(words) if re.fullmatch(r'(?:19|20)\d{2}',w)}
    months={}
    for i,w in enumerate(words):
        plain=re.sub(r'^ו?[בכלמ]?(?=[א-ת])','',w)
        for name in (w,w[1:],plain):
            if name in MONTHS:
                months[i]=MONTHS[name]
                break
    if len(set(years.values()))<=1 or len(set(months.values()))<=1:
        return dates|{(year,month) for year in years.values() for month in months.values()}
    # Prefer an immediately following year. If the source puts the year
    # first, accept that order only when no month-year pairs were given.
    pairs={(years[i+1],month) for i,month in months.items() if i+1 in years}
    return dates|(pairs or {(years[i-1],month) for i,month in months.items() if i-1 in years})


def tokens(text):
    normalized = unicodedata.normalize('NFKC', text).casefold()
    normalized = re.sub(r'[\u0591-\u05bd\u05bf-\u05c2\u05c4-\u05c5\u05c7]', '', normalized)
    return re.findall(r'[א-ת]+|[a-z]+|\d+(?:[.,]\d+)*', normalized)


@lru_cache(maxsize=30000)
def forms(word):
    """Allow Hebrew attached prepositions and full/defective spelling in retrieval."""
    values = {word}
    if re.fullmatch('[א-ת]{3,}', word):
        if len(word) > 3 and word[0] in 'ובכלמשה':
            values.add(word[1:])
            if len(word) > 4 and word[1] in 'ובכלמשה':
                values.add(word[2:])
        values.update(value[:-2] for value in tuple(values)
                      if len(value) > 4 and value.endswith(('ים', 'ות', 'ית')))
        values.update(value[:-3] for value in tuple(values)
                      if len(value) > 5 and value.endswith('יות'))
        values.update(value[:-1] for value in tuple(values)
                      if len(value) > 4 and value.endswith(('ה', 'ת')))
        # Spelling variants are matching keys only. Source text is never rewritten.
        values.update(value[0] + re.sub('[וי]', '', value[1:-1]) + value[-1]
                      for value in tuple(values) if len(value) >= 3)
    return frozenset(values)


def vocabulary(text, *, reverse=False):
    words = tokens(text)
    result = set().union(*(forms(word) for word in words))
    if reverse:
        result.update(v for word in words if re.fullmatch('[א-ת]{3,}', word) for v in forms(word[::-1]))
    return result


def compact(text):
    return re.sub(r'(?<=[א-ת])(?=\d)|(?<=\d)(?=[א-ת])', ' ', ' '.join(text.split()))


class SourceLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href = None
        self.text = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.href = dict(attrs).get('href')
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == 'a' and self.href:
            self.links.append((compact(' '.join(self.text)), self.href))
            self.href = None



def span_page_numbers(boundaries, start, end):
    # A blank physical page has an offset but contributes no source text.
    return [page for a, b, page in boundaries if max(start, a) < min(end, b)]


def eligible(catalog, doc, pages):
    check = getattr(type(catalog), 'eligible', None)
    return check is None or check(catalog, doc, pages)


def chunks(text, size=PASSAGE_CHARS, step=650):
    """Overlapping source spans, including across physical-page boundaries."""
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            # Prefer a sentence or row boundary. A missing separator returns -1.
            boundary = max(text.rfind(sep,start,end) for sep in ('. ', '? ', '! ', '\n'))
            space = text.rfind(' ',start,end)
            if boundary > start+step:
                end = boundary+1
            elif space > start:
                end = space
        yield start, end, text[start:end]
        if end == len(text):
            break
        # A very long token or a short final row must not swallow the tail.
        space = text.find(' ', start + step, end)
        start = space+1 if space>=0 else end


def table_rows(page):
    result = []
    for table in page.find_tables().tables:
        rows = [[compact(page.get_text(clip=cell)) if cell else '' for cell in row.cells]
                for row in table.rows]
        # A merged page title can precede the column headings. Identify the
        # first dense row of short textual labels, independent of language.
        header = next((i for i, row in enumerate(rows[:6])
                       if sum(bool(cell) and len(cell) <= 100 and not re.search(r'\d', cell)
                              for cell in row) >= max(2, math.ceil(.6 * len(row)))), None)
        headers = rows[header] if header is not None else [''] * len(rows[0])
        for i in range(header + 1 if header is not None else 0, len(rows)):
            cells = rows[i]
            if sum(bool(cell) for cell in cells) < 2:
                continue
            body = ' | '.join((label + ' = ' if label else '') + cell
                              for label, cell in zip(headers, cells) if cell)
            result.append(dict(text=body, cells=[list(cell) if cell else None for cell in table.rows[i].cells]))
    return result


def save_cache(path, pages):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as output:
        json.dump(pages, output, ensure_ascii=False)
        temporary = Path(output.name)
    temporary.replace(path)


def document_text(catalog, ident, indexed):
    # The catalog checks admission, file identity and changes in exclusions before
    # either reading the original or using its content-addressed local cache.
    path, mime, digest = catalog.source(ident)
    CACHE.mkdir(parents=True, exist_ok=True)
    cache = CACHE / (digest + '.json')
    if cache.exists():
        try:
            pages = json.loads(cache.read_text())
            if any(page.get('tables_version') != 2 for page in pages):
                if mime == 'application/pdf' and any(page['tables'] for page in pages):
                    with pymupdf.open(path) as pdf:
                        for page in pages:
                            if page['tables'] and eligible(catalog,ident,[page['page']]):
                                page['tables'] = table_rows(pdf[page['page'] - 1])
                for page in pages:
                    page['tables_version'] = 2
                save_cache(cache, pages)
            if mime != 'text/html' or all(page.get('html_version') == 4 for page in pages):
                return pages
        except json.JSONDecodeError:
            pass
    pages = []
    if mime == 'application/pdf':
        with pymupdf.open(path) as pdf:
            for number, page in enumerate(pdf, 1):
                if not eligible(catalog,ident,[number]):
                    pages.append(dict(page=number,text='',tables=[],tables_version=2))
                    continue
                native = page.get_text()
                # A scanned page can have only a page number in its text layer.
                # For reviewed excerpts use exactly the approved page text.
                row = getattr(catalog, 'rows', {}).get(ident, {})
                if row.get('retrieval_status') == 'reviewed_ocr_excerpt_indexed':
                    text = compact(indexed.get(number, ''))
                else:
                    text = compact(native if native.strip() else indexed.get(number, ''))
                tables = []
                # Only pages with actual ruled geometry need table detection.
                # Plain minutes are read as continuous paragraphs.
                lines = sum(item[0] in ('l', 're') for drawing in page.get_drawings() for item in drawing['items'])
                # Dense architectural drawings are not ruled tables. Avoid
                # quadratic table detection on thousands of vector segments.
                if 12 <= lines <= 5000:
                    tables = table_rows(page)
                pages.append(dict(page=number, text=text, tables=tables, tables_version=2))
    else:
        structured = source_html.read(path.read_text(errors='replace')) if mime == 'text/html' else None
        if structured:
            pages = [dict(page=1, text=structured['text'], units=structured['units'],
                          canonical=structured['canonical'], tables=[], tables_version=2, html_version=4)]
            save_cache(cache, pages)
            return pages
        links = SourceLinks()
        if mime == 'text/html':
            links.feed(path.read_text(errors='replace'))
        for number, raw in sorted(indexed.items()):
            text = compact(raw)
            for label, href in sorted(set(links.links), key=lambda pair: -len(pair[0])):
                if len(label) >= 6 and text.count(label) == 1 and href.startswith(('https://', 'http://')):
                    text = text.replace(label, label + ' (' + href + ')', 1)
            pages.append(dict(page=number, text=text, tables=[], tables_version=2, html_version=4))
    save_cache(cache, pages)
    return pages


class SourceIndex:
    """Search readable source spans; navigation fields never enter answer evidence."""
    def __init__(self, corpus, catalog, name, city):
        self.rows, self.postings = [], defaultdict(set)
        self.pages, self.full_text, self.boundaries = {}, {}, {}
        self.document_keys = {}
        self.paragraphs = {}
        self.web_vectors = None
        self.catalog, self.city = catalog, city
        CACHE.mkdir(parents=True, exist_ok=True)
        self.vectors = retrieval_vectors.Store(CACHE.parent / 'retrieval-vectors.sqlite3')
        documents = defaultdict(dict)
        captures = {}
        with closing(corpus.library.connection(catalog.database)) as db:
            records = db.execute("""SELECT d.id,d.sha256,p.page,p.raw_text,
                json_extract(d.metadata_json,'$.source_capture_type') AS capture_type
                FROM documents d JOIN pages p ON p.document_id=d.id
                WHERE d.municipality=? AND d.retrieval_status NOT LIKE 'sealed%'
                AND d.retrieval_status NOT LIKE 'excluded%' AND p.raw_text<>''
                ORDER BY d.id,p.page""", (name,)).fetchall()
        for record in records:
            doc = catalog.rows.get(record['id'])
            if doc and eligible(catalog,record['id'],[record['page']]) and doc['municipality'] == name and doc['sha256'] == record['sha256']:
                documents[record['id']][record['page']] = record['raw_text']
                captures[record['id']] = record['capture_type']
        self.errors = []
        for ident, indexed in documents.items():
            doc = catalog.rows[ident]
            try:
                pages = [p if eligible(catalog,ident,[p['page']]) else
                         dict(page=p['page'],text='',tables=[]) for p in document_text(catalog,ident,indexed)]
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                self.errors.append(dict(document=ident, error=type(error).__name__))
                continue
            title_words = vocabulary(doc['title'])
            self.pages[ident] = {page['page']: page['text'] for page in pages}
            dates = date_context(' '.join(page['text'][:300] + ' ' + page['text'][-250:] for page in pages[:2]))
            base = dict(ident=ident, title=doc['title'], title_words=title_words,
                        canonical=next((page['canonical'] for page in pages if page.get('canonical')), ''),
                        years=doc.get('years') or [], dates=dates,
                        html=doc['media_type'] == 'text/html',
                        document_length=sum(len(page['text']) for page in pages),
                        web=captures[ident] == 'official_web_page' and not doc.get('years')
                        and not dates and len(tokens(doc['title'])) <= 12 and not re.search(r'20\d{2}', doc['title']))
            full, boundaries = '', []
            for page in pages:
                boundaries.append((len(full), len(full) + len(page['text']), page['page']))
                full += page['text'] + '\n'
                for body in page.get('units', []):
                    self.add(dict(base, page=page['page'], pages=[page['page']], body=body,
                                  start=0, end=len(body), unit='html'))
                for table in page['tables']:
                    fields = table['text'].split(' | ')
                    # Section headings occupy only a small part of the grid;
                    # they are not data rows. Keep them in ordinary page text.
                    if len(fields) < max(2, math.ceil(.6 * len(table['cells']))):
                        continue
                    # A row is indivisible. Never split it across unrelated columns.
                    body = ' | '.join(fields)
                    if len(body)<=PASSAGE_CHARS:
                        start,end=0,len(body)
                        self.add(dict(base, page=page['page'], pages=[page['page']], body=body,
                                      start=start, end=end, unit='table', cells=table['cells']))
            for start, end, body in ([] if any(page.get('units') for page in pages) else chunks(full)):
                span_pages = span_page_numbers(boundaries, start, end)
                if span_pages and max(span_pages)-min(span_pages)+1==len(span_pages):
                    self.add(dict(base, page=span_pages[0], pages=span_pages, body=body,
                                  start=start, end=end, unit='text'))
            self.full_text[ident], self.boundaries[ident] = full, boundaries
            self.document_keys[ident] = base['canonical'] or compact(full)
        self.web_ids = [n for n, row in enumerate(self.rows) if row['web'] and row['html']]

    def add(self, row):
        row['body_words'] = vocabulary(row['body'])
        # Decision-summary windows are fixed source text; only query weights vary.
        row['decision_windows'] = tuple(vocabulary(row['body'][m.end():m.end() + 350])
            for m in re.finditer(r'\b(?:החלטה|decision)\b', row['body'], re.I))
        row['dates'] = row['dates'] | date_context(row['body'][:180])
        number = len(self.rows)
        self.rows.append(row)
        for token in row['body_words'] | row['title_words']:
            self.postings[token].add(number)

    def dialogue_spans(self, ident, selected_pages):
        """Retain complete speaker turns instead of arbitrary character cuts."""
        missing = [page for page in selected_pages if (ident, page) not in self.paragraphs]
        if missing:
            path, mime, _ = self.catalog.source(ident)
            if mime != 'application/pdf':
                return []
            with pymupdf.open(path) as pdf:
                for page in missing:
                    raw = pdf[page - 1].get_text()
                    headings = [match.start() for match in re.finditer(r'(?m)^.*:.*$', raw)
                                if len(match[0]) <= 140 and any(c.isalpha() for c in match[0])
                                and not re.search(r'https?://|\d:\d', match[0])]
                    spans = []
                    if len(headings) >= 2:
                        cuts = sorted(set([0, *headings, len(raw)]))
                        left, right, _ = next(b for b in self.boundaries[ident] if b[2] == page)
                        position = left
                        for a, b in zip(cuts, cuts[1:]):
                            text = compact(raw[a:b])
                            start = self.full_text[ident].find(text, position, right)
                            if start >= 0 and text:
                                end = start + len(text)
                                spans.append((start, end))
                                position = end
                    self.paragraphs[ident, page] = spans
        spans = sorted(span for page in selected_pages for span in self.paragraphs.get((ident, page), []))
        result = []
        for i, (start, end) in enumerate(spans):
            for count in (1, 2, 3):
                if i + count > len(spans):
                    continue
                finish = spans[i + count - 1][1]
                if 70 <= finish - start <= 1300:
                    result.append((start, finish, self.full_text[ident][start:finish]))
        return result

    def query(self, query, scope_words, limit=12, select_sources=None):
        scope = vocabulary(' '.join(scope_words))
        asked = [word for word in dict.fromkeys(tokens(query))
                 if word not in QUESTION_WORDS and not (forms(word) & scope) and len(word) > 1]
        years = {word for word in asked if re.fullmatch(r'(19|20)\d{2}', word)}
        months = query_months(query)
        identifiers = {word for word in asked if word.isdigit() and word not in years and len(word) >= 3}
        groups = []
        for word in asked:
            # Dates and source numbers constrain the document; they should not
            # reward an unrelated passage merely for repeating those digits.
            if word in years or word in identifiers or word in MONTHS or word[1:] in MONTHS:
                continue
            variants = forms(word)
            members = set().union(*(self.postings.get(v, set()) for v in variants))
            weight = min(7, math.log(1 + len(self.rows) / max(1, len(members))))
            groups.append((word, variants, weight, members))
        scores = Counter()
        for word, variants, weight, members in groups:
            for number in members:
                row = self.rows[number]
                scores[number] += weight * (1 if variants & row['body_words'] else .15)
                if variants & row['title_words']:
                    scores[number] += (3 if row['web'] else .8) * weight
        numbered = {n for n in scores if identifiers & set(tokens(self.rows[n]['title']))} if identifiers else set()
        pairs = re.findall(r'\b(\d{1,4})/(20\d{2})\b', query)
        total_weight = sum(group[2] for group in groups) or 1
        def match_weight(words):
            return sum(weight for _, variants, weight, _ in groups if variants & words)

        def decision_weight(row):
            return max((match_weight(words) for words in row['decision_windows']), default=0)
        current = set()
        identity = bool(re.match(r'^(?:מי|מהו|מהי|האם|who|is|are)\b', query.strip(), re.I))
        for number in list(scores):
            row = self.rows[number]
            visible = row['body_words'] | row['title_words']
            coverage = sum(weight for word, variants, weight, _ in groups if variants & visible) / total_weight
            title_matches = sum(bool(variants & row['title_words']) for _, variants, _, _ in groups)
            if coverage < .32 and not (row['web'] and title_matches >= 2):
                del scores[number]
                continue
            scores[number] *= coverage
            scores[number] += decision_weight(row)
            if years and (row['dates'] or row['years']):
                observed = {str(year) for year, _ in row['dates']} or set(row['years'])
                scores[number] *= 1.8 if years & observed else .2
            if months and row['dates']:
                scores[number] *= 1.8 if months & row['dates'] else .25
            if numbered:
                scores[number] *= 4 if number in numbered else .1
            if pairs:
                exact = any(re.search(r'(?<!\d)' + first + r'\s*/\s*' + year + r'(?!\d)', row['title']) for first, year in pairs)
                scores[number] *= 4 if exact else .15
            if not years and not numbered and row['web']:
                scores[number] *= 2.2
                if identity and title_matches >= 2:
                    scores[number] *= 4
                    current.add(number)
            if row['html']:
                # Large HTML catalogues repeat many linked subjects. Their
                # individual source pages are more useful answer references.
                scores[number] /= max(1, row['document_length'] / 2500) ** .5
            if len(re.findall(r'\.{4,}', row['body'])) >= 2:
                scores[number] *= .15
            if row['unit'] == 'table':
                scores[number] *= 1.1
        eligible = set(scores)
        if current:
            eligible &= current
        elif numbered:
            eligible &= numbered
        if years:
            dated = {n for n in eligible if years & ({str(y) for y, _ in self.rows[n]['dates']} or set(self.rows[n]['years']))}
            if dated:
                eligible = dated
        if months:
            dated = {n for n in eligible if months & self.rows[n]['dates']}
            if dated:
                eligible = dated
        if pairs:
            exact = {n for n in eligible if any(re.search(r'(?<!\d)' + first + r'\s*/\s*' + year + r'(?!\d)', self.rows[n]['title']) for first, year in pairs)}
            if exact:
                eligible = exact
        query_vector = self.vectors.encode([query], cache=False)[0]
        ranked = [n for n in sorted(eligible, key=lambda n: -scores[n])][:100]
        if not years and not numbered and not pairs and not current and self.web_ids:
            # Search the authority's content by meaning as well as shared words.
            # A lexical shortlist alone cannot retrieve a service page whose
            # heading uses a different term from the resident's question.
            if self.web_vectors is None:
                self.web_vectors = self.vectors.encode([
                    self.rows[n]['title'] + '\n' + self.rows[n]['body'] for n in self.web_ids])
            similarities = self.web_vectors @ query_vector
            # Take distinct pages, not merely the best 32 overlapping blocks.
            # Otherwise one long directory can occupy most of the shortlist.
            web_documents = {}
            for i in similarities.argsort()[::-1]:
                n = self.web_ids[int(i)]
                row = self.rows[n]
                key = self.document_keys[row['ident']]
                if key not in web_documents:
                    web_documents[key] = n
                    if len(web_documents) == 32:
                        break
            representative_scores = {}
            representative_coverage = {}
            for i, n in enumerate(self.web_ids):
                row = self.rows[n]
                key = self.document_keys[row['ident']]
                if key not in web_documents:
                    continue
                coverage = sum(weight for _, variants, weight, _ in groups
                               if variants & row['body_words']) / total_weight
                # A directory's introduction must not stand in for the actual
                # matching contact row. Prefer a short complete content block
                # with the requested words, within the same retrieved document.
                score = .5 * float(similarities[i]) + .5 * coverage - .00005 * len(row['body'])
                if score > representative_scores.get(key, -math.inf):
                    web_documents[key] = n
                    representative_scores[key] = score
                    representative_coverage[key] = coverage
            semantic_web = list(web_documents.values())
            ranked = list(dict.fromkeys([*ranked, *semantic_web]))
            eligible.update(semantic_web)
            if select_sources:
                # Reserve half the slots for the closest pages by meaning. Fill
                # the rest using the evidence block's similarity and word coverage.
                # The wider pool remains available when the selector abstains.
                strongest_blocks = sorted(web_documents, key=representative_scores.__getitem__, reverse=True)
                shortlist = list(dict.fromkeys([*semantic_web[:SELECTOR_CANDIDATES // 2],
                    *(web_documents[key] for key in strongest_blocks)]))[:SELECTOR_CANDIDATES]
                candidates = []
                for position, n in enumerate(shortlist, 1):
                    row = self.rows[n]
                    # The model selects an existing passage identifier. The
                    # full original passage, never generated text, is then sent
                    # to the answer model with its verified source link.
                    candidates.append([position, row['title'], row['body'][:220]])
                # The first shortlist entry is the closest document by meaning.
                # All other requests still get the model's eight-passage comparison.
                if clear_web_match(next(iter(web_documents)), strongest_blocks,
                                   representative_scores, representative_coverage):
                    chosen = [1]
                else:
                    chosen = select_sources(query, candidates)
                selected = []
                for position in chosen[:4]:
                    if type(position) is int and 1 <= position <= len(shortlist):
                        n = shortlist[position - 1]
                        if n not in selected:
                            selected.append(n)
                if selected:
                    hits = []
                    budget = 6000 // len(selected)
                    for n in selected:
                        row = self.rows[n]
                        # Retain adjacent source blocks when they complete a
                        # short selected line, for example an opening-hours
                        # schedule. The matching line remains first.
                        context = max((other['body'] for other in self.rows
                                       if other['ident'] == row['ident'] and other['unit'] == 'html'
                                       and other['body'].startswith(row['body']) and len(other['body']) <= 650),
                                      key=len, default=row['body'])
                        text = '[עמודים ' + ', '.join(map(str, row['pages'])) + '] ' + context
                        hits.append(dict(row, body=text[:budget], score=1.0))
                    return hits
        if not ranked:
            return []
        inputs = [self.rows[n]['title'] + '\n' + self.rows[n]['body'] for n in ranked]
        similarities = self.vectors.encode(inputs) @ query_vector
        maximum = max(scores.values(), default=1) or 1
        semantic = {n: float(similarity) + .05 * scores[n] / maximum
                    for n, similarity in zip(ranked, similarities)}
        # Source constraints survive semantic reranking. An old transcript that
        # mentions an officeholder cannot displace the authority's own directory.
        ordered = sorted(ranked, key=lambda n: (n not in current, -semantic[n]))
        if not years and not numbered and not pairs and not current:
            # Undated resident questions need current published instructions as
            # well as archive evidence. Reserve two distinct official web
            # references; otherwise long contracts and job descriptions can
            # consume the entire four-source budget with repeated terminology.
            preferred, seen = [], set()
            for n in ordered:
                source = self.rows[n]
                key = self.document_keys[source['ident']]
                if source['web'] and source['html'] and key not in seen:
                    preferred.append(n)
                    seen.add(key)
                    if len(preferred) == 2:
                        break
            ordered = list(dict.fromkeys([*preferred, *ordered]))
        documents = {}
        document_keys = set()
        for number in ordered:
            row = self.rows[number]
            if row['ident'] not in documents:
                if len(documents) >= 4:
                    continue
                key = self.document_keys[row['ident']]
                if key in document_keys:
                    continue
                if documents and number not in current and semantic[number] < .85 * max(d['score'] for d in documents.values()):
                    continue
                try:
                    self.catalog.source(row['ident'])
                except (OSError, KeyError, ValueError):
                    continue
                documents[row['ident']] = dict(row, score=semantic[number], seeds=[])
                document_keys.add(key)
            doc = documents[row['ident']]
            if (len(doc['seeds']) < 8 or row['unit'] == 'table') and semantic[number] >= .75 * doc['score']:
                doc['seeds'].append(number)
        hits = []
        budget = 6000 // max(1, len(documents))
        for ident, row in documents.items():
            full = self.full_text[ident]
            candidates = {}
            # Long table descriptions can rank below running text that repeats
            # the document title. Preserve the strongest matching rows as
            # candidates so their labeled values can survive that first cut.
            table_ids = sorted((n for n in eligible if self.rows[n]['ident'] == ident
                                and self.rows[n]['unit'] == 'table'),
                               key=lambda n: -(match_weight(self.rows[n]['body_words'])
                                               + decision_weight(self.rows[n])))[:2]
            row['seeds'] = list(dict.fromkeys([*row['seeds'], *table_ids]))
            seed_pages = {page for number in row['seeds'] for page in self.rows[number]['pages']}
            dialogue = self.dialogue_spans(ident, seed_pages) if not row['html'] else []
            for number in row['seeds']:
                seed = self.rows[number]
                if seed['unit'] in ('table', 'html'):
                    # Offsets are relative to each row, so many rows on one
                    # page start at zero. Use the index identity, not that
                    # offset, or a later unrelated row replaces the evidence.
                    key = (seed['unit'], number)
                    candidates[key] = dict(body=seed['body'], pages=seed['pages'], unit=seed['unit'], start=seed['start'], end=seed['end'])
                    continue
                # Search shorter overlapping spans around the coarse hit,
                # including the preceding page. Never choose a page by its
                # unrelated votes or discard its amount at a page boundary.
                left, right = max(0, seed['start'] - 500), min(len(full), seed['end'] + 500)
                windows = [(a, b, text) for a, b, text in dialogue if a < right and b > left]
                if not windows:
                    windows = [(a + left, b + left, text) for a, b, text in chunks(full[left:right], size=650, step=300)]
                for start, end, body in windows:
                    candidates[('text', start, end)] = dict(body=body, start=start, end=end, unit='text',
                        pages=span_page_numbers(self.boundaries[ident], start, end))
            options = list(candidates.values())
            if row['html'] and len(options) <= 2 and len(full) <= 1300:
                options = [dict(body=full.strip(), start=0, end=len(full), pages=[1], unit='text')]
            if not options:
                continue
            for option in options:
                if option['unit'] == 'table':
                    fields = option['body'].split(' | ')
                    def field_score(field):
                        heading, _, value = field.partition(' = ')
                        return (sum(weight for _, variants, weight, _ in groups if variants & vocabulary(heading)),
                                sum(weight for _, variants, weight, _ in groups if variants & vocabulary(value)))
                    fields.sort(key=field_score, reverse=True)
                    option['body'] = ' | '.join(fields)
                    option['header_match'] = field_score(fields[0])[0] > 0
            vectors = self.vectors.encode([row['title'] + '\n' + option['body'] for option in options])
            for option, similarity in zip(options, vectors @ query_vector):
                visible = vocabulary(option['body']) | row['title_words']
                coverage = sum(weight for _, variants, weight, _ in groups if variants & visible) / total_weight
                option['score'] = .5 * float(similarity) + .5 * coverage
            # When a question names a table column, retain a matching data row
            # that also contains the most distinctive subject term. Flattened
            # page text should not displace that explicit label/value relation.
            distinctive = [(variants, weight) for _, variants, weight, _ in groups
                           if not variants & row['title_words']]
            strongest = max((weight for variants, weight in distinctive
                             if any(variants & vocabulary(option['body']) for option in options)), default=0)
            best = max(option['score'] for option in options)
            for option in options:
                if option.get('header_match') and any(weight >= strongest and variants & vocabulary(option['body'])
                                                      for variants, weight in distinctive):
                    option['score'] = best + .01
            options.sort(key=lambda option: -option['score'])
            selected = []
            for option in options:
                if option['score'] < .85 * options[0]['score']:
                    break
                if any(option['body'] in other['body'] for other in selected):
                    continue
                if option['unit'] == 'table':
                    if not any(other['unit'] == 'table' for other in selected):
                        selected.insert(0, option.copy())
                    continue
                merged = False
                for other in selected:
                    if other['unit'] != 'text':
                        continue
                    overlap = min(option['end'], other['end']) - max(option['start'], other['start'])
                    left, right = min(option['start'], other['start']), max(option['end'], other['end'])
                    if overlap > 0:
                        if not dialogue and right - left <= 1500:
                            other.update(start=left, end=right, body=full[left:right],
                                pages=span_page_numbers(self.boundaries[ident], left, right))
                        merged = True
                        break
                if not merged and len(selected) < 2:
                    selected.append(option.copy())
            selected = selected[:2]
            parts, used_pages = [], []
            first = self.pages[ident].get(1, '')
            if row['dates']:
                stamp = next((match for match in re.finditer(DATE_PATTERN, first)
                              if 1 <= int(match[1]) <= 31 and 1 <= int(match[2]) <= 12), None)
                if stamp:
                    parts.append('[עמוד 1] ' + first[max(0, stamp.start() - 30):stamp.end() + 10])
            for option in selected:
                label = ('טבלה, ' if option['unit'] == 'table' else '') + 'עמודים ' + ', '.join(map(str, option['pages']))
                parts.append('[' + label + '] ' + option['body'])
                used_pages.extend(option['pages'])
            text = '\n'.join(parts)
            if len(text) > budget:
                text = text[:budget].rsplit(' ', 1)[0]
            hits.append(dict(row, body=text, page=used_pages[0], pages=sorted(set(used_pages))))
            if len(hits) == limit:
                break
        return hits
