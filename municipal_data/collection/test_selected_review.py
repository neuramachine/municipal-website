import json
from contextlib import closing
from unittest.mock import patch

import ledger as L
import codex_review
from test_pending_review import ReviewFixture
from batch_candidate import approval, agent_check, workflow


class FullSelectedReview(ReviewFixture):
    dated=True

    def run_review(self,*,effort="high",use_original_conflict=False,store=True):
        control=self.case.control
        manager=self.case.manager
        entry=dict(id=self.body['item'],signature=self.body['signature'],revision=self.body['revision'])
        preview=manager.command(self.db,dict(action='comparisonPreview',items=[entry]))
        self.assertEqual(preview['regular'],1)
        with closing(approval.open_managed(entry['id'])) as worker:
            replies={}
            for r in worker.execute('SELECT * FROM requests ORDER BY rowid'):
                replies[r['section'],r['stage']]=json.loads(r['response'])['response']['body']['output'][0]['content'][0]['text']
        turns=[]
        def turn(cwd,settings,inputs,**opts):
            self.assertEqual((settings['model'],settings['effort']),('gpt-6.3-astra',effort))
            data=json.loads(inputs[0]['text'])
            stage=data['role']
            turns.append(stage)
            sid='agent.'+str(len(turns)).zfill(3)
            raw=replies[sid,stage]
            if not use_original_conflict and stage in ('initial','independent'):
                a=json.loads(raw)
                agent_check.change_role(a,'notice')
                raw=L.encode(a)
            opts['before_turn']('thread-'+str(len(turns)))
            self.client.review_turn='turn-'+str(len(turns))
            return raw,dict(inputTokens=140,outputTokens=40)
        self.client.turn.side_effect=turn
        with patch.object(codex_review.codex_plan,'models',return_value=[dict(name='gpt-6.3-astra',efforts=[effort])]):
            batch=manager.command(self.db,dict(action='verify',compare=True,regularReview=True,archiveConfirmed=store,
                items=[entry],reviewBeforeMerge=True,allowStore=store,shareOriginals=True,allowCodex=True,
                model='codex:gpt-6.3-astra',effort=effort))['batch']
            manager.verifier.thread.join(30)
        job=control.execute('SELECT * FROM verification_jobs WHERE id=?',(batch,)).fetchone()
        self.assertIn(job['status'],('agreement','differences'),dict(job))
        self.assertIn('initial',turns)
        self.assertIn('independent',turns)
        self.assertEqual(len(turns),control.execute('SELECT count(*) FROM verification_calls WHERE job=? AND outputs>0',(batch,)).fetchone()[0])
        with closing(approval.open_managed(entry['id'])) as worker:
            packet=approval.S.packet(worker,entry['id'])
            self.assertEqual(packet['selected_review']['job'],batch)
            self.assertTrue(all(c==['gpt-6.3-astra',effort] for c in workflow.review_models(packet).values()))
        return L.get(self.db,'items',entry['id']),job

    def test_low_full_approval(self):
        item,job=self.run_review(effort='low')
        self.assertEqual((item['step'],job['message']),('done','Automatically archived'))

    def test_regular_approval(self):
        item,job=self.run_review()
        self.assertEqual((item['step'],job['message']),('done','Automatically archived'))

    def test_manual_approval_holds_a_passing_result(self):
        item,job=self.run_review(store=False)
        self.assertEqual((item['step'],job['message']),('merge','Full classification saved for approval.'))

    def test_disputed_or_unapproved_stays_pending(self):
        item,job=self.run_review(use_original_conflict=True)
        self.assertEqual(item['step'],'merge')
        self.assertIn('document types',job['message'])

    def test_low_dispute_stays_pending(self):
        item,job=self.run_review(effort='low',use_original_conflict=True)
        self.assertEqual(item['step'],'merge')
        self.assertIn('document types',job['message'])

    def test_low_rejects_section_comparisons_before_dispatch(self):
        entry={k:self.body[k] for k in ('revision','signature')}
        entry['id']=self.body['item']
        with patch.object(codex_review.codex_plan,'models',return_value=[dict(name='gpt-6.3-astra',efforts=['low'])]), \
                patch('selected_review.eligible',return_value=False):
            with self.assertRaisesRegex(ValueError,'full processing'):
                self.case.manager.command(self.db,dict(action='verify',compare=True,regularReview=True,
                    archiveConfirmed=True,items=[entry],reviewBeforeMerge=True,allowStore=True,
                    shareOriginals=True,allowCodex=True,model='codex:gpt-6.3-astra',effort='low'))
        self.client.turn.assert_not_called()
