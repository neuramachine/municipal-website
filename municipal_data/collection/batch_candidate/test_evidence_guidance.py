"""New PDF guidance, with no external services or database writes."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_source as source, test_catalogue, use_search
from .test_agent import packet, run
from .test_use_search import review


class Guidance(TestCase):
    def setUp(self):
        p,self.a=test_catalogue.CatalogueTests().sample()
        self.a['information_dates']=[]
        self.old=review(p)
        self.p=deepcopy(self.old)
        source.seal_guidance(self.p)

    def test_spacing_alone_skips_final_call_and_preserves_witnesses(self):
        for key in ('title','purpose','issuer'):
            other=deepcopy(self.a)
            row=next(r for r in other['findings'] if r['field']==key)
            row['value']=row['value'].replace(' ','  \n')
            self.assertEqual(run(self.old,self.a,other)[0][1],'adjudicate')
            step,result=run(self.p,self.a,other)
            self.assertIsNone(step)
            self.assertEqual(result['state'],'pending_approval')
            self.assertEqual(result['claims'][key]['verified_by'],['initial','independent'])
            self.assertIn('\n',row['value'])
            row['value']+=' 12'
            self.assertEqual(run(self.p,self.a,other)[0][1],'adjudicate')

    def test_targeted_review_omits_unused_type_list_only(self):
        other=deepcopy(self.a)
        next(r for r in other['findings'] if r['field']=='purpose')['value']='A different purpose'
        before,after=[agent.for_transport(p,run(p,self.a,other)[0][2],'standard') for p in (self.old,self.p)]
        self.assertEqual(before['text'],after['text'])
        old,new=[test_catalogue.payload((None,None,b)) for b in (before,after)]
        self.assertTrue(old.pop('roles'))
        self.assertEqual(old,new)

    def test_other_disputes_keep_original_options(self):
        other=deepcopy(self.a)
        for row in other['findings']:
            if row['field']=='title':
                row['value']=row['value'].replace(' ','\n')
            if row['field']=='role':
                row['value']='committee_minutes'
        before=run(self.old,self.a,other)[0]
        after=run(self.p,self.a,other)[0]
        self.assertEqual(after[1],'adjudicate')
        self.assertEqual(before[2],after[2])

    def test_new_guidance_and_evidence_match_on_both_transports(self):
        for turns in ((),(self.a,)):
            step=run(self.p,*turns)[0]
            self.assertIn('Verify the act',step[2]['instructions'])
            self.assertEqual('competing interpretation' in step[2]['instructions'],bool(turns))
            self.assertNotIn('Verify the act',run(self.old,*turns)[0][2]['instructions'])
            self.assertEqual(agent.for_transport(self.p,step[2],'standard'),agent.for_transport(self.p,step[2],'codex'))

    def test_hint_supplies_original_without_granting_rights(self):
        p=review(packet('Heading', *['Line\n'*310 for _ in range(24)], 'Terms for users'))
        with patch.object(use_search,'candidate',return_value=dict(index=use_search.PIN,page=26)):
            source.seal_guidance(p)
        step=run(p)[0]
        self.assertIn('Check t26',step[2]['instructions'])
        self.assertIn('Terms for users',str(test_catalogue.payload(step)['results']['text']))
        self.assertNotIn('nonbidder_run',p)
        self.assertFalse(source.valid_review(dict(p,notice_hint=dict(index='invalid',page=26))))
