"""For over-budget text or multi-scan investigations, use the Desk's existing concise investigation instructions with all evidence, checks, limits and page tools, plus a specialist reminder for serial lookups."""
import guide,json
from variant import L,G,lean,AS
from pathlib import Path
from unittest.mock import patch
OTHERS=[Path(guide.__file__)]
def select(p):
    rec=guide.select(p)
    # This path does not open any additional views speculatively.
    return dict(rec,opening=[])
def configure():
    normal=G.body
    def body(s,stage,data,*args,**kwargs):
        if (s.p.get('navigation_trial')or{}).get('name')!='focus':return normal(s,stage,data,*args,**kwargs)
        active=lean.active
        instructions=lean.instructions
        # Activate only the lean language. Data delivery and the acceptance
        # contract stay on v4. Scope and blind correction messages remain intact.
        with patch.object(lean,'active',lambda p,d:active(dict(p,compact_review=5),d)),patch.object(lean,'instructions',lambda stage,d,**kw:instructions(stage,d,**dict(kw,economy=True))):
            return normal(s,stage,data,*args,**kwargs)
    G.body=body
def modify(p,body):
    msg,=body['input'];packet,*views=msg['content'];data=json.loads(packet['text'])
    fmt=body['text']['format']
    if not lean.active(dict(p,compact_review=5),data):return body
    schema=lean.schema(fmt['schema'])
    if schema==fmt['schema']:return body
    supplemental=[]
    if 'use'in data['required']:
        supplemental.append("Resolve the effect of restrictions on THIS work. Verify the actor and protected material. Distinguish binding limits from terms on participants, third-party material and reliance warnings. Check decisive gaps together. A damaged or unseen page proves neither freedom nor a restriction. Cite actual evidence or abstain.")
    if data['role']!='adjudicate':
        supplemental.append("Prioritize disposition and date coverage. Check the entire work for separate dated attachments, observations and actions. Preserve approval, publication, signature and effect separately. Cite the local subject verbatim with its own literal date and printed precision. Do not substitute the report date for a measured event. If inspecting, group decisive gaps into one request when possible. No duplicate draft or general summary.")
    if data['role']=='initial'and not data.get('draft')and not data.get('correction'):
        visible=data.get('results',{}).get('text',{})
        hints={k:[f't{n} lines {a}-{b}'for n,a,b in pts if visible.get(f't{n}')==p['excerpts'][str(n)]]for k,pts in p['navigation_trial']['blocks'].items()}
        hints={k:v for k,v in hints.items() if v}
        if hints:
            supplemental.append('Optional navigation only. Verify against original sources and look beyond the suggested neighborhoods. Never cite the index.')
            packet=dict(packet,text=L.encode(dict(data,navigation=hints)))
    return dict(body,input=[dict(msg,content=[packet,*views])],instructions='\n'.join([body['instructions'],*supplemental]),text=dict(body['text'],format=dict(fmt,schema=schema)))
