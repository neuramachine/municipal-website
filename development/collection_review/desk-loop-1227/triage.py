"""Only in this private replay. Group damaged original views. Start at strong candidate clauses from the same source, retaining the Desk's blind, affirmative-only restriction check. Any inconclusive cue leads back to the existing full evidence requirement. Preserve normal clearance, abstention, year, correction and independent verification rules."""
from pathlib import Path
from unittest.mock import patch
from functools import wraps
import json,inspect
import guide,focus,selective as route,clause_index as ci,selection_policy as geometry
from variant import G,AS,lean,L
OTHERS=[Path(m.__file__) for m in [guide,focus,route,ci,geometry,geometry.locator,geometry.locator.basic]]+[ci.index,geometry.D/'geometry/model.json']
index_hash=L.digest(ci.index)
def select(p):
    rec=guide.select(p)
    assert route.selective(p)=='triage'
    texts=p['excerpts']
    score=route.candidates(p)
    opening=[]
    if not score and not p.get('date_warnings') and not p.get('graphic_page'):
        # Geometry predictor runs on the original extraction, including local OCR.
        opening=list(geometry.locator.select(p,geometry.model))
        if len(texts)<=AS.MAX_VIEWS or sum(map(len,texts.values()))<=AS.MAX_CHARS:
            damaged=route.damage(p)
            if len(damaged)>1:
                # A single intervening scan can be the continuation of the split table.
                span=set(damaged)
                span.update(n for n in p.get('scan',{}).get('pages',[]) if n-1 in damaged and n+1 in damaged)
                # A surviving but fragmented printed heading may need layout as well.
                for n,_,_ in rec['blocks'].get('title',[]):
                    if route.broken(texts[str(n)])>=.20 and len(set(opening)|span)<AS.MAX_VIEWS:span.add(n)
                if len(set(opening)|span)<=AS.MAX_VIEWS:
                    opening=list(dict.fromkeys([*opening,*sorted(span)]))
    first=[]
    if score:
        # Give whole pages. Include identity and surrounding material for exceptions.
        left=AS.MAX_CHARS
        adjacent=[]
        for k in score:
            t=texts[str(k)]
            matches=[j for j,a in ci.spans(t)if ci.digest(a)in route.keys]
            full=len(ci.normalize(t))
            if min(matches)<=full/10:adjacent.append(k-1)
            if max(matches)+ci.WIDTH>=.9*full:adjacent.append(k+1)
        for n in dict.fromkeys([1,*score,*adjacent]):
            text=texts.get(str(n),'')
            if text.strip() and len(text)<=left:
                first.append(f't{n}');left-=len(text)
        if not all(f't{k}' in first for k in score):first=[]
    return dict(rec,opening=opening,extend=len(opening)>2,possible_pages=first,locators=[geometry.digest,index_hash])
def custom(s):return (s.p.get('navigation_trial')or{}).get('name')=='triage'
def configure():
    normal=G.body
    def body(s,stage,data,*args,**kwargs):
        if not custom(s):return normal(s,stage,data,*args,**kwargs)
        active=lean.active;instructions=lean.instructions
        with patch.object(lean,'active',lambda p,d:active(dict(p,compact_review=5),d)),patch.object(lean,'instructions',lambda stage,d,**kw:instructions(stage,d,**dict(kw,economy=True))):
            return normal(s,stage,data,*args,**kwargs)
    G.body=body
    init=AS.Source.__init__
    @wraps(init)
    def initialize(s,packet,**kw):
        init(s,packet,**kw)
        if custom(s)and packet['navigation_trial']['extend']:
            s.view_limit=AS.MAX_VIEWS
    AS.Source.__init__=initialize
    # Lab process only. Use v4's hold.restricted path. No alteration to checks
    # or turn limits. Replace just the first delivery. Mandate the ordinary
    # opening as the next delivery if the cue was insufficient.
    raw=inspect.getsource(G.read_role)
    def change(x,y):
        nonlocal raw
        assert raw.count(x)==1,x
        raw=raw.replace(x,y)
    change('        tools = commands\n','''        cue = s.p['navigation_trial']['possible_pages'] if not pending and stage=='initial' else ()
        if cue and turn==0:
            commands=cue
        if cue and turn==1:
            wanted=(draft or {}).get("inspect",[])
            commands=list(dict.fromkeys([*start,*(k for k in wanted if k!="coverage.next")]))
        tools = commands
''')
    change('and not complete_review\n','and not complete_review and not (cue and turn==1)\n')
    # Only actual source views are shared. A disputed use claim can depend on
    # every damaged page. Keep scope-limited evidence for other disputes.
    change('if pending and review.focused(s.p):\n                cited =',"""if pending and review.focused(s.p) and not ('use' in pending and s.p['navigation_trial']['extend']):
                cited =""")
    change('for key in pages[:min(2,s.view_limit)]:','for key in pages[:s.view_limit]:')
    use=inspect.getsource(G.check_use)
    assert use.count('else 6400')==1
    use=use.replace('else 6400','else source.MAX_CHARS if s.p["navigation_trial"]["possible_pages"] else 6400')
    for original,code in ((G.read_role,raw),(G.check_use,use)):
        env={}
        exec(compile(code, __file__+':'+original.__name__,'exec'),G.__dict__,env)
        selected=env[original.__name__]
        @wraps(original)
        def impl(s,*args,_normal=original,_new=selected,**kwargs):
            return (_new if custom(s) else _normal)(s,*args,**kwargs)
        setattr(G,original.__name__,impl)
def modify(p,body):
    first,=body['input'];part=first['content'][0];data=json.loads(part['text'])
    if not lean.active(dict(p,compact_review=5),data):return body
    cfg=p['navigation_trial']
    if (cfg['possible_pages'] and data['role']=='initial' and not data.get('draft') and not data.get('correction')
            and not data.get('all_units_supplied') and set(data.get('results',{}).get('text',{}))==set(cfg['possible_pages'])):
        # The only shortcut permitted for this partial opening is the same
        # explicit hold that demands a second independent clause verification.
        note="""Initial navigation check only. You see selected original pages. They may be irrelevant. Test the exact effect, exceptions and scope of any notice on THIS document, never presume a restriction. If an explicit prohibition or exclusive use is established in context, inspect=["hold.restricted"] and give only the supported use finding, printed empty, with a short exact quote in reason, refs to the decisive page(s). Otherwise inspect=["coverage.next"], notes giving the gap, no findings. Full review follows. No other conclusion or clearance on this view."""
        fmt=body['text']['format']
        return dict(body,instructions=body['instructions']+'\n'+note,text=dict(body['text'],format=dict(fmt,schema=lean.schema(fmt['schema']))))
    result=focus.modify(p,body)
    extra="""Use every delivered original, including images, before asking again. Inspect only gaps that can change the answer. Request all decisive locations together. Avoid a draft for questions you can already settle in the same view. Concise evidence phrases. For each separate instrument distinguish its dateline (document/document) from a dated action (fact/event). Do not lose observations, coverage or limits for brevity."""
    if cfg['extend']:
        extra+=' You can compare up to six necessary unclear original pages in one inspection. For use, read any damaged or apparently pictorial page in the supplied originals. State what it actually shows. Do not infer a clause from OCR damage or infer freedom from missing evidence.'
    return dict(result,instructions=result['instructions']+'\n'+extra)
