"""Synthetic source rules. The private holdout test only reads existing evidence."""
from copy import deepcopy
import json
from unittest import TestCase, skipUnless
from .holdout_fixture import historical_inputs
from . import contract as C, workflow as W, store as S, test_candidate as fixture, replay, __main__


class Resolution(TestCase):
    def setUp(self):
        self.p=fixture.packet(1)
        self.p['proof_needed']=False
        self.reads={s:fixture.read() for s in C.READS}
        self.first=self.reads['initial']

    def result(self):
        return C.resolve(self.p,dict(s0001=self.reads))

    def test_multiple_valid_anchors_and_invalid_repeat(self):
        self.p['spans']['p1.002']='A second library meeting'
        self.p['atoms']['a']['refs'].append('p1.002')
        claim=dict(self.first['claims'][-1],source='p1.002',reason='Second discussion')
        self.first['claims'].append(claim)
        r=self.result()
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['audit']['s0001'][0]['evidence']['source'],'p1.002')
        claim['source']='p1.003'
        self.assertEqual(self.result()['state'],'held')

    def test_citation_format_requires_every_id_in_unit(self):
        row=self.first['coverage'][0]
        self.p['spans']['p1.002']='Other passage'
        self.p['atoms']['a']['refs'].append('p1.002')
        row['source']='p1.001; p1.002'
        title=next(c for c in self.first['claims'] if c['field']=='title')
        title['quote']='Council meeting'
        self.assertEqual(self.result()['state'],'pending_approval')
        for source in ['a','p1.001, missing','p1.001;','p1.01','publisher']:
            row['source']=source
            self.assertEqual(self.result()['state'],'held')
        row['source']='p1.001'
        title['quote']='library'
        self.assertEqual(self.result()['state'],'held')

    def test_explicit_warning_resolution_is_narrow(self):
        caution=dict(field='date',kind='caution',reason='Another date in heading')
        self.first['uncertain']=[caution]
        self.assertEqual(self.result()['state'],'held')
        body=C.body(self.p,'adjudicate',self.reads,W.models())
        data=json.loads(body['input'][0]['content'][0]['text'])
        self.assertEqual(data['warnings'][0]['reason'],caution['reason'])
        judge=dict(c0=dict(choice='A',reason='The council met on June 12.'))
        self.reads['adjudicate']=judge
        with self.assertRaises(ValueError):
            self.result()
        judge['initial_0']=dict(choice='resolved',reason='p1.001 dates the meeting itself.')
        result=self.result()
        self.assertEqual(result['state'],'pending_approval')
        self.assertFalse(result['merge_authorized'])
        warning=result['audit']['s0001'][0]
        self.assertEqual((warning['reason'],warning['state']),(caution['reason'],'resolved'))
        self.assertEqual(warning['judgment'],judge['initial_0'])
        self.first['uncertain'].append(dict(field='date',kind='conflict',reason='Two contradictory dates'))
        self.assertEqual(self.result()['state'],'held')
        self.first['uncertain'].pop()
        judge['c0']['choice']='unresolved'
        self.assertEqual(self.result()['state'],'held')

    def test_real_contradiction_and_missing_required_date(self):
        date=next(c for c in self.first['claims'] if c['field']=='date')
        self.p['spans']['p1.001']+=' Another meeting dated 2025-06-13.'
        self.first['claims'].append(dict(date,value='meeting:2025-06-13'))
        self.assertEqual(self.result()['state'],'held')
        for a in self.reads.values():
            a['claims']=[c for c in a['claims'] if c['field']!='date']
        self.assertIn('missing required document date',self.result()['issues'])

    def test_absence_outside_assignment_vs_conflict(self):
        self.p['atoms']['b']=dict(unit=2,refs=['p2.001'])
        self.p['spans']['p2.001']='Other library discussions'
        self.p['sections']['s0002']=dict(keys=['b'],context=[],metadata=False)
        more=deepcopy(self.reads)
        for a in more.values():
            a['claims']=[dict(a['claims'][-1],source='p2.001')]
            a['coverage'][0].update(unit='b',source='p2.001')
        warning=dict(field='municipality',kind='missing',reason='No issuer line here')
        more['initial']['uncertain']=[warning]
        def result():
            return C.resolve(self.p,dict(s0001=self.reads,s0002=more))
        self.assertEqual(result()['state'],'pending_approval')
        self.assertEqual(result()['audit']['s0002'][0]['state'],'outside assignment')
        warning.update(kind='conflict',reason='Different issuer printed on this page')
        self.assertEqual(result()['state'],'held')
        warning.update(kind='missing',field='topic')
        self.assertEqual(result()['state'],'held')


@skipUnless((S.ROOT/'holdout-assessments.json').is_file(),'Requires private frozen receipts')
class Holdout(TestCase):
    def test_private_replay(self):
        self.enterContext(historical_inputs())
        path=S.ROOT/'holdout.sqlite3'
        before=W.L.digest(path)
        result=replay.run(__main__.HOLDOUT)
        self.assertEqual(W.L.digest(path),before)
        self.assertEqual(result['documents'][27125]['state'],'deferred')
        eligible=[d for d in result['documents'].values() if d['state']=='held']
        self.assertEqual(len(eligible),7)
        self.assertEqual(sum(d['sections'] for d in eligible),12)
        self.assertTrue(all(d['unchanged_claims'] for d in eligible))
        self.assertEqual(len(result['prior_503']),6)
        self.assertEqual(sum(len(d['errors']) for d in eligible),3)
        self.assertEqual(result['usage_nanousd']['done_requests'],32)
        self.assertEqual(result['frozen_ai_assessments']['reviewed'],[12602,30445,32334,32775])
