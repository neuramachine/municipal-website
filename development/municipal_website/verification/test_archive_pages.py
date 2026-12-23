"""Cross-source checks independent of the question bank."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np
import pymupdf

import archive_pages as pages
import evidence_selection as es
import paper_records as paper
import public_records as records
import published_reading
import research_index
from resident_catalog import ResidentCatalog, visible_page


class ArchiveKeys(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.doc = 'doc-'+'a'*20
        self.sig = {'corpus.sqlite3':'db','official-sources.zip':'zip'}
        self.pdf = root/'paper.pdf'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((36,70),'Wetland restoration and responsible office')
            hidden = doc.new_page()
            hidden.insert_text((36,70),'A public record with a redaction')
            hidden.add_redact_annot((34,52,128,80))
            doc.new_page().insert_text((36,70),'Ferry schedules start on Monday in June.')
            doc.new_page()
            doc.save(self.pdf)
        self.digest = sha256(self.pdf.read_bytes()).hexdigest()
        self.info = dict(sha256=self.digest,media_type='application/pdf',retrieval_status='metadata_only',
                         title='North shore report')
        with closing(sqlite3.connect(root/'corpus.sqlite3')) as db, db:
            db.executescript("""CREATE TABLE documents(id,sha256,metadata_json,retrieval_status,
                                                        media_type,municipality,source_path);
                                CREATE TABLE pages(document_id,page,raw_text);""")
            db.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?)",
                       (self.doc,self.digest,json.dumps(dict(catalog_title=self.info['title'])),
                        'metadata_only','application/pdf','Test',self.doc+'.pdf'))
        self.catalog = ResidentCatalog(root,root,'Test')
        self.info = self.catalog.rows[self.doc]
        self.catalog.source = lambda d:(self.pdf,'application/pdf',self.digest)
        self.index = SimpleNamespace(catalog=self.catalog, settings=dict(signature=self.sig,encoder='pinned'),
                                     matrix=np.ones((2,2)),split=1,web=SimpleNamespace(hidden=set()))
        self.path = pages.destination(self.catalog,self.sig)
        self.publications = {self.doc:dict(mime='application/pdf',sha256=self.digest)}

    def build(self):
        with patch('subprocess.Popen',side_effect=AssertionError('native index must not start external readers')):
            return pages.build(self.catalog,self.sig,self.publications)

    def test_physical_catalog_search_and_rechecks(self):
        self.assertEqual(self.build(),dict(native=2,withheld=1,blank=1))
        self.catalog.research=self.index
        self.assertEqual(self.catalog.browse(dict(q='Ferry schedules'))['results'],
            [dict(id=self.doc,title=self.info['title'],pages=4,text_pages=2,format='PDF',match_page=3)])
        self.assertEqual(self.catalog.browse(dict(q='redaction'))['total'],0)
        self.assertEqual(pages.locate(self.index,['ferry','schedules']),[(self.doc,3,'native')])
        self.assertFalse(pages.locate(self.index,['north','shore','report']))
        self.info['retrieval_status']='excluded'
        self.assertEqual(self.catalog.browse(dict(q='Ferry schedules'))['total'],0)
        self.assertFalse(paper.native(self.catalog,self.doc,3,include_labels=True))

    def test_catalog_only_build_is_offline_and_never_overwrites(self):
        import build_archive_vectors as builder
        state=self.pdf.parent/'new-index'
        def edition(root, stage):
            catalog=ResidentCatalog(root,stage,'Test')
            catalog.source=self.catalog.source
            catalog.research=SimpleNamespace(catalog=catalog,settings=self.index.settings,
                                             directory=SimpleNamespace(municipality='Test'), city='Test',versions={},
                                             public=SimpleNamespace(base=0,rows=[]))
            return SimpleNamespace(catalog=catalog,publications=self.publications)
        with ZipFile(self.pdf.parent/'official-sources.zip','w'):
            pass
        with (patch.object(builder.paired.local_rag,'development_data',return_value=(self.pdf.parent,{})),
              patch.object(builder,'load_edition',side_effect=edition),
              patch('socket.socket',side_effect=AssertionError('unexpected network')),
              patch('subprocess.Popen',side_effect=AssertionError('unexpected external worker'))):
            with patch.object(pages,'add_publications',side_effect=ValueError('incomplete')):
                with self.assertRaisesRegex(ValueError,'incomplete'):
                    builder.catalog_only(state)
            self.assertEqual(list(state.iterdir()),[])
            with patch.object(pages,'add_publications',return_value={'failed_ValueError':1}):
                with self.assertRaisesRegex(ValueError,'processing failed'):
                    builder.catalog_only(state)
            self.assertEqual(list(state.iterdir()),[])
            builder.catalog_only(state)
            expected=state/self.path.name
            self.assertEqual(list(state.iterdir()),[expected])
            prior=expected.read_bytes()
            with self.assertRaises(FileExistsError):
                builder.catalog_only(state)
            self.assertEqual(expected.read_bytes(),prior)
            with closing(sqlite3.connect(expected.as_uri()+'?mode=ro',uri=True)) as db:
                self.assertEqual(dict(db.execute('SELECT kind,count(*) FROM pages GROUP BY kind')),
                                 dict(native=2,withheld=1,blank=1))

    def test_filtered_register_never_uses_global_total_or_unlisted_fields(self):
        row={'שם עיר':'חיפה    ','שם מעון':'אלונים','שנת לימוד':2024,'תפוסת תינוקות':12,
             'contact':'unpublished','_id':464}
        data={'total':8152,'residents':[row,{**row,'שם עיר':'רכסים','שם מעון':'שקד'}]}
        rows=list(records.register_rows('s',data,'חיפה'))
        self.assertEqual(len(rows),1)
        self.assertIn('תפוסת תינוקות 12',rows[0].text)
        self.assertEqual(rows[0].fields,'אלונים')
        for token in ('שקד','unpublished','8152','464'):
            self.assertNotIn(token,rows[0].quote+rows[0].text)
        self.assertFalse(list(records.register_rows('s',dict(data,total=1),'חיפה')))
        self.assertFalse(list(records.register_rows('s',dict(data,residents=[dict(row,email='חיפה',
                **{'שם עיר':'רכסים'})]),'חיפה')))

    def test_resident_counts_require_an_intact_row(self):
        row={'שם_ישוב':'טירת כרמל','סהכ':'36','גיל_0_17':'16','גיל_18_פלוס':'20'}
        def read(item):
            return list(records.register_rows('s',{'total':300,'residents':[item]},'טירת כרמל'))
        self.assertIn('גיל 18 ומעלה 20',read(row)[0].text)
        self.assertEqual(read(dict(row,סהכ=27)),[])
        self.assertEqual(read(dict(row,גיל_0_17='-')),[])

    def test_features_keep_one_in_town_row_and_only_public_fields(self):
        r={'shem_yishuv':'טבריה','shem_misgeret':'פעמונים','ktovet':'הגפן','mispar_bait':7,
           'objectId':82632,'director':'hidden'}
        outside=dict(r,shem_yishuv='אופקים',shem_misgeret='כנרים')
        entries={'features':[{'properties':r},{'attributes':r},{'properties':outside}]}
        found=list(records.feature_records(entries,'טבריה'))
        self.assertEqual(len(found),1)
        self.assertIn('הגפן',found[0][0])
        self.assertNotIn('כנרים',str(found))
        self.assertNotIn('hidden',str(found))
        self.assertNotIn('82632',str(found))
        other={'features':[dict(attributes={'pl_number':'778-445','pl_name':'טבריה צפון',
                                             'jurstiction_area_name':'צפת'})]}
        self.assertFalse(list(records.feature_records(other,'טבריה')))

    def test_view_footer_does_not_become_an_answer(self):
        signature='7'*64
        version=dict(kind='publisher_text_view',publisher_sha256=signature)
        body='פרסום לתושבי טבריה\n\nימי הפעילות משתנים בעונת החורף.'
        tail='\n\nhttps://example.test/public\n\nSource SHA-256: '+signature
        self.assertFalse(records.exported_body((body+tail).encode(),version,'חדשות'))
        extract=lambda s: records.exported_body(s.encode(),version,'חדשות',catalog_fields=True)
        self.assertEqual(extract(body+tail),body)
        for raw in (body,body+tail+signature,'תפריט ניווט וכתבה שנקטעה'+tail,
                    'חלק\n123456789'+tail,body+'\n'+signature):
            self.assertFalse(extract(raw))

    def test_catalog_counts_include_only_searchable_pages_of_the_current_edition(self):
        self.build()
        self.catalog.research=self.index
        self.assertEqual(self.catalog.browse({})['results'][0]['text_pages'],2)
        self.info['sha256']='old-edition'
        self.assertEqual(self.catalog.browse({})['results'][0]['text_pages'],0)

    def test_original_checks_are_lazy_and_mandatory_on_full_text_matches(self):
        with closing(sqlite3.connect(self.catalog.database)) as db,db:
            db.execute('CREATE UNIQUE INDEX page_ref ON pages(document_id,page)')
            db.executemany('INSERT INTO pages VALUES(?,?,?)',
                           [(self.doc,1,'wetland'),(self.doc,2,'withheld ferry'),(self.doc,3,'public ferry')])
        with patch.object(self.catalog,'eligible',wraps=self.catalog.eligible) as verify:
            self.assertEqual(self.catalog.browse(dict(q='absent'))['total'],0)
            verify.assert_not_called()
            self.assertEqual(self.catalog.browse(dict(q='withheld'))['total'],0)
            answer=self.catalog.browse(dict(q='ferry'))['results']
            self.assertEqual([(r['match_page'],r['snippet'])for r in answer],[(3,'public ferry')])
            self.assertEqual({c.args[1][0] for c in verify.call_args_list},{2,3})

    def test_search_balances_formats_without_dropping_results_or_changing_browse_order(self):
        with closing(sqlite3.connect(self.catalog.database)) as db,db:
            for n in range(25):
                doc = f'doc-{n:020d}'
                meta = json.dumps(dict(catalog_title='Wetland memo',catalog_date='2026-03-02'))
                db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)',
                           (doc,'abc',meta,'metadata_only','text/plain','Test',doc+'.txt'))
            db.execute('INSERT INTO pages VALUES(?,?,?)',(self.doc,1,'Wetland'))
        cat = ResidentCatalog(self.catalog.database.parent,self.catalog.cache.parent,'Test')
        cat.source = self.catalog.source
        self.assertNotIn(self.doc,[r['id'] for r in cat.browse({})['results']])
        first = cat.browse(dict(q='wetland'))
        second = cat.browse(dict(q='wetland',page='2'))
        self.assertEqual(first['total'],26)
        self.assertIn(self.doc,[r['id'] for r in first['results']])
        self.assertEqual(len({r['id'] for r in first['results']+second['results']}),26)

    def test_named_publications_precede_newer_body_mentions_across_formats(self):
        named=[]
        with closing(sqlite3.connect(self.catalog.database)) as db, db:
            for ext in ('plain','html'):
                for n in range(28):
                    doc=f'doc-{len(ext)}{n:019d}'
                    if n==0:
                        named.append(doc)
                    meta=json.dumps(dict(catalog_title='Harbor report 45/8' if n==0 else 'Appendix',
                                         catalog_date='2024-01-01' if n==0 else '2025-06-01'))
                    db.execute('INSERT INTO documents VALUES(?,?,?,?,?,?,?)',
                               (doc,'abc',meta,'metadata_only','text/'+ext,'Test',doc+'.txt'))
                    db.execute('INSERT INTO pages VALUES(?,?,?)',(doc,1,'Harbor report 45/8'))
        cat=ResidentCatalog(self.catalog.database.parent,self.catalog.cache.parent,'Test')
        def results(**args):
            return [r['id'] for r in cat.browse(args)['results']]
        self.assertFalse(set(named).intersection(results()))
        pages=[results(q='harbor REPORT',page=str(p)) for p in (1,2,3)]
        self.assertEqual(set(pages[0][:2]),set(named))
        self.assertEqual(len(set(sum(pages,[]))),56)
        self.assertEqual(results(q='45/8',date_to='2024-12-31'),sorted(named))
        self.assertFalse(set(named).intersection(results(q='45/8',date_from='2025-01-01')))

    def test_never_accept_stale_or_changed_bytes(self):
        self.build()
        self.index.web.hidden.add(self.doc)
        self.assertFalse(pages.locate(self.index,['wetland','restoration']))
        self.index.web.hidden.clear()
        self.info['sha256']='other-edition'
        self.assertFalse(pages.locate(self.index,['wetland','restoration']))
        self.assertFalse(pages.catalog_matches(self.index,'wetland')[1])
        self.info['sha256']=self.digest
        self.pdf.write_bytes(b'changed')
        self.assertFalse(paper.native(self.catalog,self.doc,1))
        self.path.write_bytes(b'damaged')
        self.assertFalse(pages.locate(self.index,['wetland','restoration']))
        self.assertEqual(pages.catalog_matches(self.index,'wetland'),({},{}))

    def test_paired_cache_matches_edition_and_keeps_other_state_private(self):
        source=self.path.parent
        with closing(sqlite3.connect(source/'research.sqlite3')) as db, db:
            db.execute('CREATE TABLE settings(data TEXT)')
            db.execute('INSERT INTO settings VALUES(?)',(json.dumps(self.index.settings),))
        with TemporaryDirectory() as cache:
            (source/'archive-pages-older.npz').write_bytes(b'stale')
            self.assertEqual(pages.copy_for_comparison(source,source,cache),{})
            self.build()
            self.path.with_suffix('.npz').write_bytes(b'current')
            copied=pages.copy_for_comparison(source,source,cache)
            self.assertEqual(set(copied),{'.sqlite3','.npz'})
            self.assertEqual({p.name for p in Path(cache).iterdir()},
                             {self.path.name,self.path.with_suffix('.npz').name})
            self.assertEqual(copied['.npz'],sha256(b'current').hexdigest())
            with self.assertRaises(FileExistsError):
                pages.copy_for_comparison(source,source,cache)

    def test_refused_passages_cannot_crowd_out_a_readable_neighbour(self):
        self.build()
        self.index.rows=[None]+[dict(doc=self.doc,pages=[2]) for _ in range(40)]
        self.index.rows.extend((dict(doc=self.doc,pages=[2,3]),dict(doc=self.doc,pages=[3])))
        self.index.documents={self.doc:list(range(1,43))}
        self.index.withheld_ordinals=pages.withheld_ordinals(self.index)
        self.assertEqual(self.index.withheld_ordinals,frozenset(range(1,42)))
        self.index.matrix=np.array([[1.,0.]]*42+[[.75,0.]])
        np.savez(self.path.with_suffix('.npz'),items=json.dumps([(self.doc,1,'native',self.digest)]),
                 vectors=np.array([[0.,1.]]),binding=pages.key(self.sig),encoder='pinned')
        store=pages.SemanticPages(self.index)
        self.assertEqual(store.search(np.array([1.,0.]),None)[0],[(self.doc,3,'native')])
        self.info['sha256']='stale'
        self.assertFalse(pages.withheld_ordinals(self.index))

    def test_selected_page_limits_require_current_page_and_edition(self):
        self.assertIsNone(pages.page_gap(self.index,self.doc,4))
        self.build()
        gap = lambda n: pages.page_gap(self.index,self.doc,n)
        self.assertEqual(gap(2),'page_verification')
        self.assertEqual(gap(4),'blank_page')
        for n in (1,3,5,False,None):
            self.assertIsNone(gap(n))
        self.index.web.hidden.add(self.doc)
        self.assertIsNone(gap(4))
        self.index.web.hidden.clear()
        self.info['sha256']='old'
        self.assertIsNone(gap(4))
        self.info['sha256']=self.digest
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE metadata SET binding='stale'")
        self.assertIsNone(gap(4))
        self.path.write_bytes(b'damaged')
        self.assertIsNone(gap(4))

    def test_index_of_reviewed_excerpt_is_bounded(self):
        self.info['retrieval_status']='reviewed_ocr_excerpt_indexed'
        with closing(sqlite3.connect(self.catalog.database)) as db, db:
            db.execute('INSERT INTO pages VALUES(?,?,?)',(self.doc,1,'Reviewed public period'))
        self.build()
        self.assertFalse(pages.locate(self.index,['wetland','restoration']))
        self.assertFalse(pages.locate(self.index,['ferry','schedules']))
        self.assertFalse(pages.locate(self.index,['public','period']))
        self.assertFalse(pages.catalog_matches(self.index,'ferry')[1])
        self.assertFalse(pages.catalog_matches(self.index,'period')[1])

    def test_metadata_and_private_fields_are_never_body_keys(self):
        self.assertEqual(pages.searchable(['rescue 123456789','item x@example.org','ID 0123',
                                         'people ___','בית ספר אזורי']), 'בית ספר אזורי')
        self.pdf.write_bytes(b'not the signed original')
        with self.assertRaisesRegex(ValueError,'Changed original'):
            self.build()
        self.assertFalse(self.path.exists())

    def test_short_address_numbers_and_abbreviations_remain_distinct(self):
        self.assertNotEqual(pages.searchable(['רחוב הנמל 7']),pages.searchable(['רחוב הנמל 9']))
        self.assertEqual(pages.searchable(['תב"ר 5']),pages.searchable(['תב״ר 5']))
        self.assertEqual(pages.searchable(['תב"ר 5']), 'תבר 5')
        self.assertEqual(pages.searchable(['مواعيد الاستقبال','route 4']), 'مواعيد الاستقبال route 4')
        self.assertEqual(pages.searchable(['account １２３４５６７８９']), '')

    def test_export_keys_keep_adjacent_public_values_without_receipts_or_contacts(self):
        data = {'features':[{'StoreID': 'sensitive', 'user_id': [132], 'title':'שוק המים',
                             'url':'https://example.org/path', 'count':3, 'phone':'private',
                             'contact':'owner@example.org', 'name':'form 123456789'}]}
        payload = json.dumps(data)
        for mime,source in [('application/json',payload),
                            ('text/plain','source\n'+'f'*64+'\n'+payload)]:
            self.assertEqual(pages.searchable(pages.export_terms(source.encode(),mime)), 'שוק המים 3')
        body = ('Green dock 123456789 blue pier access info@example.org Tuesday bus '
                'https://example.org/'+'d'*64+' ferry\nReceipt SHA256 '+'5'*64)
        self.assertEqual(pages.searchable(pages.export_terms(body.encode(),'text/plain')),
                         'green dock blue pier access tuesday bus ferry')
        for raw in [b'email@example.org\nReceipt '+b'0'*64,b'ID 1234',b'___']:
            self.assertFalse(pages.searchable(pages.export_terms(raw,'text/plain')))
        self.build()
        with closing(sqlite3.connect(self.path)) as db,db:
            for n in (7,9):
                pages.add_keys(db,self.doc,n,'native','report',pages.searchable(['Harbor '+str(n)]))
            db.execute('UPDATE files SET pages=9')
        self.assertEqual(pages.locate(self.index,['harbor','7']),[(self.doc,7,'native')])
        self.assertEqual(pages.locate(self.index,['harbor','9']),[(self.doc,9,'native')])

    def test_dense_lookup_does_not_introduce_unbound_fields(self):
        self.build()
        r=records.Line(self.doc,'page','Records of the drainage works')
        evidence=pages.record_key(r)
        records_index=SimpleNamespace(field_keys={evidence:0})
        path=self.path.with_suffix('.npz')
        items=[(self.doc,1,'field',evidence),(self.doc,3,'native',self.digest)]
        def write(encoder):
            np.savez(path,items=json.dumps(items),vectors=np.array([[1.,0.],[.9,.1]]),
                     binding=pages.key(self.sig),encoder=encoder)
        self.index.rows=[None,dict(doc=self.doc,pages=[3])]
        self.index.matrix=np.zeros((2,2))
        write('other')
        self.assertFalse(pages.SemanticPages(self.index).items)
        write('pinned')
        store=pages.SemanticPages(self.index)
        query=np.array([1.,0.])
        self.assertEqual(store.search(query,records_index),([(self.doc,3,'native')],{0:1.0}))
        records_index.field_keys.clear()
        self.assertEqual(store.search(query,records_index)[1],{})
        self.index.web.hidden.add(self.doc)
        self.assertEqual(store.search(query,records_index),([],{}))

    def test_withdrawn_sources_cannot_set_a_cutoff_or_displace_admitted_matches(self):
        self.build()
        other='doc-'+'f'*20
        self.index.web.hidden.add(other)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO files VALUES(?,?,?)',(other,'old',80))
            for n in range(1,81):
                pages.add_keys(db,other,n,'native','ferry schedules','ferry schedules')
        self.assertEqual(pages.locate(self.index,['ferry','schedules']),[(self.doc,3,'native')])
        items=[(other,n,'native','old') for n in range(1,81)]+[(self.doc,3,'native',self.digest)]
        np.savez(self.path.with_suffix('.npz'),items=json.dumps(items),
                 vectors=np.array([[1.,0.]]*80+[[.7,.3]]),binding=pages.key(self.sig),encoder='pinned')
        self.index.matrix=np.zeros((2,2))
        store=pages.SemanticPages(self.index)
        self.assertEqual(store.search(np.array([1.,0.]),None),([(self.doc,3,'native')],{}))

    def test_original_grid_keeps_one_row_and_one_heading_per_value(self):
        with pymupdf.open() as pdf:
            page=pdf.new_page()
            for x in (30,180,330):
                page.draw_line((x,40),(x,130))
            for y in (40,70,100,130):
                page.draw_line((30,y),(330,y))
            for n,row in enumerate([('Harbor','Capacity'),('East','301'),('West','204')]):
                for i,value in enumerate(row):
                    page.insert_text((38+150*i,60+30*n),value)
            self.assertTrue(visible_page(page))
            chars=paper.characters(page)
            self.assertEqual(paper.printed_grid(page,chars),['Harbor = East | Capacity = 301',
                                                               'Harbor = West | Capacity = 204'])
            self.assertFalse(any(chars.values()))

    def test_local_document_similarity_is_limited_to_its_selected_fields_and_exact_version(self):
        self.build()
        rows=[records.Line(self.doc,'page','Cargo is discharged here.'),
              records.Line(self.doc,'page','Hydrographic survey.',page=3),
              records.Line('elsewhere','page','Landing quay.')]
        items=[(r.doc,r.page,'field',pages.record_key(r)) for r in rows]
        items.insert(0,('card',1,'card','other'))
        items.append(items[1])
        np.savez(self.path.with_suffix('.npz'),items=json.dumps(items),
                 vectors=np.array([[1.,0.],[.2,.8],[.97,0.],[1.,0.],[.74,.7]]),
                 binding=pages.key(self.sig),encoder='pinned')
        self.index.embed=Mock(return_value=np.array([1.,0.]))
        store=pages.SemanticPages(self.index)
        scores=store.field_scores('Wharf',rows,[0])
        self.assertEqual(set(scores),{0})
        self.assertAlmostEqual(scores[0],.74)
        self.assertFalse(store.field_scores('Wharf',[records.Line(self.doc,'page','New text')],[0]))
        self.index.web.hidden.add(self.doc)
        self.assertFalse(store.field_scores('Wharf',rows,[0,1]))
        self.index.embed.assert_called_once()

    def test_long_published_view_vectors_are_private_to_its_exact_contents(self):
        self.build()
        card='question:published'
        fields=[('summary','','רציף לאוניות'),('part:0','','בדיקה הנדסית')]
        sig=pages.screen_key('נמל',fields)
        path=self.path.with_suffix('.npz')
        items=[(card,n,'card',sig) for n in (1,2)]
        np.savez(path,items=json.dumps(items),vectors=np.eye(2),
                 binding=pages.key(self.sig),encoder='pinned')
        self.index.embed=Mock(return_value=np.array([0.,1.]))
        store=pages.SemanticPages(self.index)
        self.assertEqual(store.search(np.ones(2),None),([],{}))
        score=lambda key,refs,rows:store.screen_scores('תשתית',key,refs,'נמל',rows)
        self.assertEqual(score(card,False,fields),{1:0.,2:1.})
        self.assertFalse(score('question:other',False,fields))
        self.assertFalse(score(card,True,fields))
        self.assertFalse(score(card,False,fields[::-1]))
        self.index.embed.assert_called_once()

    def test_card_text_can_route_to_its_link_without_becoming_a_document(self):
        self.build()
        fields=[('summary','','A boat launch.'),('note','','Times vary.')]
        card='question:quay'
        stamp=pages.screen_key('River',fields)
        items=[(card,1,'card',stamp),(card,2,'card',stamp),
               (card,1,'references',stamp),(card,1,'card','stale')]
        np.savez(self.path.with_suffix('.npz'),items=json.dumps(items),
                 vectors=np.array([[.2,.8],[.9,.1],[1.,0.],[1.,0.]]),
                 binding=pages.key(self.sig),encoder='pinned')
        self.index.matrix=np.zeros((2,2))
        self.index.context=SimpleNamespace(entities=[('question','quay',{}),('question','hill',{})],
            readings=SimpleNamespace(cards={card:('River',fields,[])}))
        self.index.links={0:[(self.doc,[1])]}
        vector=np.array([1.,0.])
        store=pages.SemanticPages(self.index)
        scores=np.zeros(2)
        store.linked_scores(scores,vector)
        np.testing.assert_allclose(scores,[.9,0.])
        self.assertEqual(store.search(vector,None),([],{}))
        for changed in [('River',fields[::-1],[]),('Now',fields,[])]:
            self.index.context.readings.cards[card]=changed
            self.assertIsNone(pages.SemanticPages(self.index).routing)
        self.index.context.readings.cards[card]=('River',fields,[])
        self.index.links.clear()
        self.assertIsNone(pages.SemanticPages(self.index).routing)

    def test_pages_without_a_text_layer_get_no_guessed_search_words(self):
        page=SimpleNamespace(get_bboxlog=lambda:[('fill-image',(1,1,100,120))],
                             get_text=lambda:'12')
        self.assertEqual(pages.read_keys(page),('no_text_layer',''))
        self.assertTrue(pages.separate_reader(dict(media_type='image/png')))
        self.assertTrue(pages.separate_reader(dict(retrieval_status='image_only_needs_text')))
        self.assertFalse(pages.separate_reader(self.info))

    def test_printed_amounts_are_searchable_as_complete_words(self):
        self.build()
        with closing(sqlite3.connect(self.path)) as db, db:
            pages.add_keys(db,self.doc,5,'native','north','harbor 32,900 12.5')
            pages.add_keys(db,self.doc,6,'native','north','harbor 32 900 12 5')
            db.execute('UPDATE files SET pages=6')
        self.assertEqual(pages.locate(self.index,['32,900','12.5']),[(self.doc,5,'native')])
        self.assertEqual(pages.locate(self.index,['32,900" OR "north']),[])

    def test_visible_interword_space_survives_small_overlap_but_overprinted_space_does_not(self):
        letters=[(0,6,'A',12),(8.3,14.3,'B',12)]
        self.assertEqual(paper.logical(letters+[(5.6,8.3,' ',12)]),'A B')
        self.assertEqual(paper.logical([(0,6,'A',10),(6.5,12,'B',10),(6.01,8.4,' ',10)]),'A B')
        self.assertEqual(paper.logical(letters+[(8.3,10.9,' ',12)]),'AB')
        self.assertEqual(paper.logical([(0,6,'ב',12),(8.3,14.3,'א',12),(5.6,8.3,' ',12)]),'א ב')

    def test_contact_table_cells_cannot_supply_contacts_or_identifiers(self):
        page=SimpleNamespace(get_bboxlog=lambda:[('fill-text',(1,1,100,120))])
        rows=[(1,'office@example.org · 012-3456789 · public role'),
              (2,'other@example.org · 123456789 · hidden'),
              (3,'ordinary prose note@example.org')]
        with patch.object(paper,'lines',return_value=rows):
            self.assertEqual(pages.read_keys(page),('native','public role'))

    def test_compound_phrase_can_outweigh_frequent_scattered_terms(self):
        self.build()
        with closing(sqlite3.connect(self.path)) as db, db:
            for n in range(5,85):
                pages.add_keys(db,self.doc,n,'native','tidal basin','basin by the tidal channel')
            pages.add_keys(db,self.doc,85,'native','survey','tidal basin '+'channel '*120)
            db.execute('UPDATE files SET pages=85')
        self.assertEqual(pages.locate(self.index,['tidal','basin'])[0],(self.doc,85,'native'))


class ShadedColumns(TestCase):
    def table(self, *, labels=('Birch','Rowan','Elm','Lime'), headers=('Visits','Fees','Visits','Fees'),
              periods=('2031','2032'), offset=0, opacity=1, overlay=False, body=None, title='East Port'):
        pdf=self.enterContext(pymupdf.open())
        p=pdf.new_page(width=510,height=280)
        p.insert_text((30,28),title,fontsize=12)
        p.draw_rect((22,45,480,85),color=None,fill=(.2,.4,.63),fill_opacity=opacity)
        def heading(x,y,text):
            p.insert_text((x-pymupdf.get_text_length(text,fontsize=10)/2,y),text,fontsize=10,color=(1,1,1))
        for i,h in enumerate(periods):
            heading(206+164*i,59,h)
        body=body or [('3','2,100','6','(180)'),('5','407','9','-'),('6','214','3','87'),('8','90','2','35')]
        for i,h in enumerate(headers):
            x=165+82*i
            p.draw_rect((x-33,93,x+33,198),color=None,fill=(.72,.85,.95))
            if h:
                heading(x+(offset if i==0 else 0),77,h)
            for j,row in enumerate(body):
                p.insert_text((x-16,110+24*j),row[i],fontsize=10)
        for j,label in enumerate(labels):
            p.insert_text((25,110+24*j),label,fontsize=10)
        if overlay:
            p.draw_rect((140,65,190,82),color=None,fill=(1,1,1))
        return p

    @staticmethod
    def read(page):
        from native_columns import shaded_rows
        return list(shaded_rows(page,paper.characters(page),page.get_cdrawings()))

    def test_bound_values_preserve_period_and_unit(self):
        p=self.table()
        self.assertTrue(visible_page(p))
        self.assertEqual(self.read(p)[0],
            'Birch | 2031 Visits = 3 | 2031 Fees = 2,100 | 2032 Visits = 6 | 2032 Fees = (180)')
        other=self.table(headers=('Days','Miles','Days','Miles'),title='West Haven',
                         periods=('Spring','Autumn'))
        self.assertEqual(self.read(other)[-1],
            'Lime | Spring Days = 8 | Spring Miles = 90 | Autumn Days = 2 | Autumn Miles = 35')

    def test_missing_and_conflicting_geometry_are_not_resolved_by_column_order(self):
        for args in [dict(headers=('','Fees','Visits','Fees')),dict(periods=('Spring','Spring')),
                     dict(offset=25),dict(opacity=.37),dict(overlay=True)]:
            with self.subTest(args=args):
                self.assertFalse(self.read(self.table(**args)))

    def test_duplicate_and_sensitive_rows_never_borrow_a_sibling_value(self):
        self.assertEqual(len(self.read(self.table(labels=('Drop','Drop','Elm','Lime')))),2)
        self.assertFalse(any('999999999' in s for s in
                             self.read(self.table(labels=('Name 999999999','Rowan','Elm','Lime')))))
        for wrong in ('1,','13...4','5/9','7 4'):
            rows=self.read(self.table(body=[('3',wrong,'6','7'),('5','407','9','-'),
                                            ('6','214','3','87'),('8','90','2','35')]))
            self.assertEqual(len(rows),3)
            self.assertFalse(any('Birch' in s for s in rows))

    def test_shared_unit_stays_with_each_value_and_does_not_cross_a_page(self):
        p=self.table(title='')
        p.draw_rect((18,8,490,32),color=None,fill=(.25,.35,.5))
        p.insert_text((220,22),'Amounts in thousands',fontsize=9,color=(1,1,1))
        rows=self.read(p)
        self.assertEqual(len(rows),4)
        self.assertTrue(all(s.startswith('Amounts in thousands | ') for s in rows))
        self.assertFalse(any('thousands' in s for s in self.read(self.table())))
        p.insert_text((130,41),'An unrelated section',fontsize=7)
        self.assertFalse(self.read(p))

    def test_only_authenticated_readable_pages_are_indexed(self):
        p=self.table()
        source=Path(self.enterContext(TemporaryDirectory()))/'ledger.pdf'
        p.parent.save(source)
        digest=sha256(source.read_bytes()).hexdigest()
        doc='test-publication'
        class Local:
            rows={doc:{'sha256':digest}}
            def eligible(self,d,ns):
                return d==doc and ns==[1]
            def source(self,d):
                return source,'application/pdf',digest
        idx=SimpleNamespace(catalog=Local(),reader=SimpleNamespace(exceptions=set(),public=SimpleNamespace(reviews=set())))
        import source_reader as sr
        rows={r.text:r for r in sr.page_rows(idx,doc,1)}
        entries=dict(pages.passage_inputs(idx,doc,1))
        for text in self.read(p):
            self.assertEqual(entries[doc,1,'passage',pages.passage_key(text)],text)
            self.assertTrue(sr.original_first(rows[text]))
            self.assertTrue(sr.independent_record(rows[text]))
        self.assertFalse(list(pages.passage_inputs(idx,doc,2)))
        idx.reader.public.reviews.add((doc,1))
        self.assertFalse(list(pages.passage_inputs(idx,doc,1)))
        idx.reader.public.reviews.clear()
        source.write_bytes(source.read_bytes()+b'\n')
        self.assertFalse(list(pages.passage_inputs(idx,doc,1)))


class LocalSources(TestCase):
    def test_specialist_for_another_publication_cannot_override_the_open_page(self):
        idx=object.__new__(research_index.ResearchIndex)
        idx.public=object()
        idx.context=True
        other=dict(ident='elsewhere',unit='official_pdf',pages=[1])
        item=dict(ident='opened',unit='public_line',pages=[3],page=3)
        public=Mock(return_value=[item])
        select=SimpleNamespace(scope='context',selection=dict(doc='opened',page=3,records=[]),public=public)
        idx.structured=Mock(return_value=[other])
        self.assertEqual(idx.query('מיקום המזח',set(),select),[item])
        idx.structured.return_value=[dict(other,ident='opened',pages=[1])]
        self.assertEqual(idx.query('מיקום המזח',set(),select),[item])
        public.reset_mock()
        idx.structured.return_value=[dict(other,ident='opened',pages=[2,3])]
        self.assertFalse(idx.query('מיקום המזח',set(),select))
        public.assert_not_called()
        idx.structured.return_value=[other]
        public.return_value=[dict(item,page=4,pages=[4])]
        self.assertFalse(idx.query('מיקום המזח',set(),select))
        for blocked in ([],[dict(other,unit='tender_result')],[dict(other,unit='pdf_result',ident='opened')]):
            public.reset_mock()
            idx.structured.return_value=blocked
            self.assertFalse(idx.query('מיקום המזח',set(),select))
            public.assert_not_called()

    def test_follow_up_recovers_only_within_the_exact_set_of_cited_pages(self):
        idx=object.__new__(research_index.ResearchIndex)
        idx.public=object()
        idx.context=True
        idx.structured=Mock(return_value=[dict(ident='unrelated',unit='official_pdf',pages=[1])])
        allowed=[dict(ident=d,unit='public_line',pages=[p],page=p) for d,p in [('a',4),('b',7)]]
        public=Mock(return_value=allowed)
        selected=SimpleNamespace(scope='context',selection=dict(records=[],pages=[['a',4],['b',7]]),public=public)
        self.assertEqual(idx.query('Which two piers?',set(),selected),allowed)
        public.return_value=[allowed[0],dict(allowed[1],pages=[6],page=6)]
        self.assertFalse(idx.query('Which two piers?',set(),selected))
        idx.structured.return_value=[]
        public.reset_mock()
        self.assertFalse(idx.query('Which two piers?',set(),selected))
        public.assert_not_called()

    def test_timeline_only_same_issue_and_revalidated_records(self):
        screen=object.__new__(published_reading.PublishedReadings)
        screen.timeline={k:dict(issue='one',record=k,heading='תכנון',body='בדיקת מסלול מוצע',
                           observed='2024-0'+str(i),display_date='') for i,k in enumerate(('a','b'),1)}
        chat=Mock(return_value=dict(intent='compare',fields=[2,1]))
        selection=dict(records=['b','a'],focus='b')
        self.assertEqual(screen.history('מה השתנה?',selection,chat,1),dict(timeline=['a','b']))
        with patch.object(published_reading,'published',return_value=screen):
            check=lambda ids:published_reading.approved_reading('/verified','town',dict(timeline=ids))
            self.assertEqual([r['record'] for r in check(['b','a'])['timeline']],['a','b'])
            screen.timeline['b'].update(observed='',display_date='Signature date unknown')
            self.assertEqual(check(['b'])['timeline'][0]['observed'],'')
            self.assertNotIn('display_date',check(['b'])['timeline'][0])
            self.assertFalse(check(['a','a']))
            self.assertFalse(check(['a','missing']))
            screen.timeline['b']['issue']='two'
            self.assertFalse(check(['a','b']))
            self.assertIsNone(screen.history('מה השתנה?',selection,chat,1))

    def test_map_cards_bind_to_the_same_reviewed_view_as_the_browser(self):
        import reader_relationships
        root=Path(self.enterContext(TemporaryDirectory()))
        menu=dict(id='lake',kind='map-question',title='Where is the lake?',city='test')
        geo=dict(city='test',questions=[dict(id='lake',title='Lake',answer='Previous account')],
                 sources={'g':dict(title='Map')})
        data=dict(issues=[],questions=[],menu_questions=[menu])
        (root/'timeline.json').write_text(json.dumps(data))
        (root/'geography.json').write_text(json.dumps(geo))
        update=dict(city='test',id='lake',previous=reader_relationships.fingerprint(geo['questions'][0]),
            content=dict(title=menu['title'],answer='By the eastern dock.',sources=['g']),
            bindings=dict(g=dict(title='Map')),citations=dict(g=dict(date='2023')))
        with patch.object(reader_relationships,'definitions',return_value=dict(map_answers=[update])):
            view=published_reading._published(root,'test',('new',))
            self.assertEqual(view.fields('map-question:lake',False)[1][0][2],'By the eastern dock.')
            self.assertEqual(view.fields('map-question:lake',True)[1][0][2],'Map · 2023')
            geo['sources']['g']['title']='Another map'
            (root/'geography.json').write_text(json.dumps(geo))
            with self.assertRaises(ValueError):
                published_reading._published(root,'test',('different',))

    def test_provenance_belongs_to_its_call(self):
        token=es.trace.set({'model_steps':[{}]})
        try:
            es.trace_packet('public',iter([('doc',[3],'pdf')]))
            self.assertEqual(es.trace.get()['packets'],[
                dict(step=1,channel='public',locations=[('doc',[3],'pdf')])])
        finally:
            es.trace.reset(token)
        self.assertIsNone(es.trace.get())
