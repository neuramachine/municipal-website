"""Resume an investigation after translation. Prior website copy and evaluators are not inputs."""
from collections import defaultdict
import json

from .. import permit
from ..contracts import digest, encode, require
from . import reading, editorial, sources
from .discovery import SEARCH, SELECT, PLAN, CHOICE

REOPEN="""You are investigating an ongoing municipal story. You can reopen the archive because the
first readings left gaps. Use your independently checked account, research limitations and earlier
shortlist to decide where further reading will have the greatest value. Review earlier leads that
were displaced when refining another search. Trace concrete actions and votes, verify official
headings against dates on their own pages, identify earlier and later records, and inspect the
context of partial references or joint approvals. Check the surrounding pages of incomplete
discussions and distinguish proposals from recorded results. Consider related actions in the
same document and test alternate explanations. The notebook maps batch-local image labels to
documents and physical pages. Neighboring page snippets are available as navigation hints. For
actions with partial or unclear dates look up the original cover and check the action against
the dated record. Seek out context and outcomes for each independently documented development.
Use diverse sources. No conclusion is expected.
Only request previously unseen pages. Excluded pages cannot be reopened. You already retain
ALL checked passages. You may directly
open a document in your notebook even if it is absent from the latest search. Use empty searches
when the current leads suffice. Each open list is your complete proposed set of additional pages.
If no further reading would help, leave open and searches empty. Do not use this exercise for
general coverage of unrelated records. The notes contain search clues, not authoritative facts."""


def remaining(path,snap,topics,limits):
    """Carry the signed input of an interrupted planning turn forward. No signed job is reactivated."""
    import subprocess
    import re
    from pathlib import Path
    from story_review import database
    data=sources.read(permit.private(path))
    require(data['subjects']==topics and data['snapshot']==digest(snap) and data['limit']==limits,
            'Changed source cohort or limits')
    latest=data['history'][-1]
    ident=latest['job']
    require(re.fullmatch('[0-9a-f]{64}',ident),'Unknown closed job')
    owner=permit.private(permit.OWNER)
    original=permit.private(owner/(ident+'.json'))
    signature=permit.private(owner/(ident+'.sig'))
    verify=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-verify',str(permit.private(owner/'approver.pem')),
                           '-signature',str(signature),str(original)],timeout=5,capture_output=True)
    old=sources.read(original)
    binding=old['binding']
    require(verify.returncode==0 and permit.private(owner/(ident+'.revoked')).is_file() and
            digest(old)==latest['permit'] and binding['job']==ident and binding['city']==4100 and
            binding['phase']=='reconstruction','Only a signed closed input is reusable')
    prior=permit.private(Path(binding['workspace']))
    require(sources.file_sha(permit.private(prior/'research.sqlite3'))==latest['ledger'],'Changed closed evidence')
    with database(prior) as db:
        row,=db.execute("select id,scope,state from jobs").fetchall()
        spec=json.loads(row[1])
        require(row[0]==ident==digest([4100,spec]) and row[2]=='submission_unknown'
                and spec['topics']==topics and spec['snapshot']==data['snapshot'],'Different closed scope')
        raw,state,output=db.execute('select packet,state,result from turns').fetchall()[0]
        require(db.execute('select count(*) from turns').fetchone()[0]==1 and state=='submitted' and not output,
                'Expected one unresolved planning turn')
        packet=json.loads(raw)['packet']
        require(packet['role'] in ('reopen','follow leads') and packet['assignment']==latest['unconfirmed']['assignment'],
                'Changed unresolved plan')
        intent,=db.execute("select detail from history where stage='intent'").fetchone()
        require(limits['turns']<spec['limits']['turns'] and
                limits['tokens']<=spec['limits']['tokens']-json.loads(intent)['reserve'] and
                all(v<=spec['limits'][k] for k,v in limits.items()),'Reserved usage missing')
    source=sources.read(permit.private(prior/'checked.json'))
    require(digest(source)==spec['continuation'],'Changed signed notebook')
    flag='skip_planning' if packet['role']=='reopen' else 'pending_pages_only'
    source['items'][packet['subject']][flag]=True
    require(data['items']==source['items'] and data['job']==source['job'] and data['receipt']==source['receipt'],
            'Only registered input evidence can be carried forward')
    return data


def discovery_order(db,scope,chosen):
    """Reconstruct only the unseeded selection from returned survey packets."""
    from .discovery import Browser
    require(scope['phase']=='discovery' and not scope['topics'] and not scope['arrivals']
            and not scope.get('continuation'), 'Expected an original discovery')
    documents={}
    votes=[]
    for raw,result in db.execute("select packet,result from turns where state='returned' order by seq"):
        packet=json.loads(raw)['packet']
        if packet['role']=='browse':
            require(not votes,'Survey after topic selection')
            for row in packet['documents']:
                require(row['doc'] not in documents,'Duplicate survey entry')
                documents[row['doc']]=True
        elif packet['role']=='choose subjects':
            votes.append(json.loads(result))
    require(len(votes)==1 and documents,'Missing unique survey')
    selections=Browser.chosen(votes[0],documents,min(5,scope['limits']['topics']))
    require(selections==chosen,'Changed initial selection')
    return selections


def pending(prior,snap,profile,limits):
    """An interrupted subject stays closed. Carry forward only untouched sibling nominations."""
    from story_review import completed_topics, database, job_info, signed_job, stored
    import time
    proof=sources.read(permit.private(prior.parent/('review-'+prior.name.removeprefix('case-'))/'interrupted.json'))
    with database(prior) as db:
        db.execute('begin')
        job,spec,state=job_info(db)
        require(state=='submission_unknown' and spec['snapshot']==digest(snap) and
                spec['story_profile']==profile,'Different discovery snapshot or worker')
        completed=completed_topics(prior,db,proof)
        start,=db.execute("select detail from history where stage='started'").fetchone()
        started=json.loads(start)
        signed_job(prior,job,spec,started)
        subjects=discovery_order(db,spec,stored(db,job,'subjects'))
        issued=[json.loads(raw)['packet'] for raw, in db.execute('select packet from turns order by seq')]
        sent=[p['subject'] for p in issued if p['role']=='investigate']
        stop=proof['unconfirmed']
        require(not stop['retry'] and stop['role']==issued[-1]['role']=='investigate'
                and sent==[v['topic'] for v in completed.values()]+[stop['subject']]
                and sent==list(subjects)[:len(sent)],'Unclear subject boundary')
        queue=[[t,subjects[t]]for t in list(subjects)[len(sent):]]
        require(queue and not any(p.get('subject') in dict(queue) for p in issued),
                'A pending subject was already attempted')
        last,=db.execute("select detail from history where stage='intent' and json_extract(detail,'$.seq')=?",
                         (len(issued),)).fetchall()
        entry=json.loads(last[0])
        require(entry['assignment']==stop['assignment'] and entry['reserve']>0,'Missing outstanding reserve')
        allowed=spec['limits'].copy()
        until=started['time']+allowed['seconds']
        allowed['turns']-=len(issued)
        allowed['tokens']-=proof['tokens']+entry['reserve']
        allowed['image_views']-=proof['image_views']+entry['images']
        allowed['topics']-=len(sent)
        require(limits['topics']==len(queue) and all(v<=allowed[k] for k,v in limits.items())
                and time.time()+limits['seconds']<=until,'Insufficient remaining discovery budget')
        return dict(job=job,case=str(prior),receipt=digest(proof),snapshot=digest(snap),
                    items={},pending=queue,deadline=until)


def context(prior,snap,topics):
    """Seal only checked source readings, coverage gaps and investigators' previous navigation."""
    from story_review import database, job_info, signed_job, stored
    folder=prior.parent/('review-'+prior.name.removeprefix('case-'))
    closed=folder/'interrupted.json'
    proof=sources.read(sources.private(closed if closed.is_file() else folder/'replay.json'))
    require(proof['ledger']==sources.file_sha(prior/'research.sqlite3') and proof['originals_checked'],
            'Need a replay of the sealed source study')
    with database(prior) as db:
        job,spec,state=job_info(db)
        require(job==proof['job'] and state==('submission_unknown' if proof.get('unconfirmed') else 'review')
                and not spec.get('continuation')
                and spec['phase']=='reconstruction' and spec['snapshot']==digest(snap)
                and spec['topics']==topics, 'Only the same sealed source-only cohort may continue')
        start,=db.execute("select detail from history where stage='started' and job=?",(job,)).fetchone()
        signed_job(prior,job,spec,json.loads(start))
        leads=defaultdict(list)
        for raw,out in db.execute("select packet,result from turns where job=? and state='returned' order by seq",(job,)):
            packet=json.loads(raw)['packet']
            if packet['role']=='select':
                leads[packet['subject']].extend(json.loads(out)['open'])
        unresolved=proof.get('unconfirmed')
        if state=='submission_unknown':
            require(unresolved and unresolved['role']=='original' and not unresolved['retry'] and
                    unresolved['pages'] and unresolved['subject'] in topics,'Unresolved non-reading assignment')
            require(stored(db,job,'subjects')=={x:[] for x in topics},'Unexpected assigned topics')
        result={}
        for i,topic in enumerate(topics,1):
            has_first=f's{i}.first_pages' in proof['fields']
            if not has_first and f's{i}.selection' not in proof['fields']:
                require(unresolved and i>topics.index(unresolved['subject'])+1 and topic not in leads,
                        'Topic already attempted')
                continue
            def field(key):
                key=f's{i}.'+key
                value=stored(db,job,key)
                require(digest(value)==proof['fields'][key],'Changed earlier record')
                return value
            first=field('first_pages') if has_first else []
            pages=field('selection')['pages'] if f's{i}.selection'in proof['fields'] else first
            require(pages[:len(first)]==first,'Changed first reading')
            limit=spec['limits']['images']
            excluded=[]
            if f's{i}.english' in proof['fields']:
                english=field('english')
            else:
                require(unresolved and topic==unresolved['subject'],'Missing verified source material')
                english,pages,excluded=closed_groups(field,f's{i}',pages,limit,unresolved,proof['fields'],len(first))
            result[topic]=dict(checked=english['checked'],gaps=english['gaps'],
                               inspected=pages,excluded=excluded,leads=leads[topic],
                               groups=image_groups('s'+str(i),pages,limit,len(first)))
    return dict(job=job,receipt=digest(proof),snapshot=digest(snap),items=result)


def group_keys(pages,limit,first):
    """Batch-local image numbers restart when an investigator finishes choosing pages."""
    for name,rows in (('pending.read.',pages[:first]),('read.',pages[first:])):
        for n,group in enumerate(reading.packs(rows,limit),1):
            yield name+str(n),group


def closed_groups(field,tag,pages,limit,unresolved,fields,first=0):
    """Rebuild only fully adjudicated batches. Neither a sole reading nor an intent is evidence."""
    checked,gaps,inspected={},[],[]
    for group_name,group in group_keys(pages,limit,first):
        prefix=group_name+'.'
        key=tag+'.'+prefix+'checked'
        if key not in fields:
            excluded=[dict(doc=p['doc'],physical=p['physical'])for p in group]
            require(excluded==unresolved['pages'] and tag+'.'+prefix+'initial' not in fields,
                    'Unconfirmed packet does not match the selected page group')
            gaps.append('A submitted page group has no complete response. Do not request it again.')
            return dict(checked=checked,gaps=gaps),inspected,excluded
        record=field(prefix+'checked')
        both=reading.initial(field(prefix+'initial'),'A')|reading.initial(field(prefix+'independent'),'B')
        passages,holds=reading.accepted(record['decision'],both,record['refs'],None,fields[key])
        checked.update(passages)
        gaps.extend(dict(group=tag+'.'+group_name,gap=g)for g in holds)
        inspected.extend(group)
    raise ValueError('Missing interruption boundary')


def image_groups(tag,pages,limit,first=0):
    return {tag+'.'+group_name:{'I'+str(j):[p['doc'],p['physical']]for j,p in enumerate(group,1)}
            for group_name,group in group_keys(pages,limit,first)}


def notebook(browser, prior):
    seen=defaultdict(set)
    excluded=defaultdict(set)
    for p in prior.get('excluded',[]):
        excluded[p['doc']].add(p['physical'])
    leads=defaultdict(set)
    for p in prior['inspected']:
        seen[p['doc']].add(p['physical'])
    for p in prior['leads']:
        if p['doc']in browser.docs:
            leads[p['doc']].update(p['pages'])
    library=[]
    for key in sorted(leads.keys()|seen.keys()):
        d=browser.docs[key]
        extra=sorted(leads[key]-seen[key]-excluded[key])
        allowed=set(browser.inv.state[d]['allowed'])
        nearby=({1}|{n+offset for n in seen[key] for offset in (-1,1)}) & allowed
        clues={str(n):browser.inv.text[d].get(n,'')[:135] for n in sorted(nearby-seen[key]-leads[key]-excluded[key])}
        library.append(dict(**browser.summary(key),inspected=sorted(seen[key]),neighbors=clues,
                            excluded=sorted(excluded[key]),
                            previously_considered={str(n):browser.inv.text[d].get(n,'')[:120]for n in extra
                                                   if n in browser.inv.state[d]['allowed']}))
    passages=[dict(doc='d'+x['pages'][0]['sha'][:7],pages=[r['physical']for r in x['pages']],
                   evidence=x['english'][:520],limits=x['limits'][:250])for x in prior['checked'].values()]
    gaps=[]
    for g in prior['gaps']:
        if isinstance(g,dict):
            mapping=prior.get('groups',{}).get(g.get('group'),{})
            gaps.append(dict(images=mapping,question=str(g.get('gap',g.get('gaps',g)))[:415]))
        else:
            gaps.append(dict(images={},question=str(g)[:415]))
    return library,passages,gaps


def reopen(case,browser,topic,origin):
    library,passages,gaps=notebook(browser,origin)
    inspected={(p['doc'],p['physical'])for p in origin['inspected']}
    excluded={(p['doc'],p['physical'])for p in origin.get('excluded',[])}
    visible={entry['doc'] for entry in library}
    if origin.get('pending_pages_only'):
        # The researcher already requested these pages. Do not repeat an interrupted selection.
        queued=[dict(doc=p['doc'],pages=[n for n in p['pages']if (p['doc'],n)not in inspected|excluded])
                for p in origin['leads']]
        pairs,errors=browser.validate(queued,visible,case.limits)
        return dict(pages=[dict(doc=k,physical=n,sha=browser.inv.docs[browser.docs[k]]['sha'])
                           for k,n in pairs],gaps=errors,plan='Unseen pages requested by the earlier investigator')
    notes=dict(subject=topic,notebook=library,readings=passages,gaps=gaps,
               limits={k:case.limits[k]for k in ('pages','documents')})
    if len(encode(notes))>35000:
        for entry in passages:
            entry['evidence']=entry['evidence'][:120]
            entry['limits']=entry['limits'][:130]
        for entry in library:
            entry['neighbors']={n:text[:60] for n,text in entry['neighbors'].items()}
        for problem in gaps:
            problem['question']=problem['question'][:210]
    # An unacknowledged query plan is never resubmitted. Select from the earlier archive notebook.
    query={'searches':[]} if origin.get('skip_planning') else case.ask('reopen',REOPEN+' '+SEARCH,notes,PLAN)
    proposals=[]
    errors=[]
    shortlist={}
    for turn in range(case.limits['searches']):
        board=browser.panel(query['searches'],limit=55)
        visible.update(x['doc']for x in board['cards'])
        packet=dict(**notes,**board,rounds_remaining=case.limits['searches']-1-turn,
                    earlier_choices=proposals,additional_leads=list(shortlist.values()),corrections=errors[:12])
        budget=case.limits['characters']-len(SEARCH+REOPEN+SELECT)-750
        if len(encode(packet))>budget:
            packet['additional_leads']=[]
            for row in board['cards']:
                row['matches']={p:text[:78]for p,text in row['matches'].items()}
            if len(encode(packet))>budget:
                packet['readings']=[dict(doc=x['doc'],pages=x['pages'])for x in passages]
            if len(encode(packet))>budget:
                packet['gaps']=[]
                packet['notebook']=[{k:v for k,v in d.items() if k!='neighbors'}for d in library]
        query=case.ask('follow leads',SEARCH+' '+SELECT+' '+REOPEN,packet,CHOICE)
        fresh=[]
        repeats=[]
        for req in query['open']:
            valid=[]
            for n in req['pages']:
                if (req['doc'],n)in excluded:
                    repeats.append(f"Unavailable page {req['doc']}/{n}")
                elif (req['doc'],n)in inspected:
                    repeats.append(f"Already read {req['doc']}/{n}")
                else:
                    valid.append(n)
            if valid:
                fresh.append(dict(doc=req['doc'],pages=valid))
        pairs,errors=browser.validate(fresh,visible,case.limits)
        errors.extend(repeats)
        proposals.append(dict(pages=pairs,why=query['reason'][:460]))
        for doc,n in pairs:
            if doc not in shortlist:
                shortlist[doc]=browser.summary(doc)
        if not query['searches'] and not errors:
            break
    return dict(pages=[dict(doc=k,physical=n,sha=browser.inv.docs[browser.docs[k]]['sha'])
                       for k,n in pairs],gaps=errors,plan=query['reason'])


def context_pages(case,browser,topic,prior,selection,more,holds,tag):
    """An editor can request additional context after new independent evidence has arrived."""
    from ..contracts import obj, array, STR
    from .discovery import PICK
    pages=selection['pages']
    left=case.limits['pages']-len(pages)
    if left<=0 or (not more and 'proposed' not in prior):
        return []
    all_pages=prior['inspected']+pages
    after=dict(prior,checked=prior['checked']|more,inspected=all_pages,gaps=prior['gaps']+holds,
               groups=prior.get('groups',{})|image_groups(tag+'.pending',pages,case.limits['images']))
    library,passages,gaps=notebook(browser,after)
    occupied={p['doc']for p in pages}
    body=dict(subject=topic,notebook=library,readings=passages,gaps=gaps,remaining_pages=left,
              used_documents=sorted(occupied),additional_documents=case.limits['documents']-len(occupied))
    task=("Check the newly read material in the context of the earlier evidence. Decide which outstanding "
          "questions can actually be resolved by viewing additional pages of these same documents. "
          "Open precise physical pages for missing context, supporting dates or identifiers, outcomes, "
          "varying versions and ambiguous claims. Avoid repeating any inspected or excluded pages. "
          "Snippets only aid navigation. You may request no pages. State the outstanding problem in reason.")
    if 'proposed' in prior:
        body['provisional']=[[p['doc'],p['physical']] for p in prior['proposed']]
        task+=(" This is your final page selection. Your provisional list has not been opened. Keep, "
               "replace or drop those pages, including all pages you still want in open. Consider "
               "whether other shortlisted documents contain distinct actions you would otherwise miss.")
    if len(encode(body))+len(task)+1000>case.limits['characters']:
        body['gaps']=gaps[:16]
        body['readings']=[dict(x,evidence=x['evidence'][:155],limits=x['limits'][:95]) for x in passages]
    query=case.ask('supporting context',task,body,obj(open=array(PICK),reason=STR))
    first=[dict(doc=p['doc'],pages=[p['physical']]) for p in pages]
    skip={(p['doc'],p['physical'])for p in all_pages+prior.get('excluded',[])}
    pending=[dict(doc=v['doc'],pages=[n for n in v['pages'] if (v['doc'],n)not in skip]) for v in query['open']]
    pairs,issues=browser.validate(first+pending,{x['doc']for x in library},case.limits)
    selection['gaps'].extend(issues)
    selection['plan']+=' / '+query['reason']
    return [dict(doc=k,physical=n,sha=browser.inv.docs[browser.docs[k]]['sha'])for k,n in pairs[len(first):]]


def extend(case,browser,subject,tag,origin):
    from .study import identity, checkpoint
    from .. import evidence
    previous=dict(origin['checked'])
    for entry in previous.values():
        for p in entry['pages']:
            h=p['sha']
            case.active.add(h)
            src=case.inv.docs[case.inv.handles[h]]
            require(src['grant']==p['grant'] and evidence.render(case.root,src,p['physical'],*evidence.PROCESS)[1]
                    =={k:v for k,v in p.items()if k!='grant'}, 'Changed original evidence')
    choice=reopen(case,browser,subject,origin)
    pending=origin.get('pending_pages_only')
    more,holds=reading.read(case,subject,choice['pages'],tag+'.pending' if pending else tag)
    if pending:
        extra=context_pages(case,browser,subject,origin,choice,more,holds,tag)
        other,issues=reading.read(case,subject,extra,tag+'.context')
        choice['pages'].extend(extra)
        more.update(other)
        holds.extend(issues)
    case.keep(tag+'.extension',choice)
    checked=previous|more
    case.keep(tag+'.english',dict(checked=checked,gaps=holds,previous=digest(previous)))
    selected=dict(pages=origin['inspected']+choice['pages'],plan=choice['plan'],gaps=choice['gaps'])
    case.keep(tag+'.selection',selected)
    content,ids,issues=editorial.prepare(case,subject,checked,tag)
    value=dict(id=identity(subject),topic=subject,selection=selected,checked=checked,routing=ids,
               content=content,holds=holds+issues,earlier_gaps=origin['gaps'],excluded=origin.get('excluded',[]),reused=len(previous),
               state='requires_source_review' if content else 'incomplete')
    return checkpoint(case,tag,value)
