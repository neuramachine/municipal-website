"""No network, real label creation or writes to the working municipal archive."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import ledger as L
import collect_2020
import dashboard
import intake
import process
import review
import pymupdf

CITY = 'Example Borough'
HOST = 'example.test'
URL = 'https://example.test/files/a.pdf'
TITLE = 'Ordinary council minutes'
REGISTER = b"""<html><head><base href="/files/"></head><body>
<a href="a.pdf">Example annual meeting 2025</a>
<a href="photo.jpg">Photo</a><a href="https://elsewhere.test/b.pdf">Cross-site PDF</a>
<a rel="next" href="/more">More</a></body></html>"""

def fixture():
    doc = pymupdf.open()
    p = doc.new_page(width=500,height=220)
    p.insert_text((26,50),'Example Borough | Ordinary council minutes',fontsize=18)
    p.insert_text((26,96),'Meeting held 12 June 2025. Quorum confirmed.',fontsize=15)
    p.insert_text((26,138),'Council voted to open the library. Adopted 7 to 1.',fontsize=15)
    scan = pymupdf.open()
    p = scan.new_page(width=500,height=220)
    p.insert_text((24,64),'Example Borough',fontsize=21)
    p.insert_text((24,110),'Library hours',fontsize=19)
    p.insert_text((24,155),'Monday 09:00 to 16:00',fontsize=19)
    pix = p.get_pixmap(matrix=pymupdf.Matrix(3,3))
    back = doc.new_page(width=500,height=220)
    back.insert_image(back.rect,stream=pix.tobytes('png'))
    return doc.tobytes()

class Workflow(unittest.TestCase):
    def setUp(self):
        suite = ExitStack()
        self.addCleanup(suite.close)
        root = Path(suite.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = root
        (root/'state').mkdir()
        (root/'logs').mkdir()
        with closing(L.connect(L.ARCHIVE,'ro')) as real:
            definitions = [real.execute("SELECT sql FROM sqlite_master WHERE name=?",(table,)).fetchone()[0]
                for table in ['documents','pages','page_search','source_urls','document_formats','provenance',
                              'collection_2020_sources','expansion_scope']]
        suite.enter_context(patch.multiple(L,DATA=root,STATE=root/'state',ARCHIVE=root/'test.sqlite3',STOPS=(root/'STOP',)))
        suite.enter_context(patch.object(L.corpus,'ROOT',root))
        suite.enter_context(patch.object(collect_2020,'OUT',root))
        db = suite.enter_context(closing(L.connect(L.STATE/'collection.sqlite3','rwc')))
        self.db = db
        db.executescript(L.SCHEMA)
        db.execute('INSERT INTO authorities VALUES(?,?,?,?,?,?,?,?)',(CITY,1,'',URL,L.encode([HOST]),'{}',0,0))
        db.execute('INSERT INTO gaps VALUES(?,?,?,NULL)',(CITY,'council',2025))
        db.execute("INSERT INTO meta VALUES('checkpoint','0')")
        db.commit()
        self.arc = suite.enter_context(closing(L.connect(L.ARCHIVE,'rwc')))
        self.arc.executescript(';\n'.join(definitions)+'; CREATE TABLE municipal_collection_scope(municipality,collection_decision);')
        self.arc.execute("INSERT INTO municipal_collection_scope VALUES(?,'collect')",(CITY,))
        self.arc.commit()

    def route(self,kind,url,proof=None):
        with self.db:
            return L.add_source(self.db,CITY,kind,url,'',[],[],'fixture',proof or {},[HOST])

    def poll(self,i,data,media='application/pdf'):
        def send(row,hosts):
            if data is None:
                return None
            return data,dict(final_url=row['url'],request_url=row['url'],http_status=200,
                            media=media,authentication='none',etag='example')
        with self.db:
            return intake.poll(self.db,L.get(self.db,'sources',i),send)

    def test_large_pdf_download_and_limits(self):
        import io
        import large_pdf
        import pymupdf
        with pymupdf.open() as pdf:
            pdf.new_page()
            data=pdf.tobytes()
        with patch.object(intake,'MAX_BODY',64),patch.object(L,'NORMAL_BYTES',64):
            for size in (0,len(data)):
                with intake.read_body(io.BytesIO(data),'file',size) as raw:
                    path=L.save_bytes(raw,'.response')
                    self.assertEqual(path.read_bytes(),data)
            item=dict(path=str(path),sha=path.stem)
            doc=dict(extension='.pdf',sections={})
            self.assertEqual(large_pdf.prepare(item,doc,-1)['pages'],1)
            self.assertTrue(large_pdf.prepare(item,doc,1,[1],region=1)['images'])
            for kind,raw,size in [('file',b'x'*100,0),('register',data,0),
                                  ('file',data,len(data)+1),('file',data,L.PDF_BYTES+1)]:
                with self.assertRaises(ValueError):
                    intake.read_body(io.BytesIO(raw),kind,size)
            with patch.object(L,'PDF_BYTES',128),self.assertRaises(ValueError):
                intake.read_body(io.BytesIO(data),'file',0)
            with patch.object(intake.shutil,'disk_usage',return_value=type('Usage',(),dict(free=0))),self.assertRaises(ValueError):
                intake.read_body(io.BytesIO(data),'file',0)

    def test_query_filenames_are_not_index_pages_and_icons_supply_hints_only(self):
        import scope
        url='https://example.test/index'
        seen=self.route('register',url)
        raw=b'''<html><a href="/get?k=Budget%20A.PdF"><img alt="Report 2024"></a>
          <a href="/fetch?x=book.xlsx"><img aria-label="Table 2025"></a>
          <a href="/nested?next=https%3A%2F%2Felse.test%2Faction.pdf">Page</a>
          <a href="/check?x=file.pdf&amp;page=3">Other</a>
          <a href="https://else.test/get?k=private.pdf">Off site</a>
          <a href="/get?token=secret.pdf">Blocked</a></html>'''
        self.assertEqual(self.poll(seen,raw,'text/html'),dict(found=2,added=2))
        files=self.db.execute("SELECT * FROM sources WHERE kind='file' ORDER BY id").fetchall()
        self.assertEqual([(r['title'],json.loads(r['years'])) for r in files],[('Report 2024',['2024']),('Table 2025',['2025'])])
        self.assertTrue(files[0]['url'].endswith('?k=Budget%20A.PdF'))
        for row in files:
            pointer=json.loads(row['proof'])['pointer']
            self.assertEqual(pointer['resolved_url'],row['url'])
            offset=pointer['source_byte_offset']
            self.assertEqual(raw[offset:offset+pointer['source_tag_bytes']],pointer['raw_start_tag'].encode())
        self.assertEqual([r['title'] for r in scope.navigation(self.db,dict(city=CITY,seed=url,onlySeed=False))],['Page','Other'])

    def test_document_subfolders_and_media_do_not_become_page_visits(self):
        import scope
        url='https://example.test/list'
        page=self.route('register',url)
        raw=b'''<a href="/get?file=reports%2Fannual.xlsx">2025</a>
            <a href="/meeting.m4a">Audio</a><a href="/map.dwg">Plan</a>
            <a href="/next">Next</a>'''
        self.assertEqual(self.poll(page,raw,'text/html'),dict(found=1,added=1))
        self.assertEqual(L.get(self.db,'sources',2)['url'],'https://example.test/get?file=reports%2Fannual.xlsx')
        self.assertEqual([r['title'] for r in scope.navigation(self.db,dict(city=CITY,seed=url,onlySeed=False))],['Next'])
        for value in ('../a.pdf','%2F%2Fother.test/a.pdf','https://other.test/x.pdf','a%5Cb.pdf','folder/./a.pdf'):
            self.assertFalse(L.document_link(dict(route_kind='page',resolved_url=url+'?f='+value)))

    def test_sitemap_discovery_and_legacy_conditional_recovery(self):
        import scope
        url='https://example.test/index.xml'
        page=self.route('register',url)
        raw=b'''<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <sitemap><loc>https://example.test/documents.xml</loc></sitemap>
            <sitemap><loc>https://other.test/hidden.xml</loc></sitemap></sitemapindex>'''
        self.assertEqual(self.poll(page,raw,'text/xml'),dict(found=0,added=0))
        spec=dict(city=CITY,seed=url,onlySeed=False)
        self.assertEqual([r['url'] for r in scope.navigation(self.db,spec)],['https://example.test/documents.xml'])
        child=self.route('register','https://example.test/documents.xml')
        body=b'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="urn:image">
            <url><loc>https://example.test/records.pdf</loc><image:loc>https://example.test/wrong.pdf</image:loc></url>
            <url><loc>https://other.test/cross.pdf</loc></url><url><loc>https://example.test/archive</loc></url>
            <url><loc>https://example.test/get?token=abc.pdf</loc></url></urlset>'''
        with patch.object(intake,'register',return_value=dict(found=0,added=0)):
            self.poll(child,body,'application/xml')
        self.assertEqual(self.poll(child,None),dict(unchanged=True,found=1,added=1))
        self.assertEqual(self.poll(child,None),dict(unchanged=True))
        self.assertEqual(self.poll(child,body,'application/xml'),dict(unchanged=True,downloaded=True))
        self.assertEqual([u for u, in self.db.execute("SELECT url FROM sources WHERE kind='file'")],
                         ['https://example.test/records.pdf'])
        self.assertEqual([r['url'] for r in scope.navigation(self.db,dict(spec,seed='https://example.test/documents.xml'))],
                         ['https://example.test/archive'])
        for invalid in [b'<rss/>',b'<urlset>',b'<!DOCTYPE urlset><urlset/>',b'<urlset xmlns="urn:other"/>',
                        '<!DOCTYPE urlset><urlset/>'.encode('utf-16')]:
            with self.assertRaises(ValueError):
                self.poll(child,invalid,'text/xml')
        self.assertEqual(self.poll(child,b'<html><a href="/new.pdf">new</a></html>','text/html')['added'],1)

    def test_exploration_does_not_read_opaque_download_bodies(self):
        from email.message import Message
        row=L.get(self.db,'sources',self.route('register','https://example.test/untyped'))
        with patch.object(intake,'check_public'),patch.object(intake,'build_opener') as op:
            response=op.return_value.open.return_value
            response.status=200
            for kind in ('application/pdf','application/octet-stream','text/html'):
                response.headers=Message()
                response.headers['Content-Type']=kind
                if kind=='text/html':response.headers['Content-Disposition']='attachment'
                with self.assertRaisesRegex(ValueError,'links-only'):
                    intake.fetch(dict(row,exploring=True),[HOST])
            response.read.assert_not_called()

    def test_link_year_scope_uses_only_its_own_unambiguous_table_row(self):
        import scope
        page=self.route('register','https://example.test/index')
        raw=b'''<table><tr><td>24/07/2012</td><td><a href="past.pdf">Scan</a>
          <a href="reused.pdf">More</a></td></tr>
          <tr><td>10/05/2025</td><td><a href="current.pdf">Scan</a>
          <a href="reused.pdf">More</a><a href="specific.pdf">Report 2018</a></td></tr>
          <tr><td>30.6.26</td><td>Tax changes for 2027</td><td><a href="minutes.pdf">Minutes</a></td></tr>
          <tr><td>2014</td><td>31/02/2019</td><td><a href="number.pdf">Report</a></td></tr>
          <tr><td>2017</td><td><a href="series32017.pdf">Third report</a></td></tr>
          <tr><td>2017</td><td><a href="series3.pdf">Another report</a></td></tr>
          </table><p>2015</p><a href="other.pdf">Other</a>'''
        self.poll(page,raw,'text/html')
        files={Path(r['url']).name:json.loads(r['years']) for r in self.db.execute("SELECT * FROM sources WHERE kind='file'")}
        self.assertEqual(files,{'past.pdf':['2012'],'current.pdf':['2025'],'reused.pdf':[],'specific.pdf':['2018'],
                                'minutes.pdf':[],'number.pdf':[],'series32017.pdf':['2017'],'series3.pdf':[],'other.pdf':[]})
        s=scope.validate(self.db,dict(city=CITY,lanes=['file'],start=2023,end=2026,mode='new',undated=True))
        self.assertEqual(scope.preview(self.db,s)['counts']['file'],6)
        self.assertEqual(scope.preview(self.db,dict(s,start=2012))['counts']['file'],9)

    def test_saved_undated_files_follow_current_unambiguous_listing_dates(self):
        import scope
        page=self.route('register','https://example.test/index')
        other=self.route('register','https://example.test/archive')
        def listing(date):
            return f'''<base href="https://example.test/files/"><table>
                <tr><td>{date}</td><td><a href="minutes.pdf?v=1">Scan</a></td></tr>
                <tr><td>11/04/2025</td><td><a href="minutes.pdf?v=2">Scan</a></td></tr>
                <tr><td>2016-01-02</td><td>2025-04-01</td><td><a href="mixed.pdf">Scan</a></td></tr>
                </table><a href="unknown.pdf">Scan</a>'''.encode()
        self.poll(page,listing('11/04/2016'),'text/html')
        with self.db:
            self.db.execute("UPDATE sources SET years='[]' WHERE kind='file'")
        spec=scope.validate(self.db,dict(city=CITY,lanes=['file'],start=2023,end=2026,mode='new',undated=True))
        def selected():
            return {row['url'].split('/')[-1] for lane,row in scope.candidates(self.db,spec,{},set(),dispatch=False)}
        expected={'minutes.pdf?v=2','mixed.pdf','unknown.pdf'}
        self.assertEqual(selected(),expected)
        self.assertEqual(scope.preview(self.db,spec)['counts']['file'],3)
        self.assertEqual(self.poll(page,None),{'unchanged':True})
        self.assertEqual(selected(),expected)
        self.poll(other,listing('11/04/2024'),'text/html')
        self.assertEqual(selected(),expected|{'minutes.pdf?v=1'})
        self.poll(other,listing('11/04/2016'),'text/html')
        self.assertEqual(selected(),expected)
        self.poll(page,listing('11/04/2025'),'text/html')
        self.assertEqual(selected(),expected|{'minutes.pdf?v=1'})
        self.assertFalse(self.db.execute("SELECT 1 FROM sources WHERE kind='file' AND years!='[]'").fetchone())

    def test_missing_or_damaged_listing_cannot_exclude_a_file(self):
        page=self.route('register','https://example.test/index')
        raw=b'<table><tr><td>2015-03-01</td><td><a href="a.pdf">Scan</a></td></tr></table>'
        self.poll(page,raw,'text/html')
        url='https://example.test/a.pdf'
        self.assertEqual(intake.saved_listing_year(self.db,CITY,url),2015)
        path=L.save_bytes(raw,'.response')
        path.write_bytes(b'broken')
        self.assertIsNone(intake.saved_listing_year(self.db,CITY,url))
        path.unlink()
        self.assertIsNone(intake.saved_listing_year(self.db,CITY,url))

    def test_public_pages_and_duplicate_editions(self):
        r = self.route('register','https://example.test/index')
        self.assertEqual(self.poll(r,REGISTER,'text/html'),{'found':3,'added':3})
        self.assertTrue(self.poll(r,None)['unchanged'])
        self.assertTrue(self.poll(r,REGISTER,'text/html')['unchanged'])
        self.assertEqual(self.db.execute("SELECT count(*) FROM sources WHERE status='check'").fetchone()[0],2)
        self.assertFalse(self.db.execute("SELECT 1 FROM sources WHERE url LIKE '%.jpg'").fetchone())
        file = self.db.execute('SELECT id FROM sources WHERE url=?',(URL,)).fetchone()[0]
        self.assertEqual(self.poll(file,b'first content')['step'],'process')
        alias = self.route('file','https://example.test/alias.pdf')
        self.assertEqual(self.poll(alias,b'first content'),{'same_bytes':1})
        self.assertEqual(self.poll(file,b'different edition')['step'],'inspect')
        self.assertEqual(self.db.execute('SELECT count(*) FROM items').fetchone()[0],2)
        self.assertEqual(self.poll(self.route('file','https://example.test/error.pdf'),b'<html>Error</html>','text/html')['step'],'inspect')
        self.assertEqual(self.db.execute('SELECT count(*) FROM issues').fetchone()[0],2)
        self.assertFalse(L.allowed('https://example.test.other.example/test.pdf',[HOST]))
        with self.assertRaises(ValueError):
            intake.check_public('http://127.0.0.1/a.pdf',['127.0.0.1'])

    def test_embedded_table_cells(self):
        body = dict(items=[dict(Attachments=None,Fields=[
            dict(Value=json.dumps(dict(Url='/reports/audit.pdf',Caption='Annual report'))),
            dict(Value=json.dumps(dict(Url='/about.html'))),dict(Value=None)])])
        found = list(intake.entries(L.encode(body).encode(),dict(kind='table',url=URL),URL,[HOST]))
        self.assertEqual([x[:3] for x in found],[('file','https://example.test/reports/audit.pdf','Annual report')])
        self.assertEqual(list(intake.entries(b'{"items":null}',dict(kind='table',url=URL),URL,[HOST])),[])

    def test_document_breakdown(self):
        with self.arc:
            self.arc.execute("INSERT INTO documents(id,sha256,retrieval_status,metadata_json) VALUES(?,?,?,?)",
                             ('record','1','open',json.dumps({'verified_document_type':{'role':'budget'}})))
        with self.db:
            for i in range(30):
                self.db.execute("""INSERT INTO items(id,city,sha,doc,step,stage,extraction,hints,years)
                    VALUES(?,?,?,?,?,?,?,?,?)""",(i+1,CITY if i<28 else 'Other',str(i),
                    'record' if i in (1,2) else None,'initial','processed','{}','["planning"]','["2025"]'))
        def results(**kw):
            return dashboard.listing(self.db,dict(view='documents',breakdown='1',**kw))
        data=results(offset=25)
        self.assertEqual((data['total'],len(data['items']),len(data['eligible'])),(30,5,28))
        self.assertEqual({(g['city'],g['role']):len(g['ids']) for g in data['groups']},
            {(CITY,'budget'):1,(CITY,'Unclassified'):27,('Other','Unclassified'):2})
        self.assertEqual(results(docType='budget')['items'][0]['id'],2)
        self.assertEqual(results(city=CITY,year='2025',docType='Unclassified')['total'],27)
        self.assertEqual(results(family='finance')['total'],0)
        self.assertEqual(results(cities=json.dumps([CITY,'Other']),docType='Unclassified')['total'],29)
        self.assertEqual(results(cities=json.dumps(['Other',"Bet She'an"]))['total'],2)
        self.assertEqual(results(cities='[]')['total'],30)
        with self.assertRaises(ValueError):
            results(cities='"Other"')

    def test_published_404_is_retried_once_with_backoff(self):
        parent=self.route('register','https://example.test/list')
        self.poll(parent,b'<a href="/missing.pdf">Annual</a><a href="/private.pdf">Hidden</a>','text/html')
        def fail(i,status):
            with self.db, intake.HTTPError('https://example.test/',status,'failure',{},None) as exc:
                intake.failure(self.db,L.get(self.db,'sources',i),exc)
            return L.get(self.db,'sources',i)
        first=fail(2,404)
        self.assertEqual(first['status'],'ready')
        self.assertEqual(first['attempts'],1)
        self.assertGreaterEqual(first['due']-first['last'],1800)
        self.assertEqual(fail(2,404)['status'],'failed')
        self.assertEqual(fail(3,403)['status'],'failed')
        self.assertEqual(fail(parent,404)['status'],'failed')
        self.assertEqual(fail(self.route('file','https://example.test/unlisted.pdf'),404)['status'],'failed')

    def test_sources(self):
        i = self.route('json','https://example.test/feed',{'field':'items.*.Attachments.*'})
        result = self.poll(i,b'{"items":[{"Attachments":["/annual.docx","/ignore.png"]}]}','application/json')
        self.assertEqual(result,{'found':1,'added':1})
        s = self.route('sitemap','https://example.test/map.xml')
        result = self.poll(s,b'<urlset><url><loc>https://example.test/a.xlsx</loc></url></urlset>','application/xml')
        self.assertEqual(result,{'found':1,'added':1})
        with self.db:
            for _ in range(3):
                intake.failure(self.db,L.get(self.db,'sources',s),TimeoutError('timeout'))
        self.assertEqual(L.get(self.db,'sources',s)['status'],'failed')
        dashboard.note(self.db,{'message':'Check address','city':CITY})
        dashboard.note(self.db,{'resolve':2,'message':'Alternate route found'})
        self.assertEqual(dashboard.listing(self.db,{'view':'issues','filter':'resolved'})['total'],1)
        self.assertEqual(dashboard.gaps(self.db,CITY),{'council':[2025]})

    def submit_label(self,agent,step,role='minutes'):
        packet = review.take(self.db,agent,step,1)
        if step=='independent':
            self.assertNotIn('candidate_path',packet)
            self.assertNotIn('clues',packet)
            self.assertNotIn('excerpts',packet)
        # Fixed fixture inputs simulate separate signed-off steps, not actual reviewers.
        body = dict(id=1,step=step,sha256=packet['sha256'],decision='retain',municipality=CITY,
                    publisher=CITY,relationship='municipal',title=TITLE,dates={'meeting':'2025-06-12'},
                    year_field='meeting',role=role,topics=['library'],reason='Quorum and vote printed',
                    evidence='Page 1 lines 2 and 3',uncertainty='',
                    coverage={'council':{'date_field':'meeting','evidence':'p1 held vote'}})
        if step=='initial':
            body['excerpts']={'1':'Council voted to open the library. Adopted 7 to 1.'}
        else:
            body['source_only']=True
        return review.submit(self.db,agent,body)

    def test_unverified_transfer_stops_only_that_file_before_reading(self):
        import collect
        self.poll(self.route('file',URL),fixture())
        item=L.get(self.db,'items',1)
        receipt=process.capture(self.db,item)
        def replace(saved):
            path=L.save_bytes(L.encode(saved).encode(),'.json')
            with self.db:
                self.db.execute("update links set proof=? where item=1",(L.encode(dict(transfer_receipt=str(path))),))
        # A 200 and matching bytes alone cannot establish public access.
        replace(dict(http_status=200,sha256=item['sha'],url=item['url'],observed_at=receipt['observed_at']))
        with patch.object(process,'extract_candidate') as read:
            with self.assertRaisesRegex(ValueError,'Missing public capture evidence'):
                collect.do_work(self.db,'process',item,'original')
            read.assert_not_called()
        self.assertEqual(L.get(self.db,'items',1)['step'],'repair')
        missing=dict(receipt)
        del missing['authentication']
        replace(dict(capture=missing,observed_at=receipt['observed_at']))
        with self.assertRaisesRegex(ValueError,'public access'):
            process.capture(self.db,item)
        replace(dict(capture=receipt,observed_at=receipt['observed_at']))
        self.assertEqual(process.capture(self.db,item),receipt)
        self.poll(self.route('file','https://example.test/files/b.pdf'),fixture()+b'\n')
        collect.do_work(self.db,'process',L.get(self.db,'items',2),'original')
        self.assertEqual(L.get(self.db,'items',2)['step'],'initial')

    def test_pipeline_and_readback(self):
        get = lambda:L.get(self.db,'items',1)
        f = self.route('file',URL)
        raw = fixture()
        self.poll(f,raw)
        with self.db:
            process.process(self.db,get())
            self.assertEqual(process.candidate(get())['empty'],[2])
            process.process(self.db,get(),[2])
        sections = process.candidate(get())['sections']
        print('Synthetic PDF extraction, native and targeted OCR:',sections,flush=True)
        self.assertIn('Monday',sections['2'])
        self.submit_label('author','initial')
        with self.assertRaises(ValueError):
            review.take(self.db,'author','independent',1)
        self.submit_label('second','independent','council_minutes')
        self.assertEqual(get()['step'],'adjudicate')
        with self.assertRaises(ValueError):
            review.take(self.db,'second','adjudicate',1)
        packet = review.take(self.db,'third','adjudicate',1)
        review.submit(self.db,'third',dict(id=1,step='adjudicate',sha256=packet['sha256'],choose='independent',
                     evidence='Page 1',reason='The printed body is the council'))
        with self.assertRaises(ValueError):
            review.store(self.db,get())
        packet = review.take(self.db,'second','proof',1)
        answer = dict(id=1,step='proof',sha256=packet['sha256'],accept=True,observations={'1':'Vote 7 to 1'},
                      evidence='Page 1',reason='Exact fixture excerpt',text_sha256='wrong')
        with self.assertRaises(ValueError):
            review.submit(self.db,'second',answer)
        answer['text_sha256']=packet['text_sha256']
        review.submit(self.db,'second',answer)
        verified = get()
        (self.root/'STOP').touch()
        with self.assertRaises(ValueError):
            review.store(self.db,verified)
        with self.assertRaises(ValueError):
            self.poll(f,None)
        (self.root/'STOP').unlink()
        path = Path(verified['path'])
        path.write_bytes(b'wrong')
        with self.assertRaises(ValueError):
            review.store(self.db,verified)
        path.write_bytes(raw)
        self.assertEqual(self.arc.execute('SELECT count(*) FROM documents').fetchone()[0],0)
        result = review.store(self.db,verified)
        self.assertEqual(get()['stage'],'stored')
        self.assertTrue(result['readback'])
        # Simulate a crash after the archive committed but before the ledger caught up.
        review.store(self.db,verified)
        self.assertEqual(self.arc.execute('SELECT count(*) FROM documents').fetchone()[0],1)
        self.assertEqual(self.arc.execute("SELECT document_id FROM page_search WHERE page_search MATCH 'library'").fetchone()[0],result['document_id'])
        self.assertEqual(dict(self.arc.execute('SELECT page,raw_text FROM pages')),{1:'Council voted to open the library. Adopted 7 to 1.',2:''})
        self.assertEqual(dashboard.gaps(self.db,CITY),{})
        self.assertEqual(self.arc.execute('PRAGMA quick_check').fetchone()[0],'ok')

if __name__=='__main__':
    unittest.main(verbosity=2)

