"""Two separated drafts, one comparison, disputed originals only. No live worker."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from municipal_research.stories import series, runtime, incremental as inc, findings
from test_editorial_discovery import Case, card, draft


def example(text='המועד שונה'):
    return dict(subject='תערוכה',statement=text,stage='הודעה',
        context='תערוכה ציבורית',conditions='',limits='לא נמסרה שעת פתיחה',
        dates=[dict(page='P2',role='יום פתיחה',value='15 במאי')],
        quantities=[],entities=[],relations=[dict(from_page='P1',to_page='P2',
            kind='amends',effect='שינוי מועד הפתיחה',scope='התערוכה')],
        support=[dict(page='P1',quote='התערוכה'),dict(page='P2',quote='15 במאי')],basis='שתי ההודעות')


def matching(take='AK1'):
    return dict(take=take,compared=['AK1','BK1'],basis='same scope and effect')


def align(*rows):
    return dict(agreed=list(rows),disputed=[],context=[],reason='comparison')


def report(*values):
    return draft([],action='unchanged',target='',anchors=[],findings=list(values))


class ResearchFindings(unittest.TestCase):
    def run_private(self,*steps):
        case=Case(steps)
        p=['P1','P2']
        refs={k:dict(sha=k*32,physical=1,grant=k) for k in p}
        inputs=dict(near=[],pages=[dict(sha='a',doc='older'),dict(sha='b',doc='new')],earlier=['older'])
        with patch.object(inc.hebrew,'originals',return_value=(refs,{k:b'a' for k in p},dict(P1={},P2={}))):
            checked,copy,route,gaps=inc.investigate(case,'s1','subject',inputs,dict(subjects={},knowledge=1))
        self.assertEqual(case.calls[0],case.calls[1])
        self.assertEqual(case.calls[0][1]['earlier'],['older'])
        self.assertNotIn('findings',copy)
        return case,case.saved['s1.knowledge'],copy

    def test_confirmed_even_without_editorial_delta(self):
        case,reporting,copy=self.run_private(report(example()),report(example('שונו המועדים')),align(matching()))
        self.assertFalse(copy or reporting['held'])
        self.assertEqual(len(case.calls),3)
        accepted,=reporting['accepted'].values()
        self.assertEqual(accepted['method'],'agreement')
        self.assertEqual(set(accepted['pages']),{'P1','P2'})
        self.assertEqual(accepted['value']['limits'],example()['limits'])

    def test_uncited_field_needs_concrete_review_then_can_stay_held(self):
        row=dict(example(),support=example()['support'][:1])
        decision=dict(action='unchanged',target='',anchors=[],reason='No corroboration',rulings=[])
        case,result,copy=self.run_private(report(row),report(row),align(matching()),decision)
        self.assertFalse(result['accepted'])
        self.assertIn('AK1',case.calls[2][1]['errors'])
        self.assertEqual(set(result['held']),{'AK1','BK1'})

    def test_lone_claim_cannot_be_accepted_by_text_comparison(self):
        wrong=dict(matching(),compared=['AK1'])
        visual=dict(action='unchanged',target='',anchors=[],reason='Insufficient',rulings=[])
        case,result,copy=self.run_private(report(example()),report(),align(wrong),visual)
        self.assertEqual(case.calls[-1][2],['P1','P2'])
        self.assertFalse(result['accepted'])

    def test_different_quotes_use_originals_before_admission(self):
        a,b=example(),example()
        b['support'][0]['quote']='אחר'
        visual=dict(action='unchanged',target='',anchors=[],reason='corrected',
                    rulings=[dict(compared=['AK1','BK1'],basis='physical dates',revised=a)])
        case,result,_=self.run_private(report(a),report(b),align(matching()),visual)
        self.assertEqual(case.calls[-1][2],['P1','P2'])
        self.assertEqual(next(iter(result['accepted'].values()))['status'],'corrected')

    def test_knowledge_and_copy_cannot_approve_each_other(self):
        draft1=dict(report(example()),cards=[card('כותרת')])
        wrong=dict(matching(),compared=['AK1','B1'])
        verdict=dict(draft([],action='unchanged',target='',anchors=[]),rulings=[])
        case,result,copy=self.run_private(draft1,draft1,align(wrong),verdict)
        self.assertFalse(copy or result['accepted'])
        self.assertEqual(set(case.calls[-1][1]['proposals']),{'A1','AK1','B1','BK1'})

    def test_editorial_placement_dispute_preserves_agreement(self):
        proposal=dict(report(example()),action='new')
        case,result,copy=self.run_private(proposal,report(example()),align(matching()),
                dict(action='uncertain',target='',anchors=[],reason='insufficient context'))
        self.assertFalse(copy)
        self.assertEqual(len(result['accepted']),1)

    def test_missing_date_role_quantity_scope_entity_or_link_endpoint(self):
        keys=dict(P1={},P2={})
        self.assertFalse(findings.problems(example(),keys))
        for item in [dict(dates=[dict(page='P2',value='2024',role='')]),
                     dict(quantities=[dict(page='P1',printed='4',unit='',scope='')]),
                     dict(entities=[dict(page='P3',name='ABC',role='authority')]),
                     dict(support=example()['support'][1:]),dict(conditions='',statement='')]:
            self.assertTrue(findings.problems(dict(example(),**item),keys))


class ReferenceScope(unittest.TestCase):
    def test_references_do_not_increase_assignments_or_reveal_future_pages(self):
        docs=['a'*64,'b'*64,'c'*64]
        inv=SimpleNamespace(handles={k:k for k in docs},docs={k:dict(sha=k) for k in docs},
            state={k:dict(searchable=True,allowed={1},total=1) for k in docs},listings={},
            text={k:{1:k} for k in docs})
        base=dict(deliveries=[[docs[1]],[docs[2]]],documents=dict.fromkeys(docs[1:]))
        desk=dict(base,knowledge=1,references=[docs[0]],documents=dict.fromkeys(docs))
        limits=series.capacity(desk,runtime.LIMITS)
        self.assertEqual(dict(series.capacity(base,runtime.LIMITS),documents=3),limits)
        case=SimpleNamespace(inv=inv,limits=limits)
        for i in range(2):
            browser,cap,prior=series.delivery(case,desk,i)
            self.assertEqual(prior,set(docs[:i+1]))
            self.assertEqual(set(browser.docs.values()),set(docs[:i+2]))
            selection=[dict(doc='d'+docs[2][:7],pages=[1])]
            self.assertEqual(bool(browser.validate(selection,set(browser.docs),cap)[1]),i==0)
        browser,_,prior=series.delivery(case,base,1)
        self.assertFalse(prior)
        self.assertEqual(list(browser.docs.values()),[docs[2]])
        late=dict(desk,reference_delivery={docs[0]:1})
        self.assertEqual(series.capacity(late,runtime.LIMITS),limits)
        browser,_,prior=series.delivery(case,late,0)
        self.assertFalse(prior)
        self.assertEqual(list(browser.docs.values()),[docs[1]])
        browser,_,prior=series.delivery(case,late,1)
        self.assertEqual(prior,{docs[0],docs[1]})
        self.assertEqual(set(browser.docs.values()),set(docs))
        for assignment in ({},{docs[1]:0},{docs[0]:True},{docs[0]:2},{docs[0]:-1}):
            with self.assertRaisesRegex(ValueError,'Invalid first delivery'):
                series.capacity(dict(desk,reference_delivery=assignment),runtime.LIMITS)
        for change in [dict(knowledge=0),dict(references=docs[:2]),dict(references=[]),
                       dict(references=[docs[0],docs[0]])]:
            with self.assertRaises(ValueError):
                series.capacity(dict(desk,**change),runtime.LIMITS)
