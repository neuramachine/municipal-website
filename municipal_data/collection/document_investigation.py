"""Shared, read-only navigation over one already authorized original.

The caller owns permission checks, rendering, review and publication. Text (including
OCR) is a locator. A search hit, preview or a page number never grants citation rights.
No filesystem, network, provider, shared mutable cache or access to another role.
"""
from bisect import bisect_right
from hashlib import sha256
import json
import re
import unicodedata

# Version 2 is the deployed Collection text and line layout. Keep the width
# independent of per-request budgets. Changes to coordinates require a new version.
VERSION = 2
LINE_WIDTH = 1000


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def normalize(text):
    return ' '.join(text.casefold().split())


def matches(pages, query, *, reverse=False):
    """Positions on a normalized, authorized text index. No claims or citation rights."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('Missing search string')
    for n, text in sorted(pages.items()):
        start = text.find(query)
        if start < 0 and reverse:
            start = text.find(query[::-1])
        if start >= 0:
            yield n, start


def checked_dependencies(dependencies, available):
    """Return just the closed, acyclic subset and its transitive prerequisites."""
    pending = set(available).intersection(dependencies)
    ready = {}
    while pending:
        enabled = {k for k in pending if set(dependencies[k]) <= ready.keys()}
        if not enabled:
            break
        for k in enabled:
            direct = set(dependencies[k])
            ready[k] = direct.union(*(ready[d] for d in direct))
        pending -= enabled
    return ready


def rtl_lines(blocks,default,*,prose=False):
    """Read glyphs in physical order, preserving left-to-right numbers and dates."""
    lines={}
    for block in blocks:
        for line in block.get('lines',[]):
            if line['dir'][0]<.99 or line.get('wmode'):
                return default
            for span in line['spans']:
                for ch in span['chars']:
                    if not ch['c'].isspace():
                        lines.setdefault(round(ch['origin'][1]),[]).append((ch['bbox'],ch['c'],span['size']))
    output=[]
    for _,chars in sorted(lines.items()):
        words=[]
        edge=None
        for box,char,size in sorted(chars,key=lambda t:t[0][0],reverse=True):
            # Wide gaps may separate columns. Never join them into prose.
            if prose and edge is not None and edge-box[2]>size*2:
                return default
            if edge is not None and edge-box[2]>size*.13:
                words.append(' ')
            words.append(char)
            edge=box[0]
        text=''.join(words)
        output.append(re.sub(r'[A-Za-z0-9٠-٩۰-۹]+(?:[.,:/-][A-Za-z0-9٠-٩۰-۹]+)*',lambda m:m[0][::-1],text))
    # Never introduce or discard a non-space character.
    result='\n'.join(output)
    letters=lambda s:sorted(c for c in s if not c.isspace())
    if prose:
        # A missed space must not join two separate quantities or change
        # a date, time or decimal. A hyphen may separate a pair of times.
        numbers=lambda s:sorted(re.findall(r'\d+(?:[.,:/]\d+)*',s))
        if numbers(result)!=numbers(default):
            return default
    return result if letters(result)==letters(default) else default

def pdf_text(page,text):
    """Some PDFs put punctuation in a different stream order than its printed position.
    Work within each publisher block. This is still only a candidate for visual proof.
    """
    import pymupdf
    if len(text)>100000 or not any(unicodedata.bidirectional(c) in ('R','AL') for c in text):
        return text
    raw=page.get_text('rawdict',flags=pymupdf.TEXTFLAGS_TEXT)
    original=[]
    result=[]
    for block in raw['blocks']:
        lines=[''.join(c['c'] for s in line['spans'] for c in s['chars']) for line in block['lines']]
        source=''.join(line+'\n' for line in lines)
        original.append(source)
        # Mixed scripts, combining marks and bidirectional controls require
        # more than a geometric sort. Keep their native reading unchanged.
        directions={unicodedata.bidirectional(c) for c in source}
        if directions & {'R','AL'} and not directions & {'L','NSM','LRE','RLE','LRO','RLO','LRI','RLI','FSI','PDI','PDF'}:
            rebuilt=rtl_lines([block],source,prose=True)
            if rebuilt!=source:
                source=rebuilt+'\n'
        result.append(source)
    return ''.join(result) if ''.join(original)==text else text


class Document:
    """Physical pages use one-based integers. Missing pages are inaccessible."""

    def __init__(self, original, count, pages, *, ocr=(), width=LINE_WIDTH):
        if (type(count) is not int or count < 1 or type(width) is not int or width < 1
                or not isinstance(original, str) or not original
                or any(type(n) is not int or not 1 <= n <= count or not isinstance(t, str)
                       for n, t in pages.items())
                or any(type(n) is not int or n not in pages for n in ocr)):
            raise ValueError('Invalid original or physical page scope')
        self.original = original
        self.count = count
        self.text = dict(sorted(pages.items()))
        self.ocr = frozenset(ocr)
        self.offsets = {}
        for n, text in self.text.items():
            starts = [0]
            for line in text.splitlines(keepends=True):
                end = starts[-1] + len(line)
                starts.extend(range(starts[-1]+width, end, width))
                starts.append(end)
            self.offsets[n] = starts

    @classmethod
    def from_pdf(cls, original, pdf, *, pages, native_hashes=None):
        """Build only the granted physical pages of an already verified PDF.

        The render bundle stores raw text. Check it before reordering glyphs
        for navigation. Never infer OCR or substitute it for the text layer.
        """
        text = {}
        for n in sorted(pages):
            if type(n) is not int or not 1 <= n <= len(pdf):
                raise ValueError('Invalid PDF page scope')
            page = pdf[n-1]
            raw = page.get_text('text')
            if native_hashes is not None and sha256(raw.encode()).hexdigest() != native_hashes.get(n):
                raise ValueError(f'Changed native discovery text on page {n}')
            text[n] = pdf_text(page, raw)
        return cls(original, len(pdf), text)

    def binding(self):
        # Include the permitted subset, line layout and OCR provenance, even for empty pages.
        return digest([VERSION, self.original, self.count, sorted(self.ocr),
                       [[n, sha256(t.encode()).hexdigest(), self.offsets[n]] for n,t in self.text.items()]])

    def locate(self, page, first, last):
        if (any(type(v) is not int for v in (page, first, last)) or page not in self.text
                or not 1 <= first <= last < len(self.offsets[page])):
            raise ValueError('Outside delivered source')
        offsets = self.offsets[page]
        a, b = offsets[first-1], offsets[last]
        return dict(page=page, source=str(page), start=a, end=b, text=self.text[page][a:b])

    def contexts(self, query, *, radius=3, limit=8):
        """Exact line addresses to open, including repeated occurrences on a page."""
        if not query.strip() or len(query)>120 or not 0 <= radius <= 10 or not 1 <= limit <= 50:
            raise ValueError('Invalid source lookup')
        emitted = 0
        for n, text in self.text.items():
            offsets = self.offsets[n]
            end = 0
            for match in re.finditer(re.escape(query), text, re.IGNORECASE):
                first = bisect_right(offsets, match.start())
                last = bisect_right(offsets, match.end()-1)
                if last <= end:
                    continue
                end = min(len(offsets)-1, last+radius)
                yield n, max(1,first-radius), end
                emitted += 1
                if emitted == limit:
                    return

    def coverage(self, intervals=(), images=()):
        """A partial range is not a page. Combine independent calls within one role only."""
        seen = {}
        for n,a,b in intervals:
            self.locate(n,a,b)
            seen.setdefault(n,[]).append((a,b))
        full = set(images)
        if any(type(n) is not int or n not in self.text for n in full):
            raise ValueError('Unissued physical page')
        for n, ranges in seen.items():
            end = 0
            for a,b in sorted(ranges):
                if a > end+1:
                    break
                end = max(end,b)
            if end == len(self.offsets[n])-1 and self.text[n].strip():
                full.add(n)
        partial = seen.keys()-full
        return dict(complete=sorted(full), partial=sorted(partial),
                    unseen=sorted(self.text.keys()-full-partial), restricted=self.count-len(self.text))

    def numeric_index(self, pages, *, limit=80):
        """A compact index of possible year locations, without classifying their meaning."""
        result = {}
        for n in sorted(pages):
            if len(result)==limit:
                break
            tokens = dict.fromkeys(re.findall(r'(?<!\d)[12]\d{3}(?!\d)', self.text[n]))
            if tokens:
                result[str(n)] = list(tokens)[:12]
        return result

    def workspace(self, requested, retained, *, chars, limit):
        """Restore exact prior text intervals in spare space after the new material.

        Only one reader's own issued handles are eligible. Never merge across
        gaps, expand an interval or create a new citation just to fit the budget.
        """
        kept = list(dict.fromkeys(requested))
        covered = {}
        for n,a,b in kept:
            chars -= len(self.locate(n,a,b)['text'])
            covered.setdefault(n, []).append((a,b))
        for n,a,b in retained:
            if len(kept)>=limit or chars<=0:
                break
            if any(lo<=a and b<=hi for lo,hi in covered.get(n,())):
                continue
            size = len(self.locate(n,a,b)['text'])
            if size<=chars:
                chars -= size
                kept.append((n,a,b))
                covered.setdefault(n, []).append((a,b))
        return kept

    def navigation(self, *, chars):
        """Bounded locator for discovery. Keep both edges of truncated pages."""
        if chars < 3:
            raise ValueError('Insufficient locator size')
        head = (chars-1)//2
        return {str(n): t if len(t)<=chars else t[:head]+'…'+t[-(chars-1-head):]
                for n,t in self.text.items()}

    def opening(self, terms, *, chars, limit, backwards=False):
        """An initial view, never an eligibility decision. Preserve nearby continuations.

        Prefer entire matching pages when possible. If they don't fit, show the
        actual hits and let each reader open the remaining ranges independently.
        """
        pages = [n for n,t in self.text.items() if t.strip()]
        if len(pages)<=limit and sum(len(self.text[n]) for n in pages)<=chars:
            return [(n,1,len(self.offsets[n])-1) for n in pages]
        if not pages:
            return []
        order = pages[::-1] if backwards else pages
        hits = {}
        for n in order:
            for term in terms:
                i = self.text[n].rfind(term) if backwards else self.text[n].find(term)
                if i >= 0:
                    hits[n] = bisect_right(self.offsets[n], i)
                    break
        # Numeric range search also offers leads on either side of the window.
        # An identifier may match. Only the reader can establish a period or link.
        years = [v for v in terms if re.fullmatch(r'[12]\d{3}',v)]
        if years:
            for n in order:
                if n in hits:
                    continue
                numbers = list(re.finditer(r'(?<!\d)(?:\d{1,2}[./-]){0,2}([12]\d{3})(?!\d)', self.text[n]))
                after = [m for m in numbers if m[1]>max(years) and
                         (m[0]!=m[1] or re.match(r'[-–/]\d{1,2}[-/]\d{1,2}\b',self.text[n][m.end():m.end()+7])
                          or re.search(r'[12]\d{3}\s*[-–]\s*$',self.text[n][max(0,m.start()-10):m.start()]))]
                if after and any(m[1]<min(years) for m in numbers):
                    hit = after[-1 if backwards else 0]
                    hits[n] = bisect_right(self.offsets[n],hit.start())
        chosen = list(dict.fromkeys([pages[0],pages[-1],*hits]))[:limit]
        # Include the next or previous physical page for broken clauses when possible.
        adjacent = [n+(-1 if backwards else 1) for n in hits]
        more = [n for n in order if n not in chosen and n not in adjacent]
        slots = limit-len(chosen)
        if len(more)>slots:
            more = [more[i*len(more)//slots] for i in range(slots)]
        result = []
        sequence = list(dict.fromkeys([*chosen,*adjacent,*more]))
        for n in sequence:
            if n not in self.text or not self.text[n].strip() or len(result)==limit or not chars:
                continue
            lines = self.offsets[n]
            size = len(lines)-1
            center = hits.get(n, size if backwards and n!=pages[0] else 1)
            first = last = center
            # Share space between hits. Return whole lines with their original addresses.
            left = max(1,(len(chosen) if hits else min(limit,len(sequence)))-len(result))
            allowance = max(chars//left, lines[center]-lines[center-1])
            if n in (pages[0],pages[-1]) and n not in hits and hits:
                allowance = min(allowance,2200)
            allowance = min(chars,allowance)
            if lines[center]-lines[center-1]>allowance:
                continue
            while first>1 and lines[last]-lines[first-2]<=allowance//2:
                first-=1
            while last<size and lines[last+1]-lines[first-1]<=allowance:
                last+=1
            while first>1 and lines[last]-lines[first-2]<=allowance:
                first-=1
            if self.text[n][lines[first-1]:lines[last]].strip():
                result.append((n,first,last))
                chars-=lines[last]-lines[first-1]
        return sorted(result)
