"""One signed continuation after a failed local permit check. Never repeat a provider dispatch."""
from contextlib import contextmanager
import json
from pathlib import Path

from .. import permit
from ..contracts import digest,require
from . import incremental,sources


def boundary(db,job,stamp):
    """An intent alone is insufficient. Require the specific local guard failure and no client activity."""
    state,reason=db.execute('select state,reason from jobs where id=?',(job,)).fetchone()
    seq=stamp['assignments']+1
    pending=stamp['unconfirmed']
    require(state==stamp['state']=='submission_unknown' and reason=='No signed-in execution grant'
            and seq==pending['seq'] and pending['submit_acknowledged'] is False and pending['retry'] is False,
            'A submitted, ambiguous or different failure cannot continue')
    steps=db.execute("select stage,detail from history where job=? and json_extract(detail,'$.seq')=?",
                     (job,seq)).fetchall()
    require(len(steps)==1 and steps[0][0]=='intent' and
            json.loads(steps[0][1])['assignment']==pending['assignment'],'Possible client dispatch')
    rows=db.execute('select seq,state,result,usage,packet from turns where job=? order by seq',(job,)).fetchall()
    require(len(rows)==seq and all(n==i and s=='returned' and raw and usage
            for i,(n,s,raw,usage,_) in enumerate(rows[:-1],1)) and
            tuple(rows[-1][:4])==(seq,'submitted',None,None)
            and json.loads(rows[-1][4])['packet']['assignment']==pending['assignment'],
            'Unresolved provider history')
    require(dict(db.execute('select field,revision from findings where job=?',(job,)))==stamp['fields']
            and not {'receipt','candidate','before'} & stamp['fields'].keys(), 'Different saved work')


@contextmanager
def prior(path):
    import story_review
    root=permit.private(Path(path))
    folder=root.parent/('review-'+root.name.removeprefix('case-'))
    stamp=sources.read(permit.private(folder/'interrupted.json'))
    require(stamp['ledger']==permit.file_sha(permit.private(root/'research.sqlite3'))
            and stamp['originals_checked'] and stamp['approved_for_publication'] is False,
            'Changed source audit')
    with story_review.database(root) as db:
        db.execute('begin')
        replay=story_review.Replay(root,db,partial=True,editorial_prefix=True)
        require(replay.job==stamp['job'] and replay.scope['phase']=='discovery','Unrelated source audit')
        boundary(db,replay.job,stamp)
        yield replay,stamp


def certificate(path):
    """Bind the sealed prefix and remaining original allowance to a new, separately signed job."""
    with prior(path) as (replay,stamp):
        remaining=dict(replay.limits)
        for field,used in (('turns','assignments'),('tokens','tokens'),('image_views','image_views')):
            remaining[field]-=stamp[used]
        return dict(case=str(path),job=replay.job,proof=digest(stamp),snapshot=replay.scope['snapshot'],
                    profile=replay.scope['story_profile'],desk=replay.scope['desk'],
                    processor=replay.grant['binding']['processor'],limits=remaining,deadline=replay.end)


def validate(spec,record):
    require(spec['phase']=='discovery' and not spec['arrivals'] and not spec.get('continuation')
            and spec['snapshot']==record['snapshot'] and spec['story_profile']==record['profile']
            and spec.get('desk')==record['desk'] and spec['limits']==record['limits'],
            'Changed documents, research settings or unspent allowance')


class Carry:
    """Recompute every prior input and result from the originals. New requests use the new permit only."""
    def __init__(self,case,old,stamp):
        self.case,self.old,self.stamp=case,old,stamp
        self.crossed=False

    def __getattr__(self,k):
        return getattr(self.case,k)

    def keep(self,key,value):
        if not self.crossed:
            self.old.keep(key,value)
        return self.case.keep(key,value)

    def ask(self,*args):
        if not self.crossed:
            if self.old.seq<self.stamp['assignments']:
                return self.old.ask(*args)
            require(self.old.verified==self.stamp['fields'] and self.old.tokens==self.stamp['tokens']
                    and self.old.images==self.stamp['image_views'], 'Incomplete receipt reconstruction')
            # Offline Replay checks the exact original packet, schema, image hashes and role
            # before reporting that the local intent had no response.
            try:
                self.old.ask(*args)
            except ValueError as exc:
                if str(exc)!='No complete receipt':
                    raise
            else:
                raise ValueError('Provider response already exists')
            require(self.old.seq==self.stamp['unconfirmed']['seq'],'Different first unstarted task')
            self.crossed=True
            self.case.keep('prior_receipts',dict(job=self.old.job,proof=digest(self.stamp),
                           assignments=self.stamp['assignments'],tokens=self.old.tokens,images=self.old.images))
        return self.case.ask(*args)


def execute(case):
    record=case.scope['remainder']
    validate(case.scope,record)
    require(record==certificate(record['case']) and case.grant['binding']['processor']==record['processor'],
            'Previous processor or job changed')
    with prior(record['case']) as (old,stamp):
        run=Carry(case,old,stamp)
        result=incremental.execute(run)
        require(run.crossed and case.seq and not old.threads.intersection(getattr(case,'threads',set())),
                'Missing independent continuation')
        return result
