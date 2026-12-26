"""Saved public originals only. No network, OCR, or shared ledger writes."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import attribution
import catalogue_download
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

    def catalogue(self):
        folder=Path(self.transfer).parent
        entity,fid='records_26','entries_2'
        portal='https://library.example.test/#/item-details/'+entity+'?from=search-results'
        url='https://download.example.test/api/Files/'+entity+'/'+fid+'/UrlFull'
        dest='https://bucket.example.test/data/'+entity+'/file.pdf'
        site='https://example.test/public'
        html=folder/'list.html'
        html.write_text('<a href="'+portal+'">record</a>')
        page=self.capture(site,html,'text/html')
        Path(self.parent).write_text(L.encode(dict(lead=dict(city=T.CITY,url=site),capture=page,
            observed_at='2025-01-01T00:00:00Z',failure=None,capture_receipt=self.parent)))
        def response(name,data):
            path=folder/(name+'.json')
            call=dict(isSuccess=True,methodName=name,parameters=dict(safeId=entity),callResult=dict(data=data))
            path.write_text(L.encode(dict(isSuccess=True,calls=[call])))
            return str(path)
        file=dict(fileName='file.pdf',fileSize=len(self.pdf),isAccessCopy=True,accessLevel=0,
                  mimeType='application/pdf',fileId='entries/2',entityId='records/26')
        rec=dict(entity=entity,record_url=portal,register_capture_receipt=self.parent,register_sha256=page['sha256'])
        lead=dict(city=T.CITY,url=url,publisher_capture_receipt=self.parent,publisher_catalogue_record=rec)
        observed='2025-01-03T00:00:00Z'
        saved=dict(url=url,portal_record_url=portal,publisher_filename='file.pdf',mime_type=file['mimeType'],
            register_listed_bytes=len(self.pdf),path=str(self.file),sha256=L.sha(self.pdf),http_status=200,
            media=file['mimeType'],received_media=file['mimeType'],bytes=len(self.pdf),failure=None,final_url=dest,
            observed_at='2025-01-02T00:00:00Z',visible_catalogue_receipt=response('getEntityFilesForEntry',[file]),
            entity_readback=response('getEntityView',dict(entity=dict(id=file['entityId']),isBlockEntityForCurrentUser=False)),
            catalogue_route_response_sha256='a'*64)
        link=self.insert(lead,saved,dict(candidate=lead,capture=saved,failure=None),literal_parent_receipt=self.parent)
        Path(self.transfer).write_text(L.encode(saved))
        guest=dict(id=self.item['id'],listing=portal,entity=entity,fileId=fid,parent_sha256=page['sha256'],
                   guest=dict(getSystemSettings='1'*64,getEntityView='2'*64,getEntityFilesForEntry='3'*64),
                   endpoint=url,route_sha256='4'*64,target_sha256='5'*64,http_status=200,body_sha256=L.sha(self.pdf),
                   bytes=len(self.pdf),authentication='none',request_method='GET',observed_at=observed,
                   final_url=dest,received_media=file['mimeType'])
        return link,saved,guest

    def test_catalogue_needs_a_new_matching_public_transfer(self):
        link,old,guest=self.catalogue()
        self.assertIsNone(self.publication())
        for changes in (dict(authentication='session'),dict(observed_at=old['observed_at']),dict(http_status=302),
                        dict(guest={}),dict(fileId='other'),dict(id=0),dict(bytes=0),dict(body_sha256='0'*64),
                        dict(final_url=guest['final_url']+'?token=untrusted'),dict(endpoint=guest['listing'])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                historical.catalogue_check(self.db,self.item,link,dict(guest,**changes))
        proof=historical.catalogue_check(self.db,self.item,link,guest)
        L.event(self.db,'item',self.item['id'],'catalogue_rechecked',proof)
        self.assertEqual(process.capture(self.db,self.item)['observed_at'],guest['observed_at'])
        self.assertEqual(self.publication()['file'],guest['final_url'])
        self.assertIsNone(attribution.publisher(self.db,self.item))
        self.assertEqual(L.read(self.transfer),old)
        proof['download']['route_sha256']='0'*64
        self.db.execute("UPDATE events SET info=? WHERE action='catalogue_rechecked'",(L.encode(proof),))
        self.assertIsNone(self.publication())

    def test_catalogue_replays_permission_record_and_original(self):
        link,old,guest=self.catalogue()
        proof=historical.catalogue_check(self.db,self.item,link,guest)
        L.event(self.db,'item',self.item['id'],'catalogue_rechecked',proof)
        path=Path(old['visible_catalogue_receipt'])
        raw=path.read_bytes()
        changed=L.read(path)
        changed['calls'][0]['callResult']['data'][0]['accessLevel']=1
        path.write_text(L.encode(changed))
        self.assertIsNone(self.publication())
        path.write_bytes(raw)
        self.assertIsNotNone(self.publication())
        self.file.write_bytes(b'changed')
        self.assertIsNone(self.publication())
        self.file.write_bytes(self.pdf)
        Path(L.read(self.parent)['capture']['path']).write_text('<a href="https://different.test">changed</a>')
        self.assertIsNone(self.publication())

    def test_online_processing_verifies_once_and_archive_replay_stays_offline(self):
        link,_,guest=self.catalogue()
        with self.db:L.change(self.db,self.item['id'],'downloaded','process','')
        x=L.get(self.db,'items',self.item['id'])
        with patch.object(catalogue_download,'_observe',return_value=guest) as visitor:
            with self.assertRaisesRegex(ValueError,'public catalogue recheck'):
                process.capture(self.db,x)
            visitor.assert_not_called()
            first=process.capture(self.db,x,check_catalogue=True)
            self.assertIn('catalogue_sha256',first)
            self.assertEqual(process.capture(self.db,x,check_catalogue=True),first)
            self.assertEqual(process.capture(self.db,x),first)
            visitor.assert_called_once_with(self.db,x,link)
        self.assertTrue(self.publication())

    def test_catalogue_file_has_to_match_the_exact_historical_route(self):
        link,old,guest=self.catalogue()
        path=Path(old['visible_catalogue_receipt'])
        rows=L.read(path)
        files=rows['calls'][0]['callResult']['data']
        files.append(dict(files[0],fileId='entries/3'))
        path.write_text(L.encode(rows))
        self.assertEqual(historical.catalogue_record(self.db,self.item,link)[0]['fileId'],guest['fileId'])
        files.append(files[0])
        path.write_text(L.encode(rows))
        with self.assertRaises(ValueError):
            historical.catalogue_record(self.db,self.item,link)

    def test_anonymous_transfer_binds_bytes_without_persisting_a_temporary_url(self):
        link,old,guest=self.catalogue()
        url=old['final_url']+'?temporary=never-save-this'
        self.enterContext(patch.object(catalogue_download.storage,'automatic_target',return_value=True))
        self.enterContext(patch.object(catalogue_download.intake,'check_public'))
        self.enterContext(patch.object(catalogue_download,'_visible',return_value=guest['guest']))
        for target,payload,media in [(url,self.pdf,'application/pdf'),(url,self.pdf[::-1],'application/pdf'),
                                     (url,self.pdf,'text/html'),(url+'#changed',b'','text/html'),
                                     (url.replace('bucket','different'),self.pdf,'application/pdf')]:
            responses=[(L.encode(target).encode(),None),(payload,media)]
            with patch.object(catalogue_download,'_request',side_effect=responses) as calls:
                if target==url and payload==self.pdf and media==guest['received_media']:
                    proof=catalogue_download.verify(self.db,self.item,link)
                    self.assertNotIn('never-save-this',L.encode(proof))
                    self.assertEqual(proof['download']['target_sha256'],L.sha(url.encode()))
                    self.assertEqual(calls.call_count,2)
                else:
                    with self.assertRaisesRegex(ValueError,'confirm anonymous'):
                        catalogue_download.verify(self.db,self.item,link)
                    if target!=url:self.assertEqual(calls.call_count,1)
        with patch.object(catalogue_download,'_request',side_effect=OSError(url)):
            with self.assertRaises(ValueError) as err:
                catalogue_download.verify(self.db,self.item,link)
            self.assertNotIn('never-save-this',str(err.exception))

    def test_ordinary_link_cannot_supply_catalogue_proof(self):
        link,_,_=self.catalogue()
        link['capture']=dict(self.capture(link['url'],self.file),observed_at=123,catalogue_sha256='a'*64)
        self.db.execute('UPDATE links SET proof=? WHERE item=?',(L.encode(link),self.item['id']))
        with self.assertRaisesRegex(ValueError,'Unverified catalogue'):
            process.capture(self.db,self.item)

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

    def test_recorded_transient_retry_must_point_to_same_failed_lead(self):
        lead,r=self.register()
        previous=str(self.file.with_name('failure.json'))
        new=dict(lead,prior_transient_failure_receipt=previous)
        self.record(self.transfer,new,r)
        self.assertIsNone(self.publication())
        before=dict(lead=lead,capture_receipt=previous,observed_at=100,capture={},failure='Timeout')
        def save(record):
            Path(previous).write_text(L.encode(record))
        save(before)
        self.assertEqual(self.publication()['file'],lead['url'])
        for changed in (dict(lead=dict(lead,city='Elsewhere')),dict(capture=r),dict(failure=None),
                        dict(capture_receipt='unrelated')):
            save(dict(before,**changed))
            self.assertIsNone(self.publication())
        save(before)
        self.record(self.transfer,dict(new,route='different'),r)
        self.assertIsNone(self.publication())

    def test_external_archive_requires_a_direct_unique_municipal_pointer(self):
        page='https://committee.example.test/list'
        url='https://storage.test/public/04.pdf'
        raw=f'<a href="{url}">document</a>'.encode()
        html=L.DATA/'index.html'
        html.write_bytes(raw)
        self.record(self.parent,dict(city=T.CITY,url=page),self.capture(page,html,'text/html'))
        ptr,=extract(raw,page,['committee.example.test'])['items']
        locator=dict(publisher_page=page,publisher_receipt=self.parent,literal_link=ptr)
        rel='literal_register_attachment'
        evidence=dict(register_capture=self.parent,relationship=rel,original_literal=url)
        lead=dict(city=T.CITY,url=url,domain='storage.test',discovery_evidence=evidence)
        receipt=self.capture(url,self.file)
        original=dict(municipality=T.CITY,url=url,path=str(self.file),authority_code=1,
                      media='application/pdf',sha256=receipt['sha256'],relation=rel,http_status=200,
                      failure=None,register_locator=locator,literal_register_reference=url)
        self.insert(lead,receipt,original,relationship=rel,literal_parent_receipt=self.parent)
        self.assertIsNone(attribution.publisher(self.db,self.item))
        self.assertEqual(self.publication()['file'],url)
        self.assertFalse(L.allowed(url,['example.test']))
        for changed in (dict(final_url=url+'?different'),dict(redirects=[{}]),dict(authentication='login')):
            self.record(self.transfer,lead,dict(receipt,**changed))
            self.assertIsNone(self.publication())
        self.record(self.transfer,lead,receipt)
        for changed in (dict(authority_code=2),dict(literal_register_reference=url+'?different'),
                        dict(register_locator=dict(locator,literal_link=dict(ptr,source_character_offset=11)))):
            Path(self.intake).write_text(L.encode(dict(items=[dict(original,capture_receipt=self.transfer,**changed)])))
            self.assertIsNone(self.publication())
        Path(self.intake).write_text(L.encode(dict(items=[dict(original,capture_receipt=self.transfer)])))
        with self.db:
            self.db.execute('INSERT INTO links VALUES(?,?,?,?)',(self.item['id'],'Elsewhere',url,'{}'))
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

    def test_single_candidate_requires_bound_search_response_and_independent_jurisdiction(self):
        url='https://example.gov.il/file.pdf'
        delivery=self.capture(url,self.file)
        self.enterContext(patch.object(L,'FINAL',self.file.parent/'finalization'))
        root=self.file.parent/'brave'
        root.mkdir(exist_ok=True)
        receipt=root/'search.receipt.json'
        body=root/'search.json'
        body.write_text(L.encode(dict(web=dict(results=[dict(url=url)]))))
        receipt.write_text(L.encode(dict(status='success',evidence_role='discovery_only',sha256=L.digest(body))))
        lead=dict(url=url,city=T.CITY,domain='example.gov.il',route='attachment',
                  direct_official_publisher_receipt=str(receipt),title_hint='Public file')
        row=dict(state='original_needs_scope_review',url=url,path=str(self.file),sha256=delivery['sha256'],
                 leads=[dict(municipality=T.CITY,title='Public file',brave_receipt=str(receipt))])
        self.insert(lead,delivery,row,relationship='national_original_candidate_municipality_requires_source_review',
                    brave_receipt=str(receipt))
        def binding():
            return evidence.origin(self.item['id'])[1]
        self.assertIsNone(self.publication())
        b=binding()
        self.assertFalse(agent_source.authenticated(b))
        self.assertTrue(agent_source.authenticated(b,external=True))
        self.assertNotIn('municipality',b['external_publication'])
        for update in (dict(city='Other'),dict(direct_official_publisher_receipt='different'),
                       dict(discovery_evidence=[]),dict(url=url+'?different')):
            if 'url' in update:
                body.write_text(L.encode(dict(web=dict(results=[update]))))
                self.assertNotIn('external_publication',binding())
                receipt.write_text(L.encode(dict(status='success',evidence_role='discovery_only',sha256=L.digest(body))))
            else:
                self.record(self.transfer,dict(lead,**update),delivery)
            self.assertNotIn('external_publication',binding())
            self.record(self.transfer,lead,delivery)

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
