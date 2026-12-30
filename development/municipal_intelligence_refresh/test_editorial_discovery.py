"""No login, inference, or website access."""
import unittest
import sqlite3
from unittest.mock import patch
from types import SimpleNamespace
from municipal_research import contracts as c
from municipal_research.stories import incremental as inc, runtime, remainder

def card(title,key='P1'):
    return dict(kind='milestone',heading=title,body='תאריך ההגשה שונה',date='',role='',
                support=[dict(page=key,quote='מועד ההגשה')],opening=key)

def draft(cards,**edits):
    return dict(dict(title='שינוי במועד',aliases=['מועד'],action='extend',target='T1',
                     anchors=['E1'],cards=cards,reason='הבהרה חדשה'),**edits)

def pair():
    return dict(agreed=[dict(take='B1',compared=['A1','B1'],basis='same meaning')],
                disputed=[],context=[],reason='No different facts')

class Case:
    def __init__(self,answers):
        self.limits=runtime.LIMITS
        self.answers=iter(answers)
        self.calls=[]
        self.saved={}
    def ask(self,role,task,body,spec,images=None):
        self.calls.append((role,body,list(images or {})))
        return c.parse(c.encode(next(self.answers)),spec,legacy=False)
    def keep(self,k,v):
        self.saved[k]=v
        return c.digest(v)


class IncrementalTests(unittest.TestCase):
    def setUp(self):
        self.groups=dict(T1=dict(title='מועדים',id='katzrin/calendar',
            events=dict(E1=dict(id='event-A',title='ידיעה',date='2022',text='earlier',sha='old',pages=[1])),
            questions={}))
        self.row=dict(near=['T1'],pages=[dict(sha='g',doc='d1')])
        self.one=draft([card('א')])
        self.two=draft([card('ב')])
    def run_test(self,*answers):
        case=Case(answers)
        refs={k:dict(sha='a'*64,physical=i,grant='good')for i,k in enumerate(('P1','P2'),1)}
        with patch.object(inc.hebrew,'originals',return_value=(refs,{'P1':b'a','P2':b'b'},dict(P1={},P2={}))):
            data=inc.investigate(case,'s1','calendar',self.row,dict(subjects=self.groups))
        self.assertEqual(case.calls[0],case.calls[1])
        return case,data
    def test_semantic_agreement_avoids_visual_resubmission(self):
        case,(quotes,copy,p,gaps)=self.run_test(self.one,self.two,pair())
        self.assertEqual(len(case.calls),3)
        self.assertFalse(case.calls[-1][-1] or gaps)
        self.assertEqual(p['target'],'katzrin/calendar')
        self.assertEqual(p['anchors'],['event-A'])
        self.assertEqual(len(quotes),1)
        self.assertEqual(copy['cards'][0]['heading'],'ב')
    def test_visual_resolution_receives_only_pending_and_requested_context(self):
        self.one['cards'].append(card('ג','P2'))
        result=draft([dict(take='A2',compared=['A2'],basis='shown')])
        case,(_,copy,_,gaps)=self.run_test(self.one,self.two,pair(),result)
        self.assertEqual(list(case.calls[-1][1]['proposals']),['A2'])
        self.assertEqual(case.calls[-1][2],['P2'])
        self.assertEqual(len(copy['cards']),2)
        self.assertFalse(gaps)
        case,_=self.run_test(self.one,self.two,dict(pair(),context=['P1']),result)
        self.assertEqual(case.calls[-1][2],['P1','P2'])
    def test_algorithm_cannot_invent_coverage_from_one_side(self):
        align=pair()
        align['agreed'][0]['compared']=['B1']
        case,(_,copy,_,_)=self.run_test(self.one,self.two,align,draft([]))
        self.assertFalse(copy)
        self.assertEqual(set(case.calls[-1][1]['proposals']),{'A1','B1'})
    def test_target_dispute_requires_source_resolution(self):
        self.two.update(target='',action='new',anchors=[])
        decision=dict(action='uncertain',target='',anchors=[],reason='Two jurisdictions')
        case,(_,copy,p,_)=self.run_test(self.one,self.two,pair(),decision)
        self.assertEqual(case.calls[-1][2],['P1','P2'])
        self.assertEqual(p['action'],'uncertain')
        self.assertFalse(copy)
    def test_new_and_unchanged(self):
        v=draft([],action='unchanged')
        case,(quotes,copy,p,why)=self.run_test(v,v)
        self.assertEqual(len(case.calls),2)
        self.assertFalse(quotes or copy)
        self.assertEqual(p['action'],'unchanged')
        v=draft([card('חדש')],action='new',target='',anchors=[])
        case,(_,copy,p,_)=self.run_test(v,v,pair())
        self.assertTrue(copy)
        self.assertEqual(p['target'],'')
    def test_correction_must_have_a_real_target(self):
        for row in (dict(self.one,anchors=['unknown']),dict(self.one,action='correct',anchors=[]),
                    dict(self.one,target='T2'),dict(self.one,action='new')):
            self.assertIsNone(inc.placement(row,self.groups))
        self.assertEqual(inc.placement(dict(self.one,action='correct'),self.groups)['anchors'],['event-A'])
    def test_anchor_agreement_is_local(self):
        case,(_,copy,p,_)=self.run_test(self.one,dict(self.two,anchors=[]),pair())
        self.assertFalse(p['anchors'] or copy['anchors'])
    def test_same_words_cannot_bypass_invalid_citation(self):
        one=draft([dict(card('א'),opening='P2')])
        case,(_,copy,p,_)=self.run_test(one,self.two,pair(),draft([]))
        self.assertIn('A1',case.calls[-1][1]['errors'])
        self.assertFalse(copy)
    def test_signed_snapshot_excludes_alternative_use(self):
        with patch.object(runtime.worker,'registered_profile',return_value=({'model':'m'},None)), \
             patch.object(runtime.sources,'inventory',return_value=({},SimpleNamespace(handles={}))):
            with self.assertRaisesRegex(ValueError,'isolated editorial'):
                runtime.plan(None,['topic'],'reconstruction',None,desk={})


class ResumeTests(unittest.TestCase):
    def test_offline_replay_is_installed_from_the_checked_source_tree(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import story_worker_copy as copy
        from municipal_research.stories import sources
        with TemporaryDirectory() as tmp,patch('story_approval.WORK',Path(tmp).resolve()):
            files=copy.prepare(Path(tmp).resolve()/'operator/worker')
            with self.assertRaisesRegex(ValueError,'Checkout changed'):
                copy.retain_release(dict(files,other='untrusted'))
            receipt=copy.retain_release(files)
            self.assertEqual(sources.read(receipt)['files'],files)
            self.assertEqual(receipt.parent.name,c.digest(files))
            self.assertEqual(copy.retain_release(files),receipt)
            victim=receipt.parent/'worker'/next(iter(files))
            victim.unlink()
            with self.assertRaisesRegex(ValueError,'Different installed'):
                copy.retain_release(files)

    def test_worker_copy_matches_the_client_and_excludes_private_state(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from story_worker_copy import prepare
        from municipal_research import permit
        with TemporaryDirectory() as tmp:
            tree=Path(tmp).resolve()/'operator/worker'
            copied=prepare(tree)
            self.assertTrue(all(k.endswith('.py') for k in copied))
            self.assertTrue(all(permit.file_sha(tree/k)==v for k,v in copied.items()))
            for k in ('ledger.py','codex_plan.py'):
                sha=permit.file_sha(permit.CLIENT/k)
                self.assertEqual(permit.file_sha(tree.parent/'processors'/(sha+'.py')),sha)
            with self.assertRaises(ValueError):
                prepare(tree)

    def setUp(self):
        self.journal=sqlite3.connect(':memory:')
        self.addCleanup(self.journal.close)
        self.journal.executescript("""
            CREATE TABLE jobs(id,state,reason);
            CREATE TABLE history(job,stage,detail);
            CREATE TABLE turns(job,seq,state,result,usage,packet);
            CREATE TABLE findings(job,field,revision);
            INSERT INTO jobs VALUES('old','submission_unknown','No signed-in execution grant');
            INSERT INTO turns VALUES('old',1,'returned','a','b','{}');
            INSERT INTO turns VALUES('old',2,'submitted',null,null,'{"packet":{"assignment":"waiting"}}');
            INSERT INTO history VALUES('old','intent','{"seq":2,"assignment":"waiting"}');
            INSERT INTO findings VALUES('old','s1.draft','old-revision');
        """)
        self.stamp=dict(state='submission_unknown',assignments=1,tokens=5,image_views=2,
              fields={'s1.draft':'old-revision'},
              unconfirmed=dict(seq=2,assignment='waiting',submit_acknowledged=False,retry=False))

    def verify(self):
        return remainder.boundary(self.journal,'old',self.stamp)

    def test_guard_failure_is_not_permission_to_repeat_a_request(self):
        self.verify()
        for stage in ('thread','dispatch','turn','usage','received','transport_failure'):
            self.journal.execute('insert into history values(?,?,?)',('old',stage,c.encode(dict(seq=2))))
            with self.assertRaisesRegex(ValueError,'Possible client dispatch'):
                self.verify()
            self.journal.rollback()

    def test_changed_failure_or_unconfirmed_call_is_not_resumable(self):
        for cmd in ("update jobs set reason='timeout'", "update turns set usage='x' where seq=2",
                    "update findings set revision='altered'",'delete from history',
                    "update turns set state='returned' where seq=2"):
            self.journal.execute(cmd)
            with self.assertRaises(ValueError):
                self.verify()
            self.journal.rollback()

    def test_no_new_topic_or_larger_allowance(self):
        v=dict(snapshot='s',limits={'tokens':25},story_profile='m',phase='discovery',desk='p',arrivals=[])
        bound=dict(snapshot='s',limits={'tokens':25},profile='m',desk='p')
        remainder.validate(v,bound)
        for altered in (dict(desk='q'),dict(story_profile='other'),dict(snapshot='more'),dict(phase='arrival'),
                        dict(arrivals=['other']),dict(limits={'tokens':26})):
            with self.assertRaises(ValueError):
                remainder.validate(v|altered,bound)

    def test_new_worker_receives_only_never_submitted_task(self):
        old=SimpleNamespace(seq=0,tokens=5,images=2,verified=self.stamp['fields'],job='old')
        def read(prompt):
            old.seq+=1
            if old.seq==1:return 'saved'
            if prompt!='second':raise ValueError('Changed packet')
            raise ValueError('No complete receipt')
        old.ask=read
        sent=[]
        new=SimpleNamespace(ask=sent.append,keep=lambda k,v:None)
        wrapper=remainder.Carry(new,old,self.stamp)
        self.assertEqual(wrapper.ask('first'),'saved')
        self.assertEqual(sent,[])
        wrapper.ask('second')
        self.assertEqual(sent,['second'])
        old.seq=1
        with self.assertRaisesRegex(ValueError,'Changed packet'):
            remainder.Carry(new,old,self.stamp).ask('third')
        self.assertEqual(sent,['second'])
