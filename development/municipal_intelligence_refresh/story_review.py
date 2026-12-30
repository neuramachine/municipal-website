"""Offline evidence audit of the signed study. Never makes a model call or modifies the source job."""
from collections import Counter, defaultdict
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess

from municipal_research import contracts, evidence, ledger, permit
from municipal_research.stories import runtime, sources, study
from municipal_research.contracts import digest, encode, require
from story_approval import HOME as UPDATE_OWNER, OBJECTIVE, records as approval_records


def stored(db, job, key):
    row=db.execute("select data,revision from findings where job=? and field=?", (job,key)).fetchone()
    require(row is not None, "Result not yet available: "+key)
    result=json.loads(row[0])
    require(digest(result)==row[1], "Changed result: "+key)
    return result


def job_info(db):
    row,=db.execute("select id,scope,state from jobs")
    job,scope,state=row[0],json.loads(row[1]),row[2]
    require(job==digest([4100,scope]) and scope["workflow"]=="stories" and not scope["synthetic"],
            "Different or changed story processor")
    if scope['contract']!=contracts.CONTRACT:
        # Read-only historical data. Verify the transport and model binding
        # modules from the original signed contract without importing that copy.
        require((state=='submission_unknown' or (state in ('review','partial') and scope.get('desk')))
                and permit.private(approval_records(job)/(job+'.revoked')).is_file(),
                'Different research contract')
        old,=db.execute("select body from contracts where id=?",(scope['contract'],)).fetchone()
        spec=json.loads(old)
        root=Path(db.execute("pragma database_list").fetchone()[2]).parent
        operator=root.parent/'operator'
        implementation=dict(contracts.DEFINITION['implementation'])
        for name in ('worker.py','permit.py'):
            original=spec['implementation'][name]
            if original!=implementation[name]:
                path=operator/'worker/development/municipal_intelligence_refresh/municipal_research'/name
                require(permit.file_sha(permit.private(path))==original,'Changed historical model binding')
                implementation[name]=original
        require(digest(spec)==scope['contract'] and spec==dict(contracts.DEFINITION,transport=spec['transport'],
                                                               implementation=implementation),
                'Changed historical protocol')
        require(len(spec['transport'])==64 and all(i in '0123456789abcdef' for i in spec['transport']),
                'Bad archived transport identity')
        archive=operator/'processors'/(spec['transport']+'.py')
        if not archive.exists():
            archive=operator/'worker/development/municipal_intelligence_refresh/municipal_research/preflight/transport.py'
        require(permit.file_sha(permit.private(archive))==spec['transport'],'Missing recorded transport')
    if scope['implementation']!=runtime.code():
        # Historical readback is data only. Never import an archived module or resume a changed job.
        directory=Path(db.execute("pragma database_list").fetchone()[2]).parent.parent
        version=scope['implementation']
        closed_batch=state=='partial' and scope.get('deliveries') and scope.get('desk')
        require((state in ('review','submission_unknown') or closed_batch)
                and len(version)==64 and all(k in '0123456789abcdef' for k in version),
                'Changed active story processor')
        if state in ('submission_unknown','partial'):
            require(permit.private(approval_records(job)/(job+'.revoked')).is_file(),'Interrupted job must remain closed')
        archive=permit.private(directory/'operator'/'processors'/version)
        require(digest({f.name:permit.file_sha(permit.private(f)) for f in archive.glob('*.py')})==version,
                'Missing verified historical story processor')
    return job,scope,state


def database(root):
    return closing(sqlite3.connect(permit.private(root/'research.sqlite3').as_uri()+'?mode=ro',uri=True))


def signature(job,started):
    folder=approval_records(job)
    path=permit.private(folder/(job+'.json'))
    result=subprocess.run(['/usr/bin/openssl','dgst','-sha256','-verify',str(permit.private(folder/'approver.pem')),
                           '-signature',str(permit.private(folder/(job+'.sig'))),str(path)],
                          capture_output=True,timeout=5)
    grant=sources.read(path)
    require(result.returncode==0 and digest(grant)==started['permit'],'Unverified approval')
    if folder==UPDATE_OWNER:
        b=grant['binding']
        require(b['job']==job and b['city']==4100 and b['phase']=='discovery' and
                b['mode']=='A' and b['objective']==OBJECTIVE and
                b['story_profile']==b['registration'],'Wrong standing approval purpose')
    return grant


def signed_job(root, job, scope, started):
    """Verify the original detached approval as of start. Never reactivate the revoked job."""
    grant=signature(job,started)
    if scope['contract']==contracts.CONTRACT:
        bound=permit.binding(root,job,scope)
    else:
        # job_info authenticates the old transport and all unchanged code.
        # Recompute the same workspace and permission fields with today's
        # binding logic. Only the two transport-dependent IDs are historical.
        with database(root) as db:
            closed,original,state=job_info(db)
        require((closed,original)==(job,scope) and state in ('review','submission_unknown','partial')
                and scope.get('desk') and scope['mode']=='A','Expected a closed editorial job')
        current=dict(scope,contract=contracts.CONTRACT)
        bound=permit.binding(root,digest([4100,current]),current)
        bound.update(job=job,contract=scope['contract'])
    processor=grant['binding']['processor']
    if scope.get('desk') and bound['processor']!=processor:
        # Closed data only. An edit to Collection's shared client cannot authorize another
        # request or erase a signed history. Require the exact pinned bytes for the old client.
        require(permit.private(approval_records(job)/(job+'.revoked')).is_file() and
                processor.keys()==bound['processor'].keys(), 'Missing closed processor')
        archived=permit.private(root.parent/'operator'/'processors')
        for name,key in processor.items():
            require(len(key)==64 and all(c in '0123456789abcdef' for c in key)
                    and permit.file_sha(permit.private(archived/(key+'.py')))==key,
                    'Changed client archive')
            bound['processor'][name]=key
    permit.validate(grant,bound,started['time'],False)
    return grant


def completed_topics(root,db,stamp):
    """Inspection only. A sealed interrupted run is never a complete edition or eligible parent."""
    job,scope,state=job_info(db)
    require(state=='submission_unknown' and stamp['state']==state and job==stamp['job'] and
            scope['phase'] in ('reconstruction','discovery') and stamp['originals_checked'] and
            stamp['approved_for_publication'] is False and
            stamp['ledger']==permit.file_sha(permit.private(root/'research.sqlite3')),
            'Expected an independently audited closed interruption')
    require(permit.private(approval_records(job)/(job+'.revoked')).is_file(),'The research must have stopped')
    start,=db.execute("select detail from history where stage='started'").fetchall()
    started=json.loads(start[0])
    doc=signature(job,started)
    b=doc['binding']
    file=root/'research.sqlite3'
    require(b['job']==job and b['workspace']==str(root) and b['output']==str(file) and
            b['identity']==[file.stat().st_dev,file.stat().st_ino] and b['city']==4100 and
            b['permissions']==permit.file_sha(permit.private(root/'permissions.json')) and
            b['contract']==scope['contract'] and b['implementation']==scope['implementation'] and
            doc['issued']<=started['time']<doc['expires'], 'Changed signed workspace')
    n=stamp['assignments']
    turns=db.execute('select seq,state,packet,result from turns order by seq').fetchall()
    require(len(turns)==n+1 and all(q[0]==i and q[1]=='returned' and q[3] for i,q in enumerate(turns[:n],1))
            and turns[n][0]==n+1 and turns[n][1]=='submitted' and turns[n][3] is None and
            json.loads(turns[n][2])['packet']['assignment']==stamp['unconfirmed']['assignment'],
            'Incomplete or inconsistent evidence boundary')
    records=dict(db.execute('select field,revision from findings'))
    require(records==stamp['fields'] and not {'candidate','before','receipt'}&records.keys(),
            'Unverified partial result inventory')
    topics=scope['topics']
    if scope['phase']=='discovery':
        from municipal_research.stories.followup import discovery_order
        selected=stored(db,job,'subjects')
        if scope.get('continuation'):
            data=sources.read(permit.private(root/'checked.json'))
            require(digest(data)==scope['continuation'] and data['snapshot']==scope['snapshot']
                    and not data['items'] and dict(data['pending'])==selected,'Changed discovery handoff')
            topics=list(dict(data['pending']))
        else:
            topics=list(discovery_order(db,scope,selected))
    out={}
    for i,topic in enumerate(topics,1):
        key=f's{i}'
        if key+'.story' not in records:break
        value=stored(db,job,key+'.story')
        require(topic==value['topic'] and value['state']=='requires_source_review'
                and stored(db,job,key+('.hebrew' if scope.get('language')=='he' else '.english'))['checked']==value['checked'] and
                stored(db,job,key+'.selection')==value['selection'] and
                value['id'] not in out and value['content']['cards'], 'Unfinished story')
        out[value['id']]=value
    require(out and len(out)==sum(k.endswith('.story')for k in records),'No contiguous completed stories')
    return out


class Replay:
    """Reconstruct packets from originals and stored returns. Only this offline dispatch is available."""
    ask=runtime.Study.ask

    def __init__(self,root,db,partial=False,*,editorial_prefix=False):
        self.job,self.scope,state=job_info(db)
        if editorial_prefix:
            require(partial and state=='submission_unknown' and self.scope.get('desk')
                    and not self.scope.get('remainder') and
                    permit.private(approval_records(self.job)/(self.job+'.revoked')).is_file(), 'Not a closed editorial prefix')
            observed=Path(runtime.__file__).parent
            saved=root.parent/'operator'/'processors'/self.scope['implementation']
            for module in ('incremental','hebrew','editorial','discovery','sources','packet'):
                file=module+'.py'
                require(permit.file_sha(permit.private(saved/file))==permit.file_sha(observed/file),
                        'Changed research method')
        else:
            require(self.scope['implementation']==runtime.code(),'Replay requires the exact original release')
        require(state=='review' or (partial and state in ('running','partial','failed','submission_unknown')),
                'No complete study to audit')
        self.root,self.db,self.limits=root,db,self.scope['limits']
        self.snapshot,self.inv=sources.inventory(root)
        require(self.scope['snapshot']==digest(self.snapshot)==digest(ledger.current(db)),
                'Unexpected source snapshot')
        self.checked={}
        if self.scope.get("continuation"):
            previous=sources.read(permit.private(root/'checked.json'))
            require(digest(previous)==self.scope['continuation'] and previous['snapshot']==self.scope['snapshot'],
                    'Different source research packet')
            self.checked=previous['items']
        self.active=set()
        self.seq=self.tokens=self.images=0
        self.events=defaultdict(lambda:defaultdict(list))
        self.classes=Counter()
        self.cost=Counter()
        self.threads,self.turns=set(),set()
        self.verified={}
        for stage,raw in db.execute('select stage,detail from history where job=? order by rowid',(self.job,)):
            event=json.loads(raw)
            self.events[event.get("seq",0)][stage].append(event)
        start,=self.events[0]['started']
        self.grant=signed_job(root,self.job,self.scope,start)
        self.start=start['time']
        self.end=min(self.start+self.limits['seconds'],self.grant['expires'])
        if state=='review':
            require(permit.private(approval_records(self.job)/(self.job+'.revoked')).is_file(), 'Execution not closed')

    def live(self):
        sources.check(self.snapshot,self.root,self.active)

    def dispatch(self,packet,images,rules,schema):
        row=self.db.execute("select packet,state,result,usage from turns where job=? and seq=?",
                            (self.job,self.seq)).fetchone()
        expected=dict(packet=packet,rules=rules,schema=digest(schema),contract=self.scope['contract'])
        require(row,'No complete receipt')
        require(encode(expected)==row[0],'Different evidence, task or schema at turn '+str(self.seq))
        require(row[1]=='returned','No complete receipt')
        entries=self.events[self.seq]
        intent,=entries['intent']
        got,=entries['received']
        thread,=entries['thread']
        turn,=entries['turn']
        send,=entries['dispatch']
        if 'resident_model' in self.scope:
            checked,=entries['model_checked']
            require(checked['id']==dict(self.scope['resident_model'],thread=thread['id'],turn=turn['id'])
                    and self.grant['binding']['resident_model']==self.scope['resident_model'],
                    'Missing or different resident model receipt')
        require(thread['id'] and thread['id'] not in self.threads and turn['id'] and turn['id'] not in self.turns,
                'Incomplete or reused model session')
        self.threads.add(thread['id'])
        self.turns.add(turn['id'])
        usage=json.loads(row[3])
        require(intent['assignment']==packet['assignment']==send['id'] and intent['provider']=='signed-in Codex'
                and intent['images']==len(images) and got['hash']==digest(row[2])
                and self.start<=intent['time']<=got['time']<=self.end
                and got['time']-intent['time']<=self.limits['turn_seconds']+2
                and entries['usage'] and entries['usage'][-1]['id']['totalTokens']==usage['totalTokens']
                and type(usage['totalTokens']) is int and usage['totalTokens']>0,
                'Unverified model receipt at turn '+str(self.seq))
        self.tokens+=usage['totalTokens']
        self.images+=len(images)
        self.classes[packet['role']]+=1
        self.cost[packet['role']]+=usage['totalTokens']
        require(self.tokens<=self.limits['tokens'] and self.seq<=self.limits['turns']
                and self.images<=self.limits['image_views'],'Outside approved study')
        return contracts.parse(row[2],schema,legacy=False)

    def keep(self,key,data):
        require(stored(self.db,self.job,key)==data, 'Could not reproduce '+key)
        self.verified[key]=digest(data)
        return self.verified[key]


def audit(root):
    with database(root) as db:
        db.execute('begin')
        check=Replay(root,db)
        result=study.execute(check)
        check.live()
        require(db.execute("select count(*) from turns").fetchone()[0]==check.seq and
                db.execute("select count(*) from findings").fetchone()[0]==len(check.verified),
                'Missing or unexpected work')
        return dict(result,steps=dict(check.classes),usage=dict(check.cost),image_views=check.images,
                    fields=check.verified,threads=len(check.threads),sources=len(check.active),
                    ledger=permit.file_sha(root/'research.sqlite3'),model=check.grant['profile']['model'],
                    effort=check.grant['profile']['effort'],originals_checked=True,approved_for_publication=False)


def interrupted(root):
    """Verify an exact prefix of a closed study. A sent packet never counts as a response."""
    with database(root) as db:
        db.execute('begin')
        job,scope,state=job_info(db)
        require(state=='submission_unknown' and permit.private(approval_records(job)/(job+'.revoked')).is_file(),
                'Only for closed interruptions')
        check=Replay(root,db,partial=True)
        try:
            study.execute(check)
        except ValueError as e:
            if str(e)!='No complete receipt':
                raise
        else:
            raise ValueError('Expected one interrupted packet')
        seq=check.seq
        row,=db.execute("select seq,packet,result,usage,state from turns where state!='returned'").fetchall()
        packet=json.loads(row[1])['packet']
        require(row[0]==seq and row[4]=='submitted' and row[2] is None and
                db.execute('select count(*) from turns').fetchone()[0]==seq and
                db.execute('select count(*) from findings').fetchone()[0]==len(check.verified),
                'Unexpected partial history')
        steps=check.events[seq]
        intent,=steps['intent']
        require(intent['assignment']==packet['assignment'] and not steps['received'] and
                intent['provider']=='signed-in Codex' and check.start<=intent['time']<=check.end and
                all(v['id']==packet['assignment']for v in steps['dispatch']), 'Changed unresolved assignment')
        check.live()
        return dict(job=job,state=state,ledger=permit.file_sha(root/'research.sqlite3'),fields=check.verified,
                    assignments=seq-1,tokens=check.tokens,steps=dict(check.classes),usage=dict(check.cost),
                    image_views=check.images,originals_checked=True,approved_for_publication=False,
                    unconfirmed=dict(seq=seq,role=packet['role'],assignment=packet['assignment'],
                                     submit_acknowledged=bool(steps['turn']),usage_known=False,retry=False,
                                     subject=packet.get('subject'),pages=[dict(doc=p['doc'],physical=p['physical'])
                                        for p in packet.get('pages',[])if 'doc'in p and 'physical'in p]))


def artifact(path, value):
    if path.exists():
        require(sources.read(permit.private(path))==value,'Changed evidence file '+path.name)
    else:
        sources.save(path,value)


def card_id(story,card):
    return 'c'+digest([story['id'],card])[:15]


def review_packet(root,tag,destination):
    """Only originals and claims. No prior verdicts, historical website, scores or expected items."""
    with database(root) as db:
        db.execute('begin')
        job,scope,state=job_info(db)
        require(state in ('running','review','partial','failed','submission_unknown'),'Inactive study')
        story=stored(db,job,tag+'.story')
        require(story['id']==study.identity(story['topic']), 'Topic identity changed')
        snapshot=ledger.current(db)
        require(digest(snapshot)==scope['snapshot'],'Changed source binding')
    folder=destination/tag
    folder.mkdir(mode=0o700,exist_ok=True)
    sources.check(snapshot,root,{p['sha']for x in story['checked'].values() for p in x['pages']})
    titles=story['content']
    cards=[dict(id=card_id(story,r),**{k:r[k] for k in ('kind','heading','body','date','role','support','opening') if k in r})
           for r in titles.get('cards',[])]
    require(len({r['id']for r in cards})==len(cards),'Duplicate draft copy')
    relevant=set(k for row in cards for k in row['support'])
    checked,originals={},{}
    for key,entry in story['checked'].items():
        refs=[]
        for p in entry['pages']:
            h,n=p['sha'],p['physical']
            src=snapshot['objects'][h]
            require(p['grant']==src['grant'],'Changed grant')
            handle='o'+h[:9]+'p'+str(n)
            file=folder/(handle+'.png')
            if handle not in originals:
                frame,proof=evidence.render(root,src,n,*evidence.PROCESS)
                require(proof|dict(grant=src['grant'])==p,'Image binding changed')
                if not file.exists():
                    with file.open('xb') as f:
                        import os
                        os.fchmod(f.fileno(),0o600)
                        f.write(frame)
                require(permit.file_sha(permit.private(file))==proof['image'],'Original rendering changed')
                originals[handle]=dict(**proof,path=str(file))
            require(originals[handle]['sha']==h and originals[handle]['image']==p['image'],'Different original')
            refs.append(handle)
        native=scope.get('language')=='he'
        require(native==(entry.get('language')=='he'),'Inconsistent reading language')
        label=dict(language='he') if native else dict(english=entry['english'])
        checked[key]=dict(**label,limits=entry['limits'],pages=refs,quote=entry['original'])
    require(relevant<=checked.keys(), 'Cited unavailable passage')
    values=dict(story=story['id'],topic=story['topic'],title=titles.get('title',''),
                aliases=titles.get('aliases',[]),cards=cards,passages=checked,originals=originals)
    artifact(folder/'claims.json',values)
    return values



def review_items(packet):
    return {'header':dict(title=packet['title'],aliases=packet['aliases']),
            **{c['id']:c for c in packet['cards']}}


def judgments(packet, raw, *, disputes=None):
    """Enforce review coverage, not the meaning of a passage."""
    expected=review_items(packet) if disputes is None else disputes
    require(raw['story']==packet['story'] and raw.get('method')=='independent AI'
            and raw.get('human') is False,'Different evaluation')
    require(len(raw['items'])==len(expected) and {x['id']for x in raw['items']}==set(expected),
            'Incomplete or duplicate source judgments')
    allowed={'supported','partial','unsupported','unable_to_judge'} if disputes is None else {
        'confirmed','corrected','unable_to_judge','withheld'}
    for rec in raw['items']:
        require(rec['status'] in allowed and rec['reason'].strip() and
                isinstance(rec['limits'],str) and isinstance(rec['pages'],list)
                and set(rec['pages'])<=packet['originals'].keys(),'Review needs a source and reason')
        if rec['status'] in ('supported','confirmed','corrected'):
            require(rec['pages'],'Support requires original pages')
    return {item['id']:item for item in raw['items']}


def disputes(folder, initial):
    packet=sources.read(permit.private(folder/'claims.json'))
    require(initial['packet']==digest(packet),'Changed review packet')
    independent=judgments(packet,sources.read(permit.private(folder/'independent.json')))
    return {k:dict(interpretations=[initial['items'][k],v])
            for k,v in independent.items() if v['status']!='supported'}


def provisional(story, packet):
    require(packet['story']==story['id'] and packet['topic']==story['topic'],'Unknown review topic')
    content=story['content']
    items=dict(header=dict(status='supported',reason=content['reason']))
    for card in content['cards']:
        items[card_id(story,card)]=dict(status='supported',reason=card['basis'],source=card['support'])
    require(items.keys()==review_items(packet).keys(),'Different interpretations')
    method=('Independent Hebrew original-page investigations and resolution' if story.get('language')=='he'
            else 'Independent English-only drafts and resolution')
    return dict(method=method,packet=digest(packet),
                proposal=digest(story),items=items)


def integrate(story, folder):
    """One blind visual audit for each assembled claim and one resolution for disputed claims only."""
    from municipal_research.stories import editorial
    packet=sources.read(permit.private(folder/'claims.json'))
    initial=provisional(story,packet)
    require(sources.read(permit.private(folder/'initial.json'))==initial,'Changed first review')
    for ref in packet['originals'].values():
        require(permit.file_sha(permit.private(Path(ref['path'])))==ref['image'],'Changed original image')
    independent=judgments(packet,sources.read(permit.private(folder/'independent.json')))
    contested=disputes(folder,initial)
    arbiter={}
    if contested:
        require(sources.read(permit.private(folder/'disputes.json'))==contested,'Different dispute')
        arbiter=judgments(packet,sources.read(permit.private(folder/'adjudication.json')),disputes=contested)
    else:
        require(not (folder/'adjudication.json').exists(),'Adjudication without dispute')
    if (folder/'challenge.json').exists():
        extra=sources.read(permit.private(folder/'challenge.json'))
        require(extra and not extra.keys()&contested.keys(), 'A claim cannot be adjudicated twice')
        for ident,case in extra.items():
            proof=case['new_evidence']
            require(ident in independent and independent[ident] in case['interpretations'] and
                    any(p['sha']==proof['original'] for p in packet['originals'].values())
                    and permit.file_sha(permit.private(Path(proof['render'])))==proof['image'],
                    'New original evidence is required')
        arbiter.update(judgments(packet,sources.read(permit.private(folder/'challenge-verdict.json')),disputes=extra))
    result={}
    for key,proposal in review_items(packet).items():
        opinion=independent[key]
        arb=arbiter.get(key)
        final=arb or opinion
        status=final['status'] if arb else 'confirmed'
        accepted=None
        if status=='confirmed':
            accepted=proposal
        elif status=='corrected':
            patch=arb['replacement']
            require(isinstance(patch,dict) and patch and set(patch)<=proposal.keys()-{'id','kind'},
                    'Invalid reviewed correction')
            accepted=proposal|patch
        if accepted is not None:
            if key=='header':
                require(accepted['title'].strip() and all(isinstance(v,str)for v in accepted['aliases']),
                        'Unknown title')
            else:
                require(not editorial.backed(dict(accepted,key=key),packet['passages'],None),
                        'Unsupported revised citation')
                require(all(isinstance(accepted[k],str)for k in ('heading','body','date','role')),
                        'Revised copy must be plain text')
                originals={p for k in accepted['support'] for p in packet['passages'][k]['pages']}
                require(set(final['pages']) & originals,'No cited original in the final assessment')
                if 'opening' in accepted and accepted['opening'] not in originals.intersection(final['pages']):
                    # Keep reviewed text available for study, withhold the unsupported direct link.
                    accepted=dict(accepted,opening='')
                if accepted['kind']=='connection':
                    require(len({packet['originals'][k]['sha']for k in originals})>=2,'Missing endpoint')
        result[key]=dict(id=key,initial=initial['items'][key],independent=opinion,adjudication=arb,
                         status=status,reason=final['reason'],limits=final['limits'],accepted=accepted)
    return dict(job_input=digest(packet),subject=story['id'],rows=result,review='independent AI',human=False)


def reviewed_story(story, assessment):
    """Carry only checked support into the private proposal. No cross-subject citation inheritance."""
    records=assessment['rows']
    metadata=records['header']['accepted']
    if not metadata:
        return None
    rows=[]
    for original in story['content']['cards']:
        record=records[card_id(story,original)]
        card=record['accepted']
        if card:
            rows.append(dict(card,review=digest(record)))
    keys={part for row in rows for part in row['support']}
    if not rows:
        return None
    checked={k:story['checked'][k]for k in sorted(keys)}
    return dict(id=story['id'],topic=story['topic'],**metadata,cards=rows,checked=checked,
                qualification=digest(assessment),source_job=digest(story),publication=False)


def dependencies(story):
    return {c['id']:{ref['sha']:ref['grant'] for k in c['support'] for ref in story['checked'][k]['pages']}
            for c in story['cards']}


def invalidations(stories, objects):
    """A missing or revised input holds exactly the copy that consumed it, even across editions."""
    affected={}
    for story in stories:
        for ident,grants in dependencies(story).items():
            changed=[h for h,grant in grants.items() if h not in objects or objects[h].get('sha')!=h
                     or objects[h].get('grant')!=grant or not ledger.permitted(objects[h],'inspect','research')]
            if changed:
                affected[ident]=sorted(changed)
    return affected


def result_counts(story):
    return dict(Counter(row['kind']for row in story['cards'])) if story else {}

