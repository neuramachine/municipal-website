"""Offline checks for bounded resident research. No device, credentials or dispatch."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import story_approval as approval
from municipal_research import permit
from municipal_research.contracts import digest
from municipal_research.stories import resident, runtime, series, sources


def brief():
    one, two = 'a'*64, 'b'*64
    return dict(knowledge=1, deliveries=[[one], [two]], documents={one:{}, two:{}},
                subjects=dict(topic=dict(title='One subject', questions=dict(first='What?', other='Why?'))),
                resident_questions=dict(interests=dict(moving='Services'),
                    arrivals={one:dict(subject='topic', sources={one:[1]}),
                              two:dict(subject='topic', sources={one:[1], two:[2]})}))


class Study:
    job = 'isolated'
    scope = {}
    tokens = 0

    def __init__(self, desk):
        self.active, self.out, self.calls, self.seq = set(), {}, [], 0
        self.limits = series.capacity(desk, runtime.LIMITS)
        files = list(desk['documents'])
        self.inv = SimpleNamespace(handles={h:h for h in files}, docs={h:dict(sha=h,grant='grant') for h in files},
            state={h:dict(total=4, allowed={1,2,3,4}) for h in files})
        self.root = None

    def ask(self, role, task, body, schema, media):
        self.seq += 1
        self.calls.append((deepcopy(body), sorted(media)))
        if self.seq == 1:
            return dict(requests=[dict(file=body['pages']['P1']['file'],physical=2)], answers=[])
        return dict(requests=[], answers=[dict(key=k, answer='hidden previous reading', reason='original',
            support=[dict(page='P1',quote='literal')], notice='hold' if k=='other' else 'silent')
            for k in body['questions']])

    def keep(self, key, data):
        self.out[key] = data
        return digest(data)


def render(root, src, n, *args):
    return b'page', dict(sha=src['sha'],physical=n)


class ResidentRun(unittest.TestCase):
    def test_resident_model_is_scoped_and_cannot_fall_back(self):
        from municipal_research import worker
        from municipal_research.preflight import transport
        fixed=dict(model='gpt-6.3-astra',effort='medium')
        job=dict(resident_model=fixed,language='checked-English-to-Hebrew',phase='discovery',
                 mode='A',desk='case',deliveries=[['original']],workflow='stories',story_profile='registered')
        self.assertTrue(worker.resident_assignment(job))
        self.assertFalse(worker.resident_assignment({}))
        for change in (dict(resident_model=dict(fixed,effort='low')),dict(language='he'),
                       dict(workflow='other'),dict(story_profile=None),dict(phase='arrival'),dict(mode='B')):
            with self.assertRaises(ValueError):
                worker.resident_assignment(dict(job,**change))
        normal=transport.isolate({})
        self.assertEqual((normal['model'],normal['config']['model_reasoning_effort']),('gpt-6.2-sol','low'))
        editorial=transport.isolate({},**fixed)
        self.assertFalse(editorial['allowProviderModelFallback'])
        self.assertEqual((editorial['model'],editorial['config']['model_reasoning_effort']),
                         ('gpt-6.3-astra','medium'))
        thread=dict(fixed,provider='openai',tier='default',isolated=True,ephemeral=True,instructions=0,
                    context_empty=True,cwd_match=True,roots_local=True,read_only=True,approvals='never')
        transport.require_isolated(thread,**fixed)
        for change in (dict(model=normal['model']),dict(effort='low'),dict(read_only=False),dict(ephemeral=False)):
            with self.assertRaises(ValueError):
                transport.require_isolated(dict(thread,**change),**fixed)

    def test_resident_grant_rejects_different_model(self):
        from municipal_research import worker
        expected=dict(resident_model=worker.RESIDENT_MODEL)
        spec=dict(binding=expected,issued=1,expires=3,pair='0'*64,
                  profile=dict(worker.RESIDENT_MODEL,binary='/test',binary_sha256='1'*64,
                               account_sha256='2'*64,proxy_port=9876),
                  preflight=dict(account=True,isolated=True,images=True,restricted_egress=True,
                                 tools_disabled=True,usage=True))
        self.assertIs(permit.validate(spec,expected,2,False),spec)
        for change in (dict(model='gpt-6.2-sol'),dict(effort='low')):
            with self.assertRaisesRegex(ValueError,'Different resident model'):
                permit.validate(dict(spec,profile=dict(spec['profile'],**change)),expected,2,False)

    def test_one_context_request_and_no_future_access(self):
        desk = brief()
        run = Study(desk)
        with patch.object(resident.hebrew.evidence, 'render', render):
            result = resident.execute(run, desk)
        self.assertEqual([len(m) for _,m in run.calls], [1,2,2])
        self.assertEqual(result['state'], 'requires_independent_review')
        self.assertFalse(result['publication'] or result['decision_admission'])
        self.assertNotIn('d'+'b'*7, str(run.calls[:2]))
        self.assertNotIn('hidden previous reading', str(run.calls))
        self.assertEqual(run.out['r1_1']['held'], ['other'])
        self.assertEqual(run.out['r2_1']['previous'], digest(run.out['r1_1']))
        self.assertEqual({p['arrival'] for p in run.calls[-1][0]['pages'].values()}, {'earlier','new'})

    def test_no_repeat_future_or_answer_hints(self):
        def check(desk):
            with self.assertRaises(ValueError):
                series.capacity(desk, runtime.LIMITS)
        d = brief()
        d['resident_questions']['arrivals']['a'*64]['sources']['b'*64] = [2]
        check(d)
        d = brief()
        d['deliveries'][-1].append('a'*64)
        check(d)
        d = brief()
        d['subjects']['topic']['answer'] = 'hint'
        check(d)
        check(dict(brief(), background={}))
        check(dict(brief(), references=[]))

    def test_no_invalid_or_surplus_pages(self):
        for pages in ([0], [1,1], ['2'], list(range(1,18)), [True]):
            with self.subTest(pages=pages):
                d=brief()
                d['resident_questions']['arrivals']['a'*64]['sources']['a'*64]=pages
                with self.assertRaises(ValueError):
                    series.capacity(d, runtime.LIMITS)
        desk=brief()
        limits=series.capacity(desk, runtime.LIMITS)
        self.assertEqual(limits['turns'], 4)
        with self.assertRaises(ValueError):
            resident.select(Study(desk), {'a'*64:[5]})

    def test_single_job_account_cannot_replace_standing_registration(self):
        with TemporaryDirectory() as name:
            base=Path(name).resolve()
            home=base/'updates'
            home.mkdir(mode=0o700)
            standing=home/'standing.json'
            routine, selected=digest('routine'),digest('selected')
            for where in (home,base):
                for value in ('routine','selected'):
                    sources.save(where/('profile-'+digest(value)+'.json'),value)
            sources.save(home/'approver.pem','test key')
            sources.save(base/'profile.json','selected')
            settings=dict(registration=routine,public_key=digest('test key'))
            sources.save(standing,settings)
            local=base/'jobs/123'
            plan=dict(job='f'*64,permit='job-specific')
            request=dict(research_account=selected,standing=digest(settings))
            with patch.multiple(approval,BASE=base,HOME=home,POLICY=standing):
                self.assertEqual(approval.operator_policy(local,{},routine),digest(settings))
                with self.assertRaises(ValueError):
                    approval.operator_policy(local,{},selected)
                with self.assertRaises(FileNotFoundError):
                    approval.operator_policy(local,request,selected,plan)
                path=home/('once-'+plan['job']+'.json')
                sources.save(path,dict(plan,registration=selected,standing=permit.file_sha(standing),
                    public_key=settings['public_key'],workspace=str(local/'case')))
                self.assertEqual(approval.operator_policy(local,request,selected,plan),digest(settings))
                for altered,args in [('workspace',(base,request,selected,plan)),
                        ('plan',(local,request,selected,dict(plan,permit='other'))),
                        ('registration',(local,request,routine,plan))]:
                    with self.subTest(altered=altered),self.assertRaises(ValueError):
                        approval.operator_policy(*args)
                self.assertEqual(approval.policy(routine),digest(settings))
                path.unlink()
                with self.assertRaises(FileNotFoundError):
                    approval.operator_policy(local,request,selected,plan)
