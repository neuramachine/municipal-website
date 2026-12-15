"""Structural evidence from an approved publisher capture, shared by intake and serving."""
import re

from source_html import Document, Node

TITLE = 'שם המכרז'
PUBLISHED = 'מועד פרסום המכרז'
CLOSING = 'מועד סיום המכרז'
NUMBER = re.compile(r'(?<![\d/])([0-9]{1,4})\s*[/\\–-]\s*((?:19|20)?[0-9]{2})(?![\d/])')


def identifiers(text):
    # A short year is retained as printed. It does not authorize a century inference.
    return list(dict.fromkeys(f'{int(n)}/{y}' for n,y in NUMBER.findall(text)))


def parse(raw):
    parser = Document()
    parser.feed(raw.decode('utf-8-sig'))
    nodes = list(parser.root.walk())
    mains = [n for n in nodes if n.tag=='main' or n.attrs.get('role')=='main']
    headings = [n.text('') for n in nodes if n.tag=='h1']
    if len(mains)!=1:
        return headings, '', [], []
    main, = mains
    rows, blocks = [], []
    for node in main.walk():
        if node.tag=='table':
            headers = []
            for tr in node.walk():
                if tr.tag!='tr':
                    continue
                cells = [n for n in tr.children if isinstance(n,Node) and n.tag in ('td','th')]
                values = [c.text('') for c in cells]
                if cells and all(c.tag=='th' for c in cells):
                    headers = values
                elif {TITLE,PUBLISHED,CLOSING} <= set(headers) and len(headers)==len(values):
                    links = [n.attrs['href'] for n in tr.walk() if n.tag=='a' and 'href' in n.attrs]
                    rows.append(dict(cells=dict(zip(headers,values)),links=links,quote=tr.text('')))
                elif tr.text(''):
                    blocks.append(tr.text(''))
        if node.tag in ('p','li','h2','h3') and node.text(''):
            blocks.append(node.text(''))
    return headings, main.text(''), rows, list(dict.fromkeys(blocks))
