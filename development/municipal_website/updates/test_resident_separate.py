"""Run in story_evidence_atomic.prepare's signed import tree."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from municipal_research.stories import continuing, reusable, series, runtime
from municipal_research.contracts import encode,parse
from test_research_evidence_v3 import clause
from test_resident_dispatch import Fixture


@skipUnless(hasattr(reusable,'packets'),'Requires prepared version')
class Separate(TestCase):
    def test_proposals_and_facts_are_independent(self):
        case=Fixture(Path(self.enterContext(TemporaryDirectory())).resolve())
        case.brief['evidence_version']='private-v1'
        case.limits=series.capacity(case.desk,dict(runtime.LIMITS,images=16))
        original=case.ask
        def ask(role,prompt,body,schema,images=None):
            fields=schema['properties']
            if role in ('compose resident changes','independent resident investigation'):
                self.assertNotIn('private_findings',fields)
            if role in ('prepare private facts','independent private facts'):
                self.assertEqual(set(body),{'focus','passages','pages'})
                self.assertEqual(bool(images),role.startswith('independent'))
                row=dict(clause(),atom=dict(property='action',value='no award',state='explicit_negative',group='g'),
                         related=[],requires=[],reason=role)
                result=dict(reason='proof',private_findings=[row],deferred=[])
            elif role=='resolve private differences':
                self.assertEqual(set(body['rows']),{'A0','B0'})
                result=dict(reason='review',checks=[dict(compared=['A0','B0'],keep=['A0'],pages=['P1'],reason='checked')])
            elif role=='independent final copy check':
                result=dict(reason='proof',checks=[dict(key=k,result='supported',reason='confirmed',pages=['P1'],links=[])
                                    for k in body['proposed']])
            else:
                return original(role,prompt,body,schema,images)
            case.seq+=1
            return parse(encode(result),schema,legacy=False)
        case.ask=ask
        receipt=case.run()
        plan=next(payload for role,payload,_ in case.turns if role=='choose original pages')
        self.assertEqual(plan['remaining_tokens'],case.limits['tokens'])
        self.assertEqual(plan['native_characters'],{case.handle:{'1':len('No award.')}})
        self.assertEqual(plan['page_limit'],case.limits['pages'])
        self.assertEqual(receipt['topics'],1)
        self.assertEqual(len(case.history['delivery1.assertions']),1)
        self.assertIn('delivery1.facts1.verified',case.history)

    def test_missing_or_duplicated_focus_never_becomes_reviewed(self):
        class Case:
            seq=3
            tokens=0;limits={'turns':21,'tokens':100000}
            def keep(self,*args): pass
            def ask(self,*args):
                return dict(groups=[dict(focus=list('abcde')+['e'],context=[])])
        self.assertFalse(reusable.packets(Case(),'a',dict.fromkeys('abcdef')))

    def test_private_work_cannot_spend_reserved_proof(self):
        class Case:
            tokens=20000
            limits={'tokens':45000,'turns':21}
            seq=8
            def ask(self,*args):
                raise AssertionError('No capacity for two independent readings')
        rows,holds=reusable.investigate(Case(),'g',{'E1':dict(pages=[])},{},{},{'E1':'p'},24000)
        self.assertFalse(rows)
        self.assertEqual(holds[0]['keys'],['E1'])
        self.assertIn('preserve final verification',holds[0]['hold'])

    def test_two_readers_can_record_different_remaining_work(self):
        class Case:
            seq=7
            tokens=0
            limits={'tokens':130000,'turns':21}
            def keep(self,*args):pass
            def ask(self,role,rules,payload,schema,images=None):
                self.seq+=1
                return parse(encode(dict(private_findings=[],reason=role,
                    deferred=[dict(focus='E1',reason=role)])),schema,legacy=False)
        rows,holds=reusable.investigate(Case(),'g',{'E1':dict(pages=[])},{},{},{'E1':'p'},5000)
        self.assertFalse(rows)
        self.assertEqual([h['reason'] for h in holds],['prepare private facts','independent private facts'])

    def test_final_check_preserves_placement_and_relevant_competing_headings(self):
        context=dict(projects=dict(T1='A',T2='B'),questions=dict(Q1=dict(project='T1'),
                     Q2=dict(project='T2')),places={'a':'b'},interests={'i':'j'})
        new=continuing.review_context(context,[dict(project='T2')])
        self.assertEqual(new,dict(context,projects={'T2':'B'},questions=dict(Q2=dict(project='T2'))))
        self.assertEqual(len(context['projects']),2)

    def test_author_context_preserves_requested_projects_and_all_live_questions(self):
        brief=dict(as_of='now',projects={k:dict(name=k) for k in ('p','q','r')},
            questions={'Q':dict(project='p',title='title',answer='prior',limit='bound')},
            interests={},places={})
        selected=continuing.author_context(brief,['r'])
        self.assertEqual(set(selected['projects']),{'p','r'})
        self.assertEqual(selected['questions'],brief['questions'])
        self.assertEqual(set(brief['projects']),{'p','q','r'})

    def test_priorities_are_bounded_and_scoped_to_one_signed_observation(self):
        import json
        from resident_dispatch import private_brief
        home=Path(self.enterContext(TemporaryDirectory())).resolve()
        (home/'priorities').mkdir(mode=0o700)
        case='a'*64
        path=home/'priorities'/(case+'.json')
        path.touch(mode=0o600)
        for value in [[],['chain','chain'],['forced answer'],'place',{}]:
            path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                private_brief(home,case,{})
        path.write_text(json.dumps(['story','chain']))
        brief={}
        private_brief(home,case,brief)
        self.assertEqual(brief['priorities'],['story','chain'])
        private_brief(home,'b'*64,other:={})
        self.assertEqual(other,{'evidence_version':'private-v1'})
        self.assertFalse(continuing.priorities(other))
        self.assertIn('story, chain',continuing.priorities(brief))

    def test_recovery_only_carries_bound_checked_passages_for_allowed_sources(self):
        import json
        from unittest.mock import patch, MagicMock
        import resident_dispatch as dispatch
        home=Path(self.enterContext(TemporaryDirectory())).resolve()
        case='1'*64
        root=home/'old/jobs/1/case'
        root.mkdir(mode=0o700,parents=True)
        path=home/'reading-recovery'/(case+'.json')
        path.parent.mkdir(mode=0o700)
        path.touch(mode=0o600)
        path.write_text(json.dumps(dict(source='old/jobs/1/case',ledger='sealed')))
        passage={'pages':[{'sha':'ok'}]}
        value=dict(checked={'a':passage,'b':{'pages':[{'sha':'ok'},{'sha':'withdrawn'}]}},
                   holds=['unresolved'])
        audit=dict(ledger='sealed',originals_checked=True,state='submission_unknown',job='abc',
                   fields={'delivery1.passages':dispatch.digest(value),'delivery1.initial':'draft'})
        with patch.object(dispatch,'WORK',home),patch.object(dispatch.story_review,'interrupted',return_value=audit),\
            patch.object(dispatch.story_review,'database',return_value=MagicMock()),\
            patch.object(dispatch.story_review,'stored',return_value=value) as stored:
            dispatch.recover_readings(home,case,{'ok'},cache:={})
            self.assertEqual(cache,{'a':passage})
            self.assertEqual(stored.call_count,1)
            with self.assertRaisesRegex(ValueError,'No eligible'):
                dispatch.recover_readings(home,case,set(),{})
            with self.assertRaisesRegex(ValueError,'Conflicting'):
                dispatch.recover_readings(home,case,{'ok'},{'a':{}})
            audit['ledger']='other'
            with self.assertRaisesRegex(ValueError,'Unverified'):
                dispatch.recover_readings(home,case,{'ok'},{})
            audit['ledger']='sealed'
            audit['fields']['delivery1.passages']='other'
            with self.assertRaisesRegex(ValueError,'Changed'):
                dispatch.recover_readings(home,case,{'ok'},cache:={})
            self.assertEqual(cache,{})
