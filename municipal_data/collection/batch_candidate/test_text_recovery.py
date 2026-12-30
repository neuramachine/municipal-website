"""Synthetic contracts and worker receipts. No archive, provider or reference data."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import context_review,contract as C,document as D,report,store as S,workflow as W,text_recovery as R
from . import test_candidate as fixtures,test_document as T
from .test_responses import Simulated

DAMAGED='Parking limit 19:00 to 0'
CORRECT='Parking limit 19:00 to 07:00'


def packet(i=1):
    p=T.source(i)
    p.update(proof_needed=True,excerpts={'1':fixtures.TEXT,'2':DAMAGED},
             proof_images={'p1.image':'pageone','p2.image':'pagetwo'})
    p['coverage'].update(units=2,ocr=[2])
    p['text_recovery']=dict(version=R.VERSION,sha=p['bound']['sha'],original=C.digest(p['excerpts']),local={})
    return p


def edit(before=DAMAGED,after=CORRECT,kind='numeric'):
    return dict(finding=kind,complete=True,edits=[dict(before=before,after=after)],observation='Compared row to image')


def clean():
    return dict(finding='faithful',complete=True,edits=[],observation='All columns legible and faithful')


def results(p,first,second=None,reads=None):
    a=dict(s0001=reads or T.pair(),document=dict(proof={'1':clean(),'2':first}))
    if second:
        a['verification']=dict(proof={'2':second})
    return C.resolve(p,a)


class Recovery(TestCase):
    def test_horizontal_positions_require_one_run_and_unique_anchor(self):
        def line(word,x,y=100):
            return dict(dir=(1,0),wmode=0,spans=[dict(size=10,chars=[
                dict(c=c,origin=(x+j*5,y),bbox=(x+j*5,y-8,x+j*5+5,y)) for j,c in enumerate(word)])])
        for left,right in [('Acade','my'),('04/11/','2028'),('17:','30'),('Zone-','A2')]:
            block=dict(lines=[line(right,len(left)*5),line(left,0)],bbox=(0,0,70,20))
            raw=right+'\n'+left
            e=R.horizontal(block,raw)
            self.assertEqual(left+right,e['after'])
            self.assertIsNone(R.horizontal(block,raw+'\n'+raw))
            for x,y in [(200,100),(0,104),(0,100)]:
                block['lines'][0]=line(right,x,y)
                self.assertIsNone(R.horizontal(block,raw))

    def test_prepare_routes_real_pdf_and_detects_table_and_date_risks(self):
        import pymupdf
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'notice.pdf'
            with pymupdf.open() as pdf:
                page=pdf.new_page()
                page.insert_text((50,70),'Quarterly fees   12/07/2025    08:45')
                pdf.save(path)
            p=fixtures.packet(4)
            p['bound']['sha']=L.digest(path)
            p['excerpts']['1']='Quarterly fees   12/07/2025    08:45'
            p['coverage'].update(ocr=[],flags={'1':['table']})
            p['proof_images']['p1.image']=dict(page=1)
            before=C.digest(p)
            q=D.organize(R.prepare(p,path))
            self.assertEqual(C.digest(p),before)
            self.assertIn('p1.image',C.refs(q,q['sections']['s0001']))
            self.assertIn('column',q['proof_focus']['1'][0]['check'])
            self.assertIn('dates',q['proof_focus']['1'][0]['check'])
            p['bound']['sha']='other'
            with self.assertRaises(ValueError):
                R.prepare(p,path)

    def test_unique_complete_boundaries_and_overlaps(self):
        text='Fees 100\nHours 0800\nFees 100'
        for rows in ([],[dict(before='Fees 100',after='Fees 101')],
                     [dict(before='Hours',after='Hours 1111')],
                     [dict(before='Hours 0800',after='Hours \ufffd')],
                     [dict(before='Hours 0800',after='Hours 0801'),dict(before='Hours 0800',after='Hours 0802')]):
            self.assertIsNone(R.apply_edits(text,rows))
        for before,after in [('Office 17','Office'),('05232333','05355555'),('Gate A 10 11','Gate A 10')]:
            self.assertFalse(R.anchored(dict(before=before,after=after)))

    def test_two_blind_readings_recover_numeric_ocr_dates_and_alignment(self):
        for old,new,kind in [(DAMAGED,CORRECT,'numeric'),('Printed 5\n202','Printed 2025','reading_order'),
                ('Street cleaning 0ffice','Street cleaning office','ocr'),
                ('Clinic\tOffice\n12\t18','Clinic\tOffice\n18\t12','alignment')]:
            p=packet()
            p['excerpts']['2']=old
            p['text_recovery']['original']=C.digest(p['excerpts'])
            before=C.digest(p)
            first=edit(old,new,kind)
            r=results(p,first,deepcopy(first))
            self.assertTrue(r['proof']['accept'],kind)
            self.assertEqual(C.digest(p),before)
            self.assertEqual('pending_approval',r['state'])
            self.assertEqual(first,r['proof']['observations']['2'])
            self.assertFalse(r['merge_authorized'] or r['decision_extraction_authorized'])
            with patch.object(W,'recheck'):
                self.assertEqual(new,context_review.passages(p,r)[1]['text'])
                r['proof']['corrections']['2']['proposed']='altered'
                with self.assertRaises(ValueError):
                    context_review.passages(p,r)

    def test_no_second_reader_for_already_agreed_geometry(self):
        p=packet()
        p['text_recovery']['local']['2']=dict(method='PDF glyph positions',page=2,edits=edit()['edits'])
        rows={'1':clean(),'2':edit()}
        self.assertIsNone(R.verify_scope(p,rows))
        r=results(p,edit())
        self.assertTrue(r['proof']['accept'])
        self.assertEqual('verified',r['proof']['corrections']['2']['status'])
        self.assertFalse(results(p,clean())['proof']['accept'])
        self.assertFalse(results(p,edit(after='Parking limit 19:00 to 07:30'))['proof']['accept'])
        with self.assertRaises(ValueError):
            results(p,edit(),edit())

    def test_partial_corroboration_does_not_release_excerpt(self):
        p=packet()
        p['excerpts']['2']+='\nOther row 0'
        p['text_recovery'].update(original=C.digest(p['excerpts']),local={
            '2':dict(method='PDF glyph positions',page=2,edits=edit()['edits'])})
        a=edit()
        a['edits'].append(dict(before='Other row 0',after='Other row 2'))
        r=results(p,a)
        self.assertEqual('held',r['state'])
        self.assertEqual(edit()['edits'],r['proof']['corrections']['2']['corroborated'])
        self.assertEqual(C.digest(p['excerpts']),r['proof']['text_sha256'])
        self.assertEqual({'1':'verified_excerpts','2':'partial'},r['page_states'])
        self.assertEqual('partial_excerpts',r['gates']['context_search']['state'])
        with patch.object(W,'recheck'):
            parts=context_review.passages(p,r)
        self.assertEqual([fixtures.TEXT,CORRECT],[v['text'] for v in parts])
        self.assertNotIn('Other row',L.encode(parts))
        self.assertFalse(r['date_gate_passed'] or r['merge_authorized'])

    def test_disputed_line_does_not_join_adjacent_text(self):
        p=packet()
        p['excerpts']['2']='Before\n'+DAMAGED+'\nAfter'
        p['text_recovery']['original']=C.digest(p['excerpts'])
        r=results(p,edit(),edit(after='Parking limit 19:00 to 07:10'))
        self.assertEqual('partial',r['page_states']['2'])
        parts=R.passages(p,r['proof'])
        self.assertEqual(['Before\n','\nAfter'],[v['text'] for v in parts if v['page']==2])
        doc=dict(id=1,sha='test',original='example',passages=parts,gates=r['gates'])
        self.assertFalse(context_review.search([doc],'Before After'))
        self.assertFalse(context_review.search([doc],'19:00'))
        self.assertEqual(2,context_review.search([doc],'After')[0]['page'])

    def test_original_pages_always_available_with_missing_or_unusable_proof(self):
        p=packet()
        p['coverage']['units']=3
        self.assertEqual(dict.fromkeys(('1','2','3'),'original_only'),R.page_states(p,None))
        r=results(p,dict(edit(),complete=False))
        self.assertEqual({'1':'verified_excerpts','2':'original_only','3':'original_only'},r['page_states'])
        self.assertEqual([fixtures.TEXT],[v['text'] for v in R.passages(p,r['proof'])])
        self.assertFalse(r['date_gate_passed'] or r['proof']['accept'])

    def test_pages_are_bound_to_the_original_even_after_a_source_change(self):
        p=packet()
        with TemporaryDirectory() as tmp,patch.object(W,'recheck'),patch.object(W.E,'origin',return_value=({},{})):
            path=Path(tmp)/'page.pdf'
            path.write_bytes(b'fixture')
            p['bound']['sha']=p['text_recovery']['sha']=L.digest(path)
            r=results(p,edit(),edit())
            with patch.object(L,'original',return_value=path):
                view=context_review.page_preview(p,r['proof'],'07:00')
                self.assertEqual([CORRECT],[v['text'] for v in view['passages']])
                self.assertEqual(str(path),view['original'])
                self.assertFalse(view['publication_authorized'] or view['decision_extraction_authorized'])
                path.write_bytes(b'new edition')
                with self.assertRaises(ValueError):
                    context_review.page_preview(p,r['proof'])
            p['bound']['sha']=L.digest(path)
            with self.assertRaises(ValueError):
                R.passages(p,r['proof'])

    def test_disputed_table_does_not_separate_values_from_headers(self):
        p=packet()
        p['coverage']['table_units']=[2]
        p['excerpts']['2']='Hours and locations\n'+DAMAGED
        p['text_recovery']['original']=C.digest(p['excerpts'])
        r=results(p,edit(),edit(after='Parking limit 19:00 to 07:10'))
        self.assertEqual('original_only',r['page_states']['2'])
        self.assertNotIn('Hours and locations',L.encode(R.passages(p,r['proof'])))

    def test_unresolved_findings_block_and_never_rewrite_a_date(self):
        for other in [None,clean(),edit(after='Parking limit 19:00 to 08:00'),dict(edit(),complete=False),
                      edit(kind='unreadable')]:
            r=results(packet(),edit(),other)
            self.assertEqual('held',r['state'])
            self.assertFalse(r['proof']['accept'] or r['date_gate_passed'])
        p=packet()
        a=T.pair()
        for v in a.values():
            v['claims'].remove(T.field(v,'date'))
        r=results(p,edit(),edit(),a)
        self.assertTrue(r['proof']['accept'])
        self.assertFalse(r['date_gate_passed'] or r['date_context'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_a_repair_cannot_change_a_cited_date(self):
        p=packet()
        a=edit(fixtures.TEXT,fixtures.TEXT.replace('2025','2024'))
        r=C.resolve(p,dict(s0001=T.pair(),document=dict(proof={'1':a,'2':clean()}),
                           verification=dict(proof={'1':a})))
        self.assertTrue(r['proof']['accept'])
        self.assertEqual('held',r['classification'])
        self.assertFalse(r['date_gate_passed'])
        self.assertEqual('2025-06-12',r['meeting_date'])
        self.assertIn('Recheck citations',r['label']['uncertainty'])

    def test_targeted_review_contains_only_uncorrected_failed_page(self):
        p=packet()
        first=edit()
        first['observation']='private first opinion'
        scope=R.verify_scope(p,{'1':clean(),'2':first})
        b=C.body(scope,'proof',{},W.models(),render=True)
        for forbidden in (fixtures.TEXT,'pageone','private first opinion',CORRECT):
            self.assertNotIn(forbidden,L.encode(b))
        self.assertEqual({'2':DAMAGED},json.loads(b['input'][0]['content'][0]['text'])['excerpts'])
        self.assertIn('pagetwo',L.encode(b))
        with self.assertRaises(ValueError):
            C.resolve(scope,{})
        with self.assertRaises(ValueError):
            R.assess(p,{'1':clean(),'2':first},{'1':first})
        p['excerpts']['2']='Changed after preparation'
        with self.assertRaises(ValueError):
            R.assess(p,{'1':clean(),'2':first},None)

    def test_unreadable_focus_cannot_be_overruled(self):
        p=packet()
        p['proof_focus']={'2':[dict(check='row order')]}
        a=dict(edit(),checks=dict(f0=dict(finding='unreadable',observation='Ink overlaps print')))
        self.assertIsNone(R.verify_scope(p,{'1':clean(),'2':a}))
        self.assertFalse(results(p,a)['proof']['accept'])

    def test_word_requires_xml_print_and_matching_reader(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'original'
            path.write_bytes(b'sealed original fixture')
            p=packet()
            p['format']='.docx'
            p['bound']['sha']=L.digest(path)
            p['word_evidence']={'2':dict(xml=CORRECT,printed=dict(page=1))}
            p=R.prepare(p,path)
            self.assertTrue(results(p,edit())['proof']['accept'])
            p['word_evidence']['2']['printed']=None
            p=R.prepare(p,path)
            self.assertFalse(results(p,edit())['proof']['accept'])
            r=results(p,clean())
            self.assertFalse(r['proof']['accept'])
            self.assertEqual([fixtures.TEXT],[v['text'] for v in R.passages(p,r['proof'])])


class FakeAPI(Simulated):
    def __init__(self):
        super().__init__()
        self.review=edit()
        self.proofs=[]
        self.fail=False

    def create_response(self,job,rid,body,mode):
        schema=body['text']['format']['schema']
        if body['text']['format']['name']=='source_proof':
            self.proofs.append(body)
            if list(schema['properties'])==['2']:
                if self.fail:
                    raise TimeoutError('unknown')
                answer={'2':self.review}
            else:
                answer={'1':clean(),'2':edit()}
        else:
            answer=T.reading()
        raw,request=super().create_response(job,rid,body,mode)
        raw['output'][0]['content'][0]['text']=L.encode(answer)
        return raw,request


class Worker(TestCase):
    setUp=fixtures.Pilot.setUp
    run_ticks=fixtures.Pilot.run_ticks
    states=fixtures.Pilot.states

    def prepare(self,sibling=False,budget=W.DOLLAR):
        self.enterContext(redirect_stdout(StringIO()))
        self.api=FakeAPI()
        for p in [packet()]+([T.source(2)] if sibling else []):
            self.db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(p['bound']['id'],C.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),'standard')
        W.authorize(self.db,budget)

    def test_reserves_counts_and_sends_once_across_restart(self):
        self.prepare()
        self.run_ticks(1)
        limits=json.loads(self.db.execute('SELECT limits FROM allocations').fetchone()[0])
        self.assertIn('verification/proof',limits)
        self.db.close()
        self.db=S.init(sqlite3.connect(self.path))
        self.run_ticks()
        self.assertEqual(['pending_approval'],self.states())
        self.assertEqual(len(self.api.proofs),2)
        self.assertEqual(4,len([c for c in self.api.calls if c[1]=='responses/input_tokens']))
        self.assertEqual(W.planned_spend(self.db),W.spent(self.db))
        self.assertEqual({'2':'verified'},report.report(self.db)['documents'][0]['corrections'])
        row,=self.db.execute("SELECT * FROM requests WHERE section='verification'")
        self.assertEqual('done',row['state'])
        self.assertEqual(1000,row['counted'])
        self.assertEqual(0,row['retries'])
        self.assertEqual(W.message(self.db,1,'proof','verification',render=True),self.api.proofs[1])

    def test_ambiguous_reply_keeps_reservation_and_does_not_repeat(self):
        self.prepare(sibling=True)
        self.api.fail=True
        self.run_ticks()
        self.assertEqual(['waiting','pending_approval'],self.states())
        self.assertEqual(2,len(self.api.proofs))
        self.assertTrue(self.db.execute("SELECT 1 FROM jobs WHERE state='uncertain'").fetchone())
        self.assertGreater(W.spent(self.db),sum(r[0] or 0 for r in self.db.execute('SELECT cost FROM requests')))

    def test_disagreement_holds_only_one_document(self):
        self.prepare(sibling=True)
        self.api.review=edit(after='Parking limit 19:00 to 08:00')
        self.run_ticks()
        self.assertEqual(['held','pending_approval'],self.states())
        self.assertEqual(2,len(self.api.proofs))

    def test_insufficient_whole_document_budget_never_dispatches(self):
        plan=W.preflight(packet(),W.models(),transport='standard')
        self.prepare(budget=plan['ceiling']-plan['limits']['verification/proof'][1])
        self.run_ticks()
        self.assertFalse(self.api.calls)

    def test_batch_uses_the_same_two_bound_proofs(self):
        class Batch(fixtures.Fake):
            def submit(self,name,file):
                job=super().submit(name,file)
                key=job['output_file_id']
                lines=[]
                for line in self.files[key].splitlines():
                    v=json.loads(line)
                    req=next(r for r in self.requests if r['custom_id']==v['custom_id'])
                    fmt=req['body']['text']['format']
                    answer=T.reading()
                    if fmt['name']=='source_proof':
                        answer={'2':edit()}
                        if '1' in fmt['schema']['properties']:
                            answer['1']=clean()
                    v['response']['body']['output'][0]['content'][0]['text']=L.encode(answer)
                    lines.append(L.encode(v))
                self.files[key]='\n'.join(lines).encode()
                return job
        self.api=Batch()
        p=packet()
        self.db.execute("INSERT INTO docs VALUES(1,?,?,'ready',NULL,NULL)",(C.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),'batch')
        W.authorize(self.db,W.DOLLAR)
        self.run_ticks(7)
        self.assertEqual(['pending_approval'],self.states())
        self.assertEqual(4,len(self.api.requests))
        self.assertEqual(1,self.db.execute("SELECT count(*) FROM requests WHERE section='verification'").fetchone()[0])
