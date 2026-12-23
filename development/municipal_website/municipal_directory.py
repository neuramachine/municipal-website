"""Lookup of separately reviewed municipal directory entries. No generation."""
from hashlib import sha256
import json
from pathlib import Path
import re

from enrichment import check, digest
import source_html
import source_passages as sp


def words(value):
    return tuple(sp.tokens(re.sub(r"""(?<=[א-ת])["'׳״’](?=[א-ת])""", '', value)))


def unscoped(query, municipality):
    """Remove only a complete municipality phrase, never a single component."""
    tokens = list(words(query))
    city = words(municipality)
    if city:
        for i in (0, len(tokens)-len(city)):
            if i < 0:
                continue
            part = tokens[i:i+len(city)]
            if part and part[0] in (city[0], 'ב'+city[0]) and tuple(part[1:]) == city[1:]:
                del tokens[i:i+len(city)]
                break
    return tokens


# Query operators identify a requested field. All remaining content must
# resolve against one complete source identity. No fuzzy person-name matching.
FIELDS = {'phone':'טלפון טלפוני להתקשר טל', 'mobile':'נייד סלולרי פלאפון',
          'email':'מייל דואל אימייל', 'fax':'פקס', 'hours':'שעות',
          'postal':'דואר', 'location':'כתובת מיקום'}
CHANNELS = {word: key for key, labels in FIELDS.items() for word in labels.split()}
# The same channel may be requested with a conjugated verb.
for infinitive, channel in list(CHANNELS.items()):
    if infinitive.startswith('להת'):
        CHANNELS.update({'מ'+infinitive[2:]+ending:channel for ending in ('','ת','ים','ות')})
OPERATORS = set('מי מיהו מיהי מה מהו מהי למי ומי ומה הוא היא אפשר ניתן איך כיצד את של אל עם מספר שלו שלה שלהם '
                'פונים לפנות ליצור קשר פרטי התקשרות מכהן מכהנת משמש משמשת בתפקיד לגבי בבקשה רוצה לדעת '
                'שם שמו שמה אפשרי לקבל'.split())
ROLE = {'מועצת':'מועצה','אחראי':'ממונה','אחראית':'ממונה','הממונה':'ממונה','מנהלת':'מנהל',
        'מהנדסת':'מהנדס','גזברית':'גזבר','רכזת':'רכז','מזכירת':'מזכיר','מזכירה':'מזכיר',
        'דוברת':'דובר','מנכלית':'מנכל','גביה':'גבייה','בנייה':'בניה'}
ROLE_HEADS = set('ראש מנכל גזבר מנהל מהנדס ממונה רכז מזכיר דובר יועץ יועצת סגן סגנית מבקר מנהלת פקיד פקידת מפקח בודק'.split())
IGNORE = {'של','על','את','עם'}
AUTHORITY = {'מועצה','עירייה','רשות'}


def variants(token):
    yield token
    if len(token)>2 and token[0] in 'הבלכו':
        yield token[1:]
        if len(token)>3 and token[1]=='ה':
            yield token[2:]


def field_request(tokens):
    requested=set()
    rest=[]
    for word in tokens:
        kind=next((CHANNELS[v] for v in variants(word) if v in CHANNELS), None)
        if kind:
            requested.add(kind)
        elif word not in OPERATORS and word not in IGNORE and not {'איזה','איזו','אילו'}.intersection(variants(word)):
            rest.append(word)
    if rest[:1]==['לי'] and ('אפשר' in tokens or 'לקבל' in tokens):
        rest=rest[1:]
    if len(rest)>1 and rest[-1] in ('המקומית','מקומית') and set(variants(rest[-2])) & AUTHORITY:
        rest.pop()
    if 'email' in requested:
        rest=[w for w in rest if w not in ('לפניות','פניות')]
        requested.discard('location')
    if 'mobile' in requested and 'ונייד' not in tokens:
        requested.discard('phone')
    if 'קבלת' in rest and {'קהל','הקהל'} & set(rest):
        requested.add('hours')
        rest=[w for w in rest if w not in ('קבלת','קהל','הקהל','מתי','יש')]
    return requested,rest


def same_terms(asked, labels):
    """Consume each term once. Preserve extra identities, dates and negation."""
    labels=[w for w in labels if w not in IGNORE]
    if not labels or len(asked)!=len(labels):
        return False
    for a,b in zip(asked, labels):
        candidates=set(variants(b)) if b.startswith('ה') else {b}
        if not {ROLE.get(w,w) for w in variants(a)} & {ROLE.get(w,w) for w in candidates}:
            return False
    return True


def department_terms(terms):
    # Normalize the construct and definite forms only for department titles.
    # Preserve all qualifying words, including those in a person's name.
    if len(terms)>1 and {'מחלקה','מחלקת'}.intersection(variants(terms[0])):
        if 'מחלקה' in variants(terms[0]) and terms[1].startswith('ל') and len(terms[1])>2:
            return [terms[1][1:], *terms[2:]]
        return terms[1:]
    return terms


def role_keys(field):
    role=words(field)
    if role:
        yield role
        if len(role)>1 and role[-1] in ('מועצה','המועצה','העירייה') and role[0]!='ראש':
            yield role[:-1]


def identities(row):
    f=row['fields']
    name=words(f.get('name',''))
    if name:
        yield name
    department=words(row['department'])
    for title in (f.get('heading',''), f.get('job','')):
        for role in role_keys(title):
            yield role
            if name:
                yield name+role
                yield role+name
            yield role+department
            if len(role)>2 and role[1]=='מחלקת':
                yield role[:1]+role[2:]
            if department[:1] not in [('מחלקת',),('אגף',)]:
                yield role+('מחלקת',)+department
    if not name and (not f.get('job') or f.get('hours')):
        yield department
        yield ('מחלקת',)+department
        if len(department)>1 and department[0] in ('מחלקת','אגף'):
            yield department[1:]
        if len(department)>1 and department[0] in ('פניה','פנייה') and department[1].startswith('ל'):
            yield (department[1][1:],*department[2:])


def exact_identity(terms, key, row):
    # Prefix handling for job titles must never turn one name into another.
    name=words(row['fields'].get('name',''))
    if name:
        for i in range(len(key)-len(name)+1):
            if key[i:i+len(name)]==name:
                supplied=tuple(terms[i:i+len(name)])
                if supplied not in (name, ('ל'+name[0],*name[1:])):
                    return False
    return same_terms(terms,key)


def source_main(row,catalog):
    doc=row['doc']
    path,mime,current=catalog.source(doc)
    raw=path.read_bytes()
    check(mime=='text/html' and current==row['sha']==sha256(raw).hexdigest(),
              'Official directory source is stale')
    parser=source_html.Document()
    parser.feed(raw.decode('utf-8-sig'))
    main,=[n for n in parser.root.walk() if n.tag=='main' or n.attrs.get('role')=='main']
    return main


def checked(row,catalog):
    doc=row['doc']
    main=source_main(row,catalog)
    quote=main.text('')[row['start']:row['end']]
    check(quote==row['quote'] and all(v in quote for v in row['fields'].values()),
          'Directory evidence changed')
    return dict(ident=doc,title=catalog.rows[doc]['title'],body=quote,page=1,pages=[1],score=1.0)


def compatible_contact(question, proposed, source, municipality):
    """Constrain legacy model selections by what the resident actually wrote."""
    query=unscoped(question,municipality)
    person=words(proposed)
    def contains(seq, part):
        return any(tuple(seq[i:i+len(part)])==part for i in range(len(seq)-len(part)+1))
    if person and contains(query,person) and not contains(words(source),person):
        return False
    # Also protect names omitted by the model, including names outside the shortlist.
    _,terms=field_request(query)
    available={ROLE.get(w,w) for token in words(source) for w in variants(token)}
    return bool(terms) and all(any(ROLE.get(w,w) in available for w in variants(t)) for t in terms)


def referral(row, terms, catalog):
    """Refer a scoped subtopic only to its own published coordinator.
    Require a matching department, role heading and actual section heading.
    """
    heading=words(row['fields'].get('heading',''))
    if not heading or heading[0] not in ('רכז','רכזת','ממונה'):
        return False
    dept=words(row['department'])
    if not same_terms(dept,heading[1:-1]) or not set(variants(heading[-1])) & AUTHORITY:
        return False
    if terms and set(variants(terms[0])) & AUTHORITY:
        terms=terms[1:]
    if not same_terms(terms[:len(dept)],dept):
        return False
    if len(terms)==len(dept):
        return True
    # Hebrew construct plural and definite plural, e.g. בתי / הבתים.
    def stems(token):
        return {v[:-1] if v.endswith('ים') else v for v in variants(token)}
    main=source_main(row,catalog)
    # A public-service qualifier is valid only on a page that discusses
    # service to the public. The actual subtopic still needs its own heading.
    if (terms[-1]=='ציבור' and len(terms)>len(dept)+1
            and 'לציבור' in words(main.text(''))):
        terms=terms[:-1]
    for node in main.walk():
        if node.tag in ('strong','h2','h3','h4'):
            title=words(node.text(''))
            if len(title)==len(terms) and all(stems(a)&stems(b) for a,b in zip(terms,title)):
                return True
    return False


def distinct_matches(rows):
    # A secondary role heading may accompany the same employee and job on
    # a second page. Prefer the primary listing when both match. Never merge
    # separate offices, different names, channels or different restrictions.
    unique={}
    for row in rows:
        fields=row['fields']
        if not fields.get('name') or not fields.get('job'):
            key=row['id']
        else:
            key=(tuple(sorted((k,v) for k,v in fields.items() if k!='heading')),
                 tuple(row['restricted']))
        if key not in unique or ('heading' in unique[key]['fields'] and 'heading' not in fields):
            unique[key]=row
    return list(unique.values())


def render(row,requested):
    f=row['fields']
    bits=[f[k] for k in ('name','heading','job') if k in f]
    if not f.get('name'):
        bits.insert(0,row['department'])
    labels=dict(phone='טלפון',mobile='נייד',email='דוא״ל',fax='פקס',hours='שעות',postal='משלוח דואר',location='כתובת')
    for key in labels:
        if key not in requested:continue
        field='mobile' if key=='phone' and not f.get('phone') else key
        if not f.get(field) or field in row.get('restricted',[]):return None
        bits.append(labels[field]+' '+f[field])
    return ' · '.join(dict.fromkeys(bits))


class Directory:
    def __init__(self,root,city,catalog):
        self.entries=[]
        self.publications = {}
        self.municipality=''
        path=Path(__file__).with_name('data')/'municipal-directory.json'
        metadata=root/'municipalities.json'
        if not metadata.exists():return
        self.municipality=json.loads(metadata.read_bytes())['municipalities'].get(city,{}).get('name_he','')
        if not path.exists():return
        payload=json.loads(path.read_bytes())
        if not self.municipality or payload['city']!=city:return
        check(digest(payload['records'])==payload['digest'],'Directory receipt mismatch')
        publishers = root/'publishers.json'
        sources = json.loads(publishers.read_bytes()) if publishers.is_file() else {}
        for row in payload['records']:
            source=catalog.rows.get(row['doc'],{})
            check(row['review'] in ('confirmed','corrected') and row['page']==1 and row['city']==city,
                  'Unreviewed directory row')
            valid=(source.get('sha256')==row['sha'] and source.get('media_type')=='text/html'
                   and source.get('retrieval_status')=='native_text_indexed' and source.get('title')==row['department'])
            self.entries.append((row,list(identities(row)),valid))
            publication = sources.get(row['doc'], {})
            if valid and publication.get('sha256') == row['sha']:
                self.publications[row['doc']] = {sha256(url.encode()).hexdigest()
                                                 for url in publication.get('urls', ())}

    def lookup(self, query, catalog, *, page_title=''):
        """Return None for general retrieval, [] for an unsupported identity."""
        if not self.entries:
            return None
        tokens = unscoped(query, self.municipality)
        requested, terms = field_request(tokens)
        referring = bool(set(tokens) & {'פונים','לפנות'})
        contact = bool(requested or referring or set(tokens) & {'קשר','התקשרות'})
        who = bool(set(tokens) & {'מי','למי','מיהו','מיהי','מכהן','מכהנת','משמש','משמשת'})
        if not contact and terms[:1] in (['תפקיד'],['התפקיד'],['תפקידו'],['תפקידה']):
            who = True
            terms = terms[1:]
        if not terms:
            return None

        matches, departments = [], []
        for row, keys, valid in self.entries:
            dept = words(row['department'])
            department = (same_terms(terms,dept) or same_terms(terms,('מחלקת',)+dept)
                          or same_terms(department_terms(terms),department_terms(dept)))
            # A joint office heading may name several functions.
            for i,w in enumerate(dept):
                if i>=2 and w.startswith('ו') and same_terms(terms,dept[:i]):
                    department=True
            if valid and department and (contact or tokens==terms):
                departments.append(row)
            # A scheduling mailbox is not necessarily the department mailbox.
            fields = row['fields']
            if (fields.get('hours') and fields.get('job') and 'hours' not in requested
                    and not same_terms(terms,words(fields['job']))):
                continue
            if any(exact_identity(terms,key,row) for key in keys) or (
                    referring and valid and referral(row,terms,catalog)):
                if not valid:
                    return []
                matches.append(row)

        if not matches and not departments:
            # A contact channel can describe how to obtain a service. Keep
            # procedural questions, durations and street addresses in search.
            roles = {t for t in terms if any(ROLE.get(w,w) in ROLE_HEADS for w in variants(t))}
            channel = requested & {'phone','mobile','email','fax'}
            method = any(t.startswith('ב') and t[1:] in CHANNELS for t in tokens)
            if (channel and not method) or (roles and contact):
                # A named public service can publish its own contact line
                # without a matching person in the directory. Only the
                # selected page may supply it. Ambiguous entries still stop.
                if (page_title and not roles and channel and
                        any(set(variants(t)).intersection(sp.vocabulary(page_title)) for t in terms)):
                    return None
                return []
            if roles and who:
                # A bare "who" can ask about an action involving an official.
                # Only defer when there is a separate subject. Keep explicit
                # identities, title lookups and qualified staff requests closed.
                subject = {t for t in terms if t not in roles and t not in sp.QUESTION_WORDS
                           and not AUTHORITY.intersection(variants(t))}
                if ('מי' not in tokens or terms[0] in roles or len(subject)<2
                        or any(c.isdigit() for c in query)
                        or set(tokens) & {'לא','ללא','שם','שמו','שמה','מכהן','מכהנת','משמש','משמשת',
                                          'תפקיד','התפקיד','תפקידו','תפקידה'}
                        or any(subject.intersection(words(r['fields'].get('name','')))
                               for r,_,_ in self.entries)):
                    return []
            return None
        if not (who or contact or tokens==terms):
            return None

        if not requested and contact:
            requested = {'phone'}
        if matches:
            rows = distinct_matches(matches)
            answers = [render(r,requested) for r in rows]
            if (answers[0] and len(set(answers))==1
                    and (requested or rows[0]['fields'].get('name'))):
                return [dict(checked(rows[0],catalog),unit='official_contact',focus=answers[0])]
        else:
            rows = distinct_matches(departments)
            # A shared office channel is supported by the office entries themselves.
            # Never select a colleague, a private field or a scheduling mailbox.
            if len(requested)==1 and requested <= {'email','fax','phone'}:
                field, = requested
                def office_channel(row):
                    if row['fields'].get('hours'):
                        return False
                    job=words(row['fields'].get('job',''))
                    return field=='fax' or (job and ROLE.get(job[0],job[0]) in ('מנהל','מזכיר')
                                            and (same_terms(terms,job[1:]) or same_terms(
                                                department_terms(terms),department_terms(job[1:]))))
                office = [r for r in rows if office_channel(r)]
                values={r['fields'].get(field,'').casefold() for r in office}
                if (len({r['doc'] for r in office})==1 and len({r['fields'].get('job') for r in office})>=2
                        and len(values)==1 and '' not in values) and all(
                        field not in r.get('restricted',[]) for r in office):
                    hits=[checked(r,catalog) for r in office]
                    label={'email':'דוא״ל','fax':'פקס','phone':'טלפון'}[field]
                    return [dict(hits[0],unit='official_contact',
                                 focus=office[0]['department']+' · '+label+' '+office[0]['fields'][field])]
        # Never let a model select between coworkers or supply missing fields.
        return [dict(checked(row,catalog),unit='directory_result') for row in rows[:4]]
