"""Mechanical regressions for source boundaries, scope and quote integrity."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock

import evidence_selection as es
import factual_answers as facts
import local_answers


def render(question, result, suffix='Section West', caption='expected opening'):
    rows, passages = [], []
    for ref, (heading, period) in enumerate([('River Path','Q3/34'), ('River Path '+suffix,'Q2/32')], 1):
        field = period+' '+caption
        text = heading+' '+field
        rows.append(dict(ident='source',title='River Path',unit='report',pages=[ref],
                         focus=dict(date='2031-08-04',issuer='Office',heading=heading,fields=[('period',field)])))
        passages.append(dict(reference=ref,text=text,title='Office'))
    reply = dict(intent='future_estimate',field=1,specific_scope=True)
    reply.update(result)
    answer = facts.answer(Mock(return_value=reply),dict(question=question,passages=passages),None,rows,None)
    return local_answers.quoted_statements(answer,passages)


class ReportEvidence(TestCase):
    def test_qualifier_required_to_narrow(self):
        both = render('River Path opening',{})
        self.assertEqual([x['reference'] for x in both],[2,1])
        self.assertIn('2032',both[0]['text'])
        self.assertIn('2034',both[1]['text'])
        self.assertIn('Section West Q2/32 expected opening',both[0]['quote'])
        self.assertEqual(len(render('River Path opening Section West',{})),1)
        self.assertFalse(render('River Path opening Section East',{}))

    def test_no_contract_or_past_event_from_forecast(self):
        for intent in ['binding_commitment','completed_in_past','other']:
            self.assertFalse(render('River Path opening',dict(intent=intent)))
        self.assertFalse(render('River Path payment',{}))
        self.assertFalse(render('River Path opening',dict(field=True)))

    def test_conflicts_within_scope(self):
        self.assertFalse(render('River Path opening',{},suffix=''))

    def test_complete_phrase(self):
        self.assertTrue(es.phrase('מתחם 7','במתחם 7 בעיר'))
        self.assertFalse(es.phrase('מתחם 7','מתחם 70 בעיר'))
        self.assertFalse(es.phrase('River Road','River at the Road'))

    def test_content_boundary(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'archive.txt'
            digest = '1a'*32
            version = dict(kind='publisher_text_excerpt',publisher_sha256=digest)
            body = 'Original text including a date.'
            raw = 'Title\nPublisher\nLink\nArchive '+digest+'\n\n'+body
            path.write_text(raw)
            self.assertEqual(es.clean_excerpt(path,es.sp.compact(raw),version),('Publisher',body))
            self.assertEqual(es.clean_excerpt(path,'Title Publisher Link',version),('',''))
            self.assertEqual(es.clean_excerpt(path,body,dict(version,publisher_sha256='b'*64)),('',''))

    def test_identifier_survives_extraction(self):
        request = dict(question='Order 842',municipality='Town',selected_record_title=None,
                       passages=[dict(reference=1,title='Meeting',text='Attendance list. Order 842.')])
        reply = dict(reference=1,support='direct',text='Attendance list.',address_lookup=False)
        answer = facts.answer(Mock(return_value=reply),request,None,[dict(unit='text')],None)
        self.assertFalse(answer['reference'])


if __name__=='__main__':
    main()
