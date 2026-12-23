"""Bind actions to reviewed passages and render inert archival copies for reading."""
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

# Publisher URLs are data, never HTML. Enable only independently captured
# targets with a successful media check and a safe redirect chain.
TARGET = re.compile(r'\((https://[^\s()]+)\)|(?<![\w./?=&%+-])([\w.+-]+@[\w.-]+\.[A-Za-z]{2,})(?![\w-])|\((tel:\+?[0-9-]{5,20})\)')
RETURN = "document.getElementById('return').onclick=()=>{if(history.length>1)history.back();else window.close()}"
POLICY = ("default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; "
          "img-src 'self'; style-src 'unsafe-inline'; script-src 'sha256-" +
          b64encode(sha256(RETURN.encode()).digest()).decode() + "'")


def checked_targets(records):
    targets = {}
    for url, receipt in records.items():
        chain = [url, *receipt['redirects']]
        for target in chain:
            parsed = urlsplit(target)
            if (parsed.scheme != 'https' or not parsed.hostname or parsed.netloc != urlsplit(url).hostname
                    or re.search(r'[\s\\\x00-\x1f\x7f]', target)):
                raise ValueError('Unverified action redirect')
        if (receipt['mime'] not in ('application/pdf', 'text/html')
                or not re.fullmatch('[a-f0-9]{64}', receipt['sha256'])
                or urlsplit(url).path.lower().endswith('.pdf') and receipt['mime'] != 'application/pdf'):
            raise ValueError('Invalid action destination receipt')
        targets[url] = receipt
    return targets


def actions(title, block, targets):
    for match in TARGET.finditer(block):
        href, email, tel = match.groups()
        if email or tel:
            yield match, dict(href='mailto:' + email if email else tel,
                              label='דוא״ל לכתובת ' + email if email else 'חיוג ' + tel[4:])
        elif href in targets:
            receipt = targets[href]
            # A short or generic anchor ("here") needs its publisher context.
            prefix = re.split(r'[?？!\n]',block[:match.start()])[-1].split(') ')[-1].strip()
            caption = receipt['title'] or (prefix if 10 <= len(prefix) <= 88 else title)
            if title not in caption:
                caption = title + ' · ' + caption
            kind = 'PDF' if receipt['mime'] == 'application/pdf' else urlsplit(href).hostname
            yield match, dict(href=href, label=f'פתיחה · {caption} ({kind})')


class ReaderSources:
    def __init__(self, resident, citations):
        self.resident = resident
        self.formats = {}
        self.pages = {}
        self.targets = checked_targets(json.loads(Path(__file__).with_name('action-destinations.json').read_bytes()))
        if not resident:
            return
        for doc, row in json.loads((resident/'publishers.json').read_bytes()).items():
            if row['sha256'] == citations.get(doc):
                self.formats[row['sha256']] = row['mime']
        path = resident/'official-web.json'
        if not path.is_file():
            return
        for page in json.loads(path.read_bytes())['pages']:
            digest = page['sha']
            if citations.get(page['doc']) != digest or not page.get('active'):
                continue
            raw = (resident/'web-copies'/(digest+'.txt')).read_bytes()
            if sha256(raw).hexdigest() != digest:
                raise ValueError('Changed reviewed text source')
            copy = ' '.join(raw.decode().split())
            blocks = {' '.join(b.split()): b for b in page['blocks'] if ' '.join(b.split()) in copy}
            self.pages[digest] = page['title'], blocks
            self.formats[digest] = 'text/plain'

    def for_quote(self, digest, quote):
        title, blocks = self.pages.get(digest, ('', {}))
        # The gateway derives actions from the exact reviewed block. It never
        # trusts link fields, generated wording or URLs from another result.
        block = blocks.get(' '.join(quote.split()), '')
        return [link for _, link in actions(title, block, self.targets)]

    def document(self, path, digest, raw):
        if sha256(raw).hexdigest() != digest:
            raise ValueError('Source fingerprint mismatch')
        title, blocks = self.pages.get(digest, ('עותק שמור', {}))
        content = raw.decode('utf-8-sig', errors='replace')
        # Move the capture header into the heading and source disclosure.
        origin = ''
        if blocks and content.startswith(title+'\n'):
            _, address, content = content.split('\n',2)
            origin = '<details><summary>כתובת העמוד שנשמר</summary><bdi>'+escape(address)+'</bdi></details>'
        hebrew = bool(re.search('[א-ת]', content))
        language = 'lang="he" dir="rtl"' if hebrew else 'lang="en" dir="ltr"'
        if self.formats.get(digest) == 'text/html':
            # The existing offline archive renderer only returns pixels.
            preview = path.replace('/corpus-source/', '/reader-source/')
            body = f'<img src="{preview}?page=1" alt="תצוגת העמוד השמור. אם אינה זמינה אפשר לפתוח את הקובץ המקורי">'
        else:
            enabled = {link['href']: link['label'] for block in blocks.values()
                       for _, link in actions(title, block, self.targets)}
            parts = []
            start = 0
            for match, link in actions(title, content, self.targets):
                if link['href'] not in enabled:
                    continue
                parts.append(escape(content[start:match.start()]))
                parts.append(f'<a target="_blank" rel="noopener noreferrer" href="{escape(link["href"])}">'
                             f'<bdi>{escape(enabled[link["href"]])}</bdi></a>')
                start = match.end()
            parts.append(escape(content[start:]))
            body = ''.join(parts)
        return f"""<!doctype html><html {language}><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>body{{margin:auto;max-width:44rem;color:#17233d;background:#fff;padding:1rem;
font:1.125rem/1.65 Arial,sans-serif;overflow-wrap:anywhere}}main{{white-space:pre-wrap;unicode-bidi:plaintext}}
h1{{font-size:1.35rem}}nav{{display:flex;gap:1rem;flex-wrap:wrap;align-items:center;border-bottom:1px solid #ccd5df}}
a,button{{color:#3930a1;font:inherit;padding-block:.55rem}}button{{background:white;border:1px solid;border-radius:.5rem;padding-inline:1rem}}
a:focus-visible,button:focus-visible{{outline:3px solid #1264be}}img{{max-width:100%}}main a{{display:inline-block;max-width:100%}}
</style><nav lang="he" dir="rtl"><button id="return">חזרה לקורא</button>
<a href="{escape(path)}{'&amp;' if '?' in path else '?'}raw=1" download>הורדת הקובץ המקורי</a><a href="/progress-timeline/">דף הבית</a></nav>
<h1 dir="auto">{escape(title)}</h1>{origin}<main>{body}</main><script>{RETURN}</script></html>""".encode()
