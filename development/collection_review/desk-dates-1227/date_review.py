"""Isolated addition to the enhanced lane. The verifier can only rule on facts independently proposed twice."""
import qualify as q
from qualify import A,G,AS,L,LAB,OUT,lp,Path,read,write,json,re
from datetime import date
from functools import wraps
HERE=Path(__file__).resolve().parent
NEW=HERE/'candidate'
ACTIVE=q.active
old_pairs=A.disputed
old_verified=A.confirmed
old_modify=q.modify
old_issues=q.issues
def abbreviation(d):
    try:day=date.fromisoformat(d['value'])
    except ValueError:return False
    return bool(re.fullmatch(rf'0?{day.day}[./-]0?{day.month}[./-]{day.year%100:02d}',d['printed'].strip()))
def facts(s,reads,groups,trace):
    for stage in G.C.READS:
        reader=reads[stage]
        ans=next((groups[x['section']][stage]for x in reversed(trace)if x['stage']==stage and not x.get('blind_date_check')),{})
        if any(ans.get(k) for k in ('inspect','invalid','_rejected')):continue
        for g in ans.get('information_dates',[]):
            if g['kind']!='event' or g['scope']!='fact' or len(g['dates'])!=1 or not abbreviation(g['dates'][0]):continue
            stamp=g['dates'][0]['value']
            current=reader['rows'].get('date',{})
            if current.get('status')!='supported' or current.get('value')!='meeting:'+stamp:continue
            if len(g['refs'])!=1 or not g['refs'][0].endswith('.image') or not g['subject'].strip():continue
            try:s.evidence(g['refs'],reader['seen'])
            except (ValueError,KeyError,IndexError):continue
            reader.setdefault('event_questions',[]).append(g)
def year_on_both(s,rs,page,base):
    # An identical local four-digit year is necessary on each side. If the
    # headings themselves are disputed, require a positive ruling on that
    # exact dispute as well. A cover year elsewhere cannot qualify.
    def printed(g):
        if g['refs']!=[page] or g['kind']!='measurement':return set()
        return {d['value'] for d in g['dates'] if d['value']==d['printed'] and re.fullmatch(r'[12]\d{3}',d['value'])}
    a,b=[rs[k]['information_dates'] for k in G.C.READS]
    links=set()
    for i,x in enumerate(a):
        for j,y in enumerate(b):
            for yr in printed(x)&printed(y):
                key=f'{i}-{j}'
                if key in base and base[key]['kind']=='measurement' and base[key]['refs']==[page]:
                    links.add((yr,key))
                elif A.same_subject(x,y,rs,s.p['excerpts']) and x['scope']==y['scope']:
                    links.add((yr,''))
    return next(iter(links)) if len(links)==1 else (None,None)
def questions(s,rs,base):
    if not ACTIVE(s.p) or not s.workspace or not s.pdf:return {}
    left,right=[rs[k] for k in G.C.READS]
    extra={}
    if any(r.get('conditional_period')for r in (left,right)):
        agreed=A.matched(rs,s.p['excerpts'],pdf=True,series=True,repeated=True)
        for n,g in enumerate(agreed):
            if g['kind'] not in ('effective','term','period'):continue
            refs=sorted(set(g['refs']+g['independent_refs']))
            extra[f'condition-{n}']=dict(kind=g['kind'],scope=g['scope'],left=g['subject'],right=g['subject'],
                left_refs=g['refs'],right_refs=g['independent_refs'],refs=refs,dates=g['dates'],verify_trigger=True)
    for field,kind in [('date_candidates','measurement'),('event_questions','event')]:
        for i,a in enumerate(left.get(field,[])):
            for j,b in enumerate(right.get(field,[])):
                if a['kind']!=kind or b['kind']!=kind or a['scope']!=b['scope']:continue
                common=set(a['refs'])&set(b['refs'])
                if len(common)!=1:continue
                page,=common
                if not re.fullmatch(r'p[1-9]\d*\.image',page) or not all(page in x['seen']for x in (left,right)):continue
                if not all(x['subject'].strip() for x in (a,b)):continue
                if kind=='measurement':
                    anchor,depends=year_on_both(s,rs,page,base)
                    if not anchor:continue
                else:
                    years={g['dates'][0]['value'][:4]for g in A.matched(rs,s.p['excerpts'],pdf=True,series=True,repeated=True)
                           if g['kind']=='document' and len(g['dates'])==1 and g['dates'][0]['value'][:4] in g['dates'][0]['printed']
                           and A.shared_location(g,dict(refs=[page]),s.p['excerpts'],True)}
                    if len(years)!=1:continue
                    anchor,=years;depends=''
                for k,d in enumerate(a['dates']):
                    if d not in b['dates'] or not abbreviation(d) or d['value'][:2]!=anchor[:2]:continue
                    if any(d in v['dates'] and v.get('kind')==kind and v.get('left_refs')==a['refs'] and v.get('right_refs')==b['refs']for v in base.values()):continue
                    extra[f'local-{kind}-{i}-{j}-{k}']=dict(left=a['subject'],right=b['subject'],scope=a['scope'],kind=kind,dates=[d],
                        left_refs=a['refs'],right_refs=b['refs'],refs=[page],shared_original=page,short_year=True,
                        anchors=[anchor],requires_ruling=depends,check_original=True)
    return extra
def pairs(s,rs):
    base=old_pairs(s,rs)
    return base|questions(s,rs,base)
def verified(s,rs):
    if not ACTIVE(s.p):return old_verified(s,rs)
    base=old_pairs(s,rs);extras=questions(s,rs,base)
    if not extras:return old_verified(s,rs)
    judge=rs.get('adjudicate',{})
    def yes(key):
        entries=[r for r in judge.get('measurement_rulings',[]) if r['pair']==key]
        if len(entries)!=1:return
        ruling,=entries
        if ruling['heading'] not in ('left','right') or not ruling['reason'].strip():return
        if not all(s.displayed(ref,judge.get('seen',[]))for ref in (extras.get(key)or base[key])['refs']):return
        return ruling['reason']
    # No new row enters by reader agreement alone. Use the unchanged validator
    # for every affirmative ruling including display, uniqueness and year.
    allowed=[]
    for key,x in extras.items():
        reason=yes(key)
        if not reason:continue
        if x.get('verify_trigger'):
            # Require an exact execution clause in the delivered text.
            match=re.search('«([^«»]+)»',reason)
            if not match or len(match[1].strip())<4:continue
            evidence=s.evidence(x['refs'],judge['seen'])
            if not any(A.anchored(G.C.norm(match[1]),G.C.norm(t['text']))for k,t in evidence.items() if k.startswith('t')):continue
        else:
            if x['requires_ruling'] and not yes(x['requires_ruling']):continue
            if x['shared_original'] not in reason or x['dates'][0]['printed'] not in reason:continue
            if not any(re.search(r'(?<!\d)'+yr+r'(?!\d)',reason) for yr in x['anchors']):continue
        allowed.append(key)
    filtered=[r for r in judge.get('measurement_rulings',[]) if r['pair'] not in extras or r['pair'] in allowed]
    vetted=old_verified(s,dict(rs,adjudicate=dict(judge,measurement_rulings=filtered)))
    # Even an ordinary matched group is withheld if its execution is unresolved.
    for k,x in extras.items():
        if x.get('verify_trigger') and k not in allowed:
            vetted=[g for g in vetted if not (g['kind']==x['kind'] and g['dates']==x['dates'] and
                g['refs']==x['left_refs'] and g.get('independent_refs')==x['right_refs'])]
    return vetted
def modify(p,body):
    v=old_modify(p,body)
    data=json.loads(v['input'][0]['content'][0]['text'])
    if data['role']!='adjudicate':return v
    add=[]
    if 'topic/planning' in data.get('subject_checks',{}):
        add.append('For each topic require substantive evidence. A location, parcel or governing plan number alone is context. A building room schedule describes a facility, not by itself an urban development plan. Judge the actual scope of the work, including services and measured functions.')
    checks=list(data.get('measurement_pairs',{}).values())
    if any(x.get('verify_trigger')for x in checks):
        add.append('verify_trigger: a reader identified a conditional start. Verify what makes the period operative. A proposed expiry, recommendation or approval does not prove signing or commencement. Require direct proof of execution linked to the period. For support quote that exact execution clause inside «» in reason. Otherwise use unresolved, including if only the end date is printed. Preserve separate dated actions.')
    if any(x.get('shared_original')for x in checks):
        add.append('For shared_original judge ONLY the named common page. Inspect both subjects, exact date and its ownership there. Verify an explicit local four-digit year establishes the century for this observation or meeting, including any comparison column. Never infer from selected years. Verify requires_ruling first if present. To support, include shared_original key, exact short date and four-digit anchor with the link in reason. Use unresolved on any doubt. Give one ruling per pair, including the anchor pair.')
    return dict(v,instructions=v['instructions']+'\n'+'\n'.join(add))if add else v
def configure():
    q.configure()
    q.modify=modify;A.disputed=pairs;A.confirmed=verified
    usual=G.blind_followup
    @wraps(usual)
    def follow(s,rs,groups,trace,render):
        if not ACTIVE(s.p) or G.review.incomplete(rs):return usual(s,rs,groups,trace,render)
        facts(s,rs,groups,trace)
        checks=questions(s,rs,old_pairs(s,rs))
        if any(x.get('shared_original') for x in checks.values()):
            # Do not ask either reader to re-transcribe already matching digits.
            # Keep v4's mandatory scope investigation and all independent checks.
            return usual.__wrapped__(s,rs,groups,trace,render)
        return usual(s,rs,groups,trace,render)
    G.blind_followup=follow
