"""Private proposal, source, Reader, retrieval and pointer integration. Uses a synthetic PDF."""
from copy import deepcopy
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from inputs import CODE,digest,read,ro
import resident_intake as intake
import resident_revision as rev
import resident_preview as preview
import resident_state as state
import story_inbox
from test_resident_dispatch import Fixture


def blank():
    return dict(projects=[],interests=[],as_of='01.01.2026',notices=[],
                continuing=dict(collections=[],windows=[],checks=[],related=[],places=[],code=CODE))


class Revisions(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.f=Fixture(self.home)
        self.h=self.f.h
        self.site=dict(issues=[],events={},records=[],questions=[],links=[],menu_questions=[],
                       source_copies={self.h:'doc-'+self.h[:20]})
        self.doc=self.f.run()
        self.brief=self.f.brief
        self.row=self.doc['deliveries'][0]['topics'][0]['row']
        self.old=blank()
        self.reader=self.home/'reader'
        root=self.reader/'site/resident'
        root.mkdir(parents=True)
        path=intake.put(self.reader,'release.json',{'city':CODE})
        self.parent=rev.sha(path)
        with closing(sqlite3.connect(root/'research.sqlite3')) as db:
            db.execute('create table items(kind,id,title,body,details)')
        archive=story_inbox.observation(self.parent,{},[],{})
        self.base=dict(code=CODE,format=1,archive=archive,data=self.old,prior=None,geography='same',bindings={},
                       publication=False,mode='simulation')
        archive=story_inbox.observation(self.parent,{self.h:dict(file=[1],owner='o')},[self.h],{})
        self.observed=dict(archive=archive,geography='same',denied={},receipts='r')

    def edit(self,**changes):
        self.row.update(changes)
        self.doc['revision']=digest({r['review']:r for r in self.doc['deliveries'][0]['topics']})
        return rev.revise(self.old,self.brief,self.doc,self.site,{})

    def test_one_new_topic_can_have_two_separately_cited_answers(self):
        items=self.doc['deliveries'][0]['topics']
        second=deepcopy(items[0])
        second.update(review=digest('other judgment'))
        second['row'].update(question='באילו תנאים?',views=['story'])
        items.append(second)
        data,changed,held=self.edit()
        self.assertFalse(held)
        self.assertEqual(len(changed),2)
        project,=data['projects']
        self.assertEqual(len(project['questions']),2)
        site,links,_=rev.overlay(self.site,data)
        self.assertEqual((len(site['issues']),len(links)),(1,2))
        self.assertNotEqual(*(q['versions'][0]['review'] for q in project['questions']))
        # Each question can cite its own pages without changing the reviewed topic.
        more=digest('appendix')
        self.site['source_copies'][more]='doc-'+more[:20]
        passage=deepcopy(next(iter(second['evidence'].values())))
        passage['pages'][0]['sha']=more
        second['evidence']['appendix']=passage
        second['row']['support'].append('E2')
        updated=self.edit()[0]
        shared,=updated['projects']
        self.assertEqual([len(q['versions'][0]['proof']) for q in shared['questions']],[1,2])
        self.assertEqual(len(rev.overlay(self.site,updated)[0]['issues']),1)
        # A coincidentally identical label in a separate review is not an instruction to merge.
        second['proof']['receipt']=digest('separate delivery')
        self.assertEqual(len(self.edit()[0]['projects']),2)
        second['proof']=deepcopy(items[0]['proof'])
        second['row']['topic']='נושא נפרד'
        self.assertEqual(len(self.edit()[0]['projects']),2)

    def test_all_projections_are_bound_to_current_answer_and_sources(self):
        self.old['interests']=[dict(id='user',label='מקומי',picks=[])]
        self.old['continuing']['places']=[dict(id='area',name='test',kind='zone',binding='g',
            source='registry',as_of=None,projects=[],points=[])]
        self.brief['places']={'area':dict(name='test',binding='g',kind='zone')}
        data,changed,held=self.edit(views=list(rev.continuing.VIEWS),interests=['user'],
            places=['area'],event_date='2021-02-03',role='specification',deadline='2021-06-01 12:00')
        self.assertFalse(held)
        self.assertFalse(self.old['projects'])
        self.assertEqual(data['continuing']['windows'][0]['status'],'ended')
        self.assertEqual(data['continuing']['places'][0]['projects'][0]['question'],changed[0])
        self.assertEqual(data['interests'][0]['picks'][0]['question'],changed[0])
        self.assertEqual(len(data['continuing']['collections']),1)
        self.assertEqual(len(data['continuing']['checks']),1)
        before=deepcopy(self.site)
        site,links,referrals=rev.overlay(self.site,data)
        self.assertEqual(self.site,before)
        self.assertFalse(site['records'] or referrals[0]['admission'] or data['notices'])
        self.assertEqual(next(iter(site['events'].values()))['observed'],'2021-02-03')
        self.assertEqual(next(iter(links.values()))['sources'][0]['sha'],self.h)
        rows=state.rows_for(data)
        question=rows['question:'+changed[0]]['payload']['metadata']
        self.assertEqual(referrals[0]['revision'],question['revision'])
        self.assertEqual(question['finding'],self.row['answer'])
        self.assertFalse(any(row['uses']['publication'] or row['uses']['external_model'] for row in rows.values()))
        self.assertTrue(all('resident-'+k+':'+changed[0] in rows for k in question['views']))
        self.assertIn('resident-fact:'+question['claims'][0],rows)

    def test_current_sections_require_review_source_and_exact_revision(self):
        data,keys,holds=self.edit(views=list(rev.continuing.VIEWS))
        self.assertFalse(holds)
        q=data['projects'][0]['questions'][0]
        sources=self.site['source_copies']
        groups=preview.reader_sections(data,sources)
        self.assertEqual({g['id'] for g in groups},set(preview.SECTIONS))
        self.assertEqual(len(groups),len(rev.continuing.VIEWS))
        self.assertNotIn('decision',preview.SECTIONS)
        self.assertTrue(all(g['items']==[dict(question=q['id'],revision=q['versions'][-1]['revision'])]
                            for g in groups))
        with self.assertRaisesRegex(ValueError,'Unbound'):
            preview.reader_sections(data,{})
        self.old=data
        self.brief['projects']['T1']['id']=data['projects'][0]['id']
        self.brief['questions']['Q']=dict(id=q['id'],revision=q['versions'][0]['revision'],project='T1')
        changed,_,_=self.edit(views=['tender'],notice='correct',answer='גרסה מתוקנת',project='T1',target='Q')
        latest,=preview.reader_sections(changed,sources)
        self.assertEqual(latest['id'],'tender')
        self.assertNotEqual(latest['items'],groups[0]['items'])
        self.assertFalse(preview.reader_sections(intake.retained(changed,{self.h}),sources))
        changed['projects'][0]['questions'][0]['versions'][-1]['review']=''
        with self.assertRaisesRegex(ValueError,'Unbound'):
            preview.reader_sections(changed,sources)

    def test_unknown_dates_and_restricted_sources(self):
        data,keys,_=self.edit(views=['participation','timeline'],event_date='2022',deadline='partial')
        self.assertEqual(data['continuing']['windows'][0]['status'],'unconfirmed')
        self.assertEqual(next(iter(rev.overlay(self.site,data)[0]['events'].values()))['observed'],'')
        active=intake.retained(data,{self.h})
        self.assertFalse(state.rows_for(active) or active['continuing']['windows'] or active['projects'])

    def test_historical_correction_preserves_previous_version_and_alert_scope(self):
        data,keys,_=self.edit()
        old=deepcopy(data)
        q=data['projects'][0]['questions'][0]
        self.old=data
        self.brief['projects']['T1']['id']=data['projects'][0]['id']
        self.brief['questions']['Q']=dict(id=q['id'],revision=q['versions'][0]['revision'],project='T1')
        changed,_,_=self.edit(notice='correct',answer='הנוסח עודכן',project='T1',target='Q')
        self.assertEqual(data,old)
        self.assertEqual(changed['projects'][0]['questions'][0]['versions'][:1],q['versions'])
        self.assertEqual(changed['notices'][0]['questions'],keys)
        rows=state.rows_for(changed)
        self.assertEqual(rows['question:'+q['id']]['payload']['metadata']['finding'],'הנוסח עודכן')
        self.brief['questions']['Q']['revision']='stale'
        with self.assertRaisesRegex(ValueError,'changed prior'):
            self.edit()

    def test_no_unreviewed_duplicate_or_incomplete_projections(self):
        data,keys,_=self.edit()
        self.old=data
        copy,changed,held=self.edit()
        self.assertFalse(changed)
        self.assertTrue(held)
        self.assertEqual(data,copy)
        self.doc['unassigned']=[self.h]
        self.assertTrue(self.edit()[2])
        self.row['answer']='unreviewed'
        with self.assertRaisesRegex(ValueError,'Modified proposal'):
            rev.revise(self.old,self.brief,self.doc,self.site,{})

    def test_screen_preserves_an_unrelated_answer_with_catalogue_fields(self):
        self.base['reader_fields']={}
        self.observed['reader_fields']={self.h:{'catalog_title':'Record'}}
        entries=self.doc['deliveries'][0]['topics']
        second=deepcopy(entries[0])
        second['review']=digest('other')
        second['row'].update(question='מה מופיע במפרט?',topic='רכש')
        entries.append(second)
        self.doc['revision']=digest({r['review']:r for r in entries})
        key=intake.save(self.home,'editions',self.base)
        intake.put(self.home,'current.json',dict(edition=key))
        case,_,_=intake.record(self.home,key,self.base,self.observed,{})
        self.brief['case']=case
        with (patch.object(rev,'inspect',return_value=(dict(parent=str(self.reader),edition=key),
                self.base,self.observed,self.f.desk,self.doc,self.site)),
              patch.object(intake,'observe',return_value=(self.observed,1,self.reader))):
            raw=rev.propose(self.home,case)
            self.assertEqual(len(raw['changed']),2)
            screened=rev.propose(self.home,case,screen=dict(proposal=digest(raw),
                evidence=digest('assessment'),exclude={second['review']:'Wrong subject'}))
            self.assertEqual(screened['after']['questions'],1)
            data=intake.load(self.home,'editions',screened['target'])
            self.assertEqual(data['reader_fields'],self.observed['reader_fields'])
            self.assertEqual(data['data']['projects'][0]['questions'][0]['title'],self.row['question'])

    def test_private_index_and_reader_move_together_and_can_revert(self):
        key=intake.save(self.home,'editions',self.base)
        intake.put(self.home,'current.json',dict(edition=key))
        case,_,_=intake.record(self.home,key,self.base,self.observed,{})
        report=dict(parent=str(self.reader),edition=key)
        self.brief['case']=case
        with (patch.object(rev,'inspect',return_value=(report,self.base,self.observed,
                self.f.desk,self.doc,self.site)),
              patch.object(intake,'observe',return_value=(self.observed,1,self.reader))):
            proposed=rev.propose(self.home,case)
            self.assertEqual(proposed,rev.propose(self.home,case))
            self.assertEqual(state.pointer(self.home),key)
            with self.assertRaisesRegex(ValueError,'Outdated'):
                rev.change(self.home,case,'old')
            accepted=rev.change(self.home,case,key)
            self.assertEqual(accepted['edition'],proposed['target'])
            folder=self.home/'views'/accepted['view']
            answer=state.lookup(folder,CODE,proposed['changed'][0],guard=lambda:None,
                                pinned=lambda:read(self.home/'current.json')['view'])
            self.assertEqual(answer['results'][0]['answer'],self.row['answer'])
            self.assertEqual(answer['edition'],proposed['after']['view'])
            with ro(folder/state.export.DB) as db:
                self.assertEqual(db.execute("select count(*) from entries where kind='resident-fact'").fetchone()[0],1)
            with patch.object(intake,'observe',return_value=(dict(self.observed,denied={self.h:'held'}),1,self.reader)):
                with self.assertRaisesRegex(ValueError,'permissions'):
                    rev.change(self.home,case,accepted['edition'],rollback=True)
            previous=rev.change(self.home,case,accepted['edition'],rollback=True)
            self.assertEqual(previous['edition'],key)
            self.assertEqual(previous['view'],proposed['before']['view'])
            with self.assertRaisesRegex(ValueError,'Outdated'):
                state.lookup(folder,CODE,proposed['changed'][0],guard=lambda:None,
                             pinned=lambda:read(self.home/'current.json')['view'])

    def test_tampered_index_and_cross_edition_search_are_refused(self):
        data,_,_=self.edit()
        view=rev.materialize(self.home,'key',dict(self.base,data=data),self.observed,self.site,self.reader)
        folder=self.home/'views'/view['view']
        with (folder/state.export.DB).open('ab') as out:
            out.write(b'altered')
        with self.assertRaisesRegex(ValueError,'Modified'):
            state.verify_packet(folder,view['view'])
