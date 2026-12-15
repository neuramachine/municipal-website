"""Offline inventory only. No candidate from this step is authorized for direct answers."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlsplit
from zipfile import ZipFile

folder = Path(__file__).resolve().parent
site = folder.parents[1]
sys.path.insert(0,str(site))
from tender_pages import parse, identifiers, TITLE, PUBLISHED, CLOSING

def read(path):
    return json.loads(path.read_bytes())

def save(path, value):
    with path.open('x') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2)

CANCEL = r'(?<![א-ת])(?:מבוטל|בוטל|ביטול המכרז)(?![א-ת])'
EXTEND = r'הארכ[הת]|הוארך|נדחה|דחיית'
CHANGE = r'מתוק[נן]|תיקון|שינוי מועד|עדכון מועד'
CONTACT = r'[\w.-]+@[\w.-]+|0\d[- ]?\d[- ]?\d{6,7}'
DATE = r'\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?'
RULES = dict(clarification=r'שאלות (?:ה)?הבהר|שאלות הבהר|שאלות להבהר',
             meeting=r'סיו[ררי]+ (?:ה?קבלנים|ה?מציעים)|מפגש (?:ה?קבלנים|ה?מציעים)',
             submission=r'תיבת (?:ה)?מכרזים|הגשת (?:מסמכי|הצעות|המכרז)|להגיש (?:את )?(?:הצעות|ההצעות|ההצעה)',
             price=r'עלות (?:רכישת )?(?:מסמכי )?ה?מכרז|רכישת (?:מסמכי )?המכרז.*₪',
             contact=CONTACT, cancellation=CANCEL, extension=EXTEND, amendment=CHANGE)

def propose(title, cells, blocks):
    fields={'title':title}
    if len(nums:=identifiers(title))==1:
        fields['number']=nums[0]
    for key, label in [('published',PUBLISHED),('closing',CLOSING)]:
        if cells.get(label):
            fields[key]=cells[label]
    for key,pattern in [('cancellation',CANCEL),('extension',EXTEND),('amendment',CHANGE)]:
        if re.search(pattern,title):
            fields[key]=title
    candidates={}
    for block in blocks:
        for key,pattern in RULES.items():
            if not re.search(pattern,block):
                continue
            candidates.setdefault(key,[]).append(block)
            if key=='price':
                match=re.fullmatch(r'עלות רכישת המכרז\s*:\s*[0-9.,]+\s*₪',block)
                if match:
                    fields[key]=block
            if key in ('meeting','clarification','contact','submission') and len(block)<=450:
                if key=='clarification':
                    found=re.search(r'(?:הגשת )?שאלות (?:ה)?הבהרה[^>]{0,40}?עד[^>]{0,30}?'+DATE+r'(?:\s+(?:עד )?(?:ה?שעה|בשעה)\s*\d\d?:\d\d)?',block)
                    if found:
                        fields.setdefault(key,found[0])
                elif key=='meeting' and re.search(DATE,block) and '>>' not in block:
                    fields.setdefault(key,re.split(r' שאלות הבהרה',block)[0])
                elif key=='submission' and re.search(r'תיבת ה?מכרזים|במשרדה|להגיש את ההצעות',block):
                    fields.setdefault(key,block)
                elif key=='contact' and '>>' not in block:
                    fields.setdefault(key,block)
    return fields,candidates


def build(root):
    city,=read(root/'municipalities.json')['municipalities']
    publishers=read(root/'publishers.json')
    db=sqlite3.connect((root/'corpus.sqlite3').as_uri()+'?mode=ro',uri=True)
    inventory={}
    with ZipFile(root/'official-sources.zip') as archive:
        for doc,member,sha,state,meta in db.execute("""SELECT id,source_path,sha256,retrieval_status,metadata_json
            FROM documents WHERE media_type='text/html' AND json_extract(metadata_json,'$.source_capture_type')='official_web_page' ORDER BY id"""):
            title=json.loads(meta)['catalog_title']
            urls=publishers[doc]['urls']
            if 'מכרז' not in title and not any('/bids/' in urlsplit(u).path for u in urls):
                continue
            assert state=='native_text_indexed' and sha==publishers[doc]['sha256']
            raw=archive.read(member)
            assert sha256(raw).hexdigest()==sha
            heads,main,rows,blocks=parse(raw)
            entry=dict(sha=sha,urls=urls,page=1,member=member,city=city,catalog=title,headings=heads,rows=rows)
            inventory[doc]=entry
            if len(rows)>1:
                entry['layout']='listing'
            elif not rows:
                entry['layout']='order' if any('/order/' in u for u in urls) else 'landing' if title=='מכרזים' else 'notice'
            else:
                entry['layout']='detail'
            if entry['layout'] in ('detail','notice'):
                cells=rows[0]['cells'] if rows else {}
                t=cells.get(TITLE,title)
                fields,candidates=propose(t,cells,blocks)
                entry.update(fields=fields,candidates=candidates,
                             description=main.removeprefix(' '.join(cells)).strip().removeprefix(rows[0]['quote'] if rows else '').strip(),
                             reason='Heading/value pairs from the same publication row. Paragraph spans are proposals only. Number from title only.',
                             review='validation_not_run')
    return inventory

if __name__=='__main__':
    data=build(Path(sys.argv[1]))
    save(folder/'initial.json',data)
    print(len(data),Counter(r['layout'] for r in data.values()))
