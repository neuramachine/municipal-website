"""Source-only tools for the opt-in reader. Addresses are local to one sealed packet."""
from bisect import bisect_right
from contextlib import closing
from pathlib import Path
import re

import ledger as L
import attribution
import process
import scope
import review_source
from . import evidence as E, formats, pricing

LEGACY = 'source-agent-1'
V2 = 'source-agent-2'
V3 = 'source-agent-3'
V4 = 'source-agent-4'
V41 = 'source-agent-4.1'
V42 = 'source-agent-4.2'
V43 = 'source-agent-4.3'
V44 = 'source-agent-4.4'
V45 = 'source-agent-4.5'
V46 = 'source-agent-4.6'
V461 = 'source-agent-4.6.1'
V462 = 'source-agent-4.6.2'
V463 = 'source-agent-4.6.3'
V464 = 'source-agent-4.6.4'
V5 = 'source-agent-5'
CATALOGUE_FORMAT = 9
SOL_FORMAT = 10
DIRECT_DATE_POLICIES = (V464, V5)
DATE_POLICIES = (V463, *DIRECT_DATE_POLICIES)
REGISTER_POLICIES = (V461, V462, *DATE_POLICIES)
V47 = 'source-agent-4.7'
V48 = 'source-agent-4.8'
V49 = 'source-agent-4.9'
POLICY = V5
INFORMATION_DATE_VERSION = 4
# The isolated cache trials have different date contracts. Keep their sealed inputs intact.
CACHE_TRIALS = (V47, V48, V49)
SPECIFIC_SUBJECT_POLICIES = (V49, V5)
SHARED_EVIDENCE_POLICIES = (V48, *SPECIFIC_SUBJECT_POLICIES)
CACHED_POLICIES = (V47, *SHARED_EVIDENCE_POLICIES)
SCREEN_POLICIES = (V46, *REGISTER_POLICIES, *CACHE_TRIALS)
SCOPE_POLICIES = (V45, *SCREEN_POLICIES)
OMISSION_POLICIES = (V43, V44, *SCOPE_POLICIES)
DEFINITION_POLICIES = (V42, *OMISSION_POLICIES)
PRESERVATION_POLICIES = (V41, *DEFINITION_POLICIES)
ARCHIVE_POLICIES = (V4, *PRESERVATION_POLICIES)
UPGRADABLE = ARCHIVE_POLICIES[:ARCHIVE_POLICIES.index(POLICY)]
SUBJECT_CHECKS = (V3, *ARCHIVE_POLICIES)
POLICIES = (LEGACY, V2, *SUBJECT_CHECKS)
MAX_VIEWS = 6
CATALOGUE_VIEWS = 16
MAX_CHARS = 24000
MAX_TOOLS = 24


def active(p):
    return p.get('agent_policy') in POLICIES


def ordered(p):
    """Pin the delivery order and cache marks used by previously paid requests."""
    return p.get('agent_policy') == V5 and p.get('review_format') in (2, 3, 4, 5, 6, 7, 8, 9, SOL_FORMAT)


def sol_text(p):
    """Keep mixed and local OCR documents on the existing scan workflow."""
    return (catalogue(p) and p['review_format']==SOL_FORMAT and p.get('catalogue_model')==pricing.SOL
            and not p['coverage']['ocr'] and not p.get('local_ocr_sha'))


def matched(p):
    """New text readers keep the same contract when changing provider."""
    return catalogue(p) and p['review_format'] >= 9


def catalogue(p):
    """A saved PDF keeps its original review format and evidence rules."""
    return p.get('agent_policy') == V5 and p.get('review_format') in (3, 4, 5, 6, 7, 8, 9, SOL_FORMAT)


def native_page(text):
    """Use the existing catalogue routing threshold for local scan recovery too."""
    return sum(c.isalnum() for c in text) >= 60


def searchable(p):
    if (p['format'] != '.pdf' or p['bound']['archive'] or p['coverage']['ocr']
            or p.get('scan', {}).get('mode') == 'full'):
        return False
    pages = p['coverage']['pages']
    # Routing measures text availability only. It makes no claim about reading
    # order, title, language, author, topic, date or transcription quality.
    return pages > 0 and 2 * sum(native_page(t) for t in p['excerpts'].values()) >= pages


def local_pdf_text(item, packet, *, saved=None):
    """Supplement missing or sparse text locally, preserving the native reading."""
    if saved is None:
        import local_ocr
        import pymupdf
        path = L.original(item)
        candidates = {int(k) for k,text in packet['excerpts'].items() if not native_page(text)}
        candidates.difference_update(packet['coverage']['ocr'])
        if not candidates:
            return
        if 'scan' in packet:
            pages = sorted(candidates.intersection(packet['scan']['pages']))
        else:
            with pymupdf.open(path, filetype='pdf') as pdf:
                pages = list(local_ocr.scans(pdf, candidates))
        if not pages:
            return
        obj, doc = process.extract_candidate(item, path, pages)
        saved = obj.stem
    else:
        L.require(re.fullmatch('[a-f0-9]{64}', saved), 'Invalid local OCR receipt')
        obj = L.STATE / 'objects' / saved[:2] / (saved + '.json')
        doc = E.original_extraction(dict(item, extraction=str(obj)))
    L.require(doc['extension']=='.pdf' and doc['sections'].keys()==packet['excerpts'].keys()
              and doc['sha256']==packet['bound']['sha'] and doc['ocr'], 'Local OCR source changed')
    packet['local_ocr_sha'] = saved
    for n in doc['ocr']:
        page = str(n)
        native, local = packet['excerpts'][page], doc['sections'][page]
        L.require(not native_page(native) and n not in packet['coverage']['ocr'],
                  'Local OCR cannot replace existing evidence')
        if local.strip() and local.strip() != native.strip():
            packet['excerpts'][page] = native + ('\n' if native else '') + local
            packet['coverage']['ocr'].append(n)


def text_pdf(p):
    """New PDF catalogue requests may also start from previously saved local OCR."""
    return (p['format'] == '.pdf' and not p['bound']['archive'] and p['coverage']['pages'] > 0
            and any(c.isalnum() for t in p['excerpts'].values() for c in t))


def authenticated(b):
    """E.origin has already replayed capture and the chain of official links."""
    record = b.get('published')
    return (isinstance(record, dict) and bool(b.get('city') and b.get('url') and b.get('sha'))
            and record.get('municipality') == b['city'] and record.get('file') == b['url']
            and record.get('sha256') == b['sha'] and (not b['archive'] or E.completing(b))
            and not b['other_editions'] and not b['other_archive']
            and all(v['city'] == b['city'] for v in b['links']))


PDF_REVIEW_VERSION = 1


def efficient_pdf(p):
    return p.get('pdf_review') == PDF_REVIEW_VERSION and sol_text(p) and not p['bound']['archive']


def pdf_layout(item, packet):
    """Bounded navigation hints. Preserve the exact original citation addresses."""
    import pymupdf
    packet['pdf_review'] = PDF_REVIEW_VERSION
    hints = {}
    try:
        with pymupdf.open(L.original(item)) as doc:
            for page in range(min(2,len(doc))):
                lines = {}
                for x,y,right,_,word,*_ in doc[page].get_text('words')[:600]:
                    if re.fullmatch(r'[0-9./,:–-]+',word):
                        lines.setdefault(round(y),[]).append((x,right,word))
                rows = []
                for y,words in sorted(lines.items()):
                    if not 2 <= len(words) <= 8:
                        continue
                    parts = []
                    end = None
                    for x,right,word in sorted(words):
                        if end is not None and -0.5 <= x-end <= 1.5:
                            parts[-1] += word
                        else:
                            parts.append(word)
                        end = right
                    # Keep split numbers and multi-number rows, drop isolated punctuation.
                    values = [v.strip('.,:–-') for v in parts if any(c.isdigit() for c in v)]
                    if len(values)>1 or any(v not in [w.strip('.,:–-') for _,_,w in words] for v in values):
                        rows.append(values)
                    if len(rows)==6:
                        break
                if rows:
                    hints[str(page+1)] = rows
    except (ValueError, RuntimeError, OSError):
        return
    if hints:
        packet['number_rows'] = hints


def prepare(i, *, policy=POLICY, ocr_mode="after", catalogue_model=''):
    item, bound = E.origin(i)
    try:
        packet = build(item, bound, policy=policy, ocr_mode=ocr_mode)
    except ValueError as exc:
        if (policy!=V5 or bound['archive'] or not str(exc).startswith('Source preparation failed.')
                or E.original_extraction(item)['extension']!='.xlsx'):
            raise
        packet = build(item, bound, policy=policy, ocr_mode=ocr_mode, cells=True)
    if policy == V5:
        # An empty index explicitly disables relationship claims on this source.
        packet['meeting_index'] = []
        if not bound['archive']:
            packet['information_dates'] = INFORMATION_DATE_VERSION
        # Existing runs without a catalogue choice keep their full review.
        if catalogue_model and packet['format']=='.pdf' and not bound['archive']:
            L.require(catalogue_model in (pricing.SOL, pricing.LUNA, pricing.TERRA, scope.AGENT_CODEX_MODEL), 'Unknown catalogue model')
            local_pdf_text(item, packet)
            L.require(text_pdf(packet), 'No readable text after local OCR. Inspect the original locally.')
        version = SOL_FORMAT if catalogue_model==pricing.SOL else CATALOGUE_FORMAT
        packet['review_format'] = version if catalogue_model and text_pdf(packet) else 2
        if catalogue(packet):
            packet['catalogue_model'] = catalogue_model
            if sol_text(packet) and not bound['archive']:
                pdf_layout(item, packet)
    if policy in DIRECT_DATE_POLICIES and not item.get('doc'):
        import meetings
        index = meetings.catalogue(item) if policy == V5 else None
        if index:
            packet['meeting_index'] = index
        options=meetings.candidates(item,catalogue_rows=index)
        if not options:
            # The register may simply call it "Appendix". Use heading numbers as hints only.
            heading=packet['excerpts'].get('1','')[:240]
            options=meetings.candidates(item,' '.join(re.findall(r'(?<!\d)\d{2,6}(?!\d)',heading)),catalogue_rows=index)
        if options:
            packet['meeting_candidates']=options
    # 4.7 was limited to PDFs the readers could inspect in one group.
    # Choose before sealing. Rebuild and resume always honor the saved policy.
    if policy == V47 and packet['format'] == '.pdf' and packet['coverage']['pages'] > MAX_VIEWS:
        packet['agent_policy'] = V46
    return packet


def build(item, bound, *, policy=POLICY, ocr_mode="after", cells=False):
    path = L.original(item)
    L.require(policy in POLICIES and authenticated(bound) and item['city'] == bound['city'],
              'Missing publisher or conflicting original')
    doc = E.original_extraction(item)
    ext = doc['extension']
    texts = doc['sections']
    flags, headings, images = {}, {}, {}
    if ext == '.pdf':
        flags, headings = E.layout(path, doc)
        for n in doc['ocr']:
            flags.setdefault(n, []).append('OCR')
        pages = len(texts)
    elif cells:
        L.require(ext=='.xlsx' and policy==V5 and not bound['archive'],'Invalid workbook fallback')
        texts=formats.original_cells(path)
        pages=0
    elif ext in review_source.OFFICE:
        printed = review_source.prepare(item, dict(extension=ext, sections={}))
        images = {f'p{n}.image': v for n, v in enumerate(printed['images'], 1)}
        pages = len(images)
    elif ext in ('.txt', '.csv'):
        L.require(texts == {'1': path.read_text(encoding='utf-8-sig')}, 'Changed source text')
        pages = 0
    elif ext == '.html':
        # Use the actual article markup. Never release HTML as a searchable transcription.
        texts = {'1': formats.article(path)[1]}
        pages = 0
    else:
        raise ValueError('Original viewer unavailable for ' + ext)
    L.require(L.digest(path) == bound['sha'], 'Changed original')
    packet = dict(agent_policy=policy, revision=E.REVISION, classification_mode='verify',
                source_review=True, selective=True, proof_needed=True, bound=bound,
                format=ext, extraction=bound['saved'], excerpts=texts, images=images,
                coverage=dict(units=len(texts), pages=pages, ocr=doc['ocr'], headings=headings,
                              flags={str(k): v for k, v in flags.items()}),
                render=E.renderer(bound))
    if cells:
        packet['literal_cells']=True
    if ocr_mode != 'after' and ext == '.pdf':
        import local_ocr
        import pymupdf
        L.require(ocr_mode in ('local','targeted','full'), 'Unknown scan mode')
        with pymupdf.open(path, filetype='pdf') as pdf:
            pages = list(local_ocr.scans(pdf))
        if pages:
            packet['scan'] = dict(mode=ocr_mode, pages=pages)
    if policy in REGISTER_POLICIES and ext == '.pdf':
        with closing(L.ledger('ro')) as db:
            register = attribution.register_date(db, item, whole_row=policy in DATE_POLICIES)
        if register:
            packet['register_date'] = register
    return packet


def rebuild(item, packet):
    original = build(item, packet['bound'], policy=packet['agent_policy'], cells=packet.get('literal_cells',False),
                     ocr_mode=packet.get('scan', {}).get('mode', 'after'))
    if packet['agent_policy'] in SCOPE_POLICIES and 'scope_years' in packet:
        original['scope_years']=packet['scope_years']
        if packet.get('require_year') and packet['agent_policy'] in REGISTER_POLICIES:
            original['require_year']=True
    if packet.get('information_dates') in (1,2,3,4) and packet['agent_policy']==V5 and not packet['bound']['archive']:
        original['information_dates'] = packet['information_dates']
    if ordered(packet):
        original['review_format'] = packet['review_format']
    if catalogue(packet) and packet['review_format'] >= 8 and 'local_ocr_sha' in packet:
        local_pdf_text(item, original, saved=packet['local_ocr_sha'])
    if catalogue(packet):
        original['catalogue_model'] = packet.get('catalogue_model')
        if efficient_pdf(packet):
            pdf_layout(item, original)
    if packet['agent_policy']==V5 and 'meeting_index' in packet:
        original['meeting_index']=packet['meeting_index']
    if 'meeting_candidates' in packet:
        # Frozen hints are part of the authenticated request. Recheck the chosen parent at storage.
        original['meeting_candidates']=packet['meeting_candidates']
    return original


def current_catalogue(p):
    if p['review_format']==SOL_FORMAT:
        return text_pdf(p) and p.get('catalogue_model')==pricing.SOL
    if p['review_format'] >= 8:
        return text_pdf(p) and p.get('catalogue_model') in (pricing.LUNA, pricing.TERRA, scope.AGENT_CODEX_MODEL)
    return searchable(p) and p.get('catalogue_model') == pricing.LUNA


def current(p):
    return (active(p) and p['revision'] == E.REVISION and p['classification_mode'] == 'verify'
            and (current_catalogue(p) if catalogue(p) else 'catalogue_model' not in p)
            and p['selective'] and p['source_review'] and p['proof_needed']
            and authenticated(p['bound']) and p['extraction'] == p['bound']['saved']
            and p['coverage']['units'] == len(p['excerpts'])
            and not {'resolution_policy', 'investigation_policy', 'read_policy'}.intersection(p)
            and p['render'] == E.renderer(p['bound']))


class Source:
    """An address selects exact offsets. A display boundary never establishes meaning."""
    def __init__(self, packet):
        self.p = packet
        self.catalogue = catalogue(packet)
        self.text_first = self.catalogue and packet['review_format'] >= 8
        # Format 8 sends text first and permits focused visual follow-ups only.
        self.view_limit = CATALOGUE_VIEWS if self.catalogue and packet['review_format'] >= 6 else MAX_VIEWS
        if self.text_first:
            self.view_limit = 2
        self.pdf = packet['format'] == '.pdf'
        self.pages = packet['coverage']['pages']
        self.lines = {}
        for unit, text in packet['excerpts'].items():
            offsets = [0]
            for line in text.splitlines(keepends=True):
                end = offsets[-1] + len(line)
                if packet['agent_policy'] != LEGACY:
                    # Even a single unwrapped article must be possible to inspect.
                    width = MAX_CHARS // MAX_TOOLS if self.text_first else MAX_CHARS
                    offsets.extend(range(offsets[-1]+width,end,width))
                offsets.append(end)
            self.lines[unit] = offsets
        self.sizes = {u: len(x)-1 for u, x in self.lines.items()}

    def overview(self):
        c = self.p['coverage']
        return dict(format=self.p['format'], print_pages=self.pages, lines=self.sizes,
                    headings=c['headings'], layout_hints=c['flags'], ocr=c['ocr'],
                    publication=self.p['bound']['published'])

    def address(self, ref):
        """Expand exact shorthand only. This neither opens nor grants a citation."""
        key = ref.strip()
        if re.fullmatch(r'p[1-9]\d*', key):
            return key + '.image'
        if re.fullmatch(r't[1-9]\d*', key) and key[1:] in self.sizes:
            return key + ':1-' + str(self.sizes[key[1:]])
        if re.fullmatch(r't[1-9]\d*:[1-9]\d*', key):
            return key + '-' + key.split(':')[1]
        return key

    def select(self, refs, seen):
        """A PDF interval identifies its own full view, but cannot grant unseen pixels."""
        keys = list(dict.fromkeys(self.address(k) for k in refs))
        for key in list(keys):
            if key.startswith('t') and self.pdf and not self.text_first:
                page = self.location(key)['page']
                view = f'p{page}.image'
                L.require(view in seen, f'Open {view} before citing {key}')
                if view not in keys:
                    keys.append(view)
        return keys

    def reopen(self, refs):
        """Use exact locations for recovery. Never run a submitted citation as a search."""
        commands = {}
        for ref in refs:
            key = self.address(ref)
            try:
                if key.startswith('p'):
                    self.view(key)
                else:
                    loc = self.location(key)
                    if self.pdf and not self.text_first:
                        commands[f"p{loc['page']}.image"] = None
                commands[key] = None
            except ValueError:
                # A broken line or region address can locate its page for the
                # next inspection. It still grants no evidence at submission.
                hint = re.match(r'[pt]([1-9]\d*)(?=[:.])', key)
                if self.pdf and not self.text_first and hint and hint[1] in self.lines:
                    commands[f'p{hint[1]}.image'] = None
                continue
        views = [k for k in commands if k.startswith('p')]
        text = [k for k in commands if k.startswith('t')]
        if ordered(self.p):
            # Match the public page order across readers. open() returns any overflow
            # for explicit inspection. Reopening never grants an unserved address.
            views.sort(key=lambda k: (int(k[1:k.index('.')]), not k.endswith('.image')))
            return views + text
        return (views[:MAX_VIEWS] + text)[:MAX_TOOLS]

    def location(self, key):
        match = re.fullmatch(r't([1-9]\d*):([1-9]\d*)-([1-9]\d*)', key)
        L.require(match, 'Use tUNIT:FIRST-LAST')
        unit, first, last = match.groups()
        a, b = int(first), int(last)
        L.require(unit in self.lines and a <= b <= self.sizes[unit], 'Unknown text range')
        start, end = self.lines[unit][a-1], self.lines[unit][b]
        return dict(source=unit, page=int(unit) if self.pdf else None, start=start, end=end,
                    text=self.p['excerpts'][unit][start:end])

    def view(self, key):
        m = re.fullmatch(r'p([1-9]\d*)\.(?:image|region([1-9]))', key)
        L.require(m and int(m[1]) <= self.pages and (self.pdf or not m[2]), 'Unknown original view')
        if not self.pdf:
            return self.p['images'][key]
        if self.catalogue and not m[2]:
            return dict(page=int(m[1]), preview=True)
        return dict(page=int(m[1]), **(dict(region=int(m[2])) if m[2] else {}))

    def next_coverage(self, seen):
        """Choose the next bounded delivery only when the agent asks for coverage."""
        missing = self.missing(seen)
        if self.catalogue:
            return missing[:1]
        if self.pdf:
            pages = (re.match(r'[pt]([0-9]+)', key)[1] for key in missing)
            return list(dict.fromkeys(f'p{page}.image' for page in pages))[:MAX_VIEWS]
        return missing[:MAX_VIEWS if self.pages else MAX_TOOLS]

    def open(self, commands):
        """Only results included in the next receipted input grant citation rights."""
        texts, views, searches, errors = {}, {}, {}, []
        left = MAX_CHARS
        paginate = self.p['agent_policy'] == V5
        remaining = []
        meetings = {}

        def read(key):
            nonlocal left
            if key in texts:
                return
            loc = self.location(key)
            unit = loc['source']
            start,end = map(int,key.split(':')[1].split('-'))
            offsets,text = self.lines[unit],self.p['excerpts'][unit]
            if len(loc['text']) > left:
                L.require(paginate, 'Narrow the requested line range')
                last = bisect_right(offsets, offsets[start-1] + left) - 1
                remaining.append(f't{unit}:{last+1}-{end}')
                if last < start:
                    return
                end = last
                key = f't{unit}:{start}-{end}'
            left -= offsets[end] - offsets[start-1]
            texts[key] = [[n if self.p['agent_policy']==LEGACY else f't{unit}:{n}',
                           text[offsets[n-1]:offsets[n]]] for n in range(start,end+1)]

        for key in commands[:MAX_TOOLS]:
            try:
                if self.p['agent_policy'] != LEGACY:
                    key = self.address(key)
                if paginate and key.startswith('meeting:'):
                    term = key[8:].strip().casefold()
                    L.require(1 <= len(term) <= 80 and any(ch.isalnum() for ch in term),
                              'Supply a literal title fragment or session identifier')
                    hits = [r for r in self.p.get('meeting_index',[]) if term in r['title'].casefold()]
                    meetings[key] = dict(total=len(hits), rows=[
                        {k:r[k] for k in ('title','date','parent')} for r in hits[:12]])
                    continue
                if key.startswith('find:'):
                    q = key[5:].strip().casefold()
                    L.require(0 < len(q) <= 120, 'Supply a short literal search')
                    # Addresses only. A match does not grant access to the surrounding text.
                    hits = []
                    for u, text in self.p['excerpts'].items():
                        offsets = self.lines[u]
                        for j in range(1,len(offsets)):
                            line = text[offsets[j-1]:offsets[j]].rstrip('\r\n')
                            if q in line.casefold():
                                hits.append(f't{u}:{j}-{j}')
                                if len(hits) == 50:
                                    break
                        if len(hits) == 50:
                            break
                    searches[key] = hits
                    continue
                if key.startswith('p'):
                    if paginate and len(views) >= self.view_limit:
                        self.view(key)
                        remaining.append(key)
                        continue
                    L.require(len(views) < self.view_limit, 'Request remaining views next turn')
                    views[key] = self.view(key)
                    if not self.pdf or not key.endswith('.image'):
                        continue
                    unit = key[1:-6]
                    if not self.sizes[unit]:
                        continue
                    if self.catalogue and (unit != '1' or len(self.p['excerpts'][unit]) > 1800):
                        # The complete image is evidence. Long text can still be
                        # opened explicitly. Never grant a range for a preview.
                        continue
                    key = 't' + unit
                if re.fullmatch(r't[1-9]\d*', key) and key[1:] in self.lines:
                    key += ':1-' + str(self.sizes[key[1:]])
                read(key)
            except ValueError as exc:
                errors.append([key, str(exc)])
        out = dict(text=texts, matches=searches, errors=errors)
        if meetings:
            out['meetings'] = meetings
        if paginate:
            remaining.extend(commands[MAX_TOOLS:])
            if remaining:
                out['remaining'] = list(dict.fromkeys(remaining))
        elif len(commands) > MAX_TOOLS:
            errors.append(['limit', 'Some commands omitted'])
        return out, views

    def text_opening(self):
        """Give both readers the same bounded selection of complete text intervals."""
        pages = [n for n in range(1, self.pages+1) if self.p['excerpts'][str(n)].strip()]
        if len(pages) > MAX_TOOLS:
            pages = [pages[i*(len(pages)-1)//(MAX_TOOLS-1)] for i in range(MAX_TOOLS)]
        if sum(self.lines[str(n)][-1] for n in pages) <= MAX_CHARS:
            return [self.address(f't{n}') for n in pages]
        remaining = MAX_CHARS
        result = []
        for i, n in enumerate(pages):
            lines = self.lines[str(n)]
            end = bisect_right(lines, remaining // (len(pages)-i)) - 1
            if end and self.p['excerpts'][str(n)][:lines[end]].strip():
                result.append(f't{n}:1-{end}')
                remaining -= lines[end]
        return result

    def required(self, seen):
        """Catalogue findings require inspected originals, not a full-text certification."""
        if self.text_first:
            return [k for k in self.text_opening() if k not in seen]
        if self.catalogue:
            return [f'p{n}.image' for n in self.catalogue_pages() if f'p{n}.image' not in seen]
        return self.missing(seen)

    def catalogue_pages(self):
        if self.pages <= (self.view_limit if self.p['review_format'] >= 6 else 4):
            return list(range(1, self.pages+1))
        # Prefer a substantial text sample over a blank page or a numerical
        # table. This only selects a view. The agents interpret its contents.
        middle = self.pages//2 + 1
        def weight(n):
            return sum(c.isalpha() for c in self.p['excerpts'][str(n)]), -abs(n-middle)
        return [1, 2, max(range(3, self.pages), key=weight), self.pages]

    def missing(self, seen):
        if self.pages and not self.pdf:
            return [f'p{n}.image' for n in range(1, self.pages+1) if f'p{n}.image' not in seen]
        missing = []
        units = self.sizes.items()
        if self.p['agent_policy'] == V5:
            units = sorted(units, key=lambda pair: int(pair[0]))
        for u, size in units:
            if f'p{u}.image' in seen:
                continue
            if self.pdf and (int(u) in (1, self.pages) or u in self.p['coverage']['flags']
                             or int(u) in self.p.get('scan', {}).get('pages', ())
                             or not self.p['excerpts'][u].strip()):
                missing.append(f'p{u}.image')
            elif self.p['agent_policy'] == V5:
                # Only missing intervals are returned. Adjacent paid deliveries
                # count as one continuous interval, never as unseen text.
                offsets = self.lines[u]
                start = 0
                for a,b in sorted(tuple(map(int, k.split(':')[1].split('-'))) for k in seen
                                  if k.startswith(f't{u}:')) + [(size+1,size)]:
                    while start < a-1:
                        end = min(a-1,bisect_right(offsets,offsets[start]+MAX_CHARS)-1)
                        missing.append('t'+u if not start and end==size else f't{u}:{start+1}-{end}')
                        start = end
                    start = max(start,b)
            elif self.p['agent_policy'] != LEGACY and self.lines[u][-1]>MAX_CHARS:
                offsets = self.lines[u]
                start = 0
                while start < size:
                    end = bisect_right(offsets,offsets[start]+MAX_CHARS)-1
                    if not contains(seen,u,start+1,end):
                        missing.append(f't{u}:{start+1}-{end}')
                    start = end
            elif not contains(seen, u, 1, size):
                missing.append('t' + u)
        return missing

    def evidence(self, keys, seen):
        L.require(keys and len(set(keys)) == len(keys), 'Missing or duplicated evidence')
        refs = {}
        for key in keys:
            if key == 'publisher':
                refs[key] = self.p['bound']['published']
            elif key.startswith('p'):
                L.require(key in seen, 'Original view not received ' + key)
                view = self.view(key)
                refs[key] = view if self.pdf else dict(page=int(key[1:-6]))
            else:
                loc = self.location(key)
                a, b = map(int, key.split(':')[1].split('-'))
                L.require(contains(seen, loc['source'], a, b) and loc['text'].strip(),
                          'No delivered text for ' + key)
                refs[key] = loc
        originals = [k for k in keys if k.startswith('p') and k != 'publisher']
        if self.text_first:
            # Exact, delivered intervals can support catalogue fields. Transcription
            # still calls evidence with the actual page image for each reader.
            L.require(originals or any(k.startswith('t') for k in refs), 'Cite delivered text or an original view')
        elif self.pages:
            L.require(originals, 'Cite the original view')
            if self.pdf:
                pages = {refs[k]['page'] for k in originals}
                L.require(all(v['page'] in pages and f"p{v['page']}.image" in seen
                              for k, v in refs.items() if k.startswith('t')),
                          'Link each text range to its original page')
        else:
            L.require(any(k.startswith('t') for k in keys), 'Cite the original text')
        return refs


def contains(seen, unit, first, last):
    ranges = sorted(tuple(map(int, k.split(':')[1].split('-'))) for k in seen if k.startswith(f't{unit}:'))
    for a, b in ranges:
        if a > first:
            break
        first = max(first, b+1)
    return first > last
