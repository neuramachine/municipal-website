"""Exercise the private editing path with synthetic records only. No credentials or network."""
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import content_actions as actions
import content_editions as ed
import content_jobs as jobs
import content_rag as rag
from inputs import CITY,read,ro
from test_story_preview import example


class ContentTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name).resolve()
        site,story,manifest,snapshot,h=example(self.folder)
        site['records']=[]
        story.update(batch='1',change=dict(action='new',target='',anchors=[],revision='r'))
        for c in story['cards']:
            c['opening']='o'+h[:9]+'p1'
        story['cards'][0]['date']='2025-05-01'
        self.state=dict(site=site,graph={},views={},placements={},links={},retirements=[],superseded=[])
        self.story=story
        self.h=h
        self.grants,self.bank=ed.preview.enroll([story],site,manifest,snapshot,'parent','qualification')
        self.state.update(bank=self.bank,model_access={h:'local'})

    def select(self,story,indices,replacement=None):
        choices={}
        for i in indices:
            c=story['cards'][i]
            choices[c['id']]=dict(action='accept',token=ed.review_token(story,c),correction=replacement)
        ed.add(self.state,story,self.bank,choices,{})

    def second(self,action,ident):
        value=deepcopy(self.story)
        value['change']=dict(action=action,target=value['id'],anchors=[ident],revision='revision')
        value.update(id='new-research-topic',batch='2',qualification='new-check')
        for c in value['cards']:
            c['id']='other'+c['id']
            c['body']='נוסח מתוקן'
        value['cards'][0]['date']='2021-01-01'
        return value

    def test_reviewed_subject_fields_keep_own_evidence_and_text(self):
        model=ed.preview.research
        value=dict(deepcopy(self.story),subject_research=1)
        value['cards']=[value['cards'][0],value['cards'][2],value['cards'][3]]
        for kind in [*model.OVERVIEW,'story',*model.SPECIAL]:
            row=dict(self.story['cards'][1],kind=kind,id='k-'+kind,heading='בדיקה '+kind,body='מקור '+kind)
            row.pop('opening')
            value['cards'].append(row)
        self.select(value,range(len(value['cards'])))
        site=self.state['site']
        issue,=site['issues']
        self.assertEqual(len(value['cards']),len(self.state['links']))
        for row in value['cards']:
            link=self.state['links'][row['id']]
            self.assertEqual(rag.reviewed_text(site,row['id'],link),row['body'])
            self.assertTrue(link['claims'])
            self.assertEqual(link['sources'][0]['pages'],[1])
            if row['kind'] in model.OVERVIEW:
                self.assertEqual(issue[link['field']],row['body'])
            if row['kind'] in model.SPECIAL:
                self.assertEqual(link['placement'],'source_checks')
        self.assertEqual(len(issue['source_checks']),1+len(model.SPECIAL)+len(model.OVERVIEW))

    def test_missing_fields_stay_empty_and_new_evidence_preserves_prior_copy(self):
        self.story['subject_research']=1
        self.select(self.story,[0,1,3])
        issue,=self.state['site']['issues']
        self.assertTrue(all(not issue[k] for k in ('gap','place','why','affected')))
        update=self.second('extend',issue['latest'])
        self.select(update,[1,4])
        newer,=self.state['site']['issues']
        self.assertEqual(newer['status'],issue['status'])
        self.assertEqual(newer['why'],update['cards'][4]['body'])
        self.assertEqual(next(r for r in newer['source_checks'] if r['id']==update['cards'][1]['id'])['text'],
                         update['cards'][1]['body'])

    def test_overview_without_timeline_does_not_create_an_event(self):
        self.story['subject_research']=1
        self.select(self.story,[1,2,4])
        site=self.state['site']
        issue,=site['issues']
        self.assertIsNone(issue['latest'])
        self.assertFalse(site['events'] or issue['history_stages'])
        self.assertEqual(site['questions'][0]['issue'],issue['id'])
        self.assertEqual(issue['source_overview'],self.story['cards'][1]['id'])
        key=issue['source_overview']
        link=self.state['links'][key]
        self.assertEqual(rag.reviewed_text(site,key,link),issue['status'])
        issue['source_checks'][0]['text']='unconfirmed'
        self.assertEqual(rag.reviewed_text(site,key,link),'')

    def test_an_unsourced_or_unselected_overview_cannot_anchor_a_project(self):
        self.story['subject_research']=1
        with self.assertRaises(ValueError):
            self.select(self.story,[4])
        self.story['cards'][1]['support']=[]
        with self.assertRaises(ValueError):
            self.select(self.story,[1])

    def test_legacy_mode_and_competing_versions(self):
        self.select(self.story,[0])
        issue,=self.state['site']['issues']
        addition=self.second('extend',issue['latest'])
        self.select(addition,[1])
        old,=self.state['site']['issues']
        self.assertFalse(old['status'])
        self.assertEqual(old['source_checks'][0]['text'],addition['cards'][1]['body'])

    def test_subject_navigation_has_no_unpublished_decision_material(self):
        import story_inbox
        records=[dict(is_decision=True,milestone='e',issue='t',role='public',internal='not navigation',
                      decision_type={'label_he':v}) for v in ('א','ב')]
        context=story_inbox.subject_context(dict(records=records+[dict(records[0],issue='another')],
            issues=[dict(id='t',status='בדיקה')]),dict(T1=dict(id='t',events=dict(E1=dict(id='e')))))
        self.assertEqual(context['T1'],dict(fields=dict(status='בדיקה'),
            decisions={'E1':[dict(role='public',action=v) for v in ('א','ב')]}))

    def test_subject_proposal_referrals_never_become_acceptances(self):
        import subject_preview
        def row(kind,**changes):
            base=dict(subject_research=True,id=kind,topic_id='group',topic='service',
                      kind=kind,hold='',pages=[('sample',1)],token=kind,choice='pending',
                      action='new',supported=True)
            return dict(base,**changes)
        rows=[row('status'),row('service'),row('decision',supported=False,hold='Desk'),
              row('answer',action='correct'),row('milestone',choice='reject')]
        group,=actions.subject_records(rows)
        self.assertEqual(group['overview'],dict(status=['status']))
        self.assertIn('place',group['unproposed'])
        self.assertEqual(group['held'],['decision'])
        self.assertFalse(group['referrals'][0]['admitted'])
        self.assertEqual(set(subject_preview.preview_selection(rows)),{'status','service'})
        self.assertFalse(subject_preview.preview_selection([row('decision')]))
        self.assertFalse(actions.subject_records([row('story',subject_research=False)]))

    def test_simulation_requires_exact_eligible_group(self):
        intake=dict(items=[dict(sha='a',hold=''),dict(sha='b',hold=''),dict(sha='c',hold='hold')])
        with patch.object(jobs,'settings',return_value=dict(simulation=True,deliveries=[['a'],['b']])):
            self.assertEqual(jobs.batch(None,intake,[]),[])
            self.assertEqual(jobs.batch(None,intake,['b','a']),[['a'],['b']])
            for subset in (['a','a'],['a'],['a','b','c'],['wrong']):
                with self.assertRaises(ValueError):
                    jobs.batch(None,intake,subset)

    def test_navigation_targets_checked_evidence_and_standalone_lookup(self):
        self.assertEqual(actions.route(dict(subject='s',kind='council',reader='request')),
                         '/?council-question=request&layer=1')
        self.assertEqual(actions.route(dict(subject='s',kind='answer',reader='q')),'/?question=q&layer=2')
        self.assertEqual(actions.route(dict(subject='s',kind='status',placement='source_checks')),
                         '/?project=s&layer=3')
        self.assertEqual(actions.route(dict(subject='s',kind='milestone',reader='e')),
                         '/?project=s&layer=2&at=e')

    def test_stale_application_or_nonowner_cannot_dispatch(self):
        with patch.object(jobs,'folder',return_value=self.folder),patch.object(jobs,'worker')as worker:
            with self.assertRaises(ValueError):
                actions.act('live',dict(action='process',job='stale'),False)
            with patch.object(jobs,'jobs',return_value=[self.folder]),patch.object(jobs,'progress',
                    return_value=dict(state='review')),patch.object(jobs,'read',return_value={}),patch.object(jobs.permit,'private'):
                with self.assertRaises(ValueError):
                    jobs.start(self.folder,'stale')
            worker.assert_not_called()

    def test_earlier_arrival_keeps_old_milestone_and_answers(self):
        self.select(self.story,[0,2])
        before=deepcopy(self.state['site'])
        target=next(iter(before['events']))
        incoming=self.second('extend',target)
        self.select(incoming,[0])
        t=self.state['site']
        self.assertEqual(len(t['events']),2)
        self.assertEqual(t['events'][target],before['events'][target])
        self.assertEqual(t['questions'],before['questions'])
        self.assertEqual(len(t['issues']),1)
        self.assertEqual(t['issues'][0]['latest'],target)
        self.assertEqual(ed.prune(self.state),{self.h})

    def test_newer_private_event_advances_overview_and_an_undated_notice_does_not(self):
        self.select(self.story,[0])
        prior=deepcopy(self.state['site'])
        anchor=prior['issues'][0]['latest']
        incoming=self.second('extend',anchor)
        first=incoming['cards'][0]
        first['date']='2026-04-30'
        incoming['cards'].append(dict(first,id='undated',date='',role=''))
        self.select(incoming,[0,len(incoming['cards'])-1])
        site=self.state['site']
        current=site['issues'][0]['latest']
        self.assertEqual(site['events'][current]['observed'],first['date'])
        self.assertEqual(site['events'][anchor],prior['events'][anchor])
        self.assertEqual(set(site['issues'][0]['history_stages']),set(site['events']))

    def test_extension_does_not_reassign_a_retained_editorial_overview(self):
        self.select(self.story,[0])
        original=deepcopy(self.state['site']['issues'][0])
        self.state['links'].clear()
        follow=self.second('extend',original['latest'])
        follow['cards'][0]['date']='2026-04-30'
        self.select(follow,[0])
        self.assertEqual(self.state['site']['issues'][0],original)
        self.assertEqual(len(self.state['site']['events']),2)

    def test_reclassification_can_add_review_but_cannot_borrow_old_permissions(self):
        earlier=self.grants[self.h]
        new=dict(earlier,reviews=['second-review'],study='next-study',parent='next-catalogue')
        proof=ed.reuse_grant(earlier,new)
        self.assertEqual(proof['reviews'],['second-review'])
        self.assertEqual(earlier['reviews'],['reviewed'])
        for change in (dict(city=42),dict(source='other-permission'),dict(reviews=[]),
                       dict(uses=dict(new['uses'],include=False))):
            with self.assertRaises(ValueError):
                ed.reuse_grant(earlier,dict(new,**change))

    def test_correction_holds_protected_or_dependent_milestones(self):
        self.select(self.story,[0,2])
        old=self.state['site']
        target=next(iter(old['events']))
        story=self.second('correct',target)
        for field,ref in [('records',dict(milestone=target)),('links',dict(src=target,dst='other')),
                          ('questions',dict(id='other',citations=[target]))]:
            changed=deepcopy(old)
            changed[field].append(ref)
            with self.assertRaises(ValueError):
                ed.correction(changed,story,story['cards'][0],target)
        old['events'][target]['record']='decision'
        with self.assertRaises(ValueError):
            ed.correction(old,story,story['cards'][0],target)

    def test_explicit_correction_preserves_stable_answer_and_removes_old_route(self):
        self.select(self.story,[0,2])
        t=deepcopy(self.state['site'])
        ident=t['questions'][0]['id']
        old_key=self.state['views'][ident]
        change=self.second('correct',ident)
        card=change['cards'][2]
        spec=ed.correction(t,change,card,ident)
        with self.assertRaises(ValueError):
            self.select(change,[2],dict(spec,before='stale'))
        self.select(change,[2],spec)
        revised=self.state['site']
        self.assertEqual(revised['events'],t['events'])
        self.assertEqual([x['id']for x in revised['questions']],[ident])
        self.assertEqual(revised['questions'][0]['answer'],card['body'])
        self.assertNotIn(old_key,self.state['graph'])
        self.assertEqual(self.state['superseded'],[self.story['cards'][2]['id']])
        self.assertEqual(set(self.state['views']),{ident})
        self.assertEqual(ed.prune(self.state),{self.h})

    def test_event_correction_explicit_retirement_and_stable_id(self):
        self.select(self.story,[0])
        t=self.state['site']
        target=next(iter(t['events']))
        old=t['events'][target]
        old['source']['sha']='old-version'
        change=self.second('correct',target)
        card=change['cards'][0]
        spec=ed.correction(t,change,card,target)
        self.assertEqual(spec['retired'],[['old-version',1]])
        with self.assertRaises(ValueError):
            self.select(change,[0],dict(spec,retired=[]))
        self.select(change,[0],spec)
        edited=self.state['site']['events']
        self.assertEqual(list(edited),[target])
        self.assertEqual(edited[target]['body'],card['body'])
        self.assertEqual(edited[target]['source']['sha'],self.h)
        self.assertEqual(self.state['retirements'],[dict(card=card['id'],**spec)])

    def test_no_placeholder_decisions_or_untethered_narrative(self):
        for i in (1,5):
            with self.assertRaises(ValueError):
                self.select(self.story,[i])
        self.assertEqual(self.state['views'],{})
        self.assertEqual(self.state['site']['records'],[])

    def test_independent_questions_need_no_fabricated_milestone(self):
        self.select(self.story,[2])
        t=self.state['site']
        self.assertEqual((t['issues'],t['events'],t['records']),([],{},[]))
        q,=t['questions']
        self.assertIsNone(q['issue'])
        self.assertEqual(q['id'],t['menu_questions'][0]['id'])
        self.assertEqual(ed.targets.source_set(q),{(self.h,1)})
        self.assertEqual(len(list(rag.documents(self.state))),1)
        self.assertEqual(ed.prune(self.state),{self.h})
        graph=self.state['graph']
        missing,views,blocked=ed.knowledge.website(t,graph,{},self.bank)
        self.assertEqual(views,{})
        self.assertEqual(set(blocked),set(self.state['views'].values()))

    def test_vector_reuse_and_invalidated_source(self):
        self.select(self.story,[0,2])
        previous=self.folder/'empty'
        vector=rag.np.ones(1024,dtype=rag.np.float32)/32
        with patch.object(rag,'offline',return_value=nullcontext()),patch.object(
                rag.retrieval_vectors.Store,'_embed',return_value=[vector])as embed:
            folders=[self.folder/str(k) for k in range(3)]
            for f in folders:f.mkdir()
            self.assertEqual(rag.index(folders[0],self.state,previous)['embedded'],1)
            self.assertEqual(rag.index(folders[1],self.state,folders[0])['reused'],1)
            self.state['model_access'].clear()
            self.assertEqual(rag.index(folders[2],self.state,folders[1])['retired'],1)
            self.assertEqual(embed.call_count,1)
            rag.verify(folders[2],self.state)
            with self.assertRaises(ValueError):
                rag.verify(folders[0],self.state)

    def test_revised_answer_and_menu_share_one_verified_original(self):
        root=self.folder
        (root/'site/resident').mkdir(parents=True)
        save=ed.sources.save
        save(root/'site/resident/presentation.json',dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[])))
        save(root/'permissions.json',self.grants)
        self.select(self.story,[0,2])
        original=self.state['site']['questions'][0]
        target=original['id']
        old=root/'before'
        old.mkdir()
        save(old/'study.json',dict(links=self.state['links']))
        change=self.second('correct',target)
        card=change['cards'][2]
        card['heading']='מה עוד מצוין במסמך?'
        self.select(change,[2],ed.correction(self.state['site'],change,card,target))
        ed.prune(self.state)
        with patch.object(ed.preview,'citation_versions',return_value={}):
            ed.pair_index(root,self.state,root,old)
        ed.validate_index(root,self.state)
        self.assertEqual(self.state['site']['menu_questions'][0]['title'],card['heading'])
        with ro(root/'knowledge.sqlite3')as db:
            self.assertIsNone(ed.knowledge.question_route(db,original['title']))
            self.assertEqual(ed.knowledge.question_route(db,card['heading'])[1],
                             set(self.state['links'][card['id']]['claims']))
        self.assertFalse(ed.knowledge.retrieve(root,root,self.bank,original['title']))
        with patch.object(rag,'offline') as backend:
            self.assertEqual(rag.ask(root,self.state,original['title']),rag.empty())
            current=rag.ask(root,self.state,card['heading'])
            self.assertFalse(current['generated'])
            self.assertEqual(current['statements'][0]['text'],card['body'])
            backend.assert_not_called()
        hit,=ed.knowledge.retrieve(root,root,self.bank,card['heading'])
        self.assertEqual(hit['item']['value'],'No award.')
        self.assertEqual(hit['originals'][0]['sha'],self.h)

    def test_reader_switch_keeps_previous_verified_pair_if_files_are_changed(self):
        root=self.folder/'editions/current'
        root.mkdir(parents=True)
        ed.sources.save(root/'edition.json',dict(expected='example'))
        ed.sources.save(self.folder/'current.json',dict(edition='0'*64,receipt='different'))
        root.rename(root.parent/('0'*64))
        with patch.object(jobs,'settings',return_value={}):
            with self.assertRaisesRegex(ValueError,'Different active content receipt'):
                ed.current(self.folder)

    def test_answer_gate_rejects_unsupported_and_invalid_reference(self):
        self.select(self.story,[0])
        root=self.folder
        ed.sources.save(root/'permissions.json',self.grants)
        ed.knowledge.prepare(root,self.state['site'],dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[])),
                    self.state['graph'],self.state['placements'],self.bank,versions={})
        key=next(k for k,v in self.state['graph'].items() if v['kind']=='fact')
        rows=[dict(key=key,title='title',excerpt='quotation',limits=[])]
        with patch.object(rag,'offline',return_value=nullcontext()),patch.object(
                rag,'rank',return_value=rows),patch.object(rag.local_answers,'chat')as select:
            for choice in (dict(statements=[dict(text='invented',refs=[1])]),dict(entries=[]),
                           dict(entries=[-1]),dict(entries=[False]),dict(entries=[1,99])):
                select.return_value=choice
                self.assertEqual(rag.ask(root,self.state,'question'),rag.empty())
            select.return_value=dict(entries=[1],text='forged model wording')
            obj=rag.ask(root,self.state,'question')
            self.assertEqual(obj['mode'],'related')
            self.assertFalse(obj['generated'])
            self.assertTrue(obj['statements'][0]['text'].endswith(self.story['cards'][0]['body']))
            self.assertNotIn('forged',str(obj))
            self.assertEqual(obj['results'][0]['sha'],self.h)
            select.reset_mock()
            self.assertEqual(rag.ask(root,self.state,'question',set()),rag.empty())
            self.state['model_access'].clear()
            self.assertEqual(rag.ask(root,self.state,'question'),rag.empty())
            select.assert_not_called()
        with patch.object(rag,'ask') as ask:
            for scope in ('unknown','context'):
                self.assertEqual(rag.respond(self.folder,self.state,dict(municipality=CITY,query='q',scope=scope)),
                                 rag.empty())
            with self.assertRaises(ValueError):
                rag.respond(self.folder,self.state,dict(municipality='other',query='q'))
            ask.assert_not_called()

    def test_atomic_switch_fails_before_activating_stale_or_invalid_edition(self):
        pointer=self.folder/'current.json'
        pointer.write_text('{"old":true}')
        with patch.object(ed,'current',return_value=dict(edition='current')),patch.object(ed,'verify',
                return_value=(dict(edition='new'),{})):
            with self.assertRaises(ValueError):
                ed.swap(self.folder,self.folder,'stale')
        with patch.object(ed,'verify',side_effect=ValueError('changed source')):
            with self.assertRaises(ValueError):
                ed.swap(self.folder,self.folder,'current')
        self.assertEqual(read(pointer),dict(old=True))
