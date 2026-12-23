"""Page-bound municipal construction evidence. A permit is not a commencement notice."""
from collections import defaultdict
import json
from pathlib import Path
import re

from enrichment import check, digest
from municipal_directory import variants

LABEL = {'permit':'היתר בנייה', 'start':'אישור תחילת עבודות להיתר', 'utility':'אישור חיבור להיתר'}
DATE = {'meeting':'תאריך הישיבה', 'printed':'התאריך המודפס על האישור',
        'signature':'תאריך החתימה', 'permit':'תאריך ההיתר'}
LAND = {'block':'גוש', 'parcel':'חלקה', 'lot':'מגרש'}
REQUEST = {'application':'בקשה', 'online':'בקשה מקוונת'}
KEYS = {'היתר':'permit', **{label:key for key,label in LAND.items()}}
IDENTITY = re.compile(r'\b[ובלמ]?ה?(היתר|מגרש|גוש|חלקה)(?: ה?בניי?ה)?(?: מס(?:פר)?)? (\d+)\b')
REQUEST_ID = re.compile(r'(?<!\d)(?:\d+-\d+/\d{4}|\d{9,}(?:-\d+)?)(?![\d/-])')
START = re.compile('תחילת|להתחיל|התחלת|תחילה')
OUTCOME = re.compile(r'הסתיי|יסתיי|הושל|השלמ|סיום|אוכלס|אכלוס|לאכלס|מפתחות|מסיר|בפועל|כבר בנו|\bהתחיל[וה]? לעבוד|החלו|גמר|סיימו|נבנ')
LOCATION = set('איפה היכן כתובת רחוב שכונה מיקום גוש חלקה מגרש נמצא נמצאת'.split())
WHEN = set('תאריך מתי מועד יום מודפס תאריכים'.split())
SCOPE = set('כולל כוללת כלולות כלולים אישר אושר אושרו מאשר מאושרות מתיר מתואר תיאור היקף מהות סוג כמה מספר מבנים בניינים דירות יחידות דיור יחד קומות מתוכננות מתוכננים מופיעות מופיעים רשומות רשומים לבנות נכללות יש'.split())
COMMON = set('מה מהו מהי מהם אילו איזה איזו כמה האם של על לפי את עבור לגבי לפי יש ניתן אפשר מותר מאפשר מאשרת אישור מסמך היתר בניה בנייה בבקשה בקשה מקוונת עבודות עבודה כבר הוא זו גם להתחיל תחילת התחלת תחילה לבצע ביצוע מספיק בלבד נפרד תנאי תנאים מי רשות הוועדה ועדה נתן נתנה שם מופיע רשום מצוין כתוב מותרת'.split())
ALLOWED = COMMON | SCOPE | LOCATION | WHEN


def fields(r, labels):
    return ' · '.join(f'{label} {r[k]}' for k,label in labels.items() if r.get(k))


def location(r):
    parts = [r.get('address'), fields(r,LAND)]
    if r.get('lot_text'):
        parts.append('בתיאור העבודות מופיע מגרש '+r['lot_text'])
    return ' · '.join(filter(None,parts))


def heading(r):
    return LABEL[r['kind']]+' '+r['permit']


def passage(r):
    """Compact transcription with field names. Keep all qualifications on the same page."""
    return ' · '.join(filter(None, [heading(r),r['authority'],DATE[r['role']]+' '+r['date'],
              fields(r,REQUEST),location(r),r['scope'],
              'מספר יחידות דיור 0' if r['units']==0 else '',r['condition']]))


def compatible(rows):
    if len(rows)!=2 or {r['kind'] for r in rows}!={'permit','start'}:
        return False
    # A masked land row supplies no extra identity. Require the same permit and
    # compatible project details, never infer a join from a shared lot or street.
    a,b=rows
    if any(a.get(k) is not None and a.get(k)!='' and b.get(k) is not None and b.get(k)!=''
           and a[k]!=b[k] for k in ('permit','application','online','address',*LAND,'units','buildings')):
        return False
    def core(row):
        return re.sub(r'סהכ','',re.sub(r'\W|בקשה ל','',row['scope']))
    return not any(r.get('lot_text') for r in rows) and (
        bool(a.get('application') and b.get('application')) or
        core(a)==core(b))


def exact(r,k,v):
    return v in (r.get(k) or '').split(',')


def describe(row, asked, starting):
    title=heading(row)
    if asked & WHEN:
        return f"{title} — {DATE[row['role']]} {row['date']}."
    if asked & LOCATION:
        if not location(row) or any(v in asked and not row.get(k) for k,v in LAND.items()):
            return ''
        if asked & {'כתובת','שכונה','רחוב'} and not row.get('address'):
            return ''
        return f'{title} — {location(row)}.'
    if 'מי' in asked or asked & {'ועדה','רשות'}:
        return f"{title} — {row['authority']}."
    if 'בקשה' in asked and not starting and not (asked & (SCOPE-{'מספר','יש'})):
        value=fields(row,REQUEST)
        return f'{title} — {value}.' if value else ''
    if asked & {'דירות','יחידות','דיור','יחד'} and row['units'] is None:
        return ''
    if asked & {'בניינים','מבנים'} and row['buildings'] is None:
        return ''
    scope=row['scope']
    if row['kind']=='start':
        return f"{title} — {scope}. {row['condition']}. האישור אינו מעיד שהעבודות החלו בפועל."
    if row['kind']=='utility':
        return f"{title} — {row['condition']}."
    if row['lot']:
        title+=' · מגרש '+row['lot']
    if row['units']==0:
        scope+=' · מספר יחידות דיור 0'
    return f"{title} — {scope}."+(f" {row['condition']}." if row['condition'] else '')


class Construction:
    def __init__(self,city):
        self.rows=[]
        self.groups=defaultdict(list)
        path=Path(__file__).with_name('data')/'construction-pages.json'
        if not city or not path.exists():
            return
        data=json.loads(path.read_bytes())
        check(data.pop('digest')==digest(data),'Construction receipt changed')
        if city!=data['city']:
            return
        for r in data['records']:
            check(r['review'] in ('confirmed','corrected') and r['pages']==[1]
                  and r['body']==passage(r),'Unreviewed construction passage')
            self.rows.append(r)
            self.groups[r['permit']].append(r)

    @staticmethod
    def searchable(query):
        # Authorizing paperwork cannot establish a physical outcome.
        return not OUTCOME.search(query)

    def lookup(self,query,scoped,catalog,evidence):
        if not self.rows:
            return None
        requests=REQUEST_ID.findall(query)
        text=scoped(REQUEST_ID.sub(' ',query))
        ids=[(KEYS[k],v) for k,v in IDENTITY.findall(text)]
        ids.extend(('application' if '/' in v else 'online',v) for v in requests)
        if not ids or 'מכרז' in text:
            return None
        if not requests and not re.search('היתר|בניי?ה|בינוי|עבודות|יחידות דיור|דירות|תחילת|אכלוס|מפתחות|מסירה',text):
            return None
        # A signed registry can outlive an edition. Do not let a withdrawn
        # form intercept an unrelated search or supply a companion page.
        hidden=getattr(getattr(catalog,'web',None),'hidden',())
        if not any(r['doc'] not in hidden and exact(r,k,v) for k,v in ids for r in self.rows):
            return None
        clean=IDENTITY.sub(' ',text)
        if any(c.isdigit() for c in clean):
            return []
        tokens=clean.split()
        asked={w for t in tokens for w in variants(t)}
        starting=bool(START.search(text))
        groups=[]
        for rows in self.groups.values():
            rows=[r for r in rows if r['doc'] not in hidden]
            # One document must account for every explicit identifier.
            matched=[r for r in rows if all(exact(r,k,v) for k,v in ids)]
            if matched:
                groups.append(rows if compatible(rows) else matched)
        if not groups:
            return []
        def cards():
            possible=[r for rows in groups for r in rows]
            return [hit for r in possible[:4] for hit in evidence(catalog,r,1,r['body'])]
        if len(groups)!=1:
            return cards()
        group=groups[0]
        by_kind={r['kind']:r for r in group}
        if ('utility' in by_kind and re.search('מותר לאכלס|מאפשר אכלוס',text)
                and all((ALLOWED|{'לאכלס','אכלוס'}).intersection(variants(t)) for t in tokens)):
            return cards() if re.search('בפועל|כיום|כבר|לא |עדיין',text) else evidence(
                catalog,group[0],1,group[0]['body'],describe(group[0],set(),False))
        if (OUTCOME.search(text) or any(not ALLOWED.intersection(variants(t)) for t in tokens)
                or any(r.get('lot_text') for r in group) and any(k=='lot' for k,v in ids)):
            return cards()
        if starting and 'start' in by_kind:
            if len(self.groups[group[0]['permit']])>1 and not compatible(group):
                return cards()
            selected=[by_kind['start']]
            if 'permit' in by_kind and (not asked & WHEN or not all(exact(selected[0],k,v) for k,v in ids)):
                selected.insert(0,by_kind['permit'])
        elif 'permit' in by_kind:
            if starting and len(self.groups[group[0]['permit']])>1:
                return cards()
            selected=[by_kind['permit']]
            if starting and (asked & WHEN or 'תכנוני' not in selected[0]['condition']):
                return cards()
        elif starting or 'utility' in by_kind:
            selected=group
        else:
            return cards()
        result=[]
        for r in selected:
            detail=asked
            if len(selected)>1 and r['kind']=='permit':
                detail={'מגרש'} if asked & WHEN and r['lot'] else set()
            answer=describe(r,detail,starting)
            if not answer:
                return cards()
            hits=evidence(catalog,r,1,r['body'],answer)
            if not hits:
                return []
            result.extend(hits)
        return result
