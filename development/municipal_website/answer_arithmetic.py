"""Bounded arithmetic on numbers printed in the cited excerpts. Never accept a model result."""
from datetime import date
from decimal import Decimal
import re
from source_passages import MONTHS

# Exclude dates, telephone numbers, ranges and slash-separated references.
NUMBER = re.compile(r'(?<![\d./:+*\-−–])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d|[.,]\d|[/:+\-–])')
OPERATIONS = ('gap', 'sum', 'share_percent', 'change_percent')
SCALE = re.compile(r'\s*(אלפים|אלף|מיליון|מיליוני(?:ם)?|מיליארד(?:ים)?)(?![א-ת])')
CURRENCY = re.compile(r'\s*(?:ש[״"]ח|שקלים|₪)(?![א-ת])')
COUNTS = {word:n for n,pair in enumerate((
    'אפס', 'אחת אחד', 'שניים שני שתי שתיים', 'שלושה שלוש', 'ארבעה ארבע',
    'חמישה חמש', 'שישה שש', 'שבעה שבע', 'שמונה', 'תשעה תשע', 'עשרה עשר'))
    for word in pair.split()}
CARDINAL = r'(?:\d{1,3}|'+'|'.join(COUNTS)+r')'
COUNT = r'(?<![\d.,:/־\-])\b'+CARDINAL+r'\b(?![.,]\d|[/:־\-])'
CLOCK = r'(?<![\d:])(?:[01]?\d|2[0-3]):[0-5]\d(?![\d:])'


def cardinal(token):
    return int(token) if token.isdigit() else COUNTS[token]


def calendar_reading(query, statements, *, same_page=False):
    """Count a printed calendar, or compare two dates within one dated notice."""
    import source_passages as sp
    if not query or not statements:
        return []
    terms=sp.vocabulary(query)
    schedule=[r for r in statements if r.get('basis')=='image']
    if (len(schedule)==len(statements)==2 and {'שעות','דקות'}<=terms):
        clocks=[re.findall(CLOCK,r['text']) for r in schedule]
        if all(len(c)==1 for c in clocks):
            a,b=sorted(c[0].zfill(5) for c in clocks)
            duration=(int(b[:2])-int(a[:2]))*60+int(b[3:])-int(a[3:])
            return [dict(operation='clock_gap',formula=f'{b} − {a} = {duration//60}:{duration%60:02}')]
    if len(schedule)==1:
        text=schedule[0]['text']
    elif len(statements)==1 and statements[0].get('basis') in ('web','excerpt','page'):
        text=statements[0]['text']
    elif (same_page and len(statements)==2 and all(r.get('basis')=='pdf' for r in statements)
          and all(len(re.findall(sp.DATE_PATTERN,r['text']))==1 for r in statements)
          and 'ימים' in terms):
        text=' '.join(r['text'] for r in statements)
    else:
        return []
    # A full stop can immediately follow the last printed date. Keep
    # character offsets intact for the list separator check below.
    text=re.sub(r'https?://\S+', ' ', text)
    matches=list(re.finditer(sp.DATE_PATTERN,re.sub(r'\.(?=\s|$)',' ',text)))
    if len(matches)<2:
        return []
    years=set(re.findall(r'\b(?:19|20)\d\d\b',query+' '+text))
    dates=[]
    for m in matches:
        year=m[3]
        if len(year)==2:
            expanded=[s for s in years if s.endswith(year)]
            if len(expanded)!=1:
                if not schedule or years or len({other[3] for other in matches})!=1:
                    return []
                # For ordering within a single year, keep its abbreviation.
                year='20'+year
            else:
                year=expanded[0]
        try:
            dates.append(date(int(year),int(m[2]),int(m[1])))
        except ValueError:
            return []
    if len(dates)!=len(set(dates)):
        return []
    if years and len(dates)==2 and 'ימים' in terms and terms.intersection({'כמה','פער','הפרש'}):
        a,b=sorted(dates)
        if (b-a).days<=366:
            return [dict(operation='gap',formula=f'{b:%d.%m.%Y} − {a:%d.%m.%Y} = {(b-a).days}',unit='ימים')]
    if not schedule or len(dates)<3 or any(not re.fullmatch(r'\s*[,;]\s*',text[a.end():b.start()])
            for a,b in zip(matches,matches[1:])):
        return []
    if terms.intersection({'אחרון','מאוחר'}) and 'תאריך' in terms:
        return [dict(operation='last_date',formula=matches[dates.index(max(dates))][0])]
    if 'כמה' in terms:
        months={m for m in MONTHS if m in terms}
        if len(months)==1 and len({d.year for d in dates})==1:
            month=months.pop()
            if years and years!={str(dates[0].year)}:
                return []
            count=sum(d.month==MONTHS[month] for d in dates)
            return [dict(operation='dates',formula=str(len(dates))),
                    dict(operation='dates',formula=str(count),unit='ב'+month)]
    return []


def vote_question(query):
    import source_passages as sp
    terms=sp.vocabulary(query)
    return bool(terms & {'הצבעה','קולות','הצביעו','תומכים','מתנגדים','נמנעים'}
                and terms & {'בעד','נגד','תומכים','מתנגדים','נמנעים','השתתפו'})


def vote_reading(query, text):
    """Read a labelled vote, never sum incidental numbers in the motion."""
    import source_passages as sp
    words=sp.vocabulary(query)
    if not vote_question(query):
        return []
    # An individually recorded ballot can be counted only if every
    # serial number has exactly one complete, recognized vote status.
    parts=text.split(' · ')
    if len(parts)>=3 and 'השתתפו' in words and 'כמה' in words:
        ids=re.findall(r'\b\d+\b',parts[0])
        votes=re.sub(r'^הצבעה\s*:?\s+','',parts[-1])
        labels=re.findall(r'\b(?:בעד|נגד|נמנע[הת]?|לא השתתף בהצבעה|לא השתתפה בהצבעה)\b',votes)
        if (votes!=parts[-1] and labels and ' '.join(labels)==votes
                and ids==list(map(str,range(1,len(labels)+1)))):
            return [dict(operation='voted_for',formula=str(labels.count('בעד'))),
                    dict(operation='not_voting',formula=str(sum(t.startswith('לא ') for t in labels)))]
    if not words.intersection({'יחס','יחד','סך','סכום','בסך'}):
        return []
    pairs=re.findall(r'\bבעד:\s*(\d{1,3})[.]?\s+נגד:\s*(\d{1,3})\b(?![.,]\d)',text)
    pairs+=re.findall(r'('+COUNT+r')\s+(?:הצביעו\s+)?בעד\s+ו[־ ]?('+CARDINAL+r')\s+נגד\b',text)
    if len(pairs)!=1:
        return []
    a,b=map(cardinal,pairs[0])
    if not a or not b:
        return []
    out=[dict(operation='votes',formula=f'{a} + {b} = {a+b}',unit='קולות')]
    if 'יחס' in words:
        out.append(dict(operation='vote_ratio',formula=f'{a} : {b}'))
    return out


def oral_abstentions(query, lines):
    """Count named abstentions only when the same speaker closes the roll call."""
    import source_passages as sp
    if not {'כמה','נמנעים'}<=sp.vocabulary(query) or any('בעד-' in s or 'נמנע-' in s for s in lines):
        return []
    speech=[s for s in lines if re.search(r'\bנמנע[הת]?\b',s)]
    turns=[re.fullmatch(r'([^:]{2,50}): ([א-ת]+) (?:גם )?נמנע[הת]?[.,] ?(.*)',s) for s in speech]
    names=[m for m in turns if m and m[2]!='אני']
    if (len(names)<2 or len(set(m[1] for m in names))!=1 or
            len({m[2] for m in names})!=len(names) or not names[-1][3].startswith('כל השאר הצביעו בעד')):
        return []
    spoken={m[2] for m in names}
    if any((not t or t[2]=='אני') and not (re.fullmatch(r'[א-ת ]+: אני (?:גם )?נמנע[הת]?\.',s)
            and s.split()[0] in spoken) for t,s in zip(turns,speech)):
        return []
    return [dict(operation='oral_abstentions',formula=str(len(names)),unit=' · '.join(m[2] for m in names))]


PROJECT_TOTAL=re.compile(r'ע[״"]ס\s+(\d+(?:,\d{3})*)\s*(?:₪|ש[״"]ח)\s*:\s*$')
FUNDING_LINE=re.compile(r'^(\d+)[.)]\s+(\d+(?:,\d{3})*)\s*(?:₪|ש[״"]ח)\s*[-–]')


def funding_totals(lines):
    """A list of funding shares between two appropriations on a single page.

    The last share may be joined by extraction to the next budget heading.
    Count the two headings once, only after the shares balance to the first.
    """
    if not 3<=len(lines)<=7:
        return []
    first,*shares=lines
    headings=[m[1] for line in lines if (m:=PROJECT_TOTAL.search(line))]
    if (len(headings)!=2 or not PROJECT_TOTAL.search(first) or not PROJECT_TOTAL.search(lines[-1])
            or not re.search(r'תב[״"]ר',first) or not re.search(r'תב[״"]ר',lines[-1])):
        return []
    parts=0
    for i,line in enumerate(shares,1):
        m=FUNDING_LINE.match(line)
        if not m or int(m[1])!=i:
            return []
        parts+=int(m[2].replace(',',''))
    a,b=[int(x.replace(',','')) for x in headings]
    if a==parts and min(a,b)>0:
        return [dict(operation='sum',formula=f'{a:,} + {b:,} = {a+b:,}',unit='₪')]
    return []


def page_reading(query,statements):
    """Only compare fields that are jointly visible on the same physical page."""
    import source_passages as sp
    terms=sp.vocabulary(query)
    if 'נמנעים' in terms and all(s.get('basis')=='pdf' for s in statements):
        return oral_abstentions(query,[s['text'] for s in statements])
    if (terms & {'מחברים','חיבור','יחד','תחבר'} and terms & {'תקציב','תקציבים'} and
            all(row.get('basis')=='pdf' for row in statements)):
        return funding_totals([row['text'] for row in statements])
    if (2<=len(statements)<=4 and 'כפול' in terms and
            all(row.get('basis')=='scan' for row in statements)):
        # Require the very same, explicitly requested column in each
        # row. Two identical rows do not double the area of a parcel.
        labels=set()
        values=[]
        for row in statements:
            cells=[re.fullmatch(r'([א-ת ]+) (\d+(?:,\d{3})?)\s*'+AREA,cell) for cell in row['text'].split(' · ')]
            cells=[m for m in cells if m and set(m[1].split())<=terms]
            if len(cells)!=1:
                return []
            labels.add(cells[0][1])
            values.append(int(cells[0][2].replace(',','')))
        if len(labels)==1 and len(set(values))==2 and min(values)>0 and max(values)==2*min(values):
            return [dict(operation='ratio',formula=f'{max(values):,} ÷ {min(values):,} = 2', unit=labels.pop())]
    if terms.intersection({'סך','מחברים','תחבר','סכום','יחד'}) and 'שטח' in terms:
        spans=[]
        for row in statements:
            text=row['text']
            found=list(SURFACE.finditer(text))
            if len(found)==2 and re.fullmatch(r'\s*\+\s*(?:[א-ת]+\s+)?',text[found[0].end():found[1].start()]):
                spans.append([f[1] for f in found])
        if len(spans)==1:
            args=spans[0]
            return [dict(op,unit='מ״ר') for op in calculate([dict(operation='sum',values=args)],' '.join(args))]
    if (len(statements)==2 and terms.intersection({'הפרש','פער'}) and 'תקציבים' in terms
            and all(row.get('basis') in ('decision','pdf') for row in statements)):
        # Compare approved totals only. Components, even when printed
        # in the same paragraph, are not alternative operands.
        totals=[]
        for row in statements:
            text=row['text']
            if row.get('basis')=='decision':
                text=text.split(' · ')[-1]
            clause=re.split(r'(?<=[.])\s+',text)[0]
            money=[m[0] for m in NUMBER.finditer(clause)
                   if CURRENCY.match(clause,(SCALE.match(clause,m.end()) or m).end())]
            if len(money)!=1 or not re.search(r'\b(?:אושר[הו]?|אישר[הו]?|מאשרת)\b',clause):
                return []
            price=stated_amounts(clause,money)
            if not price:
                return []
            totals.extend(price)
        a,b=sorted(totals,reverse=True)
        return [dict(operation='gap',formula=f'{a:,f} − {b:,f} = {a-b:,f}',unit='₪')]
    return []


def capacity_month(query,statements):
    """Price a single hypothetical month. A target never establishes occupancy."""
    if len(statements)!=2 or {s.get('basis') for s in statements}!={'decision','summary'}:
        return []
    import source_passages as sp
    words=sp.vocabulary(query)
    if not ({'כל','חודש','דייר'}<=words and words & {'מיטה','מיטות'}
            and words & {'אם','תרגיל','בהנחה'} and re.search(r'חודש אחד\b',query)):
        return []
    text={s['basis']:s['text'] for s in statements}
    capacity=re.findall(r'\bמ[־ ]?(\d+)\s+ל[־ ]?(\d+) מיטות\b',text['decision'])
    price=re.search(r' · (\d+(?:,\d{3})*) (?:₪|ש[״"]ח) לחודש לדייר$',text['summary'])
    if len(capacity)!=1 or not price or not 0<int(capacity[0][1])<int(capacity[0][0]):
        return []
    n=int(capacity[0][1])
    rate=int(price[1].replace(',',''))
    if rate>0:
        return [dict(operation='hypothetical_month',formula=f'{n:,} × {rate:,} = {n*rate:,}',unit='₪')]
    return []


def permit_areas(query,statements):
    """Compare a printed permit total to the two named areas of an application."""
    if len(statements)!=2 or {s.get('basis') for s in statements}!={'scan','decision'}:
        return []
    import source_passages as sp
    words=sp.vocabulary(query)
    if not (words & {'בכמה','פער','הפרש'} and words & {'סכום','מחברים'} and
            words & {'שירות','שרות'} and 'היתר' in words):
        return []
    text={s['basis']:s['text'] for s in statements}
    area=r'(\d+(?:,\d{3})*(?:\.\d+)?)\s*'+AREA
    permit=re.findall(r'ס(?:ה|ך)[״"]כ שטח בניי?ה '+area,text['scan'])
    parts=re.findall(area+r' שטח עיקרי ועוד '+area+r' שטחי שי?רות',text['decision'])
    if len(permit)!=1 or len(parts)!=1 or not text['scan'].startswith('היתר '):
        return []
    a,b,total=[Decimal(v.replace(',','')) for v in (*parts[0],permit[0])]
    x,y=sorted([a+b,total],reverse=True)
    return [dict(operation='application_area',formula=f'{a:,f} + {b:,f} = {a+b:,f}',unit='מ״ר'),
            dict(operation='gap',formula=f'{x:,f} − {y:,f} = {x-y:,f}',unit='מ״ר')]


def shared_funding(query,statements):
    """Add only amounts explicitly attributed to the same requested funder."""
    if (len(statements)!=2 or not all(s.get('basis')=='decision' for s in statements)
            or statements[0]['text']==statements[1]['text']):
        return []
    import source_passages as sp
    words=sp.vocabulary(query)
    if (not words & {'מימון','מימן','מימנה'} and not {'סכום','משותף'}<=words
            or not words & {'סכום','יחד','כולל','משותף'}):
        return []
    sources=re.findall(r'\bמשרד ה[א-ת]+',query)
    if len(sources)!=1:
        return []
    prices=[]
    for s in statements:
        text=s['text']
        matches=re.findall(r'(\d+(?:,\d{3})*(?:\.\d+)?)'+r'(?:\s+(?:אלף|מיליון))?\s*(?:₪|ש[״"]ח)'
                           r'(?:, כולם במימון | מ)'+re.escape(sources[0])+r'(?=[.,]| ו[־\d]|$)',text)
        if len(matches)!=1 or not (price:=stated_amounts(text,matches)):
            return []
        prices.extend(price)
    a,b=sorted(prices)
    return [dict(operation='shared_funding',formula=f'{a:,f} + {b:,f} = {a+b:,f}',unit='₪ · '+sources[0])]


def tender_periods(query,statements):
    """Elapsed calendar days, without substituting the opening for a recommendation."""
    if 'ימים' not in query or not 1<=len(statements)<=5 or not all(
            s.get('basis')=='scan' and s['text'].startswith('מכרז ') for s in statements):
        return []
    import source_passages as sp
    words=sp.vocabulary(query)
    start='פתיחה' if words & {'מפתיחת','פתיחת','פתיחה'} else 'דיון'
    if start=='דיון' and not words & {'המלצה','המלצת','דיון'}:
        return []
    groups={}
    for s in statements:
        name,_,tail=s['text'].partition(' · ')
        groups.setdefault(name,[]).append(tail)
    out=[]
    for name,rows in groups.items():
        if not re.fullmatch(r'מכרז \d+/\d{4}',name):
            return []
        dates=[]
        for label in (start,r'ראש המועצה קיבל את המלצת הוועדה ב[־-]?'):
            found=re.findall(label+r'\s*(\d\d)[./](\d\d)[./](\d\d(?:\d\d)?)\b',' '.join(rows))
            if len(found)!=1:
                return []
            day,month,year=found[0]
            if not name.endswith(year):
                return []
            try:
                dates.append(date(int(name[-4:]),int(month),int(day)))
            except ValueError:
                return []
        a,b=dates
        if a>b:
            return []
        out.append(dict(operation='gap',formula=f'{b:%d.%m.%Y} − {a:%d.%m.%Y} = {(b-a).days}',
                        unit='ימים · '+name))
    return out


def count_ratio(query,text):
    """Use the two explicitly named noun phrases, in the question's order."""
    from math import gcd
    ask=re.search(r'\bה?יחס בין ([א-ת]+(?:ים|ות)) ל([א-ת]+(?:ים|ות))\b',query)
    if not ask or ask[1]==ask[2]:
        return []
    values=[]
    text=re.sub(r'\bו(?='+CARDINAL+r'\b)','',text)
    if not any(re.search(COUNT+' '+re.escape(ask[1])+r'\b',s) and
               re.search(COUNT+' '+re.escape(ask[2])+r'\b',s) for s in re.split(r'[.;?!\n]',text)):
        return []
    for noun in ask.groups():
        counts={cardinal(c) for c in re.findall('('+COUNT+r') '+re.escape(noun)+r'\b',text)}
        if len(counts)!=1 or 0 in counts:
            return []
        values.append(counts.pop())
    a,b=values
    d=gcd(a,b)
    ratio=f'{a} : {b}'+(f' = {a//d} : {b//d}' if d>1 else '')
    return [dict(operation='ratio',formula=ratio,unit=ask[1]+' / '+ask[2])]


def appropriation(query,text):
    """Read the monetary value of one named item, not its funding components."""
    import evidence_selection as es
    import source_passages as sp
    parts=text.split(' · ',2)
    if len(parts)!=3:
        return
    _,title,body=parts
    amounts=[]
    for match in NUMBER.finditer(text):
        unit=SCALE.match(text,match.end())
        if CURRENCY.match(text,unit.end() if unit else match.end()):
            amounts.append(match)
    if not amounts:
        return
    if len(amounts)==1:
        chosen=amounts[0]
    elif (re.search(r'\bאישרה\s*$',text[:amounts[0].start()]) and
          re.search(r'ממשרד [א-ת]+ ו[־-]?\d+ אלף מקרן ',body)):
        chosen=amounts[0]
    elif 'תוספת' in title and 'תוספת' in body and amounts[0].start()<text.index(body)<=amounts[1].start():
        chosen=amounts[0]
    else:
        # The relevant clause must have a unique subject anchor
        # immediately before the voted amount.
        words=es.terms(query)
        choices=[]
        for m in amounts:
            clause=re.split(r'(?<!\d)[.?!] |, | · ',text[:m.start()])[-1]
            if not sp.vocabulary(clause)&{'אושרו','נוספו','אושר','הוקצו','נוסף'}:
                continue
            hit=es.overlap(words,clause)-{'אושר','אושרו','נוספו','נוסף','סעיף','תקציב','תוספת'}
            choices.append((len(hit),m))
        best=max((value for value,_ in choices),default=0)
        matches=[m for value,m in choices if value==best and value>0]
        if len(matches)!=1:
            return
        chosen=matches[0]
    result=stated_amounts(text,[chosen[0]])
    if result:
        return result[0]


def budget_comparison(query,statements):
    """Use the complete pair of voted amounts, independently of surrounding roll calls."""
    import source_passages as sp
    words=sp.vocabulary(query)
    rows=[r['text'] for r in statements if r.get('basis')=='decision']
    if (len(rows)!=2 or rows[0]==rows[1] or
            any(r.get('basis') not in ('pdf','decision') for r in statements)):
        return []
    if {'מימון','מקומי'}<=words:
        out=[]
        for text in rows:
            total=appropriation(query,text)
            if not total or total<=0:
                return []
            if re.search(r'כולם במימון משרד [א-ת]+[.]?$',text):
                out.append(dict(operation='local_share',formula=f'{total:,f} − {total:,f} = 0',
                                unit='₪ · '+text.split(' · ')[1]))
                continue
            splits=re.findall(r'\b(\d+) אלף ש[״"]ח ממשרד [א-ת]+ ו[־-]?(\d+) אלף מקרן '
                              r'(?:עודפי התקציב|עירונית|המועצה|הרשות)\b',text)
            if len(splits)!=1:
                return []
            ministry,local=(Decimal(t)*1000 for t in splits[0])
            if local+ministry!=total:
                return []
            out.append(dict(operation='local_share',
                            formula=f'{local:,f} ÷ {total:,f} × 100 ≈ {100*local/total:.1f}%',
                            unit=text.split(' · ')[1]))
        return out
    if not (words & {'בכמה','פער','הפרש'} and words & {'סעיפי','סעיפים','סכום','תקציב'}):
        return []
    if words & {'אחוז','ימים','שיעור','שנים','קולות','משכורות','יחידות'}:
        return []
    amounts=[appropriation(query,t) for t in rows]
    if all(n and n>0 for n in amounts):
        hi,lo=sorted(amounts,reverse=True)
        unit='₪'
        if hi==lo:
            unit+=' · שני הסכומים שווים'
        else:
            large=rows[amounts.index(hi)]
            titles=[s.split(' · ',2)[1] for s in rows]
            dates=[s.split(' · ',1)[0] for s in rows]
            # Identify the higher amount explicitly. A multi-item vote
            # can have a broader title than the actual appropriation.
            if (len(set(dates))==2 and all(re.fullmatch(r'\d\d\.\d\d\.\d{4}',d)for d in dates)):
                unit+=' · הסכום הגבוה יותר מופיע בהחלטה מ־'+dates[amounts.index(hi)]
            elif (len(set(titles))==2 and len(titles[amounts.index(hi)])<=90 and
                    len([m for m in NUMBER.finditer(large) if CURRENCY.match(large,
                         s.end() if (s:=SCALE.match(large,m.end())) else m.end())])==1):
                unit+=' · הסכום הגבוה יותר הוא עבור '+titles[amounts.index(hi)]
        return [dict(operation='gap',formula=f'{hi:,f} − {lo:,f} = {hi-lo:,f}',unit=unit)]
    return []


def register_calculation(query,statements):
    """Use completed counts and status dates only within identified register entries."""
    import source_passages as sp
    import paper_records as paper
    words=sp.vocabulary(query)
    records=[i for i,s in enumerate(statements) if s.get('basis')=='excerpt'
             and paper.REGISTER.match(s['text'])]
    if not records:
        return []
    if len(records)==2 and 'דרישות' in words and words & {'אחוז','אחוזים','שיעור','שברים'}:
        pairs={}
        for n in records:
            key=paper.REGISTER.match(statements[n]['text'])[1]
            if (n+1>=len(statements) or statements[n+1].get('basis')!='excerpt' or
                    not n or statements[n-1].get('basis')!='decision' or
                    'מספר בקשה '+key not in statements[n-1]['text'] or key in pairs):
                return []
            counts=re.findall(r'הושלמו (\d+) מתוך (\d+) דרישות',statements[n+1]['text'])
            if len(counts)!=1:
                return []
            a,b=map(int,counts[0])
            if not 0<=a<=b or not b:
                return []
            pairs[key]=(a,b)
        return [dict(operation='share_percent',formula=f'{a} ÷ {b} × 100 ≈ {100*a/b:.1f}%',unit='בקשה '+k)
                for k,(a,b) in sorted(pairs.items(),key=lambda item:-item[1][0]/item[1][1])]
    if len(records)==1 and {'ימים','מכתב'}<=words:
        key=paper.REGISTER.match(statements[records[0]]['text'])[1]
        events=' '.join(s['text'] for s in statements if s.get('basis')=='excerpt')
        hearing=re.findall(r'דיון והחלטה (\d\d/\d\d/\d{4})',events)
        letter=re.findall(r'הפקת מכתב החלטת ועדה · (\d\d/\d\d/\d{4})',events)
        if (len(hearing)!=1 or len(letter)!=1 or not any(s.get('basis')=='decision'
                and s['text'].startswith(hearing[0].replace('/','.')+' · ')
                and 'מספר בקשה '+key in s['text'] for s in statements)):
            return []
        try:
            a,b=(date(*map(int,v.split('/')[::-1])) for v in (hearing[0],letter[0]))
        except ValueError:
            return []
        if a<b:
            return [dict(operation='gap',formula=f'{letter[0]} − {hearing[0]} = {(b-a).days}',unit='ימים')]
    return []


def reading(query,statements,*,same_page):
    """Compute only from the statements that survive citation validation."""
    if len(statements)==1 and (votes:=vote_reading(query,statements[0]['text'])):
        return votes
    if vote_question(query) and (qty:=quantity_change(query,statements)):
        return qty
    if len(statements)==1 and (ratio:=count_ratio(query,statements[0]['text'])):
        return ratio
    if len(statements)>1 and (result:=register_calculation(query,statements)):
        return result
    if len(statements)>1 and (result:=budget_comparison(query,statements)):
        return result
    if len(statements)==2 and {s.get('basis') for s in statements}=={'sheet','statistic'}:
        import source_passages as sp
        words=sp.vocabulary(query)
        if 'אוכלוסייה' in words and words & {'הפרש','פער','בכמה'}:
            table=next(s['text'] for s in statements if s.get('basis')=='statistic')
            sheet=next(s['text'] for s in statements if s.get('basis')=='sheet')
            pop=re.fullmatch(r"סה['״]{1,2}כ אוכלוסייה · ([^·]+) · ([\d,]+) \(100%\) · \d\d/\d\d/\d{4}",table)
            estimate=re.search(r' · אוכלוסייה (?:בסוף|בתחילת) [^·]+ · ([\d,]+(?:\.\d+)?)$',sheet)
            if pop and estimate and sheet.startswith(pop[1]+' · ') and (
                    sp.query_months(query)==sp.query_months(sheet)|sp.query_months(table)):
                x,y=sorted((Decimal(t.replace(',','')) for t in [estimate[1],pop[2]]),reverse=True)
                return [dict(operation='estimate_gap',formula=f'{x:,f} − {y:,f} ≈ {round(x-y):,}',unit='תושבים')]
    return (tender_periods(query,statements) or calendar_reading(query,statements,same_page=same_page)
            or remaining(query,statements) or unit_budgets(query,statements) or capacity_month(query,statements)
            or (page_reading(query,statements) if same_page else
                permit_areas(query,statements) or shared_funding(query,statements)))


def interval_gaps(query, lines):
    """Align two time intervals with a second series in the same stated order."""
    import source_passages as sp
    if len(lines)!=2:
        return []
    first,second=lines
    terms=sp.vocabulary(query)
    times=re.findall(CLOCK,first)
    if (len(times)!=4 or re.search(CLOCK,second) or not re.search(r'\b(?:באות[םן]|בהתאמה)\b',second)
            or not terms.intersection({'פער','הפרש','הבדל','יותר'})):
        return []
    times=[t.zfill(5) for t in times]
    if times!=sorted(set(times)):
        return []
    # Only a paired count in the same units. Avoid crossing dates, route
    # numbers, or a third value with no unambiguous column assignment.
    second=re.sub(r'\bו[־ ]?(?=\d|(?:'+'|'.join(COUNTS)+r')\b)','ו ',second)
    pair=re.search(f'({COUNT}) ו ({COUNT}) ([א-ת]+(?:ות|ים))' + r'\b',second)
    if not pair or pair[3] not in terms or len(re.findall(COUNT,second))!=2 or len(amounts(second))>2:
        return []
    first=re.sub(r'\bו(?=(?:'+'|'.join(COUNTS)+r')\b)','',first)
    matches=list(re.finditer(f'({COUNT}) {pair[3]}' + r'\b',first))
    spans=list(re.finditer(CLOCK,first))
    if (len(matches)!=2 or not matches[0].end()<spans[0].start()<spans[1].start()
            <matches[1].start()<spans[2].start()):
        return []
    ranked=[]
    for i,match in enumerate(matches):
        a,b=sorted((cardinal(match[1]),cardinal(pair[i+1])),reverse=True)
        label=f'{pair[3]} · {times[2*i]}–{times[2*i+1]}'
        ranked.append((a-b,dict(operation='gap',formula=f'{a} − {b} = {a-b}',unit=label)))
    return [item for _,item in sorted(ranked,key=lambda pair:-pair[0])]


def unit_budgets(query,statements):
    """Divide each allocation by the corresponding capacity in the same comparison."""
    import source_passages as sp
    terms=sp.vocabulary(query)
    if (len(statements)!=1 or not terms.intersection({'לכל','ליחידה','חלק','לחלק'})
            or not terms.intersection({'יחס','לפני','אחרי','תקציב'})):
        return []
    text=statements[0]['text']
    span=r'(?<!\w)מ[־ ]?(\d+(?:[,.]\d+)?)\s+ל[־ ]?(\d+(?:[,.]\d+)?)\s+([א-ת]+)'
    pairs=list(re.finditer(span,text))
    if len(pairs)!=2 or re.search(r'[.;](?!\d)',text[pairs[0].end():pairs[1].start()]):
        return []
    if SCALE.fullmatch(pairs[0][3]):
        pairs.reverse()
    count,budget=pairs
    if (count[3] not in terms or not count[3].endswith(('ים','ות'))
            or not SCALE.fullmatch(budget[3]) or not CURRENCY.match(text,budget.end())
            or not all(count[n].replace(',','').isdigit() for n in (1,2))):
        return []
    out=[]
    for i,op in enumerate(('unit_before','unit_after'),1):
        units=int(count[i].replace(',',''))
        price=Decimal(budget[i].replace(',',''))
        unit=scale(text,[budget[1],budget[2]])
        if not 0<units<10**8 or not 0<price<10**9 or unit not in ('אלף','מיליון','מיליארד'):
            return []
        total=price*{'אלף':1000,'מיליון':1000000,'מיליארד':1000000000}[unit]
        if total!=int(total):
            return []
        value=total/units
        rounded=round(value,2)
        display=f'{rounded:,.2f}'.rstrip('0').rstrip('.')
        sign='=' if rounded*units==total else '≈'
        out.append(dict(operation=op,formula=f'{total:,.0f} ÷ {units:,} {sign} {display}',unit='₪'))
    return out


def remaining(query, statements):
    """A single printed completed-out-of-total count. Never infer a missing category."""
    import source_passages as sp
    if not sp.vocabulary(query).intersection({'נשארו','נותרו','נותר','נשאר','יתרה'}):
        return []
    pairs=set()
    for item in statements:
        pairs.update(re.findall(r'\b(?:הושלמו|בוצעו|טופלו|נענו)\s+(\d{1,6}) מתוך (\d{1,6})\s+'
                                r'([א-ת]+(?:ים|ות))\b',item['text']))
    if len(pairs)!=1:
        return []
    done,total,label=pairs.pop()
    if label not in sp.vocabulary(query) or int(done)>int(total):
        return []
    return [dict(operation='remaining',formula=f'{total} − {done} = {int(total)-int(done)}',unit=label)]


def repeated_count(query, lines):
    """Only multiply a group count with an explicit per-group count."""
    import source_passages as sp
    terms = sp.vocabulary(query)
    if not terms & {'יחד','ביחד','סך','סכום','בסך'}:
        return []
    pattern = (f'({COUNT}) ([א-ת]+(?:ים|ות)),? (?:ב|ל)?כל אח[דת] (?:מה[םן] )?'
               f'({COUNT}) ([א-ת]+(?:ים|ות))')
    pairs = set(re.findall(pattern,'\n'.join(lines)))
    if len(pairs)!=1:
        return []
    count,entity,n,unit=pairs.pop()
    if entity not in terms or unit not in terms:
        return []
    x,y=cardinal(count),cardinal(n)
    return [dict(operation='product',formula=f'{x} × {y} = {x*y}',unit=unit)]


def interval_end(query, lines):
    """Apply one response period to a stated time before the quoted cutoff."""
    starts=re.findall(CLOCK,query)
    if len(starts)!=1:
        return []
    matches=[]
    for line in lines:
        limits=re.findall(CLOCK,line)
        elapsed=re.findall(r'\b(?:בתוך|תוך) ('+COUNT+r') שעות\b',line)
        if limits and elapsed:
            if (len(limits)!=1 or len(elapsed)!=1 or
                    not re.search(r'\bעד\s*'+re.escape(limits[0]),line)):
                return []
            matches.append((limits[0],cardinal(elapsed[0])))
    if len(matches)!=1:
        return []
    def minute(t):
        h,m=t.split(':')
        return int(h)*60+int(m)
    cutoff,hours=matches[0]
    start=minute(starts[0])
    h,m=divmod(start+hours*60,60)
    if start>=minute(cutoff) or not hours or h>=24:
        return []
    return [dict(operation='end_time',formula=f'{starts[0]} + {hours}:00 = {h:02d}:{m:02d}')]


def equal_years(query, lines):
    """The displayed allocation and the question must both specify an equal annual split."""
    import source_passages as sp
    if (not {'שווה','שנה'}<=sp.vocabulary(query)
            or not any(re.search(r'\bשווה בין (?:ה)?שנים\b',s) for s in lines)
            or any(re.search(r'\b(?:לא|אינה|אין)\b[^.!?]{0,22}\bשווה\b',s) for s in lines)):
        return []
    # Use only the headline amount on a finance card, never the values
    # of the individual annual commitments below it.
    head=lines[0]
    years=re.findall(r'\b((?:19|20)\d\d)[–־-]((?:19|20)\d\d)\b',head)
    price=amounts(head)
    if len(years)!=1 or len(price)!=1 or not stated_amounts(head,price):
        return []
    size=int(years[0][1])-int(years[0][0])+1
    amount=Decimal(price[0].replace(',',''))
    if not 2<=size<=10 or amount<=0:
        return []
    unit=scale(head, price)
    if unit is None:
        return []
    value=amount/size
    if round(value,3)!=value:
        return []
    return [dict(operation='annual_split',formula=f'{price[0]} ÷ {size} = {value:,f}',
                 unit=(unit+' ₪ לשנה').strip())]


def scale(text, values):
    """Only perform arithmetic in one scale, including when the unit is implicit."""
    units = set()
    for m in NUMBER.finditer(text):
        if m[0] not in values:
            continue
        tail = text[m.end():]
        unit = SCALE.match(tail)
        word = re.match(r'\s+ב?([א-ת]+)\b', tail)
        if word and word[1] in MONTHS and m[0].isdigit() and 1<=int(m[0])<=31:
            units.add('יום '+str(MONTHS[word[1]]))
        elif unit:
            units.add('אלף' if unit[1].startswith('אל') else
                      'מיליון' if unit[1].startswith('מיליו') else 'מיליארד')
        else:
            units.add('%' if tail.lstrip().startswith('%') else '')
    if len(units)==1:
        return units.pop()
    # In a contiguous range a single trailing scale can qualify both ends.
    # Never carry a unit across an intervening word or another occurrence.
    if len(values)==2 and '' in units and len(units)==2:
        selected=[m for m in NUMBER.finditer(text) if m[0] in values]
        if len(selected)==2:
            a,b=selected
            if (re.search(r'(?<!\w)מ[־ ]?$',text[:a.start()])
                    and re.fullmatch(r'\s+ל[־ ]?',text[a.end():b.start()])
                    and SCALE.match(text,b.end())):
                return (units-{''}).pop()


def amounts(text):
    text = re.sub(r'https?://\S+|(?<!\d)0\d(?:[- ]?\d){7,9}(?!\d)', ' ', text)
    return [m[0] for m in NUMBER.finditer(text)
            if len(m[0]) <= 14 and not re.fullmatch(r'(?:19|20)\d{2}|0\d+', m[0])
            and not re.search(r'(?:\d,|[−–-]\s*)$', text[max(0,m.start()-5):m.start()])
            and not (text[m.start()-1:m.start()] == '(' and text[m.end():m.end()+1] == ')')
            and not re.match(r'\s*[-–]\s*\d',text[m.end():])]


def request(text, props, *, single=False):
    numbers = list(dict.fromkeys(amounts(text)))
    if not 2 <= len(numbers) <= 48:
        return ''
    operands = dict(type='array', minItems=0 if single else 2, maxItems=3,
                    items=dict(type='string', enum=numbers))
    if single:
        # A single decision asks for an operation before selecting its operands.
        props.update(operation=dict(type='string',enum=['none', *OPERATIONS]),values=operands)
        skip = 'choose operation none and values []'
    else:
        props['arithmetic'] = dict(type='array', maxItems=2, items=dict(type='object',
            properties=dict(operation=dict(type='string', enum=list(OPERATIONS)), values=operands),
            required=['operation', 'values'], additionalProperties=False))
        skip = 'set arithmetic to []'
    return (' בשאלה על מספר היחידות שנוספו, שינוי בכמות או פער ימים יש להחזיר את שני המספרים בפעולת gap. '
            'לשיעור השינוי באחוזים יש לבחור change_percent עם הערך הקודם ואז החדש. '
            f'For simple lookups, totals already printed, names, contacts and addresses, {skip}. '
            'Never add a total to its subtotal. Only for a requested calculation, choose comparable '
            'quantities printed in the selected lines. Use gap for absolute difference (including percentage '
            'points), sum to add, share_percent for part then total, change_percent for initial then final. '
            'Do not combine budgets of different scales, identifiers or unrelated groups. For a requested '
            'gap in days only use days of the same month and year.')


def selected(reply):
    if 'operation' in reply:
        return [] if reply['operation']=='none' else [dict(operation=reply['operation'],values=reply.get('values'))]
    return reply.get('arithmetic', [])


def stated_amounts(text, args):
    """Convert scales only when every appearance explicitly states the same currency."""
    money={}
    for m in NUMBER.finditer(text):
        if m[0] not in args:
            continue
        tail=text[m.end():]
        multiplier=SCALE.match(tail)
        if not CURRENCY.match(tail[multiplier.end() if multiplier else 0:]):
            return
        value=Decimal(m[0].replace(',',''))
        if multiplier:
            unit=multiplier[1]
            value*=1000 if unit.startswith('אל') else 1000000 if unit.startswith('מיליו') else 1000000000
        if money.setdefault(m[0],value)!=value:
            return
    if len(money)==len(args):
        return [money[key] for key in args]


def contrasted_amounts(line):
    """Two scaled amounts explicitly compared in a single statement."""
    amounts = []
    for m in NUMBER.finditer(line):
        scale_word = SCALE.match(line,m.end())
        if scale_word:
            amounts.append((m,scale_word))
    if len(amounts)==2:
        (first,s1),(second,s2) = amounts
        if (s1[1]==s2[1] and re.search(r'\bלעומת\s*$',line[s1.end():second.start()])
                and (CURRENCY.match(line,s1.end()) or CURRENCY.match(line,s2.end()))):
            return [first[0],second[0]]


def count_replaced(query, line, values):
    """A named quantity followed by a qualifier and a previous count."""
    import source_passages as sp
    if len(values)!=2:
        return False
    # Normalize an accidental doubled letter only when it restores the
    # complete printed unit. Never correct a number or infer a missing unit.
    units=sp.vocabulary(query)
    units.update(re.sub(r'([א-ת])\1',r'\1',w,count=1) for w in sp.tokens(query) if len(w)>=5)
    for earlier,later in (values,values[::-1]):
        if not earlier.isdigit() or not later.isdigit():
            continue
        position=re.search(r'(?<!\d)'+later+r'\s+([א-ת]+(?:ים|ות))\b[^,.;]{1,64},\s*במקום\s+'
                           +earlier+r'(?=[.!?]|$)',line)
        if position and position[1] in units:
            return True
        # An explicitly bounded count, including potential capacity.
        # Both endpoints must belong to the one requested unit.
        if amounts(line)==[earlier,later] and int(earlier)<int(later):
            bound=re.search(r'(?<!\d)'+earlier+r'\s+([א-ת]+(?:ים|ות))\b[^.,;:\d]{0,32}'
                            r'(?:\bו?עד\s+|\bלהגיע ל[־ ]?)'+later+r'(?=[.!?]|$)',line)
            if bound and bound[1] in sp.vocabulary(query) and not SCALE.fullmatch(bound[1]):
                return True
    return False


def monthly_prices(lines):
    """Return a price breakdown only if it reconciles to a printed total."""
    prices=set()
    for line in lines:
        for m in NUMBER.finditer(line):
            money = CURRENCY.match(line,m.end())
            if money and re.match(r'\s+(?:[בל][א-ת]+\s+)?[בל]חודש\b',line[money.end():]):
                prices.add(m[0])
    values = {v:Decimal(v.replace(',','')) for v in prices}
    if not 3<=len(values)<=6 or min(values.values())<=0:
        return set(),None
    total=max(values,key=values.get)
    if sum(values.values())!=2*values[total]:
        return set(),None
    return prices-{total},total


def price_components(lines, args):
    """Prices at a common cadence whose full total is also quoted."""
    return bool(args) and set(args)<=monthly_prices(lines)[0]


def price_without(query, lines):
    """Subtract one explicitly excluded item from a verified monthly bundle."""
    import source_passages as sp
    omit=re.findall(r'\b(?:בלי|ללא|למעט|(?:[נאתי]וותר|מוותרים|ויתור) על)\s+(?:ה)?([א-ת]{3,})\b',query)
    if (len(omit)!=1 or not sp.vocabulary(query) & {'כמה','מחיר','עלות','תשלום','סכום'}
            or re.search(r'\b(?:לא|או|פעמיים|הנחה|הנחות)\b',query)):
        return []
    parts,total=monthly_prices(lines)
    if not parts:
        return []
    # In an itemised list, bind the noun to the price immediately
    # preceding it. Require a single complete list and no duplicate label.
    found=set()
    for line in lines:
        for sentence in re.split(r'(?<=[.!?])\s+',line):
            amounts=list(NUMBER.finditer(sentence))
            if len(amounts)!=len(parts) or {m[0] for m in amounts}!=parts:
                continue
            for i,m in enumerate(amounts):
                stop=amounts[i+1].start() if i+1<len(amounts) else len(sentence)
                if re.search(r'\b[לב]?ה?'+re.escape(omit[0])+r'\b',sentence[m.end():stop]):
                    found.add(m[0])
    if len(found)!=1:
        return []
    excluded=found.pop()
    return [dict(r,unit='₪ לחודש') for r in calculate(
        [dict(operation='gap',values=[total,excluded])],total+' '+excluded)]


def balance_check(fields, values=None):
    """Verify a printed balance from three other stated figures in one passage."""
    if values is not None and (not isinstance(values,list) or len(values) not in (2,3) or
                               not all(isinstance(v,str) for v in values)):
        return []
    matches=[]
    for first,rest in zip(fields,fields[1:]):
        if first.get('name')!=rest.get('name'):
            continue
        lines=first['text'],rest['text']
        amounts=[]
        for line in lines:
            amounts.append([(m[0],scale) for m in NUMBER.finditer(line)
                            if (scale:=SCALE.match(line,m.end()))])
        if (list(map(len,amounts))!=[1,3] or
                not all(CURRENCY.match(line,group[-1][1].end()) for line,group in zip(lines,amounts))):
            continue
        nums=amounts[0]+amounts[1]
        if len({n for n,_ in nums})!=4 or not set(values or ())<={n for n,_ in nums}:
            continue
        if {s[1] for _,s in nums}!={'אלף','מיליון'}:
            continue
        total,start,a,b=[Decimal(n.replace(',',''))*(1000 if s[1]=='מיליון' else 1) for n,s in nums]
        if min(total,start,a,b)<=0 or any(v!=int(v) for v in (total,start,a,b)):
            continue
        if start+b-a==total:
            a,b=b,a
        if start+a-b==total and total!=start:
            matches.append(dict(operation='balance',formula=f'{start:,.0f} + {a:,.0f} − {b:,.0f} = {total:,.0f}',
                                unit='אלפי ש״ח'))
    return matches if len(matches)==1 else []


def hourly_amount(query, lines):
    """Compute an explicit duration at one unambiguous quoted hourly rate."""
    durations = re.findall(r'(?<![\d.,:/\-])\b(\d{1,2}(?:\.\d+)?)\s+שעות\b|\b(שעתיים)\b',query)
    if len(durations)!=1:
        return []
    hours = Decimal(durations[0][0] or '2')
    rates=[]
    for line in lines:
        if not re.search(r'\bלשעה\b',line):
            continue
        prices=[m[0] for m in NUMBER.finditer(line) if CURRENCY.match(line,m.end())]
        if len(prices)!=1 or prices[0] not in amounts(line):
            return []
        rates.append(prices[0])
    if len(rates)!=1 or not 0<hours<=24:
        return []
    rate=rates[0]
    value=hours*Decimal(rate.replace(',',''))
    return [dict(operation='hourly',formula=f'{hours} × {rate} = {value:,f}',unit='₪')]


def calculate(items, text):
    if not isinstance(items, list) or len(items) > 2:
        return []
    given = set(amounts(text))
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        op, args = item.get('operation'), item.get('values')
        if (op not in OPERATIONS or not isinstance(args, list) or
                len(args) not in ((2, 3) if op == 'sum' else (2,)) or
                any(not isinstance(v, str) or v not in given for v in args) or len(set(args)) != len(args)):
            continue
        a, b, *rest = [Decimal(v.replace(',', '')) for v in args]
        left, right = args[:2]
        unit = scale(text, args)
        if unit is None and op=='gap' and (converted:=stated_amounts(text,args)):
            a,b=converted
            args=[f'{v:,f}' for v in converted]
            unit='₪'
        if unit is None or len({a,b,*rest}) != len(args):
            continue
        if unit.startswith('יום '):
            if op!='gap' or len(set(re.findall(r'\b(?:19|20)\d{2}\b',text)))>1:
                continue
            unit='ימים'
        if op == 'sum':
            # Never add a quoted currency to a count, e.g. beds and rent.
            currency={bool(CURRENCY.match(text,(SCALE.match(text,m.end()) or m).end()))
                      for m in NUMBER.finditer(text) if m[0] in args}
            if len(currency)>1:
                continue
            expression, result = ' + '.join(args), a+b+sum(rest)
        elif op == 'gap':
            expression, result = ' − '.join(args if a >= b else args[::-1]), abs(a-b)
        elif op == 'change_percent' and a:
            expression, result = f'({right} − {left}) ÷ {left} × 100', 100*(b-a)/a
        elif op == 'share_percent' and 0 < a < b:
            expression, result = f'{left} ÷ {right} × 100', 100*a/b
        else:
            continue
        value = round(result, 2) if op.endswith('percent') else result
        display = f'{value:,f}'
        if '.' in display:
            display = display.rstrip('0').rstrip('.')
        sign = ' = ' if value == result else ' ≈ '
        answer = dict(operation=op, formula=expression+sign+display+('%' if op.endswith('percent') else ''))
        if unit and not op.endswith('percent'):
            answer['unit'] = 'נקודות אחוז' if unit=='%' and op=='gap' else unit
        if not unit and op=='gap':
            labels = {label for x,label,y in replacements(text) if {x,y}==set(args)}
            if len(labels)==1:
                answer['unit'] = labels.pop()
        # Do not introduce extra interpretations of the same comparison.
        if answer not in out and (not out or op == out[0]['operation']):
            out.append(answer)
    return out


# Recognize a comparison only when the units agree. A subordinate count
# ("32 flats in 3 buildings instead of 27 flats") is never an operand.
CHANGE = re.compile(r'(?<![\d.,/])(\d+(?:,\d{3})*(?:\.\d+)?)\s+([א-ת]{2,})'
                    r'\s+במקום\s+(\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|[./]\d)'
                    r'(?:\s+([א-ת]{2,}))?')


def replacements(text):
    for newer,unit,older,following in CHANGE.findall(text):
        if not unit.endswith(('ים','ות')):
            continue
        if following and following!=unit and (following.endswith(('ים','ות')) or
                                               following[0] not in 'במלוכש'):
            continue
        if SCALE.fullmatch(unit) or unit in MONTHS:
            continue
        yield older,unit,newer


def printed_change(text):
    """Supply the arithmetic of a single explicit replacement in the displayed line."""
    relations = set(replacements(text))
    if len(relations)!=1:
        return []
    a,_,b=relations.pop()
    op = [dict(operation='gap',values=[a,b])]
    return op if calculate(op,text) else []


def quantity_change(query,statements):
    """An explicit unit replacement in a question that also asks about a vote."""
    import source_passages as sp
    words=sp.vocabulary(query)
    if len(statements)!=1 or not words & {'פער','הפרש','נוספו','התווספו','הוסיפו'}:
        return []
    text=statements[0]['text']
    if not any(unit in words for _,unit,_ in replacements(text)):
        return []
    return calculate(printed_change(text),text)


def decision_operations(items, text):
    """Bind the selected operation to a relation in one decision.

    An earlier budget and an increment, or a grant and an amount per
    recipient, are not a pair of totals. Matching numeric scales alone
    cannot establish which role each number plays.
    """
    if not isinstance(items, list) or len(items) > 2:
        return []
    replacement = printed_change(text)
    for item in items:
        checked = calculate([item], text)
        if not checked:
            continue
        op = item['operation']
        if checked[0].get('unit') == 'ימים':
            return [item]
        if op not in ('gap','change_percent'):
            continue
        a, b = item['values']
        # A percentage change is directional. A gap is symmetric.
        pairs = [(a,b), (b,a)] if op == 'gap' else [(a,b)]
        for old,new in pairs:
            if replacement and replacement[0]['values']==[old,new]:
                return [item]
            if re.search(r'(?<!\w)מ[־ ]?'+re.escape(old)+
                         r'(?P<unit>\s*(?:'+SCALE.pattern+r')?\s*(?:ש[״"]ח|שקלים|₪|%)?)'
                         r'\s+ל[־ ]?'+re.escape(new)+r'(?P=unit)(?!\d|[.,/]\d)',text):
                return [item]
    return []


def subtotal(item,rows):
    """Reject mixing a subtotal with the total it funds or an unrelated document."""
    values=set(item['values'])
    if item.get('operation')=='sum' and any(r.kind=='pdf' and FUNDING_LINE.match(r.text) for r in rows):
        return True
    for row in rows:
        groups={}
        for m in NUMBER.finditer(row.text):
            amt=m[0]
            scale_word=SCALE.match(row.text[m.end():])
            if scale_word:
                groups.setdefault(scale_word[1],set()).add(amt)
        for amounts_in_group in groups.values():
            if 3<=len(amounts_in_group)<=8:
                numbers={v:Decimal(v.replace(',','')) for v in amounts_in_group}
                total=max(numbers,key=numbers.get)
                if sum(numbers.values())==numbers[total]*2 and (
                        (amounts_in_group-{total}) & values and (values-amounts_in_group or total in values)):
                    return True
    return False


def column_gap(query,rows):
    """Read two comparable displayed cells, excluding totals, dates and footnote numbers."""
    import source_passages as sp
    words=sp.vocabulary(query)
    if (len(rows)!=2 or rows[0].kind!=rows[1].kind or
            not words.intersection({'הפרש','פער','בכמה','שינוי'}) and
            not any((w[:i]+w[i+1]+w[i]+w[i+2:]) in ('שינוי','הפרש') for w in words
                    if len(w) in (4,5) for i in range(len(w)-1)) or
            'באחוזים' in words or 'שינוי' in words and 'שיעור' in words):
        return []
    a,b=rows
    if a.kind in ('sheet','statistic'):
        years=r'\b(?:19|20)\d{2}\b'
        requested=set(re.findall(years,query))
        if len(requested)>1 and not requested<=set(re.findall(years,a.text+' '+b.text)):
            return []
    left,right=(row.text.split(' · ') for row in rows)
    cells=[]
    if a.kind=='statistic' and a.doc==b.doc and len(left)==len(right)==4:
        if left[-1]!=right[-1] or left[0]!=right[0] and left[1]!=right[1]:
            return []
        percent=bool(words.intersection({'שיעור','אחוז','נקודות'}))
        for field in (left[2],right[2]):
            match=re.fullmatch(r'([\d,.]+)(%)?(?: \(([\d.]+)%\))?',field)
            if not match or percent and not (match[2] or match[3]) or not percent and match[2]:
                return []
            cells.append(match[3] if percent and match[3] else match[1])
    elif a.kind=='sheet' and a.doc==b.doc and len(left)==len(right) and left[0]==right[0]:
        # The same column across years or two columns in one worksheet.
        if a.heading!=b.heading and left[2:-1]!=right[2:-1]:
            return []
        parts=[re.fullmatch(r'([\d,.]+)(%| [א-ת]+)?',s[-1]) for s in (left,right)]
        if not all(parts) or parts[0][2]!=parts[1][2]:
            return []
        cells=[part[1] for part in parts]
    elif a.kind=='summary' and len(left)==len(right)==2:
        prices=[re.fullmatch(r'([\d,.]+) ((?:ש[״"]ח|₪) [א-ת ]+)',s[1]) for s in (left,right)]
        if not all(prices) or prices[0][2]!=prices[1][2]:
            return []
        cells=[p[1] for p in prices]
    op=dict(operation='gap',values=cells)
    return [op] if cells and calculate([op],a.text+' '+b.text) else []


def complete_column(query,city,rows,picked):
    """Recover a missing local category only when all the cells reconcile with the total."""
    import source_passages as sp
    if (len(picked)<3 or not all(r.kind=='statistic' and r.doc==picked[0].doc and
            r.heading==picked[0].heading for r in picked) or not sp.vocabulary(query)&sp.vocabulary(city)):
        return picked
    local=[]
    total=[]
    for r in rows:
        if r.kind!='statistic' or r.doc!=picked[0].doc or r.heading!=picked[0].heading:
            continue
        parts=r.text.split(' · ')
        if len(parts)!=4 or parts[1]!=city:
            continue
        m=re.fullmatch(r'([\d,]+) \(([\d.]+)%\)',parts[2])
        if not m:
            return picked
        (total if m[2]=='100' else local).append((r,int(m[1].replace(',','')),parts[3]))
    if (len(total)==1 and len(local)==len(picked) and
            len({d for r,n,d in total+local})==1 and sum(n for r,n,d in local)==total[0][1] and
            sum(r in picked for r,n,d in local)>=len(local)-1 and
            any(cardinal(n)==len(local) for n in re.findall(COUNT,query))):
        return [r for r,n,d in local]
    return picked


def ordered_statistics(rows, order):
    """Reorder only homogeneous cells of one dated column. Never invent omitted rows."""
    if order not in ('ascending','descending') or len(rows)<2:
        return rows
    column = None
    values = []
    for row in rows:
        if row.kind!='statistic':
            return rows
        fields = row.text.split(' · ')
        if len(fields)!=4:
            return rows
        label,scope,value,period = fields
        first = value.split()[0]
        key = row.doc,row.heading,scope,period,first.endswith('%')
        if column and key!=column or not re.fullmatch(r'-?\d+(?:,\d{3})*(?:\.\d+)?%?',first):
            return rows
        column=key
        values.append((Decimal(first.rstrip('%').replace(',','')),row))
    return [r for v,r in sorted(values,key=lambda p:p[0], reverse=order=='descending')]

# A stated surface area is a scenario input, not a lookup ID. Re-read it
# from the submitted question at the gateway, never from a model reply.
AREA = r'(?:מ[״"׳\']?ר|מטר(?:ים)?\s+רבוע(?:ים)?|m²|sqm)'
SURFACE = re.compile(r'(?<![\d.,/:\-−–])(\d{1,5}(?:\.\d{1,3})?)\s*'+AREA+r'(?!\w)',re.I)
RATE = re.compile(r'(?<![\d.,/:\-−–])(\d+(?:\.\d{1,4})?)\s*(?:₪|ש[״"]?ח)\s+לשנה\s+ל'+AREA+r'(?!\w)')


def area_comparison(query, lines, item):
    """Keep counts and areas in separate columns in a dated comparison."""
    import source_passages as sp
    if item.get('operation')!='gap' or not isinstance(item.get('values'),list):
        return []
    years = set(re.findall(r'(?<!\d)(?:19|20)\d\d(?!\d)',query))
    if len(years)!=2:
        return []
    rows={}
    for line in lines:
        year=years.intersection(re.findall(r'(?<!\d)\d{4}(?!\d)',line))
        if len(year)!=1:
            continue
        pair=re.search(r'(?<![\d/])(\d+) ([א-ת]+(?:ים|ות)) ב(כ?)[־ ]?(\d[\d,]*(?:\.\d+)?)\s*'+AREA+r'(?!\w)',line)
        if not pair:
            continue
        count,label,approx,area=pair.groups()
        if (label not in sp.vocabulary(query) or count not in item['values']
                or not {count,area}<=set(amounts(line)) or year.intersection(rows)):
            return []
        rows[year.pop()]=count,label,approx,area
    if len(rows)!=2 or len({row[1] for row in rows.values()})!=1:
        return []
    out=[]
    for i,unit in [(0,label),(3,'מ״ר')]:
        args=[row[i] for row in rows.values()]
        for answer in calculate([dict(operation='gap',values=args)], ' '.join(args)):
            if i==3 and any(row[2] for row in rows.values()):
                answer['formula']=answer['formula'].replace(' = ',' ≈ ')
            out.append(dict(answer,unit=unit))
    return out


def additional_areas(query, lines, item):
    """Sum only the measured increments, excluding the prior area of each use."""
    import source_passages as sp
    if item.get('operation') not in ('sum','gap') or not isinstance(item.get('values'),list):
        return []
    # Each clause must name one of the requested uses and include an
    # explicit area increment above a different, stated base.
    terms=sp.vocabulary(query)
    if not terms.intersection({'סכום','יחד','בסך','כולל','סך'}):
        return []
    parts={}
    seen=set()
    for line in lines:
        for clause in re.split(r'[,;]\s+',line):
            found=list(re.finditer(r'(?<![\d.,/])(\d[\d,]*(?:\.\d+)?)\s*(אלף\s*)?'+AREA+
                                   r'(?:\s+ל[א-ת]+)?\s+מעל\s+\d[\d,]*',clause))
            if not found:
                continue
            uses={w for w in re.findall(r'(?<!\w)ו?ל([א-ת]{3,})(?!\w)',clause) if w in terms}
            if len(found)!=1 or len(uses)!=1 or uses.intersection(parts):
                return []
            m=found[0]
            if m[1] not in amounts(clause):
                return []
            seen.update(amounts(clause))
            parts[uses.pop()]=Decimal(m[1].replace(',',''))*(1000 if m[2] else 1)
    if (not 2<=len(parts)<=3 or len(item['values'])!=len(parts)
            or any(not isinstance(v,str) or v not in seen for v in item['values'])):
        return []
    args=[f'{v:,f}' for v in parts.values()]
    return [dict(r,unit='מ״ר') for r in calculate([dict(operation='sum',values=args)],' '.join(args))]


def rental_rooms(question,example,rate):
    """Check which number of rooms belongs to the listing and which to the dormitory."""
    import source_passages as sp
    def rooms(text):
        return [cardinal(n) for n in re.findall('('+COUNT+r') חדרים\b',text)]
    named=rooms(question)
    return (len(named)==2 and 'מעונות' in sp.vocabulary(question.split('חדרים')[1])
            and rooms(example)==named[:1] and rooms(rate)==named[1:])


def observed_comparison(question,statements,extracts):
    """Amounts from dated summaries are comparable only in their stated roles."""
    import source_passages as sp
    terms=sp.vocabulary(question)
    measured=[s for s in statements if s.get('basis') in ('summary','statistic','sheet')]
    if (len(extracts)==len(measured)==3 and {'ילדים','ותיקים','אוכלוסייה','שינוי'}<=terms
            and len({s.get('source') for s in extracts})==1 and all(s['basis']=='statistic' for s in measured)):
        periods=sorted(sp.query_months(question))
        cells=[r['text'].split(' · ') for r in measured]
        if (len(periods)!=2 or not extracts[0].get('source') or any(len(row)!=4 for row in cells) or
                {r.get('as_of') for r in extracts}!={'%04d-%02d-01'%periods[0]} or
                {row[3] for row in cells}!={'01/%02d/%04d'%periods[1][::-1]} or
                len({row[1] for row in cells})!=1 or cells[0][1]=='ארצי'):
            return []
        changes=[]
        for old,new,label in [(r'ילדים עד גיל 18 \(לא כולל\)',r'ילדים עד 18','ילדים עד גיל 18'),
                              (r'מבוגרים',r'\**אזרחים ותיקים','מבוגרים בתמצית ואזרחים ותיקים בטבלה'),
                              (r'אוכלוסייה',r"סה['״]{1,2}כ אוכלוסייה",'כלל האוכלוסייה')]:
            a=[m[1] for r in extracts if (m:=re.fullmatch(old+r' ([\d,]+)(?: \([\d.]+%\))?',r['text']))]
            b=[m[1] for r in measured if (m:=re.fullmatch(new+r' · [^·]+ · ([\d,]+) \([\d.]+%\) · \d\d/\d\d/\d{4}',r['text']))]
            if len(a)!=1 or len(b)!=1:
                return []
            x,y=int(b[0].replace(',','')),int(a[0].replace(',',''))
            changes.append(dict(operation='period_change',formula=f'{x:,} − {y:,} = {x-y:,}',unit=label))
        return changes
    if len(extracts)==2 and 'מטרים' in terms and terms & {'קרוב','רחוק','הפרש','פער'}:
        fields=[s['text'].split(' · ') for s in extracts]
        if (len({s.get('source') for s in extracts})==1 and fields[0][:2]==fields[1][:2]
                and all(len(v)==3 and v[-1].startswith('מרחק ') for v in fields)):
            values=[re.search(r' (\d+(?:\.\d+)?) מטר$',v[2]) for v in fields]
            if all(values):
                x,y=sorted((Decimal(m[1]) for m in values),reverse=True)
                return [dict(operation='straight_line',formula=f'{x:,f} − {y:,f} = {x-y:,f}',unit='מטרים')]
    if len(extracts)!=1 or len(measured)!=1:
        return []
    printed=extracts[0]['text']
    other=measured[0]['text']
    if 'מפקד' in terms and terms & {'פער','הפרש','בכמה'} and measured[0]['basis']=='sheet':
        pop=re.fullmatch(r'אוכלוסייה בקירוב (\d+)',printed)
        cell=re.search(r' · אוכלוסייה (?:בסוף|בתחילת) [^·]+ · ([\d,]+(?:\.\d+)?)$',other)
        if pop and cell:
            x,y=sorted([Decimal(pop[1]),Decimal(cell[1].replace(',',''))],reverse=True)
            return [dict(operation='population_gap',formula=f'{x:,f} − {y:,f} ≈ {round(x-y):,}',unit='תושבים')]
    offers=re.findall(r'(\d+(?:,\d{3})*)\s*(?:ש[״"]ח|₪)',printed)
    if len(offers)!=1 or not re.search(r'שכירו?ת|מחיר מבוקש',printed):
        return []
    price=Decimal(offers[0].replace(',',''))
    median='חציון' in printed and 'חציון' in terms
    if measured[0]['basis']=='statistic' and median and terms & {'יחס','אחוז','שיעור'}:
        wage=re.fullmatch(r'[^·]*שכר ממוצע לשכיר לחודש[^·]* · [^·]+ · ([\d,]+) · \d{4}',other)
        if wage:
            op=dict(operation='share_percent',values=[offers[0],wage[1]])
            results=[dict(v,operation='rent_share') for v in calculate([op],offers[0]+' '+wage[1])]
            choices=[(abs(price/Decimal(wage[1].replace(',',''))-1/Decimal(n)),word)
                     for n,word in ((2,'חצי'),(3,'שליש'),(4,'רבע')) if results and word in terms]
            if len(choices)>1 and sorted(choices)[0][0]!=sorted(choices)[1][0]:
                results[0]['unit']='הקרוב ביותר מבין האפשרויות הוא '+min(choices)[1]
            return results
    rate=re.search(r' · (\d+(?:,\d{3})*)\s*(?:ש[״"]ח|₪) לחודש לדייר$',other)
    if measured[0]['basis']!='summary' or not rate:
        return []
    cost=Decimal(rate[1].replace(',',''))
    if median and terms & {'הפרש','פער','בכמה'}:
        x,y=sorted([price,cost],reverse=True)
        return [dict(operation='rent_gap',formula=f'{x:,f} − {y:,f} = {x-y:,f}',unit='₪')]
    if (not median and 'מחיר מבוקש' in printed and terms & {'בשווה','שווה'}
            and rental_rooms(question,printed,other)):
        share=re.findall(r'בין ('+COUNT+r') (?:אנשים|דיירים|שותפים)\b',question)
        if len(share)==1 and 1<cardinal(share[0])<=10:
            n=cardinal(share[0])
            if price%n==0:
                x,y=sorted([price/n,cost],reverse=True)
                return [dict(operation='rent_split',formula=f'{price:,f} ÷ {n} = {price/n:,f}',unit='₪'),
                        dict(operation='gap',formula=f'{x:,f} − {y:,f} = {x-y:,f}',unit='₪ לחודש לדייר')]
    return []


def annual_amounts(question, lines):
    """Only multiply a single stated area by explicit annual per-area rates."""
    areas = SURFACE.findall(question)
    if len(areas)!=1 or Decimal(areas[0])<=0:
        return []
    rates = []
    for text in lines:
        if not (found:=RATE.findall(text)):
            continue
        if len(found)!=1 or found[0] not in amounts(text):
            return []
        rates.append((found[0],text))
    if len(rates) not in (1,2):
        return []
    # The only differences allowed between compared tariffs are the year
    # and the rate itself. Never substitute another class or zone.
    if len(rates)==2:
        comparable = {re.sub(r'\b(?:19|20)\d{2}\b','', RATE.sub('',s)) for _,s in rates}
        if len(comparable)!=1:
            return []
    area = areas[0]
    out=[]
    totals=[]
    for rate,s in sorted(rates,key=lambda p:p[1]):
        years=re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)',s)
        unit='₪ לשנה לפני הנחות'
        if len(years)==1:
            unit+=' · '+years[0]
        value=Decimal(rate)*Decimal(area)
        totals.append(value)
        out.append(dict(operation='annual',formula=f'{area} × {rate} = {value:,f}',unit=unit))
    if len(totals)==2:
        a,b=sorted(totals)
        out.append(dict(operation='gap',formula=f'{b:,f} − {a:,f} = {b-a:,f}',unit='₪ לשנה'))
    return out
