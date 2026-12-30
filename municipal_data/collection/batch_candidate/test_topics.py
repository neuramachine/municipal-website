"""Structural fixtures only, with no external calls or municipal labels."""
from itertools import permutations
import unittest

from . import contract as C, topics as T, test_document as D, test_selective as S, workflow as W


def verified(p):
    return dict(p,topic_policy=T.POLICY,classification_mode='verify',source_review=True)


class TopicSelection(unittest.TestCase):
    def setUp(self):
        self.p=verified(D.source())
        self.a=D.pair()

    def result(self):
        return C.resolve(self.p,dict(s0001=self.a),preview=True)

    def test_invalid_first_and_all_permutations(self):
        a=self.a['initial']
        t=D.field(a,'topic')
        self.p['spans']['p1.002']='Library programme'
        self.p['atoms']['a']['refs'].append('p1.002')
        a['claims'].remove(t)
        base=a['claims']
        choices=[dict(t,source='bogus'),dict(t,source='p1.002'),t]
        results=[]
        for order in permutations(choices):
            a['claims']=base+list(order)
            r=self.result()
            self.assertEqual(r['classification'],'verified')
            self.assertEqual(r['claims']['topic/culture']['source'],'p1.001')
            self.assertTrue(any(n['kind']=='invalid citation or value' and n['evidence']['source']=='bogus'
                                for n in r['audit']['s0001']))
            results.append(r['label'])
        self.assertTrue(all(x==results[0] for x in results))

    def test_no_repetition_credit_and_distinct_details(self):
        for a in self.a.values():
            t=D.field(a,'topic')
            a['claims'].extend([dict(t),dict(t,detail='second matter')])
        r=self.result()
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertEqual({n['evidence']['detail'] for n in r['audit']['s0001'] if n['kind']=='subject detail'},
                         {'second matter'})

    def test_later_focused_source_beats_mixed_source(self):
        p,reads=D.split()
        for a in reads['s0001'].values():
            a['claims'].append(dict(D.field(a,'topic'),value='education'))
            a['coverage'][0]['topics'].append('education')
        r=C.resolve(verified(p),reads)
        self.assertEqual(r['claims']['topic/culture']['source'],'p2.001')
        self.assertNotIn('education',r['label']['topics'])
        self.assertTrue(any('Materiality' in s for s in r['issues']))
        self.assertEqual(r['state'],'held')

    def test_incidental_only_cannot_support_a_claim(self):
        for a in self.a.values():
            a['coverage'][0].update(status='incidental',topics=[])
        r=self.result()
        self.assertEqual(r['classification'],'held')
        self.assertNotIn('culture',r['label']['topics'])

    def test_repeated_mixed_references_do_not_establish_importance(self):
        p,reads=D.split()
        for pair in reads.values():
            for a in pair.values():
                a['claims'].append(dict(D.field(a,'topic'),value='education'))
                a['coverage'][0]['topics'].append('education')
        r=C.resolve(verified(p),reads)
        self.assertEqual(r['classification'],'held')
        self.assertFalse(r['label']['topics'])

    def test_disjoint_visual_readings_still_need_a_verdict(self):
        self.p['images']['p1.image']='fixture'
        self.p['atoms']['a']['refs'].append('p1.image')
        for a,quote in zip(self.a.values(),['Library programme','No library services']):
            a['visuals']=[dict(source='p1.image',legible=True,observation=quote)]
            D.field(a,'topic').update(source='p1.image',quote=quote)
        r=self.result()
        self.assertEqual(r['classification'],'held')
        self.assertNotIn('topic/culture',r['claims'])
        self.assertTrue(any(d['claim']=='topic/culture' for d in r['disputed']))

    def test_fuller_literal_retains_qualifier_without_changing_readings(self):
        self.p['spans']['p1.001']+=' No funding available.'
        for a,quote in zip(self.a.values(),['funding available','No funding available']):
            D.field(a,'topic')['quote']=quote
        r=self.result()
        c=r['claims']['topic/culture']
        self.assertEqual(c['quote'],'No funding available')
        self.assertEqual(c['corroboration']['quote'],'funding available')
        self.assertEqual(D.field(self.a['initial'],'topic')['quote'],'funding available')

    def test_conflict_needs_specific_evidence_even_with_shared_subject(self):
        self.p['atoms']['a']['refs'].append('p1.002')
        self.p['spans']['p1.002']='Other name in minutes'
        for a in self.a.values():
            a['uncertain']=[dict(field='topic',kind='conflict',source='p1.002',reason='Different names')]
        self.assertEqual(self.result()['classification'],'held')
        q=C.body(self.p,'adjudicate',self.a,W.models())
        verdict=dict(choice='decision_only',reason='p1.001 supports subject. p1.002 [[Other name]] concerns identity only.')
        self.a['adjudicate']=C.bind_judge(self.p,'s0001',q,dict(initial_0=verdict,independent_0=verdict))
        r=self.result()
        self.assertEqual(r['classification'],'verified')
        self.assertEqual(r['gates']['decision_extraction']['state'],'held')
        self.assertEqual(len([n for n in r['audit']['s0001'] if n.get('impact')=='decision_only']),2)
        del self.a['adjudicate']
        self.a['independent']['uncertain']=[]
        self.assertEqual(self.result()['classification'],'held')

    def test_coverage_equivalence_requires_empty_subjects(self):
        p,reads=D.split()
        for a,status in zip(reads['s0002'].values(),['incidental','repetitive']):
            a['claims']=[]
            a['coverage'][0].update(status=status,topics=[])
        r=C.resolve(verified(p),reads)
        self.assertEqual(r['classification'],'verified')
        self.assertEqual(r['coverage']['s0002']['b']['status'],'incidental')
        reads['s0002']['independent']=D.secondary()
        reads['s0002']['independent']['coverage'][0]['status']='repetitive'
        self.assertEqual(C.resolve(verified(p),reads)['classification'],'held')

    def test_unresolved_decision_requires_bound_impact(self):
        p,reads=D.split()
        p=verified(p)
        reads['s0002']['initial']['signals']=[dict(field='decision',kind='conflict',
            source='p2.001',quote='Another council',reason='Names differ in discussion and formal record')]
        self.assertEqual(C.resolve(p,reads)['state'],'held')
        a=reads['s0001']
        q=C.body(p,'adjudicate',dict(a,_signals=C.D.signals(p,reads)),W.models())
        for excerpt,held in [('invented',True),('Another council',False)]:
            verdict=dict(choice='decision_only',reason=f'p1.001 supports retention. p2.001 [[{excerpt}]] affects a name only.')
            a['adjudicate']=C.bind_judge(p,'s0001',q,dict(signal_0=verdict))
            r=C.resolve(p,reads)
            self.assertEqual(r['classification']=='held',held)
            if not held:
                self.assertTrue(r['gates']['decision_extraction']['issues'])
                self.assertTrue(any(n.get('impact')=='decision_only' for n in r['audit']['s0001']))
                self.assertFalse(r['decision_extraction_authorized'])

    def test_changed_proposal_or_evidence_never_inherits_judgment(self):
        d=D.field(self.a['independent'],'purpose')
        d['value']='Other purpose'
        q=C.body(self.p,'adjudicate',self.a,W.models())
        self.a['adjudicate']=C.bind_judge(self.p,'s0001',q,dict(c0=D.verdict('A')))
        self.assertEqual(self.result()['classification'],'verified')
        d['value']='Replacement'
        with self.assertRaisesRegex(ValueError,'question changed'):
            self.result()
        d['value']='Other purpose'
        self.p['spans']['p1.001']+=' Extra text'
        with self.assertRaisesRegex(ValueError,'question changed'):
            self.result()

    def test_dates_missing_wrong_or_contradictory(self):
        for kind in ['missing','wrong','contradictory']:
            self.a=D.pair()
            for a in self.a.values():
                date=D.field(a,'date')
                if kind=='missing':
                    a['claims'].remove(date)
                elif kind=='wrong':
                    date['value']='meeting:2024-12-01'
                else:
                    a['claims'].append(dict(date,value='meeting:2025-06-13'))
            r=self.result()
            self.assertFalse(r['date_gate_passed'])
            self.assertEqual(r['classification'],'held')

    def test_original_passage_still_required(self):
        self.p=verified(S.packet())
        r=self.result()
        self.assertFalse(r['date_gate_passed'])
        self.assertIn('p1.001',r['gates']['classification_evidence']['missing'])
        self.assertFalse(r['proof']['accepted'])
        self.assertEqual(r['gates']['archive']['state'],'held')
