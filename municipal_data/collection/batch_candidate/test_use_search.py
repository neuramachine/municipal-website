"""Private fixtures. A local match is a lead and cannot authorize storage."""
from contextlib import closing, nullcontext
from copy import deepcopy
from hashlib import sha256
import os
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import approval, store, agent, agent_source as source, use_search as search, test_catalogue
from .test_agent import packet, row, run, submit
from .test_catalogue import payload
from .test_document_investigation import current

LIMIT = 'No holder may copy this entire document.'
NOTICE = 'Only bidders may not copy this document.'


def review(p):
    return dict(current(p), compact_review=4, critical_review=4, workspace_version=2,
                delivery_version=2, date_review=2, focused_review=1, pdf_review=1, scope_years=[2025])


class LocalSearch(TestCase):
    def setUp(self):
        self.old = review(packet('Official record', LIMIT, 'Material '*3000))
        self.p = dict(self.old, nonbidder_run=71, use_search=dict(index=search.PIN, page=2))

    def test_position_count_and_version(self):
        norm = ''.join(c for c in LIMIT.lower() if c.isalpha())
        keys = {sha256(norm[i:i+search.WIDTH].encode()).digest()
                for i in range(len(norm)-search.WIDTH+1)}
        self.assertEqual(search.coverage(LIMIT.replace(' ', '\n  '), keys), len(norm))
        self.assertGreater(len(search.fingerprints()), 0)
        self.assertEqual(L.digest(search.INDEX), search.PIN)
        with patch.object(search, 'fingerprints', return_value=keys):
            self.assertEqual(search.candidate(self.old), self.p['use_search'])
            for change in (dict(excerpts={'1':LIMIT}), dict(format='.xlsx'), dict(listing_context={'source':'page'}),
                           dict(bound=dict(self.p['bound'], archive='already')), dict(compact_review=3),
                           dict(excerpts={'1':LIMIT*400, '2':'Z'*33000})):
                self.assertIsNone(search.candidate(dict(self.old, **change)))
        with patch.object(search, 'fingerprints', side_effect=OSError):
            clean = deepcopy(self.old)
            search.attach(clean)
            self.assertEqual(clean, self.old)
        for change in (dict(index='changed'), dict(page=True), dict(page=0), dict(page=4), dict(extra=1)):
            with self.assertRaises(ValueError):
                run(dict(self.p, use_search=dict(self.p['use_search'], **change)))

    def test_no_change_to_openings_or_unflagged_reviews(self):
        self.assertEqual(run(self.old),run(self.p))
        self.assertFalse(payload(run(self.p)[0]).get('use_check'))
        self.assertNotIn('bidder_only',str(run(self.p)[0]))
        with self.assertRaises(ValueError):
            run(dict(self.old,use_search=self.p['use_search']))

    def test_whole_page_does_not_evict_normal_evidence(self):
        p=review(packet('Heading', *['Line\n'*310 for _ in range(24)], NOTICE))
        q=dict(p,nonbidder_run=17)
        s=source.Source(q,role='independent')
        out,_=s.open(['t1','t2','t26:1-1'])
        previous=deepcopy(out['text'])
        search.supplement(s,out,26)
        self.assertEqual(out['text'],previous)
        out,_=s.open(['t1','t2'])
        search.supplement(s,out,26)
        self.assertEqual(out['text'],previous)
        self.assertEqual(str(out['text']).count(NOTICE),1)

class BidderReview(TestCase):
    def setUp(self):
        original, final = test_catalogue.CatalogueTests().sample()
        self.p = dict(review(original), nonbidder_run=17)
        self.p['excerpts']['1'] += ' '+NOTICE
        self.p['excerpts']['2'] += ' '+NOTICE
        next(r for r in final['findings'] if r['field']=='use')['value'] = 'description_only'
        self.reading = dict(deepcopy(final), information_dates=[])
        self.use(self.reading).update(value='bidder_only', printed=NOTICE, reason='It expressly binds bidders alone.')
        self.final = dict(final, findings=[r for r in final['findings'] if r['field']!='date'], date_observations=[])
        self.original = deepcopy(self.reading)
        self.use(self.original).update(value="restricted",reason="First scope concern")
        self.amend = dict(use_scope="bidder_only",ref="t1:1-2",printed=NOTICE,reason="Only bidders subject to clause.")

    @staticmethod
    def use(a):
        return next(r for r in a['findings'] if r['field']=='use')

    def test_declaration_alone_gives_no_use_clearance(self):
        for invalid in (0, -1, True, '17', None):
            self.assertFalse(source.valid_review(dict(self.p,nonbidder_run=invalid)))
        p = deepcopy(self.p)
        del p['nonbidder_run']
        self.assertNotIn('bidder_only', str(run(p)[0]))
        for q,quote in [(p,NOTICE), (self.p,'not present'), (self.p,'')]:
            s = source.Source(q)
            answer = submit(row('use','bidder_only','t1:1-2',printed=quote))
            result = agent.review.reading(s,answer,{'t1:1-2'})
            self.assertTrue(result['rejected'])
            self.assertNotIn('use', result['rows'])

    def test_correction_only_changes_use_and_has_auditable_receipts(self):
        old = dict(self.p)
        del old['nonbidder_run']
        neutral = deepcopy(self.original)
        self.use(neutral).update(value='description_only',printed='')
        for turns in [[], [neutral], [neutral,neutral], [neutral,neutral,self.final]]:
            self.assertEqual(run(self.p,*turns), run(old,*turns))
        check = run(self.p,self.original)[0]
        self.assertEqual(check[:2], ('agent.002','initial'))
        self.assertEqual(payload(check)['prior'],'First scope concern')
        for mode in ('standard','codex'):
            body = agent.for_transport(self.p, deepcopy(check[2]), mode)
            self.assertFalse(body['store'])
            self.assertEqual(body['reasoning']['effort'],'low')
            self.assertEqual(agent.decode(L.encode(self.amend),wire=body['text']['format']['schema']),self.amend)
        next_step = run(self.p,self.original,self.amend)[0]
        self.assertEqual(next_step[:2],('agent.003','independent'))
        self.assertIn('bidder_only',next_step[2]['instructions'])
        self.assertNotIn(self.amend['reason'],str(next_step))
        self.assertNotIn('First scope concern',str(next_step))
        step, result = run(self.p,self.original,self.amend,self.reading,self.final)
        self.assertIsNone(step)
        self.assertEqual(result['state'],'pending_approval')
        self.assertEqual(result['claims']['use']['value'],'description_only')
        self.assertEqual(result['use_context'],dict(nonbidder_run=17,purpose='archive_preservation'))
        self.assertFalse(result['merge_authorized'])
        first=result['readings']['initial']
        self.assertEqual(first['prior_use']['value'],'restricted')
        self.assertTrue(result['inspections'][1]['amended'])
        self.assertEqual(first['rows']['title']['value'],next(f['value'] for f in self.original['findings'] if f['field']=='title'))
        agent.review.authorize(self.p,result)
        with self.assertRaises(ValueError):
            agent.review.authorize(dict(self.p,nonbidder_run=18),result)
        with self.assertRaises(ValueError):
            agent.review.authorize(old,result)
        first['prior_use']['value']='clear'
        with self.assertRaises(ValueError):
            agent.review.authorize(self.p,result)

    def test_one_waiver_or_two_different_pages_cannot_release(self):
        for delta in (dict(value='description_only'),dict(refs=['t2:1-2'])):
            second=deepcopy(self.reading)
            self.use(second).update(delta)
            _,r=run(self.p,self.original,self.amend,second,self.final)
            self.assertEqual(r['state'],'held')
            self.assertTrue(any('same original page' in issue for issue in r['issues']))
        _,r=run(self.p,self.original,self.amend,self.original)
        self.assertEqual(r['state'],'held')
        self.assertFalse(r['merge_authorized'])

    def test_ambiguous_results_leave_original_restriction_in_place(self):
        old=dict(self.p)
        del old['nonbidder_run']
        first=run(old,self.original)[0]
        for change in [dict(use_scope='keep'),dict(printed='fabricated'),dict(ref='t2:1-2'),
                       dict(printed=''),dict(reason=''),dict(extra=True)]:
            step=run(self.p,self.original,dict(self.amend,**change))[0]
            self.assertEqual(step[1:],first[1:])
        step=run(self.p,self.original,dict(invalid=True))[0]
        self.assertEqual(step[1:],first[1:])
        with self.assertRaisesRegex(ValueError,'reviewer'):
            agent.replay(self.p,{'agent.001':{'initial':self.original},'agent.002':{'independent':self.amend}})

    def test_no_correction_outside_the_printed_original_span(self):
        p=deepcopy(self.p)
        p['excerpts']['1']+='\nAnother clause on the page.'
        rejected=dict(self.amend,ref='t1:1-3',printed='Another clause on the page.')
        self.assertTrue(payload(run(p,self.original,rejected)[0])['use_check'])
        self.assertNotIn('bidder_only',run(p,self.original,rejected)[0][2]['instructions'])
        p['excerpts']['1']+='\n'+'Word '*3000
        step=run(p,self.original)[0]
        self.assertNotIn('use_scope',step[2]['text']['format']['schema']['properties'])

    def test_declaration_belongs_only_to_this_preparation(self):
        for run in [None, 7]:
            with closing(store.init(sqlite3.connect(':memory:'))) as db, \
                    patch.dict(os.environ, COLLECTION_USE_SEARCH='1'), \
                    patch.object(source, 'prepare', return_value=review(packet("Municipal record"))), \
                    patch.object(source.use_search, 'attach') as search:
                store.prepare(db, [1], mode='verify', selective=True, agent=True, nonbidder_run=run)
                result=store.packet(db,1)
                if run is not None:
                    search.assert_called_once_with(result)
                    self.assertEqual(result['nonbidder_run'],run)
                else:
                    search.assert_not_called()
                    self.assertNotIn('nonbidder_run',result)

    def test_must_stage_in_the_confirmed_collection(self):
        _,r=run(self.p,self.original,self.amend,self.reading,self.final)
        for run_id in (None,18):
            with closing(sqlite3.connect(':memory:')) as db, \
                    patch.object(approval,'authorize_desk'),patch.object(L,'get',return_value={}), \
                    patch.object(L,'desk_slot',return_value=nullcontext()), \
                    patch.object(L,'worker_write',return_value=nullcontext()), \
                    patch.object(store,'packet',return_value=self.p), \
                    patch.object(approval,'proposal',return_value={'field_review':{'resolution':r}}), \
                    patch.object(approval.queue,'stage') as stage:
                with self.assertRaisesRegex(ValueError,'non-bidder'):
                    approval.stage(db,1,None,run=run_id)
                stage.assert_not_called()

    def test_neither_metadata_nor_first_read_alone_can_clear(self):
        _,proof=run(self.p,self.original,self.amend,self.reading,self.final)
        for stage in ('initial','independent'):
            for patch_row in (dict(printed='missing text'),dict(bidder_only=False),dict(evidence={})):
                result=deepcopy(proof)
                result['readings'][stage]['rows']['use'].update(patch_row)
                with self.assertRaisesRegex(ValueError,'bidder-only'):
                    agent.review.authorize(self.p,result)
        for context in ({},dict(nonbidder_run=17,purpose='publication')):
            with self.assertRaisesRegex(ValueError,'bidder-only'):
                agent.review.authorize(self.p,dict(proof,use_context=context))
