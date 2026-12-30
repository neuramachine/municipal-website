"""Offline safety and search tests. The recognizer is replaced with controlled candidates."""
from contextlib import closing, contextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pymupdf
import dashboard
import ledger as L
import local_ocr as O
import test_collection


def rendered(page,text):
    pix=O.scan_pixels(page)
    return dict(output(text),width=pix.width,height=pix.height,render_sha256=L.sha(pix.tobytes('png')))


def output(text):
    return dict(version=O.worker.VERSION,width=3000,height=1320,
                lines=[dict(text=text,status='SHORT_LINE_NORMAL',box=[1,2,12,20]),
                       dict(text='do not index',status='WINDOW_STITCH_ABSTAIN',box=[30,40,55,60])])


class LocalReadings(unittest.TestCase):
    def setUp(self):
        self.sv=Mock()
        self.model=Mock()
        self.crop=SimpleNamespace(shape=(48,1344,3))
        self.reading=dict(status='WINDOW_STITCH_ABSTAIN',text='unconfirmed window',
                          windows=[{}],full_line=dict(text='123,456',token_cap=False))
        self.model.windowed.return_value=self.reading
        self.model.predict.return_value=dict(text='123,456',token_cap=False)

    def read(self,borderline=False):
        return O.worker.recognize(self.sv,self.model,self.crop,borderline=borderline)

    def test_long_line_recovered_only_by_identical_direct_readings(self):
        self.assertEqual(self.read(),('PADDED_MATCH','123,456'))
        self.model.predict.return_value['text']='123,458'
        self.assertNotIn(self.read()[0],O.worker.USABLE)
        self.model.predict.return_value.update(text='123,456',token_cap=True)
        self.assertNotIn(self.read()[0],O.worker.USABLE)
        self.reading['full_line']['token_cap']=True
        self.model.predict.reset_mock()
        self.assertNotIn(self.read()[0],O.worker.USABLE)
        self.model.predict.assert_not_called()

    def test_oversize_direct_read_is_never_used_to_resolve_a_seam(self):
        self.crop.shape=(48,2048,3)
        self.assertNotIn(self.read()[0],O.worker.USABLE)
        self.model.predict.assert_not_called()

    def test_borderline_detection_needs_two_uncapped_identical_readings(self):
        self.assertNotIn(self.read(True)[0],O.worker.USABLE)
        self.reading.update(status='WINDOW_STITCHED',text='123,456')
        self.assertEqual(self.read(True),('MARGIN_MATCH','123,456'))
        self.model.predict.return_value['text']='123456'
        self.assertNotIn(self.read(True)[0],O.worker.USABLE)
        self.model.predict.return_value.update(text='123,456',token_cap=True)
        self.assertNotIn(self.read(True)[0],O.worker.USABLE)
        self.model.predict.return_value.update(text='•',token_cap=False)
        self.reading['text']='•'
        self.assertNotIn(self.read(True)[0],O.worker.USABLE)

    def test_existing_success_does_not_need_an_additional_read(self):
        self.reading.update(status='WINDOW_STITCHED',text='prior result')
        self.assertEqual(self.read(),('WINDOW_STITCHED','prior result'))
        self.model.predict.assert_not_called()

    def test_interior_crossing_is_distinct_from_table_edges(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest('Optional OCR environment required for pixel checks')
        sv=SimpleNamespace(cv2=cv2)
        gray=np.full((48,200),255,dtype=np.uint8)
        gray[:,0:2]=0
        gray[4:42,82:90]=0
        self.assertFalse(O.worker.crosses_text(sv,gray))
        cv2.line(gray,(78,0),(103,47),0,2)
        self.assertTrue(O.worker.crosses_text(sv,gray))


class LocalScans(unittest.TestCase):
    def setUp(self):
        test_collection.Workflow.setUp(self)
        self.path=self.root/'scan.pdf'
        self.path.write_bytes(test_collection.fixture())
        self.sha=L.digest(self.path)
        self.ident='doc-'+self.sha[:20]
        self.calls=[]
        self.enterContext(patch.object(O,'recognizer',self.mock))

    @contextmanager
    def mock(self,check):
        def read(page):
            self.calls.append(page.number+1)
            return rendered(page,'local discovery only')
        yield read

    def archive(self):
        with self.arc:
            self.arc.execute("""insert into documents(id,municipality,source_path,sha256,pages,
                text_pages,retrieval_status,metadata_json,characters,metadata_status)
                values(?,?,?,?,2,1,'reviewed_ocr_excerpt_indexed','{}',11,'test')""",
                (self.ident,test_collection.CITY,str(self.path),self.sha))
            self.arc.execute('insert into page_search values(?,?,?)',(self.ident,1,'old excerpt'))

    def recover(self,**kw):
        return O.recover(self.path,self.sha,**kw)

    def test_mixed_page_detection_and_resume(self):
        self.assertEqual(self.recover()['scans'],[2])
        self.assertEqual(self.recover()['cached'],[2])
        self.assertEqual(self.calls,[2])
        with closing(O.open_index()) as db:
            self.assertEqual(O.match_pages(db,self.sha,'discovery'),[2])
            self.assertFalse(O.match_pages(db,self.sha,'do not index'))
        self.assertEqual(L.digest(self.path),self.sha)

    def test_scan_with_native_folio_and_native_page(self):
        with pymupdf.open(self.path) as pdf:
            pdf[1].insert_text((20,15),'1 of 2')
            self.assertEqual(list(O.scans(pdf)),[2])
            self.assertEqual(list(O.scans(pdf,[1])),[])
            with self.assertRaisesRegex(ValueError,'Unknown PDF page'):
                list(O.scans(pdf,[3]))

    def test_damaged_cache_and_replaced_file(self):
        self.recover()
        with closing(O.open_index()) as db,db:
            db.execute("update scan_pages set payload='{}'")
        self.assertEqual(self.recover()['cached'],[])
        self.assertEqual(self.calls,[2,2])
        self.path.write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError,'Original'):
            self.recover()
        self.assertEqual(self.calls,[2,2])

    def test_changed_index_cannot_supply_a_hit(self):
        self.archive()
        self.recover()
        with closing(O.open_index()) as db,db:
            db.execute("update scan_pages set draft='altered'")
        with self.assertRaisesRegex(ValueError,'index changed'):
            O.status(self.db,dict(doc=self.ident,q='altered',page=2))
        self.assertEqual(self.recover()['cached'],[])
        self.assertEqual(O.status(self.db,dict(doc=self.ident,q='altered'))['hits'],[])

    def test_whole_number_in_review_and_archive(self):
        self.archive()
        page=output('₪ 123,456,789')
        page['lines'].extend(dict(status='SHORT_LINE_NORMAL',text=text,box=[x,3,x+4,12])
            for x,text in enumerate(['123456789','123456789.25','9123456789','1,23456789',
                                     '01,234,567,890','123,456,789,000'],start=100))
        with closing(O.open_index()) as db:
            O.save(db,self.sha,2,page)
        for q in ('123456789','123,456,789'):
            with self.subTest(q=q):
                match=O.status(self.db,dict(doc=self.ident,q=q,page=2))
                self.assertEqual(match['hits'],[2])
                self.assertEqual(match['boxes'],[[1,2,12,20],[100,3,104,12]])
                self.assertEqual(dashboard.archive_list(dict(filter='ocr',q=q))['items'][0]['scanHits'],1)
                self.assertEqual(dashboard.archive_list(dict(q=q))['total'],0)
        for q in ('456789','123,456','456','25','0123456789'):
            self.assertEqual(O.status(self.db,dict(doc=self.ident,q=q))['hits'],[],q)
            self.assertEqual(dashboard.archive_list(dict(filter='ocr',q=q))['total'],0,q)

    def test_number_search_keeps_cells_separate_and_dates_literal(self):
        page=output('12,345')
        page['lines']+=output('678')['lines']+output('29/8/2021')['lines']
        with closing(O.open_index()) as db:
            O.save(db,self.sha,2,page)
            self.assertEqual(O.match_pages(db,self.sha,'12345678'),[])
            self.assertEqual(O.match_pages(db,self.sha,'12345'),[2])
            self.assertEqual(O.match_pages(db,self.sha,'29/8/2021'),[2])
            self.assertEqual(O.match_pages(db,self.sha,''),[2])

    def test_date_and_name_variants_find_original_without_changing_its_reading(self):
        self.archive()
        page=output('03 - 7 - 2021')
        page['lines'].extend([dict(page['lines'][0],text=s)
                              for s in ['6/12/23','אלי ג׳ובראן','גבעת – גבול','נווה־ים','ר״ג']])
        with closing(O.open_index()) as db:
            O.save(db,self.sha,2,page)
        for term in ('3.07.2021','03/7/2021','06-12-23',"אלי ג'ובראן",'גבעת-גבול',
                     'נווה - ים','ר"ג'):
            with self.subTest(term=term):
                found=O.status(self.db,dict(doc=self.ident,q=term,page=2))
                self.assertEqual(found['hits'],[2])
                self.assertEqual(found['boxes'],[[1,2,12,20]])
                self.assertEqual(dashboard.archive_list(dict(filter='ocr',q=term))['total'],1)
        for term in ('7/3/2021','3/7/21','6/12/2023','6/12/24','אלי גובראן','גבעת גבול','נווה-יום'):
            self.assertFalse(O.status(self.db,dict(doc=self.ident,q=term))['hits'],term)
            self.assertEqual(dashboard.archive_list(dict(filter='ocr',q=term))['total'],0)
        with closing(O.open_index()) as db:
            original=O.result(db.execute('SELECT * FROM scan_pages').fetchone())
            self.assertEqual(original,page)
        self.assertEqual(dashboard.archive_list(dict(q='3.07.2021'))['total'],0)

    def test_field_search_keeps_cells_and_years_separate(self):
        page=output('02/05/')
        page['lines']+=[dict(page['lines'][0],text=s) for s in
                        ['2023','12/5/2023','9.12.20230','01/03/2021/04','כפר-','הר']]
        with closing(O.open_index()) as db:
            O.save(db,self.sha,2,page)
            for q in ('02.05.2023','2/05/23','9-12-2023','01/03/2021','כפר-הר'):
                self.assertFalse(O.match_pages(db,self.sha,q),q)

    def test_same_pdf_comparison_uses_only_authenticated_scan_pixels(self):
        with pymupdf.open(self.path) as pdf,closing(O.open_index()) as db:
            p=pdf[1]
            scale=3000/max(p.rect.width,p.rect.height)
            original=p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
            page=output('First Last')
            page['render_sha256']=L.sha(original.tobytes('png'))
            O.save(db,self.sha,2,page)
            questions={1:dict(alternatives=['First Last','First Lost'])}
            def images(scans):
                return O.comparison_views(db,pdf,self.sha,scans,1,questions,L.running)
            self.assertEqual(images([1]),{})
            self.assertEqual(list(images([1,2])),[1])
            self.assertEqual(pymupdf.Pixmap(images([1,2])[1]).width,11)
            page['render_sha256']='0'*64
            O.save(db,self.sha,2,page)
            self.assertEqual(images([1,2]),{})

    def test_failed_page_preserves_other_pages(self):
        with pymupdf.open(self.path) as pdf:
            pdf.fullcopy_page(1)
            pdf.fullcopy_page(1)
            self.path.write_bytes(pdf.tobytes())
        self.sha=L.digest(self.path)
        @contextmanager
        def partial(check):
            def read(p):
                if p.number==2:
                    raise ValueError('bad page')
                return rendered(p,'kept')
            yield read
        with patch.object(O,'recognizer',partial):
            r=self.recover()
        self.assertEqual(r['errors'],{3:'bad page'})
        self.assertEqual(r['processed'],[2,4])
        self.assertEqual(self.recover()['cached'],[2,4])
        self.assertEqual(self.calls,[3])

    def test_separate_search_and_sealed_exclusion(self):
        self.archive()
        before=dict(self.arc.execute('select * from documents').fetchone())
        self.recover()
        self.assertEqual(dashboard.archive_list(dict(q='discovery'))['total'],0)
        self.assertEqual(dashboard.archive_list(dict(q='old excerpt'))['total'],1)
        self.assertEqual(dashboard.archive_list(dict(filter='ocr',q='Discovery'))['items'][0]['scanHits'],1)
        self.assertEqual(dashboard.archive_list(dict(filter='ocr',q='do not index'))['total'],0)
        self.assertEqual(O.status(self.db,dict(doc=self.ident,q='local'))['hits'],[2])
        self.assertEqual(dict(self.arc.execute('select * from documents').fetchone()),before)
        self.assertEqual([r[0] for r in self.arc.execute('select text from page_search')],['old excerpt'])
        with self.arc:
            self.arc.execute("update documents set retrieval_status='sealed_not_opened'")
        self.assertEqual(dashboard.archive_list(dict(filter='ocr',q='discovery'))['total'],0)
        with self.assertRaisesRegex(ValueError,'accessible'):
            O.status(self.db,dict(doc=self.ident))

    def test_queue_reopens_and_deduplicates(self):
        self.archive()
        index=O.Indexer()
        with patch.object(O,'installed',return_value=True):
            for _ in range(2):
                index.submit(self.db,{'doc':self.ident})
        with closing(O.open_index()) as db,db:
            self.assertEqual(db.execute('select count(*) from scan_jobs').fetchone()[0],1)
            db.execute("update scan_jobs set state='running'")
        import threading
        index=O.Indexer()
        done=threading.Event()
        run=index.execute
        def observed(*args):
            run(*args)
            done.set()
        index.execute=observed
        index.start()
        try:
            self.assertTrue(done.wait(8))
            self.assertEqual(O.status(self.db,dict(doc=self.ident))['state'],'finished')
            self.assertEqual(self.calls,[2])
        finally:
            index.close()
        self.assertFalse(index.thread.is_alive())

    def test_search_keeps_repeated_cells_separate_and_excludes_abstentions(self):
        self.archive()
        value=output('123,456')
        value['lines'].extend([
            dict(text='123,456',status='MARGIN_MATCH',box=[200,300,350,338]),
            dict(text='123,456',status='crossed_detection',box=[230,450,380,490]),
            dict(text='123,456',status='unconfirmed_detection',box=[300,700,456,760])])
        with closing(O.open_index()) as db:
            O.save(db,self.sha,2,value)
        found=O.status(self.db,dict(doc=self.ident,q='123,456',page=2))
        self.assertEqual(found['hits'],[2])
        self.assertEqual(found['boxes'],[[1,2,12,20],[200,300,350,338]])
        self.assertFalse(O.status(self.db,dict(doc=self.ident,q='123,456 123,456'))['hits'])
        self.assertEqual(dashboard.archive_list(dict(q='123,456'))['total'],0)


if __name__=='__main__':
    unittest.main()
