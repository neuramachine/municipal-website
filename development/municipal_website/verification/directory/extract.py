"""Propose directory units only from selected official captures. Never publish on extraction."""
import json, sqlite3, hashlib, sys, re
from pathlib import Path
from zipfile import ZipFile
folder=Path(__file__).resolve().parent
sys.path.insert(0,str(folder.parents[1]))
from source_html import Document,Node
def read(file):
    return json.loads(file.read_bytes())
def save(name,data):
    with (folder/name).open('x') as out:json.dump(data,out,ensure_ascii=False,indent=2)
def main_node(blob):
    doc=Document()
    doc.feed(blob.decode('utf-8-sig'))
    root,=[n for n in doc.root.walk() if n.tag=='main' or n.attrs.get('role')=='main']
    return root

def units(root):
    def cls(node):return node.attrs.get('class','').split()
    for node in root.walk():
        if 'contact-man' in cls(node):
            fields={}
            for child in node.walk():
                for key in ('name','job'):
                    if 'contact-'+key in cls(child):fields[key]=child.text('')
                for icon in child.children:
                    if isinstance(icon,Node) and icon.tag=='em':
                        for key in ('mobile','phone','fax','envelope'):
                            if 'fa-'+key in cls(icon):
                                value=child.text('')
                                if value:fields['email' if key=='envelope' else key]=value
            yield 'card',node.text(''),fields
        if node.tag=='table' and 'phonesbook' in cls(node):
            header=[]
            for row in node.walk():
                if row.tag!='tr':continue
                cols=[c for c in row.children if isinstance(c,Node) and c.tag in ('th','td')]
                if not cols:continue
                if cols[0].tag=='th':
                    header=[{'שם':'name','תפקיד':'job','טלפון':'phone','נייד':'mobile','מייל':'email'}[c.text('')] for c in cols]
                else:
                    yield 'row',row.text(''),{k:c.text('') for k,c in zip(header,cols,strict=True) if c.text('')}

if __name__=='__main__':
    root=Path(sys.argv[1])
    pub=read(root/'publishers.json')
    reviewed=sqlite3.connect((root/'reviewed-search.sqlite3').as_uri()+'?mode=ro',uri=True)
    city=next(iter(read(root/'municipalities.json')['municipalities']))
    corpus=sqlite3.connect((root/'corpus.sqlite3').as_uri()+'?mode=ro',uri=True)
    additions=read(folder/'spans.json')
    packet={};proposed={}
    with ZipFile(root/'official-sources.zip') as z:
        for doc,item in read(folder/'pages.json').items():
            meta,sha=corpus.execute('select metadata_json,sha256 from documents where id=?',(doc,)).fetchone()
            assert json.loads(meta)['source_capture_type']=='official_web_page'
            blob=z.read(item['member'])
            assert hashlib.sha256(blob).hexdigest()==sha==item['sha']==pub[doc]['sha256']
            previous={q for q, in reviewed.execute('select quote from pointers where doc=? and sha=?',(doc,sha))}
            body=main_node(blob)
            full=body.text('')
            candidates=list(units(body))
            for rec in additions.get(doc,[]):
                candidates.append(('span',rec['quote'],rec['fields']))
            cursor=0
            for i,(kind,quote,fields) in enumerate(candidates,1):
                key=f'{doc}/{i}'
                start=full.index(quote,cursor if kind!='span' else 0)
                cursor=start+len(quote)
                if kind=='card' and start and not full[:start].strip().endswith('פרטי התקשרות'):
                    for node in body.walk():
                        if node.tag=='h2' and node.text('') and full[:start].rstrip().endswith(node.text('')):
                            fields['heading']=node.text('')
                            start-=len(fields['heading'])+1
                            quote=full[start:cursor]
                fields={k:v for k,v in fields.items() if v}
                assert all(v in quote for v in fields.values()),key
                packet[key]=dict(doc=doc,kind=kind,start=start,end=cursor)
                proposed[key]=dict(city=city,department=item['title'],page=1,sha=sha,**packet[key],
                        quote=quote,fields=fields,reused=sorted(v for v in previous if v in quote),
                        reason={'card':'Single contact card, icon-labelled fields and own heading if present.',
                                'row':'Single phonebook row under column headers.',
                                'span':'Explicit named service, contact or department block, boundaries reviewed in source.'}[kind])
                print(key,fields)
    save('locations.json',packet)
    save('initial.json',proposed)
