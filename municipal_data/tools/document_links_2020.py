"""Literal public document/navigation pointers; no script or image execution.

These are acquisition routes, not document-type or publication-date labels.
Every emitted attribute is bound to its exact saved HTML start tag and bytes.
"""
import html
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from bs4 import UnicodeDammit
from collect_2020 import canonical, unresolved_template_reference

DOCUMENT_SUFFIXES = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx',
                     '.rtf', '.txt', '.csv', '.odt', '.ods'}
SKIP_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.tif', '.tiff',
                 '.svg', '.ico', '.css', '.js', '.woff', '.woff2', '.ttf',
                 '.mp3', '.mp4', '.avi', '.mov', '.wav', '.webm', '.zip'}
DOCUMENT_MIMES = {'application/pdf', 'application/msword', 'application/rtf',
    'application/vnd.ms-excel', 'application/vnd.ms-powerpoint', 'text/plain',
    'text/csv', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'application/vnd.openxmlformats-officedocument.presentationml.presentation',
    'application/vnd.oasis.opendocument.text', 'application/vnd.oasis.opendocument.spreadsheet'}
ACTION_KEYS = {'action', 'logout', 'delete', 'remove', 'unsubscribe', 'submit',
               'password', 'token', 'nonce', 'csrf', '__dopostback'}
ATTR = re.compile(r'''([^\s=<>/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?''')


def public_pointer(url):
    try:
        p = urlsplit(url)
        return (p.scheme in ('http', 'https') and bool(p.hostname)
                and not p.username and not p.password and len(url) <= 2200
                and PurePosixPath(unquote(p.path)).suffix.lower() not in SKIP_SUFFIXES
                and not unresolved_template_reference(url)
                and not any(k.lower() in ACTION_KEYS for k, _ in parse_qsl(p.query)))
    except ValueError:
        return False


def official(url, hosts):
    h = (urlsplit(url).hostname or '').lower()
    return any(h == x.lower() or h.endswith('.' + x.lower()) for x in hosts)


class LiteralHTML(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.text = text
        self.line_starts = [0] + [m.end() for m in re.finditer('\n', text)]
        self.events, self.bases, self.title_parts = [], [], []
        self.anchor = None
        self.in_title = False
        self.ignored = 0
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'template'):
            self.ignored += 1
        if self.ignored:
            return
        if tag == 'title':
            self.in_title = True
        values = dict(attrs)
        if tag == 'base' and values.get('href'):
            self.bases.append(values['href'])
        desired = {'a': ['href'], 'iframe': ['src'], 'embed': ['src'],
                   'object': ['data']}.get(tag, [])
        if tag not in ('img', 'source', 'video', 'audio', 'link'):
            desired = desired + ['data-href', 'data-url']
        raw_tag = self.get_starttag_text()
        line, col = self.getpos()
        char_offset = self.line_starts[line - 1] + col
        assert self.text[char_offset:char_offset + len(raw_tag)] == raw_tag
        # A second literal tokenizer binds decoded attribute values to the
        # original start tag. Ambiguous duplicate attributes are not followed.
        literals = {}
        for match in list(ATTR.finditer(raw_tag[1:-1]))[1:]:
            literals.setdefault(match[1].lower(), []).append(
                next((x for x in match.groups()[1:] if x is not None), ''))
        for attribute in desired:
            value = values.get(attribute)
            lit = literals.get(attribute, [])
            if not value or len(lit) != 1 or html.unescape(lit[0]) != value:
                continue
            event = {'tag': tag, 'attribute': attribute, 'literal_value': lit[0],
                'decoded_value': value, 'raw_start_tag': raw_tag,
                'source_character_offset': char_offset, 'label_parts': [],
                'declared_mime': values.get('type', '').lower().split(';')[0],
                'download_attribute': 'download' in values,
                'title_attribute': values.get('title', '')}
            self.events.append(event)
            if tag == 'a' and attribute == 'href':
                self.anchor = event

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'template') and self.ignored:
            self.ignored -= 1
        if tag == 'a':
            self.anchor = None
        if tag == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.ignored:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self.anchor is not None:
            self.anchor['label_parts'].append(data)


def extract(raw, page_url, hosts):
    decoded = UnicodeDammit(raw, is_html=True)
    text, encoding = decoded.unicode_markup, decoded.original_encoding
    if text is None or decoded.contains_replacement_characters:
        raise ValueError('HTML decoding requires review; no links followed')
    # Preserve exact bytes, including a UTF-8 BOM where present.
    proof_encoding = 'utf-8-sig' if raw.startswith(b'\xef\xbb\xbf') and encoding == 'utf-8' else encoding
    if text.encode(proof_encoding) != raw:
        raise ValueError('HTML decoding is not byte-reversible; no links followed')
    parsed = LiteralHTML(text)
    base = urljoin(page_url, parsed.bases[0]) if parsed.bases else page_url
    links = []
    for ordinal, event in enumerate(parsed.events, 1):
        value = event['decoded_value'].strip()
        if not value or value.startswith('#'):
            continue
        target = urljoin(base, value)
        if not public_pointer(target):
            continue
        suffix = PurePosixPath(unquote(urlsplit(target).path)).suffix.lower()
        if suffix in SKIP_SUFFIXES:
            continue
        reason = ('document_suffix' if suffix in DOCUMENT_SUFFIXES else
                  'download_attribute' if event['download_attribute'] else
                  'declared_document_mime' if event['declared_mime'] in DOCUMENT_MIMES else None)
        if reason:
            kind = 'file' if official(target, hosts) else 'attachment_external'
        elif event['tag'] == 'a' and event['attribute'] == 'href' and official(target, hosts):
            kind, reason = 'page', 'same_authority_navigation'
        else:
            continue
        offset = len(text[:event['source_character_offset']].encode(proof_encoding))
        tag_bytes = event['raw_start_tag'].encode(encoding)
        assert raw[offset:offset + len(tag_bytes)] == tag_bytes
        label = ' '.join(' '.join(event.pop('label_parts')).split())
        links.append(dict(event, ordinal=ordinal, resolved_url=target,
            canonical_url=canonical(target), route_kind=kind, route_reason=reason,
            publisher_link_text=label or event['title_attribute'], source_byte_offset=offset,
            source_tag_bytes=len(tag_bytes)))
    return {'encoding': encoding, 'base_url': base,
            'page_title': ' '.join(' '.join(parsed.title_parts).split()), 'items': links}
