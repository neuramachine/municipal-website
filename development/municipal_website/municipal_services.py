"""Edition-bound municipal procedures. Select one reviewed section or show evidence only."""
from hashlib import sha256
import json
from pathlib import Path

from enrichment import check, digest
from municipal_directory import unscoped, variants
from source_html import Document

# Service-specific vocabulary belongs to the reviewed index. Keep time, quantity,
# negation, identity and status out of this small set of neutral question words.
NEUTRAL = set('מה איך כיצד לפי מהו מהי האם איזה אילו איזו את על של או עם זה אפשר ניתן אני רוצה לדעת בבקשה לגבי כדי עבור'.split())
STATUS = set('שלי לי כבר אושר אושרה אישרו אושרו התקבלה קיבלתי סטטוס מצב זכאות זכאי מגיע פתוח זמין עדיין היום עכשיו כרגע השבוע בוצע הושלם משכתי בוטלה'.split())


def checked(record, catalog):
    path, kind, expected = catalog.source(record['doc'])
    raw = path.read_bytes()
    check(kind=='text/html' and sha256(raw).hexdigest()==expected==record['sha'],
          'Changed service page')
    parser = Document()
    parser.feed(raw.decode('utf-8-sig'))
    main, = [n for n in parser.root.walk() if n.tag=='main' or n.attrs.get('role')=='main']
    body = main.text('')
    quote = body[record['start']:record['end']]
    check(quote and quote==record['quote'], 'Changed service passage')
    return quote


class Services:
    def __init__(self, city, catalog, municipality):
        self.municipality = municipality
        self.sections = []
        path = Path(__file__).with_name('data')/'municipal-services.json'
        if not municipality or not path.is_file():
            return
        data = json.loads(path.read_bytes())
        receipt = data.pop('digest')
        check(digest(data)==receipt, 'Changed service review receipt')
        if data['city']!=city:
            return
        for row in data['records']:
            source = catalog.rows.get(row['doc'], {})
            check(row['review'] in ('confirmed','corrected') and row['page']==1
                  and row['mode'] in ('source','direct') and bool(row['focus'])==(row['mode']=='direct')
                  and row['topic'] and (row['request'] or not row['focus']), 'Unreviewed procedure')
            valid = (source.get('sha256')==row['sha'] and source.get('media_type')=='text/html'
                     and source.get('retrieval_status')=='native_text_indexed'
                     and source.get('title')==row['title'])
            topic = [set(group.split()) for group in row['topic']]
            request = [set(group.split()) for group in row['request']]
            allowed = NEUTRAL.union(*topic, *request, row['context'].split())
            self.sections.append((row, valid, topic, request, allowed))

    def lookup(self, query, catalog):
        tokens = unscoped(query, self.municipality)
        # Only strip a preposition when the remainder occurs in this section's
        # index. In particular, never strip the ל from לא or lose an identifier.
        words = [{t} if t in STATUS or t in ('לא','ללא','כמה','מתי') else set(variants(t))
                 for t in tokens]
        terms = set().union(*words)
        complete, related = [], []
        for row, valid, topic, request, allowed in self.sections:
            if not all(group & terms for group in topic):
                continue
            intent = all(group & terms for group in request)
            if not intent and (len(topic)<2 or not STATUS.intersection(tokens)):
                continue
            related.append((row,valid))
            if intent and row['focus'] and all(word & allowed for word in words):
                complete.append((row,valid))
        if not related:
            return None  # No scoped procedure. Keep directory and general search available.
        direct = len(complete)==1
        # A single related procedure may be a topic match only. Never ask
        # ranking to settle competing answers, a live status or an identifier.
        topic_only = (not complete and len(related)==1 and related[0][0]['mode']=='direct'
                      and not STATUS.intersection(tokens) and not any(c.isdigit() for c in query))
        hits = []
        for row, valid in (complete or related)[:4]:
            if not valid:
                continue
            doc = row['doc']
            quote = checked(row,catalog)
            hits.append(dict(ident=doc, title=catalog.rows[doc]['title'], body=quote,
                             page=1, pages=[1], score=1.0,
                             unit='official_service' if direct else 'service_result',
                             **({'focus':row['focus']} if direct else {}),
                             **({'topic_only':True} if topic_only else {})))
        return hits
