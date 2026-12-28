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
        from batch_candidate import agent_check
        import pymupdf
        fetch=agent_check.fetch
        def issued(row,hosts):
            raw,receipt=fetch(row,hosts)
            if row['url'].endswith('f.pdf'):
                with pymupdf.open(stream=raw,filetype='pdf') as pdf:
                    pdf[0].insert_text((40,140),'Ashdod Council')
                    raw=pdf.tobytes()
            return raw,receipt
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

    def queue(self):
        return self.case.manager.command(self.db,dict(action='queuePending',allowCodex=True,
            allowStore=True,targets=[self.body,self.body]))['queued']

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
