"""Small synthetic source and routing checks. No resident examples."""
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import Mock
import pymupdf
import evidence_selection as es
import factual_answers as fa
from resident_catalog import visible_page
from municipal_directory import field_request
import source_passages as sp


class Preservation(TestCase):
    def test_masks(self):
        for mode in ('ordinary','black','white','annotation','invisible'):
            with self.subTest(mode=mode), pymupdf.open() as pdf:
                p=pdf.new_page()
                p.insert_text((90,100),'sample public text',render_mode=3 if mode=='invisible' else 0)
                box=pymupdf.Rect(80,76,195,112)
                if mode in ('black','white'):
                    p.draw_rect(box,fill=(0,)*3 if mode=='black' else (1,)*3)
                elif mode=='annotation':
                    p.add_redact_annot(box)
                self.assertEqual(visible_page(p),mode=='ordinary')

    def test_signed_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'example.txt'
            key='b'*64
            path.write_text('archive '+key+'\n\n{"items": [{"id": 912, "count": 34}, {"id": 913, "count": 19}]}')
            def rows(digest):
                return list(es.records(path,dict(publisher_sha256=digest),{'912'},set()))
            self.assertEqual(rows(key)[0][1],['"id": 912','"count": 34'])
            self.assertEqual(rows('c'*64),[])
            self.assertNotIn('archive',rows(key)[0][0])
            self.assertNotIn('913',rows(key)[0][0])
            path.write_text('archive '+key+'\n[{"id": 913, "count": 912}]')
            self.assertEqual(rows(key),[])

    def test_scope_and_fields(self):
        self.assertEqual(field_request(['מה','כתובת','המייל','לפניות','למחלקת','הספורט']),
                         ({'email'},['למחלקת','הספורט']))
        self.assertEqual(field_request(['מי','מבקר','הרשות','המקומית'])[1],['מבקר','הרשות'])
        self.assertIn('לא',field_request(['מי','לא','מבקר','הרשות'])[1])

    def test_complete_unit(self):
        body='a'*1499+'.'
        self.assertEqual(next(sp.chunks(body))[2],body)
        self.assertEqual(next(sp.chunks(body+' next.'))[2],body)

    def test_binding(self):
        unit='המחיר שפורסם למבוגרים הוא 44 שקלים בלבד.'
        hit=dict(unit='html',body=unit,title='דמי כניסה')
        request=dict(question='מה המחיר למבוגרים ולילדים?',passages=[dict(reference=1,text=unit)])
        for support,ids,ok in [('wrong_scope',[1],False),('direct',[True],False),('direct',[2],False),
                               ('partial',[1],True)]:
            answer=fa.sections(Mock(return_value=dict(support=support,units=ids)),request,None,[hit])
            self.assertEqual(bool(answer['reference']),ok)
            if ok:
                self.assertEqual(answer['quote'],unit)
                self.assertEqual(answer['text'],unit+' לשאר חלקי השאלה לא נמצא מענה במקור.')
                # An optional supplement can still cover the other part.
                enriched=fa.sections(Mock(return_value=dict(support=support,units=ids)),
                                     dict(request,answer_records_enabled=True),None,[hit])
                self.assertEqual(enriched['text'],unit)

    def test_wire_labels(self):
        import local_answers as la
        from unittest.mock import patch
        content=dict(question='value?',candidates=[[1,'title','value 1'],[2,'title','value 991']])
        shape=dict(properties=dict(sources=dict(type='array',items=dict(type='integer'),maxItems=4)))
        for raw, expected in [([1],[]),([991],[]),(['1'],[]),(['E3'],[]),(['none'],[]),
                              (['E1',1],[]),(['E2','E1'],[2,1])]:
            with patch.object(la,'chat',return_value=dict(sources=raw)) as model:
                result=la.evidence_chat('',content,shape,64,None,timeout=1)
                self.assertEqual(result['sources'],expected)
                self.assertEqual(model.call_args.args[2]['properties']['sources']['items']['enum'],['E1','E2','none'])
                self.assertEqual(model.call_args.args[1]['candidates'][0],['E1','title','value 1'])

    def test_edge_sentences(self):
        original='The first line has 33.25 units. Middle facts apply. Last condition only on Mondays.'
        self.assertEqual(es.complete_blocks('line has 33.25 units. Middle facts apply. Last condition',original),
                         ['The first line has 33.25 units.','Middle facts apply.','Last condition only on Mondays.'])
        self.assertEqual(es.complete_blocks('absent',original),[])
        self.assertTrue(list(sp.chunks('x'*3021))[-1][1]==3021)

    def test_records_survive_page_and_display(self):
        from types import SimpleNamespace
        import local_answers as la
        import search_index
        rows=[]
        for i in range(4):
            fields=[f'"id": {980+i}',f'"name": "Place {i}"',f'"address": "Street {i}"']
            rows.append(dict(ident='x',page=1,pages=[1],score=1,unit='record',
                             title='public facilities',body=', '.join(fields),focus=dict(blocks=fields)))
        research=SimpleNamespace(city='x',render_answer=True,query=Mock(return_value=rows))
        hits=search_index.city_page_hits(SimpleNamespace(research=research),'X','x',[],['public facilities'])
        self.assertEqual(len(hits),4)
        evidence=la.passage_evidence(hits)
        answer=fa.record_answer(Mock(return_value=dict(support='direct',fields=[3])),
                    dict(question='where are public facilities?',passages=evidence),None,hits)
        statements=la.quoted_statements(answer,evidence,limit=4)
        self.assertEqual(len(statements),4)
        self.assertIn('חלקית',statements[0]['text'])
        for i,s in enumerate(statements):
            self.assertEqual(s['reference'],i+1)
            self.assertIn(str(980+i),s['text'])
            self.assertIn('Place '+str(i),s['text'])
            self.assertIn('Street '+str(i),s['text'])
            self.assertEqual(s['quote'],rows[i]['body'])
        one=dict(question='address for record 980?',passages=evidence[:1])
        answer=fa.record_answer(Mock(return_value=dict(support='direct',fields=[3])),one,None,hits[:1])
        self.assertIn('980',answer['text'])
        self.assertNotIn('981',answer['text'])

    def test_wrong_relation(self):
        self.assertFalse(fa.relevant('מאיזה גיל מקבלים ילדים למעון העירוני?', 'המעון העירוני',
                                    'הקמת המעון העירוני עבור ילדים תעלה 800,000 ₪'))
        self.assertFalse(fa.relevant('מה הטלפון של הקופה החדשה?', 'הקופה החדשה','הקופה החדשה עברה רענון.'))

    def test_ambiguous_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'rows.txt'
            key='c'*64
            path.write_text('archive '+key+'\n[{"id": 921, "value": 12}, {"id": 921, "value": 15}]')
            self.assertEqual(list(es.records(path,dict(publisher_sha256=key),{'921'},set())),[])
