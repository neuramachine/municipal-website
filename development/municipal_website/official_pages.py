"""Official publisher pages remain a separate source from meeting decisions."""
from collections import defaultdict
from datetime import date
from hashlib import file_digest
import json
import unicodedata

from enrichment import check, digest, encode


def pages(db):
    """Collapse overlapping windows, retain all source page locations."""
    web = {}
    for doc,sha,title,details in db.execute("""SELECT d.id,d.sha,i.title,i.details
            FROM src.items i JOIN src.documents d ON d.id=json_extract(i.details,'$.doc')
            WHERE i.kind='source' AND json_extract(i.details,'$.web')=1
            AND json_extract(d.metadata,'$.source_capture_type')='official_web_page'"""):
        card = web.setdefault(doc,dict(id='web:'+doc,doc=doc,sha=sha,subject=title,question='',
                    topics=[],origin='official_web',facts=[],proof=[],gaps=[],rid=None,pages=set()))
        card['pages'].update(json.loads(details)['pages'])
    known = defaultdict(set)
    for title,details in db.execute("SELECT title,details FROM src.items WHERE kind='service-question'"):
        links = json.loads(details)['links']
        if len(links)==1 and title:
            known[links[0][0]].add(title)
    for doc,card in web.items():
        card['pages'] = sorted(card['pages'])
        card['revision'] = digest(card)
        yield card,known[doc]


def canonical(text,scope=()):
    # Keep every modifier, number, qualification and negation. Allow only
    # punctuation, whitespace and explicit municipality scope to differ.
    text = unicodedata.normalize('NFKC',text).casefold().strip(' \t\n?!.؟')
    words = text.split()
    for name in sorted(scope,key=len,reverse=True):
        parts = name.casefold().split()
        if not parts or len(parts) >= len(words):
            continue
        if words[-len(parts):] in (parts, ['ב'+parts[0], *parts[1:]]):
            del words[-len(parts):]
            break
    return ' '.join(words)


def add_pointers(db,records,web,city):
    """Admit reviewed, native-language excerpts only. A model suggestion is never a pointer."""
    if not records:
        return
    data = json.loads(records.read_bytes())
    check(data['city']==city,'wrong web edition')
    for row in data['records']:
        doc = row['doc']
        check(row['status'] in ('confirmed','corrected') and row['independent'] and
              row['reference'] and row['reason'] and date.fromisoformat(row['checked'])<=date.today(),
              'missing independent web review')
        check(doc in web and web[doc]['sha']==row['sha'] and row['page'] in web[doc]['pages'],
              'stale official page')
        quote = row['quote']
        check(quote and quote==' '.join(quote.split()) and len(quote)<=500,'invalid source excerpt')
        found = False
        for body,details in db.execute("""SELECT body,details FROM src.items WHERE kind='source'
                AND json_extract(details,'$.doc')=? AND json_extract(details,'$.web')=1""",(doc,)):
            if row['page'] in json.loads(details)['pages'] and quote in ' '.join(body.split()):
                found = True
                break
        check(found,'missing original website excerpt')
        for question in row['queries']:
            check(canonical(question),'empty question')
            db.execute('INSERT INTO pointers VALUES(?,?,?,?,?,?)',
                       (canonical(question),doc,row['sha'],row['page'],quote,encode(row)))


def lookup(pointers,query,scope,catalog):
    matches = pointers.get(canonical(query)) or pointers.get(canonical(query,scope))
    if not matches:
        return None
    if len({m[3] for m in matches})!=1:
        return []  # Conflicting authorities. Never resolve this through a weaker source.
    doc,sha,page,quote = matches[0]
    path,_,current = catalog.source(doc)
    with path.open('rb') as f:
        check(sha==current==file_digest(f,'sha256').hexdigest(),'changed official source')
    return [dict(ident=doc,title=catalog.rows[doc]['title'],body=quote,unit='official_excerpt',
                 page=page,pages=[page],score=1.0)]


def related(pointers,words):
    """Propose original excerpts for semantic selection, never automatic answers."""
    import evidence_selection as es
    seen = set()
    for question,entries in pointers.items():
        if len({entry[3] for entry in entries})!=1:
            continue
        # Match at least two content words and allow extra grammatical words.
        asked = es.terms(question)
        matched = es.overlap(asked,' '.join(words))
        if len(matched)<2 or 3*len(matched)<2*len(asked):
            continue
        for entry in entries:
            if entry not in seen:
                seen.add(entry)
                yield entry
