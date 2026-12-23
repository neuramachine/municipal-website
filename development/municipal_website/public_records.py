"""Read public records from the signed local edition, preserving field and source boundaries."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from enrichment import check, digest
import source_html


@dataclass(frozen=True, slots=True)
class Line:
    doc: str
    kind: str
    text: str
    heading: str = ''
    quote: str = ''
    page: int = 1
    fields: object = None
    document_only: bool = False


def compact(value):
    return ' '.join(str(value).split())


# Field captions for structured public exports. Do not translate place or person names.
LABELS = {'branch_name':'שם הסניף', 'branch_code':'מספר סניף', 'name':'שם', 'address':'כתובת',
          'city':'יישוב', 'telephone':'טלפון', 'zipcode':'מיקוד', 'branch_type':'סוג סניף',
          'ktovet':'כתובת', 'miktzoa':'מקצוע', 'mispar_mosah':'מספר מוסך', 'shem_mosah':'שם המוסך',
          'sug_mosah':'סוג מוסך', 'yishuv':'יישוב', 'location':'מיקום', 'station_name':'שם התחנה',
          'station_number':'מספר תחנה', 'company':'חברה', 'authority_name':'שם הרשות',
          'shared_two_rooms':'דירת שני חדרים משותפת', 'shared_three_rooms':'דירת שלושה חדרים משותפת',
          'single_subject_to_eligibility':'דירת יחיד בכפוף לזכאות'}
PAYMENTS = {'internet':'אינטרנט', 'municipal property tax':'ארנונה', 'electricity':'חשמל',
            'water above allowance':'מים מעבר למכסה'}

# The same public field meanings as the map detail cards. Keep geometry,
# internal keys and unrecognised attributes out of the language model.
FEATURE_COLUMNS = {
    'pl_name':'שם תכנית','pl_number':'מספר תכנית','entity_subtype_desc':'סוג תכנית',
    'station_desc':'סטטוס במקור','shem_misgeret':'שם מוסד','shem_yishuv':'יישוב',
    'sug_chinuch':'סוג חינוך','shlav_chinuch':'שלב חינוך','ktovet':'כתובת',
    'sug_pikuach':'סוג פיקוח','maamad':'מעמד','migzar':'מגזר',
    'semel_misgeret_irgunit':'סמל מוסד','yechidat_divuach':'יחידת דיווח',
    'herkev_uchlusiya':'הרכב אוכלוסיה','mosadstate':'מצב מוסד','mezahe_edu':'סמל מוסד',
    'mispar_bait':'מספר בית','mosadname':'שם מוסד','mosadtype':'סוג מוסד',
    'streetname':'רחוב','housenum':'מספר בית','settlement':'יישוב',
    'city_name':'יישוב','adress':'כתובת','kartoniot_type':'סוג קרטונית',
    'fname':'שכונה','setl_name':'יישוב','warning_note':'הסתייגות',
    'muni_heb':'רשות','machoz':'מחוז','sug_muni':'סוג רשות',
    'ipnameheb':'אזור תעשייה','lotnum':'מספר מגרש','cdpnum':'תכנית',
    'gisstatusheb':'מצב במפה שנשמרה','disclaimerheb':'הסתייגות',
    'blocknumber':'גוש','parcelnumber':'חלקה','landtypedesc':'סוג קרקע',
    'num':'מספר תא שטח','mavat_name':'ייעוד במקור',
    'district_name':'מחוז','internet_short_status':'מצב התכנית','pl_landuse_string':'ייעודי קרקע',
    'plan_charactor_name':'אופי התכנית','plan_county_name':'מרחב תכנון'}


def feature_records(data, city):
    """Read the public part of one signed GeoJSON/ArcGIS feature at a time."""
    if isinstance(data,dict) and data.get('type')=='Feature':
        data={'features':[data]}
    if not isinstance(data,dict) or not isinstance(data.get('features'),list) or not city:
        return
    seen=set()
    for feature in data['features']:
        if not isinstance(feature,dict):
            continue
        row=feature.get('properties') or feature.get('attributes')
        if not isinstance(row,dict):
            continue
        if row.get('pl_number') and isinstance(row.get('pl_name'),str):
            town=row.get('jurstiction_area_name') or row.get('ja_concat')
            if town and town!=city:
                continue
            if row.get('num') and row.get('mavat_name'):
                # A plan cell is scoped by the printed plan number and its
                # own number. Do not infer a location from the map title.
                keys=('pl_number','pl_name','num','mavat_name','station_desc')
            elif town or re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',row['pl_name']):
                keys=('pl_number','pl_name','entity_subtype_desc','station_desc','district_name',
                      'internet_short_status','plan_county_name','plan_charactor_name','pl_landuse_string')
            else:
                continue
        elif row.get('shem_yishuv')==city and row.get('shem_misgeret'):
            keys=('shem_misgeret','shem_yishuv','sug_chinuch','shlav_chinuch','ktovet','mispar_bait',
                  'sug_pikuach','migzar','maamad','yechidat_divuach','herkev_uchlusiya','semel_misgeret_irgunit')
        elif row.get('settlement')==city and row.get('mosadname'):
            keys=('mosadname','settlement','mosadtype','streetname','housenum','mosadstate','mezahe_edu')
        elif row.get('city_name')==city and row.get('kartoniot_type'):
            keys=('adress','city_name','kartoniot_type')
        elif row.get('setl_name')==city and row.get('fname'):
            keys=('fname','setl_name','warning_note')
        elif row.get('muni_heb')==city:
            keys=('muni_heb','machoz','sug_muni')
        elif row.get('ipnameheb')==city and row.get('cdpnum') and row.get('disclaimerheb'):
            keys=('lotnum','ipnameheb','cdpnum','gisstatusheb','disclaimerheb')
        elif (row.get('blocknumber') and row.get('parcelnumber') and
              str(row.get('gush_num'))==str(row['blocknumber'])):
            # Only a block AND parcel together can locate this row. The
            # source may cover neighbouring municipalities as well.
            keys=('blocknumber','parcelnumber','landtypedesc')
        else:
            continue
        values={k:row[k] for k in keys if type(row.get(k)) in (str,int) and compact(row[k])}
        if any(row.get(k) and k not in values for k in keys):
            continue
        if any(k not in values for k in keys[:2]):
            continue
        text=' · '.join(f'{FEATURE_COLUMNS[k]} {compact(v)}' for k,v in values.items())
        if len(text)<=460 and text not in seen and not re.search(r'https?://|@|(?<!\d)\d{9}(?!\d)',text):
            seen.add(text)
            yield text,json.dumps(values,ensure_ascii=False)


def feature_lines(doc,entry,city):
    """A single signed map object can be looked up within its own snapshot.

    Keep its volatile locator out of public text, embeddings, the language model
    and quotes. Never use it as a stable institutional or geographic identifier.
    """
    locator=None
    if isinstance(entry,dict) and entry.get('type')=='Feature':
        row=entry.get('properties')
        if isinstance(row,dict) and type(row.get('objectId')) is int and row['objectId']>0:
            locator=('snapshot_locator',str(row['objectId']))
    for text,quote in feature_records(entry,city):
        yield Line(doc,'feature',text,quote=quote,fields=locator)


def map_labels(obj, city):
    """Location search results establish only the literal published name and type."""
    if not isinstance(obj,dict) or not city:
        return
    response=obj.get('response',obj)
    if not isinstance(response,dict):
        return
    names={'address':'כתובת','street':'רחוב','poi':'מקום','neighborhood':'שכונה'}
    for item in response.get('results',response.get('features',[response])) or ():
        if not isinstance(item,dict) or not isinstance(item.get('text'),str):
            continue
        text=compact(item['text'])
        kind=names.get(item.get('type'))
        if (kind and 4<=len(text)<=140 and not re.search(r'https?://|@|(?:\d[- ]?){8,}',text)
                and re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',text)):
            yield kind+' במפה · '+text, json.dumps(dict(text=text,type=item['type']),ensure_ascii=False)


# Official exports may contain a filtered list under "residents" and a
# much larger national "total". Only the row itself can identify its town.
# Each schema specifies its locality, subject and other public columns.
REGISTER_COLUMNS = (
    ('yishuv','shem_mosah', ('sug_mosah','miktzoa','ktovet')),
    ('ISV_SHEM_ISHUV','SHEM_MOSAD', ('TEUR_TAT_SUG_MISGERET','TEUR_SUG_CHINUCH',
                                     'TEUR_SHLAV_HINUH','TEUR_STATUS')),
    ('שם עיר','שם מעון', ('שנת לימוד','שנת לימוד עברי','שם רחוב','מספר בית','תאריך פתיחה',
                            'תפוסת תינוקות','תפוסת פעוטות','תפוסת בוגרים')),
    ('LamasName','ProjectName', ('LotteryId','LotteryStatusValue','LotteryHousingUnits',
                                 'Subscribers','Winners')),
    ('שם_ישוב','סהכ', ()),
)
REGISTER_LABELS = {
    'ISV_SHEM_ISHUV':'יישוב','SHEM_MOSAD':'שם מוסד','TEUR_TAT_SUG_MISGERET':'סוג מסגרת',
    'TEUR_SUG_CHINUCH':'סוג חינוך','TEUR_SHLAV_HINUH':'שלב חינוך','TEUR_STATUS':'מצב במקור',
    'LamasName':'יישוב','ProjectName':'פרויקט','LotteryId':'מספר הגרלה',
    'LotteryStatusValue':'מצב ההגרלה במקור','LotteryHousingUnits':'דירות בהגרלה',
    'Subscribers':'נרשמים','Winners':'זוכים','שם_ישוב':'יישוב','סהכ':'סה״כ תושבים'}


def register_rows(doc, data, city):
    if (not city or not isinstance(data,dict) or not isinstance(data.get('residents'),list)
            or type(data.get('total')) is not int or data['total']<len(data['residents'])):
        return
    for row in data['residents']:
        if not isinstance(row,dict):
            continue
        matches=[(key,name,cols) for key,name,cols in REGISTER_COLUMNS
                 if isinstance(row.get(key),str) and compact(row[key])==city and name in row]
        if len(matches)!=1:
            continue
        key,name,cols=matches[0]
        labels={**LABELS,**REGISTER_LABELS}
        if name=='סהכ':
            cols=tuple(k for k in row if re.fullmatch(r'גיל_\d+_(?:\d+|פלוס)',k))
            if (len(cols)<2 or not all(re.fullmatch(r'[0-9]{1,8}',str(row[k])) for k in (name,*cols))
                    or sum(int(row[k]) for k in cols)!=int(row[name])):
                continue
            for k in cols:
                _,lo,hi=k.split('_')
                labels[k]='גיל '+lo+(' ומעלה' if hi=='פלוס' else '–'+hi)
        elif not isinstance(row[name],str) or not compact(row[name]):
            continue
        values={k:row[k] for k in (name,key,*cols) if type(row.get(k)) in (str,int) and compact(row[k])}
        text=' · '.join(f'{labels.get(k,k)} {compact(v)}' for k,v in values.items())
        if len(values)<3 or len(text)>460 or re.search(r'https?://|@|(?<!\d)\d{9}(?!\d)',text):
            continue
        yield Line(doc,'registry',text,quote=json.dumps(values,ensure_ascii=False),
                   fields=compact(row[name]) if len(data['residents'])>1 else '')


def row_text(values):
    return ' · '.join(f"{LABELS.get(k, k.replace('_',' '))} {v}" for k,v in values.items()
                      if k != '_id' and type(v) in (str, int, float) and v != '')


def records(raw, city, *, catalog_fields=False):
    data = json.loads(raw)
    if not isinstance(data, dict):
        return
    for row in data.get('records', ()):
        if not isinstance(row, dict) or city not in row.values():
            continue
        value = row_text(row)
        if value and len(value) <= 460:
            yield value, compact(json.dumps(row, ensure_ascii=False))
    if data.get('checked_public_fields') and all(isinstance(v, str) for v in data['checked_public_fields']):
        yield ' · '.join(data['checked_public_fields']), ''
    if catalog_fields:
        dates=('academic_year','registration_from','registration_through')
        if (all(isinstance(data.get(k),str) for k in dates)
                and all(re.fullmatch(r'\d{4}-\d\d-\d\d',data[k]) for k in dates[1:])
                and data[dates[1]]<=data[dates[2]] and len(data[dates[0]])<=20):
            shown={k:data[k] for k in dates}
            text='שנת לימודים {} · תחילת הרשמה {} · סוף הרשמה {}'.format(*shown.values())
            if data.get('registration_status') in ('open','closed'):
                shown['registration_status']=data['registration_status']
                text+=' · ההרשמה לפי התמצית '+('סגורה' if data['registration_status']=='closed' else 'פתוחה')
            yield text, json.dumps(shown,ensure_ascii=False)
    if data.get('address') and data.get('name'):
        yield row_text({k:data[k] for k in ('name','address')}), ''
    prices = data.get('NIS_per_resident_monthly')
    if isinstance(prices,dict):
        for k,price in prices.items():
            if k in LABELS and type(price) in (int,float):
                yield f'{LABELS[k]} · {price:,} ש״ח לחודש לדייר', f'NIS_per_resident_monthly · {k} = {price}'
        for key, caption in [('included','כלול במחיר'),('paid_separately','בתשלום נפרד')]:
            if key in data and all(isinstance(x,str) for x in data[key]):
                values = []
                for value in data[key]:
                    volume = re.fullmatch(r'(\d+(?:\.\d+)?) cubic metres of water per person monthly', value)
                    values.append(volume[1]+' מ״ק מים לאדם בחודש' if volume else PAYMENTS.get(value, value))
                yield caption+' · '+', '.join(values), key+' · '+', '.join(data[key])


def xml_records(raw, city, *, include_contact=True):
    for element in ET.fromstring(raw):
        values = {x.tag:x.text.strip() for x in element if x.text and x.text.strip() and x.tag in LABELS}
        if not include_contact:
            # Contact numbers have a separate reader. Keep a branch's
            # address and name available without sending its phone field.
            values.pop('telephone',None)
        if values.get('city') == city and values.get('name'):
            yield row_text(values), ' · '.join(f'{k} = {v}' for k,v in values.items())


def amount(value):
    try:
        n = Decimal(value)
        if not n.is_finite() or abs(n) > 10**14:
            return ''
        # Trim floating-point noise, preserving the precision needed for
        # differences of small rates. The unrounded cell stays in the quote.
        rounded = format(n, ',.6f').rstrip('0').rstrip('.')
        return '' if n and rounded in ('0','-0') else rounded
    except InvalidOperation:
        return ''


def local_orders(tree, strings, name, city, book):
    """A public order can identify the town in its subject or buyer/supplier.

    Ignore personal and internal columns, formulas and merged or hidden rows.
    Resolve by printed headers so a reordered export keeps each value with
    its caption. Never treat an order amount as a payment.
    """
    if not city or tree.find('{*}mergeCells') is not None:
        return
    rows = iter(tree.findall('.//{*}row'))
    first = next(rows, None)
    if first is None or first.get('hidden') in ('1','true'):
        return
    def values(row):
        for cell in row.findall('{*}c'):
            col = re.sub('[0-9]+$', '', cell.get('r',''))
            v = cell.findtext('{*}v')
            if not v or not col or cell.find('{*}f') is not None:
                continue
            if cell.get('t') == 's':
                yield col, compact(strings[int(v)]), None
            elif cell.get('t','n') == 'n' and amount(v):
                yield col, v, int(cell.get('s',0))
    headers = {k:v for k,v,s in values(first) if s is None}
    # The government procurement export publishes these columns. Avoid
    # vendor IDs, personal fields, contact data and unrecognised columns.
    common = {'שם חברה','מטרת התקשרות','תאריך מסמך','שם ספק','מטבע'}
    financial = {'ערך ההזמנה כולל מע"מ','ב. חשבוניות מצטבר + מע"מ והצמדות במט"מ',
                 'סכום התקשרות מצטבר במטבע מקומי'}
    labels = list(headers.values())
    if not common <= set(labels) or not financial.intersection(labels) or len(set(labels)) != len(labels):
        return
    styles = ET.fromstring(book.read('xl/styles.xml')) if 'xl/styles.xml' in book.namelist() else None
    codes = [x.get('numFmtId') for x in styles.findall('{*}cellXfs/{*}xf')] if styles is not None else []
    config = ET.fromstring(book.read('xl/workbook.xml')).find('{*}workbookPr')
    start = date(1904,1,1) if config is not None and config.get('date1904') in ('true','1') else date(1899,12,30)
    town = re.compile(r'(?<!\w)' + re.escape(city) + r'(?!\w)')
    for row in rows:
        if row.get('hidden') in ('1','true'):
            continue
        cells = {headers[col]:(val,style) for col,val,style in values(row)
                 if headers.get(col) in common | financial}
        if not common <= cells.keys() or not any(town.search(cells[h][0]) for h in ('מטרת התקשרות','שם ספק')):
            continue
        stamp, fmt = cells['תאריך מסמך']
        if (fmt is None or fmt >= len(codes) or codes[fmt] not in ('14','15','16','17')
                or not stamp.isdigit() or not 61 <= int(stamp) <= 200000):
            continue
        fields = {h:cells[h][0] for h in labels if h in common}
        fields['תאריך מסמך'] = (start + timedelta(days=int(stamp))).strftime('%d/%m/%Y')
        if (not re.fullmatch('[A-Z]{3}',fields['מטבע']) or any(
                re.search(r'https?://|@|(?:\d[- ]?){8,}|_{3}',v) for v in fields.values())):
            continue
        purpose = ' · '.join(f'{k} {v}' for k,v in fields.items() if k!='מטבע')
        for h in labels:
            if h not in financial or h not in cells:
                continue
            raw, style = cells[h]
            if style is None or style >= len(codes) or codes[style] not in ('0','1','2','3','4'):
                continue
            unit = '' if 'מקומי' in h else ' '+fields['מטבע']
            line = f'{purpose} · {h} {amount(raw)}{unit}'
            if len(line) <= 480:
                yield line, name, f"{name}!{row.get('r')} · {line}"


def workbook(raw, city, *, catalog_fields=False):
    """Use literal, visible cells with an unambiguous local row and column header. Never evaluate a formula."""
    with ZipFile(BytesIO(raw)) as book:
        if sum(p.file_size for p in book.infolist()) > 65000000:
            return
        xml = lambda name: ET.fromstring(book.read(name))
        strings = ([''.join(x.text or '' for x in s.findall('.//{*}t')) for s in xml('xl/sharedStrings.xml')]
                   if 'xl/sharedStrings.xml' in book.namelist() else [])
        if city not in strings and not (catalog_fields and city and any(city in s for s in strings)):
            return
        rels = {r.get('Id'):r.get('Target') for r in xml('xl/_rels/workbook.xml.rels')}
        for sheet in xml('xl/workbook.xml').findall('.//{*}sheet'):
            if sheet.get('state', 'visible') != 'visible':
                continue
            name = sheet.get('name')
            key = next((v for k,v in sheet.attrib.items() if k.endswith('}id')), '')
            target = rels.get(key, '')
            if not re.fullmatch(r'(?:/xl/)?worksheets/sheet\d+\.xml',target):
                continue
            tree = xml(target[1:] if target.startswith('/') else 'xl/'+target)
            if any(c.get('hidden') in ('1','true') for c in tree.findall('.//{*}col')):
                continue
            if city not in strings:
                yield from local_orders(tree, strings, name, city, book)
                continue
            header, matches, started = [], [], False
            for row in tree.findall('.//{*}row'):
                if row.get('hidden') in ('1','true'):
                    continue
                cells = {}
                numeric = set()
                for cell in row.findall('{*}c'):
                    col = re.sub('[0-9]+$', '', cell.get('r',''))
                    v = cell.findtext('{*}v')
                    if not v or cell.find('{*}f') is not None:
                        continue
                    if cell.get('t') == 's':
                        cells[col] = compact(strings[int(v)])
                    elif cell.get('t', 'n') == 'n' and amount(v):
                        cells[col] = v
                        numeric.add(col)
                if len(numeric)>=2:
                    started = True
                if not started and cells and len(header)<16:
                    header.append(cells)
                elif city in cells.values() and numeric:
                    matches.append((row.get('r'),cells,numeric))
            if len(matches) != 1 or not header:
                continue
            number, cells, numeric = matches[0]
            broad = [s for h in header if len(h)<=2 for s in h.values() if re.search('[א-ת]',s)]
            title = ' · '.join(dict.fromkeys([name,*broad]))[:250]
            for col,value in cells.items():
                if value == city or (col not in numeric and not re.search('[א-ת]',value)):
                    continue
                labels = [h[col] for h in header if len(h)>=3 and col in h]
                if not labels or not any(re.search('[א-ת]',s) for s in labels):
                    continue
                # Bilingual tables may put the only group heading for one
                # column in English. Preserve it if no equivalent Hebrew
                # heading occurs on that column's header row.
                labels = [s for s in labels if re.search('[א-ת]',s) or
                          len(s)>25 and len(labels)>1 and not re.search('[א-ת]',labels[0])]
                label = ' · '.join(dict.fromkeys(labels))
                shown = amount(value) if col in numeric and ('.' in value or 'e' in value.lower()) else value
                point = f'{name}!{col}{number}'
                if not shown:
                    continue
                # Prefer the column's own unit to a sheet default. Keep the
                # scope of a sheet-wide unit in the full printed quote.
                percent = re.search(r'\bאחוז(?:ים)?\b|%',label)
                own = percent or re.search(r'["״]|/',label)
                units = [s.split(',',1)[0] for s in broad if ',' in s and len(s)<38]
                unit = '%' if percent else (' '+units[-1] if units and not own else '')
                yield (f'{city} · {name} · {label} · {shown}{unit}', title,
                       f'{point} · {title} · {city} · {label} · {value}')


def statistics(lines, city):
    """Recognize repeated locality/comparator columns. Each row keeps its own as-of date."""
    numeric = re.compile(r'(?:-?[\d,]+(?:\.\d+)?%?|\*+|[—-])')
    date = re.compile(r'\d{1,2}/\d{1,2}/\d{4}')
    for i, local in enumerate(lines[:-3]):
        if (local != city or not i or not re.fullmatch(r'[א-ת ]{2,25}', lines[i+1])
                or i>=2 and lines[i-2:i] == lines[i:i+2]):
            continue
        other = lines[i+1]
        double = lines[i+2:i+4] == lines[i:i+2]
        width = 4 if double else 2
        start = i+width
        context = ' · '.join(lines[max(0, i-3 if double else i-1):i])
        period = re.search(r'\d\d/\d\d/\d{4}|\b(?:19|20)\d{2}\b',context)
        pending = []
        j = start
        while j+width < len(lines):
            label = lines[j]
            values = lines[j+1:j+width+1]
            if not re.search('[א-ת]',label) or not all(numeric.fullmatch(v) for v in values):
                break
            j += width+1
            when = period[0] if period else ''
            if j < len(lines) and date.fullmatch(lines[j]):
                when = lines[j]
                j += 1
            if not when:
                continue
            raw = ' · '.join([context,*lines[i:start],label,*values,when])
            for n,place in enumerate((city,other)):
                if not any(x.isdigit() for x in values[n]):
                    continue
                value = values[n]
                if double and values[n+2].endswith('%'):
                    value += ' ('+values[n+2]+')'
                elif not double and not value.endswith('%') and re.search(r'\bאחוז(?:ים)?\b',label):
                    value += '%'
                pending.append((f'{label} · {place} · {value} · {when}',context,raw))
        if len(pending)>=4:
            yield from pending


def public_paragraphs(text, *, directory):
    """Keep locally authored paragraphs on either side of a protected directory entry.

    Phone, email and staff table lines must still go through the reviewed
    contact path. Never join text from opposite sides of a removed entry.
    """
    if not directory:
        yield from passages(text)
        return
    group=[]
    for row in [*text.splitlines(),'']:
        if row.strip() and not re.search(r'@|\d(?:[- ]?\d){6}| = ',compact(row)):
            group.append(row)
        elif group:
            yield from passages('\n'.join(group))
            group=[]


def passages(text):
    """Complete list items, headings and short field groups. Do not split a value from its label."""
    rows = [compact(s) for s in text.splitlines() if s.strip()]
    pending = []
    for row in rows:
        if len(row)>530:
            if pending:
                yield ' '.join(pending)
                pending = []
            for sentence in re.split(r'(?<=[.!?])\s+(?=[א-תA-Z])',row):
                if 15<=len(sentence)<=530:
                    yield sentence
            continue
        if pending and (sum(map(len,pending))+len(row)>260 or
                        re.match(r'\d{1,3}[.)]\s*[א-ת]',row) or
                        (len(row)<45 and pending[-1].endswith('.') and len(pending[-1])>35)):
            yield ' '.join(pending)
            pending = []
        pending.append(row)
        if len(row)>=48 and row.endswith(('.','?','!')):
            yield ' '.join(pending)
            pending = []
    if pending:
        yield ' '.join(pending)


def exported_body(raw, version, title, *, catalog_fields=False):
    """Discard the export receipt, not the date printed in the publication."""
    original = raw.decode('utf-8-sig')
    for key in ('publisher_sha256','replaces_sha256'):
        signature = version.get(key)
        if not signature or original.count(signature)!=1:
            continue
        a,b = original.split(signature)
        if b.strip():
            return b.strip()
        if version['kind']=='publisher_text_view' or (catalog_fields and version['kind']=='reviewed_public_summary'):
            main = a.split('\n\n',1)[0]
            # Strip navigation only where the document heading is repeated.
            if title and title+' '+title in main:
                return main[main.rfind(title+' '+title)+len(title):].strip()
            if not catalog_fields:
                return ''
            # A publisher may supply a standalone article with a trailing
            # provenance line, rather than a flattened web page. Retain the
            # paragraphs before the footer and only complete sentences in
            # a one-line preview. Never promote menus or a clipped tail.
            if not re.fullmatch('[a-f0-9]{64}',signature) or '\n' not in a.rstrip():
                return ''
            article, receipt = a.rstrip().rsplit('\n',1)
            if not re.search(r'(?i)\bsha[- ]?256\b',receipt) or len(receipt)>100:
                return ''
            article = re.split(r'(?im)^\s*(?:[^\n]{0,40}\s)?https?://',article,maxsplit=1)[0].strip()
            if (re.search(r'(?i)https?://|[a-f0-9]{32,}|(?<!\d)\d{9}(?!\d)|_{3}',article)
                    or any(len(l)>550 for l in article.splitlines())):
                return ''
            if '\n' not in article:
                return article if article.endswith(('.','!','?')) and len(article)<450 else ''
            return article
        return re.split(r'\n[^\n]*https?://', a, maxsplit=1)[0].strip()
    return ''


def view_sections(raw, version):
    """Separate complete paragraphs in long signed exports at unsafe fields.

    A rejected line is a hard boundary. A heading before a blank form field
    cannot become the label for a value on the other side of it.
    """
    if version.get('kind')!='publisher_text_view':
        return
    original=raw.decode('utf-8-sig').strip()
    signature=original[-64:]
    if (signature not in (version.get('publisher_sha256'),version.get('replaces_sha256'))
            or not re.fullmatch('[a-f0-9]{64}',signature) or original.count(signature)!=1):
        return
    body,_,receipt=original[:-len(signature)].rstrip().rpartition('\n')
    if not re.search(r'(?i)\bsha[- ]?256\b',receipt) or len(receipt)>100:
        return
    lines=body.strip().splitlines()
    if lines and re.fullmatch(r'https?://\S+',lines[-1].strip()):
        lines.pop()
    # Single flattened menu / clipped article previews are handled only by
    # the more restrictive complete-article path above.
    if sum(bool(s.strip()) for s in lines)<2:
        return
    safe=[]
    for s in [*lines,'']:
        line=compact(s)
        # For an explicit list of links the caption itself is published.
        # Never treat it as content of the linked file.
        line=re.sub(r'\s+\|\s+https?://\S+$','',line)
        if line and not re.search(
                r'(?i)https?://|@|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}|תעודת\s+זהות|\bID\s*\d|MERGEFORMAT',line):
            safe.append(line)
        elif safe:
            yield '\n'.join(safe)
            safe=[]


def original_paragraphs(raw,version):
    """Long signed excerpts may contain many different speakers and topics.

    Keep complete paragraphs independent. Never concatenate across a turn,
    import a speaker from a previous paragraph or reuse the export cover.
    """
    stamp=version.get('publisher_sha256') or ''
    if (version.get('kind')!='publisher_text_excerpt' or not re.fullmatch('[0-9a-f]{64}',stamp)
            or raw.count(stamp.encode())!=1):
        return
    head,body=raw.split(stamp.encode())
    if not head.strip() or not body.startswith((b'\n',b'\r')):
        return
    text=body.decode('utf-8-sig').replace('\r\n','\n')
    for part in re.split(r'\n[ \t]*\n+',text):
        line=compact(part)
        if (18<=len(line)<=530 and line.endswith(('.','!','?')) and
                sum(c.isalpha() for c in line)>=12 and not re.search(
                r'(?i)[<>@]|http[s]?://|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}',line)):
            yield line


def form_fields(html):
    """Read headings, printed field labels and required flags, never input values or session banners."""
    from paper_records import SENSITIVE
    parser=source_html.Document()
    parser.feed(html)
    for node in parser.root.walk():
        attrs=node.attrs
        if (node.tag in {'template','script','style','aside','header','footer','nav','noscript'}
                or 'hidden' in attrs or 'inert' in attrs or attrs.get('aria-hidden')=='true'
                or attrs.get('role') in {'navigation','banner','contentinfo','search'}
                or re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)',attrs.get('style') or '',re.I)):
            node.children.clear()
            node.tag=''
            node.attrs={}
        elif node.tag in {'input','textarea','select','button'}:
            node.children.clear()
    for root in parser.root.walk():
        if root.tag!='main' and root.attrs.get('role')!='main':
            continue
        for form in root.walk():
            if form.tag!='form' or 'hidden' in form.attrs or form.attrs.get('role')=='search':
                continue
            fields={}
            for n in form.walk():
                key=n.attrs.get('id')
                if key and n.tag in ('input','select','textarea'):
                    valid=(n.attrs.get('type') or '').lower() not in ('hidden','password','submit','button')
                    fields[key]=n if valid and key not in fields else None
            heading=''
            groups={}
            for node in form.walk():
                if node.tag in ('h2','h3','h4','legend'):
                    heading=compact(' '.join(s for s in node.children if isinstance(s,str)))
                if node.tag!='label' or not fields.get(node.attrs.get('for')):
                    continue
                field=fields[node.attrs['for']]
                label=compact(' '.join(s for s in node.children if isinstance(s,str)))
                # Reject a restricted label before forming the group. A
                # different label in the same section is still a public field.
                if (not label or len(label)>110 or SENSITIVE.search(label) or
                        re.search(r'@|https?://|(?:\d[- ]?){8,}',label,re.I)):
                    continue
                required='required' in field.attrs or field.attrs.get('aria-required')=='true'
                marker='חובה' if required else 'לא מסומן כחובה בטופס'
                groups.setdefault(heading,[]).append(f'{label} ({marker})')
            for title,items in groups.items():
                # Keep a long fieldset searchable without splitting a
                # label from its required flag or its own heading.
                group=[]
                for item in items:
                    if len(' · '.join([title,*group,item]))>500 and group:
                        yield ' · '.join(filter(None,[title,*group]))
                        group=[]
                    if len(title)+len(item)+3<=500:
                        group.append(item)
                if group:
                    yield ' · '.join(filter(None,[title,*group]))


def signed_line(raw, version):
    """Separate a single signed capture from its URL and receipt."""
    if version.get('kind')!='publisher_text_view':
        return
    lines=[v.strip() for v in raw.decode('utf-8-sig').splitlines() if v.strip()]
    if len(lines)!=3 or not re.fullmatch(r'https?://\S+',lines[1]):
        return
    line,_,receipt=lines
    stamp=receipt[-64:]
    if (not re.fullmatch('[a-f0-9]{64}',stamp) or not re.search(r'(?i)\bsha[- ]?256\b',receipt)
            or stamp not in (version.get('publisher_sha256'),version.get('replaces_sha256'))
            or raw.count(stamp.encode())!=1):
        return
    return line


def dated_entries(line):
    """A flattened numbered list can still contain self-contained dated entries.

    Keep the printed identifier through the time. Require a following
    entry boundary, since a clipped last entry can omit a changed time.
    These are excerpts of the selected listing only.
    """
    ids=list(re.finditer(r'(?<![\w./-])\d{1,4}/[12]\d{3}(?![\d./-])',line))
    if len(ids)<3 or len(set(m[0] for m in ids))!=len(ids):
        return
    entries=[]
    for a,b in zip(ids,ids[1:]):
        item=line[a.start():b.start()]
        times=list(re.finditer(r'(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d:])',item))
        days=list(re.finditer(r'(?<![\d./-])(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})(?![\d./-])',item))
        if len(times)!=1 or len(days)!=1 or not 0<=times[0].start()-days[0].end()<=45:
            continue
        day,_,month,year=days[0].groups()
        try:
            date(int(year) if len(year)==4 else 2000+int(year),int(month),int(day))
        except ValueError:
            continue
        text=item[:times[0].end()]
        if (len(text)<=400 and sum(w.isalpha() for w in text.split())>=3 and not re.search(
                r'(?i)[<>@{}]|https?://|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}',item)):
            entries.append(text)
    if len(entries)>=2:
        yield from entries


def labelled_preview(line):
    """Return a contiguous excerpt of a signed, flattened list of fields.

    The next label bounds the last usable value. Never assign values by
    position or use the clipped final field, the link or a receipt.
    """
    if (not 25<=len(line)<=530 or re.search(
            r'(?i)[<>|{}@;]|https?://|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}',line)):
        return
    labels=list(re.finditer(r'(?<!\S)[^\W\d_]{2,24}:\s+',line))
    if (len(labels)<4 or len(labels)!=line.count(':') or
            len({m[0].strip() for m in labels})!=len(labels)):
        return
    for a,b in zip(labels,labels[1:]):
        part=line[a.end():b.start()].strip()
        if not 1<=len(part.split())<=9 or not any(c.isalnum() for c in part):
            return
    return line[:labels[-1].start()].strip()


def signed_preview(raw, version):
    """A preview can establish a printed fact. It cannot establish what is
    missing from the complete source, or supply text from an external link.
    """
    line=signed_line(raw,version)
    if not line:
        return
    # Flattened sites often repeat their heading exactly at the end of
    # navigation. Keep complete clauses only on the content side of it.
    words=line.split()
    if len(line)>530:
        if len(words)>2500:
            return
        start=next((i+n for i in range(min(len(words),180))
                    for n in range(min(40,(len(words)-i)//2),4,-1)
                    if words[i:i+n]==words[i+n:i+2*n] and len(set(words[i:i+n]))>=4),None)
        if start is None:
            # A flattened web export may start with "article – publisher",
            # breadcrumbs and the printed headline. Use only the article
            # starting at the repeated headline, up to its last sentence.
            head=re.split(r'\s+[-–—|]\s+',line,maxsplit=1)[0]
            first=re.split(r'[.!?](?:\s|$)',line,maxsplit=1)[0]
            if (not 2<=len(head.split())<=16 or len(head)>120
                    or re.search(r'(?i)https?://|@|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}',line)):
                return
            matches=list(re.finditer(r'(?<!\w)'+re.escape(head)+r'(?!\w)',first[:350]))
            if len(matches)<2:
                return
            line=line[matches[-1].start():]
            # Join short neighbouring sentences instead of losing a fee
            # or an opening time just because it is a very short clause.
            before=0
            sentences=[]
            for stop in re.finditer(r'(?<!\s\w)(?<!\s\w\w)[.!?](?=\s|$)',line):
                sentence=line[before:stop.end()].strip()
                if len(sentence)>530:
                    break
                if sentences and len(sentences[-1])+len(sentence)<310:
                    sentences[-1]+=' '+sentence
                else:
                    sentences.append(sentence)
                before=stop.end()
            line='\n'.join(sentences)
        else:
            line=' '.join(words[start:])
        line=re.split(r'\s+>{2,}',line,maxsplit=1)[0]
    elif (re.search(r'[<>|{}]|\w:\s|[א-ת][a-zA-Z]|[a-zA-Z][א-ת]',line)
          or len(set(zip(words,words[1:])))<len(words)-1 or line.endswith(('-',':','/'))):
        # A short preview can contain an intact dated sentence followed by
        # a cut-off lead. Do not include the tail or promote navigation.
        first=re.match(r'^(.{15,450}?[.!?])\s',line)
        if (not first or re.search(r'[<>|{}]|https?://|@|\b\w{1,2}\.$',first[1])
                or len(set(zip(words,words[1:])))<len(words)-1):
            return
        line=first[1]
    for text in passages(line):
        if (16<=len(text)<=530 and sum(w.isalpha() for w in text.split())>=3
                and not re.search(r'(?i)https?://|@|[a-f0-9]{32,}|(?:\d[- ]?){9,}|_{3}',text)):
            yield text


def tender_fields(data):
    """Public procedure metadata, separate from bids and individual lots.

    Match the same year and serial-number binding used by the map reader.
    Never interpret a numerical status or apply the city's time zone.
    """
    found={}
    conflict=set()
    for item in (data if isinstance(data,list) else [data]):
        if not isinstance(item,dict) or not isinstance(item.get('MichrazName'),str):
            continue
        number=item['MichrazName'].strip()
        pair=re.fullmatch(r'(\d{1,4})/(\d{4})',number)
        if not pair or str(item.get('MichrazID'))!=pair[2]+pair[1].zfill(4):
            continue
        values={'מספר מכרז':number}
        raw={'MichrazName':item['MichrazName']}
        for key,name in [('Shchuna','שכונה'),('YechidotDiur','יחידות דיור'),
                         ('PirsumDate','מועד פרסום'),('PtichaDate','מועד פתיחה'),
                         ('SgiraDate','מועד סגירה')]:
            v=item.get(key)
            if key=='YechidotDiur':
                if type(v) is not int or v<0:
                    continue
                value=v
            elif key=='Shchuna':
                if not isinstance(v,str) or not v.strip() or len(v)>100:
                    continue
                value=compact(v)
            else:
                try:
                    moment=datetime.fromisoformat(v)
                except (ValueError,TypeError):
                    continue
                if moment.tzinfo is None:
                    continue
                value=moment.strftime('%d.%m.%Y')+' '+moment.timetz().isoformat()
            raw[key]=v
            values[name]=value
        if len(values)<3:
            continue
        if number in found and found[number][0]!=values:
            conflict.add(number)
        found[number]=values,raw
    for number,entry in found.items():
        if number not in conflict:
            yield entry


def public_tables(doc, data, city):
    """Bind public cells to their original row. Never combine separate objects,
    infer a locality from a file title, or expose arbitrary export attributes.
    """
    def line(fields, quote=None, empty=(), *, scoped=False):
        if not fields:
            return
        display=' · '.join(f'{k} = {compact(v)}' for k,v in fields.items())
        if len(display)<=510 and not re.search(r'https?://|@|_{3}|(?<!\d)\d{9}(?!\d)',display):
            yield Line(doc,'registry',display,quote=json.dumps(quote or fields,ensure_ascii=False),
                       fields={'empty':empty} if empty else None,document_only=scoped)
    for shown,source in tender_fields(data):
        yield from line(shown,source)
    if isinstance(data,list) and data and isinstance(data[0],list):
        # Published registers may start with column titles and sorting
        # icons. Keep blank cells in place even though they are not shown.
        if not all(isinstance(k,str) and k.strip() for k in data[0]):
            return
        header=[k.strip().splitlines()[0].strip() for k in data[0]]
        # Public register columns only. A publication is an event in its
        # own right. Its date is not an approval or implementation date.
        allowed={'מספר בקשה','סטטוס','מגרש','גוש','חלקה','סוג בקשה','תיק בניין','כתובת',
                 'תאריך פתיחה','מספר היתר','תאריך נתינה','סוג פרסום','תאריך פרסום','מועד פרסום'}
        names=[compact(k) for k in header]
        if len(set(names))!=len(names) or 'מספר בקשה' not in names or len(allowed.intersection(names))<3:
            return
        for row in data[1:]:
            if not isinstance(row,list) or len(row)!=len(header):
                continue
            fields={k:v for k,v in zip(names,row) if k in allowed and type(v) in (str,int) and compact(v)}
            if len(fields)>=3 and re.fullmatch(r'\d+(?:[-/]\d+)+',str(fields.get('מספר בקשה',''))):
                original={k:v for k,label,v in zip(header,names,row) if label in fields}
                empty=tuple(k for k,v in zip(names,row) if k in allowed and (v is None or v==''))
                yield from line(fields,original,empty)
    elif isinstance(data,list) and city:
        for row in data:
            if not isinstance(row,dict):
                continue
            geo=row.get('geometry')
            if (isinstance(geo,dict) and geo.get('type') in ('Point','MultiPoint')
                    and geo.get('coordinates') and isinstance(row.get('name'),str)
                    and 2<=len(row['name'])<=120 and re.fullmatch(r'[0-9]{2,7}',str(row.get('code')))):
                # A short public code identifies the point. It does not
                # establish municipal boundaries, routes or a timetable.
                yield from line({'שם במפה':row['name'],'קוד':row['code']},
                                {k:row[k] for k in ('name','code')},scoped=True)
                continue
            if (isinstance(row.get('title'),str) and isinstance(row.get('address'),str) and
                    all(type(row.get(k)) in (float,int) for k in ('latitude','longitude')) and
                    abs(row['latitude'])<=90 and abs(row['longitude'])<=180 and
                    re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',row['title']) and row['address'].strip()):
                yield from line({'שם במפה':row['title'],'כתובת':row['address']},
                                {k:row[k] for k in ('title','address')})
                continue
            if isinstance(row.get('resources'),list) and row.get('title') and row.get('metadata_modified'):
                yield from line({k:row[k] for k in ('title','metadata_modified') if isinstance(row[k],str)})
                continue
            # Grant exports distinguish the recipient, the paying year and
            # the year of application. Neither amount implies the other.
            key=next((f for f in ('entity','recipient_entity') if row.get(f+'_kind')=='municipality'
                      and isinstance(row.get(f+'_name'),str) and
                      re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',row[f+'_name'])),None)
            amounts=('amount_approved','amount_paid')
            if not key or not any(type(row.get(f)) in (int,float) for f in amounts):
                continue
            columns={key+'_name':'רשות','purpose':'מטרה','support_title':'נושא התמיכה',
                     'supporting_ministry':'משרד תומך','request_type':'סוג הבקשה',
                     'year':'שנה','year_paid':'שנת תשלום','year_requested':'שנת הבקשה',
                     'years_requested':'שנות הבקשה',
                     'amount_approved':'סכום מאושר','amount_paid':'סכום ששולם','amount_advance':'מקדמה'}
            # Keep identifying codes out of both payloads. A missing payment
            # is not zero. The request year is not a payment date.
            fields={};source={}
            for k,label in columns.items():
                value=row.get(k)
                values=value if isinstance(value,list) else [value]
                if k.startswith('amount_') and (type(value) not in (int,float)
                        or not Decimal(str(value)).is_finite()):
                    continue
                if k.startswith('year') and not all(type(v) in (int,str)
                        and re.fullmatch(r'[1-9]\d{3}',str(v)) for v in values):
                    continue
                if values and all(type(v) in (str,int,float) and compact(v) for v in values):
                    fields[label]=' · '.join(map(compact,values))
                    source[k]=value
            if (source.keys() & {'year','year_paid','year_requested'} and
                    source.keys() & set(amounts) and len(fields)>=4):
                empty=tuple(columns[k]for k in amounts if k in row and row[k] is None)
                yield from line(fields,source,empty)
    elif isinstance(data,dict):
        rows=data.get('residents')
        if (city and isinstance(rows,list) and type(data.get('total')) is int
                and data['total']>=len(rows)):
            # These are counts for an individual charging site. Never
            # report the national total or pool conflicting entries.
            sites={}
            for item in rows:
                if not isinstance(item,dict) or not all(isinstance(item.get(k),str)
                        and compact(item[k]) for k in ('name','op','Address')):
                    continue
                key=tuple(item[k] for k in ('name','op','Address'))
                if not re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',key[0]):
                    continue
                counts=tuple(item.get(k) for k in ('count','cnt_fast','cnt_slow'))
                if not all(type(v) is int and v>=0 for v in counts) or counts[0]!=sum(counts[1:]):
                    continue
                if key in sites and sites[key]!=counts:
                    sites[key]=None
                else:
                    sites[key]=counts
            for key,counts in sites.items():
                if counts:
                    vals=key+counts
                    yield from line(dict(zip(('שם','מפעיל','כתובת','עמדות','מהירות','איטיות'),vals)),
                                    dict(zip(('name','op','Address','count','cnt_fast','cnt_slow'),vals)))
        result=data.get('result')
        if data.get('success') is True and isinstance(result,dict) and isinstance(result.get('records'),list):
            for row in result['records']:
                keys=('שם_ישוב','סמל_ישוב','שם_רחוב','סמל_רחוב')
                if (isinstance(row,dict) and all(type(row.get(k)) in (str,int) for k in keys)
                        and compact(row[keys[0]])==city and compact(row[keys[2]])):
                    yield from line({k.replace('_',' '):row[k] for k in keys})
        if isinstance(data.get('resources'),list):
            for row in data['resources']:
                if isinstance(row,dict) and all(isinstance(row.get(k),str) for k in ('name','format')):
                    yield from line({k:row[k] for k in ('name','format','description') if isinstance(row.get(k),str)})
        locations=data.get('location')
        if (city and isinstance(locations,list) and 1<=len(locations)<=3 and
                all(isinstance(v,str) and 2<=len(v)<=120 for v in locations)
                and any(re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',v) for v in locations)):
            yield from line({'מיקום במקור':' · '.join(locations)})
        if (city and all(isinstance(data.get(k),str) for k in ('StoreName','StoreID','Address'))
                and re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',data['StoreName'])):
            yield from line({k:data[k] for k in ('StoreName','StoreID','Address')})


def indexed_files(root, index, *, catalog_fields=False, previews=False):
    """Read signed public originals. Additional local search keys are for
    catalog discovery only. The answer reader keeps its own evidence set.
    """
    catalog, city = index.catalog, index.directory.municipality
    path = Path(__file__).with_name('data')/'reader-public-images.json'
    images = {}
    if path.is_file():
        data = json.loads(path.read_bytes())
        check(digest(data['records'])==data['digest'], 'Image reading receipt mismatch')
        if data['city'] == index.city:
            images = {r['doc']:r for r in data['records'] if r['review'] in ('confirmed','corrected')}
    tenders = {row['doc'] for row in getattr(getattr(index,'tenders',None),'items',())}
    notices = {r['doc'] for r in getattr(getattr(index,'tenders',None),'items',())
               if r['valid'] and r.get('layout')!='listing' and not r.get('blocked')
               and not r.get('listing_conflict') and not r.get('fields')}
    excluded_notices=tenders-notices
    contacts = {row['doc'] for row,keys,valid in getattr(index.directory,'entries',())}
    with ZipFile(root/'official-sources.zip') as z:
        # Separately checked fields from the same publisher page can be in
        # distinct files. Share discovery terms, never content or citations.
        titles = {}
        for doc,meta in catalog.rows.items():
            if (meta['media_type']!='application/json' or index.versions.get(doc,{}).get('kind')
                    not in ('reviewed_public_summary','publisher_structured_data')
                    or meta['retrieval_status'].startswith(('sealed','excluded')) or meta['source_path'] not in z.NameToInfo):
                continue
            raw=z.read(meta['source_path'])
            check(sha256(raw).hexdigest()==meta['sha256'], 'Changed summary')
            entry=json.loads(raw)
            if isinstance(entry,dict) and isinstance(entry.get('source'),str) and entry['source']:
                titles.setdefault(entry['source'],[]).append(meta['title'])
        for doc, meta in catalog.rows.items():
            mime = meta['media_type']
            version = index.versions.get(doc, {})
            if (meta['retrieval_status'].startswith(('sealed','excluded')) or doc in excluded_notices or
                    (mime not in ('text/plain','text/html','application/json','application/xml') and
                     not mime.endswith('spreadsheetml.sheet') and doc not in images)):
                continue
            key = meta['source_path']
            if key not in z.NameToInfo:
                continue
            raw = z.read(key)
            check(sha256(raw).hexdigest()==meta['sha256'], 'Changed public source')
            if previews and catalog_fields and mime=='application/json':
                yield from public_tables(doc,json.loads(raw),city)
            if doc in images:
                r = images[doc]
                if r['sha'] == meta['sha256'] and mime=='image/png':
                    yield Line(doc,'image',r['text'])
            elif mime == 'application/xml':
                for text, quote in xml_records(raw, city, include_contact=not previews):
                    yield Line(doc,'record',text,quote=quote)
            elif mime == 'application/json' and version.get('kind') in ('publisher_structured_data','reviewed_public_summary'):
                entry=json.loads(raw)
                heading=''
                if isinstance(entry,dict) and isinstance(entry.get('source'),str) and entry['source'] in titles:
                    label=Path(urlsplit(entry['source']).path).stem
                    heading=' · '.join(dict.fromkeys(s for s in (
                        entry.get('publisher'), label if re.fullmatch('[a-zA-Z]{3,35}',label) else '',
                        *titles[entry['source']]) if isinstance(s,str) and s and s!=meta['title']))
                for text, quote in records(raw, city, catalog_fields=catalog_fields):
                    yield Line(doc,'summary' if version['kind']=='reviewed_public_summary' else 'record',text,heading,quote)
                if catalog_fields and version['kind']=='publisher_structured_data':
                    yield from feature_lines(doc,entry,city)
                    for text,quote in map_labels(entry,city):
                        yield Line(doc,'feature',text,quote=quote)
                    yield from register_rows(doc,entry,city)
            elif catalog_fields and mime=='application/json' and version.get('kind') in (None,'publisher_geojson_subset'):
                entry=json.loads(raw)
                yield from feature_lines(doc,entry,city)
                for text,quote in map_labels(entry,city):
                    yield Line(doc,'feature',text,quote=quote)
            elif catalog_fields and mime=='text/plain' and version.get('kind')=='publisher_structured_data':
                signature=version.get('publisher_sha256') or ''
                if not re.fullmatch('[a-f0-9]{64}',signature) or raw.count(signature.encode())!=1:
                    continue
                before,after=raw.split(signature.encode())
                if not before.strip() or not after.startswith((b'\n',b'\r')):
                    continue
                try:
                    entry=json.loads(after)
                except ValueError:
                    continue
                yield from feature_lines(doc,entry,city)
                yield from register_rows(doc,entry,city)
                if previews:
                    yield from public_tables(doc,entry,city)
                    for text,quote in map_labels(entry,city):
                        yield Line(doc,'feature',text,quote=quote)
                    if isinstance(entry,list):
                        for group in entry:
                            if isinstance(group,dict) and isinstance(group.get('result'),dict):
                                for text,quote in map_labels(group['result'],city):
                                    yield Line(doc,'feature',text,quote=quote)
            elif mime.endswith('spreadsheetml.sheet'):
                for text, head, quote in workbook(raw, city, catalog_fields=catalog_fields):
                    yield Line(doc,'sheet',text,head,quote)
            elif mime=='text/html' and (meta['retrieval_status']=='native_text_indexed' or
                                        catalog_fields and meta['retrieval_status']=='metadata_only'):
                src=raw.decode('utf-8-sig',errors='replace')
                short=catalog_fields and version.get('kind')=='publisher_text_excerpt'
                html = source_html.read(src,clean=True,catalog_fields=catalog_fields,
                                        excerpt_title=meta['title'] if short else '')
                if (html or previews and catalog_fields) and '<form' in src.lower() and doc not in tenders:
                    for line in form_fields(src):
                        yield Line(doc,'form',line)
                if not html:
                    continue
                for text in public_paragraphs(html['text'],directory=doc in contacts):
                    if len(text)>=12:
                        yield Line(doc,'notice' if doc in tenders else 'page',text)
            elif mime=='text/plain' and (version.get('kind') in ('publisher_text_excerpt','publisher_text_view') or
                                         catalog_fields and version.get('kind')=='reviewed_public_summary'):
                body = exported_body(raw,version,meta['title'],catalog_fields=catalog_fields)
                # Some signed excerpts carry a dated cover instead of a
                # repeated publisher hash. The archive digest has already
                # been checked above. Never use the cover as a field.
                if (previews and not body and version.get('kind')=='publisher_text_excerpt' and
                        re.fullmatch('[0-9a-f]{64}',version.get('publisher_sha256') or '')):
                    cover,sep,article=raw.decode('utf-8-sig').replace('\r\n','\n').partition('\n\n')
                    if sep and len(cover.splitlines())==4 and re.search(r' · \d{4}-\d\d-\d\d$',cover):
                        body=article.strip()
                if not body or len(body)>30000:
                    if body and previews and catalog_fields:
                        for text in original_paragraphs(raw,version):
                            local=city and re.search(r'(?<!\w)'+re.escape(city)+r'(?!\w)',text)
                            yield Line(doc,'excerpt',text,document_only=not local)
                    if not body and previews:
                        snippets=list(signed_preview(raw,version))
                        for text in snippets:
                            yield Line(doc,'preview',text)
                        if not snippets and (line:=signed_line(raw,version)):
                            if fields:=labelled_preview(line):
                                yield Line(doc,'preview',fields)
                            url=[v.strip() for v in raw.decode('utf-8-sig').splitlines() if v.strip()][1]
                            for text in dated_entries(line):
                                yield Line(doc,'preview',text,document_only=True,
                                           fields={'listing':sha256(url.encode()).hexdigest()})
                    if catalog_fields:
                        for section in view_sections(raw,version):
                            for text in passages(section):
                                if 16<=len(text)<=530 and sum(c.isalpha() for c in text)>=10:
                                    yield Line(doc,'excerpt',text)
                    continue
                if version['kind']=='reviewed_public_summary':
                    # Preserve all qualifications in short signed summaries.
                    if 16<=len(compact(body))<=530:
                        yield Line(doc,'summary',compact(body))
                    continue
                table = list(statistics([compact(x) for x in body.splitlines() if x.strip()],city))
                for text, heading, quote in table:
                    yield Line(doc,'statistic',text,heading,quote)
                if not table:
                    for text in passages(body):
                        if 16<=len(text)<=530 and not re.search('[a-f0-9]{64}', text):
                            yield Line(doc,'excerpt',text)
