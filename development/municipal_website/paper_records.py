"""Read admitted, physical PDF pages without relying on a PDF's logical RTL stream."""
from collections import defaultdict
from hashlib import file_digest
import json
from pathlib import Path
import re
import unicodedata

import pymupdf

import answer_deadline
from enrichment import check, digest
from public_records import Line, compact
import source_passages as sp


# PDF glyphs form a visual line. Reverse the RTL line, then restore LTR runs,
# including complete file IDs, decimal quantities, times and dates.
LTR = re.compile(r'[a-zA-Z0-9]+(?:[-/:.,_@][a-zA-Z0-9]+)*')
SENSITIVE = re.compile(r"(?i)\bID[ _-]*\d|ת[\"״'.]?ז\s*:?\s*\d|תעודת\s+זהות|(?<!\d)\d{9}(?!\d)|___")


def logical(chars):
    pieces = []
    edge = None
    for x, right, value, size in sorted(chars):
        # Keep a real space whose edge slightly overlaps a neighbouring
        # glyph. Ignore a spacer painted on top of another character.
        if value.isspace() and any(l-.25 <= x and (x+right)/2 < r-.25 and not s.isspace()
                                   for l,r,s,_ in chars):
            continue
        if edge is not None and x-edge > .29*size:
            pieces.append(' · ' if x-edge > size*1.75 else ' ')
        edge = right
        pieces.append(value)
    text = compact(''.join(pieces))
    text = re.sub(r'(?<=\d)\s*_\s*(?=\d)', '_',text)
    if re.search('[א-ת]',text):
        text = LTR.sub(lambda m:m[0][::-1], text[::-1])
        text = re.sub(r'(?: ·)+ ', ' · ',text)
        text = re.sub(r'\s+([:,.])(?=\s|$)',r'\1',text)
    return text


def font_characters(page, name):
    """Resolve an unmapped glyph only through the printed font's own character map."""
    def key(value):
        return re.sub('[- ]', '', re.sub('^[A-Z]{6}[+]', '', value))
    matches = {(xref, encoding) for xref, _, _, face, _, encoding, *_ in page.get_fonts()
               if key(name) == key(face)}
    if len(matches) != 1:
        return {}
    xref, encoding = matches.pop()
    if not xref or encoding != 'Identity-H':
        return {}
    try:
        raw = page.parent.extract_font(xref)[3]
        if not raw:
            return {}
        font = pymupdf.Font(fontbuffer=raw)
        values = defaultdict(set)
        for point in font.valid_codepoints():
            gid = font.has_glyph(point, fallback=False)
            if gid:
                c = chr(point)
                # A painted soft hyphen is a visible hyphen here. These
                # pairs can share a glyph in the same embedded font.
                values[gid].add(' ' if c.isspace() else '-' if c=='\u00ad' else c)
    except (ValueError, RuntimeError, OverflowError):
        return {}
    return {gid: c for gid, choices in values.items() if len(choices) == 1
            for c in choices if c.isprintable() and c != '\ufffd'}


def characters(page):
    """Called only after the catalog has validated the printed page and its masks."""
    images = [(i,pymupdf.Rect(rect)) for i,(kind,rect) in enumerate(page.get_bboxlog()) if kind=='fill-image']
    by_y = defaultdict(list)
    glyphs = None
    fonts = {}
    incomplete = set()
    bounds = page.rect * page.derotation_matrix
    for span in page.get_texttrace():
        if span['type']!=0 or span['opacity']!=1 or span['dir']!=(1,0):
            continue
        if (span['color'] and min(span['color'])>.85 or
                any(i>span['seqno'] and box.intersects(span['bbox']) for i,box in images)):
            continue
        missing = {gid for code,gid,*_ in span['chars'] if code==65533}
        if missing:
            # A standalone .notdef outline (for example an empty bullet)
            # has no encoded value. It supplies no mark or selection.
            if missing == {0} and len(span['chars']) == 1:
                continue
            name = span['font']
            if name not in fonts:
                fonts[name] = font_characters(page, name)
            # A different font can paint the number on the same baseline.
            # Never keep it alone when the rest of its value is unreadable.
            if not missing.issubset(fonts[name]):
                incomplete.update(round(y,1) for _,_,(x,y),_ in span['chars']
                                  if bounds.contains(pymupdf.Point(x,y)))
                continue
        for code,gid,(x,y),rect in span['chars']:
            if code<32 or not bounds.contains(pymupdf.Point(x,y)):
                continue
            char = fonts[span['font']][gid] if code==65533 else chr(code)
            # Some embedded fonts return modifier symbols or private-use
            # codes in the paint trace. Consult the decoded glyph at the
            # very same origin and font, never a nearby or hidden line.
            if code!=65533 and unicodedata.category(char) in ('Sk','Lm','Co'):
                if glyphs is None:
                    glyphs=defaultdict(set)
                    flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
                    for block in page.get_text('rawdict',flags=flags)['blocks']:
                        for line in block.get('lines',()):
                            for run in line['spans']:
                                for c in run['chars']:
                                    glyphs[run['font'],c['origin']].add(c['c'])
                choices=glyphs[span['font'],(x,y)]
                if len(choices)==1 and (value:=next(iter(choices))).isalpha():
                    char=value
            by_y[round(y,1)].append((x,rect[2],char,span['size']))
    if incomplete:
        for y in list(by_y):
            if any(abs(y-v)<=1.7 for v in incomplete):
                del by_y[y]
    return by_y


def lines(page):
    yield from visual_lines(characters(page))


def visual_lines(by_y):
    group = []
    base = 0
    for y,row in sorted(by_y.items()):
        if group and y-base>1.7:
            text=logical(group)
            if text:
                yield base,text
            group=[]
        if not group:
            base=y
        group.extend(row)
    if group:
        text=logical(group)
        if text:
            yield base,text


def grid_header(rows, boxes):
    """A printed label belongs only to data columns inside its ruled cell."""
    # A spanning page title is not the first column. A blank row-number
    # heading is common in minutes and question / response tables.
    start = next((i for i,r in enumerate(rows[:4]) if sum(map(bool,r)) >= 2), None)
    if start is None:
        return 0, []
    for end in range(start + 1, min(start + 4, len(rows))):
        cells = boxes[end].cells
        if not all(cells) or not any(re.search(r'\d', v) for v in rows[end]):
            continue
        labels = [''] * len(cells)
        for r in range(start, end):
            for value, box in zip(rows[r], boxes[r].cells):
                if not box or not value:
                    continue
                if (len(value) > 52 or re.search(r'[|_]', value) or SENSITIVE.search(value)
                        or re.search(r'\d', value) and not re.fullmatch(r'\d+(?:[+-]\d*)',value)):
                    return 0, []
                for j, cell in enumerate(cells):
                    if box[0] <= cell[0]+.2 and cell[2] <= box[2]+.2:
                        labels[j] = (labels[j]+' '+value).strip()
        printed = [v for v in labels if v]
        if (len(printed) >= max(2,len(labels)-1) and len(printed)==len(set(printed))
                and all(re.search('[א-תA-Za-z]', v) for v in printed)
                and (end==start+1 or any(sum(bool(x) for x in b.cells)<len(cells)
                                         for b in boxes[start:end]))):
            return end, labels
    return 0, []


def grid_caption(chars, bounds):
    """Keep a single short printed line directly above a ruled table."""
    left,top,right,_=bounds
    near={y:row for y,row in chars.items() if row and 0<top-y<=12}
    lines=list(visual_lines(near))
    if len(lines)!=1:
        return ''
    _,label=lines[0]
    # Reject clipped lines, values and separate columns.
    if (not 3<=len(label)<=75 or not re.search('[א-תA-Za-z]',label)
            or re.search(r'[\d@|·_/.!?=]',label) or SENSITIVE.search(label)
            or any(not g[2].isspace() and (g[0]<left-1 or g[1]>right+1)
                   for row in near.values() for g in row)):
        return ''
    return label


def printed_grid(page, by_y, paths=None):
    """Remove ruled tables from the paragraph stream and read one physical row at a time."""
    if page.rotation or not by_y:
        return []
    if paths is None:
        paths = page.get_cdrawings()
    rules = [s for p in paths for s in p['items'] if s[0] in ('l','re')]
    if not 6 <= len(rules) <= 1800 or len(by_y)>500:
        return []
    # In particular, underlined headings are not grids.
    if (sum(s[0]=='re' or abs(s[1][0]-s[2][0])<1 for s in rules)<3 or
            sum(s[0]=='re' or abs(s[1][1]-s[2][1])<1 for s in rules)<3):
        return []
    found = []
    for table in page.find_tables(strategy='lines_strict').tables:
        if table.row_count<2 or table.col_count<2:
            continue
        x0,y0,x1,y1 = table.bbox
        area = {}
        for y,chars in list(by_y.items()):
            if y0<y<=y1:
                area[y] = [g for g in chars if x0 <= (g[0]+g[1])/2 < x1]
                by_y[y] = [g for g in chars if not x0 <= (g[0]+g[1])/2 < x1]
        if table.col_count>24 or table.row_count*table.col_count>1200:
            continue
        def field(box):
            left,top,right,bottom = box
            cell = {y:[g for g in chars if left <= (g[0]+g[1])/2 < right]
                    for y,chars in area.items() if top < y <= bottom}
            return compact(' '.join(text for _,text in visual_lines({y:v for y,v in cell.items() if v})))
        rows = [[field(cell) if cell else '' for cell in row.cells] for row in table.rows]
        skip, header = grid_header(rows, table.rows)
        # A page masthead immediately above an already labelled table
        # is not a row qualifier. Keep those fully headed tables intact.
        in_margin=y0<page.rect.height*.12
        caption='' if in_margin and header and all(header) else grid_caption(by_y,table.bbox)
        # A two-column table can have an unnamed stub and a single
        # labelled numeric column. Require repeated physical alignment.
        if (not header and caption and table.col_count==2 and len(rows)>=3 and
                sum(map(bool,rows[0]))==1 and all(all(r.cells) for r in table.rows)):
            col=0 if rows[0][0] else 1
            label=rows[0][col]
            if (re.fullmatch(r'[א-תA-Za-z][א-תA-Za-z "\u05f4-]{1,51}',label)
                    and all(re.fullmatch(r'\d[\d,.]*%?',r[col]) and re.search('[א-תA-Za-z]',r[1-col])
                            for r in rows[1:])):
                skip,header=1,rows[0]
        rtl = bool(re.search('[א-ת]', ' '.join(v for r in rows for v in r)))
        for i, row in enumerate(rows[skip:],skip):
            if sum(map(bool,row))<2:
                continue
            # A merged data cell could span two different headings.
            # Never print an inferred association for it.
            labels = header if header and all(table.rows[i].cells) else [''] * len(row)
            parts = [(h+' = ' if h else '')+v for h,v in zip(labels,row) if v]
            text = ' | '.join(reversed(parts) if rtl else parts)
            if caption and all(table.rows[i].cells):
                text=caption+' · '+text
            if len(text)<=900 and not SENSITIVE.search(text):
                found.append(text)
    return found


def passages(page):
    """Keep full clauses and field labels. Skip tables with uncertain row/column alignment."""
    yield from paragraphs(lines(page))


def printed_words(text):
    """Also admit alphabetic runs in other left-to-right scripts.

    Combining marks, font modifier codes and private glyphs alone do
    not establish readable text in a PDF text layer.
    """
    return bool(re.search(r'[א-תA-Za-z]{2,}',text) or
                any(len(w)>1 and all(unicodedata.category(c) in ('Ll','Lu','Lt','Lo')
                    and unicodedata.bidirectional(c)=='L' for c in w)
                    for w in re.findall(r'[^\W\d_]+',text)))


def paragraphs(rows):
    pending=[]
    last=0
    for y,text in rows:
        if (text.count(' · ')>4 or len(text)>480 or SENSITIVE.search(text) or
                re.fullmatch('[a-zA-Z ._]+',text) and len(re.findall('[a-zA-Z]{2,}',text))<3
                or not re.search(r'[\w\d]',text)):
            if pending:
                yield compact(' '.join(pending))
                pending=[]
            continue
        if pending and (y-last>23 or len(' '.join(pending))+len(text)>400 or
                        pending[-1].endswith(('.','!','?')) or re.match(r'^\d+[.)]\s',text)
                        or text.endswith(':') and len(text)<45):
            yield compact(' '.join(pending))
            pending=[]
        if len(text)>1 and (pending or re.search(r'[א-תA-Za-z]',text) or printed_words(text)):
            if pending and pending[-1].count(' · ')==text.count(' · ') and ' · ' in text:
                a,b = pending[-1].split(' · '), text.split(' · ')
                if not re.search('[א-ת]',text):
                    b.reverse()
                if all(t.endswith(':') for t in a) or all(':' not in t for t in (*a,*b)):
                    pending[-1]=' · '.join(x+' '+v for x,v in zip(a,b))
                    last=y
                    continue
            pending.append(text)
        last=y
    if pending:
        yield compact(' '.join(pending))


def ballots(page):
    """Read one contiguous for/against block even when a line is very short."""
    rows=list(lines(page))
    for ((y,title),(y1,yes),(y2,no)) in zip(rows,rows[1:],rows[2:]):
        if (max(y1-y,y2-y1)<=24 and re.fullmatch(r'הצבעה\s*:',title)
                and re.fullmatch(r'בעד:\s*\d{1,3}\.?',yes)
                and re.fullmatch(r'נגד:\s*\d{1,3}\.?',no)):
            yield ' '.join((title,yes,no))


def roster(page):
    """Keep each name with its printed vote. Leave split rows unclassified."""
    for _,text in lines(page):
        if re.fullmatch(r'\d{1,3} · [א-ת \-״׳]+ · [^·]{2,72} · '
                        r'(?:בעד|נגד|נמנע[הת]?|לא השתת(?:ף|פה) בהצבעה|לא נמצא[הת]?)',text):
            yield text


def labelled_lines(rows):
    """Keep a short printed heading with its immediate value, never across a skipped line."""
    rows=list(rows)
    for i,((a,label),(b,value)) in enumerate(zip(rows,rows[1:])):
        if (not 4<=len(label)<=110 or not 1<=len(value)<=180 or not 4<=b-a<=46
                or not re.search('[א-תA-Za-z]{2,}',label) or not re.search(r'\d',value)
                or any('·' in s or SENSITIVE.search(s) for s in (label,value))
                or re.search(r'(?:\d[ -]?){9}|[_|�]|\.{3}',label+' '+value)):
            continue
        # A numbered paragraph begins a new item. A long wrapped sentence
        # must be read by the ordinary paragraph reader, including its limits.
        if (not label.endswith(':') and (b-a<=23 or value.isdigit() or re.search(r'[.,;?!]$',label))
                or re.match(r'^(?:\d+[.)]\s|\[\d+\])',value) or value.endswith((',',':','-'))):
            continue
        if i+2<len(rows) and rows[i+2][0]-b<=23 and not value.endswith(('.','!','?')):
            if len(value.split())>6 or re.match(r'^[א-תA-Za-z]',rows[i+2][1]) and not rows[i+2][1].endswith(':'):
                continue
        yield label,value


def native(catalog, doc, page, *, ballot=False, roll=False, include_labels=False):
    if not sp.eligible(catalog,doc,[page]):
        return []
    path,media,sha = catalog.source(doc)
    if media!='application/pdf' or sha!=catalog.rows[doc]['sha256']:
        return []
    answer_deadline.remaining()
    with path.open('rb') as stream:
        if file_digest(stream,'sha256').hexdigest()!=sha:
            return []
    with pymupdf.open(path) as pdf:
        if not 1<=page<=len(pdf):
            return []
        read=roster if roll else ballots if ballot else passages
        pg=pdf[page-1]
        rows=None
        grid=[]
        columns=[]
        if include_labels and not (ballot or roll):
            from native_columns import shaded_rows
            cells=characters(pg)
            paths=pg.get_cdrawings()
            columns=list(shaded_rows(pg,cells,paths))
            grid=printed_grid(pg,cells,paths)
            grid.extend(t for t in columns if t not in grid)
            rows=list(visual_lines({y:v for y,v in cells.items() if v}))
        texts=paragraphs(rows) if rows is not None else read(pg)
        output=[Line(doc,'pdf',text,page=page,fields=('printed_columns' if text in columns else
                                                     'ruled_grid' if text in grid else None))
                for text in [*grid,*texts]
                if len(text)>=8 and printed_words(text)]
        if rows is not None:
            for label,value in labelled_lines(rows):
                if not any(label+' '+value in r.text for r in output):
                    output.append(Line(doc,'pdf',label+' '+value,page=page,heading=label))
        return output


APPLICATION=r'\d+(?:-\d+)?/\d{4}'
REGISTER=re.compile(r'^פרטי בקשה ('+APPLICATION+r') בקשה להיתר \1\b')
STATUS=re.compile(r'מצב הבקשה: [^.\n]{1,58}\. הסטטוס הרשמי: [^.\n]{1,58}\.')
CURRENT=re.compile(r'[א-ת ]{2,30} \d{2}/\d{2}/\d{4} [–-] השלב הנוכחי\.')


def register_excerpt(query,statements):
    """Keep a stage marker with its dated label, on the disclosed register page only."""
    if not statements or len({s['reference'] for s in statements})!=1:
        return
    body=statements[0].get('quote') or ''
    register=REGISTER.match(body)
    if (not register or set(re.findall(APPLICATION,query))!={register[1]}
            or not sp.vocabulary(query)&{'שלב','סטטוס','מצב'}):
        return
    status=STATUS.findall(body)
    stages=CURRENT.findall(body)
    if (len(status)==len(stages)==1 and body.count('פרטי בקשה ')==1
            and all(s.get('quote')==body for s in statements)):
        stage=stages[0].strip()
        if not any(stage in s['text'] for s in statements):
            # Always retain the exact source text. A date from a later
            # event, e.g. an inspection, is not the date of the stage.
            for item in statements:
                if item['text'].strip() in stage:
                    item['text']=stage
                    return
            statements.append(dict(statements[0],text=stage))


def application_fields(lines, date, selector):
    """Bind parcel fields to the sole application header and date on the same sheet."""
    headers=[s for s in lines if re.search(r'מספר בקשה\s*:',s)]
    stamps='/'.join(reversed(date.split('-')))
    if len(headers)!=1 or re.findall(r'בתאריך:\s*(\d+/\d+/\d+)\b',headers[0])!=[stamps]:
        return
    header=re.search(r'מספר בקשה:\s*('+APPLICATION+r')\b.*?תיק בניי?ן:\s*(\d+/\d+)\b',headers[0])
    if not header or set(re.findall(APPLICATION,selector or ''))!={header[1]}:
        return
    land={line for line in lines if re.fullmatch(r'גוש: \d+ · חלקה: \d+ · מגרש: \d+(?:_\d+)?',line)}
    if len(land)!=1:
        return
    return 'מספר בקשה '+header[1]+' · תיק בניין '+header[2]+' · '+land.pop()


def application_page(index,i):
    """Return only the uniquely identified sheet of this reviewed licensing decision."""
    m,doc,pages,_=index.context.decisions[i]
    event=index.context.claims.events.get(m['id'],{})
    if (event.get('source',{}).get('sha')!=index.catalog.rows[doc]['sha256']
            or event.get('pages')!=list(pages) or event.get('observed')!=m['date']
            or not re.search(APPLICATION,event.get('selector') or '') or not 1<=len(pages)<=3):
        return
    candidates=[]
    for p in pages:
        lines=[r.text for r in native(index.catalog,doc,p)]
        if codes:=application_fields(lines,m['date'],event['selector']):
            candidates.append((p,codes,lines))
    if len(candidates)==1:
        return candidates[0]


def application_note(index, row, query, focus):
    """Attach a named requirement only where the dated application states who asked."""
    if not focus.get('selector') or not re.search(APPLICATION,focus['selector']):
        return
    words=sp.vocabulary(query)
    if not words & {'דרש','דרשה','דרשו','לבקשת','דרישה','מיגון','בעקבות'}:
        return
    sheet=application_page(index,row)
    if not sheet:
        return
    page,_,lines=sheet
    notes=[s for s in lines if s.startswith('הערות והסברים:') and len(s)<=210 and
           re.search(r'\bו?לפי (?:בקשת|דרישת) ',s) and not SENSITIVE.search(s)
           and len(words & sp.vocabulary(s) & sp.vocabulary(focus['text']))>=2]
    if len(notes)==1:
        return f'עמ׳ {page} · '+notes[0]


def reviewed(index, *, identity=False):
    path=Path(__file__).with_name('data')/'reader-pages.json'
    if not path.is_file():
        return
    bundle=json.loads(path.read_bytes())
    check(digest(bundle['records'])==bundle['digest'], 'Changed page reading receipt')
    if index.city!=bundle['city']:
        return
    for row in bundle['records']:
        doc=row['doc']
        meta = index.catalog.rows.get(doc, {})
        if (row.get('identity',False) is identity and row['review'] in ('confirmed','corrected')
                and meta.get('sha256')==row['sha']
                and meta.get('media_type')=='application/pdf'
                and not meta['retrieval_status'].startswith(('sealed','excluded'))):
            for text in row['lines']:
                yield Line(doc,'scan',text,page=row['page'])


def decisions(index):
    """Join only existing independently reviewed claims, never general event summaries."""
    ctx = getattr(index,'context',None)
    if not ctx:
        return
    for i in ctx.claims.records.values():
        if i not in ctx.decisions:
            continue
        m,doc,pages,quote=ctx.decisions[i]
        if not pages:
            continue
        day='.'.join(reversed(m['date'].split('-')))
        text=f"{day} · {m['subject']} · {m['summary']}"
        if len(text)<=540:
            # A later step may say only "the same application". Keep its
            # published project heading for routing, separate from the finding.
            titles=[ctx.projects[p] for p in sorted(ctx.issues.get(m['id'],())) if p in ctx.projects]
            event=ctx.claims.events.get(m['id'],{})
            if (event.get('source',{}).get('sha')==index.catalog.rows[doc]['sha256']
                    and event.get('pages')==list(pages) and event.get('selector')):
                titles.append(event['selector'])
            heading=' · '.join(dict.fromkeys(titles))[:200]
            yield Line(doc,'decision',text,heading,quote,page=pages[0],fields=i)


def routes(index,timeline):
    """Screen headings guide page discovery. They are never submitted as page evidence."""
    out=[]
    for e in timeline.get('events',{}).values():
        sha=(e.get('source')or{}).get('sha')
        doc=timeline['source_copies'].get(sha)
        row=index.catalog.rows.get(doc,{})
        if (not doc or row.get('media_type')!='application/pdf' or row.get('sha256')!=sha or
                not e.get('pages') or row['retrieval_status'].startswith(('sealed','excluded'))):
            continue
        key=' '.join(filter(None,(e.get('heading'),e.get('source_title'),e.get('display_date'),e.get('body'))))
        out.append((doc,tuple(e['pages']),sp.vocabulary(key)))
    return out
