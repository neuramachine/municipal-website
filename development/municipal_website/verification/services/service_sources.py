"""Offline inventory of approved municipal service captures. No form submissions."""
from pathlib import Path
import json
import sys
import sqlite3
from hashlib import sha256
from zipfile import ZipFile
from urllib.parse import urljoin, urlsplit
folder=Path(__file__).resolve().parent
site=folder.parents[1]
sys.path.insert(0,str(site))
from source_html import Document, Node, compact
from enrichment import check

def read(p):
    return json.loads(p.read_bytes())

def save(p,value):
    with p.open('x') as f:
        json.dump(value,f,ensure_ascii=False,indent=2)

def parse(raw):
    parser=Document()
    parser.feed(raw.decode('utf-8-sig'))
    main,=[n for n in parser.root.walk() if n.tag=='main' or n.attrs.get('role')=='main']
    return main


def inventory(root):
    """Only inspect selected HTML. Keep source order, even in unheaded or nested lists."""
    from source_html import read as structure
    publishers = read(root / 'publishers.json')
    directory = read(folder.parent / 'directory/pages.json')
    pending = read(folder / 'selection.json')
    pages = {}
    with sqlite3.connect((root/'corpus.sqlite3').as_uri()+'?mode=ro&immutable=1',uri=True) as db, \
            ZipFile(root/'official-sources.zip') as archive:
        for doc, expected in pending.items():
            city,member,sha,kind,status,metadata = db.execute(
                'select municipality,source_path,sha256,media_type,retrieval_status,metadata_json '
                'from documents where id=?',(doc,)).fetchone()
            meta = json.loads(metadata)
            pub = publishers[doc]
            check(meta['source_capture_type']=='official_web_page' and kind==pub['mime']=='text/html'
                  and member==doc+'.html' and status in ('native_text_indexed','image_only_needs_text'),doc)
            raw = archive.read(member)
            check(sha256(raw).hexdigest()==expected==sha==pub['sha256'],doc)
            main = parse(raw)
            links = []
            for node in main.walk():
                href = node.attrs.get('href') if node.tag=='a' else None
                if not href or href.startswith('#'):
                    continue
                target = urljoin(pub['urls'][0],href)
                if urlsplit(target).scheme in ('http','https'):
                    links.append(dict(label=node.text(''),href=href,target=target))
            blocks = structure(raw.decode('utf-8-sig'))
            pages[doc] = dict(city=city, status=status, member=member, sha=sha, title=meta['catalog_title'],
                              urls=pub['urls'], page=1, directory=doc in directory,
                              text=main.text(''), paragraphs=blocks['text'].splitlines() if blocks else [],
                              links=links)
    return pages


if __name__=='__main__':
    pages=inventory(Path(sys.argv[1]))
    save(folder/'inventory.json',pages)
    print(len(pages),'captures,',sum(bool(p['text']) for p in pages.values()),'with text')
