"""Structural regressions. No judgments or approvals enter the project ledger."""
import sqlite3
from unittest import TestCase
import ledger as L
from . import contract as C, passage_proof as P, store as S, text_recovery as R, workflow as W
from . import test_candidate as F, test_document as D, test_passage_proof as T


def packet(text,table=False):
    return dict(T.planned(text,table),source_review=True,classification_mode='verify')


class LocalProof(TestCase):
    def test_repeated_format_claim_cannot_waive_a_broken_word(self):
        for text in ('מרכ\nז\n קהילתי','Municipal -\n record','مدين\nة'):
            p=packet(text)
            # Use a single span containing the original line break.
            with self.subTest(text=text):
                parts=p['passage_plan']
                p['passage_plan']=dict(parts,groups={'1':['t1'],'2':['t2']},
                    parts={'t1':parts['parts']['t1'],'t2':dict(parts['parts']['t2'],end=len(text))})
                a=T.answers(p)
                a['proof.2']['t2']=T.row('format_only')
                a['review.2']=a['proof.2']
                r=T.result(p,a)
                self.assertNotIn('t2',r['proof']['accepted'])
                self.assertEqual(text,r['proof']['history']['t2']['withheld'])
                self.assertEqual('verified',r['classification'])
                self.assertEqual('requires_archive',r['gates']['source_review']['state'])
                self.assertFalse(r['decision_extraction_authorized'])

    def test_disputed_spelling_is_not_silently_transferred(self):
        p=packet('Attendees Ana Da Silva were present\nAna De Slva\nOther text')
        a=T.answers(p)
        a['proof.2']['t3']=T.row('corrected','Ana De Silva')
        a['review.2']={'t3':T.row('corrected','Ana Da Silva')}
        a['confirm.2']={'t3':a['proof.2']['t3']}
        result=T.result(p,a)['proof']
        self.assertNotIn('t2',result['accepted'])
        self.assertIn('Spelling',result['history']['t2']['reason'])
        self.assertEqual('Ana De Silva\n',result['accepted']['t3'])
        self.assertEqual('Other text',result['accepted']['t4'])

    def test_detached_signatures_and_unanchored_outer_lines(self):
        for text,selected in [('Clerk ____    ______','Clerk\n____    ______'),
                              ('City address','City address\nUnrelated banner'),
                              ('Board record','Advertising header\nBoard record')]:
            p=packet(text)
            a=T.answers(p)
            a['proof.2']['t2']=T.row('corrected',selected)
            a['review.2']=a['proof.2']
            proof=T.result(p,a)['proof']
            self.assertEqual({'t1'},set(proof['accepted']))
            self.assertFalse(proof['accept'])

    def test_rejected_boundary_cannot_invalidate_other_passages(self):
        p=packet('Office South\nOffice South')
        a=T.answers(p)
        a['proof.2']['t3']=T.row('corrected','Office North\nSeparate banner')
        a['review.2']={'t3':T.row('corrected','Office South\nSeparate banner')}
        a['confirm.2']={'t3':a['proof.2']['t3']}
        proof=T.result(p,a)['proof']
        self.assertIn('boundary',proof['history']['t3']['reason'])
        self.assertIn('t2',proof['accepted'])

    def test_table_header_and_blank_cell_remain_bound(self):
        p=packet('Item\tValue\tUnits\nRent\t-10.50\t\nLease\t25\t%\n',True)
        a=T.answers(p)
        proof=T.result(p,a)['proof']
        self.assertIn('Item\tValue\tUnits\nRent\t-10.50\t\n',[s['text'] for s in P.passages(p,proof)])
        self.assertIsNone(P.proposal(p,'t3',T.row('corrected','Rent\t-10.50\t0',True)))
        a['proof.2']['t2']=T.row('incomplete',table=True)
        a['review.2']={'t2':a['proof.2']['t2']}
        self.assertEqual({'t1'},set(T.result(p,a)['proof']['accepted']))


class DatesAndIntake(TestCase):
    def test_ocr_date_requires_same_original_both_readers_and_verified_line(self):
        raw='Annual sesslon 2025-06-12'
        p=packet(raw)
        image='p2.image'
        p['images'][image]='source'
        p['atoms']['b']=dict(unit=2,refs=[image])
        quote='Annual session 2025-06-12'
        claim=dict(field='date',source=image,value='meeting:2025-06-12',quote=quote)
        read=dict(claims=[claim],visuals=[dict(source=image,legible=True)])
        answers=dict(initial=read,independent=read)
        def affected(replacement,reads):
            a=T.answers(p)
            a['proof.2']['t2']=T.row('corrected',replacement)
            a['review.2']=a['proof.2']
            proof=P.assess(p,a,set())
            return R.affected_citations(p,proof,dict(date=claim),answers=reads)
        self.assertEqual([],affected(quote,answers))
        self.assertEqual(['date'],affected(quote,dict(initial=read)))
        self.assertEqual(['date'],affected(quote,dict(answers,independent=dict(read,visuals=[]))))
        for changed in ('Other 2025-06-12',quote+'\n'+quote,'Annual session 2025-06-13'):
            self.assertEqual(['date'],affected(changed,answers))

    def test_changed_role_in_native_line_stays_held(self):
        p=packet('Another page')
        a=T.answers(p)
        a['proof.1']['t1']=T.row('corrected',F.TEXT.replace('Council meeting','deadline'))
        a['review.1']=a['proof.1']
        r=T.result(p,a)
        self.assertFalse(r['date_context'] or r['date_gate_passed'] or r['meeting_date'])
        self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_provisional_intake_does_not_order_or_credit_proof(self):
        p=dict(packet('One paragraph'),classification_mode='primary')
        self.assertEqual(['s0001/initial'],list(W.preflight(p,W.models())['limits']))
        db=S.init(sqlite3.connect(':memory:'))
        self.addCleanup(db.close)
        db.execute("insert into docs values(?,?,?,'ready',null,null)",(1,C.digest(p),L.encode(p)))
        W.plan(db,W.models(),'standard')
        self.assertEqual(['initial'],[r[0] for r in db.execute('select stage from requests')])
        r=C.resolve(p,dict(s0001=dict(initial=D.reading())))
        self.assertEqual('not_run',r['gates']['searchable_text']['state'])
        self.assertIsNone(r['proof'])
        self.assertEqual('held',r['state'])
        self.assertFalse(r['date_context'] or r['merge_authorized'])
        self.assertIn('proof.1/proof',W.preflight(dict(p,classification_mode='verify'),W.models())['limits'])

    def test_optional_proposal_preserves_subject_and_requires_operator(self):
        p=packet('One paragraph')
        pair=D.pair()
        for a in pair.values():
            a['claims'].append(dict(D.field(a,'topic'),value='new.community'))
            a['coverage'][0]['topics'].append('new.community')
            a['date_notes']=[dict(source='p1.001',role='signature',quote='Council meeting',value='')]
        r=T.result(p,T.answers(p),pair)
        self.assertEqual('verified',r['classification'])
        self.assertEqual(['culture'],r['label']['topics'])
        self.assertTrue(r['date_gate_passed'])
        self.assertTrue(all(note['action_date'] is None for note in r['date_notes']))
        self.assertEqual('held',r['gates']['archive']['state'])
        self.assertFalse(r['decision_extraction_authorized'] or r['merge_authorized'])
