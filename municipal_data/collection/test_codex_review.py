"""Isolated ledger, real source rendering, scripted App Server. No model turns."""
from contextlib import closing, contextmanager
import json
import sqlite3
import unittest
from unittest.mock import patch

import codex_plan
import codex_batch
import codex_review
import ledger as L
import review
import runs
import test_collection as fixture
import test_verification
import verification
import attribution


class Register(unittest.TestCase):
    def test_register_reuse_requires_the_same_bytes_base_and_host(self):
        import document_links_2020
        codex_batch._last_register.cache_clear()
        self.addCleanup(codex_batch._last_register.cache_clear)
        base = 'https://example.test/public/'
        host = 'example.test'
        raw = '<p>שירותים</p><a href="original.pdf">Original</a>'.encode()
        with patch.object(document_links_2020, 'extract', wraps=document_links_2020.extract) as parse:
            first = codex_batch.register(raw, base, host)
            self.assertEqual(first['items'][0]['source_byte_offset'], raw.index(b'<a '))
            with self.assertRaises(TypeError):
                first['items'][0]['source_byte_offset'] = 0
            with self.assertRaises(TypeError):
                first['base_url'] = 'https://other.test/'
            self.assertEqual(codex_batch.register(raw, base, host), first)
            self.assertEqual(parse.call_count, 1)
            second = codex_batch.register(b' '+raw, base, host)
            self.assertEqual(second['items'][0]['source_byte_offset'], first['items'][0]['source_byte_offset']+1)
            codex_batch.register(b' '+raw, base+'other/', host)
            codex_batch.register(b' '+raw, base+'other/', 'another.test')
            codex_batch.register(raw, base, host)
            self.assertEqual(parse.call_count, 5)
        with patch.object(codex_batch, '_parse_register', return_value={}) as parse:
            for _ in range(2):
                codex_batch.register(b'x'*4_000_001, base, host)
            self.assertEqual(parse.call_count, 2)


class Agents(unittest.TestCase):
    def setUp(self):
        t=self.t=test_verification.AdvancedReview()
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.turns=[]
        self.proof_denials=0
        self.instructions=[]
        self.account='chatgpt'
        self.interrupt_once=False
        self.topic_pages=[1,1]
        self.open_pages=True
        self.source_calls=[]
        self.sessions=0
        stub=patch.object(codex_plan,'session',self.session)
        stub.start()
        self.addCleanup(stub.stop)

    @contextmanager
    def session(self,check,*,review=False):
        # Exercise the real turn routing and tool dispatch without sending data.
        if review:
            self.sessions+=1
        client=codex_plan.Client(None,check)
        replies=[]
        def call(method,p):
            if method=='account/read':
                return dict(account=dict(type=self.account))
            if method=='model/list':
                return dict(data=[dict(model='fixture',isDefault=True,
                    supportedReasoningEfforts=[dict(reasoningEffort='medium')])])
            if method=='thread/start':
                self.instructions.append(p['baseInstructions'])
                self.assertTrue(review and p['ephemeral'])
                self.assertEqual((p['sandbox'],p['approvalPolicy'],p['model']),('read-only','never','fixture'))
                return dict(thread=dict(id='isolated'))
            self.assertEqual(method,'turn/start')
            if self.interrupt_once and len(self.turns)==1:
                self.interrupt_once=False
                raise TimeoutError('Codex unavailable')
            self.turns.append(p)
            inputs=p['input']
            payload=json.loads(inputs[0]['text']) if inputs[0]['text'].startswith('{') else {}
            def send(name,**params):
                replies.append(dict(method=name,params=dict(threadId='isolated',turnId='turn',**params)))
            if 'index_digest' in payload:
                if self.open_pages and not payload.get('attached'):
                    for args in [dict(query='library',pages=[]),dict(query='',pages=[1,2])]:
                        send('item/tool/call',tool='read_source',arguments=args)
                        replies[-1]['id']=len(replies)
                n=self.topic_pages.pop(0)
                answer=dict(certain=n is not None,reason='Check original' if n else 'The meeting dates conflict.',
                            topics=[dict(label='culture',page=n or 1,quote='library')])
                if payload.get('attached') and self.open_pages:
                    self.assertEqual(payload['attached'],[1,2])
                    self.assertEqual(sum(x['type']=='image' for x in inputs),2)
                    answer['observations']=dict(page_1='Council vote',page_2='Library hours')
                if getattr(self,'change_quote',False) and 'competing' in payload:
                    answer['topics'][0]['quote']='never proposed'
            else:
                self.assertEqual(sum(x['type']=='image' for x in inputs),2)
                keys=p['outputSchema']['properties']
                answer=dict(reason='Printed notice',evidence='p1 Library',all_pages_inspected=True,
                            page_checks={'page_1':'Council vote','page_2':'Library hours'})
                if getattr(self,'scan_case',None) and {'transcriptions','choices','observations'}&keys.keys() and 'excerpts' not in payload:
                    if 'choices' in keys:
                        send('item/tool/call',tool='read_source',arguments=dict(query='zoom:5',pages=[2]))
                        replies[-1]['id']=len(replies)
                    answer.update(self.scan_answer(keys,payload))
                elif 'transcriptions' in keys:
                    self.assertEqual(keys['transcriptions']['required'],['page_1','page_2'])
                    answer.update(certain=True,topics=[],transcriptions=[])
                elif 'observations' in keys:
                    answer.update(accept=True,observations=[dict(section='1',observation='Council vote')])
                    if self.proof_denials:
                        self.proof_denials-=1
                        answer.update(accept=False,reason='Period inside a word on page 1')
                else:
                    answer.update(decision='retain',uncertainty='',municipality=fixture.CITY,
                        publisher=fixture.CITY,relationship='municipal',title=fixture.TITLE,role='minutes',
                        topics=['culture'],dates=[dict(field='meeting',value='2025-06-12')],year_field='meeting',
                        coverage=[dict(kind='council',date_field='meeting',evidence='p1, quorum confirmed')])
                    if 'excerpts' in keys:
                        answer.update(excerpts=[dict(section='1',first_line=1,last_line=3)])
                    else:
                        answer.update(source_only=True)
            send('thread/tokenUsage/updated',tokenUsage=dict(total=dict(inputTokens=70,outputTokens=12)))
            send('item/completed',item=dict(type='agentMessage',text=L.encode(answer)))
            send('turn/completed',turn=dict(id='turn',status='completed'))
            return dict(turn=dict(id='turn'))
        client.call=call
        client.read=lambda:replies.pop(0)
        client.write=self.source_calls.append
        yield client,'/isolated'

    def signed(self,args):
        return dict(action='start',allowCodex=True,shareOriginals=True,allowStore=False,
                    spec=dict(args['spec'],classModel='codex',classEffort='medium',budgetCents=0,grantUntil=''))

    def test_held_file(self):
        t=self.t
        t.file_selection()
        t.overrides={k:dict(decision='unable_to_judge') for k in ('initial','independent')}
        t.finish('held')
        old=review.record(t.db,t.ident)
        t.http.reset_mock()
        args=self.signed(t.retry_args(88))
        row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(row['spec']['classModel'],'codex:fixture')
        self.assertFalse(row['needsKey'])
        self.assertEqual(len(self.turns),3)
        self.assertIn('Inspect table headings',L.encode(self.turns[0]))
        for rules in self.instructions[:2]:
            self.assertIn('mere accounting categories',rules)
            self.assertIn('meeting date for year_field',rules)
        self.assertNotIn('Inspect table headings',L.encode(self.turns[1]))
        self.assertNotIn('candidate',L.encode(self.turns[1]))
        self.assertEqual(old['initial']['body'],json.loads(t.db.execute(
            "SELECT body FROM reviews WHERE step='initial'").fetchone()[0]))
        self.assertEqual(review.record(t.db,t.ident)['initial']['body']['receipt']['provider'],'codex')
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())
        t.http.request.assert_not_called()

    def test_proof_hold_does_not_block_next_document_or_reuse_bad_extraction(self):
        t=self.t
        other,_,_=t.file_selection()
        # Simulate an earlier extractor misplacing a period in a word.
        bad=verification.process.candidate(t.item)
        bad['sections']['1']=bad['sections']['1'].replace('library','lib.rary')
        previous=str(L.save_bytes(L.encode(bad).encode(),'.json'))
        with t.db:
            t.db.execute('UPDATE items SET extraction=? WHERE id=?',(previous,t.ident))
        self.proof_denials=2
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['incomplete'],job['heldReviews'],job['waitingMerge'],len(self.turns)),(1,1,1,7))
        self.assertEqual(L.get(t.db,'items',other)['step'],'merge')
        item=L.get(t.db,'items',t.ident)
        self.assertEqual((item['stage'],item['step'],item['extraction']),('held','closed',previous))
        proof=review.record(t.db,t.ident)['proof']['body']
        self.assertFalse(proof['accept'])
        self.assertTrue(proof['receipt']['automaticReviewer'])
        self.assertTrue(test_verification.dashboard.detail(t.db,'item',t.ident)['textRecheck'])
        self.assertEqual([x['item'] for x in runs.merge_queue.queue(t.db,job['id'],status='held')],[t.ident])
        with self.assertRaises(ValueError):
            runs.merge_queue.detail(t.db,t.ident)
        self.assertIn('lib.rary',L.encode(self.turns[0]))
        row=t.retry_one(dict(self.signed(t.retry_args(job['id'])),autoReview=True))
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertNotIn('lib.rary',L.encode(self.turns[-3]))
        self.assertIn('library',L.encode(self.turns[-3]))
        self.assertEqual(runs.merge_queue.detail(t.db,t.ident)['previous']['reason'],proof['reason'])
        self.assertEqual(json.loads(t.db.execute('SELECT prior_item FROM review_versions WHERE item=?',
                                                  (t.ident,)).fetchone()[0])['extraction'],previous)
        self.assertFalse(t.f.arc.execute('SELECT 1 FROM documents').fetchone())
        t.manager.command(t.db,t.pending())
        text=t.f.arc.execute('SELECT raw_text FROM pages WHERE page=1').fetchone()[0]
        self.assertIn('library',text)
        self.assertNotIn('lib.rary',text)
        t.http.request.assert_not_called()

    def test_archive_adjudication(self):
        t=self.t
        old=t.legacy()
        self.topic_pages=[1,2,2]
        with patch.object(verification.sections,'WIDTH',1):
            args=self.signed(t.file_selection()[2])
            row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(len(self.turns),3)
        self.assertNotIn('competing',L.encode(self.turns[1]))
        self.assertIn('competing',L.encode(self.turns[2]))
        for rules in self.instructions:
            self.assertIn('catalogue date is the meeting date',rules)
            self.assertIn('mere accounting categories',rules)
            self.assertIn('approval qualification',rules)
        self.assertEqual(self.source_calls,[])
        self.assertEqual(self.sessions,1)
        self.assertIn('data:image/jpeg',L.encode(self.turns[1]))
        self.assertEqual(t.metadata(),old)
        proposal=runs.merge_queue.detail(t.db,t.ident)['proposal']
        self.assertEqual(proposal['topics'],['culture'])
        self.assertEqual(proposal['evidence'][0]['selected'],'adjudicate')
        t.http.request.assert_not_called()

    def test_dispute_excludes_confirmed_unchanged_fields(self):
        title=dict(value='Notice',page=7,quote='Notice')
        topic=dict(label='culture',page=8,quote='Library')
        a=dict(certain=True,title=title,topics=[topic],date=dict(value='2025',page=3,quote='2025'))
        b=dict(a,date=dict(value='2026',page=6,quote='2026'))
        fixed,claims=codex_review.disputes(dict(initial=a,independent=b),['title','date'])
        self.assertEqual(fixed,dict(title=title,topics=[topic]))
        self.assertEqual(codex_review.direct_pages(20,claims),[1,3,6])
        self.assertNotIn('Library',L.encode(claims))
        self.assertNotIn('Notice',L.encode(claims))
        b['certain']=False
        self.assertEqual(codex_review.disputes(dict(initial=a,independent=b),['title','date'])[0],{'topics':[]})

    def test_long_pdf_agreements_keep_their_original_citations(self):
        # Exercise the real renderer, independent tool state and final assembly.
        import pymupdf
        with pymupdf.open(stream=fixture.fixture(),filetype='pdf') as doc:
            for n in range(3,9):
                doc.new_page().insert_text((20,40),f'Appendix {n}')
            doc[7].insert_text((20,80),'Library hours')
            raw=doc.tobytes()
        item=dict(self.t.item,doc='isolated',path=str(L.save_bytes(raw,'.pdf')),sha=L.sha(raw))
        src=codex_review.Source(item,8,{},attached=[1],zoom=True)
        images=src.read(dict(query='',pages=list(range(1,9))))
        self.assertEqual(sum(x['type']=='inputImage' for x in images),7)
        self.assertEqual(src.opened,set(range(1,9)))
        with patch.object(codex_review.review_source,'MAX_IMAGES',1):
            src=codex_review.Source(item,8,{},attached=[1],zoom=True)
            limited=src.read(dict(query='',pages=[2,3,4,5,6,7,8]))
            self.assertIn('Size limit',limited[0]['text'])
            self.assertEqual(src.opened,{1})
        with closing(sqlite3.connect(':memory:')) as arc:
            arc.execute('CREATE TABLE pages(document_id,page,raw_text)')
            arc.execute("INSERT INTO pages VALUES('isolated',8,'Library hours')")
            def ask(step,body,*,source,validate):
                reader=source()
                data=json.loads(body['input'][0]['content'][0]['text'])
                self.assertEqual(set(data['attached']),reader.opened)
                self.assertEqual(reader.opened,{1})
                result=dict(certain=True,observations={'page_1':'Ordinary council minutes'},
                            reason='Printed title',topics=[],role=dict(page=1,quote='Ordinary council minutes',
                            value='minutes' if step!='document independent' else 'council_minutes'))
                if step=='document adjudicate':
                    self.assertEqual(data['preserved_topics'],['culture'])
                    self.assertNotIn('Library hours',L.encode(data))
                else:
                    self.assertNotIn('competing',data)
                    self.assertEqual(reader.read(dict(query='',pages=[8]))[-1]['type'],'inputImage')
                    result['topics']=[dict(label='culture',page=8,quote='Library hours')]
                return validate(result,dict(opened=sorted(reader.opened),attached=data['attached'],rendered_pages=1))
            ask.compact=ask.field_review=True
            ask.prior_context={}
            part=codex_review.document(arc,item,8,['topics','role'],dict(model='codex:fixture',effort='low'),ask)
            self.assertEqual(part['topics'],[dict(label='culture',page=8,quote='Library hours')])
            self.assertEqual(part['inspected'],{'initial':[1,8],'independent':[1,8],'adjudicate':[1]})

    def test_no_batch_spans_more_than_sixteen_turns(self):
        worker=codex_batch.Batch()
        self.addCleanup(worker.release,shutdown=True)
        with worker.document(dict(run=1,city=fixture.CITY,model='codex:fixture',effort='medium')):
            clients=[worker.acquire()[0] for _ in range(17)]
            self.assertEqual(len(set(clients[:16])),1)
            self.assertIsNot(clients[16],clients[15])

    def test_document_session_boundaries(self):
        worker=codex_batch.Batch()
        self.addCleanup(worker.release,shutdown=True)
        job=dict(run=1,city=fixture.CITY,model='codex:fixture',effort='medium')
        def use(**changes):
            with worker.document(dict(job,**changes)):
                with codex_batch.session() as (client,_):
                    return client
        a=use()
        for _ in range(3):
            self.assertIs(a,use())
        self.assertIsNone(worker.server)
        b=use()
        self.assertIsNot(a,b)
        c=use(city='Other')
        self.assertIsNot(b,c)
        d=use(city='Other',run=2)
        self.assertIsNot(c,d)
        self.assertIsNot(d,use(city='Other',run=2,effort='low'))
        worker.last-=codex_batch.IDLE_SECONDS+1
        worker.release()
        self.assertIsNone(worker.server)
        with self.assertRaisesRegex(RuntimeError,'interrupted'):
            with worker.document(job):
                worker.acquire()
                raise RuntimeError('interrupted')
        self.assertIsNone(worker.server)
        self.assertIsNone(codex_batch.current.get())

    def test_repeated_original_pages_only_sent_once_per_reading(self):
        source=codex_review.Source(self.t.item,2,{},attached=[1],zoom=True)
        first=source.read(dict(query='',pages=[1,2,2]))
        self.assertEqual(sum(x['type']=='inputImage' for x in first),1)
        self.assertFalse(any(x['type']=='inputImage' for x in source.read(dict(query='',pages=[2]))))
        self.assertEqual(source.duplicates,3)
        self.assertEqual(source.opened,{1,2})
        self.assertEqual(source.read(dict(query='zoom:1',pages=[1]))[-1]['type'],'inputImage')

    def test_searchable_adjudication_cannot_add_new_evidence(self):
        t=self.t
        old=t.legacy()
        self.topic_pages=[1,2,2]
        self.change_quote=True
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['heldReviews'],job['waitingMerge'],len(self.turns)),(1,0,3))
        self.assertIn('unreviewed evidence',runs.merge_queue.queue(t.db,job['id'],status='held')[0]['detail'])
        self.assertEqual(t.metadata(),old)
        t.http.request.assert_not_called()

    def scan_answer(self,keys,payload):
        if 'observations' in keys:
            # A fresh proof must see the original and corrected text only.
            self.assertNotIn('competing',str(self.turns[-1]))
            text=json.loads(self.turns[-1]['input'][0]['text'])
            self.assertIn('Monday 09:00 to 16:00',text[1]['text'])
            return dict(accept=self.scan_case!='proof refusal',
                        observations=[dict(section=str(n),observation='Printed text') for n in (1,2)])
        if 'choices' in keys:
            self.assertIn('existing_catalogue',payload)
            self.assertIn('verified_publication',self.turns[-1]['input'][-1]['text'])
            picks={k:dict(pick='initial',reason='Visible on page',evidence='p1 Council vote')
                   for k in keys['choices']['required']}
            picks['topic_1']['pick']='independent'
            picks['page_1']['corrected_text']=''
            picks['page_2'].update(pick='corrected',corrected_text='Example Borough\nLibrary hours\nMonday 09:00 to 16:00')
            if self.scan_case=='unresolved':
                picks['role']['pick']='unable_to_judge'
            if self.scan_case=='invented':
                picks['role'].update(pick='corrected',corrected_text='notice')
            return dict(choose='resolved',choices=picks)
        self.assertNotIn('existing_catalogue',payload)
        self.assertNotIn('competing',payload)
        first=len(self.turns)==1
        fields=dict(certain=False,role=dict(value='minutes' if first else 'agenda',page=1,quote='Ordinary council minutes'),
                    topics=[dict(label='culture',page=1 if first else 2,quote='Council voted' if first else 'Library hours')],
                    transcriptions=dict(page_1='Example Borough | Ordinary council minutes\nMeeting held 12 June 2025. Quorum confirmed.\nCouncil voted to open the library. Adopted 7 to 1.',
                                        page_2='Example Borough\nLibrary hours\nMonday 09:00'))
        if 'date' in keys:
            fields['date']=dict(value='',page=0,quote='')
        return fields

    def scan_job(self,case):
        t=self.t
        self.scan_case=case
        meta=dict(t.archived_scan(),publisher_title=fixture.TITLE)
        if case!='missing date':
            meta['catalog_date']='2025-06-12'
        with t.f.arc:
            t.f.arc.execute('UPDATE documents SET metadata_json=?',(L.encode(meta),))
        other,_,_=t.file_selection()
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual(L.get(t.db,'items',other)['step'],'merge')
        self.assertEqual(t.metadata(),meta)
        self.assertFalse(t.f.arc.execute('SELECT * FROM pages').fetchone())
        self.assertFalse(t.http.request.called)
        with closing(runs.database()) as control:
            self.assertIsNone(runs.recovery(control,job['id']))
            rows=list(control.execute("""SELECT step,receipt FROM section_reviews WHERE job IN
                (SELECT id FROM verification_jobs WHERE item=? AND run=?) ORDER BY rowid""",(t.ident,job['id'])))
            self.assertEqual(json.loads(rows[2]['receipt'])['crops'],[dict(page=2,region=5)])
            self.assertEqual(len(rows),3 if case=='unresolved' else 4)
        if case!='mix':
            self.assertEqual((job['heldReviews'],job['waitingMerge']),(1,1))
            return runs.merge_queue.queue(t.db,job['id'],status='held')[0]['detail']
        self.assertEqual((job['heldReviews'],job['waitingMerge']),(0,2))

    def test_scan_fields_and_independent_proof(self):
        self.scan_job('mix')
        self.assertEqual(self.sessions,1)
        self.assertIsNone(self.t.manager.codex_batch.server)
        with closing(runs.database()) as control:
            rows=[v for v in verification.auto.history(control,self.t.ident) if v['model']=='codex:fixture']
            self.assertEqual([(v['inputs'],v['outputs']) for v in rows],[(70,12)]*4)
        for msg in self.instructions[:3]:
            self.assertIn('Requested fields only: role, topics, text',msg)
            self.assertNotIn('Use plain English subject labels',msg)
            self.assertIn('mere accounting categories',msg)
        section=runs.merge_queue.detail(self.t.db,self.t.ident)['proposal']['evidence'][0]
        self.assertEqual(section['role']['value'],'minutes')
        self.assertEqual(section['topics'][0]['page'],2)
        self.assertEqual(section['fieldDecisions']['page_2']['pick'],'corrected')
        self.assertNotIn('corrected_text',L.encode(section))
        self.t.manager.command(self.t.db,self.t.pending())
        self.assertIn('Monday 09:00 to 16:00',self.t.f.arc.execute('SELECT raw_text FROM pages WHERE page=2').fetchone()[0])
        self.assertEqual(self.t.metadata()['catalog_date'],'2025-06-12')

    def test_scan_unresolved_field_keeps_moving(self):
        self.assertIn('role',self.scan_job('unresolved'))

    def test_scan_no_new_metadata_during_adjudication(self):
        self.assertIn('Invalid decision',self.scan_job('invented'))

    def test_scan_proof_veto(self):
        self.assertIn('Scan text disputed',self.scan_job('proof refusal'))

    def test_scan_missing_date(self):
        self.assertIn('Missing supported date',self.scan_job('missing date'))

    def test_zoom_limited_to_section_and_not_page_evidence(self):
        src=codex_review.Source(self.t.item,2,{},zoom=True,allowed=[2])
        for pages,query in [([1],'zoom:5'),([2,2],'zoom:5'),([2],'zoom:0'),([1],'')]:
            with self.assertRaises(ValueError):
                src.read(dict(pages=pages,query=query))
        self.assertIn('data:image/jpeg',src.read(dict(pages=[2],query='zoom:1'))[-1]['imageUrl'])
        self.assertFalse(src.opened)

    def test_verified_register_base_requires_original_pointer(self):
        t=self.t
        register=t.f.route('register','https://example.test/archive/index/')
        t.f.poll(register,b'<base href="/files/"><a href="minutes.pdf">Meeting</a>','text/html')
        target=t.db.execute("SELECT id FROM sources WHERE url='https://example.test/files/minutes.pdf'").fetchone()[0]
        item=L.get(t.db,'items',t.f.poll(target,fixture.fixture())['item'])
        self.assertIsNone(attribution.publisher(t.db,item))  # previous contract for saved replies
        self.assertEqual(attribution.publisher(t.db,item,resolve_base=True)['listing'],'https://example.test/archive/index/')
        with t.db:
            t.db.execute("UPDATE sources SET proof=json_set(proof,'$.pointer.source_byte_offset',0) WHERE id=?",(target,))
        self.assertIsNone(attribution.publisher(t.db,item,resolve_base=True))

    def test_archive_merge_checks_publication_again(self):
        self.scan_job('mix')
        t=self.t
        with t.db:
            t.db.execute("UPDATE links SET proof=json_set(proof,'$.capture.final_url','https://other.test/file') WHERE item=?",(t.ident,))
        with self.assertRaisesRegex(ValueError,'Publisher evidence changed'):
            t.manager.command(t.db,t.pending())
        self.assertFalse(t.f.arc.execute('SELECT * FROM pages').fetchone())

    def test_failed_scan_evidence_moves_to_next_file_without_rebilling(self):
        t=self.t
        old=t.archived_scan()
        other,_,_=t.file_selection()
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['completion'],job['heldReviews'],job['waitingMerge'],job['failures']),
                         ('Finished with gaps',1,1,0))
        self.assertEqual(len(self.turns),5)  # two failed scan answers, three good readings
        self.assertTrue(all('Transcription is REQUIRED' in x for x in self.instructions[:2]))
        self.assertEqual(t.metadata(),old)
        self.assertFalse(t.f.arc.execute('SELECT * FROM pages').fetchone())
        held=runs.merge_queue.queue(t.db,job['id'],status='held')
        self.assertEqual([r['item'] for r in held],[t.ident])
        self.assertIn('separate transcription',held[0]['detail'])
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(t.db,job['id'])],[other])
        with closing(runs.database()) as control:
            self.assertIsNone(runs.recovery(control,job['id']))
            journal=verification.auto.history(control,t.ident)
            # The setup archived this item in an earlier three-call review.
            self.assertEqual(len([r for r in journal if r['run']!=job['id']]),3)
            self.assertEqual([r['result'] for r in journal if r['run']==job['id']],['Sent for review','Failed'])
        t.http.request.assert_not_called()

    def test_archive_disagreement_does_not_pause_or_repeat(self):
        t=self.t
        old=t.legacy()
        other,_,_=t.file_selection()
        self.topic_pages=[1,2,None]  # two proposed readings and an abstention
        job=t.full_collection(classModel='codex:fixture',classEffort='medium',
                              budgetCents=0,grantUntil='',autoReview=True,allowCodex=True)
        self.assertEqual((job['completion'],job['heldReviews'],job['waitingMerge'],job['failures']),
                         ('Finished with gaps',1,1,0))
        self.assertEqual(len(self.turns),6)
        self.assertIn('unrequested detail',self.instructions[0])
        self.assertNotIn('competing',L.encode(self.turns[1]))
        self.assertEqual(t.metadata(),old)
        self.assertEqual(L.get(t.db,'items',other)['step'],'merge')
        self.assertEqual(L.get(t.db,'items',t.ident)['step'],'done')
        held=runs.merge_queue.queue(t.db,job['id'],status='held')
        self.assertEqual([(r['item'],r['detail']) for r in held],[(t.ident,'The meeting dates conflict.')])
        self.assertEqual([r['item'] for r in runs.merge_queue.queue(t.db,job['id'])],[other])
        with closing(runs.database()) as control:
            self.assertIsNone(runs.recovery(control,job['id']))
            self.assertEqual(control.execute('SELECT count(*) FROM verification_jobs WHERE run=? AND item=?',
                                             (job['id'],t.ident)).fetchone()[0],1)
        # A different, unfinished file on the original run must not pull
        # the dispute into an unrelated saved-file follow-up.
        spec=dict(city=fixture.CITY,history='run:88',workflow='complete',lanes=['classify','process','store'],
                  sectional=True,completeArchive=True,undated=True,classModel='codex:fixture',classEffort='medium')
        self.assertEqual(t.manager.specs(t.db,dict(spec=spec))[0]['_items'],[other])
        t.http.request.assert_not_called()

    def test_uninspected_page(self):
        t=self.t
        old=t.legacy()
        self.open_pages=False
        run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            t.manager.tick(db)
            t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'finished')
            self.assertEqual(row['heldReviews'],1)
            self.assertIn('inspection notes',runs.merge_queue.queue(t.db,run,status='held')[0]['detail'])
        self.assertEqual(t.metadata(),old)
        self.assertEqual(runs.merge_queue.queue(t.db,run),[])

    def test_pause_and_resume(self):
        self.check_resume(False)

    def test_resume_pre_catalogue_change(self):
        self.check_resume(True)

    def test_resume_pre_scope_change(self):
        self.check_resume(False,pre_scope=True)

    def test_resume_saved_pre_compact_reader(self):
        self.check_resume(False,pre_compact=True)

    def check_resume(self,legacy,pre_scope=False,pre_compact=False):
        t=self.t
        self.interrupt_once=True
        t.legacy()
        run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            if pre_compact:
                previous=codex_review.document
                def old_contract(arc,item,total,fields,job,ask):
                    ask.compact=False
                    return previous(arc,item,total,fields,job,ask)
                with patch.object(codex_review,'document',side_effect=old_contract):
                    t.manager.tick(db)
                with db:
                    db.execute("UPDATE section_reviews SET receipt=json_remove(receipt,'$.compactPDF')")
            elif pre_scope:
                with patch.object(verification.model,'CATALOGUE_SCOPE',''):
                    t.manager.tick(db)
                with db:
                    db.execute("UPDATE section_reviews SET receipt=json_remove(receipt,'$.scopedReview')")
            elif legacy:
                with patch.object(codex_review,'RULES',codex_review.LEGACY_RULES):
                    t.manager.tick(db)
                with db:
                    db.execute("UPDATE section_reviews SET receipt=json_remove(receipt,'$.catalogueRules')")
            else:
                t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'paused',row)
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY))
            for _ in range(2):
                t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['completion'],'Awaiting review',row)
            self.assertEqual(len(self.turns),2)
            self.assertEqual(self.instructions[0],self.instructions[-1])
            self.assertEqual('unrequested detail' in self.instructions[-1],not pre_scope)
            self.assertEqual('catalogue date is the meeting date' in self.instructions[-1],not legacy)
            self.assertEqual(len(self.source_calls),4 if pre_compact else 0)
            self.assertEqual(runs.class_usage(db,run=run),(0,0,0,0))
        t.http.request.assert_not_called()

    def test_resume_dispatches_selected_classifier(self):
        t=self.t
        t.legacy()
        t.manager.models=[dict(name='fixture',efforts=['medium'])]
        with patch.object(codex_plan,'models',return_value=[dict(name='original',default=True,efforts=['medium'])]):
            run=t.manager.command(t.db,self.signed(t.file_selection()[2]))['id']
        with closing(runs.database()) as db:
            t.manager.command(t.db,dict(action='pause',id=run,city=fixture.CITY))
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['spec']['classModel'],'codex:original')
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY,allowCodex=True,
                modelSnapshot={str(run):row['updated']},modelChanges=dict(classModel=dict(name='fixture',effort='medium'))))
            t.manager.tick(db)
            self.assertEqual(len(self.turns),2)
            self.assertEqual(db.execute('SELECT model,status FROM verification_jobs WHERE run=?',(run,)).fetchone()[:],
                             ('codex:fixture','staged'))
        t.http.request.assert_not_called()

    def test_change_after_interruption_preserves_saved_reader(self):
        t=self.t
        t.legacy()
        self.interrupt_once=True
        spec=dict(city=fixture.CITY,lanes=['classify'],workflow='complete',undated=True,sectional=True,
                  completeArchive=True,classModel='codex',classEffort='medium',reviewBeforeMerge=True)
        run=t.manager.command(t.db,self.signed(dict(spec=spec)))['id']
        with closing(runs.database()) as db:
            t.manager.tick(db)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['status'],'paused',row)
            self.assertEqual(row['pinnedModel']['model'],'codex:fixture')
            t.manager.models=[dict(name='next',efforts=['low'])]
            t.manager.command(t.db,dict(action='resume',id=run,city=fixture.CITY,
                allowCodex=True,modelSnapshot={str(run):row['updated']},
                modelChanges=dict(classModel=dict(name='next',effort='low'))))
            t.manager.tick(db)
            self.assertEqual(len(self.turns),2)
            row=runs.activity(db,ident=run)['runs'][0]
            self.assertEqual(row['spec']['classModel'],'codex:next')
            self.assertEqual(db.execute('SELECT model,status FROM verification_jobs WHERE run=?',(run,)).fetchone()[:],
                             ('codex:fixture','staged'))
        t.http.request.assert_not_called()

    def test_batch_and_access(self):
        t=self.t
        spec=dict(city=fixture.CITY,lanes=['classify'],workflow='complete',undated=True,
                  classModel='codex',classEffort='medium',reviewBeforeMerge=True)
        args=self.signed(dict(spec=spec))
        self.account='apiKey'
        t.manager.command(t.db,dict(args,action='preview'))
        with self.assertRaisesRegex(ValueError,'Sign in'):
            t.manager.command(t.db,args)
        self.account='chatgpt'
        with self.assertRaisesRegex(ValueError,'allowance'):
            t.manager.command(t.db,dict(args,allowCodex=False))
        with self.assertRaisesRegex(ValueError,'unavailable'):
            t.manager.command(t.db,dict(args,spec=dict(spec,classModel='codex:unknown')))
        row=t.retry_one(args)
        self.assertEqual(row['completion'],'Awaiting review')
        self.assertEqual(len(self.turns),3)
        t.http.request.assert_not_called()

    def test_separate_queue(self):
        t=self.t
        t.args=dict(action='verify',model='codex:fixture',effort='medium',allowCodex=True,
                    items=t.args['items'],shareOriginals=True,allowStore=False,autoReview=True,reviewBeforeMerge=True)
        job=t.finish('staged')
        self.assertEqual((job['inputs'],job['outputs']),(210,36))
        self.assertEqual(t.manager.verifier.reserve,0)
        t.http.request.assert_not_called()
