"""Experimental signed-in review. Activate in this directory's lab process only."""
import hashlib,os,sys,json
from pathlib import Path
from functools import lru_cache
import batch_candidate
import ledger as L
R=Path(__file__).resolve().parent
ROOT=R.parents[1]
DESK=ROOT/'municipal_data/collection'
assert Path.cwd()==DESK and __debug__
# The production reader already supports a single copy of the rules. Bind that
# placement to this sealed experiment as well, including receipt validation.
src=DESK/'batch_candidate'/'agent_codex.py'
dest=R/'tools'/'agent_codex.py'
source=src.read_text()
test="p.get('compact_review',0)>=5"
assert source.count(test)==3
impl=source.replace(test,"("+test+" or bool(p.get('navigation_trial')))")
if not dest.exists():
    with dest.open('x')as f:f.write(impl)
assert dest.read_text()==impl
batch_candidate.__path__.insert(0,str(dest.parent))
from batch_candidate import agent as G,agent_codex as AC,agent_source as AS,lean_catalogue as lean
assert Path(AC.__file__)==dest and AS.COMPACT_REVIEW_VERSION==4
original_valid=AS.valid_review
original_rebuild=AS.rebuild
original_transport=G.for_transport
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
@lru_cache(maxsize=1)
def navigation():
    path=R/'navigation-input.json'
    data=L.read(path)
    assert data['model']==L.read(R/'fit.json')['weights'] and data['cost']==L.digest(R/'cost-model.json')
    return L.digest(path),data['docs']
def mark(p):
    version,docs=navigation()
    rec=docs[p['bound']['sha']]
    assert p['compact_review']==4
    return dict(version=1,index=version,addresses=rec['addresses'])
def tag(p):
    assert 'navigation_trial'not in p and p['compact_review']==4
    _,docs=navigation()
    rec=docs[p['bound']['sha']]
    pages=[p['excerpts'][str(k+1)]for k in range(len(p['excerpts']))]
    assert rec['text']==digest('\n'.join(pages))
    for k,hits in rec['addresses'].items():
        assert k in ('title','role','date','support')
        for n,line in hits:
            assert 1<=n<=len(pages) and 1<=line<=1+pages[n-1].count('\n')
    return dict(p,navigation_trial=mark(p))
def valid(p):
    if not original_valid(p):return False
    if 'navigation_trial' not in p:return True
    try:return L.encode(mark(p))==L.encode(p['navigation_trial'])
    except (KeyError,TypeError,AssertionError,ValueError):return False
def rebuild(item,packet):
    q=original_rebuild(item,packet)
    return tag(q) if 'navigation_trial'in packet else q

BRIEF='Each claim names one field. Keep reasons to brief evidence phrases. While inspecting, save only findings at risk of leaving view. No redundant summaries.'
ACTS='Keep every material dated fact in information_dates even after finding a qualifying year. Check headings, tables, deadlines, approvals and conditional starts separately. For each use the shortest distinctive verbatim subject and just the literal date token, with its original spacing. Do not omit secondary dates to save space.'
ROLE='Attributed assessments as reasons alone do not show delivery to participants. Check for an actual reported presentation or exchange at this sitting, even a brief one.'
TITLE='Distinguish a separate schedule after the identifier from a date identifying an edition. Preserve the latter in the heading.'
def transport(p,raw,mode):
    body=original_transport(p,raw,mode)
    if mode!='codex' or not p.get('navigation_trial'):return body
    message,=body['input'];packet,*views=message['content']
    data=json.loads(packet['text']);fmt=body['text']['format']
    if not lean.active(dict(p,compact_review=5),data):return body
    schema=lean.schema(fmt['schema'])
    if schema==fmt['schema']:return body
    instructions=[body['instructions'],BRIEF]
    if 'role'in data['required']:instructions.append(ROLE)
    if 'title'in data['required']:instructions.append(TITLE)
    if data['role']!='adjudicate':instructions.append(ACTS)
    # Only the initial reading gets the optional index. No other reader sees
    # the scores, provisional conclusions or even the navigation addresses.
    addresses=p['navigation_trial']['addresses']
    if addresses and data['role']=='initial' and not data.get('draft') and not data.get('correction'):
        visible=data.get('results',{}).get('text',{})
        hints={k:[f't{n} line {line}' for n,line in loc if f't{n}' in visible and visible[f't{n}']==p['excerpts'][str(n)]]for k,loc in addresses.items()}
        hints={k:v for k,v in hints.items()if v}
        if hints:
            instructions.append('Optional navigation points to possible passages only. Check the full text and all contrary evidence. Cite only exact supplied source keys. Do not cite or trust the index.')
            packet=dict(packet,text=L.encode(dict(data,navigation=hints)))
    return dict(body,input=[dict(message,content=[packet,*views])],instructions='\n'.join(instructions),
        text=dict(body['text'],format=dict(fmt,schema=schema)))
AS.valid_review=valid
AS.rebuild=rebuild
G.for_transport=transport
