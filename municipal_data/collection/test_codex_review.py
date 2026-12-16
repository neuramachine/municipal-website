"""Isolated ledger, real source rendering, scripted App Server. No model turns."""
from contextlib import closing, contextmanager
import json
import unittest
from unittest.mock import patch

import codex_plan
import codex_review
import ledger as L
import review
import runs
import test_collection as fixture
import test_verification
import verification


class Agents(unittest.TestCase):
    def setUp(self):
        t=self.t=test_verification.AdvancedReview()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.turns=[]
        self.proof_denials=0
        self.instructions=[]
        self.account='chatgpt'
        self.interrupt_once=False
        self.topic_pages=[1,1]
        self.open_pages=True
        self.source_calls=[]
        stub=patch.object(codex_plan,'session',self.session)
        stub.start()
        self.addCleanup(stub.stop)

    @contextmanager
    def session(self,check,*,review=False):
        # Exercise the real turn routing and tool dispatch without sending data.
        client=codex_plan.Client(None,check)
        replies=[]
        def call(method,p):
            if method=='account/read':
                return dict(account=dict(type=self.account))
            if method=='model/list':
                return dict(data=[dict(model='fixture',isDefault=True,
                    supportedReasoningEfforts=[dict(reasoningEffort='medium')])])
            if method=='thread/start':
                self.instructions.append(p['baseInstructions'])
                self.assertTrue(review and p['ephemeral'])
                self.assertEqual((p['sandbox'],p['approvalPolicy'],p['model']),('read-only','never','fixture'))
                return dict(thread=dict(id='isolated'))
            self.assertEqual(method,'turn/start')
            if self.interrupt_once and len(self.turns)==1:
                self.interrupt_once=False
                raise TimeoutError('Codex unavailable')
            self.turns.append(p)
            inputs=p['input']
            payload=json.loads(inputs[0]['text']) if inputs[0]['text'].startswith('{') else {}
            def send(name,**params):
                replies.append(dict(method=name,params=dict(threadId='isolated',turnId='turn',**params)))
            if 'index_digest' in payload:
                if self.open_pages:
                    for args in [dict(query='library',pages=[]),dict(query='',pages=[1,2])]:
                        send('item/tool/call',tool='read_source',arguments=args)
                        replies[-1]['id']=len(replies)
                n=self.topic_pages.pop(0)
                answer=dict(certain=n is not None,reason='Check original' if n else 'The meeting dates conflict.',
                            topics=[dict(label='culture',page=n or 1,quote='library')])
            else:
                self.assertEqual(sum(x['type']=='image' for x in inputs),2)
                keys=p['outputSchema']['properties']
                answer=dict(reason='Printed notice',evidence='p1 Library',all_pages_inspected=True,
                            page_checks={'page_1':'Council vote','page_2':'Library hours'})
                if 'transcriptions' in keys:
                    self.assertEqual(keys['transcriptions']['required'],['page_1','page_2'])
                    answer.update(certain=True,topics=[],transcriptions=[])
                elif 'observations' in keys:
                    answer.update(accept=True,observations=[dict(section='1',observation='Council vote')])
                    if self.proof_denials:
                        self.proof_denials-=1
                        answer.update(accept=False,reason='Period inside a word on page 1')
                else:
                    answer.update(decision='retain',uncertainty='',municipality=fixture.CITY,
                        publisher=fixture.CITY,relationship='municipal',title=fixture.TITLE,role='minutes',
                        topics=['culture'],dates=[dict(field='meeting',value='2025-06-12')],year_field='meeting',
                        coverage=[dict(kind='council',date_field='meeting',evidence='p1, quorum confirmed')])
                    if 'excerpts' in keys:
                        answer.update(excerpts=[dict(section='1',first_line=1,last_line=3)])
                    else:
                        answer.update(source_only=True)
            send('thread/tokenUsage/updated',tokenUsage=dict(total=dict(inputTokens=70,outputTokens=12)))
            send('item/completed',item=dict(type='agentMessage',text=L.encode(answer)))
            send('turn/completed',turn=dict(id='turn',status='completed'))
            return dict(turn=dict(id='turn'))
        client.call=call
        client.read=lambda:replies.pop(0)
        client.write=self.source_calls.append
        yield client,'/isolated'

    def signed(self,args):
        return dict(action='start',allowCodex=True,shareOriginals=True,allowStore=False,
                    spec=dict(args['spec'],classModel='codex',classEffort='medium',budgetCents=0,grantUntil=''))

    def test_held_file(self):
        t=self.t
        t.file_selection()
        t.overrides={k:dict(decision='unable_to_judge') for k in ('initial','independent')}
        t.finish('held')
        old=review.record(t.db,t.ident)
        t.http.reset_mock()
        args=self.signed(t.retry_args(88))
        row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(row['spec']['classModel'],'codex:fixture')
        self.assertFalse(row['needsKey'])
        self.assertEqual(len(self.turns),3)
        self.assertIn('Inspect table headings',L.encode(self.turns[0]))
        for rules in self.instructions[:2]:
            self.assertIn('mere accounting categories',rules)
            self.assertIn('meeting date for year_field',rules)
        self.assertNotIn('Inspect table headings',L.encode(self.turns[1]))
        self.assertNotIn('candidate',L.encode(self.turns[1]))
        self.assertEqual(old['initial']['body'],json.loads(t.db.execute(
            "SELECT body FROM reviews WHERE step='initial'").fetchone()[0]))
        self.assertEqual(review.record(t.db,t.ident)['initial']['body']['receipt']['provider'],'codex')
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())
        t.http.request.assert_not_called()

    def test_proof_hold_does_not_block_next_document_or_reuse_bad_extraction(self):
        t=self.t
        other,_,_=t.file_selection()
        # Simulate an earlier extractor misplacing a period in a word.
        bad=verification.process.candidate(t.item)
        bad['sections']['1']=bad['sections']['1'].replace('library','lib.rary')
        previous=str(L.save_bytes(L.encode(bad).encode(),'.json'))
        with t.db:
            t.db.execute('UPDATE items SET extraction=? WHERE id=?',(previous,t.ident))
        self.proof_denials=2
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['incomplete'],job['heldReviews'],job['waitingMerge'],len(self.turns)),(1,1,1,7))
        self.assertEqual(L.get(t.db,'items',other)['step'],'merge')
        item=L.get(t.db,'items',t.ident)
        self.assertEqual((item['stage'],item['step'],item['extraction']),('held','closed',previous))
        proof=review.record(t.db,t.ident)['proof']['body']
        self.assertFalse(proof['accept'])
        self.assertTrue(proof['receipt']['automaticReviewer'])
        self.assertTrue(test_verification.dashboard.detail(t.db,'item',t.ident)['textRecheck'])
        self.assertEqual([x['item'] for x in runs.merge_queue.queue(t.db,job['id'],status='held')],[t.ident])
        with self.assertRaises(ValueError):
            runs.merge_queue.detail(t.db,t.ident)
        self.assertIn('lib.rary',L.encode(self.turns[0]))
        row=t.retry_one(dict(self.signed(t.retry_args(job['id'])),autoReview=True))
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertNotIn('lib.rary',L.encode(self.turns[-3]))
        self.assertIn('library',L.encode(self.turns[-3]))
        self.assertEqual(runs.merge_queue.detail(t.db,t.ident)['previous']['reason'],proof['reason'])
        self.assertEqual(json.loads(t.db.execute('SELECT prior_item FROM review_versions WHERE item=?',
                                                  (t.ident,)).fetchone()[0])['extraction'],previous)
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())
        t.manager.command(t.db,t.pending())
        text=t.f.arc.execute('SELECT raw_text FROM pages WHERE page=1').fetchone()[0]
        self.assertIn('library',text)
        self.assertNotIn('lib.rary',text)
        t.http.request.assert_not_called()

    def test_archive_adjudication(self):
        t=self.t
        old=t.legacy()
        self.topic_pages=[1,2,2]
        with patch.object(verification.sections,'WIDTH',1):
            args=self.signed(t.file_selection()[2])
            row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(len(self.turns),3)
        self.assertNotIn('competing',L.encode(self.turns[1]))
        self.assertIn('competing',L.encode(self.turns[2]))
        for rules in self.instructions:
            self.assertIn('catalogue date is the meeting date',rules)
            self.assertIn('mere accounting categories',rules)
            self.assertIn('approval qualification',rules)
        self.assertEqual(len(self.source_calls),6)
        self.assertIn('library',L.encode(self.source_calls[0]).lower())
        self.assertIn('data:image/jpeg',L.encode(self.source_calls[1]))
        self.assertEqual(t.metadata(),old)
        proposal=runs.merge_queue.detail(t.db,t.ident)['proposal']
        self.assertEqual(proposal['topics'],['culture'])
        self.assertEqual(proposal['evidence'][0]['selected'],'adjudicate')
        t.http.request.assert_not_called()

    def test_failed_scan_evidence_moves_to_next_file_without_rebilling(self):
        t=self.t
        old=t.archived_scan()
        other,_,_=t.file_selection()
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['completion'],job['heldReviews'],job['waitingMerge'],job['failures']),
                         ('Finished with gaps',1,1,0))
        self.assertEqual(len(self.turns),5)  # two failed scan answers, three good readings
        self.assertTrue(all('Transcription is REQUIRED' in x for x in self.instructions[:2]))
        self.assertEqual(t.metadata(),old)
        self.assertFalse(t.f.arc.execute('SELECT * FROM pages').fetchone())
        held=runs.merge_queue.queue(t.db,job['id'],status='held')
        self.assertEqual([r['item'] for r in held],[t.ident])
        self.assertIn('separate transcription',held[0]['detail'])
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(t.db,job['id'])],[other])
        with closing(runs.database()) as control:
            self.assertIsNone(runs.recovery(control,job['id']))
            journal=verification.auto.history(control,t.ident)
            # The setup archived this item in an earlier three-call review.
            self.assertEqual(len([r for r in journal if r['run']!=job['id']]),3)
            self.assertEqual([r['result'] for r in journal if r['run']==job['id']],['Sent for review','Failed'])
        t.http.request.assert_not_called()

    def test_archive_disagreement_does_not_pause_or_repeat(self):
        t=self.t
        old=t.legacy()
        other,_,_=t.file_selection()
        self.topic_pages=[1,2,None]  # two proposed readings and an abstention
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['completion'],job['heldReviews'],job['waitingMerge'],job['failures']),
                         ('Finished with gaps',1,1,0))
        self.assertEqual(len(self.turns),6)
        self.assertIn('unrequested detail',self.instructions[0])
        self.assertNotIn('competing',L.encode(self.turns[1]))
        self.assertEqual(t.metadata(),old)
        self.assertEqual(L.get(t.db,'items',other)['step'],'merge')
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'done')
        held=runs.merge_queue.queue(t.db,job['id'],status='held')
        self.assertEqual([(r['item'],r['detail']) for r in held],[(t.ident,'The meeting dates conflict.')])
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(t.db,job['id'])],[other])
        with closing(runs.database()) as control:
            self.assertIsNone(runs.recovery(control,job['id']))
            self.assertEqual(control.execute('SELECT count(*) FROM verification_jobs WHERE run=? AND item=?',
                                             (job['id'],t.ident)).fetchone()[0],1)
        # A different, unfinished file on the original run must not pull
        # the dispute into an unrelated saved-file follow-up.
        spec=dict(city=fixture.CITY,history='run:88',workflow='complete',lanes=['classify','process','store'],
                  sectional=True,completeArchive=True,undated=True,classModel='codex:fixture',classEffort='medium')
        self.assertEqual(t.manager.specs(t.db,dict(spec=spec))[0]['_items'],[other])
        t.http.request.assert_not_called()

    def test_uninspected_page(self):
        t=self.t
        old=t.legacy()
        self.open_pages=False
        run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'paused')
            self.assertIn('first page',row['message'])
        self.assertEqual(t.metadata(),old)
        self.assertEqual(runs.merge_queue.queue(t.db,run),[])

    def test_pause_and_resume(self):
        self.check_resume(False)

    def test_resume_pre_catalogue_change(self):
        self.check_resume(True)

    def test_resume_pre_scope_change(self):
        self.check_resume(False,pre_scope=True)

    def check_resume(self,legacy,pre_scope=False):
        t=self.t
        self.interrupt_once=True
        t.legacy()
        run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            if pre_scope:
                with patch.object(verification.model,'CATALOGUE_SCOPE',''):
                    t.manager.tick(db)
                with db:
                    db.execute("UPDATE section_reviews SET receipt=json_remove(receipt,'$.scopedReview')")
            elif legacy:
                with patch.object(codex_review,'RULES',codex_review.LEGACY_RULES):
                    t.manager.tick(db)
                with db:
                    db.execute("UPDATE section_reviews SET receipt=json_remove(receipt,'$.catalogueRules')")
            else:
                t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'paused',row)
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY))
            for _ in range(2):
                t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['completion'],'Awaiting review',row)
            self.assertEqual(len(self.turns),2)
            self.assertEqual(self.instructions[0],self.instructions[-1])
            self.assertEqual('unrequested detail' in self.instructions[-1],not pre_scope)
            self.assertEqual('catalogue date is the meeting date' in self.instructions[-1],not legacy)
            self.assertEqual(len(self.source_calls),4)
            self.assertEqual(runs.class_usage(db,run=run),(0,0,0,0))
        t.http.request.assert_not_called()

    def test_resume_dispatches_selected_classifier(self):
        t=self.t
        t.legacy()
        t.manager.models=[dict(name='fixture',efforts=['medium'])]
        with patch.object(codex_plan,'models',return_value=[dict(name='original',default=True,efforts=['medium'])]):
            run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            t.manager.command(t.db,dict(action='pause',id=run,city=fixture.CITY))
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['spec']['classModel'],'codex:original')
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY,allowCodex=True,
                modelSnapshot={str(run):row['updated']},modelChanges=dict(classModel=dict(name='fixture',effort='medium'))))
            t.manager.tick(db)
            self.assertEqual(len(self.turns),2)
            self.assertEqual(db.execute('SELECT model,status FROM verification_jobs WHERE run=?',(run,)).fetchone()[:],
                             ('codex:fixture','staged'))
        t.http.request.assert_not_called()

    def test_change_after_interruption_preserves_saved_reader(self):
        t=self.t
        t.legacy()
        self.interrupt_once=True
        spec=dict(city=fixture.CITY,lanes=['classify'],workflow='complete',undated=True,sectional=True,
                  completeArchive=True,classModel='codex',classEffort='medium',reviewBeforeMerge=True)
        run=t.manager.command(t.db,self.signed(dict(spec=spec)))['id']
        with closing(runs.database()) as db:
            t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'paused',row)
            self.assertEqual(row['pinnedModel']['model'],'codex:fixture')
            t.manager.models=[dict(name='next',efforts=['low'])]
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY,
                allowCodex=True,modelSnapshot={str(run):row['updated']},
                modelChanges=dict(classModel=dict(name='next',effort='low'))))
            t.manager.tick(db)
            self.assertEqual(len(self.turns),2)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['spec']['classModel'],'codex:next')
            self.assertEqual(db.execute('SELECT model,status FROM verification_jobs WHERE run=?',(run,)).fetchone()[:],
                             ('codex:fixture','staged'))
        t.http.request.assert_not_called()

    def test_batch_and_access(self):
        t=self.t
        spec=dict(city=fixture.CITY,lanes=['classify'],workflow='complete',undated=True,
                  classModel='codex',classEffort='medium',reviewBeforeMerge=True)
        args=self.signed(dict(spec=spec))
        self.account='apiKey'
        t.manager.command(t.db,dict(args,action='preview'))
        with self.assertRaisesRegex(ValueError,'Sign in'):
            t.manager.command(t.db,args)
        self.account='chatgpt'
        with self.assertRaisesRegex(ValueError,'allowance'):
            t.manager.command(t.db,dict(args,allowCodex=False))
        with self.assertRaisesRegex(ValueError,'unavailable'):
            t.manager.command(t.db,dict(args,spec=dict(spec,classModel='codex:unknown')))
        row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(len(self.turns),3)
        t.http.request.assert_not_called()

    def test_separate_queue(self):
        t=self.t
        t.args=dict(action='verify',model='codex:fixture',effort='medium',allowCodex=True,
                    items=t.args['items'],shareOriginals=True,allowStore=False,autoReview=True,reviewBeforeMerge=True)
        job=t.finish('staged')
        self.assertEqual((job['inputs'],job['outputs']),(210,36))
        self.assertEqual(t.manager.verifier.reserve,0)
        t.http.request.assert_not_called()
