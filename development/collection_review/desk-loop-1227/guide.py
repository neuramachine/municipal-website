"""Add source-only line neighborhoods and independently checked original views to full v4."""
import json
from pathlib import Path
import variant as V
from variant import L,lean
D=Path(__file__).resolve().parent
raw=D/'navigation.json'
idx=L.read(raw);seal=L.digest(raw)
def select(p):
    entry=idx['docs'][p['bound']['sha']]
    pages=[p['excerpts'][str(i+1)]for i in range(len(p['excerpts']))]
    assert entry['text']==V.digest('\n'.join(pages))
    blocks={}
    for task,points in entry['addresses'].items():
        for page,n in points:
            size=pages[page-1].count('\n')+1
            assert 1<=n<=size and 1<=page<=len(pages)
            blocks.setdefault(task,[]).append([page,max(1,n-4),min(size,n+5)])
    # Only pre-open a learned layout warning near a likely heading/date or
    # a short OCR work whose title cannot be verified reliably from the OCR layer.
    likely={n for k in ('title','date') for n,_ in entry['addresses'].get(k,[])}
    chosen=[n for n in entry['layout'] if n in likely]
    ocr=p.get('scan',{}).get('pages',[])
    if ocr and len(pages)<=2 and set(ocr)&likely and not (p.get('date_warnings') or p.get('graphic_page')):
        chosen=list(ocr)
    assert len(chosen)<=2 and len(set(chosen))==len(chosen)
    return dict(index=seal,blocks=blocks,opening=chosen)
BRIEF="""Use concise evidence phrases. While requesting inspection preserve only observations at risk of leaving view. Do not repeat the whole record. Finish every assigned field."""
TITLE="""Read the lines just above AND below the likely heading. Copy the entire identifying block, including an adjoining subject, identifier, date, venue or qualifying continuation that belongs to the heading. Do not stop at the first line. Distinguish a separate dateline, running header and body. On OCR or broken print check the original and prefer its exact text."""
ROLE="""For proceedings give the speaker AND the message delivered to those present in this sitting. An attributed position recorded as grounds does not by itself establish delivery. A narrated briefing counts even if short."""
DATES="""Before submission check all substantive events, measurement periods, signatures and secondary subjects. Separate each independently dated action, including distinct approvals at a sitting. Cite both the action and date even across pages. Copy the smallest distinctive contiguous subject and the exact printed date including order, spaces and words. Do not truncate, normalize printed text, or omit secondary evidence for brevity."""
def modify(p,body):
    message,=body['input'];packet,*views=message['content'];data=json.loads(packet['text'])
    fmt=body['text']['format']
    if not lean.active(dict(p,compact_review=5),data):return body
    schema=lean.schema(fmt['schema'])
    if schema==fmt['schema']:return body
    extra=[BRIEF]
    if 'title'in data['required']:extra.append(TITLE)
    if 'role'in data['required']:extra.append(ROLE)
    if data['role']!='adjudicate':extra.append(DATES)
    if data['role']=='initial' and not data.get('draft') and not data.get('correction'):
        visible=data.get('results',{}).get('text',{})
        hints={k:[f't{n} lines {a}-{b}' for n,a,b in pts if visible.get(f't{n}')==p['excerpts'][str(n)]] for k,pts in p['navigation_trial']['blocks'].items()}
        hints={k:v for k,v in hints.items() if v}
        if hints:
            extra.append('Navigation highlights possible neighborhoods, never evidence. Inspect all contrary or additional material. Only cite supplied original keys.')
            packet=dict(packet,text=L.encode(dict(data,navigation=hints)))
    return dict(body,input=[dict(message,content=[packet,*views])],instructions='\n'.join([body['instructions'],*extra]),text=dict(body['text'],format=dict(fmt,schema=schema)))
