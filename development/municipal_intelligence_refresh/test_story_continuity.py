"""The search browser and arrival logic, exercised with inert fixtures."""
import unittest
from types import SimpleNamespace
from municipal_research.stories import followup, discovery, study, editorial, reading

class Study:
    def __init__(self):
        self.limits=dict(documents=8,pages=16,characters=80000,searches=4,topics=5,images=6)
        handles={'aaa111234':'a','def456789':'b','cce123999':'c'}
        text={'a':{i:'Unrelated text'for i in range(1,61)},'b':{1:'alpha'},'c':{1:''}}
        text['a'][51]='alpha'
        text['a'][35]='א ל פ א'
        self.inv=SimpleNamespace(handles=handles,text=text,listings={},
            docs={d:{'sha':h}for h,d in handles.items()},state={k:dict(allowed=list(v),total=len(v),
                searchable=[i for i,t in v.items()if t])for k,v in text.items()})
        self.history={}
        self.replies=[]
        self.seen=[]
    def keep(self,key,data):
        self.history[key]=data
        return study.digest(data)
    def live(self):
        pass
    def ask(self,role,prompt,inputs,schema,images=None):
        self.seen.append((role,inputs))
        return self.replies.pop(0)


def selection(d,n):
    return dict(open=[dict(doc=d,pages=n)],searches=[],reason='fixture')


class Continuity(unittest.TestCase):
    def setUp(self):
        self.case=Study()
        self.browser=discovery.Browser(self.case.inv)
        self.origin=dict(inspected=[dict(doc='ddef4567',physical=1)],
                         checked={'k':dict(pages=[dict(sha='def456789',physical=1)],
                                   english='Vehicle timetable',limits='Only a heading')},
                         gaps=['Missing context'],leads=[dict(doc='daaa1112',pages=[51])])
    def test_keep_displaced_lead(self):
        self.case.replies=[dict(searches=[]),selection('daaa1112',[51])]
        item=followup.reopen(self.case,self.browser,'alpha',self.origin)
        self.assertEqual([(x['sha'],x['physical'])for x in item['pages']],[('aaa111234',51)])
        never_opened=self.case.seen[0][1]['notebook'][0]
        self.assertEqual(list(never_opened['previously_considered']),['51'])
        self.assertNotIn('cards',self.case.seen[0][1])
    def test_researcher_can_change_the_unread_set_after_checking_originals(self):
        from unittest.mock import patch
        c=self.case
        c.active=set()
        c.root=None
        for obj in c.inv.docs.values():obj['grant']='example'
        first=dict(passages=[dict(pages=['I1'],original='test',english='See schedule',limits='No date')],
                   unresolved=['Schedule on a different page'],reason='test')
        later=dict(passages=[dict(pages=['I1'],original='test',english='Schedule agreed',limits='')],
                   unresolved=[],reason='test')
        opening='daaa1112'
        c.limits.update(searches=2,pages=2)
        c.replies=[dict(searches=[]),dict(selection(opening,[51,2]),read_first=1),first,first,
                   selection(opening,[51,35]),later,later]
        def image(root,doc,n,*_):
            return b'fixture',dict(sha=doc['sha'],image='stub',physical=n)
        with (patch.object(reading.evidence,'render',side_effect=image),
              patch.object(editorial,'prepare',return_value=({}, {}, []))as compose):
            got=study.story(c,self.browser,'timetable','s1',[opening])
        self.assertEqual([p['physical']for p in got['selection']['pages']],[51,35])
        self.assertEqual([v['english']for v in compose.call_args.args[2].values()],['See schedule','Schedule agreed'])
        self.assertEqual([r for r,v in c.seen],['investigate','select','original','original',
                                                 'supporting context','original','original'])
        request=c.seen[4][1]
        self.assertEqual(request['readings'][0]['evidence'],'See schedule')
        self.assertEqual(request['gaps'][0]['images'],{'I1':[opening,51]})
        self.assertEqual(request['provisional'],[[opening,2]])
        self.assertEqual(request['remaining_pages'],1)
        self.assertEqual([p[1]['pages'][0]['physical']for p in c.seen if p[0]=='original'],[51,51,35,35])
        self.assertLessEqual(sum(r in ('select','supporting context')for r,_ in c.seen),c.limits['searches'])
        self.assertFalse(c.replies)
        groups=followup.image_groups('s1',got['selection']['pages'],6,first=1)
        self.assertEqual(groups,{'s1.pending.read.1':{'I1':[opening,51]},'s1.read.1':{'I1':[opening,35]}})
        fields={k:study.digest(v)for k,v in c.history.items()if k.startswith('s1.pending.read.')}
        info,pages,unconfirmed=followup.closed_groups(lambda k:c.history['s1.'+k],'s1',got['selection']['pages'],
            6,dict(pages=[dict(doc=opening,physical=35)]),fields,first=1)
        self.assertEqual(len(info['checked']),1)
        self.assertEqual(pages,c.history['s1.first_pages'])
        self.assertEqual(unconfirmed,[dict(doc=opening,physical=35)])

    def test_no_second_choice_when_finished_or_out_of_search_rounds(self):
        doc='daaa1112'
        self.case.limits.update(searches=2,pages=2)
        self.case.replies=[dict(searches=[]),dict(selection(doc,[2,3]),read_first=2),selection(doc,[1,4])]
        pick=self.browser.choose(self.case,'roads',[doc],adaptive=True)
        self.assertEqual([p['physical']for p in pick['pages']],[1,4])
        self.assertNotIn('checkpoint',pick)
        self.assertTrue(self.case.seen[2][1]['corrections'])
        self.case.replies=[dict(searches=[]),dict(selection(doc,[1,2]),read_first=0)]
        self.assertNotIn('checkpoint',self.browser.choose(self.case,'ships',[doc],adaptive=True))
        self.assertEqual(len(self.case.seen),5)

    def test_first_set_leaves_unresolved_evidence_excluded(self):
        doc='daaa1112'
        self.case.limits.update(pages=2,documents=1)
        first=dict(doc=doc,physical=51,sha='aaa111234')
        selected=dict(pages=[first],plan='open',gaps=[])
        before=dict(checked={},gaps=[],inspected=[],proposed=[],leads=[dict(doc='ddef4567',pages=[1])])
        self.case.replies=[dict(open=[dict(doc=doc,pages=[51,1,2]),dict(doc='ddef4567',pages=[1])],reason='more')]
        more=followup.context_pages(self.case,self.browser,'station',before,selected,{},['uncertain'],'s2')
        self.assertEqual([v['physical']for v in more],[1])
        self.assertEqual(len(selected['gaps']),2)
        self.assertFalse(self.case.seen[-1][1]['readings'])
        _,inspected,blocked=followup.closed_groups(None,'s2',[first],6,dict(pages=[dict(doc=doc,physical=51)]),{},1)
        self.assertEqual(inspected,[])
        self.assertEqual(blocked,[dict(doc=doc,physical=51)])
    def test_gaps_keep_their_original_page_ids(self):
        pages=[dict(doc='daaa1112',physical=n,sha='aaa111234')for n in (9,7,8)]
        grouped=followup.image_groups('s1',pages,2)
        prior=dict(self.origin,groups=grouped,inspected=pages,gaps=[
            dict(group=f's1.read.{n}',gap='I1 needs context')for n in (1,2)])
        library,readings,gaps=followup.notebook(self.browser,prior)
        self.assertEqual([v['images']['I1']for v in gaps],[['daaa1112',7],['daaa1112',9]])
        self.assertEqual(set(library[0]['neighbors']),{'1','6','10'})
        self.assertEqual(set(library[0]['previously_considered']),{'51'})
    def test_disallowed_page_returns_to_researcher(self):
        self.case.replies=[dict(searches=[]),selection('ddef4567',[1]),selection('daaa1112',[2,51])]
        item=followup.reopen(self.case,self.browser,'alpha',self.origin)
        self.assertEqual([r['physical']for r in item['pages']],[2,51])
        self.assertIn('Already read',self.case.seen[-1][1]['corrections'][0])
    def test_horizon(self):
        prior=discovery.Browser(self.case.inv,blocked=['aaa111234'])
        self.assertEqual(set(prior.docs),{'ddef4567'})
        query=[dict(terms=['אלפא'],offset=0)]
        self.assertEqual(prior.panel(query)['cards'],[])
        self.assertEqual(self.browser.panel(query)['cards'][0]['matches'],{'35':'א ל פ א'})
    def test_unconfirmed_group_cannot_be_resubmitted(self):
        p=dict(doc='daaa1112',physical=51)
        gap=dict(pages=[p])
        def field(key):self.fail('No evidence exists')
        info,inspected,excluded=followup.closed_groups(field,'s1',[dict(p,sha='aaa111234')],6,gap,{})
        self.assertEqual((info['checked'],inspected,excluded),({},[],[p]))
        self.case.replies=[dict(searches=[]),selection(p['doc'],[51]),selection(p['doc'],[50,52])]
        answer=followup.reopen(self.case,self.browser,'alpha',dict(self.origin,excluded=excluded))
        self.assertEqual([x['physical']for x in answer['pages']],[50,52])
        self.assertIn('Unavailable page',self.case.seen[-1][1]['corrections'][0])
        with self.assertRaises(ValueError):
            followup.closed_groups(field,'s1',[dict(p,sha='aaa111234')],6,dict(pages=[]),{})
    def test_large_arrival(self):
        self.case.replies=[dict(searches=[dict(terms=['alpha'],offset=0)]),selection('daaa1112',[1,51])]
        item=study.incoming(self.case,'alpha',['aaa111234'],'test')
        self.assertEqual([p['physical']for p in item],[1,51])
        self.assertNotIn('ddef4567',str(self.case.seen))
    def test_missing_plan_is_never_resubmitted(self):
        self.case.replies=[selection('daaa1112',[51])]
        result=followup.reopen(self.case,self.browser,'alpha',dict(self.origin,skip_planning=True))
        self.assertEqual([call[0] for call in self.case.seen],['follow leads'])
        self.assertEqual(result['pages'][0]['physical'],51)
    def test_rate_limit_keeps_prior_request_without_reasking(self):
        prior=dict(self.origin,pending_pages_only=True,excluded=[dict(doc='daaa1112',physical=52)])
        prior['leads']=prior['leads']+[dict(doc='daaa1112',pages=[51,52]),dict(doc='ddef4567',pages=[1])]
        answer=followup.reopen(self.case,self.browser,'alpha',prior)
        self.assertEqual([x['physical'] for x in answer['pages']],[51])
        self.assertFalse(self.case.seen)
        self.assertFalse(followup.context_pages(self.case,self.browser,'alpha',prior,answer,{},[],'t'))
        self.assertFalse(self.case.seen)
        self.case.replies=[selection('daaa1112',[50,51,52,53])]
        more={'B':dict(english='Something new',limits='',pages=[dict(sha='aaa111234',physical=51)])}
        extra=followup.context_pages(self.case,self.browser,'alpha',prior,answer,more,[],'t')
        self.assertEqual([x['physical']for x in extra],[50,53])
        self.assertEqual([x[0]for x in self.case.seen],['supporting context'])
    def test_no_artificial_pause_and_the_signed_turn_limit_still_applies(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock, patch
        from municipal_research import coordinator, contracts, ledger
        from municipal_research.stories import runtime
        with TemporaryDirectory() as directory, patch('time.sleep',side_effect=AssertionError('Unscheduled pause')):
            case=runtime.Study.__new__(runtime.Study)
            case.root,case.job,case.scope=Path(directory),'test',{}
            case.limits=dict(runtime.LIMITS,turns=41)
            case.tokens=case.views=0
            case.check,case.live=Mock(),Mock()
            case.grant,case.provider,case.simulator=True,'fixture',None
            case.preflight=Mock()
            ledger.initialize(case.root)
            with ledger.db(case.root,True) as db:
                db.execute("insert into jobs values('test','snapshot','{}','running','')")
            schema=contracts.obj(assignment=contracts.STR,reason=contracts.STR)
            for n in range(1,42):
                case.seq=n
                packet=dict(assignment=str(n),reason='Fixture response')
                case.preflight.research.return_value=(contracts.encode(packet),{'totalTokens':1})
                self.assertEqual(case.dispatch(packet,{},'text',schema),packet)
            case.seq=42
            with self.assertRaisesRegex(coordinator.Stop,'Turn or token limit'):
                case.dispatch(dict(assignment='42'),{},'text',schema)
            self.assertEqual(case.preflight.research.call_count,41)
            self.assertEqual(case.tokens,41)
            with ledger.db(case.root) as db:
                self.assertEqual(db.execute("select count(*) from turns where state='returned'").fetchone()[0],41)
    def test_notice_is_bound_to_a_single_existing_stream(self):
        from municipal_research.preflight.transport import provider_notice
        receipt=dict(thread=dict(id='thread'),submitted=True)
        args=dict(threadId='thread',turnId='one',willRetry=True,
                  error=dict(codexErrorInfo={'responseStreamConnectionFailed':{}},message='confidential details'))
        for extra in ({'willRetry':False},{'turnId':'foreign'},{'threadId':'other'},{'error':{'codexErrorInfo':'unauthorized'}},
                      {'error':{'codexErrorInfo':'usageLimitExceeded'}},{'error':{'codexErrorInfo':'other'}}):
            self.assertFalse(provider_notice(args|extra,receipt.copy(),active_turn='one',allow=True))
        for k in ('usage_seen','answer_seen'):
            self.assertFalse(provider_notice(args,receipt|{k:True},active_turn='one',allow=True))
        self.assertFalse(provider_notice(args,receipt.copy(),active_turn='one'))
        for expected in (True,True,False):
            self.assertEqual(provider_notice(args,receipt,active_turn='one',allow=True),expected)
        self.assertNotIn('confidential',str(receipt))
    def test_403_allows_native_reconnect_and_records_only_safe_indicators(self):
        from municipal_research.preflight.transport import provider_notice
        params=dict(threadId='thread',turnId='one',willRetry=True,error=dict(
            codexErrorInfo={'responseStreamDisconnected':{'httpStatusCode':403}},
            message='reconnecting 2/5 confidential',additionalDetails='Forbidden cf-ray: private-id'))
        for denied in (False,True):
            log=dict(thread=dict(id='thread'),submitted=True,egress=['denied'] if denied else [])
            self.assertEqual(provider_notice(params,log,active_turn='one',allow=True,observe_throttle=True),
                             not denied)
            notice=log['client_notices'][0]
            self.assertEqual(notice['indicators'],['forbidden','cf-ray'])
            self.assertEqual(notice['tunnel_denial_seen'],denied)
            self.assertNotIn('confidential',str(log))
            self.assertNotIn('private-id',str(log))
        for detail in ('server_is_overloaded','model_overloaded','rate_limit_exceeded'):
            log=dict(thread=dict(id='thread'),submitted=True)
            msg=params|dict(error=params['error']|dict(additionalDetails=detail))
            self.assertTrue(provider_notice(msg,log,active_turn='one',allow=True),detail)
        for detail in ('permission_denied','access denied','challenge','invalid_token','token_expired',
                       'insufficient_quota','account_deactivated','Retry-After: 30','X-Should-Retry:false'):
            log=dict(thread=dict(id='thread'),submitted=True)
            msg=params|dict(error=params['error']|dict(additionalDetails=detail))
            self.assertFalse(provider_notice(msg,log,active_turn='one',allow=True),detail)

    def test_403_cannot_reopen_a_turn_or_exceed_reconnect_limit(self):
        from municipal_research.preflight.transport import provider_notice
        notice=dict(threadId='t',turnId='a',willRetry=True,error=dict(
            codexErrorInfo={'responseStreamDisconnected':{'httpStatusCode':403}},
            message='Reconnecting... 2/5'))
        receipt=dict(thread=dict(id='t'),submitted=True)
        for change in (dict(threadId='foreign'),dict(turnId='b'),dict(willRetry=False)):
            self.assertFalse(provider_notice(notice|change,receipt.copy(),active_turn='a',allow=True))
        for state in (dict(submitted=False),dict(usage_seen=True),dict(answer_seen=True),dict(terminal='failed')):
            self.assertFalse(provider_notice(notice,receipt|state,active_turn='a',allow=True))
        self.assertFalse(provider_notice(notice,receipt.copy(),active_turn='a'))
        for expected in [True]*5+[False]:
            self.assertEqual(provider_notice(notice,receipt,active_turn='a',allow=True),expected)

    def test_429_is_terminal_even_if_the_client_would_reconnect(self):
        from municipal_research.preflight.transport import provider_notice
        for detail,want in [('Retry-After: 120\r\n',120),('Retry-After: 987654321',None),('private 123',None)]:
            log=dict(thread=dict(id='thread'),submitted=True)
            args=dict(threadId='thread',turnId='one',willRetry=True,error=dict(
                 codexErrorInfo={'responseStreamDisconnected':{'httpStatusCode':429}},
                 message='Reconnecting private user text',additionalDetails=detail+'\n{"type":"rate_limit_exceeded","token":"private"}'))
            self.assertFalse(provider_notice(args,log,active_turn='one',allow=True))
            notice=log['client_notices'][0]
            self.assertEqual(notice.get('retry_after_seconds'),want)
            self.assertEqual(notice['limits'],['rate_limit_exceeded'])
            self.assertNotIn('private',str(log))
    def test_editorial_stream_can_finish_on_the_same_turn_after_a_bare_429(self):
        from municipal_research.preflight.transport import provider_notice
        notice=dict(threadId='t',turnId='a',willRetry=True,error=dict(
            codexErrorInfo={'responseStreamDisconnected':{'httpStatusCode':429}},
            message='Reconnecting confidential data'))
        def observe(record,params=notice,**options):
            return provider_notice(params,record,active_turn='a',
                                   **(dict(allow=True,observe_throttle=True)|options))
        receipt=dict(thread=dict(id='t'),submitted=True)
        for opt in [dict(allow=False),dict(observe_throttle=False)]:
            self.assertFalse(observe(receipt.copy(),**opt))
        for change in [dict(threadId='other'),dict(turnId='other'),dict(willRetry=False),
                       dict(error=dict(codexErrorInfo={'httpConnectionFailed':{'httpStatusCode':429}}))]:
            self.assertFalse(observe(receipt.copy(),notice|change))
        for state in [dict(submitted=False),dict(usage_seen=True),dict(answer_seen=True),dict(terminal='failed')]:
            self.assertFalse(observe(receipt|state))
        for detail in ['Retry-After: 12','retry-after: Fri, 11 Jun 2032 00:00:00 GMT',
                       'rate limit exceeded','{"code":"usage_limit_reached"}','insufficient_quota',
                       '{"code":"usage_limit_exceeded"}','{"code":"credit_balance_exhausted"}',
                       '{"retry_after":30}','x-should-retry: false','slow_down']:
            self.assertFalse(observe(receipt.copy(),notice|dict(error=notice['error']|dict(additionalDetails=detail))))
        # The app-server owns bounded native reconnects on this same turn.
        # Its willRetry flag remains true until it gives up or completes.
        for attempt in range(1,6):
            reconnect=notice|dict(error=notice['error']|dict(message=f'Reconnecting... {attempt}/5'))
            self.assertTrue(observe(receipt,reconnect))
        self.assertEqual(receipt['client_notices'][-1]['retry_attempt'],5)
        self.assertEqual(receipt['client_notices'][-1]['retry_limit'],5)
        self.assertFalse(observe(receipt,notice|dict(willRetry=False)))
        self.assertNotIn('confidential',str(receipt))

    def test_historical_transport_is_data_only_and_requires_closed_unchanged_records(self):
        import sqlite3
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import story_review as review
        from municipal_research import contracts
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            case=root/'case'
            case.mkdir()
            transport=root/'operator/worker/development/municipal_intelligence_refresh/municipal_research/preflight/transport.py'
            transport.parent.mkdir(parents=True)
            transport.write_text('raise AssertionError("never import this file")')
            transport.chmod(0o400)
            saved=transport.parent.parent/'worker.py'
            saved.write_text('raise AssertionError("no execution during review")')
            saved.chmod(0o400)
            old=dict(contracts.DEFINITION['implementation'])
            old['worker.py']=review.permit.file_sha(saved)
            spec=dict(contracts.DEFINITION,transport=review.permit.file_sha(transport),implementation=old)
            scope=dict(contract=review.digest(spec),implementation=review.runtime.code(),synthetic=False,
                       workflow='stories',desk='private',mode='A')
            key=review.digest([4100,scope])
            revoked=root/(key+'.revoked')
            with closing(sqlite3.connect(case/'research.sqlite3')) as db,patch.object(review,'approval_records',return_value=root):
                db.executescript("create table jobs(id,scope,state);create table contracts(id,body);")
                db.execute("insert into contracts values(?,?)",(scope['contract'],review.encode(spec)))
                db.execute("insert into jobs values(?,?,'review')",(key,review.encode(scope)))
                with self.assertRaises((ValueError,FileNotFoundError)):
                    review.job_info(db)
                revoked.touch(mode=0o600)
                self.assertEqual(review.job_info(db),(key,scope,'review'))
                for state in ['queued','running']:
                    db.execute("update jobs set state=?",(state,))
                    with self.assertRaisesRegex(ValueError,'Different research contract'):
                        review.job_info(db)
                db.execute("update jobs set state='submission_unknown'")
                self.assertEqual(review.job_info(db)[2],'submission_unknown')
                original=saved.read_bytes()
                saved.chmod(0o600)
                saved.write_text('swapped')
                with self.assertRaisesRegex(ValueError,'historical model binding'):
                    review.job_info(db)
                saved.write_bytes(original)
                transport.chmod(0o600)
                transport.write_text('altered')
                with self.assertRaisesRegex(ValueError,'recorded transport'):
                    review.job_info(db)

    def test_withheld_when_no_text(self):
        self.assertEqual(study.incoming(self.case,'x',['cce123999'],'x'),[])
        self.assertIn('x.pending',self.case.history)
        self.assertFalse(self.case.seen)
    def test_earlier_records_also_matter(self):
        prior=self.origin['checked']
        fresh={'k2':dict(english='A different action',limits='',pages=[dict(sha='aaa111234',physical=5)])}
        unchanged=dict(change='no material change',support=[],reason='Not connected')
        changed=dict(change='new evidence',support=['E1'],reason='Earlier schedule')
        self.case.replies=[unchanged,unchanged]
        self.assertEqual(study.impact(self.case,'alpha',prior,fresh,'u'),'no material change')
        self.assertEqual(len(self.case.seen),2)
        packet=self.case.seen[-1][1]
        self.assertFalse(set(packet['incoming']) & set(packet['prior']))
        self.case.replies=[changed,unchanged,changed]
        self.assertEqual(study.impact(self.case,'alpha',prior,fresh,'r'),'new evidence')
        self.case.replies=[unchanged,changed,dict(changed,support=['PE1'])]
        self.assertEqual(study.impact(self.case,'alpha',prior,fresh,'t'),'uncertain')
    def test_unprompted_archive(self):
        answer=dict(subjects=[dict(topic='alpha',documents=['daaa1112'],reason='check')])
        self.case.replies=[answer,answer]
        result=self.browser.unprompted(self.case,1)
        self.assertEqual(result,{'alpha':['daaa1112']})
        first=self.case.seen[0][1]
        self.assertEqual(set(first),{'documents','maximum'})
        self.assertEqual([x['doc']for x in first['documents']],list(self.browser.docs))
        self.assertNotIn('dcce1239',str(self.case.seen))
    def test_unknown_sources_do_not_become_new_subjects(self):
        answer=dict(subjects=[dict(topic='bad',documents=['dUnknown'],reason='no')])
        self.case.replies=[answer,answer]
        self.assertFalse(self.browser.unprompted(self.case,1))
    def test_restore_selection_order_from_survey(self):
        import sqlite3,json
        from contextlib import closing
        survey=dict(role='browse',documents=[dict(doc=k)for k in self.browser.docs])
        picked=dict(subjects=[dict(topic=t,documents=[d,'dUnknown'])for t,d in
                      [('Zebra','daaa1112'),('Apple','ddef4567'),('Zebra','ddef4567')]])
        scope=dict(topics=[],phase='discovery',arrivals=[],limits=self.case.limits)
        registered={'Apple':['ddef4567'],'Zebra':['daaa1112']}
        with closing(sqlite3.connect(':memory:'))as db:
            db.execute('create table turns(seq int,packet text,result text,state text)')
            for i,(packet,data) in enumerate([(survey,{}),(dict(role='choose subjects'),picked)]):
                db.execute('insert into turns values(?,?,?,?)',(i,json.dumps(dict(packet=packet)),json.dumps(data),'returned'))
            self.assertEqual(list(followup.discovery_order(db,scope,registered)),['Zebra','Apple'])
            for bad in [dict(registered,Apple=['daaa1112']),dict(registered,Extra=['ddef4567'])]:
                with self.assertRaises(ValueError):followup.discovery_order(db,scope,bad)
            with self.assertRaises(ValueError):followup.discovery_order(db,dict(scope,continuation='prior'),registered)
            db.execute("update turns set state='submitted' where seq=1")
            with self.assertRaises(ValueError):followup.discovery_order(db,scope,registered)
    def test_discovery_hand_off_does_not_survey_again(self):
        import tempfile
        from pathlib import Path
        from municipal_research.stories import sources
        queue=[['Zebra',['daaa1112']],['Apple',['ddef4567']]]
        with tempfile.TemporaryDirectory()as path:
            self.case.root=Path(path).resolve()
            self.case.limits['topics']=2
            def deliver(**changed):
                data=dict(dict(snapshot='xyz',pending=queue,items={}),**changed)
                self.case.scope=dict(phase='discovery',topics=[],snapshot='xyz',continuation=study.digest(data))
                p=Path(path)/'checked.json'
                p.unlink(missing_ok=True)
                sources.save(p,data)
                return study.subjects_for(self.case,self.browser)
            self.assertEqual(list(deliver().items()),[tuple(x)for x in queue])
            self.case.scope['continuation']='changed'
            with self.assertRaises(ValueError):study.subjects_for(self.case,self.browser)
            for bad in [dict(items={'labels':['expectation']}),dict(snapshot='new'),
                        dict(pending=queue[:1]*2),dict(pending=[queue[0],['Unknown',['other']]])]:
                with self.assertRaises(ValueError):deliver(**bad)
            self.assertEqual(self.case.seen,[])
if __name__=='__main__':unittest.main()
