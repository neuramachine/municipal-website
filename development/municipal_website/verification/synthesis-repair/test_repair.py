"""Synthetic checks only. No edition data, requests or evaluation labels."""
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import decision_synthesis as ds
import local_answers
import official_web
import search_index


class RepairTests(TestCase):
    def test_terminal_number_and_actual_values(self):
        line = 'המועצה החליטה להרחיב את המבנה עד שנת 2031.'
        self.assertTrue(ds.aligned(line+'\n] 4 [ נושא נוסף',line))
        for suffix in ('4','/4',',4','-4'):
            self.assertFalse(ds.aligned(line.rstrip('.')+('.4' if suffix=='4' else suffix),line))
        for number in ('1.72','1,720','13/05/2020','19-24','31/2021'):
            text = 'המועצה אישרה שינוי של '+number
            self.assertTrue(ds.aligned(text+' . ] 3 [',text))
            self.assertFalse(ds.aligned(text+'0',text))

    def test_operative_qualification(self):
        vote = 'המועצה אישרה את ההצעה.'
        record = dict(subject='הצעה',summary=vote+' ההשתתפות תלויה בתנאים נוספים.')
        self.assertTrue(ds.qualified(record,vote))
        record['summary']='ההצעה אושרה בכפוף למימון.'
        self.assertFalse(ds.qualified(record,vote))
        self.assertTrue(ds.qualified(record,'המועצה אישרה את ההצעה בכפוף למימון.'))

    def test_qualification_at_boundary_and_joint_vote(self):
        lead = 'מליאת המועצה מאשרת את הקמת החניון החדש'
        text = 'החלטה: '+lead+' בכפוף להיתר. אושר פה אחד'
        with patch.object(ds.pymupdf,'open') as pdf:
            pdf.return_value.__enter__.return_value=[Mock(get_text=Mock(return_value=text))]
            self.assertIn('בכפוף להיתר',list(ds.page_clauses(None,[1],lead))[0][1][0])
            short='מאשרת את הקמת החניון החדש'
            self.assertIn('בכפוף להיתר',list(ds.page_clauses(None,[1],short))[0][1][0])
            part='סלילת שביל מזרח בסך 12,000 ₪'
            text='החלטה: מליאת המועצה מאשרת את הפרויקטים '+part+' ומיזמים נוספים אושר פה אחד'
            pdf.return_value.__enter__.return_value=[Mock(get_text=Mock(return_value=text))]
            self.assertEqual(list(ds.page_clauses(None,[1],part)),[(1,[part])])

    def test_subject_and_identifier(self):
        terms=ds.subject_terms('מה מצב פרויקט המסילה ביישוב הדמיוני ואילו רציפים אושרו בשנת 2030?', 'יישוב הדמיוני')
        self.assertFalse(ds.applies(terms,set(),'בשנת 2030 אושר פרויקט בריכה ביישוב הדמיוני'))
        self.assertTrue(ds.applies(terms,set(),'פרויקט המסילה ורציפים חדשים'))
        for number in ('8400','840.5','840,000','840/2024'):
            self.assertFalse(ds.applies(set(),{'840'},'סעיף '+number))

    def test_private_and_public(self):
        for query in ('מה החליטו על בקשתי?', 'האם הפנייה שלי נדחתה?', 'מתי אקבל תשלום?', 'מה מצב הבקשה שהגשתי?'):
            self.assertTrue(ds.private_outcome(query))
        for query in ('איך אני מגיש את הבקשה שלי?', 'איפה אוכל לבדוק את מצב הבקשה שלי?', 'אילו טפסים צריך לצרף?'):
            self.assertFalse(ds.private_outcome(query))

    def test_shared_stop_before_retrieval(self):
        with patch.dict(os.environ, MUNICIPAL_DECISION_SYNTHESIS='1'), patch.object(
                search_index,'snapshot',return_value=(None,{'a':'עיר'},None,{})), patch.object(
                local_answers,'ask_from_passages') as ask:
            raw=local_answers.ask('האם הפנייה שלי אושרה?', 'a', '')
            self.assertEqual((raw['status'],raw['results']),('insufficient_evidence',[]))
            ask.assert_not_called()
            local_answers.ask('איך אני מגיש את הבקשה שלי?', 'a', '')
            ask.assert_called_once()

    def test_two_blocks_one_source(self):
        blocks=['הוצעה הרחבה של המתחם.','מתוכננים ארבעה מסלולים.']
        body=' '.join(blocks)
        hit=dict(ident='w',body=body,title='אירוע',focus=dict(broad=True,blocks=blocks,
                 history=False,dates={'published':'2020-10-05'}))
        catalog=SimpleNamespace(rows={'w':dict(sha256='ok')},source=lambda doc:(None,'text/plain','ok'))
        def answer(ids):
            chat=Mock(return_value=dict(blocks=ids,conflict=False,gap='results'))
            return official_web.answer(chat,'מה הוצע ומה התוצאות?',None,[hit],[dict(reference=1,text=body)],catalog)
        both=answer([1,2])
        self.assertEqual([both['quote'],both['additional'][0]['quote']],blocks)
        self.assertIn(ds.GAPS['results'],both['additional'][0]['text'])
        self.assertEqual(answer([1,1])['additional'],[])

    def test_distinct_same_page(self):
        hit=dict(ident='w',title='מסמך',page=2,pages=[2],unit='synthesis',score=1)
        rows=[dict(hit,body=b) for b in ['סעיף א','סעיף ב','סעיף א']]
        research=SimpleNamespace(city='a',synthesis=True,render_answer=True,query=lambda *a,**kw: rows)
        catalog=SimpleNamespace(research=research)
        results=search_index.city_page_hits(catalog,'city','a',[],['query'])
        self.assertEqual([h['body'] for h in results],['סעיף א','סעיף ב'])
