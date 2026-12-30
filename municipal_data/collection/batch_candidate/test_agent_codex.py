"""Private App Server wire fixture. Never connect to Codex or the Responses API."""
from contextlib import contextmanager, closing
import json
import unittest
from unittest.mock import patch

import codex_plan
import ledger as L
import runs
from . import agent_check as check, collection_run as F, run_check as U


class OfflineCodex:
    def __init__(self,script):
        self.script=script
        self.calls=0
        self.turns=[]
        self.fail=None
        self.policy=check.G.source.POLICY

    @contextmanager
    def session(self,check_running,*,review=False):
        client=codex_plan.Client(None,check_running)
        thread='thread-'+str(self.calls)
        selected=None
        def call(method,params):
            nonlocal selected
            if method=='account/read':
                return dict(account=dict(type='apiKey' if self.fail=='auth' else 'chatgpt'))
            if method=='model/list':
                return dict(data=[dict(model=m,supportedReasoningEfforts=[dict(reasoningEffort=e)]) for m,e in
                                  [('gpt-6.2-sol','low'),('gpt-6.1-terra','low'),('gpt-6-luna','medium'),('gpt-6.3-astra','low')]])
            assert review
            if method=='thread/start':
                selected=params['model']
                assert params['serviceTier']=='default'
                assert not params['allowProviderModelFallback']
                assert params['sandbox']=='read-only' and params['approvalPolicy']=='never'
                assert params['config']['web_search']=='disabled' and 'dynamicTools' not in params
                return dict(thread=dict(id=thread),model=params['model'])
            assert method=='turn/start' and params['threadId']==thread
            # A preceding auto-approval can supply an eligible parent for the
            # next file. Assert the exact schema of the sealed original.
            expected=check.G.response_schema(self.policy)
            data=json.loads(params['input'][0]['text'])
            if self.policy==check.G.source.V5:
                # A focused date correction omits the publication. Identify
                # the only active fixture from the isolated controller.
                publication={} if data.get('date_only') else data['source']['publication']
                with closing(L.ledger('ro')) as local:
                    i,=local.execute('SELECT id FROM items WHERE url=?',(check.fixture_file(publication),)).fetchone()
                with closing(check.A.open_managed(i)) as worker:
                    packet=check.S.packet(worker,i)
                assert packet['agent_policy']==self.policy
                if not packet['meeting_index'] and not packet.get('meeting_candidates'):
                    expected=check.G.OPTIONAL_SIGNATURE_SCHEMA
            if self.policy==check.G.source.V5 and check.G.source.matched(packet):
                from . import workflow
                # Compare against the API question reconstructed at the same turn.
                with closing(check.A.open_managed(i)) as worker:
                    sid,=worker.execute("select section from requests where state='submitted'").fetchone()
                    question=check.G.message(worker,packet,sid,data['role'],False)
                    api=check.G.for_transport(packet,question,'standard')
                    assert [selected,params['effort']]==[api['model'],api['reasoning']['effort']]
                    expected=api['text']['format']['schema']
            else:
                assert (selected,params['effort'])==('gpt-6.2-sol','low')
            if (self.policy==check.G.source.V5 and check.G.source.catalogue(packet)
                    and not check.G.source.matched(packet)
                    and packet['review_format']>=8 and data['role']=='adjudicate'):
                from copy import deepcopy
                expected = deepcopy(expected)
                key = expected['properties']['findings']['items']['properties']['field']
                fields = {x.split('/')[0] for x in data['required']}
                key['enum'] = [x for x in key['enum'] if x in fields]
            if (self.policy==check.G.source.V5 and not check.G.source.matched(packet)
                    and packet.get('information_dates') and data['role'] in check.G.C.READS):
                expected=check.G.obj(**dict(expected['properties'],information_dates=check.G.information_dates.schema(packet)))
            assert params['outputSchema']==expected
            self.calls+=1
            if self.fail=='lost':
                raise TimeoutError('Lost turn')
            if self.fail=='pause' or self.fail=='pause second' and self.calls==2:
                L.cancelled.get().set()
            turn='turn-'+str(self.calls)
            assert all(c['detail']=='high' for c in params['input'] if c['type']=='image')
            content=[dict(type='input_text',text=c['text']) if c['type']=='text'
                     else dict(type='input_image',image_url=c['url']) for c in params['input']]
            data=json.loads(content[0]['text'])
            self.turns.append('screen' if data.get('scope_check') else data['role'])
            body=dict(input=[dict(content=content)],model=selected,instructions='',
                      text=dict(format=dict(schema=params['outputSchema'])),reasoning={},
                      max_output_tokens=8192,store=False,prompt_cache_options={})
            if self.fail=='malformed':
                text='{'
            else:
                result,_=self.script.reply(thread,turn,body,'standard')
                text=result['output'][0]['content'][0]['text']
                # Replay fixtures must emit the schema of the interrupted reader.
                if self.policy not in check.G.source.DATE_POLICIES:
                    reply=json.loads(text)
                    if self.policy==check.G.source.V3:
                        del reply['date_observations']
                    else:
                        for obs in reply['date_observations']:
                            obs.pop('normalized',None)
                    text=L.encode(reply)
            def event(method,**fields):
                client.pending.append(dict(method=method,params=dict(threadId=thread,turnId=turn,**fields)))
            if self.fail in ('turn','usageLimitExceeded'):
                event('turn/completed',turn=dict(id=turn,status='failed',error=dict(codexErrorInfo=self.fail)))
                return dict(turn=dict(id=turn))
            event('item/completed',item=dict(type='agentMessage',text=text))
            if self.fail!='usage':
                event('thread/tokenUsage/updated',tokenUsage=dict(total=dict(inputTokens=1000,cachedInputTokens=100,outputTokens=300)))
            event('turn/completed',turn=dict(id=turn,status='completed'))
            return dict(turn=dict(id=turn))
        client.call=call
        yield client,'/offline'


def start():
    spec=dict(city='Ashdod',lanes=['process','classify','register','file','store'],
              fieldReview=True,agentReview=True,reviewBeforeMerge=True,completeArchive=True,sectional=True,
              classModel='codex:gpt-6.2-sol',classEffort='low',workflow='complete',
              start=2020,end=2027,undated=True,requireYear=False)
    return dict(action='start',spec=spec,allowCodex=True,shareOriginals=True,allowStore=False)


def drive(db,control,script,ui):
    client=OfflineCodex(script)
    launches=[]
    with (patch.object(codex_plan,'session',client.session),
          patch.object(F,'Provider',side_effect=AssertionError('No API client'))):
        if ui:
            if ui==390:
                manager=runs.Manager(supervised_agent=True)
                try:
                    manager.command(db,dict(action='start',spec=dict(city='Ashdod',lanes=['register','file'],
                                            workflow='complete',start=2020,end=2027,undated=True)))
                    for _ in range(20):
                        if not manager.tick(control):
                            break
                finally:
                    manager.shutdown()
            with U.D.serve(db,None,supervised_agent=True) as (_,url):
                launches.append(U.browser(url,ui,'supervised-saved' if ui==390 else 'supervised-codex'))
        else:
            manager=runs.Manager(supervised_agent=True)
            try:
                manager.command(db,start())
                for _ in range(30):
                    if not manager.tick(control):
                        break
            finally:
                manager.shutdown()
    job=next(j for j in runs.activity(control)['runs'] if j['spec'].get('agentReview'))
    assert job['status']=='finished', job['message']
    assert job['agentTokens']==dict(inputs=client.calls*1000,outputs=client.calls*300)
    assert not job['needsKey'] and runs.batch_budget(control,job['batch']) is None
    items=[dict(r) for r in db.execute("SELECT * FROM items WHERE city='Ashdod' ORDER BY url")]
    assert [v['step'] for v in items]==['review_failed','merge','merge','merge','merge','merge']
    return items,[],launches


class SignedIntegration(unittest.TestCase):
    def test_approval_and_downstream(self):
        result=check.integration(drive_run=drive)
        self.assertEqual(len(result['stored']),4)
        self.assertTrue(all(v['mode']=='codex' and v['cost'] is None for v in result['receipts'].values()))
        self.assertTrue(all(not v['spent'] and not v['held'] for v in result['simulated_billing']))


class SignedAgent(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(F.os.environ,OPENAI_API_KEY='',OPENAI_API_KEY2=''))
        self.enterContext(patch.object(F.classification_keys,'_saved',
            {'OPENAI_API_KEY2':(F.classification_keys.ORDER.stat().st_mtime_ns,None)}))
        self.db,self.arc,*_=self.enterContext(U.fixture())
        self.control=self.enterContext(closing(runs.database()))
        self.client=OfflineCodex(check.Script())
        self.enterContext(patch.object(codex_plan,'session',self.client.session))
        self.enterContext(patch.object(check.intake,'fetch',check.fetch))
        self.enterContext(patch.object(F.transport.API,'call',side_effect=AssertionError('Network disabled')))
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)

    def test_external_only_shortlisted_documents(self):
        self.external_collection('agency.test')

    def test_external_government_review(self):
        self.external_collection('example.gov.il')

    def test_government_apex(self):
        for host in ('gov.il','www.gov.il','dept.example.gov.il'):
            self.assertTrue(L.government_host(L.domain('https://'+host)))
        for host in ('notgov.il','gov.il.example','.gov.il','x..gov.il','-x.gov.il',None):
            self.assertFalse(L.government_host(host))
        self.external_collection('www.gov.il')

    def test_saved_government_apex(self):
        with patch.object(L,'government_host',return_value=False):
            item=self.external_collection('www.gov.il',legacy=True)
        before=list(self.client.turns)
        row=L.get(self.db,'items',item)
        self.assertEqual(row['stage'],'held')
        F.reassess(self.control,self.db,dict(item=item,revision=row['revision'],confirm=True))
        self.assertEqual(L.get(self.db,'items',item)['step'],'merge')
        self.assertEqual(self.client.turns,before)

    def external_collection(self,host,legacy=False):
        web=runs.web_discovery
        reading=check.T.reading
        self.enterContext(patch.object(check.T,'reading',side_effect=lambda **kw:reading(relationship='external_context',**kw)))
        self.manager.models=[dict(name='fixture',efforts=['low'])]
        args=start()
        args['spec'].update(lanes=['file','process','classify'],outsideWeb=True,webProvider='brave',
                            model='fixture',provider='codex',effort='low',mode='new')
        args.update(allowSearch='brave')
        args['spec']['catalogueModel']='gpt-6.2-sol'
        with self.db:
            self.db.execute("update authorities set he='Ashdod' where city='Ashdod'")
        hits=[dict(url='https://'+host+'/'+name,title='Ashdod') for name in ('f.pdf','b.pdf','error.pdf')]
        self.enterContext(patch.object(web,'key',return_value='fixture'))
        search=self.enterContext(patch.object(web,'search',return_value=hits))
        screen=self.enterContext(patch.object(web,'screen',return_value=dict(choices=[
            dict(id=i,reason='Municipal report') for i in (1,3)],added=2)))
        def fetch(row,hosts):
            if row['url']==hits[2]['url']:
                return b'<html>error</html>',dict(final_url=row['url'],request_url=row['url'],
                                      http_status=200,authentication='none',media='text/html')
            return check.fetch(row,hosts)
        calls=self.enterContext(patch.object(check.intake,'fetch',side_effect=fetch))
        ident=self.manager.command(self.db,args)['id']
        self.manager.tick(self.control)
        self.manager.tick(self.control)
        calls.assert_not_called()
        for action in ('pause','resume'):
            self.manager.command(self.db,dict(action=action,id=ident,city='Ashdod'))
        for _ in range(24):
            if not self.manager.tick(self.control):
                break
        job=runs.activity(self.control,ident=ident)['runs'][0]
        steps=[tuple(r) for r in self.control.execute('select lane,status,substr(detail,1,160) from steps where run=?',(ident,))]
        self.assertEqual(job['status'],'finished',(job['message'],steps))
        self.assertEqual([c.args[0]['url'] for c in calls.call_args_list],[hits[0]['url'],hits[2]['url']],steps)
        self.assertEqual(job['counts'].get('classify'),1,steps)
        self.assertIn('initial',self.client.turns)
        self.assertIn('independent',self.client.turns)
        item,=self.control.execute('SELECT item FROM field_work WHERE run=?',(ident,)).fetchone()
        with closing(check.A.open_managed(item)) as worker:
            packet=check.S.packet(worker,item)
            self.assertEqual(packet['bound']['external_publication']['review_only'],legacy or host=='agency.test')
            self.assertIsNone(packet['bound']['published'])
            if host=='agency.test':
                self.assertIn('Publisher verification',L.get(self.db,'items',item)['detail'])
        self.assertEqual(job['failures'],1)
        self.assertFalse(self.db.execute("select 1 from sources where origin='external_shortlist' and status='ready'").fetchone())
        search.assert_called_once()
        screen.assert_called_once()
        return item

    def scan_run(self, mode, *, budget=100, lost=False, api=False, failed_page=False):
        import local_ocr as O
        import test_local_ocr as local
        import test_paid_ocr as paid
        provider=paid.Provider()
        provider.lost=lost
        readings=[]
        seen=[]
        @contextmanager
        def recognizer(check,**kwargs):
            def read(page):
                readings.append(page.number+1)
                if failed_page and page.number==0:
                    raise ValueError('Detector failed')
                result=local.rendered(page,'incorrect')
                result['lines'][0]['box']=[50,20,500,140]
                return result
            yield read
        self.enterContext(patch.object(O,'installed',return_value=True))
        self.enterContext(patch.object(O,'recognizer',recognizer))
        self.enterContext(patch.object(F.transport,'API',return_value=provider))
        reply=self.client.script.reply
        def inspect(job,rid,body,transport):
            data=check.request_data(body)
            response,request=reply(job,rid,body,transport)
            if data['source']['publication']['file'].endswith('c.pdf'):
                seen.append(data)
                if mode!='local' and data['role']!='adjudicate' and not data.get('scope_check') and not data['draft']:
                    response['output'][0]['content'][0]['text']=L.encode(dict(check.T.submit(inspect=['ocr:1']),information_dates=[]))
            else:
                self.assertNotIn('scan_hints',data)
            return response,request
        self.client.script.reply=inspect
        args=start()
        args['spec'].update(scanOcr=True,ocrMode=mode)
        if api:
            args['spec']['classModel']='gpt-6.2-sol'
            self.enterContext(patch.object(F.Provider,'count',return_value=1000))
            self.enterContext(patch.object(F.Provider,'create_response',side_effect=inspect))
        if mode!='local':
            args['spec'].update(paidOcr=True,grantUntil=paid.UNTIL,budgetCents=budget)
            args.update(allowPaidOcr=True,apiKey=paid.KEY,allowAPI=True,availableCents=1000)
        self.manager.command(self.db,args)
        for _ in range(35):
            if not self.manager.tick(self.control):
                break
        status=runs.activity(self.control)['runs'][0]
        self.assertEqual(status['status'],'finished',status['message'])
        item=self.db.execute("SELECT * FROM items WHERE city='Ashdod' AND url LIKE '%c.pdf'").fetchone()
        self.assertEqual(item['step'],'merge',str(tuple(self.control.execute(
            'select status,message from field_work where item=?',(item['id'],)).fetchone())))
        self.assertEqual(sorted(readings),list(range(1,8)))
        if failed_page:
            self.assertIn('unavailable',seen[0]['scan_hints']['p1.image'])
        else:
            self.assertEqual(seen[0]['scan_hints']['p1.image']['text'],'incorrect')
        return item['id'],seen,provider

    def test_scan_hints_before_review_and_targeted_replay(self):
        import local_ocr as O
        i,seen,provider=self.scan_run('targeted')
        checked=[x for x in seen if x.get('results',{}).get('scan_check')]
        self.assertEqual([x['role'] for x in checked],['initial','independent'])
        self.assertTrue(all(x['scan_hints']['p1.image']['text']=='5000' for x in checked))
        self.assertEqual(len(provider.requests),2)
        self.assertEqual([tuple(r) for r in self.control.execute(
            'SELECT page,count(*),sum(held) FROM scan_calls GROUP BY page')],[(1,2,0)])
        self.assertEqual(O.status(self.db,dict(item=i,q='5000'))['hits'],[1])
        # Recreate the controller and remove the mutable cache before approval.
        self.manager.shutdown()
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        O.database().unlink()
        request=dict(action='mergeDecision',**check.H.selection(self.db,i))
        self.assertTrue(self.manager.command(self.db,request)['ok'])
        self.assertEqual(len(provider.requests),2)
        doc=L.get(self.db,'items',i)['doc']
        self.assertEqual(check.H.archive_row(self.arc,doc)['text_pages'],0)

    def test_full_ocr_with_api_classifier_after_local_failure(self):
        _,seen,provider=self.scan_run('full',api=True,failed_page=True)
        checks=[x['scan_hints']['p1.image'] for x in seen if x.get('results',{}).get('scan_check')]
        self.assertEqual([v['text'] for v in checks],['Library hours']*2)
        self.assertEqual([tuple(r) for r in self.control.execute(
            'SELECT page,count(*),sum(held) FROM scan_calls GROUP BY page ORDER BY page')],
            [(n,2,0) for n in range(1,8)])
        self.assertEqual(len(provider.requests),14)

    def test_local_scan_no_paid_fallback(self):
        _,_,provider=self.scan_run('local')
        self.assertEqual(provider.counts,0)

    def test_ocr_budget_exhaustion_does_not_stop_readers(self):
        _,seen,provider=self.scan_run('targeted',budget=1)
        self.assertFalse(provider.requests)
        self.assertTrue(any('unavailable' in x.get('scan_hints',{}).get('p1.image',{}) for x in seen))

    def test_lost_ocr_receipt_keeps_reservation_without_repeat(self):
        _,_,provider=self.scan_run('targeted',lost=True)
        self.assertEqual(len(provider.requests),1)
        self.assertGreater(self.control.execute('SELECT sum(held) FROM scan_calls').fetchone()[0],0)

    def legacy_files(self):
        self.manager.command(self.db,dict(action='start',spec=dict(city='Ashdod',lanes=['register','file'],
                                          workflow='complete',start=2020,end=2027,undated=True)))
        for _ in range(20):
            if not self.manager.tick(self.control):
                break
        ids={r['url'][-5]:r['id'] for r in self.db.execute("SELECT id,url FROM items WHERE city='Ashdod'")}
        self.assertEqual(set(ids),set('abcdef'))
        with self.db,self.arc:
            for key in 'abcd':
                item=L.get(self.db,'items',ids[key])
                did='historical-'+key
                text='' if key=='b' else 'Preserve my previous text'
                meta=dict(publisher_title='Keep this original title',existing='untouched')
                if key=='a':
                    meta.update(document_type='minutes',source_topics=['existing'],catalog_date='2025-01-01')
                if key=='c':
                    meta['catalog_date']='2016-05-01'
                if key=='d':
                    meta.update(document_type='budget',catalog_date='2025')
                path=L.corpus.store_file(L.original(item),'Ashdod',meta,item['sha'],'.pdf')
                L.corpus.index_document(self.arc,did,path,'Ashdod',item['sha'],meta,
                        reviewed_extraction=([(1,text)],{'extraction_complete':True}))
                self.arc.execute('INSERT INTO source_urls VALUES(?,?,?)',(item['url'],did,'{}'))
                L.change(self.db,item['id'],'stored','done' if text else 'recover','Existing archive',doc=did,extraction=None)
        return ids

    def test_historical_database_without_discovery(self):
        ids=self.legacy_files()
        body=start()
        body['spec'].update(lanes=['process','classify'],finishSaved=True,requireYear=True)
        with patch.object(check.intake,'fetch',side_effect=AssertionError('No network for saved files')):
            preview=self.manager.command(self.db,dict(body,action='preview'))
            self.assertEqual(preview['archiveUpdates'],2)
            self.assertEqual(preview['counts']['process'],0)
            self.assertEqual(preview['archiveScope'],'enrich')
            self.manager.command(self.db,body)
            for _ in range(25):
                if not self.manager.tick(self.control):
                    break
        for k in 'bd':
            self.assertEqual(L.get(self.db,'items',ids[k])['step'],'merge')

    def test_failed_enrichment_keeps_the_original_and_only_counts_as_failed(self):
        ids=self.legacy_files()
        body=start()
        body['spec'].update(lanes=['process','classify'],finishSaved=True,requireYear=True)
        self.client.fail='malformed'
        job=self.manager.command(self.db,body)['id']
        for _ in range(25):
            if not self.manager.tick(self.control):
                break
        work=dict(self.control.execute('SELECT item,status FROM field_work WHERE run=?',(job,)))
        self.assertEqual(work,{ids[k]:'failed' for k in 'bd'})
        self.assertFalse(runs.merge_queue.held_rows(self.db,self.control,self.arc))
        for i in work:
            self.assertEqual(L.get(self.db,'items',i)['stage'],'stored')
        result=next(j for j in runs.activity(self.control)['runs'] if j['id']==job)
        self.assertEqual((result['fieldCounts']['held'],result['fieldCounts']['failed']),(0,2))

    def test_matching_archive_and_new_files(self):
        ids=self.legacy_files()
        # The alternative Verified fields workflow must also be able to seal an
        # archive packet when an original already has text but no saved extraction.
        packet=check.S.source_packet(ids['d'],'verify',selective=True)
        self.assertTrue(check.S.current_contract(packet))
        self.assertTrue(packet['proof_needed'])
        self.assertEqual(packet['bound']['archive'],'historical-d')
        body=start()
        preview=lambda: self.manager.command(self.db,dict(body,action='preview'))
        self.assertEqual(preview()['archiveUpdates'],0)
        body['spec']['finishSaved']=True
        self.assertEqual(preview()['archiveUpdates'],0)
        self.assertEqual(preview()['archiveScope'],'new')
        self.manager.command(self.db,body)
        with patch.object(check.intake,'fetch',side_effect=AssertionError('No repeat fetch')):
            for _ in range(25):
                if not self.manager.tick(self.control):
                    break
        new_run = runs.activity(self.control)['runs'][0]
        self.assertEqual(new_run['status'],'finished')
        self.assertEqual({r[0] for r in self.control.execute('SELECT item FROM field_work')},{ids['e'],ids['f']})
        body['spec'].update(lanes=['process','classify'])
        self.assertEqual(preview()['archiveScope'],'enrich')
        self.assertEqual(preview()['archiveUpdates'],2)
        self.manager.command(self.db,body)
        with patch.object(check.intake,'fetch',side_effect=AssertionError('No repeat fetch')):
            for _ in range(25):
                if not self.manager.tick(self.control):
                    break
        status=runs.activity(self.control)['runs'][0]
        self.assertEqual(status['status'],'finished',status['message'])
        self.assertNotEqual(status['batch'],new_run['batch'])
        self.assertEqual({r[0] for r in self.control.execute('SELECT item FROM field_work WHERE run=?',(status['id'],))},
                         {ids['b'],ids['d']})
        self.assertEqual(set(r[0] for r in self.control.execute('SELECT item FROM field_work')),
                         {ids[k] for k in 'bdef'})
        for k in 'bdef':
            item=L.get(self.db,'items',ids[k])
            self.assertEqual(item['step'],'merge',item['detail']+str(tuple(self.control.execute(
                'select status,message from field_work where item=?',(ids[k],)).fetchone())))
        for k in 'bd':
            i=ids[k]
            before=check.H.archive_row(self.arc,'historical-'+k)
            detail=check.H.Q.detail(self.db,i)
            self.assertFalse(detail['archiveComparison'].get('stale'))
            self.assertEqual(detail['proposal']['changes'],['topics'] if k=='d' else ['role','date','topics','text'])
            request=dict(action='mergeDecision',**check.H.selection(self.db,i))
            if k=='d':
                with self.arc:
                    self.arc.execute("UPDATE documents SET metadata_json='{}' WHERE id=?",(before['id'],))
                with self.assertRaises(ValueError):
                    self.manager.command(self.db,request)
                with self.arc:
                    self.arc.execute("UPDATE documents SET metadata_json=? WHERE id=?",(before['metadata_json'],before['id']))
            else:
                # Simulate a ledger interruption after the independent archive commit.
                change=L.change
                def interrupt(db,ident,stage,step,*args,**kw):
                    if ident==i and step=='done':
                        raise RuntimeError('Ledger interruption')
                    return change(db,ident,stage,step,*args,**kw)
                with patch.object(L,'change',interrupt):
                    self.assertTrue(self.manager.command(self.db,request)['awaitingStorage'])
                self.assertEqual(L.get(self.db,'items',i)['step'],check.A.STORING)
                self.assertEqual(check.H.archive_row(self.arc,before['id'])['text_pages'],1)
            result=self.manager.command(self.db,request)
            self.assertTrue(result['ok'],result)
            self.assertTrue(self.manager.command(self.db,request)['already_complete'])
            after=check.H.archive_row(self.arc,'historical-'+k)
            meta=json.loads(after['metadata_json'])
            self.assertEqual(meta['existing'],'untouched')
            self.assertEqual(meta['publisher_title'],'Keep this original title')
            self.assertTrue(meta['source_topics'])
            self.assertEqual(after['source_path'],before['source_path'])
            self.assertEqual(after['sha256'],before['sha256'])
            self.assertEqual(after['text_pages'],1)
            if k=='d':
                self.assertEqual(dict(before,metadata_json=after['metadata_json']),after)
                self.assertEqual(meta['source_topics'],['finance.budget'])
        self.assertEqual(preview()['archiveUpdates'],0)
        self.assertEqual(runs.activity(self.control)['runs'][0]['fieldCounts']['stored'],2)

    def test_automatic_archive_update_via_api_and_history(self):
        ids=self.legacy_files()
        body=start()
        body.pop('allowCodex')
        body.update(apiKey='sk-'+'offline'*4,allowAPI=True,availableCents=1000,authorizeArchive='verified')
        spec=body['spec']
        spec.update(classModel='gpt-6.2-sol',grantUntil='2099-01-01',budgetCents=500,
                    history='run:1',archiveOnly=True,lanes=['process','classify','store'],archiveMode='verified',exclude=['scholarship','tender'])
        spec.pop('requireYear')
        # Historical work uses only the original run's matching files.
        with self.db:
            self.db.execute("UPDATE items SET years='[2019]' WHERE id IN (?,?,?)",(ids['b'],ids['e'],ids['f']))
        with self.arc:
            self.arc.execute("UPDATE documents SET metadata_json='{}' WHERE id='historical-a'")
        before=check.H.archive_row(self.arc,'historical-a')
        preview=self.manager.command(self.db,dict(body,action='preview'))
        self.assertEqual(preview['archiveUpdates'],2)
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply),
              patch.object(check.intake,'fetch',side_effect=AssertionError('No fetch'))):
            self.manager.command(self.db,body)
            for _ in range(12):
                if not self.manager.tick(self.control):
                    break
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(job['fieldCounts']['stored'],1,job['fieldCounts'])
        self.assertEqual(self.client.calls,0)
        self.assertEqual(dict(self.control.execute("SELECT item,status FROM field_work")),
                         {ids['a']:'held',ids['d']:'staged'})
        self.assertEqual(check.H.archive_row(self.arc,'historical-a'),before)
        self.assertEqual([r['item'] for r in check.H.Q.queue(self.db,job['id'],control=self.control,status='held')],
                         [ids['a']])
        meta=json.loads(check.H.archive_row(self.arc,'historical-d')['metadata_json'])
        self.assertEqual(meta['source_topics'],['finance.budget'])
        self.assertEqual(meta['collection_field_completion']['approval']['method'],'automatic')

    def test_exclusive_continuation_after_historical_loop(self):
        # A previous policy stopped on a repeated independent inspection.
        original=self.client.script.reply
        def loop(job,rid,body,mode):
            data=check.request_data(body)
            if data['role']=='independent' and data['source']['publication']['file'].endswith('d.pdf'):
                reply,_=original(job,rid,body,mode)
                reply['output'][0]['content'][0]['text']=L.encode(check.T.submit(inspect=['p1.image']))
                return reply,_
            return original(job,rid,body,mode)
        self.manager.command(self.db,start())
        with self.control:
            self.control.execute("UPDATE runs SET spec=json_set(spec,'$.agentPolicy',?)",(check.G.source.V44,))
        self.client.policy=check.G.source.V44
        with patch.object(self.client.script,'reply',loop):
            for _ in range(25):
                self.manager.tick(self.control)
                record=self.control.execute("select item,calls from field_work where status='held' and message like '%Repeated inspection%'").fetchone()
                if record:break
        self.assertIsNotNone(record)
        i,count=record
        from reader import review_page
        page=review_page(self.db,dict(item=i,page=1,revision=L.get(self.db,'items',i)['revision']))
        self.assertTrue(page['image'].startswith('/9j/'))
        action=dict(action='recoverAgent',item=i,confirm=True,revision=L.get(self.db,'items',i)['revision'],run=1)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,action)
        with self.control:
            self.control.execute("UPDATE runs SET status='paused'")
        before=self.client.calls
        self.manager.command(self.db,action)
        self.assertEqual(self.client.calls,before)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,action)
        self.manager.shutdown()
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        def finish(job,rid,body,mode):
            data=check.request_data(body)
            if data['role']=='independent':
                self.assertIn('repeated',data['correction'])
                data['correction']=None
                body['input'][0]['content'][0]['text']=L.encode(data)
            return original(job,rid,body,mode)
        with patch.object(self.client.script,'reply',finish):
            self.manager.tick(self.control)
        rec=self.control.execute("select status,message,calls from field_work where item=?",(i,)).fetchone()
        self.assertEqual(rec['status'],'staged',dict(rec))
        self.assertEqual(rec['calls'],count+2)
        self.assertEqual(L.get(self.db,'items',i)['step'],'merge')
        prop=F.A.queue.detail(self.db,i)
        self.manager.command(self.db,dict(action='mergeDecision',decision='merge',item=i,
                             revision=prop['revision'],signature=prop['signature'],allowStore=True))
        self.assertEqual(L.get(self.db,'items',i)['step'],'done')

    def legacy_date_screen(self):
        # Exercise the receipt format already in interrupted full-review runs.
        prepare=check.G.source.prepare
        def previous(*args,**kwargs):
            packet=prepare(*args,**kwargs)
            packet.pop('focused_review',None)
            packet.pop('information_dates',None)
            packet.pop('date_review',None)
            packet.pop('workspace_version',None)
            packet.pop('critical_review',None)
            return packet
        self.enterContext(patch.object(check.G.source,'prepare',previous))

    def test_legacy_scope_skip_and_run_costs(self):
        self.legacy_date_screen()
        original=self.client.script.reply
        def old(job,rid,body,mode):
            data=check.request_data(body)
            result,key=original(job,rid,body,mode)
            if data['source']['publication']['file'].endswith('c.pdf'):
                T=check.T
                self.assertTrue(data['scope_check'])
                self.assertNotIn('selected_years',data)
                date=dict(function='meeting',printed='10.03.2019',normalized='2019-03-10',refs=[T.IMAGE],
                          weekday='none',century=False,reason='Meeting date')
                answer=T.submit(T.row('title','Council meeting'),T.row('issuer','Council'),
                    T.row('role','council_minutes'),T.row('date','meeting:2019-03-10',printed='10.03.2019'),
                    dates=[date])
                result['output'][0]['content'][0]['text']=L.encode(answer)
            return result,key
        self.manager.command(self.db,start())
        with self.control:
            self.control.execute("UPDATE runs SET spec=json_set(spec,'$._agentStop',1)")
        with patch.object(self.client.script,'reply',old):
            j=self.run_to_pause()
        self.assertEqual(j['fieldCounts']['skipped'],1,j['message'])
        self.assertEqual(j['fieldCounts']['held'],0)
        self.assertEqual(self.client.calls,2)
        self.assertEqual(j['charges']['total']['creditUnits'],2*(900*5000+100*250+300*25000))
        self.assertEqual(j['charges']['reserved'],0)
        self.assertEqual(j['charges']['documents'][0]['state'],'skipped')
        self.assertEqual(j['charges']['total']['equivalent'],2*(900*2000+100*100+300*10000))
        self.assertEqual(runs.run_costs.reported(self.control)['equivalent'],j['charges']['total']['equivalent'])
        from reader import review_page,original_bytes
        row,=F.A.queue.queue(self.db,1,status='skipped',control=self.control)
        self.assertIn('2019',row['reason'])
        q=dict(item=row['item'],revision=row['revision'],page=1)
        preview=review_page(self.db,q)
        self.assertGreaterEqual(preview['pages'],1)
        self.assertTrue(preview['image'].startswith('/9j/'))
        with self.assertRaises(ValueError):
            original_bytes(self.db,{'item':row['item']})
        with self.assertRaisesRegex(ValueError,'Review changed'):
            review_page(self.db,dict(q,revision=q['revision']+1))
        with self.assertRaisesRegex(ValueError,'Invalid page'):
            review_page(self.db,dict(q,page=preview['pages']+1))
        self.assertEqual(self.client.calls,2)
        for status,n in [('held',0),('skipped',1),('pending',0)]:
            self.assertEqual(len(F.A.queue.queue(self.db,1,status=status,control=self.control)),n)

    def test_legacy_collection_excludes_complete_undated_page_before_topics(self):
        self.legacy_date_screen()
        body=start()
        del body['spec']['requireYear']
        body['spec']['topics']=['Scholarship']
        body['spec']['broad']=True
        original=self.client.script.reply
        def absent(job,rid,body,mode):
            data=check.request_data(body)
            self.assertTrue(data['source']['publication']['file'].endswith('f.pdf'))
            self.assertIn('selected_years',data)
            result,key=original(job,rid,body,mode)
            T=check.T
            answer=T.submit(T.row('title','Scholarship rules'),T.row('issuer','Ashdod'),
                            T.row('role','other'),T.row('date','',status='absent',reason='No issue date'),
                            inspect=['scope.undated'])
            result['output'][0]['content'][0]['text']=L.encode(answer)
            return result,key
        self.manager.command(self.db,body)
        with patch.object(self.client.script,'reply',absent):
            for _ in range(10):
                if not self.manager.tick(self.control):break
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(self.client.calls,2)
        self.assertEqual(job['fieldCounts']['skipped'],1)
        skipped=F.A.queue.queue(self.db,1,status='skipped',control=self.control)
        self.assertIn('No verified year',skipped[0]['reason'])

    def test_strict_year_after_resume_protects_automatic_context_storage(self):
        body=start()
        body['spec'].update(archiveMode='eligible',mode='due')
        self.manager.command(self.db,dict(body,authorizeArchive='eligible'))
        self.manager.command(self.db,dict(action='pause',id=1,city='Ashdod'))
        job=runs.activity(self.control)['runs'][0]
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod',collectionFilters={
            '1':dict(mode='new',requireYear=True,updated=job['updated'])}))
        for _ in range(30):
            if not self.manager.tick(self.control):break
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(job['fieldCounts']['stored'],4)
        self.assertEqual(job['fieldCounts']['skipped'],1)
        item=self.db.execute("SELECT doc,detail FROM items WHERE url LIKE '%f.pdf' AND city='Ashdod'").fetchone()
        self.assertIsNone(item['doc'])
        self.assertIn('No verified document year',item['detail'])

    def test_bidder_confirmation_is_a_separate_run_scoped_choice(self):
        args=self.hybrid(500)
        args['spec']['catalogueModel']='gpt-6.2-sol'
        for invalid in (1,'yes',None):
            with self.assertRaisesRegex(ValueError,'non-bidder'):
                self.manager.command(self.db,dict(args,confirmNonBidder=invalid))
        with self.assertRaisesRegex(ValueError,'Unknown collection setting'):
            self.manager.command(self.db,dict(args,spec=dict(args['spec'],_nonBidder=True)))
        for edit in (dict(catalogueModel='gpt-6.1-terra'),
                     dict(finishSaved=True,lanes=['process','classify'])):
            with self.assertRaisesRegex(ValueError,'non-bidder'):
                self.manager.command(self.db,dict(args,spec=dict(args['spec'],**edit),confirmNonBidder=True))
        auto=dict(args['spec'],archiveMode='eligible')
        with self.assertRaisesRegex(ValueError,'automatic archiv'):
            self.manager.command(self.db,dict(args,spec=auto,confirmNonBidder=True))
        self.manager.command(self.db,dict(args,confirmNonBidder=True))
        spec=json.loads(self.control.execute('select spec from runs').fetchone()[0])
        self.assertIs(spec['_nonBidder'],True)
        self.assertNotIn('_archiveConsent',spec)
        self.assertEqual(self.client.calls,0)

    def test_automatic_approval_modes_and_audit(self):
        body=start()
        body['spec']['archiveMode']='verified'
        for grant in (None,'eligible'):
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(body,authorizeArchive=grant))
        self.manager.command(self.db,dict(body,authorizeArchive='verified'))
        for _ in range(30):
            if not self.manager.tick(self.control):break
        job=runs.activity(self.control)['runs'][0]
        counts=job['fieldCounts']
        self.assertEqual((counts['stored'],counts['approval'],counts['held']),(4,1,1))
        for row in self.db.execute("SELECT receipt FROM items WHERE city='Ashdod' AND step='done'"):
            audit=json.loads(row[0])['approval']
            self.assertEqual((audit['run'],audit['method'],audit['policy']),(1,'automatic','verified'))
        self.assertEqual(self.db.execute("SELECT step FROM items WHERE url LIKE '%f.pdf' and city='Ashdod'").fetchone()[0],'merge')

    def hybrid(self,budget=10):
        import test_paid_ocr as paid
        args=start()
        args['spec'].update(codexFallback=True,classModel='gpt-6.2-sol',grantUntil=paid.UNTIL,
                            budgetCents=budget)
        args.update(apiKey=paid.KEY,allowAPI=True,availableCents=1000)
        return args

    def test_rotate_before_signed(self):
        args=self.hybrid(500)
        first='sk-'+'first'*6
        self.manager.command(self.db,args)
        seen=[]
        def reply(api,*params):
            seen.append(api._key)
            if api._key==first:
                raise F.transport.RemoteError(429,'credit_balance_exhausted','req_fixture')
            return self.client.script.reply(*params)
        with (patch.dict(F.os.environ,OPENAI_API_KEY2=first),
              patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',reply)):
            for _ in range(20):
                self.manager.tick(self.control)
                if seen:
                    break
        row=self.control.execute('SELECT * FROM field_work').fetchone()
        self.assertEqual(row['status'],'staged',row['message'])
        self.assertEqual(seen,[first]+[args['apiKey']]*(len(seen)-1))
        self.assertGreater(len(seen),1)
        self.assertEqual(self.client.calls,0)
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(w.execute('SELECT count(*) FROM retries WHERE cost=0').fetchone()[0],1)
            check.A.worker_result.completed(w,row['item'])

    def test_all_keys_exhausted_before_signed(self):
        args=self.hybrid(500)
        first='sk-'+'first'*6
        self.manager.command(self.db,args)
        seen=[]
        def reject(api,*params):
            seen.append(api._key)
            raise F.transport.RemoteError(429,'credit_balance_exhausted','req_fixture')
        with (patch.dict(F.os.environ,OPENAI_API_KEY2=first),
              patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',reject)):
            for _ in range(20):
                self.manager.tick(self.control)
                if seen:
                    break
        self.assertEqual(seen,[first,args['apiKey']])
        self.assertIsNone(F.classification_keys.available(seen))
        self.assertGreater(self.client.calls,0)
        row=self.control.execute('SELECT * FROM field_work').fetchone()
        self.assertEqual((row['status'],row['spent'],row['held']),('staged',0,0),row['message'])
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(w.execute('SELECT count(*) FROM retries WHERE cost=0').fetchone()[0],2)
            check.A.worker_result.completed(w,row['item'])

    def test_refusal_survives_clock_and_reload(self):
        import importlib
        keys=F.classification_keys
        first,second='fixture-one','fixture-two'
        keys.exhausted(first)
        with patch('time.monotonic',return_value=10**12):
            self.assertEqual(keys.available([first,second]),second)
        keys.exhausted(second)
        importlib.reload(keys)
        self.assertIsNone(keys.available([first,second]))
        self.assertEqual(keys.available([first,'replacement']),'replacement')

    def test_key_order_count_and_rate_limit(self):
        key=self.hybrid()['apiKey']
        first='sk-'+'first'*6
        with patch.dict(F.os.environ,OPENAI_API_KEY2=first,OPENAI_API_KEY=key):
            keys=F.classification_keys.keys(key)
        self.assertEqual(keys,[first,key])
        api=F.Provider(first,'2099-01-01')
        api.remaining=keys
        for error in (F.transport.RemoteError(429,'rate_limit_exceeded'),OSError('timeout')):
            with patch.object(F.transport.API,'count',side_effect=error),self.assertRaises(type(error)):
                api.count({})
            self.assertEqual(api._key,first)
        with patch.object(F.transport.API,'count',side_effect=[F.transport.RemoteError(401,'invalid_api_key'),80]):
            self.assertEqual(api.count({}),80)
            self.assertEqual(api._key,key)
        with patch.dict(F.os.environ,OPENAI_API_KEY2=key):
            self.assertEqual(F.classification_keys.keys(key),[key])

    def test_expired_start_keeps_preference_and_recovers_without_repeating(self):
        args=self.hybrid(500)
        key=args.pop('apiKey')
        args.update(allowAPI=False,startOnCodex=True)
        args['spec']['grantUntil']='2001-01-01'
        self.manager.command(self.db,dict(action='updateCredit',confirmed=True,
            availableCents=0,creditRevision=0,grantUntil=''))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,allowCodex=False))
        self.manager.command(self.db,args)
        self.assertFalse(self.manager.keys)
        with patch.object(F.Provider,'count',side_effect=AssertionError('Unexpected API count')):
            for _ in range(20):
                self.manager.tick(self.control)
                first=self.control.execute('select * from field_work').fetchone()
                if first:
                    break
        self.assertEqual((first['status'],first['spent'],first['held']),('staged',0,0))
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        self.assertEqual(data['budgets'][1]['source'],'apiFirst')
        self.assertIn('Batch cutoff',data['runs'][0]['fundingReason'])
        self.assertIn('API key disconnected',data['runs'][0]['fundingReason'])
        edit=dict(action='budget',batch=1,previous=500,cents=500,previousSource='apiFirst',
                  source='apiFirst',previousUntil='2001-01-01',grantUntil='',connectAPI=True,
                  apiKey=key,shareOriginals=True,allowAPI=True,availableCents=500,creditRevision=1,
                  refreshCredit=True,confirmed=True,deskUntil='2099-01-01T12:31')
        for bad in [dict(allowAPI=False),dict(confirmed=False),dict(creditRevision=0),
                    dict(deskUntil='2020-01-01T15:10'),dict(apiKey=''),dict(shareOriginals=False)]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(edit,**bad))
            self.assertEqual(runs.api_credit(self.control)['revision'],1)
            self.assertFalse(self.manager.keys)
        self.manager.command(self.db,edit)
        self.assertEqual(runs.api_credit(self.control)['until'],'2099-01-01T12:31')
        self.assertNotIn(key,json.dumps(runs.activity(self.control)))
        prior=self.client.calls
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(20):
                self.manager.tick(self.control)
                if send.call_count:
                    break
        self.assertGreater(send.call_count,0)
        self.assertEqual(self.client.calls,prior)
        self.assertEqual(dict(first),dict(self.control.execute("select * from field_work where item=?",(first['item'],)).fetchone()))
        self.assertGreater(runs.batch_budget(self.control,1)['spent'],0)

    def test_paused_snapshot_reads_credit_once(self):
        self.manager.command(self.db,self.hybrid(500))
        self.manager.command(self.db,dict(action='pause',id=1,city='Ashdod'))
        with patch.object(runs,'api_credit',wraps=runs.api_credit) as credit:
            snapshot=runs.activity(self.control)
        self.assertEqual(credit.call_count,1)
        self.assertEqual(snapshot['credit'],runs.api_credit(self.control))

    def restore_capped_fixture(self,batch=1):
        """Exercise a batch that was created under the earlier funding terms."""
        with self.control:
            self.control.execute("DELETE FROM desk_settings WHERE name=?",(f'unlimited-classification-{batch}',))

    def test_connected_batch_uses_api_again_when_shared_credit_returns(self):
        self.manager.command(self.db,self.hybrid(500))
        self.restore_capped_fixture()
        update=dict(action='updateCredit',confirmed=True,grantUntil='')
        self.manager.command(self.db,dict(update,creditRevision=1,availableCents=0))
        observed=[]
        def track(worker,control,packet):
            snapshot=runs.activity(control)
            self.manager.funding_status(control,snapshot)
            observed.append(snapshot['runs'][0]['activeFunding'])
            return dispatch(worker,control,packet)
        dispatch=F.agent_codex.dispatch
        with (patch.object(F.agent_codex,'dispatch',track),
              patch.object(F.Provider,'count',return_value=1000) as count,
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(20):
                self.manager.tick(self.control)
                if observed:
                    break
            self.assertEqual(set(observed),{'codex'})
            self.assertEqual((count.call_count,send.call_count),(0,0))
            self.manager.command(self.db,dict(update,creditRevision=2,availableCents=500))
            for _ in range(20):
                self.manager.tick(self.control)
                if send.called:
                    break
            self.assertGreater(send.call_count,0)
            self.assertEqual(runs.batch_budget(self.control,1)['source'],'apiFirst')
            self.assertGreater(runs.batch_budget(self.control,1)['spent'],0)

    def test_signed_planner_fallback_does_not_create_a_phantom_api_reservation(self):
        args=self.hybrid(1)
        args['spec']['grantUntil']='2001-01-01'
        args.update(startOnCodex=True,allowAPI=False,allowSearchFallback=True)
        args.pop('apiKey')
        args['spec'].update(provider='responses',model='gpt-5.4-mini',effort='low',investigator='gpt-5.4')
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(args,allowSearchFallback=False))
        self.manager.command(self.db,args)
        with (patch.object(runs.api_plan,'plan',side_effect=AssertionError('No API plan')),
              patch.object(runs.scope,'plan_inputs',return_value=(dict(registers=[],topics=['test']),{})),
              patch.object(codex_plan,'plan',return_value=dict(aliases=[],routes=[],tokens=10)) as plan):
            self.manager.tick(self.control)
        self.assertEqual(plan.call_args.args[0]['model'],'gpt-6.2-sol')
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['spec']['provider'],'responses')
        self.assertEqual(job['status'],'queued')
        self.assertEqual(job['charges']['reserved'],0)
        self.assertEqual(runs.batch_budget(self.control,1)['held'],0)
        self.assertEqual(runs.api_credit(self.control)['held'],0)
        self.assertFalse(job['needsKey'])

    def test_rejected_search_key_and_classification_quota_switch(self):
        args=self.hybrid(100)
        args['spec'].update(provider='responses',model='gpt-5.4-mini',effort='low')
        args.update(allowSearchFallback=True)
        self.manager.command(self.db,args)
        with (patch.object(runs.api_plan,'plan',side_effect=runs.api_plan.AuthenticationError('401')) as api,
              patch.object(runs.scope,'plan_inputs',return_value=(dict(registers=[],topics=['test']),{})),
              patch.object(codex_plan,'plan',return_value=dict(aliases=[],routes=[],tokens=10)) as signed):
            self.manager.tick(self.control)
            self.manager.tick(self.control)
        self.assertEqual(api.call_count,1)
        self.assertEqual(signed.call_count,1)
        self.assertEqual(runs.batch_budget(self.control,1)['held'],0)
        with (patch.object(F.transport.API,'count',side_effect=F.transport.RemoteError(429,'insufficient_quota')) as count,
              patch.object(F.Provider,'create_response',side_effect=AssertionError('No API inference'))):
            for _ in range(20):
                self.manager.tick(self.control)
                first=self.control.execute('select * from field_work').fetchone()
                if first:
                    break
        self.assertEqual(count.call_count,1)
        self.assertEqual((first['status'],first['spent'],first['held']),('staged',0,0))
        self.assertGreater(self.client.calls,0)

    def test_api_classification_and_keychain_restore_do_not_auto_resume(self):
        import dashboard
        args=self.hybrid(1)
        args.update(availableCents=0,restoreKey=True)
        args['spec']['budgetCents']=0
        key=args.pop('apiKey')
        ref='mac-'+'r'*43
        args['tabRef']=ref
        with patch.object(runs.mac_key,'lookup',return_value=key):
            dashboard.tab_key(args)
            self.manager.command(self.db,args)
            self.manager.shutdown()
            self.manager=runs.Manager(supervised_agent=True)
            self.addCleanup(self.manager.shutdown)
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        job=data['runs'][0]
        self.assertEqual(job['status'],'paused')
        self.assertTrue(job['apiConnected'] and job['keyRestorable'] and not job['keyMissing'])
        self.assertTrue(data['budgets'][1]['unlimitedClassification'])
        self.assertFalse(job['fundingReason'])
        for sensitive in (ref,key):
            self.assertNotIn(sensitive,L.encode(data))
        self.assertNotIn(key,' '.join(self.control.iterdump()))
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        with (patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(20):
                self.manager.tick(self.control)
                if send.called:
                    break
        self.assertGreater(send.call_count,0)
        self.assertEqual(self.client.calls,0)
        self.assertGreater(runs.batch_budget(self.control,1)['spent'],0)

    def test_explicit_signed_resume_after_disconnect(self):
        self.manager.command(self.db,self.hybrid(500))
        self.manager.command(self.db,dict(action='pause',id=1,city='Ashdod'))
        self.manager.keys.clear()
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        self.assertTrue(data['runs'][0]['signedResumeAvailable'])
        with patch.object(F,'Provider',side_effect=AssertionError('Unexpected API call')):
            self.manager.command(self.db,dict(action='resume',batch=1,resumeSigned=True))
            for _ in range(20):
                self.manager.tick(self.control)
                if self.client.calls:
                    break
        self.assertGreater(self.client.calls,0)
        self.assertEqual(runs.batch_budget(self.control,1)['spent'],0)

    def test_missing_key_with_zero_balance_cannot_silently_use_codex(self):
        args=self.hybrid(100)
        with self.assertRaisesRegex(ValueError,'connected project key'):
            self.manager.command(self.db,dict(args,allowAPI=False,startOnCodex=True,apiKey=''))
        self.manager.command(self.db,args)
        self.manager.command(self.db,dict(action='updateCredit',confirmed=True,grantUntil='',creditRevision=1,availableCents=0))
        self.manager.keys.clear()
        job=self.run_to_pause()
        self.assertIn('API access',job['message'])
        self.assertEqual(self.client.calls,0)
        self.assertFalse(self.control.execute('SELECT 1 FROM field_work').fetchone())
        with self.assertRaisesRegex(ValueError,'Confirm API access'):
            self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))

    def test_rejected_preflight_uses_signed_after_last_key(self):
        self.manager.command(self.db,self.hybrid(500))
        with patch.object(F.transport.API,'count',side_effect=F.transport.RemoteError(401,'invalid_api_key')) as count:
            for _ in range(20):
                self.manager.tick(self.control)
                if count.called:
                    break
        self.assertEqual(count.call_count,1)
        self.assertGreater(self.client.calls,0)
        row=self.control.execute('SELECT * FROM field_work').fetchone()
        self.assertEqual((row['status'],row['spent'],row['held']),('staged',0,0))

    def test_denied_preflight_never_uses_codex(self):
        args=self.hybrid(500)
        self.manager.command(self.db,args)
        for status,code in [(429,'rate_limit_exceeded'),(402,'unknown')]:
            with patch.object(F.transport.API,'count',side_effect=F.transport.RemoteError(status,code)):
                job=self.run_to_pause()
                self.assertIn(str(status),job['message'])
                self.assertFalse(self.manager.keys)
                self.assertEqual(self.client.calls,0)
                self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod',apiKey=args['apiKey'],
                    allowAPI=True,availableCents=500))

    def test_preacceptance_auth_preserves_prefix_and_switches_just_once(self):
        args=self.hybrid(500)
        self.manager.command(self.db,args)
        def reject_second(*args):
            if send.call_count==1:
                return self.client.script.reply(*args)
            raise F.transport.RemoteError(401,'invalid_api_key')
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=reject_second) as send):
            for _ in range(20):
                self.manager.tick(self.control)
                if send.called:
                    break
        row=self.control.execute('SELECT * FROM field_work').fetchone()
        self.assertGreater(row['spent'],0)
        self.assertEqual((row['held'],row['status']),(0,'staged'),row['message'])
        self.assertEqual(send.call_count,2)
        self.assertGreater(self.client.calls,0)
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(check.S.setting(w,'codex_from'),2)
            self.assertEqual(w.execute('SELECT count(*) FROM retries WHERE cost=0').fetchone()[0],1)
            *_,sources,_=check.A.worker_result.completed(w,row['item'])
            self.assertEqual({v['mode'] for v in sources.values()},{'standard','codex'})
        breakdown=runs.run_costs.breakdown(self.control,1,args['spec'],{},(row['spent'],0))
        doc,=breakdown['documents']
        self.assertEqual(doc['rejected_before_inference'],1)
        self.assertEqual((doc['usd'],doc.get('unknown',0)),(row['spent'],0))

    def test_live_funding_and_optional_cutoff(self):
        args=self.hybrid(500)
        args['spec']['grantUntil']=''
        self.manager.command(self.db,args)
        def change(**kw):
            self.manager.command(self.db,dict(action='budget',batch=1,previous=500,cents=500,
                previousSource='apiFirst',previousUntil='',source='codex',grantUntil='2099-01-01',
                shareOriginals=True,allowCodex=True) | kw)
        with self.assertRaises(ValueError):
            change(allowCodex=False)
        with self.assertRaises(ValueError):
            change(grantUntil='2001-01-01')
        original=self.client.script.reply
        def switch(*a,**kw):
            if not switched:
                switched.append(True)
                change()
                runs.api_plan.check_expiry('2001-01-01')
                with self.assertRaisesRegex(ValueError,'changed'):
                    change()
            return original(*a,**kw)
        switched=[]
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=switch)):
            for _ in range(20):
                self.manager.tick(self.control)
                if self.control.execute('SELECT count(*) FROM field_work').fetchone()[0]>=2:
                    break
        rows=self.control.execute('select item,spent,calls from field_work order by rowid').fetchall()
        self.assertEqual(len(rows),2)
        self.assertGreater(rows[0]['spent'],0)
        self.assertEqual(rows[1]['spent'],0)
        self.assertGreater(rows[1]['calls'],0)
        self.assertEqual(runs.batch_budget(self.control,1)['spent'],rows[0]['spent'])
        for row,mode in zip(rows,('standard','codex')):
            with closing(check.A.open_managed(row['item'])) as worker:
                self.assertEqual(F.W.mode(worker),mode)
        credit=runs.api_credit(self.control)
        self.assertEqual(credit['until'],'')
        restore=dict(previousSource='codex',source='api',previousUntil='2099-01-01',
                     grantUntil='',allowAPI=True,availableCents=900,creditRevision=credit['revision'])
        with self.assertRaises(ValueError):
            change(**restore)
        change(**restore,apiKey=args['apiKey'])
        budget=runs.batch_budget(self.control,1)
        self.assertEqual((budget['source'],budget['until'],budget['limit']),('api','',500))
        self.assertEqual(runs.api_credit(self.control),credit)

    def test_api_first_consent_and_rebinding(self):
        args=self.hybrid()
        with self.assertRaisesRegex(ValueError,'signed-in'):
            self.manager.command(self.db,dict(args,allowCodex=False))
        self.manager.command(self.db,args)
        self.restore_capped_fixture()
        with (patch.object(F.Provider,'count',side_effect=[1000,100000]) as count,
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(15):
                self.manager.tick(self.control)
                row=self.control.execute('select * from field_work').fetchone()
                if row:
                    break
        self.assertEqual(row['status'],'staged',row['message'])
        self.assertEqual((count.call_count,send.call_count),(2,1))
        self.assertGreater(self.client.calls,0)
        self.assertEqual(row['calls'],1+self.client.calls)
        self.assertEqual(row['held'],0)
        self.assertEqual(row['spent'],4810000)
        self.assertEqual(runs.batch_budget(self.control,1)['spent'],row['spent'])
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(check.S.setting(w,'codex_from'),2)
            self.assertEqual(F.W.spent(w),row['spent'])
            *_,sources,_=check.A.worker_result.completed(w,row['item'])
            self.assertEqual({v['mode'] for v in sources.values()},{'standard','codex'})
        costs=runs.activity(self.control)['runs'][0]['charges']['total']
        self.assertEqual(costs['usd'],row['spent'])
        self.assertGreater(costs['creditUnits'],0)

    def test_discounted_response_wait_resume_and_signed_continuation(self):
        args=self.hybrid(6)
        args['spec']['backgroundReview']=True
        self.manager.command(self.db,args)
        self.restore_capped_fixture()
        replies={}
        def submit(job,rid,body,mode):
            self.assertEqual(mode,'8h')
            result,_=self.client.script.reply(job,rid,body,mode)
            replies[result['id']]=result
            return dict(result,status='queued',output=[]),'req_start'
        with (patch.object(F.Provider,'count',side_effect=[1000,100000]),
              patch.object(F.Provider,'create_response',side_effect=submit) as send,
              patch.object(F.Provider,'retrieve_response',side_effect=lambda remote:(replies[remote],'req_done')) as get):
            for _ in range(15):
                self.manager.tick(self.control)
                if replies:
                    break
            row=self.control.execute('select * from field_work').fetchone()
            self.assertEqual(row['status'],'active')
            self.assertGreater(row['held'],0)
            self.assertEqual(self.client.calls,0)
            state,message=self.control.execute("select status,message from runs where id=1").fetchone()
            self.assertEqual(state,'queued',message)
            self.assertIsNone(self.manager.claim(self.control))
            with self.control:
                self.control.execute('update runs set due=0 where id=1')
            self.manager.tick(self.control)
            self.assertEqual((send.call_count,get.call_count),(1,1))
            get.assert_called_with(next(iter(replies)))
        row=self.control.execute('select * from field_work').fetchone()
        self.assertEqual(row['status'],'staged',row['message'])
        self.assertEqual((row['spent'],row['held']),(2886000,0))
        with closing(check.A.open_managed(row['item'])) as w:
            *_,sources,_=check.A.worker_result.completed(w,row['item'])
            self.assertEqual({v['mode'] for v in sources.values()},{'8h','codex'})

    def test_uncapped_classification_still_accounts_and_respects_cutoffs(self):
        args=self.hybrid(1)
        self.manager.command(self.db,args)
        self.manager.command(self.db,dict(action='updateCredit',confirmed=True,
            availableCents=0,creditRevision=runs.api_credit(self.control)['revision'],grantUntil=''))
        balance=runs.batch_budget(self.control,1)
        credit=runs.api_credit(self.control)
        self.assertTrue(balance['unlimitedClassification'])
        self.assertFalse(runs.funding_reason(credit,balance,classification=True))
        self.assertTrue(runs.funding_reason(credit,balance))
        self.assertTrue(runs.funding_reason(dict(credit,expired=True),balance,classification=True))
        with (patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(16):
                self.manager.tick(self.control)
                if send.call_count>=2:
                    break
        self.assertGreaterEqual(send.call_count,2)
        self.assertGreater(runs.batch_budget(self.control,1)['spent'],0)
        self.assertEqual(runs.batch_budget(self.control,1)['left'],10_000_000)
        self.manager.command(self.db,dict(action='budget',batch=1,previous=1,cents=500))
        self.assertTrue(runs.batch_budget(self.control,1)['unlimitedClassification'])

    def test_api_first_credit_binds_before_batch_limit(self):
        args=self.hybrid(500)
        args['availableCents']=9
        self.manager.command(self.db,args)
        self.restore_capped_fixture()
        with (patch.object(F.Provider,'count',return_value=2000) as count,
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            for _ in range(20):
                self.manager.tick(self.control)
                rows=self.control.execute('select * from field_work order by item').fetchall()
                if len(rows)>=2:
                    break
        self.assertEqual(len(rows),2)
        # One full reading fits. After settling it, the remaining credit
        # cannot cover another full reservation on either file.
        self.assertEqual((count.call_count,send.call_count),(3,1))
        self.assertGreater(runs.batch_budget(self.control,1)['left'],4_000_000_000)
        self.assertEqual(runs.credit_left(self.control),90_000_000-sum(v['spent'] for v in rows))
        for row,first_signed in zip(rows,(2,1)):
            self.assertEqual(row['held'],0)
            with closing(check.A.open_managed(row['item'])) as w:
                self.assertEqual(check.S.setting(w,'codex_from'),first_signed)
                self.assertGreater(row['calls'],1)

    def test_background_unconfirmed_discount_keeps_reservation(self):
        args=self.hybrid(6)
        args['spec']['backgroundReview']=True
        self.manager.command(self.db,args)
        def unconfirmed(*args):
            result,req=self.client.script.reply(*args)
            del result['background_options']
            return result,req
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=unconfirmed) as send):
            for _ in range(15):
                self.manager.tick(self.control)
                if send.call_count:
                    break
        row=self.control.execute('select * from field_work').fetchone()
        self.assertEqual((send.call_count,self.client.calls,row['spent']),(1,0,0))
        self.assertGreater(row['held'],0)
        self.assertEqual(self.control.execute('select status from runs').fetchone()[0],'paused')

    def test_unlinked_archive_copy_never_claimed(self):
        item=L.get(self.db,'items',U.T.NEW)
        self.assertFalse(item['doc'])
        with self.arc:
            self.arc.execute("update documents set sha256=? where id=(select id from documents limit 1)",(item['sha'],))
        spec=dict(self.hybrid()['spec'],_archiveScope='new',finishSaved=True,articles=True,
                  fresh=False,topics=[],exclude=[],families=[],city=item['city'])
        rows=F.scope.saved_candidates(self.db,spec,set(range(1900,2101)),{},set(),{item['id']},0,False)
        self.assertEqual(list(rows),[])
        with self.assertRaisesRegex(ValueError,'Identical original'):
            F.claim(self.control,1,item,spec=spec)
        self.assertFalse(self.control.execute('select item from field_work').fetchone())

    def test_api_first_unknown_submission_never_switches(self):
        self.manager.command(self.db,self.hybrid())
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=TimeoutError('lost')) as send):
            for _ in range(15):
                self.manager.tick(self.control)
                if send.called:
                    break
        row=self.control.execute('select item,status from field_work').fetchone()
        self.assertEqual(row['status'],'uncertain')
        self.assertEqual((send.call_count,self.client.calls),(1,0))
        self.assertGreater(runs.batch_budget(self.control,1)['held'],0)

    def locked_after_reply(self,failures):
        """Hold a real second writer only after the provider's reply is durable."""
        self.manager.command(self.db,self.hybrid(500))
        self.control.execute('PRAGMA busy_timeout=35')
        account=F.account
        blocked=[]
        def write(control,worker,item,**kw):
            if len(blocked)<failures and worker.execute("SELECT 1 FROM requests WHERE state='done'").fetchone():
                blocked.append(item)
                with closing(runs.database()) as other:
                    other.execute('BEGIN IMMEDIATE')
                    return account(control,worker,item,**kw)
            return account(control,worker,item,**kw)
        with (patch.object(F,'account',write),patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply)):
            for _ in range(15):
                self.manager.tick(self.control)
                if blocked:
                    break
        self.assertEqual(len(blocked),failures)
        return blocked[0]

    def test_transient_writer_retries_only_receipt_accounting(self):
        i=self.locked_after_reply(1)
        row=self.control.execute('select * from field_work where item=?',(i,)).fetchone()
        self.assertEqual(row['status'],'staged')
        self.assertEqual(row['held'],0)
        self.assertEqual(row['calls'],len(self.client.script.sent))
        self.assertEqual(self.client.calls,0)
        self.assertEqual(len(set(self.client.script.sent)),row['calls'])

    def test_persistent_writer_pauses_and_resumes_from_the_paid_reply(self):
        i=self.locked_after_reply(2)
        run=self.control.execute('select * from runs where id=1').fetchone()
        self.assertEqual(run['status'],'paused')
        self.assertIn(1,self.manager.keys)
        self.assertEqual(self.control.execute("select status from steps where lane='classify' and ref=?",(i,)).fetchone()[0],'interrupted')
        row=self.control.execute('select * from field_work where item=?',(i,)).fetchone()
        self.assertEqual((row['calls'],row['held'],len(self.client.script.sent)),(1,0,1))
        first=self.client.script.sent[0]
        with closing(check.A.open_managed(i)) as worker:
            self.assertEqual(row['spent'],F.W.spent(worker))
            self.assertGreater(row['spent'],0)
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        with (patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply)):
            self.manager.tick(self.control)
        self.assertEqual(self.client.script.sent.count(first),1)
        self.assertEqual(self.client.calls,0)
        self.assertEqual(self.control.execute('select status from field_work where item=?',(i,)).fetchone()[0],'staged')

    def interrupted_controller(self):
        i=self.locked_after_reply(2)
        # Recreate the old crash between the worker commit and controller write.
        with self.control:
            self.control.execute("UPDATE runs SET status='failed',message='database is locked' WHERE id=1")
            self.control.execute("UPDATE steps SET status='active' WHERE lane='classify' AND ref=?",(i,))
            self.control.execute("""UPDATE field_work SET spent=0,calls=0,inputs=0,outputs=0,
                held=100000000 WHERE item=?""",(i,))
        return i

    def test_reconcile_locked_legacy_review_once_and_restore_to_paused(self):
        i=self.interrupted_controller()
        with closing(check.A.open_managed(i)) as worker:
            cost=F.W.spent(worker)
        self.assertGreater(cost,0)
        for _ in range(2):
            self.manager.shutdown()
            self.manager=runs.Manager(supervised_agent=True)
            self.addCleanup(self.manager.shutdown)
            run=runs.activity(self.control)['runs'][0]
            self.assertTrue(run['restorable'])
            self.assertEqual(run['status'],'failed')
            self.assertEqual(tuple(self.control.execute(
                'select spent,calls,held from field_work where item=?',(i,)).fetchone()),(cost,1,0))
        self.manager.command(self.db,dict(action='restore',batch=1,ids=[1]))
        run=runs.activity(self.control)['runs'][0]
        self.assertEqual((run['status'],run['resumeBlocked']),('paused',''))
        self.assertFalse(self.manager.tick(self.control))
        self.assertEqual((len(self.client.script.sent),self.client.calls),(1,0))

    def test_changed_saved_reply_keeps_reservation_and_blocks_legacy_restore(self):
        i=self.interrupted_controller()
        with closing(L.connect(check.A.managed_path(i))) as worker,worker:
            worker.execute("UPDATE requests SET answer='{}' WHERE state='done'")
        self.manager.shutdown()
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        self.assertFalse(runs.activity(self.control)['runs'][0]['restorable'])
        self.assertEqual(tuple(self.control.execute(
            'select spent,calls,held,message from field_work where item=?',(i,)).fetchone()),
            (0,0,100000000,'Check saved review and billing'))
        self.assertEqual((len(self.client.script.sent),self.client.calls),(1,0))

    def test_writer_blocking_final_state_does_not_repeat_unit_or_lose_key(self):
        self.manager.command(self.db,self.hybrid(500))
        self.control.execute('PRAGMA busy_timeout=2500')
        with closing(runs.database()) as other:
            def unit(*args):
                other.execute('BEGIN IMMEDIATE')
                blocked.append(runs.time.monotonic())
                return 'paused','Operator pause',0
            def release(_):
                self.assertFalse(self.manager.lock.locked())
                self.assertLess(runs.time.monotonic()-blocked[0],1)
                self.assertIn(1,self.manager.cancels)
                self.assertIn(1,self.manager.keys)
                other.rollback()
            blocked=[]
            with (patch.object(self.manager,'unit',side_effect=unit) as work,
                  patch.object(runs.time,'sleep',side_effect=release) as retry):
                self.assertTrue(self.manager.tick(self.control))
                work.assert_called_once()
                retry.assert_called_once()
        self.assertNotIn(1,self.manager.cancels)
        self.assertIn(1,self.manager.keys)
        self.assertEqual(self.control.execute('PRAGMA busy_timeout').fetchone()[0],2500)
        self.assertEqual(tuple(self.control.execute("select status,message from runs where id=1").fetchone()),
                         ('paused','Operator pause'))

    def test_operator_pause_between_reply_and_usage_reconciles_without_restart(self):
        self.manager.command(self.db,self.hybrid(500))
        write=F.record_usage
        def pause(control,worker,item,*args):
            if worker.execute("SELECT 1 FROM requests WHERE state='done'").fetchone():
                self.manager.command(self.db,dict(action='pause',id=1,city='Ashdod'))
                raise F.Pause('Paused after saving the response')
            return write(control,worker,item,*args)
        with (patch.object(F,'record_usage',pause),patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply)):
            for _ in range(15):
                if not self.manager.tick(self.control):
                    break
        self.assertEqual(self.control.execute('select status from runs where id=1').fetchone()[0],'paused')
        row=self.control.execute('select * from field_work where run=1').fetchone()
        self.assertEqual((row['calls'],row['held'],len(self.client.script.sent)),(1,0,1))
        with closing(check.A.open_managed(row['item'])) as worker:
            self.assertEqual(row['spent'],F.W.spent(worker))
            self.assertGreater(row['spent'],0)
        self.assertIn(1,self.manager.keys)

    def test_api_first_rechecks_funding_before_the_first_unsent_turn(self):
        args=self.hybrid(500)
        self.manager.command(self.db,args)
        with (patch.object(F.Provider,'check',side_effect=F.NoFunds('API key disconnected')),
              patch.object(F.agent_codex,'dispatch',side_effect=F.Pause('Interrupted before submission'))):
            self.run_to_pause()
        row=self.control.execute('select * from field_work').fetchone()
        self.assertEqual((row['calls'],row['held'],row['spent']),(0,0,0))
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        self.assertEqual(data['runs'][0]['pausedReviews'],['unsent'])
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(check.S.setting(w,'codex_from'),1)
            self.assertFalse(w.execute('select 1 from jobs').fetchone())
            for field in ('calls','held','spent'):
                self.assertFalse(F.restore_unsent_api(w,self.control,row['item'],dict(row,**{field:1})))
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        with (patch.object(F.Provider,'count',return_value=2000),
              patch.object(F.Provider,'create_response',side_effect=self.client.script.reply) as send):
            self.manager.tick(self.control)
        self.assertGreater(send.call_count,0)
        self.assertEqual(self.client.calls,0)
        self.assertEqual(self.control.execute('select status from field_work').fetchone()[0],'staged')
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertIsNone(check.S.setting(w,'codex_from'))
            *_,sources,_=check.A.worker_result.completed(w,row['item'])
            self.assertEqual({v['mode'] for v in sources.values()},{'standard'})

    def test_api_first_lost_signed_turn_never_restarts_api(self):
        args=self.hybrid(1)
        self.manager.command(self.db,args)
        self.restore_capped_fixture()
        self.client.fail='lost'
        with (patch.object(F.Provider,'count',return_value=1000) as count,
              patch.object(F.Provider,'create_response') as send):
            # Simulate an interrupted review created by the previous Desk.
            with patch.object(F,'unanswered_codex',return_value=None):
                self.run_to_pause()
            self.client.fail=None
            self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod',
                    apiKey=args['apiKey'],allowAPI=True,availableCents=1000))
            self.manager.tick(self.control)
            self.assertEqual(self.control.execute("SELECT status FROM runs WHERE id=1").fetchone()[0],'queued')
            self.assertEqual(self.control.execute("SELECT status FROM field_work").fetchone()[0],'uncertain')
        self.assertEqual((count.call_count,send.call_count,self.client.calls),(1,0,1))

    def test_consent_and_model(self):
        body=start()
        for change in [dict(allowCodex=False),dict(shareOriginals=False),dict(allowStore=True)]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(body,**change))
        for edit in [dict(agentReview=False),dict(classModel='codex'),dict(classEffort='medium'),
                     dict(reviewBeforeMerge=False),dict(workflow='continuous')]:
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(body,spec=dict(body['spec'],**edit)))
        self.assertEqual(self.client.calls,0)

    def run_to_pause(self):
        for _ in range(20):
            self.manager.tick(self.control)
            job=runs.activity(self.control)['runs'][0]
            if job['status']=='paused':
                return job
        self.fail(job['message'])

    def check_uncertain(self,reason):
        prior=self.db.execute('SELECT item,signature FROM merge_proposals ORDER BY item').fetchall()
        self.manager.command(self.db,start())
        self.client.fail=reason
        self.run_to_pause()
        self.assertEqual(self.client.calls,1)
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        self.assertIn('Unconfirmed Codex',self.run_to_pause()['message'])
        self.assertEqual(self.client.calls,1)
        self.assertEqual(self.db.execute('SELECT item,signature FROM merge_proposals ORDER BY item').fetchall(),prior)

    def test_lost_reply(self):
        self.isolated_reply('lost')

    def test_failed_turn_does_not_pause_peers(self):
        with patch.object(self.manager,'pause_access',side_effect=AssertionError('Cancelled peers')):
            self.isolated_reply('turn')

    def isolated_reply(self,reason):
        self.manager.command(self.db,start())
        self.client.fail=reason
        for _ in range(20):
            self.manager.tick(self.control)
            if self.client.calls:
                break
        self.assertEqual(self.client.calls,1)
        row=self.control.execute("SELECT * FROM field_work").fetchone()
        self.assertEqual((row['status'],row['calls'],row['spent']),('uncertain',1,0))
        self.assertIn('signed-in Codex',row['message'])
        self.client.fail=None
        for _ in range(35):
            if not self.manager.tick(self.control):
                break
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(job['fieldCounts']['uncertain'],1)
        self.assertEqual(job['fieldCounts']['unconfirmedItems'],[row['item']])
        self.assertGreater(self.client.calls,1)
        self.assertFalse(self.db.execute("SELECT 1 FROM merge_proposals WHERE item=?",(row['item'],)).fetchone())
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertEqual(w.execute("SELECT count(*) FROM jobs").fetchone()[0],1)
            self.assertEqual(w.execute("SELECT state FROM requests").fetchone()[0],'submitted')
        with self.assertRaisesRegex(ValueError,'existing or changed'):
            F.claim(self.control,1,L.get(self.db,'items',row['item']))

    def test_restart_preserves_paid_prefix_before_lost_signed_turn(self):
        self.manager.command(self.db,self.hybrid(500))
        self.client.fail='lost'
        def reply(*args):
            if not self.client.script.sent:
                return self.client.script.reply(*args)
            raise F.transport.RemoteError(429,'credit_balance_exhausted','req_fixture')
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=reply),
              patch.object(F,'unanswered_codex',return_value=None)):
            self.run_to_pause()
        row=self.control.execute("SELECT * FROM field_work").fetchone()
        i=row['item']
        self.assertEqual((row['status'],self.client.calls),('active',1))
        self.assertGreater(row['spent'],0)
        with closing(check.A.open_managed(i)) as w:
            prior=list(w.execute("SELECT * FROM requests"))
        for _ in range(2):
            with self.control:
                F.settle(self.control,self.db,1)
        now=self.control.execute("SELECT * FROM field_work WHERE item=?",(i,)).fetchone()
        self.assertEqual(now['status'],'uncertain')
        self.assertEqual((now['spent'],now['calls'],now['held']),(row['spent'],2,0))
        with closing(check.A.open_managed(i)) as w:
            self.assertEqual(prior,list(w.execute("SELECT * FROM requests")))
        self.assertEqual(self.client.calls,1)

    def test_controller_busy_before_turn_leaves_no_false_submission(self):
        self.busy_before_turn(private=False)

    def test_private_worker_busy_rolls_back_call_count(self):
        self.busy_before_turn(private=True)

    def busy_before_turn(self,private):
        self.manager.command(self.db,start())
        original=codex_plan.Client.turn
        def contend(client,*args,**kwargs):
            i=self.control.execute('SELECT item FROM field_work').fetchone()[0]
            with closing(L.connect(check.A.managed_path(i)) if private else runs.database()) as writer:
                writer.execute('BEGIN IMMEDIATE')
                return original(client,*args,**kwargs)
        self.control.execute('PRAGMA busy_timeout=0')
        with patch.object(codex_plan.Client,'turn',contend):
            job=self.run_to_pause()
        self.assertIn('Database busy',job['message'])
        row=self.control.execute("SELECT * FROM field_work").fetchone()
        self.assertEqual((row['calls'],self.client.calls),(0,0))
        with closing(check.A.open_managed(row['item'])) as w:
            self.assertFalse(w.execute("SELECT 1 FROM jobs").fetchone())
            self.assertEqual(tuple(w.execute("SELECT state,job FROM requests").fetchone()),('queued',None))
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        self.manager.tick(self.control)
        self.assertGreater(self.client.calls,0)
        self.assertNotEqual(self.control.execute('SELECT status FROM field_work').fetchone()[0],'uncertain')

    def test_missing_usage(self):
        self.check_uncertain('usage')

    def test_bad_json_gets_bounded_correction(self):
        self.manager.command(self.db,start())
        self.client.fail='malformed'
        for _ in range(12):
            self.manager.tick(self.control)
            if self.client.calls:
                break
        # A failed first reading gets one correction.
        # No later agent can validate an absent first reading.
        self.assertEqual(self.client.turns,['initial','initial'])
        item = self.control.execute("SELECT item FROM field_work").fetchone()[0]
        self.assertFalse(self.db.execute('select 1 from merge_proposals where item=?',(item,)).fetchone())
        self.assertEqual(self.control.execute("SELECT status FROM field_work").fetchone()[0],'failed')

    def test_no_independent_read_after_invalid_date_is_a_failure_not_a_hold(self):
        args=start()
        args['spec']['catalogueModel']='gpt-6.2-sol'
        def one_file(row,hosts):
            raw,receipt=check.fetch(row,hosts)
            return (b'<a href="b.pdf">Meeting 2025</a>' if row['kind']=='register' else raw),receipt
        self.enterContext(patch.object(check.intake,'fetch',one_file))
        def invalid_date(job,rid,body,mode):
            data=check.request_data(body)
            wire=body['text']['format']['schema']['properties']
            # Current text keys are printed beside their passages. Only
            # previously opened ranges need a separate citation index.
            ref=next(k for k in (*data['results']['text'],*data['delivered']) if k.startswith('t'))
            answer=check.T.reading()
            for finding in answer['findings']:
                finding['refs']=[ref]
            answer['date_observations'][0].update(function='publication',refs=[ref])
            if data.get('correction'):
                answer['findings']=[x for x in answer['findings'] if x['field']=='date']
            if 'information_dates' in wire:
                answer['information_dates']=[]
            if 'topic_findings' in wire:
                answer['findings']=[x for x in answer['findings'] if x['field']!='topic']
                answer['topic_findings']={k:[] for k in wire['topic_findings']['properties']}
            return dict(output=[dict(content=[dict(text=check.wire_answer(answer,wire))])]),rid
        self.client.script.reply=invalid_date
        self.manager.command(self.db,args)
        for _ in range(12):
            self.manager.tick(self.control)
            if self.client.calls:
                break
        work=self.control.execute('SELECT * FROM field_work').fetchone()
        self.assertEqual(self.client.turns,['initial']*3,(work['message'],self.control.execute('SELECT message FROM runs').fetchone()[0]))
        self.assertEqual((work['calls'],work['status']),(3,'failed'))
        self.assertIn('Independent review did not start',work['message'])
        self.assertFalse(self.db.execute('SELECT 1 FROM merge_proposals WHERE item=?',(work['item'],)).fetchone())
        self.assertFalse(runs.merge_queue.held_rows(self.db,self.control,self.arc))

    def test_allowance_holds_reviews_only_and_resume_skips_uncertain(self):
        self.manager.command(self.db,start())
        self.client.fail='usageLimitExceeded'
        with patch.object(self.manager,'pause_access',side_effect=AssertionError('Cancelled peers')):
            self.assertIn('usage limit',self.run_to_pause()['message'])
        self.assertEqual(self.client.calls,1)
        uncertain=self.control.execute("SELECT item FROM field_work WHERE status='uncertain'").fetchone()[0]
        self.assertGreater(self.control.execute("SELECT count(*) FROM field_work WHERE status='active'").fetchone()[0],0)
        self.assertTrue(self.control.execute("""SELECT 1 FROM steps WHERE lane='file' AND status='ok'
            AND id>(SELECT min(id) FROM steps WHERE lane='classify')""").fetchone())
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        for _ in range(35):
            if not self.manager.tick(self.control):
                break
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual(job['status'],'finished',job['message'])
        self.assertEqual(job['fieldCounts']['unconfirmedItems'],[uncertain])
        self.assertGreater(self.client.calls,1)
        self.assertEqual(self.control.execute("SELECT calls FROM field_work WHERE item=?",(uncertain,)).fetchone()[0],1)
        self.assertFalse(self.control.execute("SELECT 1 FROM field_work WHERE status='active'").fetchone())

    def test_hybrid_holds_only_signed_dispatch_during_outage(self):
        self.manager.command(self.db,self.hybrid(1))
        self.restore_capped_fixture()
        self.client.fail='auth'
        with (patch.object(F.Provider,'count',return_value=1000),
              patch.object(F.Provider,'create_response',side_effect=AssertionError('No API approval')),
              patch.object(codex_plan,'signed_in',wraps=codex_plan.signed_in) as auth):
            self.assertIn('sign in',self.run_to_pause()['message'].lower())
            self.assertEqual((auth.call_count,self.client.calls),(1,0))
        self.assertGreater(self.control.execute("SELECT count(*) FROM field_work WHERE status='active' AND calls=0").fetchone()[0],1)

    def test_expired_sign_in(self):
        self.manager.command(self.db,start())
        self.client.fail='auth'
        self.assertIn('sign in',self.run_to_pause()['message'].lower())
        self.assertEqual(self.client.calls,0)

    def test_api_discovery_keeps_separate_authorization(self):
        body=start()
        body['spec'].update(provider='responses',model=runs.api_plan.MODEL,effort='low',
                            grantUntil='2099-01-01',budgetCents=100)
        spec=body['spec']
        self.assertTrue(runs.needs_key(spec,{}))
        self.assertEqual(runs.class_reserve(spec),0)
        preview=self.manager.command(self.db,dict(body,action='preview',cities=['Ashdod']))
        self.assertEqual(preview['reserve'],runs.api_plan.allowance(spec))
        with self.assertRaises(ValueError):
            self.manager.command(self.db,body)
        self.assertEqual(self.client.calls,0)

    def test_damaged_receipt_is_an_execution_failure_and_next_document_proceeds(self):
        self.manager.command(self.db,start())
        self.client.fail='pause'
        self.run_to_pause()
        i=self.control.execute('select item from field_work').fetchone()[0]
        with closing(L.connect(check.A.managed_path(i))) as worker,worker:
            worker.execute("update requests set answer='{}' where state='done'")
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        self.manager.tick(self.control)
        self.assertEqual(self.client.calls,1)
        self.assertEqual(L.get(self.db,'items',i)['stage'],'failed')
        self.assertEqual(self.control.execute('select status from field_work where item=?',(i,)).fetchone()[0],'failed')
        for _ in range(6):
            self.manager.tick(self.control)
            if self.client.calls>1:
                break
        self.assertGreater(self.client.calls,1)
        self.assertEqual(self.control.execute('select calls from field_work where item=?',(i,)).fetchone()[0],1)

    def test_held_v3_reassessment_requires_separate_approval(self):
        self.manager.command(self.db,start())
        with self.control:
            self.control.execute("UPDATE runs SET spec=json_remove(spec,'$.agentPolicy')")
        self.client.policy=check.G.source.V3
        for _ in range(30):
            if not self.manager.tick(self.control):
                break
        self.assertEqual(self.control.execute("select status from runs").fetchone()[0],'finished')
        calls=self.client.calls
        for name,kind in [('d.pdf','verified'),('f.pdf','context_only')]:
            i=self.db.execute("select id from items where city='Ashdod' and url like ?",('%/'+name,)).fetchone()[0]
            item=L.get(self.db,'items',i)
            self.assertEqual(item['stage'],'held')
            self.assertTrue(check.A.held_review(self.db,item)['can_reassess'])
            before=L.digest(check.A.managed_path(i))
            body=dict(action='reassessAgent',item=i,revision=item['revision'])
            with self.assertRaises(ValueError):
                self.manager.command(self.db,body)
            body['confirm']=True
            self.manager.command(self.db,body)
            with self.assertRaises(ValueError):
                self.manager.command(self.db,body)
            view=check.A.status(self.db,i)
            self.assertEqual((view['agent_policy'],view['archive_class'],view['approval']),
                             (check.G.source.V3,kind,'pending'))
            self.assertFalse(L.get(self.db,'items',i)['doc'])
            self.assertTrue(view['blocked_decisions'])
            with closing(check.A.open_managed(i)) as worker:
                selection=check.H.selection(self.db,i)
                check.A.decide(self.db,selection,worker)
                self.assertTrue(check.A.decide(self.db,selection,worker)['already_complete'])
            self.assertEqual(L.digest(check.A.managed_path(i)),before)
            self.assertEqual(self.client.calls,calls)

    def test_explicit_policy_transition_only_affects_unstarted_files(self):
        self.check_upgrade(check.G.source.V3)

    def test_archive_policy_transition_preserves_interrupted_version_four(self):
        self.check_upgrade(check.G.source.V4)

    def test_subject_policy_transition_preserves_interrupted_preservation_review(self):
        self.check_upgrade(check.G.source.V41)

    def test_screen_upgrade_preserves_started_cover_and_replies(self):
        self.check_upgrade(check.G.source.V45)

    def check_upgrade(self,old_policy):
        self.manager.command(self.db,start())
        # A pre-v4 job had no policy key. Later jobs record it explicitly.
        with self.control:
            if old_policy==check.G.source.V3:
                self.control.execute("UPDATE runs SET spec=json_remove(spec,'$.agentPolicy')")
            else:
                self.control.execute("UPDATE runs SET spec=json_set(spec,'$.agentPolicy',?)",(old_policy,))
        self.client.policy=old_policy
        self.client.fail='pause second'
        job=self.run_to_pause()
        self.assertEqual(job['spec'].get('agentPolicy',check.G.source.V3),old_policy)
        self.assertEqual(self.client.calls,2)
        i=self.control.execute("select item from field_work").fetchone()[0]
        def saved():
            with closing(check.A.open_managed(i)) as worker:
                return [(r[0],r[1]) for r in worker.execute("select id,response from requests where state='done' order by rowid")]
        prior=saved()
        self.assertEqual(len(prior),2)
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod',upgradeAgent=True))
        self.manager.tick(self.control)
        self.assertEqual(saved()[:2],prior)
        self.assertEqual(self.client.calls,5)
        self.assertEqual(check.A.status(self.db,i)['agent_policy'],old_policy)
        self.assertEqual(runs.activity(self.control)['runs'][0]['spec']['agentPolicy'],check.G.source.POLICY)
        self.client.policy=check.G.source.POLICY
        for _ in range(6):
            self.manager.tick(self.control)
            next_file=self.control.execute("SELECT item FROM field_work WHERE item!=?",(i,)).fetchone()
            if next_file:
                break
        with closing(check.A.open_managed(next_file[0])) as worker:
            self.assertEqual(check.S.packet(worker,next_file[0])['agent_policy'],check.G.source.POLICY)

    def test_signed_and_fallback_can_reach_codex_together(self):
        from threading import Barrier, Event
        from concurrent.futures import ThreadPoolExecutor
        gate=Barrier(2)
        entered=Event()
        arrived=[]
        def dispatch(worker,control,packet):
            arrived.append(L.run_id.get())
            entered.set()
            gate.wait(timeout=10)
            raise F.DocumentHold('Offline parallel test')
        def tick():
            with closing(runs.database()) as db:
                return self.manager.tick(db)
        first=start()
        first['spec'].update(city='Karmiel',lanes=['classify'])
        self.manager.command(self.db,first)
        self.manager.command(self.db,self.hybrid(1))
        self.restore_capped_fixture(2)
        with patch.object(F.agent_codex,'dispatch',dispatch),patch.object(F.Provider,'count',return_value=10000),ThreadPoolExecutor(1) as pool:
            thread=pool.submit(tick)
            self.assertTrue(entered.wait(5))
            for _ in range(30):
                self.manager.tick(self.control)
                if len(arrived)==2 or thread.done():
                    break
            self.assertTrue(thread.result())
        self.assertEqual(sorted(arrived),[1,2],list(map(tuple,self.control.execute('select id,status,message from runs'))))

    def test_restart_requires_reconnect_when_api_first_has_credit(self):
        args=self.hybrid(500)
        self.manager.command(self.db,args)
        self.manager.shutdown()
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        job=data['runs'][0]
        self.assertEqual(job['status'],'paused')
        self.assertTrue(job['needsKey'] and job['keyMissing'])
        resume=dict(action='resume',id=job['id'],city=job['city'])
        with self.assertRaisesRegex(ValueError,'Confirm API access'):
            self.manager.command(self.db,resume)
        self.manager.command(self.db,dict(resume,apiKey=args['apiKey'],allowAPI=True,
            creditRevision=data['credit']['revision'],availableCents=500))
        self.assertIn(job['id'],self.manager.keys)
        self.assertEqual(runs.activity(self.control)['runs'][0]['status'],'queued')

    def test_resume_after_api_cutoff_without_key(self):
        self.manager.command(self.db,self.hybrid(1))
        self.restore_capped_fixture()
        self.client.fail='pause'
        with patch.object(F.Provider,'count',return_value=10000):
            self.run_to_pause()
        self.manager.shutdown()
        self.client.fail=None
        with self.control:
            self.control.execute("UPDATE runs SET spec=json_set(spec,'$.grantUntil','2001-01-01')")
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        data=runs.activity(self.control)
        self.manager.funding_status(self.control,data)
        job=data['runs'][0]
        self.assertEqual(job['pausedReviews'],['codex'])
        self.assertTrue(job['codexAfterCutoff'])
        self.assertFalse(job['needsKey'])
        with patch.object(F,'Provider',side_effect=AssertionError('No API access')):
            self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
            for _ in range(7):
                self.manager.tick(self.control)
                if self.control.execute("select count(*) from field_work where status='staged'").fetchone()[0]>=2:
                    break
        self.assertEqual(self.control.execute("select count(*) from field_work where status='staged'").fetchone()[0],2)
        self.assertEqual(self.client.turns[:5],['initial','initial','independent','independent','adjudicate'])
        self.assertEqual(runs.batch_budget(self.control,1)['spent'],0)

    def test_pause_drains_existing_turn_and_pins_provider(self):
        self.manager.command(self.db,start())
        self.client.fail='pause'
        job=self.run_to_pause()
        self.assertEqual(job['agentTokens'],dict(inputs=1000,outputs=300))
        self.assertNotIn('classModel',job['editableModels'])
        self.assertEqual(self.client.turns,['initial'])
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod'))
        self.manager.tick(self.control)
        self.assertEqual(self.client.turns,['initial','initial','independent','independent','adjudicate'])
        self.assertEqual(self.control.execute("SELECT status FROM field_work").fetchone()[0],'staged')

    def test_continuation_limit_counts_interrupted_original_and_survives_restart(self):
        self.manager.command(self.db,start())
        self.client.fail='pause second'
        paused=self.run_to_pause()
        resume=dict(action='resume',id=1,city='Ashdod')
        for bad in (True,-1,1.5,'2',None):
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(resume,reviewSnapshot=paused['updated'],reviewLimit=bad))
        with self.assertRaisesRegex(ValueError,'Run changed'):
            self.manager.command(self.db,dict(resume,reviewSnapshot=0,reviewLimit=2))
        self.client.fail=None
        self.manager.command(self.db,dict(resume,reviewSnapshot=paused['updated'],reviewLimit=2))
        self.manager.tick(self.control)
        self.assertEqual(self.client.turns,['initial','initial','independent','independent','adjudicate'])
        self.manager.command(self.db,dict(resume,action='pause'))
        self.manager.shutdown()
        self.manager=runs.Manager(supervised_agent=True)
        self.addCleanup(self.manager.shutdown)
        self.assertEqual(runs.activity(self.control)['runs'][0]['reviewRemaining'],1)
        self.manager.command(self.db,resume)
        paused=self.run_to_pause()
        self.assertEqual(paused['reviewRemaining'],0)
        self.assertIn('limit reached',paused['message'])
        self.assertEqual(self.control.execute('SELECT count(*) FROM field_work').fetchone()[0],2)
        calls=self.client.calls
        with self.assertRaisesRegex(ValueError,'limit'):
            self.manager.command(self.db,resume)
        # Simulate a crash after the last durable result but before the pause.
        with self.control:
            self.control.execute("UPDATE runs SET status='queued'")
        again=self.run_to_pause()
        self.assertEqual(self.client.calls,calls)
        self.manager.command(self.db,dict(resume,reviewSnapshot=again['updated'],reviewLimit=0))
        self.assertIsNone(runs.activity(self.control)['runs'][0]['reviewRemaining'])

    def test_increase_while_last_document_finishes_then_extend_again(self):
        self.manager.command(self.db,start())
        self.client.fail='pause second'
        paused=self.run_to_pause()
        self.client.fail=None
        resume=dict(action='resume',id=1,city='Ashdod')
        self.manager.command(self.db,dict(resume,reviewSnapshot=paused['updated'],reviewLimit=1))
        increase=dict(action='increaseLimit',id=1,city='Ashdod',previousLimit=1,additional=1)
        for n in (True,0,-2,1.5,'2',None):
            with self.assertRaises(ValueError):
                self.manager.command(self.db,dict(increase,additional=n))
        original=self.manager.unit
        def finish(*args):
            state=original(*args)
            self.manager.command(self.db,increase)
            with self.assertRaisesRegex(ValueError,'changed'):
                self.manager.command(self.db,increase)
            return state
        with patch.object(self.manager,'unit',finish):
            self.manager.tick(self.control)
        job=runs.activity(self.control)['runs'][0]
        self.assertEqual((job['status'],job['reviewRemaining']),('queued',1))
        paused=self.run_to_pause()
        self.assertEqual(paused['reviewRemaining'],0)
        with self.assertRaises(ValueError):
            self.manager.command(self.db,dict(increase,previousLimit=2))
        calls=self.client.calls
        self.manager.command(self.db,dict(resume,reviewSnapshot=paused['updated'],reviewLimit=1))
        self.assertEqual(self.client.calls,calls)
        paused=self.run_to_pause()
        self.assertEqual(paused['reviewRemaining'],0)
        self.assertEqual(runs.completed_reviews(self.control,1),3)
        proposals=list(self.db.execute('SELECT item,signature FROM merge_proposals ORDER BY item'))
        self.assertTrue(proposals)
        self.manager.command(self.db,dict(action='deleteWork',id=1,city='Ashdod',targets={'1':'paused'},confirm=True))
        self.assertEqual(runs.activity(self.control)['runs'],[])
        self.assertEqual(proposals,list(self.db.execute('SELECT item,signature FROM merge_proposals ORDER BY item')))
        self.assertEqual(runs.completed_reviews(self.control,1),3)

    def test_group_continue_changes_only_requested_limits(self):
        result=self.manager.command(self.db,dict(start(),cities=['Ashdod','Karmiel']))
        self.assertEqual(len(result['ids']),2)
        batch=result['batch']
        self.manager.command(self.db,dict(action='pause',batch=batch))
        jobs=runs.activity(self.control)['runs']
        changes={str(j['id']):dict(reviewLimit=n,reviewSnapshot=j['updated']) for n,j in enumerate(jobs,1)}
        resume=dict(action='resume',batch=batch)
        with self.assertRaisesRegex(ValueError,'changed'):
            self.manager.command(self.db,dict(resume,reviewLimits={**changes,'999':dict(reviewLimit=5)}))
        self.assertTrue(all(j['status']=='paused' and j['reviewRemaining'] is None
                            for j in runs.activity(self.control)['runs']))
        self.manager.command(self.db,dict(resume,reviewLimits=changes))
        for j in runs.activity(self.control)['runs']:
            self.assertEqual(j['reviewRemaining'],changes[str(j['id'])]['reviewLimit'])
        self.assertEqual(self.client.calls,0)

    def test_failed_original_counts_towards_limit(self):
        self.manager.command(self.db,start())
        self.client.fail='pause'
        paused=self.run_to_pause()
        i=self.control.execute('select item from field_work').fetchone()[0]
        with closing(L.connect(check.A.managed_path(i))) as worker,worker:
            worker.execute("update requests set answer='{}' where state='done'")
        self.client.fail=None
        self.manager.command(self.db,dict(action='resume',id=1,city='Ashdod',reviewSnapshot=paused['updated'],reviewLimit=1))
        self.assertEqual(self.run_to_pause()['reviewRemaining'],0)
        self.assertEqual(L.get(self.db,'items',i)['stage'],'failed')
        self.assertEqual(self.client.calls,1)
