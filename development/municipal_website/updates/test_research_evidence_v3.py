"""Local contract tests. Run worker cases inside a prepared private v3 processor."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from inputs import digest, encode
from municipal_research import contracts
from municipal_research.stories import reusable
from test_resident_dispatch import Fixture, proposed
from test_research_evidence import finding
import research_evidence_v3 as evidence


def clause(scope='independent'):
    f = dict(finding(), scope=scope)
    del f['anchors']
    f['gaps'][0].update(scope='the specification', examined=['E1'])
    return f


@skipUnless('requires_answer' in getattr(reusable, 'GUIDE', ''), 'Needs isolated v3 processor')
class Worker(TestCase):
    def run_case(self, *, scope='independent', copy=True, broken=False, withhold=False,
                 agree=False, interrupt=False):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = Fixture(Path(tmp.name).resolve())
        c.brief['evidence_version'] = 'private-v1'
        c.unchanged = not copy
        f = clause(scope)
        old = c.ask
        def ask(role, prompt, body, schema, images=None):
            props = deepcopy(schema['properties'])
            extra = {}
            if props.pop('private_findings', None):
                self.assertNotIn('private_differences', body)
                self.assertEqual(body['pages']['P1']['unexamined'],0)
                self.assertEqual(body['pages']['P1']['restricted'],0)
                extra['private_findings'] = [dict(f, reason='same' if agree else role)]
            if props.pop('private_checks', None):
                self.assertEqual({'A0','B0'}, set(body['private_differences']))
                extra['private_checks'] = [dict(compared=['A0','B0'], reason='bounded to this page',
                                                  pages=['P1'], findings=[] if withhold else [f])]
                if 'judgments' not in props:
                    return contracts.parse(encode(dict(reason='review', **extra)), schema, legacy=False)
            if role == 'independent final copy check':
                if interrupt:
                    raise InterruptedError('stopped before proof')
                p = props['checks']['items']
                if 'links' in p['properties']:
                    verified = body['clauses_to_check']['a']
                    self.assertEqual(verified['scope'],scope)
                    self.assertEqual(verified['gaps'][0]['examined'],verified['direct'])
                    self.assertEqual(verified['direct'],['E1'])
                    del p['properties']['links']
                    p['required'].remove('links')
            result = old(role, prompt, body, contracts.obj(**props), images)
            if 'clauses_to_check' in body:
                for a in result['checks']:
                    a['links'] = [dict(key='a', field='answer', span=proposed()['answer'],
                        occurrence=2 if broken else 1, parent='complete' if scope=='requires_answer' else 'optional')]
            return contracts.parse(encode(result | extra), schema, legacy=False)
        c.ask = ask
        if interrupt:
            with self.assertRaises(InterruptedError):
                c.run()
            self.assertNotIn('delivery1.assertions', c.history)
            return
        r = c.run()
        items = r['deliveries'][0]['topics']
        checked = c.history['delivery1.passages']['checked']
        levels = {digest(p):2 for v in checked.values() for p in v['pages']}
        answers = {i['review']:dict(answer=i['row']['answer'], review=i['review'],
                   passages=list(checked), version=digest(i), question_id='q') for i in items}
        group = dict(number=1, checked=checked, answers=answers, assertions=c.history['delivery1.assertions'])
        study = dict(binding=dict(case='x', key='job'), unassigned=[], groups=[group])
        rows, _ = evidence.v2.project([study], levels)
        return c, r, study, levels, rows

    def test_no_copy_and_no_disagreement(self):
        for agree in (True,False):
            c, r, _, _, rows = self.run_case(copy=False, agree=agree)
            self.assertEqual(r['authored'],0)
            self.assertEqual('delivery1.adjudication' in c.history,not agree)
            a, = [x['payload'] for x in rows.values() if x['kind']=='assertion']
            self.assertEqual(a['semantics']['scope'],'independent')
            self.assertEqual(a['gaps'][0]['examined'],a['direct'])

    def test_mandatory_parent_with_qualified_context(self):
        _, r, study, levels, rows = self.run_case(scope='requires_answer')
        self.assertEqual(r['assignments'],7)
        key, = [k for k in rows if k.startswith('assertion:')]
        self.assertEqual(rows[key]['payload']['semantics']['scope'],'within reviewed answer')
        view = evidence.View.__new__(evidence.View)
        view.guard,view._rows,view.mode = lambda:None,rows,'local'
        self.assertIn('research-answer:q',view.bundle(key)['records'])
        group = study['groups'][0]
        next(iter(group['answers'].values()))['answer']='changed'
        self.assertNotIn(key,evidence.v2.project([study],levels)[0])
        group['answers'].clear()
        self.assertNotIn(key,evidence.v2.project([study],levels)[0])

    def test_abstention_without_parent_and_bad_link(self):
        for opts in (dict(copy=False),dict(broken=True)):
            c,_,_,_,rows=self.run_case(scope='requires_answer',**opts)
            self.assertIn('delivery1.link_holds',c.history)
            self.assertFalse(any(k.startswith('assertion:') for k in rows))
        _,_,_,_,rows=self.run_case(broken=True)
        a,=[r['payload'] for r in rows.values() if r['kind']=='assertion']
        self.assertFalse(a['anchors'])

    def test_private_withhold_preserves_answer(self):
        c,_,_,_,rows=self.run_case(withhold=True)
        self.assertTrue(c.history['delivery1.evidence_holds'])
        self.assertIn('research-answer:q',rows)
        self.assertFalse(any(k.startswith('assertion:') for k in rows))

    def test_mixed_valid_and_invalid_parent_links(self):
        f=clause('requires_answer')
        records,_=reusable.normalize([(f,dict(result='confirmed'))],{'E1':'p'},['a','b'])
        link=dict(key='a',field='answer',span='word',occurrence=1,parent='complete')
        verdict=dict(links=[link,dict(link,occurrence=2)])
        item=dict(review='a',row=dict(answer='word',support=['E1']),
                  proof=dict(verdict=verdict,receipt='x'))
        self.assertTrue(reusable.link(records,[item],{'E1':'p'}))
        self.assertFalse(records)

    def test_unaccounted_reading_traced_without_promoting_it(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c=Fixture(Path(tmp.name).resolve())
        c.brief['evidence_version']='private-v1'
        c.inv.state['file'].update(total=3,allowed=[1,3])
        call=c.ask
        reads=[]
        def ask(role,prompt,body,schema,images=None):
            if role=='translation review':
                entry=dict(reads[0],compared=['A1','B1'],basis='same')
                return contracts.parse(encode(dict(passages=[entry],unresolved=[],reason='checked')),schema,legacy=False)
            if role=='compose resident changes':
                self.assertEqual(body['pages']['P1']['unexamined'],1)
                self.assertEqual(body['pages']['P1']['restricted'],1)
                self.assertEqual(len(body['passages']),1)
                raise InterruptedError('end of reading fixture')
            response=call(role,prompt,body,schema,images)
            if role=='original':
                reads.append(response['passages'][0])
                if len(reads)==1:
                    response['passages'].append(dict(reads[0],english='Another scope'))
            return response
        c.ask=ask
        with self.assertRaises(InterruptedError):
            c.run()
        stored=c.history['delivery1.passages']
        self.assertTrue(any(x.get('missing')==['A2'] for x in stored['holds']))
        self.assertNotIn('Another scope',str(stored['checked']))

    def test_interrupted_proof(self):
        self.run_case(interrupt=True)

    def test_invalid_dependency_and_gaps(self):
        for state in reusable.STATES:
            f=clause()
            f['gaps'][0]['state']=state
            records,_=reusable.normalize([(f,dict(result='confirmed'))],{'E1':'p'},['a','b'])
            self.assertEqual(bool(records),state!='restricted')
        for dep in ('missing','a'):
            f=dict(clause(),requires=[dep],relation='condition')
            records,_=reusable.normalize([(f,dict(result='confirmed'))],{'E1':'p'},['a','b'])
            self.assertTrue(reusable.link(records,[],{}))
            self.assertFalse(records)


class Overlay(TestCase):
    def setUp(self):
        f=dict(finding(), anchors=[], gaps=[], direct=['p'], contrary=['q'])
        self.base=dict(status='confirmed',initial='x',independent='y',reason='checked',
                       finding=f,sources=dict(p='1',q='2'),job='job',delivery=1)
        self.other=dict(self.base,finding=dict(f,direct=['q'],contrary=[],requires=['first'],relation='depends'),
                        sources=dict(q='2'))
        self.rows={k:dict(revision=v,kind='checked-passage') for k,v in self.base['sources'].items()}

    def test_conflict_and_independent_verification(self):
        for change in [dict(status='validation_incomplete'),dict(independent='x'),
                       dict(disputed=True),dict(sources={'p':'1'}),dict(sources={'p':'x','q':'2'})]:
            extra,held=evidence.additions(self.rows,dict(first=dict(self.base,**change),next=self.other))
            self.assertFalse(extra)
            self.assertEqual(held,['first','next'])

    def test_withdrawal_and_revision(self):
        reviews=dict(first=self.base,next=self.other)
        rows,held=evidence.additions(self.rows,reviews)
        self.assertFalse(held)
        self.assertEqual(len(rows),2)
        self.assertTrue(any(r['payload']['contrary']==['q'] for r in rows.values()))
        revised=dict(first=dict(self.base,reason='new assessment'),next=self.other)
        change=evidence.v1.changes(rows,evidence.additions(self.rows,revised)[0])
        self.assertTrue(any(x[3] for x in change.values()))
        del self.rows['p']
        self.assertFalse(evidence.additions(self.rows,reviews)[0])

    def test_protect_old_root(self):
        with self.assertRaises(ValueError):
            evidence.stage(evidence.WORK/'research-evidence-v2/candidate','',None,())

    def test_interrupted_replacement_and_changed_review(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            root=folder/'research-evidence-v3-test'/'candidate'
            root.parent.mkdir(mode=0o700)
            save=evidence.v1.intake.put
            proof=save(root.parent,'review.json',dict(note='independent'))
            def receipt(name, status='complete'):
                record=dict(parent='base',code=evidence.CODE,status=status,publication=False,
                            proofs={str(proof):evidence.sha(proof)},approved={name:self.base})
                path=save(root.parent,name+'.json',record)
                return path,evidence.sha(path)
            old=receipt('old')
            changed=receipt('other')
            interrupted=receipt('partial','interrupted')
            def parent(view,*args,**kwargs):
                view._rows=deepcopy(self.rows)
                view.guard=lambda:None
                view.mode='local'
            with patch.object(evidence,'WORK',folder),patch.object(evidence.v2,'WORK',folder), \
                    patch.object(evidence.v2.View,'__init__',parent):
                pin=evidence.stage(root,'base',None,old)
                view=evidence.View(root,pin,None)
                with self.assertRaises(ValueError):
                    evidence.stage(root,'base',None,interrupted,previous=pin)
                with patch.object(evidence.v1.intake.os,'replace',side_effect=OSError('interrupt')):
                    with self.assertRaises(OSError):
                        evidence.stage(root,'base',None,changed,previous=pin)
                view.guard()
                new=evidence.stage(root,'base',None,changed,previous=pin)
                with self.assertRaises(ValueError):
                    view.guard()
                with self.assertRaises(ValueError):
                    evidence.View(root,pin,None)
                later=evidence.View(root,new,None)
                save(root.parent,proof.name,dict(note='superseded'),replace=True)
                with self.assertRaises(ValueError):
                    later.guard()
                with self.assertRaises(ValueError):
                    evidence.View(root,new,None)
