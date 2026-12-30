"""Offline tests for the read-only evidence supplement. No auth, network or service."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from inputs import digest,encode
from municipal_research import contracts
from municipal_research.stories import reusable as r
import research_evidence as ev
from test_resident_dispatch import Fixture,proposed


def finding():
    return dict(key='a',subject='school',statement='No award here.',limit='Only this page',
                reason='The invitation is silent.',relation='',requires=[],facets=[],
                gaps=[dict(state='document_absence',detail='winner',resolve='award notice')],
                anchors=[dict(field='answer',span=proposed()['answer'])],direct=['E1'],
                context=[],qualification=[],contrary=[])


class OptionalReview(TestCase):
    def test_existing_turns(self):
        with TemporaryDirectory() as tmp:
            case=Fixture(Path(tmp).resolve())
            case.brief['evidence_version']='private-v1'
            original=case.ask
            def ask(role,prompt,body,schema,images=None):
                props=dict(schema['properties'])
                extra={}
                if props.pop('private_findings',None):
                    self.assertNotIn('private_differences',body)
                    extra['private_findings']=[dict(finding(),reason=role)]
                if props.pop('private_checks',None):
                    self.assertEqual({'A0','B0'},set(body['private_differences']))
                    extra['private_checks']=[dict(compared=['A0','B0'],reason='same silence',
                                                  pages=['P1'],findings=[finding()])]
                response=original(role,prompt,body,contracts.obj(**props),images)
                return contracts.parse(encode(response|extra),schema,legacy=False)
            case.ask=ask
            result=case.run()
            self.assertEqual(result['assignments'],7)
            self.assertIn('delivery1.assertions',case.history)
            item=result['deliveries'][0]['topics'][0]
            f=case.history['delivery1.assertions']['a']['finding']
            self.assertEqual(item['row']['answer'],proposed()['answer'])
            self.assertEqual(f['anchors'][0]['review'],item['review'])
            self.assertEqual(set(f['direct']),item['evidence'].keys())
            self.assertEqual(f['gaps'][0]['state'],'document_absence')
            # Move the exact scripted findings through the production projection and guarded read.
            checked=case.history['delivery1.passages']['checked']
            permissions={digest(x):2 for v in checked.values() for x in v['pages']}
            identity=item['review']
            answer=dict(item['row'],review=identity,version='v',question_id='q',passages=list(item['evidence']))
            group=dict(number=1,checked=checked,answers={identity:answer},
                       assertions=case.history['delivery1.assertions'])
            study=dict(binding=dict(case='sample',key='job'),groups=[group],unassigned=[])
            study['verified']=digest(study)
            h=SimpleNamespace(snapshot='reader',export=SimpleNamespace(manifest=dict(edition='e',index='i')))
            with patch.object(ev,'WORK',case.root),patch.object(ev,'access',return_value=(permissions,lambda:None)):
                folder=case.root/'supplement'
                view=ev.View(folder,ev.stage(folder,[study],h),h)
                key,=view.mappings('research-answer:q')
                packet=view.bundle(key)['records']
                evidence=packet[key]['payload']
                self.assertEqual(evidence['gaps'],f['gaps'])
                self.assertEqual(packet[evidence['direct'][0]]['payload']['limits'],'Example')
                self.assertEqual(view.bundle('research-answer:q')['records']['research-answer:q']['payload']['claim'],
                                 proposed()['claim'])

    def test_optional_packet_overflow_preserves_copy(self):
        self.assertEqual(r.referee({},'rules',{},dict(A0=finding()),12),({},'rules',{}))

    def test_independent_agreement_and_incomplete_adjudication(self):
        f=finding()
        same,other=r.differences([f],[f])
        self.assertEqual(len(same),1)
        self.assertFalse(other)
        verdict=dict(compared=['A0'],pages=['P1'],findings=[f],reason='one')
        for checks in ([],[verdict,verdict],[dict(verdict,pages=[])],[dict(verdict,compared=['B0'])]):
            self.assertFalse(r.settle([],dict(A0=f),checks,dict(E1=dict(pages=['P1']))))
        self.assertFalse(r.normalize(same,{'E1':'id'},[],[]))
        self.assertFalse(r.normalize(same+same,{'E1':'id'},[dict(row=proposed(),review='r')],[]))


class Graph(TestCase):
    def setUp(self):
        self.levels={}
        self.checked={}
        for i in '12345':
            p=dict(sha=digest(i),physical=1,image=digest([i]),grant=digest([i,i]),renderer='test')
            self.levels[digest(p)]=2
            self.checked[i]=dict(pages=[p],review='ok',original='unquoted '+i,english='checked '+i,limits='only '+i)
        def entry(**kw):
            f=dict(finding(),anchors=[],direct=['1'])|kw
            del f['key']
            return dict(finding=f,review=digest(f),verdict=dict(result='confirmed'))
        self.items=dict(base=entry(qualification=['2'],context=['3']),other=entry(direct=['4']),
                        next=entry(direct=['3'],requires=['base'],contrary=['2'],relation='conflict'))
        self.group=dict(number=1,checked=self.checked,assertions=self.items,answers={})
        self.source=dict(binding=dict(case='a',key='key'),groups=[self.group],unassigned=[])
        self.index=lambda key:'assertion:'+digest(['a',1,key])
        self.make=lambda **kwargs:ev.project([self.source],self.levels,**kwargs)

    def test_unselected_and_repeated_are_not_promoted(self):
        self.group['checked']['dup']=deepcopy(self.checked['1'])
        rows,report=self.make()
        self.assertEqual(len(report['passages']),6)
        self.assertCountEqual([i['disposition'] for i in report['passages']],4*['eligible']+['duplicate','withheld'])
        self.assertNotIn('unquoted',str(rows))
        self.assertNotIn('checked 5',str(rows))
        self.assertEqual((rows,report),self.make())

    def test_loss_of_any_role_and_lookup_separation(self):
        before,_=self.make()
        key=digest(self.checked['2']['pages'][0])
        self.levels[key]=1
        self.assertEqual(self.make(lookup=True)[0],before)
        after,report=self.make()
        self.assertEqual(len(after),2)
        self.assertNotIn('checked 2',str(after))
        self.assertIn(self.index('other'),after)
        self.assertEqual(report['passages'][1]['disposition'],'restricted')
        self.levels[key]=0
        self.assertEqual(self.make(lookup=True)[0],after)
        self.assertEqual(ev.changes(before,after)[self.index('next')][0],'withdrawn')

    def test_changed_interpretation_invalidates_only_descendants(self):
        before,_=self.make()
        self.items['base']['finding']['limit']='revised scope'
        after,_=self.make()
        diff=ev.changes(before,after)
        self.assertEqual(diff[self.index('base')][0],'changed')
        self.assertTrue(diff[self.index('next')][3])
        self.assertFalse(diff[self.index('other')][3])

    def test_replacement_reclassification_and_unresolved(self):
        before,_=self.make()
        self.checked['1']['pages'][0]['sha']=digest('replacement')
        self.assertNotIn(self.index('base'),self.make()[0])
        self.levels[digest(self.checked['1']['pages'][0])]=2
        self.assertTrue(ev.changes(before,self.make()[0])[self.index('next')][3])
        self.source['unassigned']=[digest('replacement')]
        rows,report=self.make()
        self.assertNotIn(self.index('base'),rows)
        self.assertEqual(report['passages'][0]['disposition'],'unresolved')

    def test_missing_or_cyclic_dependencies(self):
        self.items['base']['finding']['requires']=['next']
        rows,report=self.make()
        self.assertEqual(len(report['held_assertions']),2)
        self.assertEqual(len(rows),2)
        self.items['base']['finding']['requires']=['absent']
        self.assertEqual(self.make()[0],rows)

    def test_anchors_do_not_supply_proof(self):
        f=self.items['other']['finding']
        a=dict(review='rev',field='answer',span='text')
        f['anchors']=[a]
        self.assertNotIn(self.index('other'),self.make()[0])
        self.group['answers']['rev']=dict(review='rev',version='1',question_id='q',answer='text',passages=['5'])
        rows,_=self.make()
        self.assertNotIn('research-answer:q',rows[self.index('other')]['payload']['direct'])
        self.group['answers']['rev']['answer']='changed'
        self.assertNotIn(self.index('other'),self.make()[0])

    def test_typed_gaps_and_support(self):
        for status in r.STATES:
            self.items['other']['finding']['gaps'][0]['state']=status
            self.assertEqual(self.make()[0][self.index('other')]['payload']['gaps'][0]['state'],status)
        self.items['other']['finding']['direct']=[]
        self.assertNotIn(self.index('other'),self.make()[0])

    def test_transitive_bundle_and_tampered_version(self):
        h=SimpleNamespace(snapshot='reader',export=SimpleNamespace(manifest=dict(edition='e',index='i')))
        with TemporaryDirectory() as tmp, patch.object(ev,'WORK',Path(tmp).resolve()),patch.object(
                ev,'access',return_value=(self.levels,lambda:None)):
            root=ev.WORK/'candidate'
            self.source['verified']=digest(self.source)
            pin=ev.stage(root,[self.source],h)
            view=ev.View(root,pin,h)
            index=view.inventory()
            result=view.bundle(self.index('next'))['records']
            self.assertIn(self.index('base'),result)
            self.assertNotIn(self.index('other'),result)
            self.assertEqual(len(result),5)
            with self.assertRaises(ValueError):
                view.bundle(next(k for k in index if k.startswith('checked-passage:')))
            path=root/'versions'/(pin+'.json')
            path.write_text('{}')
            with self.assertRaises(ValueError):
                view.guard()
            with self.assertRaises(ValueError):
                ev.View(root,pin,h)

    def test_replaced_pin_and_unverified_input_are_rejected(self):
        h=SimpleNamespace(snapshot='reader',export=SimpleNamespace(manifest=dict(edition='e',index='i')))
        with TemporaryDirectory() as tmp, patch.object(ev,'WORK',Path(tmp).resolve()),patch.object(
                ev,'access',return_value=(self.levels,lambda:None)):
            root=ev.WORK/'candidate'
            self.source['verified']=digest(self.source)
            old=ev.stage(root,[self.source],h)
            view=ev.View(root,old,h)
            self.items['base']['finding']['limit']='new review'
            with self.assertRaises(ValueError):
                ev.stage(root,[self.source],h,previous=old)
            del self.source['verified']
            self.source['verified']=digest(self.source)
            new=ev.stage(root,[self.source],h,previous=old)
            self.assertNotEqual(new,old)
            with self.assertRaises(ValueError):
                view.guard()
            with self.assertRaises(ValueError):
                ev.View(root,old,h)

    def test_reopening_rechecks_live_permissions(self):
        h=SimpleNamespace(snapshot='reader',export=SimpleNamespace(manifest=dict(edition='e',index='i')))
        with TemporaryDirectory() as tmp, patch.object(ev,'WORK',Path(tmp).resolve()),patch.object(
                ev,'access',return_value=(self.levels,lambda:None)):
            root=ev.WORK/'candidate'
            self.source['verified']=digest(self.source)
            pin=ev.stage(root,[self.source],h)
            self.levels[digest(self.checked['2']['pages'][0])]=0
            with self.assertRaisesRegex(ValueError,'Page access changed'):
                ev.View(root,pin,h)
            fresh=ev.stage(root,[self.source],h,previous=pin)
            view=ev.View(root,fresh,h)
            self.assertNotIn(self.index('next'),view.inventory())
            self.assertIn(self.index('other'),view.inventory())
