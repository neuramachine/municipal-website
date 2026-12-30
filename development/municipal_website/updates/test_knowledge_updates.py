"""Content-only checks. Do not touch private application workspaces."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import content_export
import knowledge_updates as updates


class OptionalReferenceTest(unittest.TestCase):
    def setUp(self):
        self.new=['arrival','second']
        self.old=['a','b','other']
        self.labels=dict(a='Road works 11/2026',b='תכנית חינוך',other='Road works 12/2026',
                         arrival='Updated ROAD WORKS 11-2026',second='תכנית חינוך – הבהרה')
        self.site=dict(issues=[dict(title='One')],events={
            k:dict(source=dict(sha=k),heading='same boilerplate') for k in self.old})
        self.catalogue={h:dict(listing=dict(title=title),words={'1':'regular page'})
                        for h,title in self.labels.items()}
        self.grants={h:dict(city=4100,owner=h,file=[1,2],uses=dict(research=True,inspect=True,model=True))
                     for h in self.old}
        self.before=dict(rows={h:dict(reader=True,owner=h,file=[1,2]) for h in self.old})
        self.after=deepcopy(self.before)

    def choose(self,groups=None,budget=80000):
        return updates.reference_candidates(self.site,groups or [[h] for h in self.new],
                 self.before,self.after,self.catalogue,self.grants,budget)

    def test_public_listing_leads_only_and_no_leak_between_arrivals(self):
        self.assertEqual(self.choose(),dict(a=0,b=1))
        self.assertFalse(self.choose(budget=1))
        self.catalogue['arrival']['listing']=None
        self.assertEqual(self.choose(),dict(b=1))
        self.catalogue['second']['listing']['title']='Unknown project'
        self.assertFalse(self.choose())

    def test_unavailable_sources_and_changed_records_do_not_enter(self):
        for change in [dict(withdrawn=True),dict(uses={'research':True,'inspect':True}),
                       dict(file=[0]),dict(city=1),dict(owner='different'),dict(pages={'inspect':[1]})]:
            with self.subTest(change=change),patch.dict(self.grants['a'],change):
                self.assertEqual(self.choose(),dict(b=1))
        self.after['rows']['a']['classification']='different'
        self.catalogue['b']['words']['1']='  '
        self.assertFalse(self.choose())

    def test_prior_overviews_and_answers_remain_navigable_without_timeline_entries(self):
        self.site['events']={}
        self.site['issues'][0]['source_checks']=[dict(sources=[dict(sha='a'),dict(url='website')])]
        self.site['questions']=[dict(parts=[dict(sources=[dict(sha='b')])])]
        self.assertEqual(self.choose(),dict(a=0,b=1))
        self.grants['a']['withdrawn']=True
        self.after['rows']['b']['classification']='changed'
        self.assertFalse(self.choose())

    def test_candidates_compete_for_room_without_displacing_arrivals(self):
        self.catalogue['other']['listing']['title']=self.labels['a']
        self.assertEqual(self.choose([['arrival']]),dict(a=0,other=0))
        for i in range(19):
            self.catalogue[str(i)]=dict(words={'1':'test'},listing=None)
        self.assertFalse(self.choose([['arrival']+[str(i) for i in range(18)]]))
        self.assertFalse(self.choose([['arrival']+[str(i) for i in range(19)]]))
        self.assertEqual(self.choose([['a','arrival','other']]),{})

    def test_optional_archive_ranking_is_bound_to_grants_and_arrival_order(self):
        self.site['events']={}
        self.catalogue['arrival']['listing']['title']='Roadworks alternative for 11/2026'
        def ranked():
            return updates.reference_candidates(self.site,[['arrival'],['second']],self.before,self.after,
                self.catalogue,self.grants,80000,archive={'a','b'})
        self.assertFalse(self.choose())
        self.assertEqual(ranked(),{'a':0,'b':1})
        self.grants['a']['uses']['model']=False
        self.assertEqual(ranked(),{'b':1})
        self.after['rows']['b']['owner']='changed'
        self.assertFalse(ranked())

    def test_untitled_original_is_an_optional_lead_from_native_text_only(self):
        self.site['events']={}
        self.catalogue['a']=dict(words={'1':'רשת תקשורת חדשה'},listing=None)
        self.catalogue['b']=dict(words={'1':'שירות נסיעות'})
        self.catalogue['arrival']=dict(words={'1':'הרשמה לשירות נסיעות'})
        self.catalogue['second']=dict(words={'1':'הקמת רשת תקשורת'})
        def ranked(budget=80000):
            return updates.reference_candidates(self.site,[['arrival'],['second']],self.before,
                self.after,self.catalogue,self.grants,budget,archive={'a','b'})
        self.assertEqual(ranked(),{'a':1,'b':0})
        self.assertFalse(ranked(1))
        self.grants['b']['withdrawn']=True
        self.assertEqual(ranked(),{'a':1})
        self.after['rows']['a']['file']=[5,6]
        self.assertFalse(ranked())

    def test_optional_native_matches_still_reserve_arrival_slots(self):
        for row in self.catalogue.values():
            row.pop('listing')
        self.assertEqual(len(updates.reference_candidates(self.site,[['arrival']],self.before,
             self.after,self.catalogue,self.grants,80000,archive=set(self.old))),2)

    def test_long_native_page_does_not_hide_an_earlier_original(self):
        self.catalogue['arrival']['words']={'1':'road works '*9000}
        self.catalogue['a']['words']={'1':'road works '*9000}
        def offered():
            return updates.reference_candidates(self.site,[['arrival']],self.before,self.after,
                   self.catalogue,self.grants,80000,archive={'a'})
        self.assertIn('a',offered())
        self.catalogue['a']['words']={str(i):'road' for i in range(1000)}
        self.assertNotIn('a',offered())

    def test_normal_preparation_enables_independent_findings_and_bounded_references(self):
        import content_actions, content_jobs
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as t, patch.object(content_jobs,'folder',return_value=Path(t)), \
              patch.object(content_jobs,'prepare') as prepare, patch.object(content_actions.editions,'current'):
            req=dict(action='prepare',selected=['new'],version='scan',view='edition',references=['untrusted'])
            content_actions.act('simulation',req)
            prepare.assert_called_once_with(Path(t),['new'],'scan','edition',knowledge=True,references=None)

    def test_source_preview_uses_the_bound_originals_and_refuses_changed_intake(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import content_jobs as jobs
        with TemporaryDirectory() as folder:
            job=Path(folder).resolve()
            case=job/'case'
            case.mkdir(mode=0o700)
            (job/'operator').mkdir(mode=0o700)
            intake=dict(deliveries=[['arrival']],observations={'arrival':{}},references={'a':{}})
            desk=dict(intake=jobs.digest(intake),deliveries=intake['deliveries'],
                      documents={'arrival':{},'a':{}},references=['a'])
            snap=dict(objects=desk['documents'])
            scope=dict(snapshot=jobs.digest(snap),desk=jobs.digest(desk),deliveries=desk['deliveries'])
            for target,body in [(case/'desk.json',desk),(case/'snapshot.json',snap),
                    (job/'operator/plan.json',dict(job=jobs.digest([4100,scope]),scope=scope))]:
                jobs.sources.save(target,body)
            with patch.object(jobs.qualification,'load_catalogue',return_value=self.catalogue):
                self.assertEqual(jobs.prepared_originals(job,intake),[
                    dict(sha='arrival',earlier=False,title=self.labels['arrival']),
                    dict(sha='a',earlier=True,title=self.labels['a'])])
                for field in (dict(references={}),dict(references={'b':{}}),
                              dict(observations={'second':{}}),dict(deliveries=[['a']])):
                    with self.assertRaisesRegex(ValueError,'prepared source selection'):
                        jobs.prepared_originals(job,dict(intake,**field))

    def test_incomplete_review_cannot_be_pinned_for_indexing(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            job=Path(folder).resolve()
            with patch.object(updates,'WORK',job.parent):
                with self.assertRaisesRegex(ValueError,'completed, independently replayed'):
                    updates.pin_study(job,index_only=['arrival'])


class PlacementTest(unittest.TestCase):
    def setUp(self):
        self.old = {'T1':dict(id='town/works', events={'E1':dict(id='earlier',title='Work',
                    text='Open until April',date='2005',sha='h1',pages=[1])},
                    questions={'Q1':dict(id='terms',title='What terms?',text='Terms')})}
        self.current = deepcopy(self.old)
        self.story = dict(id='proposal', change=dict(action='extend',target='town/works',
                          anchors=['earlier','terms'],revision='review'),
                          cards=[dict(id='x',review='v'),dict(id='y',review='v')])
        self.rows = {}
        for key in ['event:earlier','question:terms','event:further','question:answer']:
            updates.inventory.add(self.rows,*key.split(':'),'history',dict(metadata={}),updates.inventory.rights())
        for card,kind,ident in [('x','milestone','further'),('y','answer','answer')]:
            binding = dict(kind=kind,subject='town/works',reader=ident,proposal='proposal',review='v')
            updates.inventory.add(self.rows,'card',card,'reviewed_conclusion',dict(binding=binding),
                                  updates.inventory.rights(attributed=True))
        self.held = {}

    def build(self):
        rows = dict(self.rows)
        updates.connect(rows,self.story,self.old,self.current,self.held)
        return {k:v for k,v in rows.items() if k.startswith('update_link:')}

    def test_navigation_is_not_citable_and_never_implies_supersession(self):
        rows = self.build()
        self.assertEqual(len(rows),2)
        self.assertFalse(self.held)
        for row in rows.values():
            self.assertEqual(row['uses'],updates.inventory.rights())
            self.assertEqual(row['origin'],'research_navigation')
            self.assertEqual(row['dependencies'],sorted(row['payload']['versions']))
            self.assertEqual(len(row['payload']['outputs']),2)
        self.story['change']['action']='correct'
        self.assertEqual(self.build(),{})

    def test_withdrawal_is_local_and_previously_hidden_card_ids_do_not_return(self):
        old = self.build()
        self.current['T1']['events']['E1']['text']='Withdrawn prior statement'
        del self.rows['card:y']
        new = self.build()
        self.assertEqual(len(self.held),1)
        self.assertEqual(len(new),1)
        remaining = next(iter(new.values()))
        self.assertEqual(remaining['payload']['prior'],'question:terms')
        self.assertNotIn('question:answer', remaining['dependencies'])
        diff = content_export.compare(content_export.revisions(old),content_export.revisions(new),{})
        self.assertEqual(sorted(item[0] for item in diff.values()),['changed','withdrawn'])
        del self.rows['card:x']
        self.assertFalse(self.build())

    def test_changed_page_and_different_topic_are_held(self):
        self.current['T1']['events']['E1']['pages']=[2]
        self.assertEqual(len(self.build()),1)
        self.current['T1']['id']='another town'
        self.assertEqual(len(self.build()),0)

    def test_wrong_source_review_cannot_rebind_a_card(self):
        self.rows['card:y']['payload']['binding']['review']='other'
        with self.assertRaisesRegex(ValueError, 'Wrong source review'):
            self.build()


class ExpiredPlanTest(unittest.TestCase):
    def test_only_identical_never_started_expired_unsigned_scope_can_be_prepared(self):
        import sqlite3
        from pathlib import Path
        from contextlib import closing
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import content_jobs as jobs
        from inputs import digest

        with TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            prior=home/'1'
            case=prior/'case'
            case.mkdir(mode=0o700,parents=True)
            op=prior/'operator'
            op.mkdir(mode=0o700)
            key='a'*64
            data=dict(budget={'turns':2},observations={'one':1})
            desk=dict(intake=digest(data),references=['two'])
            scope=dict(desk=digest(desk),story_profile='registered',limits=data['budget'])
            request=dict(expires=100,binding={'job':key})
            files=dict(worker='digest')
            for path,doc in [(home/(key+'.json'),request),(case/'desk.json',desk),
                    (op/'files.json',files),(prior/'intake.json',data),
                    (op/'plan.json',dict(job=key,scope=scope,permit=digest(request)))]:
                updates.sources.save(path,doc)
            dbfile=case/'research.sqlite3'
            with closing(sqlite3.connect(dbfile)) as db:
                db.executescript('CREATE TABLE turns(seq); CREATE TABLE history(stage);')
                dbfile.chmod(0o600)
                def test(**kw):
                    return jobs.expired_request(prior,kw.get('data',data),kw.get('desk',desk),
                                  kw.get('files',files),kw.get('profile','registered'))
                with patch.object(jobs.story_approval,'BASE',home),patch.object(jobs.time,'time',return_value=101) as clock, \
                     patch.object(jobs.permit,'binding',return_value=request['binding']), \
                     patch.object(jobs.story_review,'job_info',return_value=(key,scope,'queued')):
                    self.assertEqual(test(),key)
                    clock.return_value=99
                    with self.assertRaisesRegex(ValueError,'unsigned'):
                        test()
                    clock.return_value=101
                    for suffix in ['.sig','.revoked']:
                        mark=home/(key+suffix)
                        mark.touch()
                        with self.assertRaisesRegex(ValueError,'unsigned'):
                            test()
                        mark.unlink()
                    for changed in [dict(data=dict(data,observations={})),dict(desk=dict(desk,references=[])),
                                    dict(files={}),dict(profile='other')]:
                        with self.assertRaisesRegex(ValueError,'changed'):
                            test(**changed)
                    db.execute("insert into history values('started')")
                    db.commit()
                    with self.assertRaisesRegex(ValueError,'never-started'):
                        test()
                    db.executescript("delete from history; insert into turns values(1);")
                    with self.assertRaisesRegex(ValueError,'never-started'):
                        test()


class StandingApprovalTest(unittest.TestCase):
    def test_account_check_holds_only_an_unsent_job_and_does_not_repeat_it(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import content_jobs as jobs
        ok=dict(ordinaryUsageAllowed=True,reportedLimit=False,spendControlReached=False)
        with TemporaryDirectory() as temp:
            path=Path(temp).resolve()
            op=path/'operator'
            op.mkdir(mode=0o700)
            jobs.sources.save(op/'files.json',{})
            jobs.sources.save(op/'plan.json',dict(job='a',scope=dict(story_profile='registered')))
            (path/'content').mkdir()
            with patch.object(jobs,'WORK',path), \
                    patch.object(jobs,'progress',return_value=dict(job='a',state='signed')) as state, \
                    patch.object(jobs.transport,'allowance') as status,patch.object(jobs.subprocess,'run') as start:
                for change in [dict(ordinaryUsageAllowed=False),dict(reportedLimit=True),dict(spendControlReached=True)]:
                    status.return_value=ok|change
                    with self.assertRaisesRegex(jobs.DispatchHeld,'No research request'):
                        jobs.worker(path,'run')
                status.side_effect=ValueError('private credential details')
                with self.assertRaisesRegex(jobs.DispatchHeld,'^Could not check signed-in Codex usage. No research request was sent.$'):
                    jobs.worker(path,'run')
                self.assertFalse((path/'run.log').exists())
                start.assert_not_called()
                status.side_effect=None
                status.return_value=ok
                start.return_value.returncode=0
                jobs.worker(path,'run')
                status.assert_called_with('registered')
                start.assert_called_once()
                state.return_value['state']='submission_unknown'
                status.reset_mock()
                with self.assertRaisesRegex(ValueError,'unused signed job'):
                    jobs.worker(path,'run')
                status.assert_not_called()
                start.assert_called_once()

    def test_pre_dispatch_hold_preserves_existing_signature(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import content_editions
        import content_jobs as jobs
        with TemporaryDirectory() as temp:
            home=Path(temp).resolve()
            path=home/'jobs/1'
            path.mkdir(parents=True)
            (path/'operator').mkdir()
            jobs.sources.save(path/'intake.json',dict(edition='e',observations={'doc':'v'}))
            jobs.sources.save(path/'operator/input.json',dict(parent='p'))
            with patch.object(jobs,'progress',return_value=dict(job='a',state='signed')), \
                    patch.object(jobs,'prepared_originals'),patch.object(content_editions,'current',return_value=dict(edition='e')), \
                    patch.object(jobs,'scan',return_value=(None,dict(rows={'doc':'v'},parent='p'),None)), \
                    patch.object(jobs,'worker',side_effect=jobs.DispatchHeld('Limit before dispatch')):
                with self.assertRaisesRegex(ValueError,'Limit before dispatch'):
                    jobs.start(home,'a')
            self.assertFalse((path/'failure.json').exists())

    def test_specific_private_discovery_only(self):
        from inputs import digest
        import content_jobs as jobs
        import story_approval as op
        docs=[['x']]
        limits=jobs.budget(docs)
        desk=dict(standing='policy',deliveries=docs,documents={'x':{}},budget=limits)
        scope=dict(mode='A',phase='discovery',workflow='stories',synthetic=False,parent=None,
                   arrivals=[],objective=op.OBJECTIVE,story_profile='registered',desk=digest(desk),
                   deliveries=docs,limits=limits,implementation=op.runtime.code(),
                   reviewer=op.series.reviewer_version())
        plan=dict(scope=scope,job=digest([4100,scope]),publication=False,paid_api=False,retries=0,
                  model='gpt-6.2-sol',effort='low')
        op.eligible(plan,desk,'registered')
        for change in [dict(publication=True),dict(paid_api=True),dict(retries=1),
                       dict(model='other'),dict(effort='high'),dict(job='changed')]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                op.eligible(dict(plan,**change),desk,'registered')
        for change in [dict(workflow='decision'),dict(phase='reconstruction'),dict(mode='B'),
                       dict(synthetic=True),dict(objective='another job'),dict(remainder={}),
                       dict(story_profile='other'),dict(reviewer='changed'),
                       dict(limits=dict(limits,turns=999)),dict(implementation='changed')]:
            modified=dict(scope,**change)
            with self.subTest(change=change),self.assertRaises(ValueError):
                op.eligible(dict(plan,scope=modified,job=digest([4100,modified])),desk,'registered')
        with self.assertRaises(ValueError):
            op.eligible(plan,dict(desk,documents={'y':{}}),'registered')

    def test_device_and_manual_keys_never_substitute_for_each_other(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import story_approval as op
        identity='f'*64
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            child=root/'updates'
            child.mkdir(mode=0o700)
            with patch.object(op,'BASE',root),patch.object(op,'HOME',child):
                self.assertEqual(op.records(identity),root)
                op.sources.save(child/(identity+'.json'),{})
                self.assertEqual(op.records(identity),child)
                op.sources.save(root/(identity+'.json'),{})
                with self.assertRaisesRegex(ValueError,'Ambiguous'):
                    op.records(identity)
                with self.assertRaisesRegex(ValueError,'identity'):
                    op.records('../other')

    def test_unconfirmed_cost_is_unknown_and_messages_are_not_exposed(self):
        import sqlite3,json,content_jobs
        from contextlib import closing
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("create table turns(job,seq,state);create table history(job,stage,detail);"
                             "insert into turns values('a',1,'returned'),('a',2,'submitted');")
            for event in ['intent','dispatch','turn','transport_failure']:
                entry=dict(seq=2,client_notices=[dict(status=429,message='private')]) if event=='transport_failure' else dict(seq=2)
                db.execute("insert into history values('a',?,?)",(event,json.dumps(entry)))
            self.assertEqual(content_jobs.unconfirmed(db,'a'),dict(sequence=2,http_status=429,
                dispatched=True,acknowledged=True,final_usage_known=False,retry=False))
            self.assertEqual(content_jobs.unconfirmed(db,'b'),{})
            for stage,payload in [('intent',dict(reserve=6000)),('usage',dict(id=dict(totalTokens=4))),
                                  ('usage',dict(id=dict(totalTokens=257)))]:
                db.execute("insert into history values('a',?,?)",(stage,json.dumps(dict(seq=2,**payload))))
            pending=content_jobs.unconfirmed(db,'a')
            self.assertEqual((pending['reserved_tokens'],pending['provisional_tokens']),(6000,257))
            self.assertFalse(pending['final_usage_known'] or pending['retry'])
            self.assertNotIn('private',str(pending))


class StructuredStudyTest(unittest.TestCase):
    def test_stable_observation_required_and_denials_never_retried(self):
        from pathlib import Path
        from unittest.mock import patch
        state=dict(roots={Path('/fixture'):{'a'}})
        with patch.object(content_export.reader,'access_guard',return_value=lambda:True), \
             patch.object(content_export,'read',return_value={}), \
             patch.object(content_export.sources,'check') as check, \
             patch.object(content_export,'live_epoch') as epoch:
            epoch.side_effect=['old','new','new','new','new']
            guard=content_export.guard_for(set(),{},state)
            guard()
            self.assertEqual(check.call_count,2)
            epoch.side_effect=['v2','v3','v4','v5']
            with self.assertRaisesRegex(ValueError,'both permission checks'):
                guard()
            self.assertEqual(check.call_count,4)
            epoch.side_effect=['revoked']
            check.side_effect=ValueError('grant withdrawn')
            with self.assertRaisesRegex(ValueError,'grant withdrawn'):
                guard()
            self.assertEqual(check.call_count,5)

    def setUp(self):
        from inputs import digest
        self.state=dict(permissions={k:dict(source='grant-'+k,
                        uses={u:True for u in ('index','inspect','include','research')}) for k in 'ab'},
                        bank=dict(a={},b={}),site=dict(source_copies=dict(a='left',b='right')))
        self.scope={k:dict(reader=True,classification={'title':k}) for k in 'ab'}
        self.pages={key:dict(sha=h,grant='grant-'+h,physical=2,image='img-'+h)
                    for key,h in [('P1','a'),('P2','b')]}
        self.fact=dict(value=dict(subject='עניין',statement='קיים הבדל',stage='בירור',conditions='',
                   quantities=[],dates=[dict(value='2001',page='P1',role='חתימה')],entities=[],
                   context='החלטה',limits='מועד הביצוע לא ידוע',basis='not for export',
                   support=[dict(page=k,quote='קטע '+k) for k in self.pages],
                   relations=[dict(from_page='P1',to_page='P2',effect='שתי גרסאות',kind='conflicts',scope='זמן')]),
                   pages=self.pages,method='visual',status='confirmed',reason='private review')
        self.review=digest(self.fact)

    def project(self):
        rows={}
        updates.add_finding(rows,self.state,self.fact,self.review)
        fact,link=sorted(rows)
        return rows,fact,link

    def test_cross_document_assertion_has_own_support_and_no_automatic_supersession(self):
        rows,key,edge=self.project()
        finding=rows[key]
        self.assertEqual(finding['kind'],'finding')
        self.assertEqual(finding['dependencies'],['document:left','document:right'])
        self.assertEqual(rows[edge]['dependencies'],['document:left','document:right',key])
        self.assertEqual(rows[edge]['payload']['relation']['kind'],'conflicts')
        self.assertEqual(finding['uses'],updates.inventory.rights(attributed=True))
        self.assertEqual(finding['payload']['finding']['limits'],self.fact['value']['limits'])
        self.assertNotIn('basis',finding['payload']['finding'])
        self.assertFalse(any('card:' in k for k in rows))
        self.assertNotIn('reason',finding['payload'])

    def test_eligibility_does_not_depend_on_printed_copy(self):
        def allowed(now,retired=()):
            return not updates.eligible(self.fact,self.state,self.scope,now,retired)
        self.assertTrue(allowed(self.scope))
        self.assertTrue(allowed(dict(self.scope,c=dict(reader=False)),[('b',1)]))
        self.assertFalse(allowed(dict(self.scope,b=dict(reader=True,classification={'title':'changed'}))))
        self.assertFalse(allowed({'a':self.scope['a']}))
        self.assertEqual(updates.eligible(self.fact,self.state,self.scope,{'a':self.scope['a']},()),
                         'source withdrawn')
        self.assertEqual(updates.eligible(self.fact,self.state,self.scope,dict(self.scope,b={'reader':False}),()),
                         'Reader access withdrawn')
        self.assertFalse(allowed(self.scope,[('a',2)]))
        self.state['permissions']['a']['uses']['index']=False
        self.assertFalse(allowed(self.scope))

    def test_preserved_identity_and_local_revision_when_qualification_changes(self):
        before,key,edge=self.project()
        self.fact['value']['conditions']='בכפוף לתקציב'
        after,key2,edge2=self.project()
        self.assertEqual([key,edge],[key2,edge2])
        diff=content_export.compare(content_export.revisions(before),content_export.revisions(after),{})
        self.assertEqual(diff[key][0],'changed')
        self.assertTrue(diff[edge][3])

    def test_unplaced_page_needs_an_exact_private_inclusion_and_live_rights(self):
        del self.state['bank']['b'],self.state['permissions']['b']
        pin=dict(index_only={'b':'grant-b'})
        rights=dict(inspect=True,research=True,model=True,publication=False)
        snapshot=dict(objects={'b':dict(sha='b',rights=rights,grant='grant-b')})
        def denied(spec=pin,allowed=('b',),retired=(),now=None):
            index=updates.private_sources(spec,snapshot,self.state,allowed)
            return bool(updates.eligible(self.fact,self.state,self.scope,
                        self.scope if now is None else now,retired,index_only=index))
        self.assertFalse(denied())
        self.assertTrue(denied(spec={}))
        self.assertTrue(denied(spec=dict(index_only={'b':'stale'})))
        self.assertTrue(denied(allowed=()))
        self.assertTrue(denied(retired=[('b',2)]))
        self.assertTrue(denied(now=dict(self.scope,b=dict(reader=True,classification={}))))
        for k in ('index','include','inspect','research','model'):
            with patch.dict(rights,{k:False}):
                self.assertTrue(denied())
        self.state['permissions']['b']=dict(source='grant-b',uses={'index':False})
        self.assertTrue(denied())
        self.state['bank']['b']={}
        self.assertTrue(denied())
        self.assertNotIn('b',self.state.get('model_access',{}))
        self.fact['value']['support'].pop()
        with self.assertRaisesRegex(ValueError,'support coverage'):
            self.project()

    def test_no_export_from_unsigned_or_unbound_record(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            with patch.object(updates,'WORK',root):
                with self.assertRaises(FileNotFoundError):
                    updates.study_records(dict(path=str(root),receipt='missing',exclude=[]),self.state)
                with self.assertRaises(ValueError):
                    updates.study_records(dict(path=str(root.parent)),self.state)


    def test_mixed_withdrawal_and_reclassification_traverse_only_real_dependencies(self):
        import sqlite3
        from contextlib import closing
        from inputs import encode,digest
        def obs(items):
            return dict(parent='p',rows=items,version=digest(['p',items]))
        old=obs(self.scope)
        new=obs(dict(a=dict(reader=True,classification={'title':'corrected'})))
        rows,fact,link=self.project()
        for h,key in [('a','left'),('b','right'),('c','unrelated')]:
            updates.inventory.add(rows,'document',key,'catalogue',dict(sha=h),updates.inventory.rights())
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table entries(key,kind,payload,revision,dependencies)')
            db.executemany('insert into entries values(?,?,?,?,?)',
                    [(k,v['kind'],encode(v['payload']),v['revision'],encode(v['dependencies'])) for k,v in rows.items()])
            self.assertFalse(content_export.impact(db,old,old)['changes'])
            arrival=obs(dict(self.scope,c=dict(reader=True,classification={})))
            plain=content_export.impact(db,old,arrival)
            leads=content_export.impact(db,old,arrival,references=['a'])
            self.assertEqual(leads.pop('possible_updates'),[fact])
            self.assertEqual(plain,leads)
            with self.assertRaisesRegex(ValueError,'unchanged'):
                content_export.impact(db,old,new,references=['a'])
            plan=content_export.impact(db,old,new)
            self.assertEqual(plan['changes']['a']['kind'],'reclassified')
            self.assertEqual(plan['changes']['b']['kind'],'withdrawn')
            self.assertEqual(set(plan['withhold']),{fact,link,'document:right'})
            self.assertEqual(plan['review'],['document:left'])
            self.assertFalse(plan['research_started'])
            with self.assertRaisesRegex(ValueError,'Stale'):
                content_export.impact(db,old,dict(new,version='forged'))


    def test_context_preserves_role_and_only_links_same_page_revision(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock
        import sqlite3
        from inputs import ro

        rows,key,link=self.project()
        for h,doc in [('a','left'),('b','right')]:
            updates.inventory.add(rows,'document',doc,'catalogue',dict(sha=h),updates.inventory.rights())
        for name,extra in [('exact',{}),('other',dict(image='changed')),('missing',dict(physical=4))]:
            data=dict(source=dict(self.pages['P1'],**extra))
            updates.inventory.add(rows,'reading',name,'reviewed_original',data,
                                  updates.inventory.rights(evidence=True),['document:left'])
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.sqlite3'
            content_export.write_index(path,rows,content_export.compare({},content_export.revisions(rows),{}))
            with ro(path) as db:
                db.row_factory=sqlite3.Row
                view=content_export.Snapshot.__new__(content_export.Snapshot)
                view.db=db
                view.manifest=dict(edition='test')
                view.guard=Mock()
                packet=view.context(link)
                self.assertEqual(set(packet['entries']),{key,link,'document:left','document:right'})
                self.assertFalse(packet['entries'][link]['uses']['evidence'])
                self.assertEqual(set(packet['related_readings']),{'reading:exact'})
                self.assertFalse(packet['related_findings'])
                self.assertEqual(set(view.context('reading:exact')['related_findings']),{key})
                self.assertFalse(view.context('reading:other')['related_findings'])
                self.assertFalse(view.context('reading:missing')['related_findings'])
                self.assertEqual(view.context(key)['referenced_by'],[link])
                self.assertIsNone(view.context('unknown:row'))
                view.guard=Mock(side_effect=[None,ValueError('withdrawn')])
                with self.assertRaisesRegex(ValueError,'withdrawn'):
                    view.context(link)

    def test_consumer_dates_remain_distinct_with_complete_support_and_no_recursive_spread(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import sqlite3
        from inputs import ro
        rows={}
        for ident in ('one','two'):
            updates.inventory.add(rows,'fact',ident,'source',dict(finding=dict(
                revision=ident,date='',date_role='',evidence=[])),updates.inventory.rights(evidence=True))
        for key,role,deps in [('x','date of invitation',['one']),('y','closing date',['one','two']),
                              ('other','not a direct interpretation',['two'])]:
            updates.inventory.add(rows,'card',key,'confirmed',dict(binding=dict(
                claims={k:k for k in deps}),date_role=role),updates.inventory.rights(attributed=True),
                ['fact:'+k for k in deps])
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.sqlite3'
            content_export.write_index(path,rows,content_export.compare({},content_export.revisions(rows),{}))
            with ro(path) as db:
                db.row_factory=sqlite3.Row
                view=content_export.Snapshot.__new__(content_export.Snapshot)
                view.db,view.guard,view.manifest=db,lambda:None,dict(edition='test')
                result=view.context('fact:one')
                self.assertEqual(set(result['entries']),{'fact:one','fact:two','card:x','card:y'})
                self.assertEqual(result['entries']['fact:one']['payload']['finding']['date_role'],'')
                self.assertEqual([result['entries'][k]['payload']['date_role'] for k in result['referenced_by']],
                                 ['date of invitation','closing date'])
                self.assertEqual(set(view.context('card:x')['entries']),{'card:x','fact:one'})

    def test_repeated_and_competing_findings_are_local_and_order_independent(self):
        from pathlib import Path
        import content_jobs
        case=Path('/example')
        snap=dict(objects={h:dict(grant='grant-'+h) for h in self.scope})
        intake=dict(observations=self.scope,references={})
        other,limited=deepcopy(self.fact),deepcopy(self.fact)
        other['value']['statement']='נושא נפרד'
        limited['value']['limits']='מועד הביצוע במחלוקת'
        first=dict(exclude=[],data={'original':(self.fact,self.review),'other':(other,'separate')})
        copy=dict(exclude=[],data={'original':(self.fact,self.review)})
        revised=dict(exclude=[],data={'limited':(limited,'second')})
        def records(pin,state):
            return case,snap,intake,pin['data']
        def collect(pins):
            state=dict(self.state,roots={},watched=set(),retirements=[])
            return updates.study_rows(pins,state)
        with patch.object(content_jobs,'latest',return_value=(1,case)), \
             patch.object(updates.story_inbox,'observe',return_value=dict(rows=self.scope)), \
             patch.object(updates,'study_records',side_effect=records), \
             patch.object(updates.sources,'check'),patch.object(updates.evidence,'verify'):
            rows,held=collect([first,copy])
            self.assertFalse(held)
            self.assertEqual(len(rows),4)
            self.assertEqual((rows,held),collect([first]))
            same,holds=collect([first,revised,copy])
            self.assertEqual((same,holds),collect([copy,revised,first]))
            self.assertEqual(set(holds),{'original','limited'})
            expected={}
            updates.add_finding(expected,self.state,other,'separate')
            self.assertEqual(same,expected)
            kept,blocked=collect([dict(first,exclude=['original']),copy])
            self.assertEqual(kept,expected)
            self.assertEqual(blocked,{'original':'withdrawn by operator'})
            resolved,blocked=collect([first,dict(revised,exclude=['limited'])])
            self.assertEqual(resolved,rows)
            self.assertEqual(blocked,{'limited':'withdrawn by operator'})

    def test_retired_or_reclassified_evidence_has_no_dependent_finding_or_link(self):
        from pathlib import Path
        from unittest.mock import patch
        import content_jobs
        state=dict(self.state,roots={},watched=set(),retirements=[])
        document=Path('/example')
        grant=dict(objects={h:dict(grant='grant-'+h) for h in self.scope})
        intake=dict(observations={'a':self.scope['a']},references={'b':self.scope['b']})
        data=dict(rows=self.scope)
        pin=dict(exclude=[])
        with patch.object(content_jobs,'latest',return_value=(1,document)), \
             patch.object(updates.story_inbox,'observe',return_value=data), \
             patch.object(updates,'study_records',return_value=(document,grant,intake,{'f':(self.fact,self.review)})), \
             patch.object(updates.sources,'check'),patch.object(updates.evidence,'verify') as verify:
            kept,held=updates.study_rows([pin],state)
            self.assertEqual(len(kept),2)
            self.assertEqual(verify.call_count,2)

            self.assertFalse(held)
            for item in ('reclassified','retired','withdrawn','grant'):
                with self.subTest(item):
                    changed=deepcopy(state)
                    data['rows']=deepcopy(self.scope)
                    blocked=dict(exclude=[])
                    if item=='reclassified':
                        data['rows']['b']['classification']['title']='edited'
                    elif item=='retired':
                        changed['retirements']=[dict(retired=[['b',2]])]
                    elif item=='withdrawn':
                        blocked['exclude']=['f']
                    else:
                        changed['permissions']['b']['source']='other'
                    missing,held=updates.study_rows([blocked],changed)
                    self.assertFalse(missing)
                    self.assertIn('f',held)
            self.assertEqual(verify.call_count,2)
