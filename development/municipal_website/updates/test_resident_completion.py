"""Run in the opt-in story_evidence_atomic processor."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless

from municipal_research.contracts import encode,parse,digest
from municipal_research.stories import continuing,series,runtime
from test_resident_dispatch import Fixture
from test_research_evidence_v3 import clause


@skipUnless(hasattr(continuing,'finish'),'Requires prepared research processor')
class Completion(TestCase):
    def run_case(self,*,verdict='supported',deferred=True,repair=True,invalid=False,
                 no_room=False,stop=False,duplicate=False,omit=False):
        c=Fixture(Path(self.enterContext(TemporaryDirectory())).resolve())
        c.brief['evidence_version']='private-v1'
        c.limits=series.capacity(c.desk,dict(runtime.LIMITS,images=16))
        original=c.ask
        self.roles=[]
        def ask(role,prompt,body,schema,images=None):
            self.roles.append(role)
            if role in ('prepare private facts','independent private facts'):
                extra='questions' in body
                if extra:
                    self.assertNotIn('rejected',body)
                    self.assertNotIn('existing',body)
                    self.assertEqual(body['questions'][0]['question'],'What is missing?')
                    self.assertEqual(bool(images),role.startswith('independent'))
                row=dict(clause(),atom=dict(property='scope' if extra and not duplicate else 'action',
                    value='no award',state='explicit_negative',group='g'),related=[],requires=[],reason=role)
                open_items=[dict(focus='E1',reason='Unfinished')] if deferred and not extra else []
                result=dict(reason='source',private_findings=[row],deferred=open_items)
            elif role=='resolve private differences':
                result=dict(reason='review',checks=[dict(compared=['A0','B0'],keep=['A0'],pages=['P1'],reason='checked')])
            elif role=='independent final copy check':
                again=self.roles.count(role)==2
                self.assertNotIn('rejected',body)
                self.assertNotIn('notes',body)
                if again:
                    self.assertNotIn('revise',schema['properties']['checks']['items']['properties']['result']['enum'])
                    self.assertEqual(body['proposed']['C1']['effect'],'Narrower claim')
                key='C1'
                result=dict(reason='checked',checks=[dict(key=key,result=verdict if again else
                    ('revise' if repair else 'supported'),pages=['P1'],reason='incorrect implication',
                    **({'links':[]} if 'clauses_to_check' in body else {}))])
                if no_room:
                    c.tokens=c.limits['tokens']-10
            elif role=='review unfinished work':
                result=dict(reason='review',tasks=[])
                if repair:
                    row=dict(body['rejected']['C1']['copy'],effect='Narrower claim')
                    if invalid:
                        row['question']='Different subject'
                    result['repairs']=[dict(key='C1',row=row)]
                if deferred and not omit:
                    result['tasks']=[dict(notes=list(body['notes']),reason='needed',existing=[],
                        action='needs_source' if stop else 'investigate',question='What is missing?',
                        focus=['E1'],context=[])]
            else:
                return original(role,prompt,body,schema,images)
            c.seq+=1
            return parse(encode(result),schema,legacy=False)
        c.ask=ask
        self.case=c
        return c.run()['deliveries'][0]

    def test_revise_exact_copy_and_independently_complete_once(self):
        g=self.run_case()
        row,=g['topics']
        self.assertEqual(row['row']['effect'],'Narrower claim')
        self.assertEqual(row['proof']['copy'],digest(row['row']))
        self.assertEqual(row['proof']['receipt'],digest(self.case.history['delivery1.correction.proof']))
        self.assertEqual(self.roles.count('review unfinished work'),1)
        self.assertEqual(len(self.case.history['delivery1.assertions']),2)
        self.assertTrue(any(x.get('revision_requested') for x in g['holds']))

    def test_rejected_correction_stops_and_keeps_facts(self):
        self.assertFalse(self.run_case(verdict='unsupported')['topics'])
        self.assertEqual(self.roles.count('independent final copy check'),2)
        self.assertEqual(len(self.case.history['delivery1.assertions']),2)

    def test_changed_question_rejected(self):
        self.assertFalse(self.run_case(invalid=True,deferred=False)['topics'])
        self.assertEqual(self.roles.count('independent final copy check'),1)

    def test_source_gap_is_not_another_reading(self):
        self.assertEqual(len(self.run_case(stop=True,repair=False)['topics']),1)
        self.assertEqual(self.roles.count('prepare private facts'),1)

    def test_no_budget_keeps_rejected_copy_out(self):
        self.assertFalse(self.run_case(no_room=True)['topics'])
        self.assertNotIn('review unfinished work',self.roles)

    def test_no_pending_work_uses_no_extra_calls(self):
        self.run_case(repair=False,deferred=False)
        self.assertNotIn('review unfinished work',self.roles)

    def test_duplicate_supplement_cannot_replace_earlier_review(self):
        self.run_case(duplicate=True,repair=False)
        self.assertEqual(len(self.case.history['delivery1.assertions']),1)

    def test_missing_accounting_remains_open(self):
        self.run_case(omit=True,repair=False)
        self.assertTrue(any(x['hold']=='Incomplete follow-up' for x in self.case.history['delivery1.evidence_holds']))

    def test_grouped_inspection_requires_explicit_attestation(self):
        from municipal_research.stories import reusable as r
        other={'A0':dict(key='term',direct=['E1'],context=[],qualification=['E2'],
                         contrary=[],requires=[],related=[])}
        passages={'E1':dict(pages=['P3']),'E2':dict(pages=['P3','P1'])}
        pages={'P1':{},'P2':{},'P3':{}}
        class Case:
            seq=tokens=0
            limits=dict(turns=8,tokens=100000,characters=20000)
            def ask(self,role,prompt,packet,schema,images):
                self.required=packet['required_pages']
                result=dict(reason='checked',checks=[dict(compared=['A0'],reason='source',
                            keep=['A0'],pages=self.attested)])
                return parse(encode(result),schema,legacy=False)
            def keep(self,key,value):
                self.original=value
        case=Case()
        for attested,expected in [(['P3'],0),(['P3','P2'],0),(['P1+P3'],1),(['P3','P1'],1)]:
            with self.subTest(attested=attested):
                case.attested=attested
                checks=r.resolve_overflow(case,'trial',other,passages,pages,{},set())
                self.assertEqual(case.required,{'A0':'P1+P3'})
                self.assertEqual(case.original['checks'][0]['pages'],attested)
                self.assertEqual(len(r.settle([],other,checks,passages)),expected)
                if expected:
                    self.assertEqual(set(checks[0]['pages']),{'P1','P3'})

    def test_grouped_handle_cannot_include_an_unavailable_page(self):
        from municipal_research.stories import reusable as r
        row=dict(direct=['E1'],context=[],qualification=[],contrary=[])
        packet=r.compact_comparison({'A0':row},{'E1':dict(pages=['P1','P3'])},{'P1':{},'P2':{}})
        self.assertEqual(r.inspection_handles(packet),{'P1':['P1'],'P2':['P2']})
