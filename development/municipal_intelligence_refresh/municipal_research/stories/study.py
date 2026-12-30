"""Private story development and incremental editions. No register or publication operations."""
from . import reading, editorial, runtime
from .discovery import Browser
from ..contracts import digest, require, obj, array, STR, encode
from .. import evidence

def identity(subject):
    return 'katzrin/story-'+digest([4100,subject])[:18]


def story(case, browser, subject, tag, leads=()):
    if getattr(case,'scope',{}).get('language')=='he':
        from . import hebrew
        return hebrew.story(case,browser,subject,tag,leads)
    if subject in getattr(case,'checked',{}):
        from .followup import extend
        return extend(case,browser,subject,tag,case.checked[subject])
    selected=browser.choose(case,subject,leads,adaptive=True)
    interim=selected.pop('checkpoint',None)
    checked,gaps={},[]
    remaining=selected['pages']
    if interim:
        from .followup import context_pages
        first=remaining[:interim['count']]
        prior=dict(inspected=[],checked={},gaps=[],leads=interim['leads'],proposed=remaining[len(first):])
        case.keep(tag+'.first_pages',first)
        checked,gaps=reading.read(case,subject,first,tag+'.pending')
        selected['pages']=first
        remaining=context_pages(case,browser,subject,prior,selected,checked,gaps,tag)
        selected['pages']=first+remaining
    case.keep(tag+'.selection',selected)
    rest,issues=reading.read(case,subject,remaining,tag)
    checked.update(rest)
    gaps.extend(issues)
    case.keep(tag+'.english',dict(checked=checked,gaps=gaps))
    content,ids,issues=editorial.prepare(case,subject,checked,tag)
    value=dict(id=identity(subject),topic=subject,selection=selected,checked=checked,
               routing=ids,content=content,holds=gaps+issues,state='requires_source_review' if content else 'incomplete')
    return checkpoint(case,tag,value)


def checkpoint(case,tag,value):
    case.live()
    for card in value['content'].get('cards',[]):
        require(card['support'] and set(card['support'])<=value['checked'].keys(),'Dangling checked reference')
    case.keep(tag+'.story',value)
    print(tag,len(value['checked']),len(value['content'].get('cards',[])),value['state'],flush=True)
    return value


def incoming(case, subject, arrivals, tag):
    """Budget pages inspected, not the length of a new original. Limit searches to the arrival set."""
    allowed=set(arrivals)
    require(allowed and allowed<=case.inv.handles.keys() and len(allowed)<=case.limits['documents'],
            'Addition over document budget')
    browser=Browser(case.inv,set(case.inv.handles)-allowed)
    if not browser.docs:
        case.keep(tag+'.pending',dict(incoming=arrivals,reason='No searchable original'))
        return []
    if getattr(case,'scope',{}).get('language')=='he':
        from . import hebrew
        selected=hebrew.select(case,browser,subject,sorted(browser.docs))
    else:
        selected=browser.choose(case,subject,sorted(browser.docs))
    require(all(p['sha'] in allowed for p in selected['pages']) and
            len(selected['pages'])<=case.limits['pages'],'Invalid update selection')
    case.keep(tag+'.selection',selected)
    return selected['pages']


def impact(case, subject, prior, fresh, tag):
    """Detect genuine new information. A file header alone need not rewrite a story."""
    from ..contracts import choice
    schema=obj(change=choice('new evidence','no material change','uncertain'),support=array(STR),reason=STR)
    task=("You are reviewing the effect of newly received records on a resident story. Use only the checked "
          "source evidence. Decide whether a new passage provides additional or contrary evidence material to this "
          "particular subject, even if older than existing records. Consider corrections, additional context "
          "and repetitions. An unrelated header, similar name or bare date is not a development. "
          "Return the IDs of relevant INCOMING passages only in support. Preserve uncertainty.")
    packet=dict(subject=subject,prior={'P'+k:v for k,v in editorial.packet(prior).items()},incoming=editorial.packet(fresh))
    if len(encode(packet))+len(task)+1000>case.limits['characters']:
        return 'uncertain'
    a=case.ask('assess change',task,packet,schema)
    case.keep(tag+'.initial_change',a)
    b=case.ask('assess change',task,packet,schema)
    case.keep(tag+'.independent_change',b)
    verdict=a
    available=packet['incoming'].keys()
    if (a['change']!=b['change'] or set(a['support'])!=set(b['support']) or
            not set(a['support'])<=available or (a['change']=='new evidence' and not a['support'])):
        verdict=case.ask('resolve change',task+' Resolve the competing readings from the checked evidence. '
                         'Explain which material is relevant and why. Retain the supported common ground.',
                         dict(packet,readings=[a,b]),schema)
    case.keep(tag+'.change',verdict)
    if not set(verdict['support'])<=available or (verdict['change']=='new evidence' and not verdict['support']):
        return 'uncertain'
    return verdict['change']


def change(case, before, arrivals, tag):
    """Reuse the preceding evidence and read only the newly arrived originals."""
    checked = dict(before['checked'])
    require(not {p['sha'] for v in checked.values() for p in v['pages']} & set(arrivals),'Future original visible')
    subject = before['topic']
    pages=incoming(case,subject,arrivals,tag)
    if not pages:
        case.keep(tag+'.retained',dict(reason='No inspected change',previous=digest(before)))
        return before
    if before.get('language')=='he':
        from . import hebrew
        fresh,proposal,holds=hebrew.investigate(case,subject,pages,tag+'.incoming',prior=checked)
        case.keep(tag+'.hebrew',dict(checked=fresh,gaps=holds))
        if not proposal:
            case.keep(tag+'.retained',dict(previous=digest(before),holds=holds))
            return before
        return checkpoint(case,tag,dict(before,checked=fresh,content=proposal,routing={},
            holds=before['holds']+holds,selection=dict(pages=before['selection']['pages']+pages,
            prior=digest(before),incoming=arrivals),state='requires_source_review'))
    else:
        fresh,holds=reading.read(case,subject,pages,tag)
        case.keep(tag+'.english',dict(checked=fresh,gaps=holds))
    if not fresh:
        case.keep(tag+'.pending',dict(novel=arrivals,holds=holds,retained=digest(before)))
        return before
    relevant=impact(case,subject,checked,fresh,tag)
    if relevant!='new evidence':
        case.keep(tag+'.retained',dict(reason=relevant,previous=digest(before),holds=holds))
        return before
    checked.update(fresh)
    proposal,ids,issues=editorial.prepare(case,subject,checked,tag)
    if not proposal:
        case.keep(tag+'.pending',dict(novel=arrivals,holds=holds+issues,retained=digest(before)))
        return before
    value=dict(before,checked=checked,content=proposal,routing=ids,holds=before['holds']+holds+issues,
               selection=dict(pages=before['selection']['pages']+pages,prior=digest(before),
                              incoming=arrivals),state='requires_source_review')
    return checkpoint(case,tag,value)


def subjects_for(case,browser):
    if case.scope['phase']!='discovery':
        return {k:[] for k in case.scope['topics']}
    if not case.scope.get('continuation'):
        return browser.unprompted(case,min(5,case.limits['topics']))
    from . import sources
    data=sources.read(sources.private(case.root/'checked.json'))
    require(digest(data)==case.scope['continuation'] and data['snapshot']==case.scope['snapshot']
            and not case.scope['topics'] and not data['items'],'Changed discovery handoff')
    pending=dict(data['pending'])
    require(len(pending)==len(data['pending'])==case.limits['topics'] and
            all(docs and set(docs)<=browser.docs.keys() for docs in pending.values()), 'Invalid remaining subjects')
    return pending


def execute(case):
    if case.scope.get('deliveries'):
        from . import series
        return series.execute(case)
    if case.scope.get('remainder'):
        from . import remainder
        return remainder.execute(case)
    if case.scope.get('desk'):
        from . import incremental
        return incremental.execute(case)
    limits=case.limits
    phase=case.scope['phase']
    arrivals=case.scope['arrivals']
    browser=Browser(case.inv,arrivals)
    subjects=subjects_for(case,browser)
    require(0<len(subjects)<=limits['topics'],'No topic within approved scope')
    case.keep('subjects',subjects)
    versions={}
    for i,(topic,seed) in enumerate(subjects.items(),1):
        item=story(case,browser,topic,'s'+str(i),seed)
        versions[item['id']]=item
    prior=case.keep('before',versions)
    result=versions.copy()
    if arrivals:
        for i,(k,value) in enumerate(versions.items(),1):
            result[k]=change(case,value,arrivals,'later'+str(i))
    final=case.keep('candidate',result)
    receipt=dict(job=case.job,phase=phase,before=prior,revision=final,
                 topics=len(result),authored=sum(bool(x['content'])for x in result.values()),
                 state='validation_incomplete',assignments=case.seq,tokens=case.tokens,
                 publication=False,decision_admission=False,mode='private')
    case.keep('receipt',receipt)
    return receipt


def run(root,job):
    with runtime.running(root, job) as case:
        return execute(case)

