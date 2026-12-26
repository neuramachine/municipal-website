"""Dependency failures on disposable views of the pinned originals."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from inputs import PACKAGE, read
import editorial
import decision_comparisons as cases
import resident_content as content


class Comparisons(TestCase):
    lot='intake-kz-planning-4902-4-2023'

    @classmethod
    def setUpClass(cls):
        cls.root=PACKAGE/'site/resident'
        cls.edition=content.Decisions(*(read(cls.root/name) for name in content.INPUTS))
        cls.citations=read(PACKAGE/'release.json')['citations']
        cls.original=editorial.capture()['book']['comparisons']
        cls.archive=ZipFile(cls.root/'official-sources.zip')
        cls.addClassCleanup(cls.archive.close)

    def setUp(self):
        self.book=deepcopy(self.original)
        self.step=self.book['steps'][self.lot]
        self.event=self.edition.timeline['events'][self.edition.records[self.lot]['milestone']]

    def prepare(self):
        return cases.prepare(self.book,self.edition,self.archive,self.citations)

    def differences(self,before,after):
        return editorial.comparison_differences(*(dict(comparisons=v) for v in
                                                  (before,after,self.book)))['changes']

    def held(self,step=False):
        prepared=self.prepare()
        self.assertEqual(self.original['groups'].keys()-prepared['groups'].keys(),{'lot-900'})
        self.assertEqual(self.lot in prepared['steps'],step)
        self.assertIn(self.lot,prepared['conflicts'])
        self.assertNotIn('warning',prepared['steps'].get(self.lot,{}))
        self.assertEqual(self.original['chains'].keys()-prepared['chains'].keys(),set() if step else {'lot-900'})
        self.assertIn(self.lot,self.edition.records)
        self.assertIn(('lot-900','withheld'),[(x['id'],x['kind']) for x in self.differences(self.original,prepared)])
        self.assertEqual(prepared,cases.prepare(prepared,self.edition,self.archive,self.citations))
        return prepared

    def test_pins_and_independent_chains(self):
        prepared=self.prepare()
        self.assertEqual([len(prepared[k]) for k in ('groups','chains','steps','conflicts')],[7,9,24,5])
        self.assertEqual(cases.visible(self.book),cases.visible(prepared))
        for k,v in prepared['steps'].items():
            self.assertNotIn('review_ref',v)
            self.assertEqual(v['review_status'],'independently_reviewed_codex')
            self.assertEqual(v['human_review'],'not_performed')
            self.assertEqual(k in prepared['conflicts'],bool(v.get('warning')))
        self.assertEqual(self.differences(prepared,prepared),[])
        self.assertEqual(len(prepared['related']['july-joint-hearing']['members']),3)
        self.assertEqual(prepared['groups']['housing-500-501']['chains'],['lot-500','lot-501'])

    def test_missing_and_replaced_register_or_original(self):
        read_bytes=self.archive.read
        for h,register in ((self.step['sha'],False),(self.book['conflicts'][self.lot],True)):
            for missing in (True,False):
                def changed(name):
                    if name.startswith('doc-'+h[:20]):
                        if missing:
                            raise KeyError(name)
                        return b'changed bytes'
                    return read_bytes(name)
                with self.subTest(register=register,missing=missing),patch.object(self.archive,'read',changed):
                    self.held(register)

    def test_warning_withdrawal_is_not_resolution(self):
        del self.step['warning']
        prepared=self.held(True)
        self.assertEqual(prepared['steps'][self.lot]['status'],'נדרש בירור')
        self.assertIn(('Conflict warning','withdrawn'),[(x['type'],x['kind']) for x in
                      self.differences(self.original,prepared)])
        self.book['conflicts'][self.lot]='f'*64
        self.held()

    def test_stale_or_conflicting_decision(self):
        for target,key,value in [(self.event,'observed','2000-12-31'),(self.event,'body',''),
              (self.event,'conflict',True),(self.event,'pages',[9999]),(self.step,'date_role','other'),
              (self.step,'page',-1),(self.step,'decision_revision','0'*64),(self.step,'review_revision','stale'),
              (self.step,'human_review','changed'),(self.step,'sha','f'*64),
              (self.edition.episodes[self.lot],'uncertainty_ids',['unresolved'])]:
            with self.subTest(key=key),patch.dict(target,{key:value}):
                self.held()

    def test_order_members_and_evidence(self):
        chain=self.book['chains']['lot-900']
        chain['members'].reverse()
        self.assertNotIn('lot-900',self.prepare()['chains'])
        chain['members'].reverse()
        self.book['groups']['lot-900']['sources'].append(['',self.step['sha'],9999])
        prepared=self.prepare()
        self.assertNotIn('lot-900',prepared['groups'])
        self.assertIn('warning',prepared['steps'][self.lot])
        del self.book['steps'][self.lot]
        self.held()

    def test_register_impact_stops_at_its_own_chain(self):
        from collections import defaultdict
        import impact
        register=self.book['conflicts']['intake-kz-planning-5741-4-2024']
        graph=defaultdict(lambda: defaultdict(set))
        impact.comparison_links(graph,{register:'register'},self.book)
        self.assertEqual(graph['register']['decision chain'],{'lot-500'})
        self.assertEqual(graph['register']['comparison'],{'housing-500-501'})
        self.assertEqual(graph['register']['conflict warning'],{'intake-kz-planning-5741-4-2024'})

    def test_diff_scope(self):
        previous=deepcopy(self.prepare())
        def diff():
            return [(v['id'],v['kind']) for v in self.differences(previous,self.prepare())]
        row=self.book['groups'].pop('lot-900')
        self.assertEqual(diff(),[('lot-900','withdrawn')])
        self.book['groups']['renamed']=row
        self.assertEqual(diff(),[('lot-900','withdrawn'),('renamed','new')])
        self.book['groups']['lot-900']=self.book['groups'].pop('renamed')
        self.step['warning']+=' '
        self.assertEqual(diff(),[(self.lot,'modified')])
        self.step['warning']=self.original['steps'][self.lot]['warning']
        row['lead']=row['note']
        self.assertEqual(diff(),[('lot-900','modified')])
        row['lead']=self.original['groups']['lot-900']['lead']
        row['sources'].append(['',self.step['sha'],self.step['page']])
        row['binding']=cases.group_binding(row,self.book['chains'])
        self.assertEqual(diff(),[('lot-900','modified')])
