"""Private Hebrew questions in the incremental research workflow.

Each request gets only the original pages available for this subject at that
arrival. The signed ledger stores proposals, never approves them for a Reader.
"""
from ..contracts import STR, INT, array, choice, obj, require, digest
from . import hebrew

TASK = """Act as a municipal investigator for residents. Write precise, plain Hebrew. Examine the
original images yourself. They are a limited selection. Arrival order is simulated. Printed event,
effective, publication, deadline and retrieval dates have different meanings. State which is which.
Do not assume absence in the material proves anything did not happen. Avoid implying that historic
opportunities are current. Look for practical consequences, conditions, contradictions and omissions.
Tell the reader something worth knowing, and be willing to find that nothing changed. Do not treat
nearby areas, related initiatives, amounts or similarly named actions as identical without evidence.
Define the basis, units and period for any comparison. Use the exact source scale. Support location
or impact only to the precision shown. Distinguish the stage reached from outcomes still unproven.

For each question, supply the best short answer, who would care and why, the remaining gap, what
to check next and one short, polite inquiry to the council. Find an additional useful question
and answer if possible. Preserve qualifications. Give short verbatim Hebrew anchors for each
consequential part using the attached P handles. Include earlier supporting pages too. Do not
include page numbers as facts or quote names of private people. State limits on partial evidence.
Compare all pages with the earlier pages alone. Judge EACH question separately. A notice is
appropriate only for a material change to this answer or to what the resident could do then.
Use baseline for first coverage. Explain alerts and silence. Summarize how the new evidence affects
the timeline and why it matters to the explicit interests in perspectives. Rank relevance on merit,
urgency and practical impact, independent of volume. Skip a poor match. Never infer personal traits.
If essential context is missing, you may request more physical pages in these files, up to room.
Return only requests and a reason in that case, no draft answers. With room zero, give your best
supported answer or explicitly hold it. Do not guess. Evidence handles belong only to this packet."""

def schema(questions, interests, pages, files):
    quote=obj(page=choice(*pages),quote=STR)
    question=obj(key=choice(*questions),answer=STR,importance=STR,unknown=STR,
                 action=STR,inquiry=STR,lead=STR,related_question=STR,related_answer=STR,
                 change=STR,notice=choice('baseline','inform','correct','silent','hold'),
                 reason=STR,support=array(quote))
    return obj(requests=array(obj(file=choice(*files),physical=INT)),
               reason=STR,headline=STR,when=STR,location=STR,answers=array(question),
               recommend=array(obj(interest=choice(*interests),
                                   value=choice('high','medium','skip'),why=STR)))


def capacity(desk, limits):
    """A resident assignment may narrow, never expand, the normal signed batch."""
    require(desk.get('knowledge')==1 and not set(desk)&{
            'focus','archive_research','subject_research','navigation','references','background'},
            'Use an isolated resident investigation')
    scope=desk['resident_questions']
    require(set(scope)=={'interests','arrivals'} and 1<=len(scope['interests'])<=8
            and set(scope['arrivals'])==set(desk['documents']),'Unbound resident scope')
    seen=set()
    for group in desk['deliveries']:
        for h in group:
            item=scope['arrivals'][h]
            require(set(item)=={'subject','sources'} and item['subject'] in desk['subjects']
                    and h in item['sources'] and set(item['sources'])<=(seen|{h}),
                    'Source not available at this arrival')
            topic=desk['subjects'][item['subject']]
            require(set(topic)=={'title','questions'} and 1<=len(topic['questions'])<=6,
                    'Provide neutral questions without existing answers')
            for nums in item['sources'].values():
                require(isinstance(nums,list) and 0<len(set(nums))==len(nums) and
                        all(type(n) is int and n>0 for n in nums),'Invalid page selection')
            require(sum(map(len,item['sources'].values()))<=limits['images'],'Too many images')
        seen.update(group)
    needed={(doc,n) for a in scope['arrivals'].values() for doc,pp in a['sources'].items() for n in pp}
    require(len(needed)<=limits['pages'],'Too many original pages')
    return dict(limits,turns=min(limits['turns'],2*len(seen)))


def select(case, sources):
    rows=[]
    for h, nums in sources.items():
        doc=case.inv.handles[h]
        for n in nums:
            require(n in case.inv.state[doc]['allowed'],'Original page unavailable')
            rows.append(dict(doc='d'+h[:7],sha=h,physical=n))
    return rows


def assess(case, tag, h, topic, interests, selected, room):
    """A single optional evidence request precedes the final judgment. No resubmission."""
    lookup={'d'+p['sha'][:7]:p['sha'] for p in selected}
    require(len(lookup)==len({p['sha'] for p in selected}),'Ambiguous file handle')
    extra=[]
    for slots in (room,0):
        pages=selected+extra
        refs,media,descriptions=hebrew.originals(case,pages)
        for key,page in descriptions.items():
            page['arrival']='new' if refs[key]['sha']==h else 'earlier'
        body=dict(subject=topic['title'],questions=topic['questions'],perspectives=interests,
                  pages=descriptions,room=slots)
        response=case.ask('resident investigation' if not extra else 'resident context',
                          TASK,body,schema(topic['questions'],interests,refs,lookup),media)
        if not response['requests']:
            break
        requested=response['requests']
        if not slots or len(requested)>slots or response['answers']:
            break
        seen={(p['doc'],p['physical'])for p in selected}
        for p in requested:
            doc,n=p['file'],p['physical']
            if (doc,n) in seen or n not in case.inv.state[case.inv.handles[lookup[doc]]]['allowed']:
                break
            extra.append(dict(sha=lookup[doc],doc=doc,physical=n))
            seen.add((doc,n))
        if len(extra)!=len(requested):
            extra=[]
            break
        case.keep(tag+'.request',response)
    keys=[a['key'] for a in response['answers']]
    held=[k for k in topic['questions'] if keys.count(k)!=1 or response['requests'] or
          not any(a['key']==k and a['support'] and a['answer'].strip() and a['reason'].strip()
                  and all(s['quote'].strip() for s in a['support']) and a['notice']!='hold'
                  for a in response['answers'])]
    return dict(pages=refs,proposal=response,held=held,extra=len(extra))


def execute(case,desk):
    from . import series,runtime
    require(case.limits==series.capacity(desk,dict(runtime.LIMITS,images=16)),
            'Changed resident budget')
    scope=desk['resident_questions']
    briefs=scope['arrivals']
    base={(d,n) for b in briefs.values() for d,pp in b['sources'].items() for n in pp}
    spare=case.limits['pages']-len(base)
    journal=[]
    history={}
    for i,group in enumerate(desk['deliveries'],1):
        topics=[]
        for j,h in enumerate(group,1):
            item=briefs[h]
            subject=item['subject']
            tag=f'r{i}_{j}'
            selected=select(case,item['sources'])
            room=min(spare,case.limits['images']-len(selected),4)
            # Reserve the originally assigned pages even if all optional requests are used.
            result=assess(case,tag,h,desk['subjects'][subject],scope['interests'],selected,room)
            spare-=result['extra']
            version=case.keep(tag,dict(result,subject=subject,original=h,previous=history.get(subject)))
            history[subject]=version
            topics.append(dict(tag=tag,subject=subject,version=version,holds=result['held']))
        entry=dict(number=i,documents=group,inspected=group,topics=topics,unassigned=[])
        case.keep('delivery'+str(i),entry)
        journal.append(entry)
    receipt=dict(job=case.job,phase='resident questions',revision=digest(history),deliveries=journal,
                 topics=len(history),assignments=case.seq,tokens=case.tokens,unassigned=[],
                 state='requires_independent_review',publication=False,decision_admission=False,mode='private')
    case.keep('receipt',receipt)
    return receipt
