import json
import unittest
from unittest.mock import patch,Mock

import ledger as L
import pending_review as pending
from batch_candidate import test_catalogue


class IndependentCheck(unittest.TestCase):
    def setUp(self):
        self.case=test_catalogue.CatalogueTests()
        self.addCleanup(self.case.doCleanups)
        work,self.item=self.case.run_scholarship(disagreement=True)
        self.db=self.case.db
        self.body=dict(self.db.execute('SELECT item,revision,signature FROM items JOIN merge_proposals ON item=id WHERE id=?',
                                       (self.item['id'],)).fetchone())
        self.body.update(action='checkPending',allowCodex=True,allowStore=True)
        self.client=Mock()
        self.client.turn.side_effect=self.turn
        self.enterContext(patch.object(pending.codex_plan,'session')).return_value.__enter__.return_value=(self.client,None)
        self.enterContext(patch.object(pending.codex_plan,'signed_in'))
        self.answer=dict(verdict='confirmed',role='notice',title='Ashdod scholarship rules',
                         page=1,quote='Ashdod scholarship rules allow applications',reason='Printed eligibility heading')

    def turn(self,cwd,spec,inputs,**options):
        self.assertTrue(options['isolated'])
        self.assertEqual(inputs[2]['type'],'image')
        options['before_turn']('fixture')
        return self.answer,dict(totalTokens=10)

    def test_archive_and_readback(self):
        result=self.case.manager.command(self.db,self.body)
        self.assertEqual(result['status'],'stored',result)
        item=L.get(self.db,'items',self.item['id'])
        self.assertEqual(item['step'],'done')
        self.assertEqual(json.loads(item['receipt'])['approval']['method'],'automatic')
        self.assertEqual(self.case.arc.execute('SELECT sha256 FROM documents WHERE id=?',(result['document'],)).fetchone()[0],item['sha'])

    def test_uncertain_stale_and_repeated(self):
        for key in ('allowStore','allowCodex'):
            with self.assertRaises(ValueError):
                self.case.manager.command(self.db,dict(self.body,**{key:False}))
        self.assertEqual(self.case.manager.command(self.db,dict(self.body,revision=-1))['status'],'held')
        self.client.turn.assert_not_called()
        self.answer['quote']='fabricated original'
        for _ in range(2):
            result=self.case.manager.command(self.db,self.body)
            self.assertEqual(result['status'],'held',result)
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')

    def test_new_dispute_uses_same_verified_storage(self):
        outcome=dict(stage='staged')
        pending.follow_up(self.case.manager,self.db,self.case.control,self.item['id'],
                          dict(_archiveConsent=dict(policy='eligible')),outcome)
        self.assertTrue(outcome.get('stored'),outcome)
        self.assertEqual(self.client.turn.call_count,1)

    def test_wrong_page_title_role_and_uncertainty(self):
        with pending.closing(pending.A.open_managed(self.item['id'])) as worker:
            _,proof=pending.prepare(self.db,worker,self.body,'eligible',self.case.control)
        for change in (dict(page=2),dict(title='Changed'),dict(role='other'),dict(verdict='uncertain')):
            self.assertFalse(pending.confirmed(dict(self.answer,**change),proof))
