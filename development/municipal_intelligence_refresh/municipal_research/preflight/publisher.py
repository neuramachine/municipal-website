"""Operator-only enrichment from archived publisher HTML. No network or worker access."""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.parse import urldefrag,urljoin,urlsplit
from ..contracts import digest,encode,require
from ..qualification import load_catalogue,save_catalogue


def clean(text,limit):
    text=' '.join(text.split())
    if re.search(r'(?i)://|www\.|/Users/|[\x00-\x1f\u202a-\u202e\u2066-\u2069\ufffd]',text):
        return ''
    return text if len(text)<=limit else text[:limit-1]+'…'


def printed_date(value,local_format):
    for fmt in ('%Y-%m-%d',local_format):
        try:
            return datetime.strptime(value,fmt).date().isoformat()
        except ValueError:
            pass


class Listing(HTMLParser):
    """Keep direct anchors and column labels, never body paragraphs, snippets or scripts."""
    def __init__(self,raw,url):
        super().__init__()
        self.base=url
        self.title=''
        self.links=[]
        self.tables=[]
        self.row=self.cell=self.link=None
        self.heading=False
        self.feed(raw.decode('utf-8'))
        self.close()

    def handle_starttag(self,tag,attrs):
        attr=dict(attrs)
        if tag=='base' and attr.get('href'):
            self.base=urljoin(self.base,attr['href'])
        elif tag=='title':
            self.heading=True
        elif tag=='table':
            self.tables.append([])
        elif tag=='tr' and self.tables:
            self.row=[]
            self.tables[-1].append(self.row)
        elif tag in ('th','td') and self.row is not None:
            self.cell=[tag,'']
            self.row.append(self.cell)
        elif tag=='a' and attr.get('href'):
            self.link=[attr['href'],'',self.row]
            self.links.append(self.link)

    def handle_endtag(self,tag):
        if tag=='title':self.heading=False
        if tag=='a':self.link=None
        if tag in ('td','th','tr','table'):self.cell=None
        if tag in ('tr','table'):self.row=None

    def handle_data(self,data):
        if self.heading:self.title+=data
        if self.link is not None:self.link[1]+=data
        if self.cell is not None:self.cell[1]+=data

    def hints(self,target,local_format):
        title=' '.join(self.title.split())
        for index,(href,label,row) in enumerate(self.links):
            if urldefrag(urljoin(self.base,href)).url!=target:
                continue
            info={}
            # Use the first column of the linked publisher record, or the
            # referring page title. A listing is never a PDF heading.
            if row and len(row)>1 and row[0][0]=='td':
                record=clean(row[0][1],112)
                if record and record!=clean(label,72):
                    info['row_label']=record
            for key,text in (('title',clean(title,112)),('label',clean(label,72))):
                if text:
                    info[key]=text
            dates=[]
            for table in self.tables:
                if not table or not all(tag=='th' for tag,_ in table[0]):
                    continue
                for cells in table[1:]:
                    if not cells or len(cells)!=len(table[0]):
                        continue
                    if cells is not row and (row is not None or not title or
                            ' '.join(cells[0][1].split())!=title):
                        continue
                    for (_,head),(_,text) in zip(table[0],cells):
                        stamp=printed_date(text.strip(),local_format)
                        header=clean(head,48)
                        if stamp and header and len(head.strip())<=48:
                            dates.append(dict(column=header,date=stamp))
            if dates and len(dates)<=3 and len({x['column'] for x in dates})==len(dates):
                info['dates']=dates
            if info:
                yield index,info


def enrich(root,snap,crawl,responses,city,local_format):
    """Use only original PDF and listing captures with the same publisher and exact link."""
    cache=load_catalogue(root,snap)
    options=defaultdict(list)
    captures={}
    for h,url,final,parent,path,checksum,base in crawl.execute("""
        select f.sha256,f.url,f.final_url,p.url,p.path,p.sha256,p.final_url
        from frontier f join discoveries d on d.city=f.city and d.url=f.url
        join frontier p on p.city=d.city and p.url=d.parent
        where f.city=? and f.media='application/pdf' and p.media='text/html'
          and p.path is not null and p.sha256 is not null order by f.url,p.url""",(city,)):
        if h not in cache:
            continue
        publisher=snap['objects'][h]['publisher']
        if not all(u and urlsplit(u).scheme in ('http','https') and urlsplit(u).hostname==publisher
                   for u in (url,final,parent,base)):
            continue
        source=Path(path)
        if not source.is_relative_to(responses) or source.resolve()!=source:
            continue
        key=(base,checksum)
        if key not in captures:
            raw=source.read_bytes()
            require(sha256(raw).hexdigest()==checksum,'Publisher capture changed')
            try:
                captures[key]=Listing(raw,base)
            except UnicodeDecodeError:
                captures[key]=None
        if captures[key]:
            for ordinal,info in captures[key].hints(url,local_format):
                proof=dict(capture=checksum,anchor=ordinal,url=digest(url),parent=digest(parent))
                options[h].append((info,proof))
    receipts={}
    for h,items in options.items():
        # Prefer more complete original metadata. No topic, search term or pilot ranking.
        info,proof=min(items,key=lambda pair:(-len(pair[0]),encode(pair)))
        receipts[h]=dict(proof,listing=info)
        cache[h].update(listing=info,listing_digest=digest(receipts[h]))
    return save_catalogue(root,snap,cache),receipts
