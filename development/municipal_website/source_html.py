"""Read source HTML as content blocks, retaining each link and contact row."""
from html.parser import HTMLParser
import re
from textwrap import wrap
from urllib.parse import unquote, urljoin


def compact(text):
    return ' '.join(text.split())


def readable_url(href):
    # Decode only complete UTF-8 sequences. Keep escaped ASCII delimiters such
    # as %2F and %26 intact, so the destination and query parameters cannot change.
    continuation = r'%[89ABab][0-9A-Fa-f]'
    sequence = r'(?:%[CDcd][0-9A-Fa-f]' + continuation + r'|%[Ee][0-9A-Fa-f](?:' + continuation + r'){2}|%[Ff][0-4](?:' + continuation + r'){3})+'
    return re.sub(sequence, lambda match: unquote(match[0]), href)


def email(encoded):
    """Decode the public address that Cloudflare's browser script displays."""
    try:
        data = bytes.fromhex(encoded)
        return bytes(value ^ data[0] for value in data[1:]).decode('utf-8')
    except (ValueError, IndexError, UnicodeError):
        return ''


class Node:
    def __init__(self, tag='', attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()

    def text(self, base):
        if self.tag in {'script', 'style', 'nav', 'footer', 'header', 'svg', 'noscript', 'button'}:
            return ''
        address = email(self.attrs.get('data-cfemail', ''))
        if address:
            return address
        body = compact(' '.join(child.text(base) if isinstance(child, Node) else child
                                for child in self.children))
        if self.tag == 'a':
            href = self.attrs.get('href', '')
            if '/cdn-cgi/l/email-protection#' in href:
                return email(href.split('#', 1)[1]) or body
            if href and not href.startswith(('#', 'javascript:')):
                href = urljoin(base, href)
                if href.startswith(('https://', 'http://', 'mailto:', 'tel:')) and href != body:
                    body += ' (' + readable_url(href) + ')'
        return body


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = Node()
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, text):
        self.stack[-1].children.append(text)


def read(html, *, origin="", clean=False, catalog_fields=False, excerpt_title=''):
    document = Document()
    document.feed(html)
    if clean:
        # Optional for refreshes only. Leave the signed edition's extraction unchanged.
        for node in document.root.walk():
            attrs=node.attrs
            classes=set((attrs.get('class') or '').lower().split())
            if (node.tag in {'aside','template','form'} or 'hidden' in attrs
                    or attrs.get('role') in {'navigation','banner','contentinfo','search'}
                    or classes & {'breadcrumb','breadcrumbs','site-menu','menu','share-buttons','print-button',
                                  'page-footer','last-updated','last-modified','current-time','site-clock'}):
                node.children.clear()
    nodes = list(document.root.walk())
    canonical = next((node.attrs.get('href', '') for node in nodes
                      if node.tag == 'link' and 'canonical' in node.attrs.get('rel', '').split()), '')
    canonical = canonical or next((node.attrs.get('content', '') for node in nodes
                                    if node.tag == 'meta' and node.attrs.get('property') == 'og:url'), '')
    base = next((node.attrs.get('href', '') for node in nodes if node.tag == 'base'), '') or canonical
    if origin:
        base=urljoin(origin,base) if base else origin
    root = next((node for node in nodes if node.tag == 'main' or node.attrs.get('role') == 'main'), None)
    root = root or next((node for node in nodes if node.tag == 'article'), None)
    if root is None and clean:
        root=next((n for n in nodes if n.attrs.get('id') in ('content','main-content')
                   and (not catalog_fields or n.tag not in ('h1','h2','a'))),None)
        if root is None and catalog_fields:
            bodies=[n for n in nodes if {'page-content-body','entry-content','article-body'} &
                    set((n.attrs.get('class') or '').split())]
            if len(bodies)==1:
                root=bodies[0]
        if root is None and catalog_fields and excerpt_title:
            # Small signed HTML excerpts can consist solely of a heading,
            # the publisher's paragraph(s) and the origin URL.
            tags=[n for n in nodes if n.tag not in ('','html','head','body','meta','title')]
            if (len(tags)>=2 and tags[0].tag=='h1' and tags[0].text(base)==compact(excerpt_title)
                    and all(n.tag=='p' for n in tags[1:])):
                root=Node('div')
                root.children=[p for p in tags[1:] if not re.search(r'https?://',p.text(base))]
    if root is None:
        # Without a content boundary, keep the already admitted indexed text.
        # Guessing from the whole DOM would index navigation as source evidence.
        return None
    blocks = []

    def collect(node):
        if node.tag in {'script', 'style', 'nav', 'footer', 'header', 'svg', 'noscript', 'button'}:
            return
        if node.tag == 'table':
            rows = []
            for row in node.walk():
                if row.tag == 'tr':
                    cells = [child.text(base) for child in row.children
                             if isinstance(child, Node) and child.tag in {'th', 'td'}]
                    if cells:
                        rows.append(cells)
            headers = rows[0] if rows and any(child.tag == 'th' for child in node.walk()) else []
            for row in rows[1:] if headers else rows:
                body = ' | '.join((headers[i] + ' = ' if i < len(headers) and headers[i] else '') + value
                                  for i, value in enumerate(row) if value)
                if body:
                    blocks.append((False, body))
            return
        children = [child for child in node.children if isinstance(child, Node)]
        structural = {'div', 'p', 'li', 'ul', 'ol', 'table', 'section', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
        body = node.text(base)
        # Compact contact cards often use nested divs instead of table rows.
        # Preserve the small container rather than detaching a name from its
        # role, telephone and email. Do not collapse headings or actual tables.
        card = node.tag in {'div', 'section'} and len(body) <= 600 and not any(
            descendant.tag in {'p', 'table', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
            for descendant in node.walk())
        if card or node.tag in {'p', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'} or not any(child.tag in structural for child in children):
            if body:
                emphasized = compact(' '.join(child.text(base) for child in children if child.tag in {'b', 'strong'}))
                heading = bool(re.fullmatch(r'h[1-6]', node.tag)) or (len(body) < 100 and body == emphasized)
                blocks.append((heading, body))
            return
        for child in node.children:
            if isinstance(child, Node):
                collect(child)
            elif compact(child):
                blocks.append((False, compact(child)))

    collect(root)
    full = '\n'.join(body for _, body in blocks)
    if not full:
        return None
    blocks = [(heading, part) for heading, body in blocks
              for part in wrap(body, 1000, break_long_words=False, break_on_hyphens=False)]
    units, heading = [], ''
    for i, (is_heading, body) in enumerate(blocks):
        if is_heading:
            heading = body
            continue
        parts = [heading, body] if heading else [body]
        units.append('\n'.join(parts))
        for next_heading, following in blocks[i + 1:]:
            if next_heading or sum(map(len, parts)) + len(following) > 1000:
                break
            parts.append(following)
        units.append('\n'.join(parts))
    if len(full) <= 1300:
        units.append(full)
    return {'text': full, 'units': list(dict.fromkeys(units)), 'canonical': canonical}
