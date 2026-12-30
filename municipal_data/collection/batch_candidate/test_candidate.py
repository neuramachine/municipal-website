"""Public-domain synthetic text only. No API, Codex, publisher or live database access."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ledger as L
from . import workflow as W, evidence as E, store as S, report as R, quality as Q, contract as C
from .transport import RemoteError

TEXT='Example Borough held its Council meeting on 2025-06-12. The library will host a reading programme.'


def packet(i):
    return dict(bound=dict(id=i,city='Example Borough',sha=E.digest(i),published=None,archive=None),
                format='.pdf',coverage=dict(sampled=False,units=1),spans={'p1.001':TEXT},
                images={},proof_needed=True,excerpts={'1':TEXT},original_text='',defects=[],sheets={},
                proof_images={'p1.image':'fixture'},atoms={'a':dict(unit=1,refs=['p1.001'])},
                sections={'s0001':dict(keys=['a'],context=[],metadata=True)})


def read():
    values=dict(decision='retain',municipality='Example Borough',publisher='Example Borough',
                relationship='municipal',role='council_minutes',date='meeting:2025-06-12',purpose='Reading programme',subtype='meeting',
                title='Council meeting',topic='culture')
    return dict(claims=[dict(field=k,value=v,source='p1.001',quote='',reason='Council discusses reading') for k,v in values.items()],
                reason='The council met to discuss the reading programme.',uncertain=[],
                coverage=[dict(unit='a',source='p1.001',status='topic',topics=['culture'],reason='Reading programme')],
                visuals=[])


class Fake:
    def __init__(self):
        self.files={}
        self.jobs={}
        self.deleted=[]
        self.approved=True
        self.lose_upload=self.lose_submit=self.fail_delete=False
        self.bad=self.missing=False
        self.requests=[]
        self.refuse=0

    def count(self,body):
        if self.refuse:
            self.refuse-=1
            raise RemoteError(400,'unsupported_file')
        return 1000

    def upload(self,job,data):
        key='file_'+job
        assert key not in self.files
        self.files[key]=data
        if self.lose_upload:
            self.lose_upload=False
            raise TimeoutError('Lost upload acknowledgement')
        return key

    def recover(self,name,file):
        return 'batch_'+name if file else 'file_'+name

    def submit(self,name,file):
        key='batch_'+name
        assert key not in self.jobs
        self.jobs[key]=dict(id=key,input_file_id=file,metadata={'desk_candidate':name},
                            status='completed',output_file_id='output_'+name)
        lines=[]
        for n,line in enumerate(self.files[file].splitlines()):
            request=json.loads(line)
            self.requests.append(request)
            body=request['body']
            stage=body['text']['format']['name'][7:]
            answer=read()
            if stage in C.READS:
                data=json.loads(body['input'][0]['content'][0]['text'])
                if 'target' not in data:
                    unit,atom=data['assigned'][0]
                    answer['claims']=answer['claims'][-1:]
                    answer['claims'][0]['source']=atom['refs'][0]
                    answer['coverage'][0].update(unit=unit,source=atom['refs'][0])
            if stage=='proof':
                answer={'1':dict(finding='faithful' if self.approved else 'ocr',observation='Library row')}
            if stage=='adjudicate':
                answer={'c0':dict(choice='unsupported',reason='No such topic')}
            if stage=='independent' and getattr(self,'disagree',False):
                answer['claims'].append(dict(field='topic',value='education',quote='',reason='Reading programme',
                                             source='p1.001'))
                answer['coverage'][0]['topics'].append('education')
            if n==0 and self.bad:
                answer={}
            if n==0 and self.missing:
                self.jobs[key]['status']='expired'
                continue
            out=dict(status='completed',model=body['model'],
                     output=[dict(type='message',content=[dict(type='output_text',text=L.encode(answer))])],
                     usage=dict(input_tokens=900,output_tokens=100,input_tokens_details=dict(cached_tokens=50,cache_write_tokens=0,cache_write_tokens_details=dict(ttl_30m_tokens=0,ttl_12h_tokens=0))))
            lines.append(L.encode(dict(custom_id=request['custom_id'],response=dict(status_code=200,body=out))))
        self.files['output_'+name]='\n'.join(reversed(lines)).encode()
        if self.lose_submit:
            self.lose_submit=False
            raise TimeoutError('Lost batch acknowledgement')
        return self.jobs[key]

    def lookup(self,key):
        return self.jobs[key]

    def download(self,key):
        return self.files[key]

    def delete(self,key):
        if self.fail_delete:
            self.fail_delete=False
            raise RemoteError(503,'temporary')
        assert key in self.files and key not in self.deleted
        self.deleted.append(key)


class Pilot(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path=Path(self.dir.name)/'test.db'
        self.db=S.init(sqlite3.connect(self.path))
        self.addCleanup(lambda:self.db.close())
        self.api=Fake()
        running=patch.object(L,'running',lambda:None)
        running.start()
        self.addCleanup(running.stop)

    def start(self,n=1,budget=W.DOLLAR,config=None,partial=False):
        for i in range(1,n+1):
            p=packet(i)
            p['coverage']['sampled']=partial
            self.db.execute("insert into docs values(?,?,?,'ready',null,null)",(i,E.digest(p),L.encode(p)))
        self.db.commit()
        W.plan(self.db,config or W.models())
        W.authorize(self.db,budget)

    def run_ticks(self,n=6,run=True):
        for _ in range(n):
            W.tick(self.db,self.api,run,verify=lambda p:None)

    def states(self):
        return [r[0] for r in self.db.execute('select state from docs order by id')]

    def test_out_of_order_proof_and_no_duplicate(self):
        self.start(2)
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval']*2)
        self.assertEqual(len(self.api.requests),6)
        self.assertEqual(len(self.api.deleted),6)
        self.assertEqual(W.spent(self.db),6*W.cost('gpt-6.2-sol',900,100,50))
        self.assertEqual(R.report(self.db)['completion'],1)
        self.assertEqual(self.api.requests[0]['body']['input'],self.api.requests[2]['body']['input'])
        self.assertNotIn('output_text',L.encode(self.api.requests[2]['body']))
        self.assertFalse(json.loads(self.db.execute('select result from docs limit 1').fetchone()[0])['merge_authorized'])

    def test_missing_line_and_expiry(self):
        self.start(2)
        self.api.missing=True
        self.run_ticks(1)
        self.api.missing=False
        self.run_ticks()
        self.assertEqual(self.states(),['held','pending_approval'])
        self.assertEqual(R.report(self.db)['unreported_or_pending'],1)
        self.assertGreater(W.spent(self.db),W.reserve('gpt-6.2-sol',1000,3000))

    def test_malformed_output_does_not_block_neighbor(self):
        self.start(2)
        self.api.bad=True
        self.run_ticks(1)
        self.api.bad=False
        self.run_ticks()
        self.assertEqual(self.states(),['held','pending_approval'])

    def test_dispute_rejects_incidental_topic(self):
        self.start()
        self.api.disagree=True
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval'])
        self.assertEqual(len(self.api.requests),4)
        judge=self.api.requests[2]['body']
        self.assertNotIn('input_image',L.encode(judge))
        self.assertNotIn('proposed_initial_answer',L.encode(judge))
        self.assertEqual(json.loads(self.db.execute('select result from docs').fetchone()[0])['label']['topics'],['culture'])

    def test_proof_rejected(self):
        self.start()
        self.api.approved=False
        self.run_ticks()
        self.assertEqual(self.states(),['held'])
        self.assertIn('did not match',self.db.execute('select detail from docs').fetchone()[0])

    def test_suspect_partial(self):
        self.start(partial=True)
        self.run_ticks()
        self.assertEqual(self.states(),['held'])
        self.assertEqual(len(self.api.requests),0)

    def test_interrupted_upload_and_submit(self):
        self.start()
        self.api.lose_upload=self.api.lose_submit=True
        with self.assertRaises(TimeoutError):
            self.run_ticks(1)
        for expected in ('uploading','submitting'):
            self.assertEqual(self.db.execute('select state from jobs').fetchone()[0],expected)
            self.db.close()
            self.db=S.init(sqlite3.connect(self.path))
            # The recovery loop logs individual network failures and continues.
            self.run_ticks(2)
        self.run_ticks(8)
        self.assertEqual(len(self.api.jobs),3)
        self.assertEqual(len(self.api.files),6)
        self.assertEqual(self.states(),['pending_approval'])

    def test_cleanup_retry_pause_and_poll(self):
        self.start()
        self.run_ticks(1)
        self.api.fail_delete=True
        with self.db:
            S.setting(self.db,'paused',True)
        self.run_ticks(1,False)
        self.assertEqual(R.report(self.db)['undeleted_files'],1)
        self.run_ticks(2)
        self.assertEqual(len(self.api.jobs),1)
        self.assertEqual(R.report(self.db)['undeleted_files'],0)
        with self.db:
            S.setting(self.db,'paused',False)
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval'])

    def test_exact_budget(self):
        self.start(2,budget=W.reserve('gpt-6.2-sol',1000,3000))
        self.run_ticks()
        self.assertEqual(len(self.api.requests),0)
        self.assertLessEqual(W.spent(self.db),S.setting(self.db,'limit'))
        with self.assertRaises(ValueError):
            W.authorize(self.db,W.DOLLAR)

    def test_source_changed_before_receipt(self):
        self.start()
        self.run_ticks(1)
        def mismatch(p):
            raise ValueError('Different bytes')
        W.tick(self.db,self.api,True,verify=mismatch)
        self.assertEqual(self.states(),['held'])
        self.assertGreater(W.spent(self.db),0)

    def test_model_freeze(self):
        self.start(config=W.models(reviewer='gpt-6.3-astra',review_effort='medium'))
        with self.assertRaises(ValueError):
            W.plan(self.db,W.models())
        self.run_ticks()
        self.assertEqual(self.api.requests[1]['body']['model'],'gpt-6.3-astra')
        self.assertEqual(self.api.requests[1]['body']['reasoning']['effort'],'medium')

    def test_bad_count(self):
        self.start(2)
        self.api.refuse=1
        self.run_ticks()
        self.assertEqual(self.states(),['held','pending_approval'])

    def test_rejection_cleans_input_without_reposting(self):
        self.start()
        with patch.object(self.api,'submit',side_effect=RemoteError(403,'restricted')):
            with self.assertRaises(RemoteError):
                self.run_ticks(1)
        self.run_ticks()
        self.assertEqual(self.states(),['held'])
        self.assertEqual(len(self.api.deleted),1)
        self.assertFalse(self.api.jobs)
        self.assertEqual(R.report(self.db)['reserved_including_usage_usd'],0)

    def test_partial_file_download_retry(self):
        self.start(2)
        self.run_ticks(1)
        job=next(iter(self.api.jobs.values()))
        job['error_file_id']='err_1'
        self.api.files['err_1']=b''
        download=self.api.download
        def fail_once(file):
            if file=='err_1':
                raise TimeoutError('Interrupted error-file read')
            return download(file)
        with patch.object(self.api,'download',side_effect=fail_once):
            self.run_ticks(1)
        self.assertEqual(len(self.api.jobs),1)
        self.assertFalse(self.api.deleted)
        self.run_ticks()
        self.assertEqual(self.states(),['pending_approval']*2)
        self.assertEqual(len(self.api.requests),6)
        self.assertEqual(len(self.api.deleted),7)

    def test_unreported_usage_keeps_reservation(self):
        self.start()
        self.run_ticks(1)
        key=next(iter(self.api.jobs.values()))['output_file_id']
        data=json.loads(self.api.files[key])
        del data['response']['body']['usage']
        self.api.files[key]=L.encode(data).encode()
        self.run_ticks()
        self.assertEqual(R.report(self.db)['unreported_or_pending'],1)
        self.assertEqual(W.spent(self.db),W.reserve('gpt-6.2-sol',1000,3000)+
                         2*W.cost('gpt-6.2-sol',900,100,50))

    def test_equivalent_and_unrelated_evidence(self):
        p=packet(1)
        answers={s:read() for s in C.READS}
        answers['initial']['claims'][-1]['value']='Culture'
        self.assertFalse(C.compare(p,answers,p['sections']['s0001'])[1])
        answers['independent']['claims'][-1]['quote']='Council meeting'
        self.assertIn('topic/culture',C.compare(p,answers,p['sections']['s0001'])[1])

    def test_frozen_request_changed(self):
        self.start()
        self.db.execute("UPDATE docs SET packet='{}'")
        self.db.commit()
        self.run_ticks()
        self.assertEqual(self.states(),['held'])
        self.assertFalse(self.api.jobs)

    def test_proof_omission(self):
        self.start()
        self.run_ticks(3)
        key=list(self.api.jobs.values())[-1]['output_file_id']
        data=json.loads(self.api.files[key])
        data['response']['body']['output'][0]['content'][0]['text']='{}'
        self.api.files[key]=L.encode(data).encode()
        self.run_ticks()
        self.assertEqual(self.states(),['held'])

    def test_common_topic_bad_citation_is_held(self):
        p=packet(1)
        answers={s:read() for s in C.READS}
        for r in answers.values():
            r['claims'].append(dict(field='topic',value='education',quote='not in source',
                                    reason='invalid',source='p1.001'))
        result=C.resolve(p,{'s0001':answers})
        self.assertEqual(result['state'],'held')
        self.assertIn('invalid references topic/education',result['label']['uncertainty'])

    def test_missing_date_preserves_supported_claims(self):
        p=packet(1)
        answers={s:read() for s in C.READS}
        for r in answers.values():
            r['claims']=[x for x in r['claims'] if x['field']!='date']
        result=C.resolve(p,{'s0001':answers})
        self.assertEqual(result['state'],'held')
        self.assertEqual(result['label']['topics'],['culture'])

    def test_complete_ranges_with_neighbors(self):
        doc=dict(extension='.pdf',sections={str(i):TEXT+str(i) for i in range(1,121)})
        spans,atoms,sections,_=E.structure(doc,{}, {},{}, {},{})
        self.assertEqual(len(atoms),120)
        self.assertEqual([k for v in sections.values() for k in v['keys']],list(atoms))
        self.assertEqual(len(sections['s0002']['context']),2)
        self.assertTrue(all(t in spans.values() for t in doc['sections'].values()))

    def test_scoring_requires_independence(self):
        pair={'sha256':'source','candidate':{'topic/culture':{}},'baseline':{'topic/culture':{}}}
        checks=dict(metadata=dict.fromkeys(('municipality','role','title','date'),True),
                    topics={'topic/culture':'culture'},citations={'topic/culture':True},false_approval=False)
        audit=dict(id=1,sha256='source',prediction_sha256=E.digest(pair),result='confirmed',
                   source_only=True,reviewer='fixture',source_reference='page 1',
                   independent_record='independent source receipt',reason='fixture',
                   reference_topics=['culture'],candidate=checks,baseline=checks)
        self.assertEqual(Q.summarize({1:pair},[audit])['candidate']['topic_recall'],1)
        audit['source_only']=False
        with self.assertRaises(ValueError):
            Q.summarize({1:pair},[audit])
