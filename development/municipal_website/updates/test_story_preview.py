"""Source-only, synthetic regressions. No genuine login, reader or archived material."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import pymupdf

import story_preview as preview
from inputs import digest
from municipal_research.stories import discovery, reading, editorial, sources, study


def item(number, kind, evidence):
    return dict(id='sample'+str(number),kind=kind,heading='היכן מצוין השינוי '+str(number)+'?',
                body='לפי המפרט בלבד',date='',role='',support=evidence,review='r')


def example(folder):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((72,72),'Illustrative municipal specification. No award.')
        raw=doc.tobytes()
    h=sha256(raw).hexdigest()
    (folder/(h+'.pdf')).write_bytes(raw)
    name=preview.knowledge.doc(h)
    proof=dict(sha=h,physical=1,grant='research',image=sha256(preview.evidence.page(raw,1)[1]).hexdigest(),
               renderer=preview.evidence.RENDER)
    unit=dict(original='No award.',english='No award.',limits='Illustrative document',review='v1',pages=[proof])
    subject=study.identity('תחבורה')
    story=dict(id=subject,topic='תחבורה',title='תנאי המפרט',aliases=['מפרט לתחבורה'],publication=False,
               checked={'p':unit},qualification='reviewed',
               cards=[item(n,k,['p'])for n,k in enumerate(('milestone','status','answer','council','context','decision'))])
    base=dict(issues=[],events={},links=[],records={'original':{}},menu_questions=[],questions=[],web=[],
              source_copies={h:name},source_formats={name:'application/pdf'})
    manifest=dict(citations={name:h})
    source=dict(sha=h,kind='source',grant='research',rights=dict(inspect=True,research=True))
    snap=dict(objects={h:source})
    return base,story,manifest,snap,h


class StudyTests(unittest.TestCase):
    def test_discovery_join_is_inspection_only_and_bound_to_the_original(self):
        from contextlib import nullcontext
        from unittest.mock import patch
        with TemporaryDirectory() as tmp:
            current, prior, old = [Path(tmp).resolve()/s for s in ('case-next','case-first','review-first')]
            for path in [current,prior,old]:path.mkdir()
            for path in [current,prior]:sources.save(path/'permissions.json',{'same':'snapshot'})
            proof={'job':'first','ledger':'audited'}
            sources.save(old/'interrupted.json',proof)
            handoff=dict(job='first',case=str(prior),items={},snapshot='same',
                         receipt=digest(proof),pending=[['Second',['d1']]])
            sources.save(current/'checked.json',handoff)
            scope=dict(phase='discovery',snapshot='same',story_profile='same',topics=[])
            jobs={prior:('first',scope,'submission_unknown'),
                  current:('next',dict(scope,continuation=digest(handoff)),'review')}
            first=dict(id='old',topic='First')
            second=dict(id='new',topic='Second')
            def study_data(case,folder,stage):
                self.assertEqual(stage,'inspection' if case==prior else 'candidate')
                return [first if case==prior else second],{'fields':{stage:case.name}},{case/'research.sqlite3'}
            with (patch.object(preview.review,'database',side_effect=nullcontext),
                  patch.object(preview.review,'job_info',side_effect=jobs.__getitem__),
                  patch.object(preview,'_single_study',side_effect=study_data)):
                folder=current.parent/'review-next'
                rows,proof,files=preview.reviewed(current,folder,'inspection')
                self.assertEqual({c['id']for c in rows},{'old','new'})
                self.assertEqual(list(proof['fields']),['inspection'])
                self.assertTrue({current/'checked.json',current/'research.sqlite3',prior/'research.sqlite3'}<=files)
                self.assertEqual(preview.reviewed(current,folder,'candidate')[0],[second])
                second['topic']='Unrelated'
                with self.assertRaisesRegex(ValueError,'unexpected subject'):
                    preview.reviewed(current,folder,'inspection')
                second['topic']='Second'
                second['id']='old'
                with self.assertRaisesRegex(ValueError,'Already attempted'):
                    preview.reviewed(current,folder,'inspection')
                second['id']='new'
                (prior/'permissions.json').write_text('{}')
                with self.assertRaisesRegex(ValueError,'grants'):
                    preview.reviewed(current,folder,'inspection')
                (current/'checked.json').write_text('{}')
                with self.assertRaisesRegex(ValueError,'handoff'):
                    preview.reviewed(current,folder,'inspection')

    def test_confirmed_opening_retains_all_support(self):
        samples=[dict(sha=h,physical=n)for h,n in [('a',4),('b',1),('b',24),('b',25),('b',25)]]
        target=dict(evidence=samples,opening=dict(sha='b',physical=25))
        rows=preview.knowledge.source_refs(target)
        self.assertEqual([(v['sha'],v['pages'])for v in rows],[('b',[25,1,24]),('a',[4])])
        old=preview.knowledge.source_refs(dict(evidence=samples))
        self.assertEqual([(v['sha'],v['pages'])for v in old],[('a',[4]),('b',[1,24,25])])
        with self.assertRaises(ValueError):
            preview.knowledge.source_refs(dict(target,opening=dict(sha='a',physical=25)))

    def test_source_history_and_council_question_without_a_registered_decision(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,h=example(Path(temp))
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            timeline,_,_,_=preview.projection(base,[story],bank)
            issue,=timeline['issues']
            self.assertTrue(issue['source_timeline'])
            self.assertEqual(issue['source_aliases'],story['aliases'])
            self.assertEqual(timeline['records'],base['records'])
            self.assertIsNone(timeline['events'][issue['latest']]['record'])
            request,=issue['council_questions']
            menu,=timeline['menu_questions']
            self.assertEqual((menu['kind'],menu['id']),('council-question',request['id']))
            self.assertEqual(menu['records'],[])
            self.assertEqual(menu['detail']['sources'][0]['sha'],h)
            self.assertEqual(menu['detail']['sources'][0]['pages'],[1])
            base['menu_questions'].append(menu)
            with self.assertRaisesRegex(ValueError,'Occupied council question'):
                preview.projection(base,[story],bank)

    def test_add_first_council_question_to_a_legacy_subject(self):
        with TemporaryDirectory()as temp:
            base,story,m,s,h=example(Path(temp))
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            first=dict(story,cards=story['cards'][:1])
            timeline,*_=preview.projection(base,[first],bank)
            issue,=timeline['issues']
            del issue['council_questions']
            added=dict(story,id='second',subject_research=1,cards=[story['cards'][3]],
                change=dict(action='extend',target=issue['id'],anchors=[],revision='proof'))
            updated,*_=preview.projection(timeline,[added],bank)
            self.assertNotIn('council_questions',issue)
            question,=updated['issues'][0]['council_questions']
            self.assertEqual(question['order'],1)
            self.assertEqual(question['id'],updated['menu_questions'][0]['id'])

    def test_unresolved_opening_only_holds_affected_answer(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,h=example(Path(temp))
            grants,bank=preview.enroll([story],base,m,s,'parent','study')
            answer=next(c for c in story['cards']if c['kind']=='answer')
            answer['opening']=''
            t,g,places,detail=preview.projection(base,[story],bank)
            self.assertTrue(t['events'])
            self.assertFalse(any(v['kind']=='answer'for v in g.values()))
            self.assertIn(answer['id'],[v.get('card')for v in detail['holds']])
            answer['opening']='oforeignp1'
            with self.assertRaises(ValueError):
                preview.projection(base,[story],bank)

    def test_exact_question_returns_only_its_checked_passages(self):
        import sqlite3
        with TemporaryDirectory() as temp:
            folder=Path(temp).resolve()
            base,story,m,s,h=example(folder)
            story['checked']['q']=dict(story['checked']['p'],english='A separate checked passage.')
            story['cards'].append(item('other','context',['q']))
            grants,bank=preview.enroll([story],base,m,s,'parent','study')
            sources.save(folder/'permissions.json',grants)
            timeline,graph,places,_=preview.projection(base,[story],bank)
            design=dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[]))
            preview.knowledge.prepare(folder,timeline,design,graph,places,bank)
            query=next(c['heading'] for c in story['cards'] if c['kind']=='answer')
            lookup=lambda q:preview.knowledge.retrieve(folder,folder,bank,q)
            self.assertEqual(len(lookup(story['title'])),2)
            hits=lookup(' '+query+' ')
            self.assertEqual([r['item']['value'] for r in hits],['No award.'])
            self.assertEqual(lookup('\u00a0\r\n'.join(query.split())),hits)
            self.assertFalse(hits[0]['generation'])
            self.assertEqual(hits[0]['originals'][0]['sha'],h)
            self.assertFalse(lookup(story['cards'][0]['body']))
            with sqlite3.connect(folder/'knowledge.sqlite3') as db:
                db.execute("insert into items select kind,'duplicate',replace(title,' ','  '),body,details from items")
                db.commit()
                self.assertFalse(lookup(query))
                db.execute("delete from items where id='duplicate'")
                db.execute("update knowledge_objects set revision='stale' where kind='fact'")
                db.commit()
                with self.assertRaisesRegex(ValueError,'Stale question evidence'):
                    lookup(query)
            db.close()

    def test_reader_rechecks_lookup_inputs_and_exact_support(self):
        import sqlite3
        from contextlib import closing
        with TemporaryDirectory() as temp:
            folder=Path(temp).resolve()
            base,story,m,s,_=example(folder)
            grants,bank=preview.enroll([story],base,m,s,'parent','study')
            timeline,graph,places,_=preview.projection(base,[story],bank)
            design=dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[]))
            info=preview.knowledge.prepare(folder,timeline,design,graph,places,bank)
            with closing(sqlite3.connect(folder/'knowledge.sqlite3')) as db:
                def verify():
                    preview.verify_questions(db,graph,info['projected'])
                verify()
                for change in ("update items set details=json_set(details,'$.links',json('[]'))",
                               "update items set body='answer body'",
                               "update vector_inputs set input='answer body'",
                               "delete from terms"):
                    with self.subTest(change=change):
                        db.execute(change)
                        with self.assertRaisesRegex(ValueError,'routing or citations'):
                            verify()
                        db.rollback()
                        verify()

    def test_withdrawn_question_cannot_fall_back_to_a_project(self):
        with TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            base,story,m,s,_=example(root)
            grants,bank=preview.enroll([story],base,m,s,'parent','study')
            sources.save(root/'permissions.json',grants)
            design=dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[]))
            answer=next(c for c in story['cards'] if c['kind']=='answer')
            query=answer['heading']
            story['aliases'].append(query)
            def make(label,previous=None):
                target=root/label
                target.mkdir()
                timeline,graph,places,_=preview.projection(base,[story],bank)
                info=preview.knowledge.prepare(target,timeline,design,graph,places,bank,previous=previous)
                self.assertFalse(info['held'])
                return target
            lookup=lambda folder,title:preview.knowledge.retrieve(root,folder,bank,title)
            first=make('first')
            self.assertTrue(lookup(first,query))
            story['cards'].remove(answer)
            second=make('second',first)
            third=make('third',second)
            for folder in (second,third):
                self.assertFalse(lookup(folder,query))
                self.assertFalse(lookup(folder,'  '+query+' '))
                self.assertFalse(lookup(folder,'  '.join(query.split())))
                self.assertTrue(lookup(folder,story['title']))
            # No withdrawn data or unused pages from a previous sqlite file in the new copy.
            clean=root/'clean'
            clean.mkdir()
            timeline,graph,places,_=preview.projection(base,[story],bank)
            retired=[preview.knowledge.title_key(query)]
            info=preview.knowledge.prepare(clean,timeline,design,graph,places,bank,withdrawn_titles=retired)
            self.assertFalse(lookup(clean,query))
            self.assertTrue(lookup(clean,story['title']))
            with preview.knowledge.ro(clean/'knowledge.sqlite3') as db:
                preview.verify_questions(db,graph,info['projected'],retired)
                with self.assertRaisesRegex(ValueError,'Missing title withdrawal'):
                    preview.verify_questions(db,graph,info['projected'],[])
            story['cards'].append(answer)
            self.assertTrue(lookup(make('restored',third),query))

    def test_one_held_answer_does_not_retire_a_separate_checked_passage(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,_=example(Path(temp))
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            story['checked']['second']=dict(story['checked']['p'],english='A different checked condition.')
            missing=deepcopy(story['checked']['p'])
            missing['pages'][0]['sha']='x'*64
            story['checked']['missing']=missing
            story['cards'].append(item('affected','answer',['second','missing']))
            data,graph,_,report=preview.projection(base,[story],bank)
            self.assertTrue(any(x['value']=='A different checked condition.' for x in graph.values()))
            self.assertNotIn('sampleaffected',report['links'])
            self.assertIn('sampleaffected',[r['card']for r in report['holds']])
            self.assertFalse(any(u['sha']=='x'*64 for x in graph.values() for u in x['evidence']))

    def test_private_pair(self):
        with TemporaryDirectory() as temp:
            folder=Path(temp).resolve()
            base,story,m,s,h=example(folder)
            old=deepcopy(base)
            grants,bank=preview.enroll([story],base,m,s,'parent','study')
            sources.save(folder/'permissions.json',grants)
            timeline,graph,places,detail=preview.projection(base,[story],bank)
            self.assertEqual(base,old)
            self.assertEqual(len(detail['holds']),1)
            self.assertEqual(timeline['records'],base['records'])
            self.assertEqual(len(timeline['events']),1)
            self.assertEqual(next(iter(timeline['events'].values()))['observed'],'')
            self.assertEqual(len(timeline['issues'][0]['council_questions']),1)
            design=dict(evidence=[],episodes=[],topic_graph=dict(nodes=[],assignments=[]))
            version=preview.knowledge.prepare(folder,timeline,design,graph,places,bank)
            self.assertFalse(version['held'] or version['generation'])
            final=sources.read(folder/'timeline.json')
            self.assertEqual(final['questions'][0]['parts'][0]['sources'][0]['sha'],h)
            hits=preview.knowledge.retrieve(folder,folder,bank,story['aliases'][0])
            self.assertEqual(len(hits),1)
            self.assertEqual(hits[0]['item']['value'],'No award.')
            self.assertNotIn('לפי המפרט בלבד',str(hits))
            self.assertFalse(preview.knowledge.retrieve(folder,folder,bank,'unknown object'))
            with self.assertRaises(ValueError):
                (folder/(h+'.pdf')).write_bytes(b'changed')
                preview.knowledge.retrieve(folder,folder,bank,story['title'])

    def test_rights_change(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,h=example(Path(temp))
            m['preview_admissions']=dict(m['citations'])
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            self.assertFalse(bank)
            timeline,graph,_,detail=preview.projection(base,[story],bank)
            self.assertEqual(timeline,base)
            self.assertTrue(detail['holds'])
            self.assertFalse(graph)
            s['objects'][h]['withdrawn']=True
            with self.assertRaises(ValueError):preview.enroll([story],base,m,s,'parent','study')

    def test_local_invalidation(self):
        with TemporaryDirectory() as temp:
            _,story,_,s,h=example(Path(temp))
            story['checked']['q']=deepcopy(story['checked']['p'])
            story['checked']['q']['pages'][0]['sha']='new'
            story['cards'].append(item('other','answer',['q']))
            self.assertEqual(preview.review.invalidations([story],s['objects']),{'sampleother':['new']})

    def test_multisource_event_does_not_hide_another_story(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,h=example(Path(temp))
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            another=deepcopy(story)
            another['id']='new-subject'
            another['checked']['extra']=deepcopy(story['checked']['p'])
            another['checked']['extra']['pages'][0]['sha']='another'
            another['cards']=[item('mixed','milestone',['p','extra'])]
            data,_,positions,info=preview.projection(base,[another,story],dict(bank,another=bank[h]))
            self.assertEqual(set(positions),{story['id']})
            self.assertEqual(len(data['events']),1)
            self.assertTrue(any(x.get('card')=='samplemixed' for x in info['holds']))

    def test_full_context_without_synthesizing_an_event_or_a_link(self):
        with TemporaryDirectory() as temp:
            base,story,m,s,h=example(Path(temp))
            _,bank=preview.enroll([story],base,m,s,'parent','study')
            k='a'*64
            story['checked']['extra']=deepcopy(story['checked']['p'])
            story['checked']['extra']['pages'][0].update(sha=k,physical=4)
            story['cards'].extend([item('two','milestone',['p','extra']),
                                   item('more','connection',['p','extra'])])
            data,graph,_,report=preview.projection(base,[story],dict(bank,**{k:bank[h]}),{k:'Original'})
            self.assertEqual(len(data['events']),1)
            self.assertFalse(data['links'])
            cards=data['issues'][0]['source_checks']
            self.assertEqual([r['id'] for r in cards],['sampletwo','samplemore'])
            for card in cards:
                trace=report['links'][card['id']]
                self.assertEqual(trace['placement'],'source_checks')
                self.assertEqual({u['sha']:u['pages'] for u in card['sources']},{k:[4],h:[1]})
                self.assertEqual(next(r['title'] for r in card['sources'] if r['sha']==k),'Original')
                self.assertEqual(len(trace['claims']),2)
                self.assertTrue(all(graph[i]['revision']==v for i,v in trace['claims'].items()))
            restricted,_,_,info=preview.projection(base,[story],bank)
            self.assertNotIn('source_checks',restricted['issues'][0])
            self.assertTrue({'sampletwo','samplemore'}<={r.get('card')for r in info['holds']})

    def test_metadata_revision_only_withdraws_dependent_cards(self):
        with TemporaryDirectory() as temp:
            _,story,_,s,h=example(Path(temp))
            story['checked']['q']=deepcopy(story['checked']['p'])
            story['checked']['q']['pages'][0]['sha']='b'
            s['objects']['b']=dict(s['objects'][h],sha='b',grant='reclassified')
            story['cards'].append(item('cross','answer',['p','q']))
            self.assertEqual(preview.review.invalidations([story],s['objects']),{'samplecross':['b']})

    def test_blind_enrolment(self):
        handles={'12345678':'a','98765432':'b','cba65432':'c'}
        text={'a':{1:'location Alpha',2:'service Beta'},'b':{1:'ALPHA service'},'c':{1:''}}
        state={d:dict(total=len(v),allowed=list(v),searchable=[i for i,t in v.items()if t])for d,v in text.items()}
        inv=SimpleNamespace(handles=handles,text=text,state=state,listings={})
        before=discovery.Browser(inv,['98765432'])
        query=[dict(terms=['alpha','service'],offset=0)]
        self.assertEqual(before.panel(query)['cards'],[])
        after=discovery.Browser(inv)
        self.assertEqual([c['doc']for c in after.panel(query)['cards']],['d9876543'])
        self.assertNotIn('dcba6543',after.docs)
        valid,gaps=after.validate([dict(doc='d1234567',pages=[1,2,45])],set(after.docs),dict(pages=1,documents=1))
        self.assertEqual(valid,[('d1234567',1)])
        self.assertEqual(len(gaps),2)

    def test_partial_uncertainty(self):
        passage=dict(pages=['I1'],compared=['A1','B1'],english='Term uncertain',original='abc',basis='visible',limits='date')
        bad=dict(passage,compared=['B5'])
        verdict=dict(passages=[bad,passage],unresolved=['omission'])
        valid,gaps=reading.accepted(verdict,{'A1':passage,'B1':passage},{'I1':{'sha':'h'}},None,'r')
        self.assertEqual((len(valid),len(gaps)),(1,2))
        self.assertEqual(next(iter(valid.values()))['limits'],'date')
        self.assertTrue(all(editorial.valid_date(v)for v in ('','2024','2024-03','2024-02-29')))
        self.assertFalse(any(editorial.valid_date(v)for v in ('2023-02-29','04/2024','2024-9')))

    def test_missing_independent_assessment(self):
        packet=dict(story='one',title='example',aliases=[],originals={},cards=[])
        response=dict(method='independent AI',story='one',human=False,items=[])
        with self.assertRaises(ValueError):
            preview.review.judgments(packet,response)

