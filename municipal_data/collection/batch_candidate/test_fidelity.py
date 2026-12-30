"""Offline evidence checks. Never submit predictions or change the saved evaluations."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from zipfile import ZipFile
import ledger as L
from .holdout_fixture import historical_inputs
from . import contract as C, document as D, fidelity as F, workflow as W
from . import test_document as fixture, test_candidate, hold_review as H, fidelity_review as review


def paragraph():
    p=fixture.source()
    p['atoms']={'u1.1.1':dict(kind='paragraph',unit=1,refs=['u1.1.1.1'])}
    p['spans']={'u1.1.1.1':test_candidate.TEXT}
    p['sections']['s0001']['keys']=['u1.1.1']
    a=fixture.pair()
    for v in a.values():
        for c in v['claims']:
            c['source']='u1.1.1.1'
        v['coverage'][0].update(unit='u1.1.1',source='u1.1.1.1')
    return p,a


class Citations(TestCase):
    def test_single_passage_preserves_receipt_and_compares_canonical_sources(self):
        p,a=paragraph()
        p.update(format='.docx',print_locators={'u1.1.1.1':2})
        v=a['initial']
        for c in v['claims']:
            c['source']='u1.1.1'
        v['coverage'][0]['source']='u1.1.1'
        v['date_notes']=[dict(quote='library',source='u1.1.1',role='other',value='')]
        before=deepcopy(a)
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual(a,before)
        self.assertEqual('verified',r['classification'])
        self.assertFalse(r['disputed'])
        self.assertEqual(r['claims']['title']['print_page'],2)
        self.assertEqual(r['date_notes'][0]['source'],'u1.1.1.1')
        self.assertEqual(len(v['claims'])+2,len([n for n in r['audit']['s0001'] if n['kind']=='single passage']))
        with self.assertRaises(ValueError):
            C.body(p,'adjudicate',a,W.models())
        p['sections']['s0001']['scope']=p['profile']=D.ROUTED
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['classification'])

    def test_uncertain_or_foreign_reference_is_not_repaired(self):
        for src in ('u1.1.1','u1.1','u1.1.1.9','u2.1.1','u1.1.1, u1.1.1.1','publisher'):
            p,a=paragraph()
            p['atoms']['u2.1.1']=dict(unit=2,kind='paragraph',refs=['u2.1.1.1'])
            p['spans']['u2.1.1.1']='Other'
            if src=='u1.1.1':
                p['atoms'][src]['refs'].append(src+'.2')
                p['spans'][src+'.2']='Ambiguous'
            a['initial']['coverage'][0]['source']=src
            fixture.field(a['initial'],'title')['source']=src
            r=C.resolve(p,dict(s0001=a))
            self.assertEqual('held',r['state'])
            self.assertNotIn('title',r['claims'])
            self.assertEqual('unresolved',r['coverage']['s0001']['u1.1.1']['status'])
            self.assertFalse(r['merge_authorized'])

    def test_select_only_a_unique_literal_within_the_assigned_passage(self):
        p,a=paragraph()
        for v in a.values():
            fixture.field(v,'topic')['quote']='library will host a reading programme'
        r=C.resolve(p,dict(s0001=a))
        self.assertEqual('library will host a reading programme',r['claims']['topic/culture']['quote'])
        for bad in ('reading programmes','will  host','the','Outside this source','ibrary','readin'):
            b=deepcopy(a)
            fixture.field(b['initial'],'topic')['quote']=bad
            self.assertEqual('held',C.resolve(p,dict(s0001=b))['state'])
        p['spans']['u1.1.1.1']+=' Another library will host a reading programme.'
        self.assertEqual('held',C.resolve(p,dict(s0001=a))['state'])

    def test_print_requires_complete_unique_lines_and_exact_digits(self):
        values={'a':'Bill 120','b':'Work order','c':'Report 2026','d':'Long title','e':'Value 900'}
        pages=['Bill 1200\nWork order\nReport 2026\nLong\ntitle\nCopy of Long title\nValue',
               'Work order\nReport 2025\n900']
        loc=F.printed_lines(values,pages)
        self.assertEqual({'c','d'},set(loc))
        self.assertEqual((1,4,5),tuple(loc['d'].values()))
        self.assertFalse(F.printed_lines({'a':'Alpha Beta'},['Alpha Beta\nAlpha Beta']))

    def test_plain_word_content_only(self):
        with TemporaryDirectory() as td:
            path=Path(td)/'test.docx'
            with ZipFile(path,'w') as f:
                f.writestr('word/document.xml','''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
                    <w:p><w:r><w:t>שם</w:t></w:r><w:r><w:t>"ש</w:t></w:r></w:p>
                    <w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r></w:p>
                    <w:p><w:del><w:r><w:t>deleted</w:t></w:r></w:del></w:p>
                    <w:p><w:r><w:t>wrong</w:t><w:tab/><w:t>order</w:t></w:r></w:p>
                    <w:p><w:r><w:t>Body</w:t></w:r></w:p>
                    </w:body></w:document>''')
            self.assertEqual({'1':'שם"ש','5':'Body'},F.word_literals(path))


class Proof(TestCase):
    def test_single_check_excludes_every_success_and_cannot_release(self):
        p,a=paragraph()
        p.update(format='.docx',excerpts={'1':'Name','2':'Location'},proof_needed=True,
                 proof_images={'p1.image':'picture','p2.image':'other'},images={'p1.image':'picture','p2.image':'other'},
                 word_evidence={'1':dict(xml='Name',printed=dict(page=1))})
        rows={'1':dict(finding='ocr',observation='Disputed'), '2':dict(finding='faithful',observation='Correct')}
        prior=dict(id=p['bound']['id'],sha256=p['bound']['sha'],
                   proof=dict(accept=False,text_sha256=C.digest(p['excerpts']),observations=rows))
        scoped=review.failed_paragraph(p,prior)
        b=C.body(scoped,'proof',{},W.models())
        self.assertEqual({'1'},b['text']['format']['schema']['properties'].keys())
        self.assertNotIn('Location',L.encode(b))
        self.assertNotIn('Disputed',L.encode(b))
        self.assertEqual(['p1.image'],list(scoped['proof_images']))
        with self.assertRaises(ValueError):
            C.resolve(scoped,dict(s0001=a))
        for changed in (dict(prior,sha256='changed'),dict(prior,proof=dict(prior['proof'],accept=True))):
            with self.assertRaises(ValueError):
                review.failed_paragraph(p,changed)
        rows['2']['finding']='ocr'
        with self.assertRaises(ValueError):
            review.failed_paragraph(p,prior)

    def test_wrong_word_original_blocks_even_a_positive_proof(self):
        p,a=paragraph()
        p.update(format='.docx',proof_needed=True,word_evidence={'1':dict(xml='Different 2025-06-13',printed=None)})
        g=dict(s0001=a,document=dict(proof={'1':dict(finding='faithful',observation='Appears correct')}))
        r=C.resolve(p,g)
        self.assertEqual(('verified','held'),(r['classification'],r['state']))
        self.assertFalse(r['proof']['accept'])
        self.assertEqual(['1'],r['proof']['original_mismatches'])
        self.assertFalse(r['date_gate_passed'] or r['merge_authorized'])

    def test_ocr_spot_checks_are_independent_and_required(self):
        p,a=paragraph()
        p.update(proof_needed=True,proof_focus={'1':[dict(check='read numbers')]})
        b=C.body(p,'proof',dict(initial='PRIVATE_JUDGMENT'),W.models())
        self.assertNotIn('PRIVATE_JUDGMENT',L.encode(b))
        v=dict(finding='faithful',observation='Looks right')
        g=dict(s0001=a,document=dict(proof={'1':v}))
        with self.assertRaises(ValueError):
            C.resolve(p,g)
        v['checks']=dict(f0=dict(finding='numeric',observation='07:00 was reduced to 0'))
        r=C.resolve(p,g)
        self.assertFalse(r['proof']['accept'])
        self.assertEqual('held',r['state'])
        v['checks']['f0'].update(finding='faithful',observation='All digits visible in the original')
        self.assertTrue(C.resolve(p,g)['proof']['accept'])
        v['finding']='alignment'
        self.assertFalse(C.resolve(p,g)['proof']['accept'])

    def test_glyph_order_is_only_a_warning(self):
        self.assertEqual('number order',F.layout_risk('5\n202','2025'))
        self.assertEqual('character order',F.layout_risk('ה חני','חניה'))
        self.assertIsNone(F.layout_risk('word\nwrap','word wrap'))
        self.assertIsNone(F.layout_risk('Row 1','Row 2'))

    @skipUnless(H.DB.exists(),'Requires private receipts')
    def test_existing_replay_is_identical(self):
        self.enterContext(historical_inputs())
        self.assertEqual(H.replay(),L.read(H.ROOT/'results.json'))

    @skipUnless(H.DB.exists(),'Requires private receipts')
    def test_private_replay_uses_only_recoverable_anchors(self):
        self.enterContext(historical_inputs())
        result=review.replay()
        self.assertEqual([27125],result['deferred'])
        self.assertEqual(len(result['documents']),7)
        docs={v['id']:v for v in result['documents']}
        for d in docs.values():
            self.assertFalse(d['merge_authorized'] or d['publication_authorized'] or d['decision_extraction_authorized'])
        word=docs[30445]
        self.assertEqual(word['bindings'],dict(claims=13,coverage=13,date_notes=2))
        self.assertEqual(9,len(word['before']['s0001']['disputed']))
        self.assertEqual(['purpose','subtype'],word['after']['s0001']['disputed'])
        self.assertEqual(9,len(word['paragraph_citations']))
        self.assertTrue(all(v['page']==1 for v in word['paragraph_citations'].values()))
        self.assertEqual(len(word['paragraph_proof']),12)
        self.assertTrue(all(v['matches_xml'] and v['printed'] for v in word['paragraph_proof'].values()))
        self.assertFalse(word['prior_proof']['accept'])
        self.assertNotIn('unresolved',word['coverage']['s0001'].values())
        self.assertTrue(all(v['role']=='deadline' and v['status']=='observation' and not v['action_date']
                            for v in word['date_notes']))
        self.assertFalse(docs[12602]['prior_proof']['accept'])
        self.assertIn('1',docs[12602]['focus'])
        self.assertEqual({'1','2'},docs[32453]['focus'].keys())
        self.assertTrue(any('5\n202' in v['excerpt'] for v in docs[32453]['focus']['1']))
        self.assertTrue(any('ה חני' in v['excerpt'] for v in docs[32453]['focus']['2']))
