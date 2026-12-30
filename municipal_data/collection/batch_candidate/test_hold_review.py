"""Offline gate checks, with synthetic evidence unless a sealed receipt is present."""
from contextlib import closing
from pathlib import Path
import tempfile
import json
import sqlite3
from unittest import TestCase, skipUnless
from unittest.mock import patch
import ledger as L
from .holdout_fixture import historical_inputs
from . import contract as C, document as D, hold_review as H, test_document as F, workflow as W
from . import comparison as X, store as S, report
from .test_responses import Simulated


def warning(field='date',kind='missing',source='p1.001'):
    return dict(field=field,kind=kind,source=source,reason='Separate record absent')


def impact(choice='informational',reason='p1.001 [[Council meeting]] establishes the meeting independently.'):
    return dict(choice=choice,reason=reason)


class Gates(TestCase):
    def historical_inputs(self):
        self.enterContext(historical_inputs())

    def worker(self,p):
        db=S.init(sqlite3.connect(':memory:'))
        self.addCleanup(db.close)
        db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(1,C.digest(p),L.encode(p)))
        W.plan(db,W.models(),'standard')
        return db

    def test_worker_reports_decision_limitation_after_one_adjudication(self):
        db=self.worker(F.source())
        a=F.pair()
        a['initial']['uncertain']=[warning('topic')]
        a['adjudicate']=dict(initial_0=impact('decision_only'))
        for op in (*C.READS,'adjudicate'):
            row,=db.execute("SELECT * FROM requests WHERE state='queued'")
            self.assertEqual(op,row['stage'])
            body=W.message(db,1,op)
            C.check(a[op],body['text']['format']['schema'])
            self.assertEqual(row['id'],W.identity(db,1,op,body))
            db.execute("UPDATE requests SET state='done',answer=? WHERE id=?",(L.encode(a[op]),row['id']))
            W.advance(db)
        self.assertEqual(3,db.execute("SELECT count(*) FROM requests").fetchone()[0])
        result=report.report(db)['documents'][0]
        self.assertEqual('pending_approval',result['state'])
        self.assertEqual('held',result['gates']['decision_extraction']['state'])
        view=X.pipeline_views(db,1)[1]
        self.assertFalse(view['decision_eligibility'])
        self.assertIn('Separate record absent',view['uncertainty'])

    def test_failure_does_not_cancel_other_check_or_repeat_failed_request(self):
        for fail in ('initial','proof'):
            db=self.worker(dict(F.source(),proof_needed=True))
            db.execute("UPDATE requests SET state='error',error='failed' WHERE stage=?",(fail,))
            W.advance(db)
            for stage in (('proof',) if fail=='initial' else C.READS):
                row,=db.execute("SELECT * FROM requests WHERE state='queued'")
                self.assertEqual(stage,row['stage'])
                answer={'1':dict(finding='faithful',observation='Original matches')} if stage=='proof' else F.reading()
                db.execute("UPDATE requests SET state='done',answer=? WHERE id=?",(L.encode(answer),row['id']))
                W.advance(db)
            r=json.loads(db.execute('SELECT result FROM docs').fetchone()[0])
            self.assertEqual('held',r['state'])
            self.assertEqual('verified' if fail=='proof' else 'held',r['classification'])
            self.assertEqual('held' if fail=='proof' else 'verified',r['gates']['searchable_text']['state'])
            self.assertEqual(1,db.execute("SELECT count(*) FROM requests WHERE stage=?",(fail,)).fetchone()[0])

    def test_scoped_without_changing_claims(self):
        p,a=F.source(),F.pair()
        before=C.resolve(p,dict(s0001=a))
        a['initial']['uncertain']=[warning(),warning('topic')]
        body=C.body(p,'adjudicate',a,W.models())
        self.assertEqual(set(body['text']['format']['schema']['properties']),{'initial_0','initial_1'})
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['state'])
        a['adjudicate']=dict(initial_0=impact(),initial_1=impact('decision_only'))
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual((r['state'],r['claims']),('pending_approval',before['claims']))
        self.assertTrue(r['date_gate_passed'])
        self.assertFalse(r['merge_authorized'] or r['decision_extraction_authorized'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])
        self.assertEqual(1,len(r['gates']['informational']))
        self.assertEqual(['open','open'],[w['state'] for w in r['audit']['s0001']])
        a['adjudicate']['initial_1']=impact()
        with self.assertRaises(ValueError):
            C.resolve(p,dict(s0001=a))
        a['adjudicate'].pop('initial_1')
        with self.assertRaises(ValueError):
            C.resolve(p,dict(s0001=a))

    def test_required_date_invalid_pointer_and_contradiction(self):
        p,a=F.source(),F.pair()
        for v in a.values():
            v['claims'].remove(F.field(v,'date'))
            v['uncertain']=[warning()]
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['classification'])
        with self.assertRaises(ValueError):
            C.body(p,'adjudicate',a,W.models())
        a=F.pair()
        a['initial']['uncertain']=[warning(source='p9.009')]
        with self.assertRaises(ValueError):
            C.resolve(p,dict(s0001=a))
        a['initial']['uncertain']=[warning(kind='conflict')]
        a['adjudicate']=dict(c0=F.verdict('A'),initial_0=impact())
        with self.assertRaises(ValueError):
            C.resolve(p,dict(s0001=a))

    def test_literal_and_both_references_required(self):
        p,a=F.source(),F.pair()
        p['spans']['p1.002']='Closing names, closing names.'
        p['atoms']['a']['refs'].append('p1.002')
        a['initial']['uncertain']=[warning(source='p1.002')]
        for reason in ('p1.001 [[Closing names]]','p1.002 [[Closing names]]',
                       'p1.001 p1.002 [[names]]','p1.001 p1.002 [[wrong]]',
                       'p1.0010 p1.002 [[Closing names]]','p1.001 p1.002 [[Council meeting]]'):
            a['adjudicate']=dict(initial_0=impact(reason=reason))
            self.assertEqual('held',C.resolve(p,dict(s0001=a))['state'],reason)
        a['adjudicate']=dict(initial_0=impact(reason='p1.001 p1.002 [[Closing names]] No dated signature.'))
        self.assertEqual('verified',C.resolve(p,dict(s0001=a))['classification'])

    def test_auxiliary_month_spacing_never_establishes_governing_date(self):
        p,a=F.source(),F.pair()
        literal='05 October2025'
        p['spans']['p1.001']+='\n'+literal
        a['initial']['date_notes']=[dict(role='issued',quote=literal,value='2025-10-05',source='p1.001')]
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual(('verified','2025-06-12'),(r['classification'],r['meeting_date']))
        self.assertEqual(('other',False,None),tuple(r['date_notes'][0][k] for k in ('role','role_verified','action_date')))
        self.assertFalse(D.dated_line('2025-10-05',literal))
        for k,v in [('quote','05 October 2025'),('value','2025-10-06'),('source','p2.001')]:
            b=dict(a,initial=dict(a['initial'],date_notes=[dict(a['initial']['date_notes'][0],**{k:v})]))
            self.assertEqual('held',C.resolve(p,dict(s0001=b))['state'])

    def test_warning_quote_recovery_only_within_one_passage(self):
        p,a=F.source(),F.pair()
        a['initial']['uncertain']=[warning('topic')]
        p['spans']['p1.001']+='\nLibrary’s report 2025'
        def check(quote):
            a['adjudicate']=dict(initial_0=impact('decision_only',f'p1.001 [[{quote}]] Separate report absent.'))
            return C.resolve(p,dict(s0001=a))
        r=check("Library's report 2025")
        self.assertEqual('verified',r['classification'])
        self.assertEqual(r['audit']['s0001'][0]['citation'],dict(source='p1.001',
            literal='Library’s report 2025',submitted="Library's report 2025",recovered_punctuation=True))
        self.assertEqual('held',check("Library's report 2024")['classification'])
        p['spans']['p1.001']+='\nLibrary‘s report 2025'
        self.assertEqual('held',check("Library's report 2025")['classification'])

    def test_proof_and_transport_independence(self):
        p,a=dict(F.source(),proof_needed=True),F.pair()
        for result in (C.resolve(p,dict(s0001=a),failures=[('document','proof','503')]),
                       C.resolve(p,dict(s0001=a,document=dict(proof={'1':dict(finding='ocr',observation='Missing name')})))):
            self.assertEqual(('held','verified'),(result['state'],result['classification']))
            self.assertEqual('held',result['gates']['searchable_text']['state'])
            self.assertFalse(result['date_gate_passed'] or result['merge_authorized'])
        r=C.resolve(p,dict(s0001=a,document=dict(proof={'1':dict(finding='faithful',observation='Original matches')})),
                    failures=[('s0001','adjudicate','503')])
        self.assertEqual('held',r['classification'])
        self.assertEqual('verified',r['gates']['searchable_text']['state'])
        self.assertFalse(r['gates']['searchable_text']['publication_authorized'])

    def test_transcription_alone_requires_original_image_support(self):
        p,a=F.source(),F.pair()
        a['initial']['uncertain']=[warning(kind='extraction_defect')]
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['classification'])
        p['images']['p1.image']='fixture'
        p['atoms']['a']['refs'].append('p1.image')
        for v in a.values():
            v['visuals']=[dict(source='p1.image',legible=True,observation='Printed date')]
            F.field(v,'date').update(source='p1.image')
        a['adjudicate']=dict(initial_0=impact('text_only','p1.001 [[Council meeting]] date clear on p1.image'))
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual(('held','verified'),(r['state'],r['classification']))
        self.assertEqual('held',r['gates']['searchable_text']['state'])
        a['independent']['visuals'][0]['legible']=False
        a.pop('adjudicate')
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['classification'])

    @skipUnless(H.REMAINING.is_file(),'Saved Low ledgers unavailable')
    def test_single_fresh_count_and_durable_unknown(self):
        self.historical_inputs()
        for oversized in (True,False):
            with tempfile.TemporaryDirectory() as folder:
                root=Path(folder)/'impact'
                api=Simulated()
                api.lost=TimeoutError('POST acknowledgement lost')
                with patch.object(H,'ROOT',root),patch.object(H,'DB',root/'impact.sqlite3'):
                    if oversized:
                        with patch.object(api,'count',return_value=7000),self.assertRaises(ValueError):
                            H.submit(api)
                        self.assertFalse(api.calls)
                        continue
                    H.submit(api)
                    self.assertEqual(['responses/input_tokens','responses'],[v[1] for v in api.calls])
                    with self.assertRaises(FileExistsError):
                        H.submit(api)
                    with closing(L.connect(H.DB,'ro')) as db:
                        self.assertEqual('uncertain',db.execute('SELECT state FROM jobs').fetchone()[0])
                        self.assertEqual([(32334,'impact')],[tuple(v) for v in db.execute('SELECT doc,stage FROM requests')])
                        self.assertEqual(15000000,W.spent(db))
                    with self.assertRaises(ValueError):
                        H.receipt()
                    self.assertEqual(1,len(api.remote))

    @skipUnless(H.DB.is_file(),'No previous impact receipt')
    def test_offline_sealed_impact(self):
        self.historical_inputs()
        summary=H.replay()
        self.assertEqual(7,len(summary['documents']))
        self.assertLessEqual(summary['impact']['reservation_nanousd'],H.CAP)
        for d in summary['documents']:
            r=d['result']
            self.assertFalse(r['merge_authorized'] or r['decision_extraction_authorized'])
            if d['id']!=summary['impact']['id']:
                self.assertEqual('held',r['state'])
            elif r['state']=='pending_approval':
                self.assertEqual('held',r['gates']['decision_extraction']['state'])
                self.assertTrue(all(w['impact'] for w in r['audit']['s0001'] if w.get('state')=='open'))
