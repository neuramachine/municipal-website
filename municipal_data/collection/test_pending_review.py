import json
import unittest
from unittest.mock import patch,Mock

import ledger as L
import pending_review as pending
from batch_candidate import test_catalogue


class ReviewFixture(unittest.TestCase):
    dated=False
    def setUp(self):
        self.case=test_catalogue.CatalogueTests()
        self.addCleanup(self.case.doCleanups)
        from batch_candidate import agent_check
        import pymupdf
        fetch=agent_check.fetch
        def issued(row,hosts):
            raw,receipt=fetch(row,hosts)
            if row['url'].endswith('f.pdf'):
                with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                    pdf[0].insert_text((40,140),'Ashdod Council')
                    if self.dated:
                        pdf[0].insert_text((40,170),'Issued 2025-06-12')
                    raw=pdf.tobytes()
            return raw,receipt
        if self.dated:
            reply=agent_check.Script.reply
            def dated(*args):
                result=reply(*args)
                text=result[0]['output'][0]['content'][0]
                answer=json.loads(text['text'])
                for finding in answer.get('findings',[]):
                    if finding['field']=='date':
                        finding.update(status='supported',value='issued:2025-06-12',reason='Printed issue date')
                        answer['date_observations']=[dict(function='issued',normalized='2025-06-12',
                            printed='2025-06-12',refs=finding['refs'],reason='Printed issue date',weekday='none',century=False)]
                text['text']=L.encode(answer)
                return result
            self.enterContext(patch.object(agent_check.Script,'reply',dated))
        with patch.object(agent_check,'fetch',issued):
            work,self.item=self.case.run_scholarship(disagreement=True)
        self.db=self.case.db
        self.body=dict(self.db.execute('SELECT item,revision,signature FROM items JOIN merge_proposals ON item=id WHERE id=?',
                                       (self.item['id'],)).fetchone())
        self.body.update(action='checkPending',allowCodex=True,allowStore=True)
        self.client=Mock()
        self.client.turn.side_effect=self.turn
        self.enterContext(patch.object(pending.codex_plan,'session')).return_value.__enter__.return_value=(self.client,None)
        self.enterContext(patch.object(pending.codex_plan,'signed_in'))
        def cite(value,quote=None):
            return dict(value=value,page=1,quote=quote or value)
        self.answer=dict(verdict='confirmed',role=cite('notice','Ashdod scholarship rules allow applications'),
                         title=cite('Ashdod scholarship rules'),issuer=cite('Ashdod Council'),
                         municipality=cite('Ashdod'),date=dict(value='',page=0,quote=''),reason='Printed eligibility heading')

    def turn(self,cwd,spec,inputs,**options):
        self.assertTrue(options['isolated'])
        self.assertEqual(spec['effort'],'high')
        self.assertIs(type(options['source']),pending.codex_review.Source)
        self.assertEqual(inputs[2]['type'],'image')
        self.assertEqual(list(json.loads(inputs[0]['text'])),['document_types'])
        options['before_turn']('fixture')
        return self.answer,dict(totalTokens=10)

    def queue(self):
        return self.case.manager.command(self.db,dict(action='queuePending',allowCodex=True,
            allowStore=True,targets=[self.body,self.body]))['queued']

    def old_opinion(self):
        control=self.case.control
        with control:
            control.execute("""INSERT INTO verification_jobs(item,revision,comparison,effort,status,comparison_result)
                VALUES(:item,:revision,:signature,'medium','uncertain',:answer)""",
                dict(self.body,answer=json.dumps(dict(evidence=[dict(decision='unable_to_judge')]))))
            ident=control.execute('SELECT last_insert_rowid()').fetchone()[0]
            control.execute("INSERT INTO verification_calls VALUES(?,'comparison 1/1',0,120,40)",(ident,))
        self.body.update(opinion=ident,acknowledge=True)
        return control


class DatedFollowup(ReviewFixture):
    dated=True

    def compare(self,*,archive=True,wrong=False):
        import review_model
        self.answer.update(date=dict(value='issued:2025-06-12',page=1,quote='2025-06-12'))
        if wrong:
            self.answer['issuer']['quote']='Wrong council'
        def reply(body,key,usage):
            self.assertEqual('confirmation' in body['text']['format']['schema']['properties'],archive)
            usage(120,40)
            answer=dict(reason='Printed heading',evidence='Page one',all_pages_inspected=True,
                        page_checks=[dict(page=1,observation='Scholarship rules')],decision='retain',uncertainty='',
                        municipality='Ashdod',publisher='Ashdod',relationship='municipal',source_only=True,
                        title='Ashdod scholarship rules',role='notice',topics=['education'],coverage=[],
                        dates=[dict(field='issued',value='2025-06-12')],year_field='issued')
            if archive:
                answer['confirmation']=self.answer
            return answer,dict(rendered_pages=1,model=body['model'],input_tokens=120,output_tokens=40)
        m=self.case.manager
        entry=dict(id=self.body['item'],signature=self.body['signature'],revision=self.body['revision'])
        args=dict(action='verify',compare=True,archiveConfirmed=archive,items=[entry],reviewBeforeMerge=True,
                  allowStore=archive,shareOriginals=True,model='gpt-5.4',effort='high',limitCents=60,availableCents=100,
                  grantUntil='2099-01-01',allowAPI=True,apiKey='sk-'+'test'*6)
        with patch.object(review_model,'call',side_effect=reply) as api:
            result=m.command(self.db,args)
            m.verifier.thread.join(30)
            self.assertEqual(api.call_count,1)
        return tuple(self.case.control.execute('SELECT status,message FROM verification_jobs WHERE batch=?',(result['batch'],)).fetchone())

    def test_high_review_archives_only_the_evidence_confirmed_proposal(self):
        self.assertEqual(self.compare(),('agreement','Automatically archived'))
        item=L.get(self.db,'items',self.body['item'])
        self.assertEqual(item['step'],'done')
        self.assertEqual(json.loads(item['receipt'])['approval']['method'],'automatic')

    def test_high_review_agreement_alone_cannot_archive(self):
        self.assertEqual(self.compare(wrong=True)[0],'agreement')
        self.assertEqual(L.get(self.db,'items',self.body['item'])['step'],'merge')
        self.assertEqual(self.compare(archive=False)[0],'agreement')
        self.assertEqual(L.get(self.db,'items',self.body['item'])['step'],'merge')

    def test_confirmed_in_scope_original_is_archived_once(self):
        control=self.old_opinion()
        self.answer.update(connection=dict(document='',date='',quote=''),
                           date=dict(value='issued:2025-06-12',page=1,quote='2025-06-12'))
        self.assertEqual(self.queue(),1)
        self.assertTrue(pending.process_one(self.case.manager,control))
        result=tuple(control.execute('SELECT status,reason FROM pending_pdf_checks').fetchone())
        self.assertEqual(result,('stored',None))
        self.assertEqual(self.queue(),0)
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'done')


class IndependentCheck(ReviewFixture):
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
        self.answer['role']['quote']='fabricated original'
        for _ in range(2):
            result=self.case.manager.command(self.db,self.body)
            self.assertEqual(result['status'],'held',result)
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')

    def test_new_dispute_uses_same_verified_storage(self):
        with self.case.control:
            self.case.control.execute("UPDATE runs SET spec=json_set(spec,'$._checkPending',1)")
        outcome=dict(stage='staged')
        pending.follow_up(self.case.manager,self.db,self.case.control,self.item['id'],
                          dict(_archiveConsent=dict(policy='eligible')),outcome)
        self.assertIn('Queued',outcome['detail'])
        self.client.turn.assert_not_called()
        self.assertTrue(pending.process_one(self.case.manager,self.case.control))
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'done')
        self.assertEqual(self.client.turn.call_count,1)

    def test_wrong_page_title_role_and_uncertainty(self):
        with pending.closing(pending.A.open_managed(self.item['id'])) as worker:
            _,proof=pending.prepare(self.db,worker,self.body,'eligible',self.case.control)
        for field,edit in [('role',dict(page=2)),('title',dict(value='Changed')),('role',dict(value='other')),
                           ('issuer',dict(value='Other council')),('date',dict(value='reporting:2025')),
                           ('municipality',dict(value='Other city')),('title',dict(quote='Ashdod'))]:
            answer=dict(self.answer,**{field:dict(self.answer[field],**edit)})
            self.assertFalse(pending.confirmed(answer,proof),field)
        self.assertFalse(pending.confirmed(dict(self.answer,verdict='uncertain'),proof))

    def test_stopped_hidden_run_one_explicit_followup(self):
        control=self.old_opinion()
        with control:
            control.execute("UPDATE runs SET status='stopped',spec=json_set(spec,'$.start',2023,'$.end',2026)")
            control.execute("INSERT INTO desk_settings SELECT 'deleted-result:'||id,1 FROM runs")
        self.assertEqual(pending.enqueue(self.db,control,[self.body],automatic=True)['queued'],0)
        self.assertEqual(self.queue(),1)
        self.assertEqual(self.queue(),0)
        self.answer.update(verdict='uncertain',reason='The annex has no printed date',
                           connection=dict(document='parent',date='2021-03-14',quote='14 במרץ 2021'))
        with patch.object(pending,'related_pages',return_value={'parent':dict(header='14 ב מרץ 2021')}):
            self.assertTrue(pending.process_one(self.case.manager,control))
        self.assertFalse(pending.process_one(self.case.manager,control))
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(self.client.turn.call_args.kwargs['schema'],pending.FOLLOW_SCHEMA)
        status,reason=control.execute('SELECT status,reason FROM pending_pdf_checks').fetchone()
        self.assertEqual(status,'held')
        self.assertIn('2021-03-14 is outside',reason)
        self.assertIn(self.answer['reason'],reason)
        self.assertEqual(control.execute('SELECT status FROM runs').fetchone()[0],'stopped')
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')
        self.assertEqual(self.queue(),0)

    def test_escalation_is_bound_to_exact_completed_opinion(self):
        control=self.old_opinion()
        for change in (dict(acknowledge=False),dict(opinion=0),dict(revision=9)):
            self.assertEqual(pending.enqueue(self.db,control,[dict(self.body,**change)])['queued'],0)
        for field,value in [('effort','high'),('status','differences'),('revision',999),
                            ('comparison_result','{"evidence":[{"decision":"exclude"}]}')]:
            with control:
                control.execute('SAVEPOINT change')
                control.execute('UPDATE verification_jobs SET '+field+'=?',(value,))
                self.assertFalse(pending.escalation(control,self.body))
                control.execute('ROLLBACK TO change')
        with control:
            control.execute('UPDATE verification_calls SET outputs=NULL')
        self.assertEqual(self.queue(),0)
        with control:
            control.execute('UPDATE verification_calls SET outputs=40')
        self.assertEqual(self.queue(),1)
        self.old_opinion()
        self.assertTrue(pending.process_one(self.case.manager,control))
        self.client.turn.assert_not_called()

    def test_uncertain_opinion_cannot_supply_child_date(self):
        control=self.old_opinion()
        self.assertEqual(self.queue(),1)
        self.answer['connection']=dict(document='',date='',quote='')
        self.assertTrue(pending.process_one(self.case.manager,control))
        self.assertEqual(self.client.turn.call_count,1)
        self.assertIn('No independently verified date',control.execute('SELECT reason FROM pending_pdf_checks').fetchone()[0])
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')
        proof=dict(years=[2025],block='',related={'A':dict(header='15.04.2025')})
        cite=dict(document='A',date='2025-04-15',quote='15.04.2025')
        self.assertFalse(pending.scope_issue(dict(connection=cite),proof))
        for change in (dict(document='B'),dict(quote='16.04.2025'),dict(date='2025-04-16')):
            self.assertTrue(pending.scope_issue(dict(connection=dict(cite,**change)),proof))

    def test_grant_for_unanswered_thread_is_consumed_once(self):
        control=self.old_opinion()
        self.assertEqual(self.queue(),1)
        def interrupted(*args,**kw):
            kw['before_turn']('original-thread')
            raise TimeoutError('No answer')
        self.client.turn.side_effect=interrupted
        self.assertTrue(pending.process_one(self.case.manager,control))
        for thread in ('wrong-thread','original-thread','original-thread'):
            with self.db:
                if thread=='original-thread':
                    self.db.execute("DELETE FROM events WHERE action='pending_retry_authorized' AND json_extract(info,'$.thread')='wrong-thread'")
                L.event(self.db,'item',self.body['item'],'pending_retry_authorized',
                        dict(signature=self.body['signature'],thread=thread))
            with control:
                control.execute("UPDATE pending_pdf_checks SET status='queued'")
            self.assertTrue(pending.process_one(self.case.manager,control))
            self.assertEqual(self.client.turn.call_count,1 if thread=='wrong-thread' else 2)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')

    def test_sqlite_busy_retries_only_the_result_write(self):
        import sqlite3
        calls=[]
        record=L.event
        def busy(db,entity,ref,action,info):
            record(db,entity,ref,action,info)
            if action=='pending_result':
                calls.append(info)
                if len(calls)==1:
                    exc=sqlite3.OperationalError('database is locked')
                    exc.sqlite_errorcode=sqlite3.SQLITE_BUSY
                    raise exc
        with patch.object(L,'event',side_effect=busy):
            result=self.case.manager.command(self.db,self.body)
        self.assertEqual(result['status'],'stored',result)
        self.assertEqual(len(calls),2)
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE action='pending_result'").fetchone()[0],1)

    def test_failed_write_preserves_receipt_without_approval(self):
        with patch.object(L,'event',side_effect=OSError('unavailable')):
            held=pending.save_reply(self.db,self.body['item'],dict(answer=self.answer))
        self.assertEqual(held['status'],'held')
        name=held['reason'].split()[-1]
        saved=L.read(L.STATE/'objects'/name[:2]/name)
        self.assertEqual(saved['receipt']['answer'],self.answer)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')

    def test_correct_page_request_in_same_turn(self):
        def turn(cwd,spec,inputs,**options):
            source=options['source']
            for query,pages in [('',[source.total+1]),('invalid',[1])]:
                result=source.read(dict(query=query,pages=pages))
                self.assertEqual([x['type'] for x in result],['inputText'])
                self.assertIn('No evidence returned',result[0]['text'])
            self.assertEqual(source.opened,{1})
            with self.assertRaises(ValueError):
                source.read(dict(query='',pages=[0]))
            self.assertEqual(source.read(dict(query='zoom:5',pages=[1]))[-1]['type'],'inputImage')
            return self.turn(cwd,spec,inputs,**options)
        self.client.turn.side_effect=turn
        self.assertEqual(self.case.manager.command(self.db,self.body)['status'],'stored')
        self.assertEqual(self.client.turn.call_count,1)

    def test_snapshot_restart_and_interrupted_turn(self):
        self.assertEqual(self.queue(),1)
        self.assertEqual(self.queue(),0)
        def lost(*args,**kw):
            kw['before_turn']('lost')
            raise TimeoutError('No answer')
        self.client.turn.side_effect=lost
        self.assertTrue(pending.process_one(self.case.manager,self.case.control))
        with self.case.control:
            self.case.control.execute("UPDATE pending_pdf_checks SET status='queued'")
        self.assertTrue(pending.process_one(self.case.manager,self.case.control))
        self.assertEqual(self.client.turn.call_count,1)
        self.assertEqual(L.get(self.db,'items',self.item['id'])['step'],'merge')
        self.assertFalse(self.case.manager.slots)

    def test_no_implicit_grant_or_stale_approval(self):
        self.assertFalse(pending.enqueue(self.db,self.case.control,[self.body],automatic=True)['queued'])
        for key in ('allowCodex','allowStore'):
            with self.assertRaises(ValueError):
                self.case.manager.command(self.db,dict(self.body,action='queuePending',targets=[self.body],**{key:False}))
        self.assertEqual(self.queue(),1)
        self.case.manager.codex_hold='Access unavailable'
        self.assertFalse(pending.process_one(self.case.manager,self.case.control))
        self.case.manager.codex_hold=''
        with self.db:
            self.db.execute('UPDATE items SET revision=revision+1 WHERE id=?',(self.body['item'],))
        self.assertTrue(pending.process_one(self.case.manager,self.case.control))
        self.client.turn.assert_not_called()

    def test_wrong_reporting_period_or_function(self):
        with pending.closing(pending.A.open_managed(self.item['id'])) as worker:
            _,proof=pending.prepare(self.db,worker,self.body,'eligible',self.case.control)
        proof['expected']['date']='reporting:2025'
        proof['support']['date']=[[dict(page=1,text='2025 report issued 2026')]]*2
        answer=dict(self.answer,date=dict(value='reporting:2025',page=1,quote='2025'))
        self.assertTrue(pending.confirmed(answer,proof))
        for value,quote in [('reporting:2025','2026'),('reporting:2026','2026'),('issued:2025','2025')]:
            self.assertFalse(pending.confirmed(dict(answer,date=dict(value=value,page=1,quote=quote)),proof))

    def test_extra_pages_and_zoom_only_for_selected_pdf(self):
        import pymupdf
        with pymupdf.open() as pdf:
            for n in range(3):
                pdf.new_page().insert_text((40,80),f'Printed heading {n+1}')
            raw=pdf.tobytes()
        path=L.STATE/'more.pdf'
        path.write_bytes(raw)
        _,source=pending.pages_for(dict(path=str(path),sha=L.sha(raw)),{1})
        self.assertEqual(source.opened,{1})
        self.assertIn('Printed heading 3',source.read(dict(query='heading 3',pages=[]))[0]['text'])
        self.assertEqual(source.read(dict(query='',pages=[3]))[-1]['type'],'inputImage')
        self.assertEqual(source.read(dict(query='zoom:1',pages=[3]))[-1]['type'],'inputImage')
        with self.assertRaises(ValueError):
            source.read(dict(query='',pages=[4]))
        self.assertEqual(source.opened,{1,3})


class ArchiveSampling(unittest.TestCase):
    def test_sample_and_flag_only(self):
        case=test_catalogue.CatalogueTests()
        self.addCleanup(case.doCleanups)
        _,item=case.run_scholarship()
        self.assertEqual(item['step'],'done')
        self.assertTrue(pending.sampled('0cc'+'1'*61))
        self.assertFalse(pending.sampled('0cd'+'1'*61))
        db,ctrl=case.db,case.control
        before=tuple(case.arc.execute('SELECT * FROM documents WHERE id=?',(item['doc'],)).fetchone())
        request=dict(action='auditBatch',batch=1,allowCodex=True)
        with self.assertRaises(ValueError):
            case.manager.command(db,request)
        with ctrl:
            ctrl.execute("UPDATE runs SET spec=json_set(spec,'$._checkPending',1)")
        with patch.object(pending,'sampled',return_value=True):
            self.assertEqual(pending.schedule_audits(db,ctrl),0)
            with self.assertRaises(ValueError):
                case.manager.command(db,dict(request,allowCodex=False))
            self.assertEqual(case.manager.command(db,request)['queued'],1)
            self.assertEqual(case.manager.command(db,request)['queued'],0)
            def read(model,inputs,source,reserve):
                self.assertNotIn('Ashdod scholarship rules',inputs[0]['text'])
                reserve('audit-thread')
                return dict(verdict='uncertain',reason='Different issuer'),dict(totalTokens=20)
            with patch.object(pending,'read_original',side_effect=read) as calls:
                self.assertTrue(pending.process_one(case.manager,ctrl))
                self.assertFalse(pending.process_one(case.manager,ctrl))
                self.assertEqual(calls.call_count,1)
        self.assertEqual(ctrl.execute('SELECT status FROM pending_pdf_checks').fetchone()[0],'flagged')
        self.assertTrue(db.execute("SELECT 1 FROM issues WHERE category='Archive audit' AND ref=?",(item['id'],)).fetchone())
        self.assertEqual(before,tuple(case.arc.execute('SELECT * FROM documents WHERE id=?',(item['doc'],)).fetchone()))
        self.assertEqual(item,L.get(db,'items',item['id']))
