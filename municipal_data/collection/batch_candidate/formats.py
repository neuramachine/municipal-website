"""Local structure and display evidence. Never recalculate workbook formulas."""
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime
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


def workbook(path,literals):
    import openpyxl
    with path.open('rb') as f:
        book=openpyxl.load_workbook(f,data_only=True,keep_links=False)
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
        for row in s.rows:
            line=[]
            for cell in row:
                if (cell.value is None or cell.row in sheet['hidden_rows'] or
                        any(lo<=cell.column<=hi for lo,hi in sheet['hidden_columns'])):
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
