"""Local structure and display evidence. Never recalculate workbook formulas."""
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime
import json
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import ledger as L


def display(value,fmt):
    if isinstance(value,str):
        return value
    if isinstance(value,(date,datetime)):
        # Only print formats whose component order is unambiguous here.
        pattern=fmt.lower()
        if re.fullmatch(r'(?:yyyy|yy|mm?|dd?)(?:[./-](?:yyyy|yy|mm?|dd?)){2}',pattern):
            parts={'yyyy':str(value.year),'yy':str(value.year)[-2:],'mm':f'{value.month:02}',
                   'm':str(value.month),'d':str(value.day),'dd':f'{value.day:02}'}
            return re.sub('[ymd]+',lambda m:parts[m[0]],pattern)
        return None
    if fmt in ('General','@'):
        return str(value)
    match=re.fullmatch(r'(#,##)?0(?:\.(0+))?(%| *"[^"]+")?',fmt)
    if not match or type(value) not in (float,int):
        return None
    places=len(match[2] or '')
    suffix=(match[3] or '').replace('"','')
    x=Decimal(str(value))*(100 if suffix=='%' else 1)
    x=x.quantize(Decimal(1).scaleb(-places),rounding=ROUND_HALF_UP)
    return format(x,(',' if match[1] else '')+f'.{places}f')+suffix


def workbook(path,literals,*,static_cells=False):
    import openpyxl
    with path.open('rb') as f:
        book=openpyxl.load_workbook(f,data_only=not static_cells,keep_links=False)
    pages,info={},{}
    for n,s in enumerate(book,1):
        key=str(n)
        pages[key]=''
        sheet=info[key]=dict(name=s.title,visibility=s.sheet_state,merged=list(map(str,s.merged_cells.ranges)),
                             cells={},hidden_rows=[r for r,d in s.row_dimensions.items() if d.hidden],
                             hidden_columns=[[d.min,d.max] for d in s.column_dimensions.values() if d.hidden])
        if s.sheet_state!='visible':
            continue
        L.require(s.max_row*s.max_column<=2_000_000,'Workbook needs scoped ranges')
        rows=[]
        # Do not expand sparse sheets into millions of empty cells.
        rows_iter=s.rows if not static_cells else populated_rows(s)
        for row in rows_iter:
            line=[]
            for cell in row:
                if (cell.value is None or cell.row in sheet['hidden_rows'] or
                        any(lo<=cell.column<=hi for lo,hi in sheet['hidden_columns'])):
                    continue
                if static_cells and cell.data_type in ('f','e'):
                    continue
                addr=cell.coordinate
                raw=literals.get(s.title,{}).get(addr,str(cell.value))
                fmt=cell.number_format
                shown=display(cell.value,fmt)
                if cell.data_type=='e' or s.conditional_formatting and cell.coordinate in s.conditional_formatting:
                    shown=None
                sheet['cells'][addr]=dict(raw=raw,format=fmt,visible=shown)
                if shown is not None and shown.strip():
                    line.append(addr+': '+shown)
            if line:
                rows.append('\t'.join(line))
        pages[key]='\n'.join(rows)
    return pages,info


def populated_rows(sheet):
    from itertools import groupby
    values=sorted(sheet._cells.values(),key=lambda c:(c.row,c.column))
    for _,row in groupby(values,key=lambda c:c.row):
        yield row


def compact_rows(cells):
    """Address short runs of adjacent cells once. Keep every displayed literal in order."""
    from openpyxl.utils.cell import coordinate_to_tuple
    run=[]
    def encode():
        explicit='\t'.join(addr+': '+value for addr,value in run)
        values=json.dumps([v for _,v in run],ensure_ascii=False,separators=(',',':'))
        block=f'{run[0][0]}:{run[-1][0]} (column order) {values}'
        return min(explicit,block,key=len)
    previous=None
    for addr,cell in cells.items():
        shown=cell['visible']
        if not shown or not shown.strip():
            continue
        row,col=coordinate_to_tuple(addr)
        if run and (previous!=(row,col-1) or len(run)>=128):
            yield encode()
            run.clear()
        run.append((addr,shown))
        previous=(row,col)
    if run:
        yield encode()


def original_cells(path, *, complete=False):
    """Read literals without calculation. Prefer a print if any visible evidence needs it."""
    with ZipFile(path) as book:
        names=book.namelist()
        L.require(len(names)==len(set(names))<=10000 and sum(p.file_size for p in book.infolist())<=100000000,
                  'Complex workbook needs scoped review.')
        L.require(not any(n.lower().endswith('vbaproject.bin') or n.startswith(('xl/embeddings/','xl/activeX/'))
                          for n in names),'Active workbook needs separate review.')
        if complete and any(n.startswith(('xl/drawings/','xl/media/','xl/charts','xl/pivot',
                                         'xl/comments','xl/externalLinks/','xl/connections.xml'))
                            for n in names):
            return None
        for part in book.infolist():
            if complete and part.filename.endswith('.rels') and b'External' in book.read(part):
                return None
            if part.filename.startswith('xl/worksheets/') and part.filename.endswith('.xml'):
                L.require(part.file_size<=8000000 and b'<!DOCTYPE' not in book.read(part),
                          'Large or nonstandard sheet needs scoped review.')
                if complete:
                    sheet=ET.fromstring(book.read(part))
                    if (any(sheet.find('{*}'+k) is not None for k in
                            ('drawing','legacyDrawing','picture','controls','conditionalFormatting'))
                            or any(h.text for h in sheet.findall('{*}headerFooter/*'))
                            or sheet.find('.//{*}f') is not None or sheet.find('.//{*}c[@t="e"]') is not None):
                        return None
    pages,info=workbook(path,{},static_cells=True)
    visible={k:v for k,v in pages.items() if v.strip()}
    if complete:
        if not visible or any(c['visible'] is None for s in info.values() for c in s['cells'].values()):
            return None
        visible={k:'Sheet: '+info[k]['name']+'\n'+v for k,v in visible.items()}
        if sum(map(len,visible.values()))>240000:
            return None
    elif sum(map(len,visible.values()))>240000:
        # Only the last-resort literal review. Preserve every existing packet
        # and never let a smaller encoding replace a required print review.
        visible={k:'\n'.join(compact_rows(info[k]['cells'])) for k in visible}
    L.require(visible and sum(map(len,visible.values()))<=240000,
              'No bounded visible cell review possible. Inspect the original workbook.')
    return visible


def paragraphs(path):
    with ZipFile(path) as z:
        tree=ET.fromstring(z.read('word/document.xml'))
    table={}
    for i,t in enumerate(tree.findall('.//{*}tbl'),1):
        for r,row in enumerate(t.findall('{*}tr'),1):
            for c,cell in enumerate(row.findall('{*}tc'),1):
                for p in cell.findall('.//{*}p'):
                    table[p]=[i,r,c]
    info={}
    for n,p in enumerate(tree.findall('.//{*}p'),1):
        style=p.find('{*}pPr/{*}pStyle')
        info[str(n)]=dict(style=next(iter(style.attrib.values()),'') if style is not None else '',
                          table_row_cell=table.get(p))
    return info


def article(path):
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(path.read_bytes(),'html.parser')
    for el in soup.select('script,style,template,nav,footer,form,noscript,aside,[hidden],[aria-hidden=true]'):
        el.decompose()
    roots=soup.select('article') or soup.select('main,[role=main]')
    L.require(len(roots)==1,'No unique article body. Inspect register, search or error page.')
    root=roots[0]
    text=root.get_text('\n',strip=True)
    links=sum(len(a.get_text(strip=True)) for a in root.select('a'))
    L.require(len(text)>160 and links<len(text)*.35 and not root.select('[role=search],[role=alert]')
              and (root.select('p,table') or root.name=='article'),
              'Ambiguous HTML. Inspect register, search or error page.')
    return text, str(root)
