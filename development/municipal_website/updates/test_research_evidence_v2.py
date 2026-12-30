"""Offline only. Worker tests require the isolated v2 worker on PYTHONPATH."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless

from inputs import digest,encode
from municipal_research import contracts
from municipal_research.stories import reusable
from test_resident_dispatch import Fixture,proposed
from test_research_evidence import finding
import research_evidence_v2 as evidence


class Positions(TestCase):
    def test_edited_repeated_and_stale(self):
        answers={'r':dict(version='a',answer='fee fee')}
        a=dict(review='r',field='answer',span='fee')
        self.assertIsNone(evidence.positions([a],answers))
        self.assertEqual(evidence.positions([dict(a,start=4)],answers)[0]['end'],7)
        self.assertIsNone(evidence.positions([dict(a,start=4,version='b')],answers))
        self.assertIsNone(evidence.positions([dict(a,start=1)],answers))
        self.assertIsNone(evidence.positions([dict(a,start=4,span='fees')],answers))

    def test_protected_destination(self):
        with self.assertRaises(ValueError):
            evidence.stage(evidence.WORK/'research-evidence-v1/candidate',[],None)


@skipUnless(hasattr(reusable,'link'),'Requires isolated v2 processor')
class EvidenceWorker(TestCase):
    def sample(self,*,no_copy=False,ambiguous=False,agreement=False):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        case=Fixture(Path(tmp.name).resolve())
        case.brief['evidence_version']='private-v1'
        case.unchanged=no_copy
        original=case.ask
        f=finding()
        del f['anchors']
        f['gaps'][0].update(scope='the specification',examined=['E1'])
        copy=proposed()
        copy['answer']='לא נקבע. לא נקבע.'
        case.revised=[copy]
        def ask(role,prompt,body,schema,images=None):
            props=deepcopy(schema['properties'])
            extra={}
            if props.pop('private_findings',None):
                self.assertNotIn('private_differences',body)
                self.assertNotIn('remaining space',prompt)
                extra['private_findings']=[dict(f,reason='same' if agreement else role)]
            if props.pop('private_checks',None):
                self.assertEqual({'A0','B0'},set(body['private_differences']))
                extra['private_checks']=[dict(compared=['A0','B0'],reason='same silence',
                                               pages=['P1'],findings=[f])]
                if not props.get('judgments'):
                    return contracts.parse(encode(dict(reason='private only',**extra)),schema,legacy=False)
            if role=='independent final copy check':
                self.assertIn('clauses_to_check',body)
                props['checks']['items']['properties'].pop('links')
                props['checks']['items']['required'].remove('links')
            result=original(role,prompt,body,contracts.obj(**props),images)
            if role=='independent final copy check':
                for c in result['checks']:
                    c['links']=[dict(key='a',field='answer',span='לא נקבע.',occurrence=3 if ambiguous else 2)]
            return contracts.parse(encode(result|extra),schema,legacy=False)
        case.ask=ask
        result=case.run()
        items=result['deliveries'][0]['topics']
        checked=case.history['delivery1.passages']['checked']
        levels={digest(p):2 for v in checked.values()for p in v['pages']}
        answers={v['review']:dict(answer=v['row']['answer'],review=v['review'],passages=list(checked),
                                  version=digest(v),question_id='q')for v in items}
        s=dict(binding=dict(case='x',key='job'),unassigned=[],groups=[dict(number=1,
            checked=checked,answers=answers,assertions=case.history['delivery1.assertions'])])
        return case,result,s,levels

    def test_final_wording_and_repeated_span(self):
        case,result,s,levels=self.sample()
        rows,log=evidence.project([s],levels)
        self.assertEqual(7,result['assignments'])
        scope,=case.history['delivery1.coverage'].values()
        self.assertEqual(scope,dict(total=1,authorized=1,selected=[1],unexamined=0,restricted=0))
        a,=[v['payload']for v in rows.values() if v['kind']=='assertion']
        self.assertEqual(a['anchors'][0]['start'],9)
        self.assertEqual(a['gaps'][0]['examined'],a['direct'])
        self.assertFalse(log['held_assertions'])

    def test_private_only_dispute(self):
        case,result,s,levels=self.sample(no_copy=True)
        self.assertEqual(0,result['authored'])
        self.assertIn('delivery1.adjudication',case.history)
        self.assertTrue(s['groups'][0]['assertions']['a']['standalone'])
        rows,_=evidence.project([s],levels)
        self.assertTrue(any(v['kind']=='assertion'for v in rows.values()))

    def test_standalone_agreement_needs_no_editor(self):
        case,result,s,levels=self.sample(no_copy=True,agreement=True)
        self.assertNotIn('delivery1.adjudication',case.history)
        self.assertTrue(s['groups'][0]['assertions'])

    def test_bad_link_withheld(self):
        case,result,s,levels=self.sample(ambiguous=True)
        self.assertIn('delivery1.link_holds',case.history)
        self.assertEqual([],s['groups'][0]['assertions']['a']['finding']['anchors'])

    def test_missing_context_and_cycle(self):
        case,result,s,levels=self.sample()
        item=s['groups'][0]['assertions']['a']['finding']
        item['gaps'][0]['examined']=['foreign']
        self.assertTrue(evidence.project([s],levels)[1]['held_assertions'])
        item['gaps']=[]
        item['requires']=['a']
        self.assertTrue(evidence.project([s],levels)[1]['held_assertions'])

    def test_withdrawal_and_permission(self):
        case,result,s,levels=self.sample()
        self.assertFalse(evidence.project([s],dict.fromkeys(levels,1))[0])
        self.assertTrue(evidence.project([s],dict.fromkeys(levels,1),lookup=True)[0])
        self.assertFalse(evidence.project([s],{},lookup=True)[0])
        s['unassigned']=[case.h]
        self.assertFalse(evidence.project([s],levels)[0])
