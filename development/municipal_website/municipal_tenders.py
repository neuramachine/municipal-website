"""Local, citation-bound lookup of municipal tender publications."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from enrichment import check, digest
import source_passages as sp
from tender_pages import NUMBER, TITLE, PUBLISHED, CLOSING, identifiers, parse


# These identify the requested relationship only. Values and subjects always
# come from a scoped publisher record, never from the wording of a question.
TENDER = re.compile(r'(?<![א-ת])[ובלהכמ]?ה?מכרז(?:ים|י)?(?![א-ת])')
STATUS = re.compile(r'\b(?:לא|ללא|עדיין|כעת|כיום|היום|כרגע|עכשיו|בתוקף|פתוח\w*|האחרון ביותר|תקף|פעיל|זמין|נותר|נשאר|כבר|בפועל)\b')
OUTCOME = re.compile(r'זכ[התו]|זוכ|נבחר|ביצע|בוצע|הושל|הותק|הוצב|נחתם|החלט|פרוטוקול|שווי|היקף כספי|תקציב|ערבות|סכום החוזה|הצעה זולה|תמורה')
WHEN = re.compile(r'מתי|תאריך|מועד|שעה|באיזה יום|עד איזה|עד איזו|מועדי')
WHERE = re.compile(r'איפה|היכן|מקום|מיקום|כתובת|לאן')
TOUR = re.compile(r'סיור|כנס מציעים|מפגש מציעים')
QUESTIONS = re.compile(r'הבהר[הות]|שאלות')
PURCHASE = re.compile(r'רכיש|לרכוש|לקנות|קניית|קניה|מסמכי|חוברת')
PRICE = re.compile(r'כמה|עלות|מחיר|עול[הים]|על[הות]|תשלום')
DEADLINE = re.compile(r'נסגר|סגיר|סיום|מסתיים|הסתיים|להגיש|הגשת|הגשה|הצעות|האחרון')
ORIGINAL = re.compile(r'מקורי|ראשוני|לפני ההארכה')
UPDATE = re.compile(r'הוארך|ארכה|הארכ[הת]|נדחה|הדחייה|החדש|המעודכן|תוקן|עודכן|עדכון|שונה')
TIME = re.compile(r'\b\d{1,2}:\d{2}\b')
VENUE = re.compile(r'מקום מפגש|נקודת (?:ה)?מפגש|יציאה מ|יצא מ|במשרד|ממשרד|במחלק|בכניסה|ברחוב|קומה')
# Leave every non-operator (including an incompatible subject) as a constraint.
OPERATORS = sp.QUESTION_WORDS | set("""
באיזה באיזו ובאיזו ואיזה ואיזו לאיזה לאיזו יום ביום שעה בשעה תאריך התאריך מועד המועד
עד האחרון אחרון סיום הסיום ההגשה להגשה הגשת להגשת ההצעות ההצעה הצעות הצעה להגיש מגישים
נסגר נסגרת ייסגר יסגר סגירת הסגירה לסגירה מסתיים הסתיים פורסם פרסום הפרסום
בוטל מבוטל ביטול הביטול הוארך להארכה ההארכה הארכה ארכה נדחה המעודכן החדש המקורי המקורית
מקורי לפני לאחר אחרי שונה עודכן תוקן עדכון התיקון הראשוני
לפי האתר באתר הטבלה בטבלה ובשעה בדיוק המועצה הכותרת בכלל ראיתי רשום רשומים מופיע נקבע שהיה היה היו אפשר אפשרי ניתן צריך צריכים
שאלות לשאלות השאלות הבהרה ההבהרה הבהרות לשלוח לשאול למסור לבקש
עלה עולה עלות העלות המחיר מחיר עולים עולות עלו לקנות לרכוש רכישת לרכישת קניית מסמכי
המסמכים החוברת חוברת תשלום לשלם משלמים עבור בעד
סיור הסיור בסיור לסיור קבלנים הקבלנים מציעים המציעים כנס מפגש מקום המפגש מיקום
יתקיים שיתקיים ייערך נערך התקיים נועד מתוכנן היכן לאן כתובת
הוא היא בו שבו שלו כולל כלול נכלל נכללו מדובר עוסק עוסקת נושא הנושא תחום תיאור
נדרש נדרשו ביקשו מבקשים תכננו מתכננים מתוכנן מתוכננת להציב לספק סוג סוגים
פרטים פרטי קשר לפרטים למי פונים לפנות טלפון הטלפון המייל מייל דואל מספר מס
""".split())


def intent(q):
    """Unknown, mixed or outcome questions cannot become a nearby table date."""
    if STATUS.search(q):
        return 'withhold'
    if OUTCOME.search(q):
        return 'other'
    if re.search(r'בוטל|מבוטל|ביטול',q):
        if re.search(r'בוטל\s*[?!.]*$',q):
            return 'cancellation'
        return 'withhold' if WHEN.search(q) or re.search('למה|מדוע|סיבה',q) else 'cancellation'
    if re.search('טלפון|דוא.?ל|מייל|פרטי קשר|למי פונים|למי לפנות',q):
        return 'contact'
    if TOUR.search(q):
        if QUESTIONS.search(q) or re.search(r'חובה|נוכחות|סיום המכרז',q):
            return 'withhold'
        if re.search(r'\b(?:התקיים|נערך)\b',q):
            return 'completed_meeting'
        return 'meeting'
    if QUESTIONS.search(q):
        if re.search(r'תשובות|מענה|והגשת|וגם',q):
            return 'other'
        return 'clarification'
    if UPDATE.search(q) and not ORIGINAL.search(q):
        if re.search(r'עודכן|תוקן|עדכון|שונה',q) and not DEADLINE.search(q):
            return 'amendment'
        return 'extension'
    if PRICE.search(q) and (PURCHASE.search(q) or re.search('מחיר המכרז|עלות המכרז',q)):
        return 'price' if not WHEN.search(q) else 'withhold'
    if re.search('פורסם|פרסום המכרז|מועד הפרסום',q):
        return 'withhold' if DEADLINE.search(q) else 'published'
    if PURCHASE.search(q) and not re.search('הגשת|להגיש',q):
        return 'other'
    if DEADLINE.search(q) or re.search('מגישים',q):
        if WHERE.search(q) or re.search(r'איך|כיצד|הוראות',q):
            return 'submission'
        if WHEN.search(q) or re.search('סגירה|סיום|להגשה',q):
            return 'closing'
        return 'withhold'
    if WHEN.search(q) or WHERE.search(q) or re.search(r'כמה|האם|מי |מדוע|למה|אישור',q):
        return 'other'
    return 'title'


def subject_terms(query, city):
    text=TENDER.sub(' ',NUMBER.sub(' ',query))
    # Only the complete approved municipality name is optional.
    if city:
        text=re.sub(r'(?<![א-ת])ב?'+re.escape(city)+r'(?![א-ת])',' ',text)
    text=re.sub(r'אילו (?:שירותים|פריטים|עבודות)|איזה ציוד',' ',text)
    return [t for t in sp.tokens(text) if t not in OPERATORS]


def forms(word):
    # More conservative than the general document ranker. In particular,
    # stripping an initial mem can turn a service into a different occupation.
    values={word}
    if len(word)>3 and word[0] in 'ובלהכ':
        values.add(word[1:])
        if len(word)>4 and word[1] in 'בהל':
            values.add(word[2:])
    values.update(v[:-2] for v in tuple(values) if len(v)>=5 and v.endswith(('ים','ות')))
    values.update(v[0]+re.sub('[וי]','',v[1:-1])+v[-1] for v in tuple(values) if len(v)>=4)
    return values


def vocabulary(text):
    return set().union(*(forms(t) for t in sp.tokens(text)))


def compatible(terms, vocab):
    return all(forms(t) & vocab for t in terms)


def checked(record, catalog, *, detail=False):
    doc=record['doc']
    path,kind,current=catalog.source(doc)
    raw=path.read_bytes()
    check(kind=='text/html' and current==record['sha']==sha256(raw).hexdigest(),'Changed tender capture')
    _,main,rows,_=parse(raw)
    if record['layout']=='notice':
        check(main,'No readable notice')
        return main[:650],main
    index=record.get('row',0)
    check(index<len(rows) and rows[index]['cells'][TITLE]==record['title'],'Wrong tender row')
    cells=rows[index]['cells']
    # The original order of the headings and values must stay together.
    table=' '.join(cells)+' '+rows[index]['quote']
    if record['layout']=='listing':
        return rows[index]['quote'],main
    check(len(rows)==1 and table in main,'Unexpected tender table')
    if 'fields' in record:
        f=record['fields']
        check(record.get('review') in ('confirmed','corrected') and
              [cells[k] for k in (TITLE,PUBLISHED,CLOSING)]==[f['title'],f['published'],f['closing']]
              and identifiers(f['title'])==[f['number']] and
              all(text in main for key,text in f.items() if key!='number'),'Unverified tender field')
    return (table,main,cells) if detail else (table,main)


def date_warning(cells):
    """Do not turn a contradictory published interval into an operative deadline."""
    from datetime import datetime
    dates=[]
    for key in (PUBLISHED,CLOSING):
        stamp=re.sub(r'[.-]','/',cells.get(key,'')).strip()
        try:
            dates.append(datetime.strptime(stamp,'%d/%m/%Y %H:%M' if ' ' in stamp else '%d/%m/%Y'))
        except ValueError:
            return None
    if dates[1]<dates[0]:
        return 'מועד הסיום הרשום קודם לפרסום. מהמודעה אי אפשר לאמת את המועד התקף להגשה.'
    if (dates[1]-dates[0]).days>=732:
        return 'טווח התאריכים בפרסום חריג ודורש בדיקה מול הרשות.'
    return ''


def notice_text(text):
    """Check one literal detail table. Never join fields across notices."""
    pairs=[cell.split(' = ',1) for cell in text.split(' | ') if ' = ' in cell]
    cells=dict(pairs)
    if len(cells)!=len(pairs) or not cells.get(TITLE):
        return text
    note=date_warning(cells)
    if not note:
        return text
    return text+' · '+note


def render(record,field,q):
    f=record['fields']
    blocked=set(record['blocked'])
    # A cancellation overrides even a populated closing or checkout widget.
    if 'cancellation' in f:
        return ('cancellation',f['cancellation']) if field=='cancellation' else None
    if field in blocked or field not in f:
        return None
    if field=='submission' and 'closing' in blocked:
        return None
    if field=='price':
        field='price_terms' if 'price_terms' in f else 'price'
    if field=='extension' and WHEN.search(q):
        if 'closing' in blocked:
            return None
        field='closing'
    value=f[field]
    if 'שעה' in q and not TIME.search(value):
        return None
    if field in ('meeting','completed_meeting') and WHERE.search(q) and not VENUE.search(value):
        return None
    if field=='contact' and (('טלפון' in q and not re.search(r'0\d[- ]?\d{7}',value)) or
                             (re.search('מייל|דוא.?ל',q) and '@' not in value)):
        return None
    if field=='title':
        return field,value
    if field=='extension' and value==f['title']:
        return field,value
    labels={'published':PUBLISHED,'closing':CLOSING,'meeting':'מועד מתוכנן',
            'completed_meeting':'דיווח על מפגש שהתקיים'}
    if field=='closing' and 'extension' in f:
        labels[field]='מועד הסיום בפרסום ההארכה'
    label=labels[field]+' · ' if field in labels else ''
    return field,'מכרז '+f['number']+' · '+label+value.strip()


class Tenders:
    def __init__(self,city,catalog,municipality):
        self.city=municipality
        self.items=[]
        self.by_key=defaultdict(list)
        path=Path(__file__).with_name('data')/'municipal-tenders.json'
        if not path.is_file() or not municipality:
            return
        data=json.loads(path.read_bytes())
        receipt=data.pop('digest')
        check(receipt==digest(data),'Changed tender review receipt')
        if data['city']!=city:
            return
        for r in data['records']:
            source=catalog.rows.get(r['doc'],{})
            r['valid']=(source.get('sha256')==r['sha'] and source.get('media_type')=='text/html'
                        and source.get('retrieval_status')=='native_text_indexed' and r['page']==1
                        and (r['layout']=='listing' or ' '.join(source['title'].split())==r['title']))
            r['terms']=vocabulary(r['title'])
            self.items.append(r)
            for key in identifiers(r['title']):
                self.by_key[key].append(r)

    def dated_notices(self,query,catalog):
        """Show the headed dates of each verified publication without choosing a winner.

        Only full detail pages for a single number qualify. A blocked version,
        amendment, cancellation, request for live status or ambiguous header
        retains the specialist's refusal. Never infer a date from a filename.
        """
        keys=identifiers(query)
        if (len(keys)!=1 or not TENDER.search(query) or STATUS.search(query) or OUTCOME.search(query)
                or ORIGINAL.search(query) or TOUR.search(query) or QUESTIONS.search(query)
                or not (WHEN.search(query) or DEADLINE.search(query))):
            return
        records=self.by_key.get(keys[0],())
        purchase=PURCHASE.search(query) and (PRICE.search(query) or DEADLINE.search(query))
        if not 1<=len(records)<=4 or len(records)==1 and not purchase:
            return
        if purchase and (len(records)!=1 or not DEADLINE.search(query)):
            return
        if intent(query) in ('contact','meeting','cancellation','amendment','clarification'):
            return
        # Treat punctuation inside abbreviations as optional. Preserve
        # every number and keep the original spelling in each quotation.
        def joined(text):
            return re.sub(r'''(?<=[א-ת])["'׳״](?=[א-ת])''','',text)
        facts=[]
        subject={t for t in subject_terms(joined(query),self.city) if len(t)>2}
        for record in records:
            f=record.get('fields',{})
            if (not record['valid'] or record['layout']!='detail' or record.get('listing_conflict')
                    or record.get('blocked') or {'cancellation','amendment'}&f.keys()
                    or identifiers(record['title'])!=keys):
                return
            table,main,cells=checked(record,catalog,detail=True)
            # Keep the exact source values, even when two detail pages
            # have the same title but different publication cycles.
            warning=date_warning(cells)
            if warning is None:
                return
            words=vocabulary(cells[TITLE])|vocabulary(joined(cells[TITLE]))
            if subject and sum(bool(forms(t)&words) for t in subject)<min(2,len(subject)):
                return
            text=' · '.join((cells[TITLE],PUBLISHED+' '+cells[PUBLISHED],CLOSING+' '+cells[CLOSING]))
            if warning:
                text+=' · '+warning
            if purchase:
                cost=render(record,'price',query) if f else None
                deadline=render(record,'closing',query) if f else None
                if not cost or not deadline or 'extension' in f:
                    return
                text+=' · '+f[cost[0]]
                table=main
            if len(table)>1500 or len(text)>620:
                return
            facts.append((record,table,text,(cells[PUBLISHED],cells[CLOSING])))
        if len(facts)>1 and len({entry[-1]for entry in facts})==1:
            return
        result=[]
        for record,table,text,_ in facts:
            if len(facts)>1 and not result:
                text='לאותו מספר מכרז פורסמו מועדים שונים. אלה התאריכים בכל מודעה בנפרד. '+text
            result.append(dict(ident=record['doc'],title=record['title'],body=table,
                unit='public_line',page=1,pages=[1],score=1.0,focus=dict(kind='notice',text=text)))
        return result

    def lookup(self,query,catalog,related=None):
        if not self.items:
            return None
        keys=identifiers(query)
        field=intent(query)
        terms=subject_terms(query,self.city)
        if not TENDER.search(query):
            if not keys or terms or field not in ('price','meeting','clarification','closing','submission','cancellation','extension'):
                return None
        if keys:
            matches=[r for k in keys for r in self.by_key.get(k,())]
        elif terms:
            matches=[r for r in self.items if compatible(terms,r['terms'])]
            # Show the strongest title overlap first, never use rank to
            # select a direct answer among several plausible identities.
            matches.sort(key=lambda r: -sum(t in sp.tokens(r['title']) for t in terms))
        else:
            return None
        if not matches:
            # Unknown numbers stay outside directory routing. Never guess a
            # different tender for an explicitly requested number.
            return [] if keys and field!='other' else None

        def hit(r,quote,answer=None):
            return dict(ident=r['doc'],title=catalog.rows[r['doc']]['title'],body=quote,
                        unit='tender_result' if answer is None else 'official_tender',
                        page=1,pages=[1],score=1.0,**({'focus':answer} if answer else {}))

        def sources(rows):
            results=[]
            for r in rows:
                if r['valid']:
                    table,main=checked(r,catalog)
                    results.append(hit(r,main[:700] if r.get('blocked') else table))
                    if len(results)==4:
                        break
            return results

        # Never rank one of several versions into a definitive answer.
        if len(matches)!=1 or len(keys)>1:
            return sources(matches)
        record=matches[0]
        if not record['valid']:
            return []
        f=record.get('fields')
        if not f or record.get('listing_conflict'):
            return sources(matches)
        versions=self.by_key[f['number']]
        if len(versions)>1:
            return sources(versions)
        table,main=checked(record,catalog)
        # An explicit number may be qualified with a subject from the
        # publisher's document labels as well as the formal table title.
        if field!='other' and not compatible(terms,record['terms']):
            if not keys or not compatible(terms,vocabulary(main)):
                return sources(matches)
        if ORIGINAL.search(query) or field=='withhold':
            return sources(matches)
        resolved=render(record,field,query)
        if resolved:
            key,answer=resolved
            value=f[key]
            # Retain the complete headed table for dates, and an exact
            # contiguous original excerpt for all narrative statements.
            quote=table if value in table else value
            if value not in table and main.index(value)+len(value)<=1150 and not record['blocked']:
                quote=main[:main.index(value)+len(value)]
            if key=='closing' and 'extension' in f and f['extension'] not in table:
                end=main.index(f['extension'])+len(f['extension'])
                quote=main[:end]
            return [hit(record,quote,answer)]
        result=sources(matches)
        # Supplement only genuinely missing fields on clear, unblocked
        # publications. Keep model-ranked passages as navigation, never claims.
        if (related and keys and not record['blocked'] and field not in f and
                not {'cancellation','extension','amendment'} & f.keys() and
                field not in ('cancellation','extension','amendment','completed_meeting')):
            try:
                for page in related():
                    if (page['ident']!=record['doc'] and identifiers(page['body'])==keys
                            and TENDER.search(page['body'])):
                        result.append(dict(page,unit='tender_result'))
            except (OSError,TimeoutError):
                pass
        return result[:4]
