"""Private intake, including faults between persistence and pointer replacement."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from inputs import CODE,digest,read
import resident_intake as intake
import resident_state as state
from story_inbox import observation
from test_resident_updates import sample


def original():
    data=sample()
    return observation('a',{'0':dict(owner='o',file=[1]),'1':dict(owner='p',file=[2])},['0','1'],{})


def baseline():
    old=original()
    return dict(code=CODE,format=1,publication=False,data=sample(),archive=old,
                bindings=intake.bindings(sample(),old),geography='map')


def change(base,**options):
    rows=deepcopy(base['archive']['rows'])
    rows.update(options.pop('rows',{}))
    for h in options.pop('withdraw',[]):
        del rows[h]
    now=observation(options.pop('parent','a'),rows,
        [k for k,v in rows.items() if v['reader']],{h:v['classification'] for h,v in rows.items()})
    return dict(archive=now,denied=intake.denied_sources(base,now),geography='map',receipts='pin')|options


class Intake(TestCase):
    def test_verified_catalogue_years_and_roles_remain_distinct_from_dates(self):
        previous={'0':dict(catalog_title='title',document_type='old',catalog_date='2021-02-03'),
                  '1':dict(catalog_title='another') }
        new={'0':dict(catalog_title='title',document_type='new',catalog_year_strings=['2021']),
             '1':dict(catalog_title='changed'),'2':dict(catalog_year_strings=['2023'])}
        rows=original()['rows']
        rows['1']['reader']=False
        self.assertEqual(intake.metadata_delta(previous,new,rows),{
            '0':dict(document_type='new',catalog_year_strings=['2021'],catalog_date=None)})
        self.assertFalse(intake.metadata_delta(new,new,rows))

    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name).resolve()
        self.base=baseline()
        self.key=intake.save(self.home,'editions',self.base)
        intake.put(self.home,'current.json',dict(edition=self.key))

    def save(self,seen):
        return intake.record(self.home,self.key,self.base,seen,{})

    def test_newly_discovered_older_original_and_duplicate_arrival(self):
        seen=change(self.base,rows={'older':dict(reader=True,file=[0],owner='old',classification={})})
        job,item,new=self.save(seen)
        self.assertTrue(new)
        self.assertEqual(item['report']['documents']['older']['kind'],'first_seen')
        self.assertEqual(self.save(seen),(job,item,False))
        self.assertEqual(intake.context(self.home,job)[2],self.base['data'])
        self.assertEqual(intake.current(self.home),(self.key,self.base))

    def test_changed_reader_reuses_only_unchanged_sources(self):
        new=change(self.base,parent='b')
        a=self.save(new)[1]['report']
        self.assertTrue(a['reader_changed'])
        self.assertEqual(a['changes'],0)
        self.assertFalse(a['withheld'])
        now=change(self.base,parent='b',withdraw=['0'],rows={'other':
            dict(file=[0],reader=True,owner='changed',classification={})})
        job,b,_=self.save(now)
        self.assertEqual(b['report']['withheld'],['left'])
        self.assertEqual(b['report']['documents']['0']['kind'],'withdrawn')
        self.assertEqual(b['report']['documents']['other']['kind'],'first_seen')
        self.assertEqual(list(intake.follow.all_questions(intake.context(self.home,job)[2])),['right'])

    def test_provenance_and_permission_are_checked_even_with_new_classification(self):
        for col,value in (('owner','new'),('file',[0]),('reader',False)):
            old=self.base['archive']['rows']['0']
            changed=dict(old,classification={'type':'retagged'})|{col:value}
            report=self.save(change(self.base,rows={'0':changed}))[1]['report']
            self.assertEqual(report['withheld'],['left'])
            self.assertEqual(report['affected'],['left'])
            self.assertEqual(report['documents']['0']['permitted'],col!='reader')
        report=self.save(change(self.base,rows={'0':dict(old,classification={'new':True})}))[1]['report']
        self.assertEqual(report['affected'],['left'])
        self.assertFalse(report['withheld'])
        self.assertEqual(report['documents']['0']['kind'],'reclassified')

    def test_observed_withdrawal_prevents_stale_approval_on_return(self):
        before=change(self.base)
        first=self.save(before)[0]
        later=self.save(change(self.base,withdraw=['0']))[0]
        after=self.save(before)[0]
        self.assertEqual(len({first,later,after}),3)
        self.assertEqual(intake.load(self.home,'queue',after)['prior'],later)
        with patch.object(intake,'observe',return_value=(before,21,Path('reader'))):
            with self.assertRaisesRegex(ValueError,'new observation'):
                intake.scan(self.home,expected=first)
            self.assertFalse(intake.scan(self.home,expected=after)['withheld'])

    def test_interrupted_scan_keeps_prior_work_and_reuses_complete_queue_file(self):
        now=change(self.base,withdraw=['0'])
        with patch.object(intake.os,'replace',side_effect=OSError('interrupt')):
            with self.assertRaises(OSError):
                self.save(now)
        self.assertFalse((self.home/'observed.json').exists())
        self.assertEqual(state.pointer(self.home),self.key)
        job,_,new=self.save(now)
        self.assertTrue(new)
        self.assertEqual([p.stem for p in (self.home/'queue').glob('*.json')],[job])
        self.assertFalse(self.save(now)[2])

    def test_tampered_receipt_and_concurrent_update_block_work(self):
        now=change(self.base)
        job=self.save(now)[0]
        (self.home/'queue'/(job+'.json')).write_text('{}')
        with self.assertRaises(ValueError):
            self.save(now)
        intake.put(self.home,'current.json',dict(edition=digest('changed')),replace=True)
        with self.assertRaisesRegex(ValueError,'edition changed'):
            self.save(now)

    def test_filter_holds_only_dependent_navigation_and_archive_section(self):
        g=self.base['data']
        qs=intake.follow.all_questions(g)
        a,b=[dict(question=k,revision=v['versions'][0]['revision']) for k,v in qs.items()]
        g['projects'][0]['map']={'id':'p'}
        g['continuing']=dict(collections=[dict(steps=[a]),dict(steps=[b])],
                             places=[dict(projects=[dict(project='p')])],windows=[a],
                             checks=[a,b],related=[['left','right']])
        copy=intake.retained(g,{'0'})
        self.assertEqual(copy['continuing']['checks'],[b])
        self.assertFalse(copy['continuing']['related'])
        self.assertEqual(copy['continuing']['collections'],[dict(steps=[b])])
        self.assertEqual(len(copy['continuing']['places']),1)
        held=intake.retained(g,{},geo=False)
        self.assertFalse(held['continuing']['places'])
        self.assertNotIn('map',held['projects'][0])
        self.assertEqual(len(intake.follow.all_questions(held)),2)
        self.assertEqual(len(g['continuing']['checks']),2)
