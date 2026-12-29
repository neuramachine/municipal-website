"""Synthetic original evidence and sealed role histories. No inference or archive writes."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_review, agent_source, reader_flow, test_compact_review
from .test_agent import run, row, submit
from .test_information_dates import group


class TopicReview(TestCase):
    def setUp(self):
        fixture = test_compact_review.CompactReview()
        fixture.setUp()
        self.packet = dict(fixture.p, compact_review=4, require_year=True)
        self.packet['excerpts']['1'] += (
            '\nClaims end 2027-07-31. Programme 2028. Income 2026. Only if ratified for 2020-2021.')
        self.p = dict(self.packet, developer_rules=True, record_review=2)
        self.a = fixture.answer
        self.a['information_dates'] = [
            group('effective','Claims end','2027-07-31',ref='t1',scope='fact')]
        self.b = deepcopy(self.a)
        self.b['findings'].append(row('topic','education','t1'))
        self.judge = deepcopy(self.b)
        self.judge.pop('information_dates')
        self.judge['review_dates'] = [dict(offer='1',kind='deadline',reason='Claims end')]
        self.confirm = dict(submit(),review_dates=deepcopy(self.judge['review_dates']))

    def test_multi_topic_review_preserves_independent_reads_and_source(self):
        from . import record_review as rr, catalogue_prompt as prompts
        with patch.object(reader_flow, 'seal_overlay'):
            newer = reader_flow.autonomous_review(self.packet, self.packet['bound'], version=7)
        older = dict(newer, record_review=6)
        self.assertTrue(agent_source.current(newer))
        self.assertEqual(newer, dict(self.p, record_review=7))
        self.assertFalse(agent_source.current(dict(newer, record_review=8)))
        self.b['findings'].append(row('topic','environment','t1'))
        next(v for v in self.b['findings'] if v['field']=='purpose')['value'] = 'Broader purpose'
        for history in ((), (self.a,)):
            self.assertEqual(run(older, *history), run(newer, *history))
        def message(p):
            step, _ = run(p, self.a, self.b)
            self.assertEqual(step[1], 'adjudicate')
            return agent.for_transport(p, step[2], 'codex')
        before, after = message(older), message(newer)
        data = reader_flow.input_data(after)
        self.assertIn('topic/employment', data['may_keep'])
        self.assertIn('topic/education', data['required'])
        self.assertIn('topic/environment', data['required'])
        self.assertEqual(before, dict(after, instructions=before['instructions']))
        self.assertIn(prompts.TOPICS, before['instructions'])
        self.assertIn(rr.TOPIC_SCOPE, before['instructions'])
        self.assertNotIn(prompts.TOPICS, after['instructions'])
        self.assertNotIn(rr.TOPIC_SCOPE, after['instructions'])
        self.assertEqual(after['instructions'].count(rr.TOPIC_PROOF), 1)
        self.assertIn(rr.DATES, after['instructions'])
        self.assertLess(len(after['instructions']), len(before['instructions']))

    def test_single_subject_and_visual_review_keep_their_contracts(self):
        b = deepcopy(self.a)
        next(v for v in b['findings'] if v['field']=='title')['value'] = 'Different heading'
        older = dict(self.p, record_review=6)
        newer = dict(self.p, record_review=7)
        step, _ = run(newer, self.a, b)
        self.assertEqual(step[1], 'adjudicate')
        self.assertEqual(len(reader_flow.input_data(step[2])['subject_checks']), 1)
        self.assertEqual(run(newer, self.a, b), run(older, self.a, b))
        def overlay(packet, item):
            packet['overlay_page'] = 1
        with patch.object(reader_flow, 'seal_overlay', overlay):
            current, candidate = [
                reader_flow.autonomous_review(self.packet, self.packet['bound'], version=v)
                for v in (6, 7)]
        self.assertEqual(current, candidate)
        self.assertEqual(candidate['reader_flow'], 9)
        self.assertTrue(agent_source.current(candidate))
        self.assertFalse(agent_source.current(dict(candidate, record_review=7)))

    def test_multi_topic_review_requires_a_cited_ruling_and_never_votes(self):
        p = dict(self.p, record_review=7)
        a = deepcopy(self.a)
        a['findings'].append(row('topic', 'education', 't1'))
        b = deepcopy(a)
        next(v for v in b['findings'] if v['field']=='purpose')['value'] = 'Different purpose'
        step, _ = run(p, a, b)
        data = reader_flow.input_data(step[2])
        omit = 'topic/education'
        self.assertIn(omit, data['may_keep'])
        answer = deepcopy(self.judge)
        answer['keep'] = [v for v in data['may_keep'] if v!=omit]
        answer['findings'] = [v for v in answer['findings'] if agent_review.key(v) not in answer['keep']]
        if 'date' in answer['keep']:
            answer['date_observations'] = []
        answer['review_dates'][0]['kind'] = 'effective'
        topic = next(v for v in answer['findings'] if v['field']=='topic')
        topic.update(status='immaterial', reason='The cited action governs staffing only.')
        step, result = run(p, a, b, answer)
        self.assertIsNone(step)
        self.assertNotIn(omit, result['claims'])
        self.assertIn('topic/employment', result['claims'])
        self.assertIn('education', result['withheld_topics'])
        self.assertEqual(result['label']['dates'], {'meeting':'2025-06-12'})
        agent_review.authorize(p, result)
        topic['refs'] = []
        step, _ = run(p, a, b, answer)
        self.assertEqual(step[1], 'adjudicate')
        self.assertIn(omit, reader_flow.input_data(step[2])['correction']['keys'])

    def test_agreed_subjects_keep_both_positive_checks_and_original_prompt(self):
        older = dict(self.p, record_review=6)
        newer = dict(self.p, record_review=7)
        b = deepcopy(self.b)
        next(v for v in b['findings'] if v['field']=='title')['value'] = 'Different heading'
        step, _ = run(newer, self.b, b)
        self.assertEqual(step[1], 'adjudicate')
        data = reader_flow.input_data(step[2])
        self.assertEqual(set(data['subject_checks']), {'topic/employment', 'topic/education'})
        self.assertEqual(run(newer, self.b, b), run(older, self.b, b))

    def test_topic_prompt_does_not_disclose_individual_votes(self):
        from . import record_review as rr
        p = dict(self.p, record_review=7)
        self.b['findings'].append(row('topic','environment','t1'))
        next(v for v in self.b['findings'] if v['field']=='purpose')['value'] = 'Broader purpose'
        step, _ = run(p, self.a, self.b)
        prior = run(dict(p, record_review=6), self.a, self.b)[0]
        self.assertNotEqual(step, prior)
        common = {k:dict(status='supported', value=k, evidence={'t1':{}})
                  for k in ('title', 'role', 'date', 'purpose', 'topic/employment')}
        more = deepcopy(common)
        more['purpose']['value'] = 'hidden assessment'
        for key in ('topic/education', 'topic/environment'):
            more[key] = dict(status='supported', evidence={'t1':{}})
        for first, second in [(common, more), (more, common)]:
            pair = {'initial':{'rows':first}, 'independent':{'rows':second}}
            self.assertEqual(rr.review_topics(prior, pair, 7), step)
            self.assertIs(rr.review_topics(prior, pair, 6), prior)
            self.assertNotIn('hidden assessment', str(step))
            for field in ('title', 'role', 'date'):
                conflicting = deepcopy(pair)
                conflicting['initial']['rows'][field]['value'] = 'other'
                self.assertIs(rr.review_topics(prior, conflicting, 7), prior)
                damaged = deepcopy(pair)
                for r in damaged.values():
                    r['rows'][field]['status'] = 'ambiguous'
                self.assertIs(rr.review_topics(prior, damaged, 7), prior)
            undated = deepcopy(pair)
            for r in undated.values():
                r['rows']['date'] = dict(status='absent')
            self.assertEqual(rr.review_topics(prior, undated, 7), step)
            missing = deepcopy(pair)
            del missing['initial']['rows']['title']
            self.assertIs(rr.review_topics(prior, missing, 7), prior)

    def test_scope_prompt_only_for_multiple_disputes_with_reused_evidence(self):
        from . import record_review as rr
        def topic(ref):
            return dict(status='supported', evidence={ref:{}})
        a = {'topic/audit':topic('t1'), 'subtype':dict(value='Type A')}
        b = {**a, 'topic/business':topic('t1'), 'subtype':dict(value='Type B')}
        pair = {'initial':dict(rows=a), 'independent':dict(rows=b)}
        self.assertFalse(rr.crowded_dispute(pair))
        b['topic/environment'] = topic('t1')
        self.assertTrue(rr.crowded_dispute(pair))
        b['subtype']['value'] = 'Type A'
        self.assertFalse(rr.crowded_dispute(pair))
        b['subtype']['value'] = 'Type B'
        b['topic/business'] = topic('t2')
        b['topic/environment'] = topic('t3')
        self.assertFalse(rr.crowded_dispute(pair))

    def test_disputed_image_requires_two_transcriptions_and_an_extra_original_quote(self):
        p = dict(self.p, record_review=6)
        p['excerpts']['1'] += '\nSend copies to both parties'
        s = agent_source.Source(p)
        shared = 'The board dismisses the appeal.'
        page = 'p1.image'
        a = row('role','other',page,printed=shared,reason='Separate determination')
        b = row('role','decision_minutes',page,printed=shared,reason='Resolution of the board')
        choice = dict(a,printed='Send copies to both parties',reason='A separate ruling to serve')
        seen = [page,'t1:1-4']
        def assess(proposed=choice,second=b,delivered=seen,source=s):
            alternatives={'role':[dict(a,option='one'),dict(second,option='two')]}
            return agent_review.reading(source,submit(proposed),delivered,alternatives)
        saved = assess()
        self.assertEqual(saved['rows']['role']['verified_role_text'],'t1:1-4')
        self.assertEqual(saved['rows']['role']['value'],'other')
        for decision in [a,dict(choice,printed='Send copies to three parties'),
                         dict(choice,printed='board dismisses'),dict(choice,refs=['t1:1-4'])]:
            self.assertIn('role',assess(proposed=decision)['missing'])
        for change in [dict(printed='Another original'),dict(refs=['p2.image']),
                       dict(refs=[page,'p2.image']),dict(printed='')]:
            self.assertIn('role',assess(second=dict(b,**change))['missing'])
        self.assertIn('role',assess(delivered=[page,'t1:1-3'])['missing'])
        newer = agent_source.Source(dict(p, record_review=7))
        self.assertEqual(assess(source=newer), saved)
        self.assertIn('role', assess(delivered=[page,'t1:1-3'], source=newer)['missing'])
        earlier = agent_source.Source(dict(p,record_review=5))
        self.assertIn('role',assess(source=earlier)['missing'])
        # The image path must not bypass a later loss of page access or textual evidence.
        def evidence(o):
            return dict(rows={'role':dict(o,evidence={page:dict(page=1)})},seen=list(seen))
        reads=dict(initial=evidence(a),independent=evidence(b),adjudicate=evidence(saved['rows']['role']))
        result=dict(catalogue_review=dict(paired_role_quotes=True),readings=reads,
                    claims=dict(role=dict(value='other',verified_by=['adjudicate','initial'])))
        proof=agent_review.role_resolution(result,source_check=s)
        self.assertEqual(proof['source'],page)
        self.assertEqual(proof['text_source'],'t1:1-4')
        self.assertEqual(proof['reader_printed'],shared)
        self.assertFalse(agent_review.role_resolution(result,source_check=earlier))
        reads['independent']['seen'].remove(page)
        self.assertFalse(agent_review.role_resolution(result,source_check=s))
