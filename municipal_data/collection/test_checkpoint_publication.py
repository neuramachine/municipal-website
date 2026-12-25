"""Saved public originals only. No network, OCR, or shared ledger writes."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import attribution
import checkpoint_publication as historical
import ledger as L
import process
import test_collection as T
from batch_candidate import agent_source, approval, evidence
from document_links_2020 import extract


class CheckpointPublication(TestCase):
    def setUp(self):
        case=T.Workflow()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.db=case.db
        self.arc=case.arc
        self.enterContext(patch.object(L,'COHORT',case.root))
        self.pdf=T.fixture()
        self.file=case.root/'original.pdf'
        self.file.write_bytes(self.pdf)
        self.transfer=str(case.root/'delivery.json')
        self.intake=str(case.root/'intake.json')
        self.parent=str(case.root/'register.json')
        self.db.execute("UPDATE authorities SET he=?,home='https://example.test/'",(T.CITY,))

    def capture(self,url,path,media='application/pdf'):
        return dict(request_url=url,final_url=url,request_method='GET',http_status=200,authentication='none',
                    media=media,sha256=L.digest(path),path=str(path),bytes=path.stat().st_size)

    def record(self,path,lead,capture):
        Path(path).write_text(L.encode(dict(lead=lead,capture=capture,observed_at=123,failure=None,capture_receipt=path)))

    def insert(self,lead,receipt,row,**extra):
        self.record(self.transfer,lead,receipt)
        Path(self.intake).write_text(L.encode(dict(items=[dict(row,capture_receipt=self.transfer)])))
        link=dict(municipality=T.CITY,url=lead.get('publisher_url_before_encoding',lead['url']),
                  transfer_receipt=self.transfer,intake=self.intake,**extra)
        with self.db:
            i=L.insert_item(self.db,L.sha(self.pdf),self.file,'application/pdf',len(self.pdf),
                            [link],'processed','initial','checkpoint','')
        self.item=L.get(self.db,'items',i)
        return link

    def register(self,host='files.example.test',filename='a.pdf',target=None,*,date=None):
        base='https://'+host+'/directory'
        anchor='<a href="/files/'+filename+'">original</a>'
        if date:
            anchor='<table><tr><td>תאריך '+date+'</td><td>'+anchor+'</td></tr></table>'
        raw=('<meta charset="utf-8">'+anchor).encode()
        ptr,=extract(raw,base,[host])['items']
        self.html=L.DATA/'index.html'
        self.html.write_bytes(raw)
        page=self.capture(base,self.html,'text/html')
        self.record(self.parent,dict(city=T.CITY,url=base),page)
        lead=dict(city=T.CITY,url=ptr['canonical_url'],publisher_capture_receipt=self.parent,
                  publisher_page=base,literal_publisher_link=ptr)
        if not filename.isascii():
            lead.update(publisher_url_before_encoding=ptr['resolved_url'],register_receipt=self.parent,
                        literal_attachment=ptr,register_response_sha256=page['sha256'])
        r=self.capture(lead['url'],self.file)
        if target:
            r['final_url']=target
        candidate=dict(lead,url=lead.get('publisher_url_before_encoding',lead['url']))
        self.insert(lead,r,dict(candidate=candidate,capture=r),literal_parent_receipt=self.parent)
        return lead,r

    def publication(self):
        return attribution.publisher(self.db,self.item,resolve_base=True)

    def test_subdomain_requires_matching_bytes_and_literal_anchor(self):
        lead,r=self.register(date='17/06/2026')
        self.assertIsNone(attribution.publisher(self.db,self.item))
        published=self.publication()
        self.assertEqual(published['file'],lead['url'])
        def row(proof):
            return attribution.register_date(self.db,self.item,whole_row=True,publication=proof)
        self.assertIsNone(row(None))
        self.assertEqual(row(published)['cells'],['תאריך 17/06/2026','original'])
        self.assertIsNone(row(dict(published,characterOffset=0)))
        self.assertIsNone(row(dict(published,anchorSha256='different')))
        self.assertTrue(agent_source.authenticated(evidence.origin(self.item['id'])[1]))
        lead['literal_publisher_link']['source_character_offset']+=1
        self.record(self.transfer,lead,r)
        self.assertIsNone(self.publication())
        lead['literal_publisher_link']['source_character_offset']-=1
        self.record(self.transfer,lead,r)
        self.html.write_bytes(b'changed')
        self.assertIsNone(self.publication())
        self.assertIsNone(row(published))

    def test_cross_authority_conflict_stays_blocked(self):
        self.register()
        with self.db:
            self.db.execute('INSERT INTO links VALUES(?,?,?,?)',(self.item['id'],'Elsewhere',T.URL,'{}'))
        self.assertIsNone(self.publication())

    def test_only_new_authenticated_links_can_be_left_out_of_a_sealed_review(self):
        self.register(T.HOST)
        i=self.item['id']
        _,before=evidence.origin(i)
        url='https://example.test/alternate.pdf'
        receipt=dict(self.capture(url,self.file),observed_at=123)
        def added(capture):
            link=dict(municipality=T.CITY,url=url,capture=capture)
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO links VALUES(?,?,?,?)',(i,T.CITY,url,L.encode(link)))
            return evidence.origin(i)[1]
        def allowed(current):
            return approval._verified_extra_links(self.db,self.item,before,current)
        self.assertFalse(allowed(added(dict(receipt,sha256='different'))))
        self.assertFalse(allowed(added(dict(receipt,final_url='https://unrelated.test/file.pdf'))))
        same=added(receipt)
        self.assertTrue(allowed(same))
        self.assertFalse(allowed(dict(same,saved='changed')))
        self.assertFalse(allowed(dict(same,links=[v for v in same['links'] if v not in before['links']])))
        self.assertFalse(allowed(dict(same,other_editions=[99])))
        self.assertFalse(allowed(dict(same,links=[*same['links'],dict(city='Elsewhere')])))
        with self.arc:
            self.arc.execute("INSERT INTO documents(id,sha256) VALUES('other','different')")
            self.arc.execute('INSERT INTO source_urls VALUES(?,?,?)',(url,'other','{}'))
        self.assertFalse(allowed(same))

    def test_alternate_site_needs_the_registry_and_the_actual_homepage_redirect(self):
        self.register('alias.test',date='17/06/2026')
        self.assertIsNone(self.publication())
        home='https://example.test/'
        root=str(L.DATA/'home.json')
        receipt=self.capture(home,self.html,'text/html')
        receipt['final_url']='https://alias.test/'
        self.record(root,dict(city=T.CITY,url=home),receipt)
        parent=L.read(self.parent)
        parent['lead']['discovery_evidence']=dict(parent_receipt=root)
        self.record(self.parent,parent['lead'],parent['capture'])
        self.assertIsNone(self.publication())
        evidence=dict(result='confirmed',final_label='source_identity_matches_registry_authority',
                      original_source=dict(authority_code=1,source_url=home,source_path=str(self.html),
                                           source_sha256=receipt['sha256']))
        with self.arc:
            self.arc.execute('CREATE TABLE municipal_authority_catalog('
                             'municipality,authority_code,primary_site_candidate,validation_json)')
            self.arc.execute('INSERT INTO municipal_authority_catalog VALUES(?,?,?,?)',
                             (T.CITY,1,home,L.encode(evidence)))
        published=self.publication()
        self.assertEqual(published['homepageRedirect']['final'],receipt['final_url'])
        def row():
            return attribution.register_date(self.db,self.item,whole_row=True,publication=published)
        self.assertEqual(row()['document'],self.item['sha'])
        self.assertEqual(row()['cells'],['תאריך 17/06/2026','original'])
        for changed in ('https://alias.test/partner','https://other.test/'):
            self.record(root,dict(city=T.CITY,url=home),dict(receipt,final_url=changed))
            self.assertIsNone(self.publication())
            self.assertIsNone(row())

    def test_old_locator_still_needs_the_saved_parent_and_hash(self):
        lead,r=self.register()
        relationship='literal_register_attachment'
        locator=dict(publisher_page=lead['publisher_page'],publisher_receipt=self.parent,
                     literal_link=lead['literal_publisher_link'])
        lead['discovery_evidence']=dict(register_capture=self.parent,relationship=relationship)
        self.record(self.transfer,lead,r)
        link=L.read(self.intake)['items'][0]
        row=dict(municipality=T.CITY,url=lead['url'],sha256=r['sha256'],path=str(self.file),
                 register_locator=locator,capture_receipt=link['capture_receipt'],relation=relationship)
        with self.db:
            self.db.execute("UPDATE links SET proof=json_set(proof,'$.relationship',?)",(relationship,))
        Path(self.intake).write_text(L.encode(dict(items=[row])))
        self.assertEqual(self.publication()['sha256'],r['sha256'])
        Path(self.intake).write_text(L.encode(dict(items=[dict(row,sha256='changed')])))
        self.assertIsNone(self.publication())

    def test_same_path_redirect_from_register_only(self):
        target='https://files.s3.amazonaws.com/files/a.pdf'
        self.register(T.HOST,target=target)
        self.assertEqual(self.publication()['file'],target)

    def test_different_storage_path_does_not_inherit_publisher(self):
        self.register(T.HOST,target='https://files.s3.amazonaws.com/files/b.pdf')
        self.assertIsNone(self.publication())

    def test_only_literal_utf8_path_changes_are_accepted(self):
        lead,r=self.register(T.HOST,'קובץ%20א.pdf')
        self.assertEqual(self.publication()['sha256'],self.item['sha'])
        for wrong in (r['request_url'].replace('%20','%2F'),r['request_url']+'?other=1',
                      r['request_url'].replace('example.test','elsewhere.test')):
            self.record(self.transfer,dict(lead,url=wrong),dict(r,request_url=wrong))
            with self.assertRaisesRegex(ValueError,'Public receipt'):
                process.capture(self.db,self.item)

    def test_nonmunicipal_publisher_binds_no_municipality(self):
        url='https://example.gov.il/file.pdf'
        r=self.capture(url,self.file)
        leads=[dict(municipality=T.CITY,authority_code='1',brave_receipt='discovery')]
        lead=dict(url=url,city='Shared national',domain='example.gov.il',discovery_evidence=leads)
        row=dict(state='original_needs_scope_review',url=url,path=str(self.file),sha256=r['sha256'],leads=leads)
        link=self.insert(lead,r,row,relationship='national_original_candidate_municipality_requires_source_review',
                         brave_receipt='discovery')
        self.assertIsNone(self.publication())
        b=evidence.origin(self.item['id'])[1]
        self.assertFalse(agent_source.authenticated(b))
        self.assertTrue(agent_source.authenticated(b,external=True))
        self.assertNotIn('municipality',b['external_publication'])
        self.assertIsNone(historical.national(self.db,self.item,dict(r,final_url=T.URL,observed_at=123)))
        # A pre-existing archive must not acquire new government authority.
        # Only reproduce a binding that was sealed by this review.
        did='doc-'+r['sha256'][:20]
        with self.db,self.arc:
            self.db.execute("UPDATE items SET doc=?,stage='stored',step='done' WHERE id=?",(did,self.item['id']))
            self.arc.execute("""INSERT INTO documents(id,municipality,sha256,text_pages,retrieval_status,metadata_json)
                             VALUES(?,?,?,0,'archive_original_only','{}')""",(did,T.CITY,r['sha256']))
        self.assertNotIn('external_publication',evidence.origin(self.item['id'])[1])
        for seal in ('changed',evidence.digest(b['external_publication'])):
            meta=dict(collection_evidence=dict(external_publication_sha256=seal))
            with self.arc:
                self.arc.execute('UPDATE documents SET metadata_json=? WHERE id=?',(L.encode(meta),did))
            again=evidence.origin(self.item['id'])[1]
            self.assertEqual(again.get('external_publication'),None if seal=='changed' else b['external_publication'])
        with self.db:
            self.db.execute('UPDATE links SET proof=?',(L.encode(dict(link,brave_receipt='changed')),))
        self.assertNotIn('external_publication',evidence.origin(self.item['id'])[1])
