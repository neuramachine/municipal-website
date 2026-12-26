"""Private intake, source directories and one-action processing. Never submit an assignment."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import collection_bridge as bridge
import content_actions as actions
import content_jobs as jobs
import subject_sources as sources
from inputs import CITY, digest, read, sha
from municipal_research.stories.sources import save


class Intake(unittest.TestCase):
    def test_optional_covered_reference_is_omitted_and_selected_one_blocks_before_job(self):
        from hashlib import sha256
        import pymupdf as pdf
        def example(hidden):
            with pdf.open() as doc:
                p=doc.new_page()
                p.insert_text((72,72),'Example')
                if hidden:
                    p.draw_rect(pdf.Rect(60,48,150,100),fill=(0,0,0))
                b=doc.tobytes()
            h=sha256(b).hexdigest()
            f=self.home/(h+'.pdf')
            f.write_bytes(b)
            f.chmod(0o600)
            return h
        hidden,ordinary=example(True),example(False)
        (self.home/'content').mkdir()
        with patch.object(jobs,'WORK',self.home):
            self.assertEqual(jobs.screen_originals(self.home,{hidden:1,ordinary:0},optional=True),
                             ({ordinary:0},{hidden:[1]}))
            self.assertEqual(jobs.text_holds(),{hidden:[1]})
        job=self.home/'jobs/12'
        with patch.object(jobs,'worker') as worker:
            for quoted,previous in [(hidden,()),(ordinary,[hidden])]:
                with self.assertRaisesRegex(ValueError,'Possible masked text'):
                    jobs.prepare_job(job,dict(bank=str(self.home)),{},None,None,None,[[quoted]],'view',
                                     knowledge=True,complete=True,references=previous)
            worker.assert_not_called()
        self.assertFalse(job.exists())
        job.mkdir(mode=0o700,parents=True)
        save(job/'intake.json',dict(withheld_references={hidden:[1]}))
        self.assertIn(hidden[:12],jobs.progress(job)['reason'])

    def test_specialist_brief_is_bounded_and_cannot_supply_answers(self):
        from municipal_research.stories import subject
        ordinary=jobs.budget([['a']],knowledge=True)
        focused=jobs.budget([['a']],knowledge=True,focus=['official','committee'])
        self.assertEqual(ordinary['tokens'],159000)
        self.assertEqual(focused,dict(ordinary,tokens=279000))
        self.assertEqual(subject.assignment({}),'')
        for stage in (True,False):
            question=subject.assignment(dict(focus=['geography','planning']),discovery=stage)
            self.assertIn('geography, planning',question)
        for problem in (['committee','committee'],['approve proposal'],['official','unknown']):
            with self.assertRaises(ValueError):
                jobs.budget([['a']],knowledge=True,focus=problem)
        with self.assertRaises(ValueError):
            jobs.budget([['a'],['b']],knowledge=True,focus=['official'])
        with self.assertRaises(ValueError):
            jobs.budget([['a']],focus=['official'])

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        self.request=dict(action='process',prepare=True,selected=['a'],version='incoming',view='base')
        self.after=dict(owner='new',file=[1,2,3,4],reader=True,classification={'topics':[]})
        self.before=dict(self.after,owner='prior',classification={})
        self.grant=dict(file=self.after['file'],city=4100,owner='prior',
                        uses=dict(model=True,research=True,inspect=True,publication=False))

    def test_combined_action_requires_operator_and_exact_new_signature(self):
        new=self.home/'jobs'/'11'
        with patch.object(jobs,'folder',return_value=self.home),patch.object(jobs,'automatic',return_value=True), \
             patch.object(jobs,'prepare',return_value=new) as prepare,patch.object(jobs,'start',return_value=new) as run, \
             patch.object(jobs,'progress',return_value=dict(state='signed',job='exact')), \
             patch.object(actions.editions,'current',return_value=dict(edition='base')):
            with self.assertRaises(ValueError):
                actions.act('live',self.request,owner=False)
            prepare.assert_not_called()
            result=actions.act('live',self.request,owner=True)
            prepare.assert_called_once_with(self.home,['a'],'incoming','base',knowledge=True,references=None)
            run.assert_called_once_with(self.home,'exact')
            self.assertEqual(result,dict(edition='base'))
            self.assertFalse((self.home/'current.json').exists())

    def test_no_guess_after_unconfirmed_or_ambiguous_prepare(self):
        with patch.object(jobs,'automatic',return_value=False),patch.object(jobs,'prepare') as prepare:
            with self.assertRaises(ValueError):
                jobs.process(self.home,self.request)
            prepare.assert_not_called()
        with patch.object(jobs,'automatic',return_value=True),patch.object(jobs,'start') as run, \
             patch.object(jobs,'prepare',return_value=self.home/'jobs'/'21'),patch.object(jobs,'progress') as progress:
            for state in ('closed','submission_unknown','blocked','queued','signature','review'):
                progress.return_value=dict(state=state)
                with self.assertRaises(ValueError):
                    jobs.process(self.home,self.request)
            for bad in [dict(job='other'),dict(prepare=1),dict(selected=[])]:
                with self.assertRaises(ValueError):
                    jobs.process(self.home,dict(self.request,**bad))
            run.assert_not_called()
            jobs.process(self.home,dict(job='manual'))
            run.assert_called_once_with(self.home,'manual')

    def test_source_change_cannot_extend_older_grants(self):
        self.assertTrue(bridge.can_refresh('first_seen',None,self.after,None))
        self.assertFalse(bridge.can_refresh('first_seen',self.before,self.after,None))
        self.assertTrue(bridge.can_refresh('reclassified',self.before,self.after,self.grant))
        for change in (dict(withdrawn=True),dict(file=[1,2,3,5]),dict(city=2),dict(pages={'model':[2]}),
                       dict(uses=dict(self.grant['uses'],model=False))):
            self.assertFalse(bridge.can_refresh('reclassified',self.before,self.after,dict(self.grant,**change)))
        self.assertFalse(bridge.can_refresh('reclassified',self.before,dict(self.after,reader=False),self.grant))
        self.assertFalse(bridge.can_refresh('withdrawn',self.before,self.after,self.grant))
        self.assertFalse(bridge.can_refresh('binding_changed',self.before,self.after,self.grant))

    def test_source_directory_uses_an_independent_query_for_each_delivery(self):
        directory={k:dict(title=k,kind='example')for k in ('מסחר','חינוך')}
        rows={'a':dict(listing=None,words={'1':'חינוך'}),'b':dict(listing=dict(title='מסחר'),words={'1':''})}
        selected=sources.suggestions(directory,[['a'],['b']],rows)
        self.assertEqual([list(s) for s in selected],[['חינוך'],['מסחר']])
        self.assertEqual(sources.suggestions(directory,[['a']],rows),selected[:1])
        self.assertFalse(sources.retrieve(directory,'חינוך',0))
        self.assertFalse(sources.retrieve(directory,'אחר',900))
        self.assertFalse(sources.retrieve(directory,None,900))

    def test_exact_captured_web_page_and_feature_can_be_reopened_locally(self):
        root=self.home/'site'/'resident'
        (root/'web-copies').mkdir(parents=True,mode=0o700)
        file=root/'web-copies'/'temporary'
        file.write_text('מוקד\nשירות מקומי\n')
        file.chmod(0o600)
        version=sha(file)
        file=file.rename(file.with_name(version+'.txt'))
        web=dict(doc='doc-'+version[:20],sha=version,city=CITY,title='מידע',active=True,receipt='review',
                 retrieved='time',final_url='https://example.org/',dates=dict(published=None),blocks=['מוקד','שירות מקומי'])
        save(root/'official-web.json',dict(city=CITY,pages=[web],hidden=[]))
        geo=dict(city=CITY,features=dict(feature=dict(id='feature',name_he='עיר',source='map',geometry=[7])),
                 sources=dict(map=dict(title='map')))
        save(root/'geography.json',geo)
        for name in ('presentation','content'):
            save(root/(name+'.json'),{})
        files={str(p.relative_to(root.parent)):sha(p) for p in root.rglob('*') if p.is_file()}
        save(self.home/'release.json',dict(preview_only=True,files=files,citations={}))
        site=dict(cities=[dict(id=CITY)],records=[])
        with patch('content_inventory.project',return_value=dict(panels={})):
            directory=sources.local_directory(self.home,site)
            self.assertEqual(len(directory),2)
            result=sources.resolve(self.home,site,directory)
            self.assertTrue(all(not v['publication'] and not v['semantic_evidence'] for v in result.values()))
            self.assertEqual([v['blocks'] for v in result.values() if 'blocks' in v],[web['blocks']])
            self.assertFalse(any('geometry' in x for x in result.values()))
            with self.assertRaises(ValueError):
                sources.resolve(self.home,site,{'Rfake':web})
            file.write_text('modified')
            with self.assertRaises(ValueError):
                sources.resolve(self.home,site,directory)

    def test_newly_supplied_classification_does_not_unlock_a_simulation(self):
        h='hash'
        r=dict(items=[dict(sha=h,collection=dict(item=4))])
        with self.assertRaises(ValueError):
            bridge.check_current(dict(simulation=True),r,{}, {},[h])

    def test_owner_links_preserve_web_and_pdf_source_types(self):
        a,b='a'*64,'b'*64
        docs={h:'doc-'+h[:20] for h in (a,b)}
        site=dict(source_copies=docs,source_formats={docs[a]:'text/html',docs[b]:'application/pdf'})
        listing=dict(kind='directory',original=a,pages=[1])
        self.assertEqual(sources.owner_copies(listing,site),[dict(doc=docs[a],format='text/html',sha=a)])
        location=dict(kind='planning',original=b,pages=[4])
        self.assertEqual(sources.owner_copies(location,site),[dict(doc=docs[b],format='application/pdf',sha=b,pages=[4])])
        docs[a]='changed'
        self.assertFalse(sources.owner_copies(listing,site))
