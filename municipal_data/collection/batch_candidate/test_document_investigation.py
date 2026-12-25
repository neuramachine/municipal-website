"""Offline checks of source navigation and the Collection adapter."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import document_investigation as investigation
from . import agent, agent_source as source, information_dates as dates, pricing, test_catalogue
from .test_agent import packet, run, submit, row


def current(p):
    return dict(p, review_format=source.SOL_FORMAT, catalogue_model=pricing.SOL,
                sol_all_pdfs=True, investigation_version=investigation.VERSION,
                scope_years=[2024], require_year=True, information_dates=6, relevance_review=1)


class Investigation(TestCase):
    def test_page_binding_restrictions_and_partial_delivery(self):
        text={1:'one\ntwo\nthree', 3:''}
        doc=investigation.Document('original',4,text)
        self.assertEqual(doc.locate(1,2,2)['text'],'two\n')
        self.assertEqual(doc.coverage([(1,1,1),(1,3,3)]),
                         dict(complete=[],partial=[1],unseen=[3],restricted=2))
        self.assertEqual(doc.coverage([(1,2,3),(1,1,1)],[3])['complete'],[1,3])
        for args in [(2,1,1),(1,0,1),(1,2,1),(True,1,1),(3,1,1)]:
            with self.assertRaises(ValueError):
                doc.locate(*args)
        with self.assertRaises(ValueError):
            doc.coverage(images=[2])
        for other in [investigation.Document('original',4,text,ocr=[1]),
                      investigation.Document('another',4,text),
                      investigation.Document('original',4,{1:text[1]}),
                      investigation.Document('original',4,{1:text[1]+'!',3:''})]:
            self.assertNotEqual(doc.binding(),other.binding())

    def test_missing_and_circular_dependencies_cannot_support_claims(self):
        edges={1:[],2:[1],3:[1,2],4:[5],5:[4],6:[4],7:[8],8:[]}
        self.assertEqual(investigation.checked_dependencies(edges,range(1,8)),
                         {1:set(),2:{1},3:{1,2}})

    def test_context_is_local_to_the_recipient_and_a_search_is_not_a_citation(self):
        p=current(packet('one\ntwo', 'Start\nHeading\nmore\nend', ocr=[2]))
        s=source.Source(p)
        lookup,_=s.open(['find:heading'])
        self.assertEqual(lookup['matches']['find:heading'],['t2:2-2'])
        self.assertFalse(lookup['text'])
        with self.assertRaises(ValueError):
            s.evidence(['t2:2-2'],set(lookup['text']))
        window,_=s.open(['context:heading'])
        self.assertEqual(list(window['text']),['t2:1-4'])
        self.assertTrue(s.incomplete_original(window['text']))
        self.assertTrue(s.incomplete_original(['t1:1-1','t2:1-4']))
        self.assertFalse(s.incomplete_original(['t1:1-1','t1:2-2','t2:1-4']))
        self.assertEqual(s.document.ocr,{2})
        with self.assertRaises(ValueError):
            source.Source(p,role='independent').evidence(['t2:2-2'],set())

    def test_moderate_document_retained_through_search_and_final_review(self):
        pages=['Public record\n'+'A'*1700 for _ in range(41)]
        pages[19]='Term covering 2015 to 2040\n'+'B'*1700
        p=current(packet(*pages))
        for role in ('initial','independent','adjudicate'):
            s=source.Source(p,role=role)
            opening=agent.opening(s,{'title':[]} if role=='adjudicate' else None)
            result,_=s.open(['context:term',*opening])
            self.assertEqual(s.coverage(result['text'])['complete'],list(range(1,42)))
            self.assertFalse(result['errors'])
            self.assertTrue(set(opening)<=set(result['text']))
        with self.assertRaises(ValueError):
            source.Source(dict(p,investigation_version=999))

    def test_oversize_document_keeps_hits_and_unread_gaps(self):
        pages=['Text\n'*350 for _ in range(80)]
        pages[39]+='01.01.2016 — 01.01.2042\n'
        pages[51]+='2024\n'
        p=current(packet(*pages))
        for role in ('initial','independent'):
            s=source.Source(p,role=role)
            opening=s.text_opening()
            updated = source.Source(dict(p,delivery_version=source.DELIVERY_VERSION),role=role)
            self.assertFalse(updated.compact)
            self.assertEqual(updated.text_opening(), opening)
            delivery,_=s.open(opening)
            keys=list(delivery['text'])
            self.assertTrue(s.incomplete_original(keys))
            self.assertLessEqual(sum(len(s.location(k)['text']) for k in keys),source.MAX_CHARS)
            self.assertEqual({40,52}-{s.location(k)['page'] for k in keys},set())
            extra,_=s.open(['t71:1-2'])
            s.restore(extra,keys,opening)
            self.assertTrue(set(keys)<=set(extra['text']))
            self.assertEqual(set(extra['text'])-set(keys),{'t71:1-2'})
            self.assertTrue(s.incomplete_original(extra['text']))

    def test_bounded_followups_keep_independent_coverage_and_draft(self):
        pages = [f'Page {n}\n'+'A'*1400 for n in range(1,60)]
        p = dict(current(packet(*pages,ocr=[31])),delivery_version=source.DELIVERY_VERSION)
        s = source.Source(p)
        for role in ('initial','independent'):
            trace = []
            step,_ = agent.read_role(s,role,None,{},trace,False)
            sid,_,body = step
            first = json.loads(body['input'][0]['content'][0]['text'])
            self.assertEqual(len(first['results']['text']),59)
            self.assertFalse(first['missing_coverage'])
            self.assertIsNone(first['draft'])
            self.assertIn('inspected page text',body['instructions'])
            a = submit(row('title','Page 42',s.address('t42')), inspect=['p31.image'],notes=['Check damaged date'])
            step,_ = agent.read_role(s,role,None,{sid:{role:a}},trace,False)
            data = json.loads(step[-1]['input'][0]['content'][0]['text'])
            self.assertEqual(data['draft'],a)
            self.assertIn('p31.image',data['delivered'])
            self.assertTrue(set(first['delivered']) <= set(data['delivered']))
            self.assertFalse(data['missing_coverage'])
            self.assertIn(s.address('t42'),data['results']['text'])
            self.assertIn(s.address('t31'),data['results']['text'])
            self.assertLessEqual(sum(map(len,data['results']['text'].values())),source.MAX_CHARS//2)
        with self.assertRaises(ValueError):
            source.Source(dict(p,delivery_version=999))

    def test_raster_date_is_only_a_bounded_navigation_hint(self):
        import pymupdf
        evidence=dates.date_evidence
        with TemporaryDirectory() as folder, pymupdf.open() as pdf:
            path=Path(folder)/'original.pdf'
            page=pdf.new_page()
            page.insert_text((40,40),'Searchable notice')
            pixels=pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,180,60),False)
            pixels.clear_with(255)
            for top in (100,200,300):
                page.insert_image(pymupdf.Rect(20,top,200,top+60),pixmap=pixels)
            pdf.save(path)
            with (patch.object(evidence.L,'original',return_value=path),
                  patch.object(evidence.shutil,'which',return_value='tesseract'),
                  patch.object(evidence.subprocess,'run') as recognize):
                recognize.return_value.stdout=b'undated graphic'
                self.assertIsNone(evidence.graphic_page({}))
                self.assertEqual(recognize.call_count,2)
                command=recognize.call_args.args[0]
                self.assertEqual(command[command.index('--psm')+1],'11')
                self.assertIn('tessedit_char_whitelist=0123456789./-',command)
                recognize.return_value.stdout=b'39/02/2024'
                self.assertEqual(evidence.graphic_page({}),1)
                self.assertEqual(recognize.call_count,3)
                recognize.side_effect=OSError()
                self.assertIsNone(evidence.graphic_page({}))

    def test_missing_graphic_date_needs_original_before_scope_vote(self):
        p=dict(current(packet('Cover 10/07/2019','Body','End')),delivery_version=2,pdf_review=1)
        self.assertTrue(dates.brief(source.Source(p)))
        self.assertEqual(source.Source(p).view('p1.image'),dict(page=1,preview=True))
        s=source.Source(dict(p,graphic_page=1))
        self.assertIsNone(dates.brief(s))
        for role in ('initial','independent'):
            step,_=agent.read_role(s,role,None,{},[],False)
            content=step[-1]['input'][0]['content']
            self.assertEqual([v['image_url'] for v in content if v['type']=='input_image'],
                             ['offline:{"page":1}'])
            self.assertIn('p1.image',json.loads(content[0]['text'])['delivered'])
            self.assertEqual(s.view('p3.image'),dict(page=3,preview=True))
        for invalid in [dict(graphic_page=n) for n in (0,True,2,'1',4)]+[
                dict(graphic_page=1,delivery_version=1),dict(graphic_page=1,pdf_review=0)]:
            with self.assertRaisesRegex(ValueError,'graphic date page'):
                source.Source(dict(p,**invalid))

    def test_small_uncited_gap_supplied_once_and_preserved_after_inspection(self):
        def start(version,gap):
            p=dict(current(packet('Heading','A'*gap,'End')),delivery_version=version)
            s=source.Source(p)
            pending=dict(title=[dict(refs=['t1:1-1','t3:1-1'],value='Heading',option='option_1',
                                     status='supported',reason='private')])
            def read(groups):
                step,_=agent.read_role(s,'adjudicate',pending,groups,[],False)
                return step[0],json.loads(step[-1]['input'][0]['content'][0]['text'])
            sid,data=read({})
            return s,read,sid,data
        for v,gap in ((1,120),(2,4100)):
            s,_,_,data=start(v,gap)
            self.assertNotIn(s.address('t2'),data['results']['text'])
        s,read,sid,data=start(2,120)
        self.assertEqual(list(data['results']['text']),s.text_opening())
        self.assertNotIn('p1.image',data['delivered'])
        _,extra=read({sid:{'adjudicate':submit(inspect=['p1.image'],notes=['Check unclear heading'])}})
        self.assertIn('p1.image',extra['delivered'])
        self.assertFalse(extra['results']['errors'])
        self.assertEqual(data['results']['text'],extra['results']['text'])

    def test_adjudication_gets_cited_ranges_and_continuations_only(self):
        p = dict(current(packet(*['Heading\n'+'A'*1200]*51)),delivery_version=source.DELIVERY_VERSION)
        s = source.Source(p)
        pending = dict(title=[dict(refs=['p13.image',s.address('t32')],value='Heading',option='option_1',
                                   status='supported',reason='private')])
        step,_ = agent.read_role(s,'adjudicate',pending,{},[],False)
        data = json.loads(step[-1]['input'][0]['content'][0]['text'])
        self.assertEqual(set(data['results']['text']),{s.address(f't{n}') for n in (12,13,14,31,32,33)})
        self.assertNotIn('private',str(data))
        self.assertNotIn('p13.image',data['delivered'])
        with self.assertRaises(ValueError):
            s.evidence(['t45:1-2'],set(data['delivered']))
        self.assertIn(s.address('t45'),s.open(['t45'])[0]['text'])

    def test_shared_year_month_range_requires_two_correct_anchored_months(self):
        text='Budget 9-12/2018'
        s=source.Source(current(packet(text)))
        def group(a,b,token='9-12/2018'):
            return dict(kind='period',scope='fact',subject='Budget',refs=['t1:1-1'],
                        dates=[dict(value=v,printed=token) for v in (a,b)])
        good=group('2018-09','2018-12')
        self.assertEqual(dates.checked(s,[good],{'t1:1-1'}),[good])
        for bad in [group('2018-10','2018-12'),group('2018-09','2019-12'),
                    group('2018-12','2018-09'),group('2018-08','2018-12','8-12/2018')]:
            self.assertFalse(dates.checked(s,[bad],{'t1:1-1'}))
        self.assertFalse(dates.checked(s,[good],set()))

    def test_record_delivery_and_preserve_historical_replay(self):
        p,a=test_catalogue.CatalogueTests().sample()
        modern=dict(current(p),scope_years=[2025],pdf_review=1)
        legacy={k:v for k,v in modern.items() if k!='investigation_version'}
        for source_packet in (modern,legacy,dict(modern,delivery_version=source.DELIVERY_VERSION)):
            step,result=run(source_packet,a,a)
            self.assertIsNone(step)
            receipt=result['catalogue_review']
            self.assertEqual(result['classification'],'verified')
            if source_packet is not legacy:
                self.assertEqual(receipt['source_index'],source.Source(modern).document.binding())
                self.assertEqual(set(receipt['delivery']),{'initial','independent'})
                for account in receipt['delivery'].values():
                    self.assertEqual(account['complete'],[1,2,3])
            else:
                self.assertNotIn('delivery',receipt)
