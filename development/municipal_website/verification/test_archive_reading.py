"""Offline checks of discovery, original-page binding and abstention."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import pymupdf

import local_answers
import paper_records


class ArchiveDiscovery(TestCase):
    def test_nondecision_timeline_entries_belong_to_their_own_text_and_source(self):
        import gateway
        import published_reading as pr
        stage=dict(id='topic/park#3',issue='park',source={'sha':'v1'},pages=[3,8],
                   heading='Planning report',body='The committee published its estimate.',
                   observed='2024-11-03',display_date='03.11.2024')
        data = dict(issues=[dict(city='town',id='park')], source_copies={'v1':'paper'},
                    questions=[],menu_questions=[],events={stage['id']:stage})
        def publish(event):
            return pr.PublishedReadings('town',{**data,'events':{stage['id']:event}}, {})
        index=publish(stage)
        key='event:'+stage['id']
        self.assertEqual(index.event_pages[key],[['paper',3],['paper',8]])
        context={'card':key,'records':[],'links':index.event_pages[key]}
        for update in [{'references':True},{'records':['r']},{'topic':'park'},{'links':[]}]:
            self.assertFalse(gateway.valid_context({**context,**update},{'r'},{'paper'}))
        self.assertTrue(gateway.valid_context(context,{'r'},{'paper'}))
        with patch.object(pr,'published',return_value=index):
            result=index.select('What was published?',context,lambda *a,**k:dict(intent='single',fields=[3]),None)
            checked=pr.approved_reading('root','town',result['reading'])
            self.assertEqual(checked['fields'],[dict(name='body',text=stage['body'])])
        for update in [dict(heading='other',issue='unknown'),dict(awaiting_source_review=True),
                       dict(record='r'),dict(id='some-other-stage'),dict(source={'sha':'not-saved'})]:
            self.assertNotIn(key,publish({**stage,**update}).cards)
        self.assertEqual(publish({**stage,'pages':[]}).event_pages[key],[['paper',1]])

    def test_compact_card_links_require_trusted_records_and_exact_published_pages(self):
        import gateway
        from published_reading import PublishedReadings
        data = dict(issues=[dict(city='c', id='p')], source_copies={'src':'notice'},
                    questions=[], menu_questions=[], events={'s':dict(
                        source={'sha':'src'}, issue='p', record='r', body='text', pages=[2,5])})
        index = PublishedReadings('c',data,{})
        selection = dict(records=['r'], card='question:example', record_pages=True, links=[['other',7]])
        def valid(s):
            return gateway.valid_context(s, {'r'}, {'other','notice'})
        self.assertTrue(valid(selection))
        self.assertEqual(index.restore_record_pages(selection),
            dict(card='question:example',records=['r'],links=[['notice',2],['notice',5],['other',7]]))
        self.assertNotIn('links', index.restore_record_pages(dict(records=['r'])))
        for update in (dict(record_pages=1),dict(record_pages=False),dict(records=[]),
                       dict(links=[['other',n] for n in range(1,97)]),dict(links=[['missing',7]])):
            self.assertFalse(valid({**selection,**update}))
        self.assertFalse(valid(dict(records=['r'],record_pages=True)))
        self.assertFalse(index.restore_record_pages({**selection, 'links':[['notice',2]]}))
        self.assertFalse(index.restore_record_pages({**selection, 'records':['missing']}))
        for pages in [list(range(1,98)),[0],[True],[],[100001]]:
            index.timeline['r']['pages']=pages
            self.assertFalse(index.restore_record_pages(selection))
        index.timeline['r']=None
        self.assertFalse(index.restore_record_pages(selection))

    def test_timeline_navigation_requires_the_same_project_and_open_scope(self):
        provider=SimpleNamespace(records={'a':0,'b':1},decisions={
            0:(dict(id='a',municipality_id='n',subject='בחינה',date='2025-03-01'),),
            1:(dict(id='b',municipality_id='n',subject='החלטה',date='2025-05-01'),)})
        context=SimpleNamespace(claims=provider,issues={'a':['group'],'b':['group','extra']})
        index=SimpleNamespace(city='n',context=context)
        selection=dict(records=['b','a'])
        result=local_answers.stage_choices(index,selection)
        self.assertEqual([r['ident'] for r in result],['a','b'])
        self.assertIn('2025-03-01',result[0]['title'])
        for changed in (dict(focus='b'),dict(doc='notice',page=1),dict(records=['a','missing']),
                        dict(card='elsewhere'),dict(directory='map')):
            self.assertFalse(local_answers.stage_choices(index,{**selection,**changed}))
        context.issues['b']=['extra']
        self.assertFalse(local_answers.stage_choices(index,selection))

    def test_specific_limit_stays_visible_once_in_short_answer(self):
        info=dict(brief='התכנית אושרה.',limit='מועד תחילת העבודות טרם אומת.')
        text=local_answers.summary_text(info)
        self.assertIn(info['limit'],text)
        self.assertEqual(local_answers.summary_text(dict(info,brief=text)),text)
        self.assertFalse(local_answers.summary_text(dict(limit=info['limit'])))

    def test_redaction_after_many_annotations_is_still_terminal(self):
        from deployment.macos.resident_catalog import visible_page
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            for offset in range(75):
                page.add_rect_annot((25,offset+30,32,offset+37))
            self.assertTrue(visible_page(page))
            page.add_redact_annot((200,200,245,230))
            self.assertFalse(visible_page(page))

    def test_pdf_visibility_keeps_occlusion_and_paint_order_checks(self):
        from deployment.macos.resident_catalog import visible_page
        for mark in ('clear','redact','white','dark','outline','background','hidden','beside'):
            with self.subTest(mark=mark), pymupdf.open() as pdf:
                page=pdf.new_page()
                box=pymupdf.Rect(60,60,230,93)
                if mark=='background':
                    page.draw_rect(box,fill=(1,1,1))
                page.insert_text((72,82),'A public annual report',render_mode=3 if mark=='hidden' else 0)
                if mark=='redact':
                    page.add_redact_annot(box)
                elif mark in ('white','dark','outline'):
                    page.draw_rect(box,fill={'white':(1,1,1),'dark':(0,0,0),'outline':None}[mark])
                elif mark=='beside':
                    page.draw_rect(pymupdf.Rect(240,60,310,93),fill=(1,1,1))
                self.assertEqual(visible_page(page),mark in ('clear','outline','background','beside'))

    def test_printed_label_and_value_must_be_immediate_plain_lines(self):
        rows=[(60,'מספר מקומות פנויים:'),(92,'42')]
        self.assertEqual(list(paper_records.labelled_lines(rows)),[('מספר מקומות פנויים:','42')])
        self.assertEqual(list(paper_records.labelled_lines([(34,'דוח מועצה שנתי'),
                (64,'מיום חמישי 24/04/2025')])),[('דוח מועצה שנתי','מיום חמישי 24/04/2025')])
        for bad in ([(60,'שורת כותרת'),(91,'2')],[(60,'הופק בידי ·'),(89,'7')],
                    [rows[0],(120,'33')],[rows[0],(90,'1. פרסום נוסף')],
                    [rows[0],(75,'מספר עובד 123456789'),rows[1]],[rows[0],(86,'12 · 44')]):
            self.assertEqual(list(paper_records.labelled_lines(bad)),[])
