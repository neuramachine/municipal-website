"""Lookup of visually reviewed PDF sections within the active resident catalog."""
from datetime import date, datetime
from hashlib import file_digest
import json
from pathlib import Path
import re

from construction import Construction
from enrichment import check, digest
from municipal_directory import variants, words


# Strip only complete scope phrases. A place, year, version or extra subject
# that does not match must not silently change the identity of a record.
def scoped(query, municipality):
    text = ' '.join(words(query))
    name = ' '.join(words(municipality))
    return ' '.join(re.sub(r'(?<!\S)[בל]?'+re.escape(name)+r'(?!\S)', ' ', text).split())


def matches(asked, label):
    expected = words(label)
    return len(asked)==len(expected) and all(b in variants(a) or a==b for a,b in zip(asked,expected))


def evidence(catalog, record, page, quote, answer=''):
    doc = record['doc']
    if doc in getattr(getattr(catalog,'web',None),'hidden',()):
        return []
    src = catalog.rows.get(doc,{})
    if (src.get('sha256')!=record['sha'] or src.get('media_type')!='application/pdf'
            or src.get('retrieval_status')!=record['status'] or src.get('title')!=record['title']
            or page not in record['pages']):
        return []
    path, kind, current = catalog.source(doc)
    with path.open('rb') as stream:
        check(kind=='application/pdf' and file_digest(stream,'sha256').hexdigest()==current==record['sha'],
              'Changed PDF source')
    return [dict(ident=doc,title=src['title'],page=page,pages=[page],score=1.0,body=quote,
                 unit='official_pdf' if answer else 'pdf_result', **({'focus':answer} if answer else {}))]


# Amounts are never inferred by arithmetic. Match a printed heading and one
# complete row, retaining the distinction between receipts and expenditure.
AMOUNT = set("""מה מהו כמה כסף גובה סכום סך כל הכול הכל סהכ היה הוא של את על עבור ב ל
תקציב לתקציב הרגיל רגיל השנתי שנתי מועצה מקומית לשנה שנה שנת בשנת לשנת
אישר אושר שאושר שאישר אישור מאושר הוקצה שהוקצה הקציבו הקצתה הקצאה הוקצב הוקצו
שקלים שח לפי במסגרת מתוך עירוני עירייה רשות מוניציפלי מקומי""".split())
UPDATE = re.compile(r'\b(?:(?:אחרי|לאחר|בעקבות) )?[בהל]?עדכון(?: (?:מספר|מס))? (\d+|הראשון|ראשון)\b')


def row_match(terms, table):
    for row in table['rows']:
        label = row[0]
        if matches(terms,label) or (label.startswith('סה"כ ') and matches(terms,label[5:])):
            yield row


def latest_approval(records, today):
    """Only compare versions of the same approved series, never actual expenditure."""
    eligible = {}
    for record in records:
        meta = record.get('letter', {})
        if meta.get('approved') is not True or meta.get('actual') is not False:
            continue
        if datetime.strptime(meta['date'], '%d.%m.%Y').date() > today or meta['year'] > today.year:
            continue
        key = meta['year'], meta['update'] or 0
        eligible.setdefault(key, []).append(record)
    return eligible[max(eligible)] if eligible else []


def financial(catalog, record, text, explicit):
    letter = record['letter']
    year, update = letter['year'], letter['update']
    version = f' לשנת {year}' + (f', עדכון מס׳ {update}' if update else '')
    total = f'סך כל התקציב המאושר: {letter["total"]:,} {letter["unit"]}.'
    quote = f'{letter["issuer"]} · {letter["heading"]} · {total} {letter["date"]}'
    def source():
        if not explicit:
            return None
        return evidence(catalog,record,letter['page'],quote)

    version_terms = UPDATE.findall(text)
    if update and version_terms in (['ראשון'],['הראשון']):
        version_terms = ['1']
    if version_terms != ([str(update)] if update else []):
        return source()
    text = UPDATE.sub(' ',text)
    if re.findall(r'\d+',text)!=[str(year)]:
        return source()
    text = re.sub(r'\bמשרד הפנים\b',' ',text) if re.search(r'\b(?:אישר|שאישר|אישור)\b',text) else text
    remaining = [t for t in text.split() if t!=str(year) and not AMOUNT.intersection(variants(t))]
    if not remaining:
        if not explicit:
            return None
        return evidence(catalog,record,letter['page'],quote,
                        f'התקציב המאושר{version} לפי {letter["issuer"]} הוא {letter["total"]:,} ש״ח.')
    found = []
    for table in record['tables']:
        side = table['heading'].split()[-1]
        # Both sides contain similarly named rows. Never select between them by amount.
        content = remaining
        if remaining[0] in ('צד','בצד'):
            content = remaining[1:]
        rows = list(row_match(content,table))
        if not rows and content and set(variants(side)) & set(variants(content[0])):
            rows = row_match(content[1:],table)
        for row in rows:
            found.append((table,row))
    # Separate allocations require two independently matched labels on one
    # printed table. Never calculate a sum or combine receipts with spending.
    if (not found and len(remaining)==2 and remaining[0].startswith('ל')
            and remaining[1].startswith('ול') and not set(text.split()) & {'סך','סהכ','יחד'}):
        groups = [[(t,r) for t in record['tables'] for r in row_match([token],t)]
                  for token in (remaining[0],remaining[1][1:])]
        if all(len(group)==1 for group in groups):
            (table,a), (other,b) = (group[0] for group in groups)
            if table is other and a!=b and table['heading'].endswith('הוצאות'):
                values = ' · '.join(f'{label} — {amount:,} ש״ח' for label,amount in (a,b))
                body = f'{letter["heading"]} · {table["heading"]} · {table["unit"]} | {values}'
                return evidence(catalog,record,table['page'],body,
                                f'בתקציב המאושר{version} · {table["heading"]} · {values}.')
    if len(found)!=1:
        return source()
    table, (label, amount) = found[0]
    body = f'{letter["heading"]} · {table["heading"]} · {table["unit"]} | {label} | {amount:,}'
    answer = f'בתקציב המאושר{version} · {table["heading"]} · {label} — {amount:,} ש״ח.'
    if table['heading'].endswith('הכנסות') and letter['government_estimate']:
        answer += ' השתתפות הממשלה בתקציב היא אומדן.'
    return evidence(catalog,record,table['page'],body,answer)


IDENTITY = re.compile(r'\b[בל]?ה?(היתר|מגרש|גוש|חלקה)(?: ה?בניי?ה)?(?: מס(?:פר)?)? (\d+)\b')
FIELDS = {'היתר':'number','מגרש':'lot','גוש':'block','חלקה':'parcel'}
START = set('להתחיל תחילת להתחלת תחילה'.split())
PERMISSION = set('האם אפשר מאפשר מתיר מותר מותרת כבר ניתן יש מהווה אישור מאשר נותן מספיק כדי לפי מכוח מכוחו את של על הוא גם לעבוד עבודה עבודות בנייה בניה להתחיל תחילת להתחלת תחילה'.split())


LOCATION = set('מה מהי הכתובת כתובת איפה היכן נמצא מיקום רחוב באיזה של שכונה לפי'.split())
SCOPE = set('מה אילו איזה כמה סוג עבודות עבודה מבנים קומות יש כולל כלולות מתוכננים מתוכננות לפי בבקשה בקשה של עבור מתואר היקף'.split())


def permit(catalog,record,text):
    p=record['permit']
    title=f'{p["heading"]} · מגרש {p["lot"]}'
    location=f'רח׳ {p["street"]}, שכונה {p["neighborhood"]} · גוש {p["block"]} חלקה {p["parcel"]} מגרש {p["lot"]}'
    quote=f'{p["heading"]} · {p["condition"]} · {location} · {p["scope"]}'
    terms=IDENTITY.sub(' ',text).split()
    answer=''
    def only(allowed):
        return all(allowed.intersection(variants(t)) for t in terms)

    if START.intersection(terms) and only(PERMISSION):
        answer=f'{title} — {p["condition"]}.'
    elif set(terms) & {'רחוב','ברחוב','כתובת','הכתובת','שכונה','איפה','היכן','מיקום'} and only(LOCATION):
        answer=f'{title} — {location}.'
    elif terms and only(SCOPE):
        answer=f'{title} — {p["scope"]}. {p["condition"]}.'
    return evidence(catalog,record,p['page'],quote,answer)


class ReviewedPDFs:
    def __init__(self,city,municipality):
        self.records=[]
        self.municipality=municipality
        self.construction=Construction(city if municipality else None)
        path=Path(__file__).with_name('data')/'reviewed-pdfs.json'
        if not municipality or not path.exists():
            return
        data=json.loads(path.read_bytes())
        receipt=data.pop('digest')
        check(receipt==digest(data),'Changed PDF review receipt')
        if city==data['city']:
            for r in data['records']:
                check(r['review'] in ('confirmed','corrected') and r['pages']
                      and r['status'] in ('metadata_only','image_only_needs_text','index_failed'),
                      'Unreviewed PDF')
                self.records.append(r)

    def lookup(self,query,catalog,*,project=False):
        text=scoped(query,self.municipality)
        hidden=getattr(getattr(catalog,'web',None),'hidden',())
        permits=[r for r in self.records if 'permit' in r and r.get('doc') and r['doc'] not in hidden]
        known={r['permit']['number'] for r in permits}
        if not any(k=='היתר' and v in known for k,v in IDENTITY.findall(text)):
            recovered=self.construction.lookup(query,lambda q: scoped(q,self.municipality),catalog,evidence)
            if recovered is not None:
                # A project vote can document a different stage. A list of
                # permit forms cannot establish that vote. Never redirect an
                # explicit conflict, live outcome or mismatched identifier.
                if project and recovered and all(h['unit']=='pdf_result' for h in recovered):
                    from construction import OUTCOME
                    import evidence_selection as es
                    from decision_synthesis import subject_terms
                    terms = subject_terms(query,self.municipality)
                    if (not OUTCOME.search(text) and terms - es.overlap(terms,' '.join(h['body'] for h in recovered))
                            and all(es.identifiers(query) <= es.identifiers(h['body']) for h in recovered)):
                        return None
                return recovered
        if not self.records:
            return None
        ids=IDENTITY.findall(text)
        if ids and ('היתר' in text or re.search('מפתחות|מסירה|אכלוס|התחל|תחילת|עבודות|הושל|הסתיי',text)):
            hits=[r for r in permits if all(r['permit'][FIELDS[k]]==v for k,v in ids)]
            if len(hits)==1:
                return permit(catalog,hits[0],text)
            if any(r['permit'][FIELDS[k]]==v for k,v in ids for r in permits):
                return []
        explicit = bool(re.search(r'\b[בלה]?ה?תקציב\b',text))
        if explicit or re.search(r'\b(?:הוקצה|הוקצו|הוקצב|הקציבו)\b',text):
            # Asking what was decided is different from asking for the amount.
            # This distinction holds even when an approved table has the same year.
            from research_context import DECISIONS
            tokens = text.split()
            if explicit and set(tokens) & (DECISIONS | {'דיון','נדון'}) and 'כמה' not in tokens:
                return None
            years = re.findall(r'\b(?:19|20)\d{2}\b',text)
            # Establish the version before filtering. A withdrawn approval
            # cannot make an older version the latest approved budget.
            hits=[r for r in self.records if r.get('letter',{}).get('approved') is True
                  and r['letter'].get('actual') is False and str(r['letter']['year']) in years]
            if not years and explicit:
                if project:
                    # This is a project appropriation. Do not route it to
                    # the latest town-wide annual budget by default.
                    return None
                if (any(c.isdigit() for c in text) or
                        set(tokens) & {'היה','בעבר','הקודם','קודם','אשתקד','שעברה','מקורי','המקורי',
                                       'בפועל','הצעה','הצעת','עדכון','לא','ללא','הבאה'}):
                    return []
                hits = latest_approval(self.records,date.today())
                if not hits or any(not r.get('doc') or r['doc'] in hidden for r in hits):
                    return []
                current = {'האחרון','האחרונה','הנוכחי','הנוכחית','העדכני','כיום','עכשיו','השנה'}
                if 'השנה' in tokens and hits[0]['letter']['year']!=date.today().year:
                    return []
                text = ' '.join(t for t in tokens if t not in current)
                meta = hits[0]['letter']
                text += ' ' + str(meta['year'])
                if meta['update']:
                    text += ' עדכון ' + str(meta['update'])
            if len(hits)==1:
                if not hits[0].get('doc') or hits[0]['doc'] in hidden:
                    return []
                return financial(catalog,hits[0],text,explicit)
            if hits and explicit:
                return []
        return None
