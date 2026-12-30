"""Regression checks for local export refresh and signed private investigations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from municipal_research.stories import continuing, reusable, series, runtime
import research_evidence_v3 as evidence
from test_resident_dispatch import Fixture, proposed


class Projection(TestCase):
    def setUp(self):
        v=evidence.v1
        base=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(evidence.v2,'WORK',base))
        self.root=v.state.private_folder(base/'source')
        self.history=SimpleNamespace(snapshot='reader',resident_projection=base,
                export=SimpleNamespace(manifest=dict(edition='edition',index='old')))
        self.pin=v.intake.save(self.root,'versions',dict(parent=v._pin(self.history),
            code=evidence.CODE,format=evidence.v2.FORMAT,publication=False,
            levels={'page':1},studies=[]))
        v.intake.put(self.root,'evidence-head.json',dict(pin=self.pin))
        self.history.export.manifest['index']='new'

    def open(self,level=1):
        with patch.object(evidence.v1,'access',return_value=({'page':level},lambda: None)):
            return evidence.project_parent(self.root,self.pin,self.history)

    def test_private_refresh_leaves_original_intact_and_watched(self):
        v=evidence.v1
        root,pin,guard=self.open()
        self.assertNotEqual(root,self.root)
        self.assertEqual(v.intake.load(root,'versions',pin)['derived_from'],self.pin)
        self.assertEqual(v.intake.load(self.root,'versions',self.pin)['parent']['export'],'old')
        guard()
        v.intake.put(self.root,'evidence-head.json',dict(pin='replacement'),replace=True)
        with self.assertRaises(ValueError):
            guard()
        with self.assertRaises(ValueError):
            self.open()

    def test_changed_access_snapshot_or_edition_needs_new_handoff(self):
        for level in (0,2):
            with self.assertRaises(ValueError):
                self.open(level)
        self.history.snapshot='changed'
        with self.assertRaises(ValueError):
            self.open()
        self.history.snapshot='reader'
        self.history.export.manifest['edition']='changed'
        with self.assertRaises(ValueError):
            self.open()

    def test_unchanged_identity_uses_existing_head(self):
        self.history.export.manifest['index']='old'
        self.assertEqual(self.open(),(self.root,self.pin,None))


@skipUnless(hasattr(continuing,'follow_gap'),'Requires installed signed processor')
class Investigation(TestCase):
    def setUp(self):
        self.case=c=Fixture(Path(self.enterContext(TemporaryDirectory())).resolve())
        self.previous=c.limits
        c.brief['evidence_version']='private-v1'
        c.limits=series.capacity(c.desk,dict(runtime.LIMITS,images=16))

    def test_preserve_every_qualified_answer_within_allowance(self):
        c=self.case
        self.assertEqual(self.previous['topics'],1)
        self.assertEqual(c.limits['topics'],2)
        c.revised=[dict(proposed(),question=q) for q in ('שאלה א','שאלה ב','שאלה ג')]
        with patch.object(reusable,'investigate',return_value=({},[])):
            receipt=c.run()
        self.assertEqual(receipt['topics'],2)
        group=receipt['deliveries'][0]
        self.assertEqual(len(group['holds'][-1]['items']),1)
        self.assertEqual(len(c.history['delivery1.proof']['checks']),3)
        self.assertEqual(len({t['review'] for t in group['topics']}),2)
        self.assertFalse(receipt['publication'])

    def test_bounded_gap_never_reopens_a_selected_or_denied_page(self):
        c=self.case
        c.inv.state['file'].update(total=3,allowed=[1,3])
        c.inv.text['file'].update({2:'forbidden',3:'continuation'})
        selection=[dict(doc=c.handle,sha=c.h,physical=1)]
        def run():
            return continuing.follow_gap(c,'proposal',selection,[c.h],'condition',{},1)
        with patch.object(c,'ask',return_value=dict(pages=[c.handle+'/3']*2,reason='clause')) as ask:
            self.assertEqual(run(),[dict(doc=c.handle,sha=c.h,physical=3)])
            self.assertEqual(ask.call_args[0][2]['available'],{c.handle+'/3':'continuation'})
        for n in (1,2):
            with patch.object(c,'ask',return_value=dict(pages=[c.handle+'/'+str(n)])):
                self.assertEqual(run(),[])
        c.tokens=c.limits['tokens']
        self.assertEqual(run(),[])

    def test_lossless_columns(self):
        rows={'a':dict(key='a',qualification=['E1'],limit='?',value='-10'),
              'b':dict(value='',key='b',qualification=[],limit='not established')}
        fields,values=reusable.columns(rows)
        self.assertEqual({k:dict(zip(fields,v,strict=True)) for k,v in values.items()},rows)
        rows['b']['unexpected']=True
        with self.assertRaises(ValueError):
            reusable.columns(rows)

    def test_requested_page_gets_two_new_readings_and_reaches_both_authors(self):
        import pymupdf
        from hashlib import sha256
        from municipal_research.stories import sources
        c=self.case
        with pymupdf.open() as doc:
            for text in ('No award.', 'Scope of notice.'):
                doc.new_page().insert_text((72,72),text)
            raw=doc.tobytes()
        h=sha256(raw).hexdigest()
        (c.root/(h+'.pdf')).write_bytes(raw)
        c.inv.docs['file']['sha']=h
        c.inv.state['file'].update(total=2,allowed=[1,2],searchable=[1,2])
        c.inv.text['file'][2]='Scope of notice.'
        c.inv.handles={h:'file'}
        c.brief['changes']={h:c.brief['changes'][c.h]}
        c.desk.update(documents={h:{}},deliveries=[[h]])
        c.scope['deliveries']=[[h]]
        c.h,c.handle=h,'d'+h[:7]
        (c.root/'permissions.json').unlink()
        sources.save(c.root/'permissions.json',{h:dict(city=4100,uses=c.inv.docs['file']['rights'])})
        original=c.ask
        def ask(role,prompt,body,schema,images=None):
            if role=='check evidence gap':
                c.seq+=1
                return dict(pages=[c.handle+'/2'],reason='check scope')
            if role in ('compose resident changes','independent resident investigation'):
                self.assertEqual(len(body['passages']),2)
                self.assertEqual({v['unexamined'] for v in body['pages'].values()},{0})
            if role=='choose original pages':
                from municipal_research.contracts import parse,encode
                c.seq+=1
                return parse(encode(dict(open=[dict(doc=c.handle,pages=[1])],history=[],
                    searches=[],reason='scope',revisit='check_gap')),schema,legacy=False)
            reply=original(role,prompt,body,schema,images)
            if role=='original' and body['pages'][0]['physical']==2:
                reply['passages'][0].update(original='Scope of notice.',english='Scope of notice.')
            return reply
        c.ask=ask
        with patch.object(reusable,'investigate',return_value=({},[])):
            receipt=c.run()
        self.assertEqual([b['pages'][0]['physical'] for k,b,_ in c.turns if k=='original'],[1,1,2,2])
        self.assertEqual(c.history['delivery1.coverage'][c.handle]['selected'],[1,2])
        self.assertEqual(len(receipt['deliveries'][0]['selection']),2)

    def run_choice(self,primary,alternative,*,pages=('P1',),nomination='Ai1',budget=None):
        from municipal_research.contracts import parse,encode
        c=self.case
        ask=c.ask
        c.revised=[dict(proposed(),answer='Edited answer',effect='A disputed qualification')]
        def reply(role,prompt,body,schema,images=None):
            value=ask(role,prompt,body,schema,images)
            if role=='resolve resident disagreements':
                value['judgments'][0]['alternative']=nomination
                if budget is not None:
                    c.tokens=c.limits['tokens']-budget
            if role=='independent final copy check':
                self.assertNotIn('alternative',body['proposed']['C1'])
                checks=value['checks']
                checks[0]['result']=primary
                if len(checks)==2:
                    if not alternative:
                        checks.pop()
                    else:
                        checks[1].update(result=alternative,pages=list(pages))
            return parse(encode(value),schema,legacy=False)
        c.ask=reply
        with patch.object(reusable,'investigate',return_value=({},[])):
            group=c.run()['deliveries'][0]
        self.assertEqual(sum(role=='independent final copy check' for role,_,_ in c.turns),1)
        return group

    def test_narrow_copy_needs_its_own_complete_proof(self):
        from inputs import digest
        group=self.run_choice('unsupported','supported')
        row,=group['topics']
        self.assertEqual(row['row'],proposed())
        self.assertEqual(row['selected'],'Ai1')
        self.assertEqual(row['proof']['copy'],digest(proposed()))
        self.assertEqual(row['proof']['verdict']['key'],'C2')
        self.assertEqual(group['holds'][0]['hold'],'unsupported')

    def test_no_replacement_when_primary_passes(self):
        row,=self.run_choice('supported','supported')['topics']
        self.assertEqual(row['row']['answer'],'Edited answer')
        self.assertEqual(row['proof']['verdict']['key'],'C1')

    def test_no_unsupported_alternative(self):
        self.assertFalse(self.run_choice('unsupported','unsupported')['topics'])

    def test_no_unchecked_alternative(self):
        self.assertFalse(self.run_choice('unable_to_judge',None)['topics'])

    def test_no_uninspected_alternative(self):
        self.assertFalse(self.run_choice('unsupported','supported',pages=())['topics'])

    def test_keep_primary_review_if_no_spare_budget(self):
        self.assertFalse(self.run_choice('unsupported','supported',budget=10)['topics'])
        self.assertEqual(len(self.case.history['delivery1.proof']['checks']),1)
