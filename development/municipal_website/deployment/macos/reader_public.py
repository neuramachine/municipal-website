"""Build public Reader links from the approved edition, never from free text in a URL."""

from html import escape
import json
from urllib.parse import urlencode


class ReaderPages:
    def __init__(self, resources, city, origin, page):
        self.home = origin + page
        names = json.loads(resources.get('/municipality-menu.json', b'{}')).get('municipalities', {})
        self.name = names.get(city, {}).get('name_he', '')
        data = json.loads(resources.get('/api/presentation', b'{}'))
        hebrew = data.get('hebrew_presentation', {}).get('records', {})
        corrections = data.get('item_source_passages', {}).get('presentation_corrections', {})
        comparisons = json.loads(resources.get('/api/resident-content', b'{}')).get('comparisons', {})
        conflicts = comparisons.get('conflicts', comparisons.get('warnings', []))
        self.records = {}
        for row in data.get('episodes', []):
            if row.get('municipality_id') != city or not row.get('is_protocol_decision'):
                continue
            key = row.get('id')
            if not key:
                continue
            text = hebrew.get(key, {})
            title = text.get('subject') or row.get('subject')
            correction = corrections.get('record:' + key, {})
            summary = correction.get('final_text_he') or text.get('summary') or row.get('summary')
            if key in conflicts:
                step = comparisons.get('steps', {}).get(key, {})
                title = step.get('title') or (title if step.get('warning') else 'נדרש בירור')
                summary = step.get('warning') or 'יש לבדוק את המקורות ואת ההחלטה שנמסרה למבקש.'
            if not title or not summary:
                continue
            url = self.home + '?' + urlencode(dict(municipality=city, view='records',
                                                   record=key, scope='record:' + key, event='record-' + key))
            self.records[key] = (row.get('date') or '', title, summary, url)
        urls = [self.home, *(r[3] for r in self.records.values())]
        self.sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
                        ''.join(f'<url><loc>{escape(url)}</loc></url>\n' for url in urls) +
                        '</urlset>\n').encode()
        self.robots = f'User-agent: *\nAllow: /\nSitemap: {origin}/sitemap.xml\n'.encode()

    def render(self, body, query):
        key = query.get('record', [''])[0]
        record = self.records.get(key)
        # Search, map and question URLs can carry an unrelated background vote.
        if (set(query) - {'municipality', 'view', 'record', 'scope', 'event', 'research', 'progress_preview'}
                or query.get('view', ['records']) != ['records']
                or query.get('scope', ['record:' + key]) != ['record:' + key]
                or query.get('event', ['record-' + key]) != ['record-' + key]):
            record = None
        brand = ' · '.join(filter(None, ('הרשות שלי', self.name)))
        if record:
            date, title, summary, url = record
            details = escape(' · '.join(filter(None, (brand, '.'.join(reversed(date.split('-')))))))
            extra = ''
        else:
            url = self.home
            title = 'החלטות, תקציבים ושירותים לתושבים'
            details = escape(brand)
            summary = 'מיזם עצמאי להנגשת מידע ציבורי. אפשר לעיין בהחלטות המתועדות במאגר, לקרוא סיכומים ולבדוק את מסמכי המקור.'
            recent = sorted(self.records.values(), key=lambda item: item[0], reverse=True)[:3]
            extra = '<ul>' + ''.join(f'<li><a href="{escape(link)}">{escape(subject)}</a></li>'
                                     for _, subject, _, link in recent) + '</ul>'
        full = escape(title + ' · ' + brand)
        short = summary
        if len(short) > 220:
            # Prefer a whole sentence when preview space is limited.
            stop = short.rfind('. ', 60, 220)
            short = short[:stop+1] if stop >= 0 else short[:219].rsplit(' ', 1)[0] + '…'
        short = escape(short)
        canonical = escape(url)
        kind = 'article' if record else 'website'
        head = (f'<title>{full}</title>\n'
                f'<meta name="description" content="{short}">\n'
                f'<link rel="canonical" href="{canonical}">\n'
                f'<meta property="og:url" content="{canonical}">\n'
                f'<meta property="og:type" content="{kind}">\n'
                f'<meta property="og:locale" content="he_IL">\n'
                f'<meta property="og:title" content="{full}">\n'
                f'<meta property="og:description" content="{short}">')
        intro = (f'<article class="r-initial"><small>{details}</small><h1>{escape(title)}</h1>'
                 f'<p>{escape(summary)}</p>{extra}</article>')
        # Never rewrite or append to the release's CSP-hashed startup script.
        start = body.index(b'<title>')
        end = body.index(b'</title>', start) + len(b'</title>')
        return (body[:start] + head.encode() + body[end:]).replace(b'<progress>', intro.encode() + b'<progress>', 1)
