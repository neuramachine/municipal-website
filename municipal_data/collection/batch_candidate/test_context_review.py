"""Offline context eligibility, date evidence and receipt boundaries."""
from copy import deepcopy
from unittest import TestCase,skipUnless
from unittest.mock import patch

import ledger as L
from .holdout_fixture import historical_inputs
from . import context_review as R, contract as C, test_document as T, workflow as W


def notice():
    p,a=T.source(),T.pair()
    p['bound'].update(published=True,archive='existing',archive_info=dict(text_pages=1))
    p['images']['p1.image']=dict(page=1)
    p['atoms']['a']['refs'].append('p1.image')
    p['spans']['p1.001']='Example Borough library recruitment. Reading programme.'
    for v in a.values():
        v['claims'].remove(T.field(v,'date'))
        T.field(v,'role')['value']='recruitment'
        T.field(v,'title')['value']='library recruitment'
        v.update(meeting_status='not_applicable',visuals=[dict(source='p1.image',legible=True,observation='Full page')],
                 uncertain=[dict(kind='missing',field='date',reason='No dateline',source='p1.image')])
    return p,dict(s0001=a)


def signed():
    p,a=notice()
    for v in a['s0001'].values():
        T.field(v,'role')['value']='council_minutes'
        v['claims'].append(dict(T.field(T.reading(),'date'),source='p1.image',quote='Council 2025 met 12.06.25'))
        v.update(meeting_status='dated',uncertain=[],date_notes=[
            dict(role='signature',source='p1.image',quote='Signed 14.06.25',value='2025-06-14')])
    return p,a


class Routing(TestCase):
    def test_absence_preserves_archive_and_decision_holds(self):
        r=C.resolve(*notice())
        self.assertEqual(('context_only','held',{}),(r['classification'],r['state'],r['label']['dates']))
        g=r['gates']
        self.assertEqual('existing_index',g['context_search']['state'])
        self.assertEqual('absent',g['governing_date']['state'])
        self.assertEqual('held',g['decision_extraction']['state'])
        self.assertEqual('held',g['archive']['state'])
        self.assertIn('Missing source date basis',r['issues'])
        self.assertEqual(2,len([w for w in r['audit']['s0001'] if w.get('state')=='open']))
        self.assertFalse(r['merge_authorized'] or r['date_gate_passed'] or g['context_search']['publication_authorized'])
        self.assertFalse(r['decision_extraction_authorized'])

    def test_missing_does_not_mask_a_contradiction_or_lost_text(self):
        for kind in ('conflict','extraction_defect','source_defect','caution',None):
            p,a=notice()
            warnings=a['s0001']['initial']['uncertain']
            if kind:
                warnings[0]['kind']=kind
            else:
                warnings.clear()
            r=C.resolve(p,a)
            self.assertEqual('held',r['classification'])
            self.assertEqual('held',r['gates']['context_search']['state'])
            self.assertEqual('extraction_defect' if kind=='extraction_defect' else 'unresolved',
                             r['gates']['governing_date']['state'])

    def test_absence_requires_both_readers_and_complete_coverage(self):
        for change in ('visual','extra_page','partial','attempt','auxiliary','warning','missing_read','minutes','report'):
            p,a=notice()
            v=a['s0001']['initial']
            if change=='visual':
                v['visuals'][0]['legible']=False
            elif change=='extra_page':
                p['coverage']['units']=2
            elif change=='partial':
                p['coverage']['sampled']=True
            elif change=='attempt':
                v['claims'].append(T.field(T.reading(),'date'))
            elif change=='auxiliary':
                v['date_notes']=[dict(role='issued',source='p1.image',quote='Issued 12.06.2025',value='2025-06-12')]
            elif change=='warning':
                v['uncertain'].append(dict(v['uncertain'][0],field='issuer'))
            elif change=='missing_read':
                del a['s0001']['initial']
            else:
                for read in a['s0001'].values():
                    T.field(read,'role')['value']='council_minutes' if change=='minutes' else 'budget'
            r=C.resolve(p,a)
            self.assertEqual('held',r['classification'],change)
            self.assertEqual('held',r['gates']['context_search']['state'],change)
            self.assertFalse(r['date_gate_passed'])

    def test_bad_pointer_and_wrong_page(self):
        p,a=notice()
        v=a['s0001']['initial']
        v['uncertain'][0]['source']='p2.image'
        with self.assertRaises(ValueError):
            C.resolve(p,a)
        v['uncertain'][0]['source']='p1.001'
        self.assertEqual('held',C.resolve(p,a)['classification'])

    def test_existing_index_requires_actual_text(self):
        p,a=notice()
        p['bound']['archive_info']['text_pages']=0
        r=C.resolve(p,a)
        self.assertEqual('held',r['gates']['context_search']['state'])
        self.assertEqual([],R.passages(p,r))

    def test_verified_scope_only_and_no_search_for_failed_proof(self):
        p,a=notice()
        p.update(proof_needed=True,excerpts={'1':p['spans']['p1.001']})
        p['bound']['archive']=None
        self.assertIsNone(C.resolve(p,a))
        a['document']=dict(proof={'1':dict(observation='Number changed',finding='numeric')})
        failed=C.resolve(p,a)
        self.assertEqual('context_only',failed['classification'])
        self.assertEqual([],R.passages(p,failed))
        a['document']['proof']['1']=dict(observation='Exact page text',finding='faithful')
        good=C.resolve(p,a)
        self.assertEqual('held',good['state'])
        with patch.object(W,'recheck') as verify:
            self.assertEqual([dict(source='1',text=p['excerpts']['1'])],R.passages(p,good))
            verify.assert_called_once_with(p)
            p['excerpts']['1']+=' Unverified'
            with self.assertRaises(ValueError):
                R.passages(p,good)

    def test_short_signature_is_literal_only(self):
        p,a=signed()
        r=C.resolve(p,a)
        self.assertEqual('2025-06-12',r['meeting_date'])
        for note in r['date_notes']:
            self.assertEqual(('observation','','2025-06-14',None),
                             (note['status'],note['value'],note['proposed_value'],note['action_date']))
            self.assertFalse(note['role_verified'])
        self.assertFalse(r['decision_extraction_authorized'])

    def test_short_signature_needs_unique_agreement_and_full_year(self):
        for change in ('day','year','page','ambiguous','different_role','no_year','one_reader'):
            p,a=signed()
            v=a['s0001']['independent']
            note=v['date_notes'][0]
            if change=='day':
                note['quote']='15.06.25'
            elif change=='year':
                note['value']='1925-06-14'
            elif change=='page':
                note['source']='p2.image'
            elif change=='ambiguous':
                note['quote']='14.06.25 or 15.06.25'
            elif change=='different_role':
                note['role']='issued'
            elif change=='no_year':
                T.field(v,'date')['quote']='Meeting 12.06.25'
            else:
                v['date_notes']=[]
            r=C.resolve(p,a)
            self.assertEqual('held',r['state'],change)
            self.assertFalse(any(n.get('recovery') for n in r['date_notes']),change)


@skipUnless(R.P.DB.exists(),'Private proof ledger required')
class Receipts(TestCase):
    def test_changed_supplement_never_releases_text(self):
        self.enterContext(historical_inputs())
        _,p,_,prior,_=next(row for row in R.F.cases() if row[1]['bound']['id']==R.P.DOC)
        before=deepcopy(prior['proof'])
        fake=L.read(R.F.ROOT/'proof.json')
        fake['input_sha256']='different'
        with patch.object(R.P,'receipt',return_value=fake),self.assertRaises(ValueError):
            R.recovered_rows(p,prior)
        self.assertEqual(before,prior['proof'])
        altered=deepcopy(prior)
        altered['proof']['observations']['2']['observation']='Changed prior success'
        with patch.object(R.P,'receipt',return_value=L.read(R.F.ROOT/'proof.json')),self.assertRaisesRegex(
                ValueError,'Changed original proof observations'):
            R.recovered_rows(p,altered)

    def test_seven_originals_with_local_search(self):
        self.enterContext(historical_inputs())
        result=R.replay()
        docs=result['documents']
        self.assertEqual([27125],result['deferred'])
        self.assertEqual(7,len(docs))
        self.assertEqual({'verified':1,'context_only':1,'held':5},result['counts']['classification'])
        self.assertEqual({'held':6,'pending_approval':1},result['counts']['archive'])
        self.assertEqual({'held':7},result['counts']['decision_extraction'])
        for term,doc in [('תומכות',32775),('ארנונה',32334)]:
            found=R.search(docs,term)
            self.assertEqual({doc},{v['id'] for v in found})
            self.assertTrue(all(v['page']==1 and 'date' not in v for v in found))
        self.assertFalse(R.search(docs,'07:00'))
        index={d['id']:d for d in docs}
        self.assertEqual('extraction_defect',index[32453]['gates']['governing_date']['state'])
        self.assertFalse(index[12602]['proof']['accept'])
        self.assertEqual(2,sum(bool(v.get('recovery')) for v in index[12602]['date_notes']))
        self.assertEqual('unresolved',index[32335]['gates']['governing_date']['state'])
        word=index[30445]
        self.assertTrue(word['proof']['accept'])
        self.assertEqual(28,word['bindings'])
        old=next(d for d in L.read(R.F.PREVIOUS)['documents'] if d['id']==30445)['result']['proof']
        changed=[k for k,v in old['observations'].items() if v!=word['proof']['observations'][k]]
        self.assertEqual(['1'],changed)
        self.assertEqual(12,len(word['proof']['observations']))
        self.assertIn('s0001 unresolved purpose',word['issues'])
        for d in docs:
            self.assertFalse(d['gates']['context_search']['publication_authorized']
                             or d['gates']['archive']['merge_authorized']
                             or d['gates']['decision_extraction']['authorized'])
