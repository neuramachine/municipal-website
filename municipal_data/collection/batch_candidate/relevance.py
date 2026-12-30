"""One optional evidence check for a reader who saw the entire searchable original."""
import re

import ledger as L
from . import information_dates as dates, evidence


def inspect(s, brief, answer, stage, groups, trace, render):
    """Keep only original page pointers for later readers. Never share an answer."""
    def remember(ref):
        if ref in brief['excerpts']:
            s.scope_pages=getattr(s,'scope_pages',set()) | {int(ref)}

    if answer.get('screen_vote')=='review':
        remember(answer.get('ref'))
    if not s.document or not brief.get('complete') or not answer.get('reason','').strip():
        return None,None
    commands=answer.get('inspect',[])
    repair=not commands and answer.get('screen_vote')=='outside'
    revisit=False
    if (brief.get('check_terms') and stage=='independent' and not commands
            and answer.get('screen_vote')=='review' and answer.get('ref') in brief['excerpts']
            and answer.get('basis') in ('meeting','issued') and answer.get('printed')):
        # This reader already saw every page. Reopen their own concern and
        # the original dateline together once, without showing another vote.
        ref=answer['ref']
        locations=[n for n,t in brief['excerpts'].items() if n!=ref
                   and int(n) not in brief['ocr_pages'] and answer['printed'] in t]
        if locations and len(brief['excerpts'][ref])+len(brief['excerpts'][locations[0]])<=6000:
            commands=['t'+ref,'t'+locations[0]]
            revisit=True
    if (repair and answer['basis']!='measurement'
            and set(map(str,brief['selected'])).intersection(brief['numeric_hints'])):
        return None,None
    if repair:
        # A search is a navigation operation, not proof of the claimed year.
        year=answer['stamp'][:4]
        if not re.fullmatch('[12][0-9]{3}',year) or int(year) in brief['selected']:
            return None,None
        commands=[f't{n}:{a}-{b}' for n,a,b in s.document.contexts(year,radius=7,limit=3)]
        if len(commands)<3 and answer.get('ref') in brief['excerpts']:
            commands.append('t'+answer['ref'])
    if (not 1<=len(commands)<=3 or sum(k.startswith('p') for k in commands)>1
            or not all(re.fullmatch(r't[1-9]\d*(?::\d+-\d+)?|context:.{1,120}|p[1-9]\d*\.image',k)
                       for k in commands)):
        return None,None
    output,views=s.open(commands,budget=6000)
    if output['errors'] or not (output['text'] or views):
        return None,None
    sid=f'agent.{len(trace)+1:03}'
    ranges={k:''.join(t for _,t in lines) for k,lines in output['text'].items()}
    if sid not in groups:
        L.require(len(trace)==len(groups),'Nonsequential scope investigation')
        from .workflow import models
        model,effort=models()[stage]
        data=dict(role=stage,selected=brief['selected'],prior=answer,original=ranges,final_inspection=True)
        if repair:
            data['correction']=('The original date, its role, or the citation did not validate. '
                'Cite the exact full date on the correct page or vote review.')
        if revisit:
            data['question']=('Check your own concern against the original clause and dateline. '
                'Identify what establishes or rules out overlap. Keep review for any unresolved '
                'condition, duration or uncertainty, including elsewhere in your full reading.')
        content=[dict(type='input_text',text=L.encode(data))]
        if views and render:
            views=evidence.materialize(s.p,views)
        for key,view in views.items():
            url='data:image/jpeg;base64,'+view if isinstance(view,str) else 'offline:'+L.encode(view)
            content.extend([dict(type='input_text',text=key),dict(type='input_image',image_url=url,detail='high')])
        schema=dates.screen_schema(brief)
        if s.p.get('compact_review',0)>=4:
            # The scope follow-up is also a final submission. An unresolved
            # question goes to both readers rather than another screen.
            schema['properties']['inspect']['maxItems']=0
        message=dict(model=model,reasoning=dict(effort=effort),store=False,
                     instructions=dates.screen_rules(brief)+
                     '\nThese are focused follow-ups to your complete reading. Use the page NUMBER as ref.',
                     input=[dict(role='user',content=content)],max_output_tokens=512,
                     text=dict(format=dict(type='json_schema',name='agent_'+stage,
                                           strict=True,schema=schema)))
        return (sid,stage,message),None
    L.require(set(groups[sid])=={stage},'Unexpected scope investigator')
    trace.append(dict(section=sid,stage=stage,scope_check=True,brief=True,structural_correction=repair,
                      tools=commands,ranges=list(ranges),views=list(views)))
    revised=groups[sid][stage]
    if revised.get('screen_vote')=='review':
        remember(revised.get('ref'))
    vote=dates.outside_vote(brief,revised,calendar_version=s.p.get('calendar_version'))
    if (repair or revisit) and vote:
        # A correction repairs the citation only. Never turn a changed
        # interpretation, different year or reconstructed title into a skip.
        if any(answer.get(k)!=revised.get(k) for k in ('stamp','basis','role_type')):
            return None,None
        token=dates.C.norm(revised['heading'] or revised['printed'])
        if not token or not any(k.startswith('t'+vote['ref']+':') and dates.anchored(token,dates.C.norm(t))
                                for k,t in ranges.items()):
            return None,None
    return None,vote


def one_endpoint(source, proposals, period):
    """One shared endpoint can prompt a reading, never establish a period."""
    endpoints={d['value'] for d in period['dates']}
    found=set()
    for proposal in proposals:
        if proposal['scope']!='fact' or not dates.shared_location(
                period,proposal,source.p['excerpts'],source.pdf):
            continue
        values={d['value'] for d in proposal['dates']}
        if proposal['kind']=='period' and values==endpoints:
            return False
        if proposal['kind'] in ('effective','deadline','event'):
            found.update(endpoints & values)
    return len(found)==1


def split_dates(pages, last):
    """Navigation only. Keep raw spaced tokens that can locate a later endpoint."""
    sep=r'\s*[-./]\s*'
    pair=rf'\d{{1,2}}{sep}\d{{1,2}}'
    pattern=rf'(?<!\d)(?:([12]\d{{3}}){sep}{pair}|{pair}{sep}([12]\d{{3}}))(?!\d)'
    seen=set()
    for text in pages:
        for match in re.finditer(pattern,text):
            token=match[0]
            if ((match[1] or match[2])>last and len(token)<=80 and token not in seen
                    and any(ch.isspace() for ch in token)):
                yield token
                seen.add(token)
                if len(seen)>=80:
                    return
