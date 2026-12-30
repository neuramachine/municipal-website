"""No live transport or additional signed-in turns."""
from contextlib import closing
import json
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import patch
import ledger as L
from .holdout_fixture import historical_inputs
from . import comparison as X, contract as C, direct_agent as A, document as D, sol_trial as T, store as S, workflow as W
from . import test_document as F
from .test_responses import Simulated


class Trial(TestCase):
    def test_blind_three_way_exclusions(self):
        with tempfile.TemporaryDirectory() as folder:
            view=dict(claims=[],defects=[],uncertainty=[],date_notes=[],disposition=None,decision_eligibility=None)
            views={arm:dict(view,model=arm) for arm in ('direct',*T.ARMS)}
            public=X.blind(Path(folder),'initial',views)
            self.assertEqual(set(public),set('XYZ'))
            self.assertTrue(all(v==view for v in public.values()))
        checks={stage:{k:dict(metadata=dict(title='hit',issuer='hit',date='miss',role='hit'))
                       for k in public} for stage in ('initial','final')}
        checks['final']['Y']['metadata']['issuer']='unresolved'
        ref=dict(confirmed=['title','issuer','date'])
        self.assertEqual(T.comparable_fields(ref,checks),['title','date'])

    @skipUnless((T.ROOT/'31850/assessment.json').is_file(),'Complete private comparison unavailable')
    def test_saved_trial_accounting(self):
        self.enterContext(historical_inputs())
        result=T.summarize()
        self.assertEqual([d['id'] for d in result['documents']],list(T.IDS))
        self.assertLessEqual(result['api_nanousd'],sum(result['budget']['reserved'].values()))
        self.assertEqual(result['unique_api_responses'],sum(result['aggregate'][a]['usage']['requests'] for a in T.ARMS))
        for r in result['aggregate'].values():
            self.assertEqual(r['tokens'],r['usage']['input']+r['usage']['output'])
            for scores in r['scores'].values():
                self.assertEqual(scores['counts']['metadata_total'],sum(len(d['scored_fields']) for d in result['documents']))
        for d in result['documents']:
            for p in d['files']:
                self.assertTrue(Path(p).is_absolute() and Path(p).is_file())
        self.assertIsNone(result['subscription_dollars'])

    @skipUnless((X.ROOT/'standard.sqlite3').is_file(),'Old private failures unavailable')
    def test_replay_structural_failures(self):
        rejected=0
        with closing(L.connect(X.ROOT/'standard.sqlite3','ro')) as db:
            for i in T.IDS:
                old=S.packet(db,i)
                with closing(L.connect(S.ROOT/'holdout.sqlite3','ro')) as src:
                    new=D.organize(S.packet(src,i),profile=D.SPLIT)
                readings={}
                for row in db.execute('SELECT * FROM requests WHERE doc=?',(i,)):
                    sid=row['section']
                    raw=json.loads(row['answer'])
                    C.check(raw,C.read_schema(old['sections'][sid]))
                    for c in raw['claims']:
                        if c['field']=='topic':
                            try:
                                D.topic_core(c['value'])
                            except ValueError:
                                rejected+=1
                    converted=D.split_reading(raw)
                    self.assertEqual(raw,json.loads(row['answer']))
                    C.check(converted,C.read_schema(new['sections'][sid]))
                    readings.setdefault(sid,{})[row['stage']]=converted
                r=C.resolve(new,readings)
                self.assertFalse(r['merge_authorized'] or r['decision_extraction_authorized'])
                self.assertEqual('held',r['state'])
                for sid,a in readings.items():
                    C.body(new,'adjudicate',a,W.models(),sid)
        self.assertEqual(36,rejected)

    def test_bad_identifier_not_accepted_as_description(self):
        a=F.pair()
        for v in a.values():
            F.field(v,'topic').update(value='not.registered',detail='culture')
        r=C.resolve(F.source(),dict(s0001=a))
        self.assertEqual('held',r['state'])
        self.assertEqual([],r['label']['topics'])

    def test_document_limits_and_effort(self):
        p=F.source()
        for stage in C.READS:
            bodies=[C.body(p,stage,{},W.models(effort=e)) for e in T.ARMS]
            self.assertEqual([b.pop('reasoning')['effort'] for b in bodies],list(T.ARMS))
            self.assertEqual(bodies[0],bodies[1])
        cap=W.preflight(p,W.models(),transport='standard')['limits']['s0001/adjudicate']
        self.assertEqual(cap[1],W.reserve(A.MODEL,cap[0],C.DOCUMENT_LIMIT['adjudicate'],'standard'))

    def test_ledger_isolation(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(T,'ROOT',Path(folder.name)/'comparison'))
        self.enterContext(patch.object(X,'packets',return_value=iter(F.source(i) for i in T.IDS)))
        self.enterContext(patch.object(W,'recheck',lambda p:None))
        api=Simulated()
        amounts=T.prepare(api,X.CAP)
        self.assertFalse(api.remote)
        self.assertEqual(8,len(api.calls))
        self.assertLess(sum(amounts.values()),X.CAP)
        for effort in T.ARMS:
            with closing(T.connect(effort)) as db:
                T.validate(db,T.IDS[0],effort)
                for i,e in [(27125,effort),(T.IDS[0],'low' if effort=='medium' else 'medium')]:
                    with self.assertRaises(ValueError):
                        T.validate(db,i,e)
        with self.assertRaises(FileExistsError):
            T.prepare(api,X.CAP)

    def test_forbidden_operations_still_fail(self):
        class Client:
            pending=[]
            def call(self,method,args):
                if method=='account/read':
                    return dict(account=dict(type='chatgpt'))
                if method=='model/list':
                    return dict(data=[dict(model=A.MODEL,supportedReasoningEfforts=[dict(reasoningEffort='low')])])
                if method=='thread/start':
                    assert args['environments']==[] and args['sandbox']=='read-only'
                    assert not args['allowProviderModelFallback'] and not args['config']['features']['shell_tool']
                    assert args['dynamicTools']==[A.TOOL]
                    return dict(model=A.MODEL,modelProvider='openai',thread=dict(id='th'))
                return dict(turn=dict(id='tu'))
            def read(self):
                return dict(method='item/completed',params=dict(threadId='th',turnId='tu',item=dict(type='commandExecution')))
        with self.assertRaisesRegex(ValueError,'Unexpected agent operation'):
            A.interact(Client(),'.',None,'test',{},lambda *args:None)
