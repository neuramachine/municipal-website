"""Synthetic original evidence and sealed role histories. No inference or archive writes."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import agent, agent_review, agent_source, date_index, reader_flow, test_compact_review
from .test_agent import run, row, submit
from .test_information_dates import group


class RecordReview(TestCase):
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

    def request(self, *answers):
        (sid, role, message), _ = run(self.p, self.a, self.b, *answers)
        body = agent.for_transport(self.p, message, 'codex')
        return role, reader_flow.input_data(body)

    def test_opt_in_preserves_ordinary_packets(self):
        with patch.object(reader_flow, 'seal_overlay'):
            trial = reader_flow.autonomous_review(self.packet,self.packet['bound'])
            self.assertEqual(trial,self.p)
            self.assertIs(reader_flow.autonomous_review(trial,{}), trial)
        self.assertTrue(agent_source.current(trial))
        self.assertNotIn('record_review', self.packet)
        for version in (True, False, 0, 1, '2'):
            self.assertFalse(agent_source.current(dict(trial,record_review=version)))
        self.assertFalse(agent_source.current(dict(self.packet,record_review=2)))
        old = run(self.packet,self.a,self.b)[0][2]
        self.assertNotIn('review_dates',agent.wire_schema(old)['properties'])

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

    def test_prompt_revision_is_bound_to_the_record_and_all_checks(self):
        from . import record_review as rr
        with patch.object(reader_flow, 'seal_overlay'):
            newer = reader_flow.autonomous_review(self.packet, self.packet['bound'], version=3)
            with self.assertRaises(ValueError):
                reader_flow.autonomous_review(self.packet, self.packet['bound'], version=4)
        self.assertEqual(newer, dict(self.p, record_review=3))
        self.assertTrue(agent_source.current(newer))
        self.assertFalse(agent_source.current(dict(newer,record_review=4)))
        for answers in ((), (self.a,), (self.a,self.b), (self.a,self.b,self.judge)):
            old = run(self.p,*answers)[0][2]
            new = run(newer,*answers)[0][2]
            self.assertIn(rr.SCOPE, old['instructions'])
            self.assertIn(rr.MATERIAL, new['instructions'])
            self.assertNotIn(rr.SCOPE, new['instructions'])
            self.assertEqual(rr.SELECT in new['instructions'], len(answers)==2)
            self.assertEqual(new['text'],old['text'])
            self.assertEqual(new['input'],old['input'])
        step, result = run(newer,self.a,self.b,self.judge,self.confirm)
        self.assertIsNone(step)
        agent_review.authorize(newer,result)

    def test_repair_returns_locations_only_to_the_originating_reader(self):
        p = dict(self.p, record_review=5)
        self.assertTrue(agent_source.current(p))
        p['excerpts']['1'] = (p['excerpts']['1'].replace('2025-06-12','Thursday 12.6.25')
                              + '\nCurrent appropriations 2025\nUnrelated number 22025')
        field = next(v for v in self.a['findings'] if v['field']=='date')
        field.update(printed='12.6.25',refs=['t1'])
        obs = self.a['date_observations'][0]
        obs.update(printed='12.6.25',weekday='Thursday',refs=['t1'])
        anchor = dict(obs,function='administrative',printed='2025',normalized='2025',
                      weekday='none',century=True,reason='Current appropriations')
        self.a['date_observations'].append(anchor)
        step, _ = run(p, self.a)
        self.assertEqual(step[1], 'initial')
        request = reader_flow.input_data(step[2])
        self.assertEqual(request['correction']['keys'], ['date'])
        self.assertEqual(request['correction']['literal_lines'],
                         {'12.6.25':['t1:1-1'], '2025':['t1:4-4']})
        self.assertIn('NONOVERLAPPING',request['correction']['citation_check'])
        wire = agent.for_transport(p,step[2],'codex')
        shape = agent.expanded_schema(wire['text']['format']['schema'])
        for group in ('findings','date_observations'):
            for variant in shape['properties'][group]['items']['anyOf']:
                addresses = variant['properties']['refs']['items']['enum']
                self.assertIn('t1:1-1',addresses)
                self.assertIn('t1:4-4',addresses)
                self.assertNotIn('t1:5-5',addresses)
        for version in (2,3):
            prior = run(dict(p,record_review=version),self.a)[0][2]
            self.assertNotIn('literal_lines',reader_flow.input_data(prior)['correction'])
        corrected = dict(field,refs=['t1:1-1'])
        observations = [dict(obs,refs=corrected['refs']),dict(anchor,refs=['t1:4-4'])]
        repair = dict(submit(corrected,dates=observations),information_dates=[])
        decoded = agent.decode(agent.L.encode(repair),p['agent_policy'],wire=wire['text']['format']['schema'])
        self.assertEqual(decoded['date_observations'],observations)
        self.assertEqual(decoded['findings'],[corrected])
        independent = deepcopy(self.a)
        independent['date_observations'] = observations
        next(v for v in independent['findings'] if v['field']=='date').update(corrected)
        step, _ = run(p, self.a, repair)
        self.assertEqual(step[1], 'independent')
        self.assertNotIn('literal_lines', str(step[2]['input']))
        step, result = run(p, self.a, repair, independent)
        self.assertIsNone(step)
        self.assertTrue(result['date_gate_passed'])
        self.assertEqual(result['label']['dates'],{'meeting':'2025-06-12'})
        agent_review.authorize(p,result)

    def test_date_locations_never_expand_the_citation_or_infer_which_match(self):
        from . import record_review
        p = dict(self.p,record_review=5)
        p['excerpts']['1'] = 'Heading 2025\nClaim 2025\n2025\nUncited 2025\n' + p['excerpts']['1']
        obs = dict(self.a['date_observations'][0],printed='2025',refs=['t1:1-3'])
        unseen = dict(obs,printed='Uncited',refs=['t1:4-4'])
        rejected = dict(key='date', submitted=dict(observations=[obs,unseen]))
        issue = dict(rejected=[rejected],keys=['date'])
        msg = record_review.date_feedback(agent_source.Source(p),issue,['t1:1-3'])
        self.assertEqual(msg['literal_lines'],{'2025':['t1:1-1','t1:2-2','t1:3-3']})
        self.assertNotIn('literal_lines',issue)
        self.assertEqual(obs['refs'], ['t1:1-3'])

    def test_printed_weekday_and_separate_dateline_require_two_verified_links(self):
        p = dict(self.p,record_review=5)
        p['excerpts']['1'] = (p['excerpts']['1'].replace('2025-06-12','Thursday 12.6.25')
                              + '\nFiled 09.01.2026\nAnother date 12.01.2026')
        a = self.a
        finding = next(v for v in a['findings'] if v['field']=='date')
        finding.update(printed='12.6.25',refs=['t1:1-1','t1:4-4'])
        meeting = dict(a['date_observations'][0],printed='12.6.25',refs=['t1:1-1'],
                       reason='Thursday 12.6.25',weekday='Thursday')
        dateline = dict(meeting,function='document_dateline',refs=['t1:4-4'],
                        printed='09.01.2026',normalized='2026-01-09',century=True,
                        weekday='none',reason='Later filing of the same minutes.')
        a['date_observations'] = [meeting,dateline]
        step,r = run(p,a,deepcopy(a))
        self.assertIsNone(step)
        self.assertTrue(r['date_gate_passed'])
        self.assertEqual(r['label']['dates'],{'meeting':'2025-06-12'})
        agent_review.authorize(p,r)
        # A different later dateline cannot corroborate the proposed link.
        second = deepcopy(a)
        second['date_observations'][1].update(refs=['t1:5-5'],printed='12.01.2026',normalized='2026-01-12')
        next(v for v in second['findings'] if v['field']=='date')['refs'][1]='t1:5-5'
        step,r = run(p,a,second)
        self.assertIsNone(step)
        self.assertNotIn('date',r['claims'])
        def accepted(packet,first,other):
            s=agent_source.Source(packet)
            result=agent_review.reading(s,dict(a,date_observations=[first,other]),
                                        [f't{j}:1-{size}' for j,size in s.sizes.items()])
            return 'date' in result['rows']
        self.assertFalse(accepted(self.p,meeting,dateline))
        for change in [dict(weekday='none'),dict(weekday='Friday'),dict(reason='12.6.25'),
                       dict(reason='Thursday at noon 12.6.25'),dict(refs=['t1'])]:
            self.assertFalse(accepted(p,dict(meeting,**change),dateline),change)
        for change in [dict(century=False),dict(refs=['t1']),dict(function='referenced_event'),
                       dict(printed='09.01.1926',normalized='1926-01-09'),dict(weekday='Sunday')]:
            self.assertFalse(accepted(p,meeting,dict(dateline,**change)),change)

    def test_disjoint_calendar_pages_survive_both_sealed_readings(self):
        p = dict(self.p, record_review=6)
        self.assertTrue(agent_source.current(p))
        with patch.object(reader_flow, 'seal_overlay'):
            self.assertEqual(reader_flow.autonomous_review(self.packet, self.packet['bound'], version=6),p)
        a = self.a
        field = next(o for o in a['findings'] if o['field']=='date')
        field.update(refs=['p1.image','p2.image'],printed='12.6.25')
        meeting = dict(a['date_observations'][0],printed='12.6.25',refs=['p1.image'],
                       weekday='Thursday',reason='Thursday sitting, damaged text')
        year = dict(meeting,function='administrative',refs=['p2.image'],printed='2025',
                    normalized='2025',century=True,weekday='none',reason='Current budget year')
        a['date_observations'] = [meeting,year]
        b = deepcopy(a)
        next(o for o in b['findings'] if o['field']=='date')['refs'][1]='p3.image'
        b['date_observations'][1]['refs']=['p3.image']
        def inspect(ref):
            return dict(submit(inspect=['p1.image',ref],
                               notes=['Verify damaged date and contemporary budget year.']),
                        information_dates=[])
        replies = inspect('p2.image'),a,inspect('p3.image'),b
        step,result = run(p,*replies)
        self.assertIsNone(step)
        self.assertEqual(result['label']['dates'],{'meeting':'2025-06-12'})
        self.assertEqual(result['claims']['date']['verified_by'],['initial','independent'])
        agent_review.authorize(p,result)
        # The previous version must still ask for its original repair.
        self.assertEqual(run(dict(p,record_review=5),*replies[:2])[0][1],'initial')
        # Two different literals may not be collapsed to a matching ISO value.
        b['date_observations'][0]['printed']='12.06.25'
        next(o for o in b['findings'] if o['field']=='date')['printed']='12.06.25'
        step,result = run(p,*replies)
        self.assertIsNone(step)
        self.assertNotIn('date',result['claims'])

    def test_image_year_needs_two_delivered_pages_and_a_consistent_weekday(self):
        p = dict(self.p, record_review=6)
        s = agent_source.Source(p)
        first,second = 'p1.image','p2.image'
        a = self.a
        field = next(o for o in a['findings'] if o['field']=='date')
        field.update(refs=[first,second],printed='12.6.25')
        meeting = dict(a['date_observations'][0],printed='12.6.25',refs=[first],
                       weekday='Thursday',reason='Actual sitting')
        year = dict(meeting,function='administrative',refs=[second],printed='2025',
                    normalized='2025',century=True,weekday='none',reason='Current budget')
        def accepted(day=meeting,anchor=year,seen=(first,second)):
            value = dict(a,date_observations=[day,anchor])
            return 'date' in agent_review.reading(s,value,list(seen))['rows']
        self.assertTrue(accepted())
        self.assertFalse(accepted(seen=(first,)))
        for update in [dict(weekday='none'),dict(weekday='Sunday'),dict(century=True),
                       dict(normalized='2025-06-14'),dict(printed='11.6.25'),dict(reason='')]:
            self.assertFalse(accepted(day=dict(meeting,**update)),update)
        for update in [dict(refs=[first]),dict(printed='2026'),dict(normalized='2026'),
                       dict(century=False),dict(function='referenced_event'),dict(reason='')]:
            self.assertFalse(accepted(anchor=dict(year,**update)),update)
        field['refs']=[first]
        self.assertFalse(accepted())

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

    def test_disputed_type_returns_only_the_failed_citation_for_reconsideration(self):
        p = dict(self.p, record_review=5)
        p['excerpts']['1'] += '\nMeeting summary'
        a = row('role','committee_minutes','t1:1-2',printed='Public committee record')
        b = row('role','other','t1:4-4',printed='Meeting summary')
        choices={'role':[dict(a,option='one'),dict(b,option='two')]}
        s=agent_source.Source(p)
        wrong = dict(a,printed='Meeting summary',refs=['t1:4-4'])
        check=lambda proposed: agent_review.reading(s,submit(proposed),['t1:1-4'],choices)
        failed=check(wrong)
        self.assertEqual(failed['missing'],['role'])
        self.assertIn('t1:1-2',failed['rejected'][0]['reason'])
        self.assertNotIn(a['printed'],failed['rejected'][0]['reason'])
        self.assertEqual(check(dict(a,printed='committee record'))['rows']['role']['value'],a['value'])
        self.assertEqual(check(b)['rows']['role']['value'],b['value'])
        self.assertEqual(check(dict(wrong,status='ambiguous',value=''))['rows']['role']['status'],'ambiguous')
        choices['role'][0]['printed']='Not present in the original'
        self.assertIn('could not be located',check(a)['rejected'][0]['reason'])

    def test_receiving_reader_resolves_weekday_ownership_before_final_checks(self):
        p = dict(self.p,record_review=5)
        p['excerpts']['1'] += '\nNext sitting Monday 2025-06-16'
        current = dict(self.a['date_observations'][0],weekday='Thursday')
        later = dict(current,printed='2025-06-16',normalized='2025-06-16',
                     refs=['t1:4-4'],weekday='Monday',reason='Next sitting')
        self.a['date_observations'] = [current,later]
        step, _ = run(p,self.a)
        self.assertEqual(step[1],'initial')
        feedback = reader_flow.input_data(step[2])['correction']
        self.assertEqual(feedback['keys'],['date'])
        self.assertIn('conflicting weekday',feedback['rejected'][0]['reason'])
        self.assertEqual(feedback['rejected'][0]['submitted']['observations'][1]['function'],'meeting')
        finding = next(v for v in self.a['findings'] if v['field']=='date')
        clarified = [current,dict(later,function='referenced_event')]
        fix = dict(submit(finding,dates=clarified),information_dates=[])
        second = dict(self.a,date_observations=clarified)
        _, resolved = run(p,self.a,fix,second)
        self.assertEqual(resolved['label']['dates'],{'meeting':'2025-06-12'})
        self.assertEqual(set(resolved['claims']['date']['verified_by']),{'initial','independent'})
        agent_review.authorize(p,resolved)
        conflict = dict(finding,value='',status='conflict',reason='Competing dates in the original')
        abstain = dict(submit(conflict,dates=[current,later]),information_dates=[])
        step, _ = run(p,self.a,abstain,second)
        self.assertEqual(step[1],'adjudicate')
        other = [v for v in self.a['findings'] if v['field']!='date']
        judge = dict(submit(*other,conflict),review_dates=[])
        step, partial = run(p,self.a,abstain,second,judge)
        self.assertIsNone(step)
        self.assertNotIn('date',partial['claims'])

    def test_reviewer_can_correct_consensus_without_changing_originals(self):
        role, data = self.request()
        self.assertEqual(role, 'adjudicate')
        self.assertIn('title',data['required'])
        self.assertIn('use',data['required'])
        self.assertEqual(data['date_offers']['1']['kind'],'effective')
        next(r for r in self.judge['findings'] if r['field']=='title').update(
            value='Public committee record',reason='Private reasoning')
        role, check = self.request(self.judge)
        self.assertEqual(role, 'independent')
        self.assertEqual(check['required'],['title'])
        self.assertNotIn('Private reasoning',str(check))
        self.assertNotIn('kind',check['record_check']['1'])
        self.assertNotIn('disputes',check)
        self.confirm['findings'].append(row('title','Public committee record','t1'))
        step, r = run(self.p,self.a,self.b,self.judge,self.confirm)
        self.assertIsNone(step)
        self.assertEqual(r['information_dates'][0]['kind'],'deadline')
        self.assertEqual(r['label']['title'],'Public committee record')
        self.assertEqual(set(r['claims']['title']['verified_by']), {'adjudicate','corroborate'})
        for name in ('initial','independent'):
            self.assertEqual(r['readings'][name]['information_dates'][0]['kind'],'effective')
            self.assertNotEqual(r['readings'][name]['rows']['title']['value'],r['label']['title'])
        agent_review.authorize(self.p,r)
        r['readings']['corroborate']['review_dates'][0]['kind']='event'
        with self.assertRaises(ValueError):
            agent_review.authorize(self.p,r)

    def test_unconfirmed_correction_never_becomes_a_positive(self):
        self.confirm['review_dates'][0]['kind']='uncertain'
        _, r = run(self.p,self.a,self.b,self.judge,self.confirm)
        self.assertEqual(r['information_dates'],[])
        next(r for r in self.judge['findings'] if r['field']=='title').update(value='New label')
        _, r = run(self.p,self.a,self.b,self.judge,self.confirm)
        self.assertNotIn('title',r['claims'])
        self.assertEqual(r['state'],'held')

    def test_final_reader_can_check_a_single_reading_and_withhold_a_conditional_period(self):
        self.a['information_dates'] = [group('deadline','Claims end','2027-07-31',ref='t1',scope='fact'),
                                        group('measurement','Income','2026',ref='t1'),
                                        group('document','Programme','2028',ref='t1',scope='document')]
        period = group('period','Only if ratified','2020','2021',ref='t1',scope='fact')
        self.a['information_dates'].append(period)
        self.b['information_dates'] = [period]
        offers = self.request()[1]['date_offers']
        self.judge['review_dates'] = [
            dict(offer=k,kind='conditional' if g['kind']=='period' else g['kind'],reason=g['subject'])
            for k,g in offers.items()]
        step, r = run(self.p,self.a,self.b,self.judge)
        self.assertIsNone(step)
        self.assertEqual(date_index.catalogue_years(r),[2025,2026,2027,2028])
        self.assertEqual({g['kind'] for g in r['information_dates']},{'measurement','deadline','document'})
        agent_review.authorize(self.p,r)
        r['information_dates'][0]['dates'][0]['value']='2018'
        with self.assertRaises(ValueError):
            agent_review.authorize(self.p,r)

    def test_year_search_follows_the_reviewers_materiality_judgment(self):
        # The literal and both independent readings are identical in every case.
        for answer in (self.a, self.b):
            answer['information_dates'][0]['kind'] = 'deadline'
        for kind in ('deadline', 'background', 'conditional', 'uncertain'):
            with self.subTest(kind=kind):
                self.judge['review_dates'][0].update(kind=kind, reason='Scope of the claims clause')
                step, result = run(self.p, self.a, self.b, self.judge)
                self.assertIsNone(step)
                self.assertEqual(date_index.catalogue_years(result),
                                 [2025, 2027] if kind == 'deadline' else [2025])
                agent_review.authorize(self.p, result)

    def test_date_repair_preserves_the_original_endorsements(self):
        keys = set(self.request()[1]['may_keep'])
        self.judge['keep'] = sorted(keys)
        self.judge['findings'] = [r for r in self.judge['findings'] if agent_review.key(r) not in keys]
        if 'date' in keys:
            self.judge['date_observations'] = []
        self.judge['review_dates'][0]['offer'] = '99'
        fix = dict(submit(), review_dates=[dict(offer='1', kind='effective', reason='Claims end')])
        step, result = run(self.p, self.a, self.b, self.judge, fix)
        self.assertIsNone(step)
        self.assertEqual(result['readings']['adjudicate']['keep'], sorted(keys))
        self.assertEqual(result['information_dates'][0]['kind'], 'effective')
        self.assertEqual(result['claims']['title']['verified_by'], ['initial', 'independent'])
        agent_review.authorize(self.p, result)

    def test_invalid_offer_back_to_reviewer_and_retry_is_bounded(self):
        self.judge['review_dates'][0]['offer']='99'
        role, data = self.request(self.judge)
        self.assertEqual(role,'adjudicate')
        self.assertIn('99',data['correction']['date_error'])
        again = dict(submit(),review_dates=self.judge['review_dates'])
        step, r = run(self.p,self.a,self.b,self.judge,again)
        self.assertIsNone(step)
        self.assertEqual(r['state'],'held')
        self.assertEqual(r['information_dates'],[])

    def test_duplicate_date_reference_is_not_two_checks(self):
        self.judge['review_dates'] *= 2
        role, data = self.request(self.judge)
        self.assertEqual(role,'adjudicate')
        self.assertIn('repeated',data['correction']['date_error'])

    def test_historical_year_fallback_unchanged(self):
        cover=group('document','Programme','2028',scope='document')
        table=group('measurement','Income','2026')
        self.assertEqual(date_index.years([cover,table]),[2026])
        self.assertEqual(date_index.years([dict(cover,indexed=True),table]),[2026,2028])

    def test_layout_only_opens_the_view(self):
        left=(25.0,50,43.4,62,'123',0,1,1)
        right=(43.4,50,48.5,62,'4',0,2,1)
        self.assertTrue(reader_flow.fragmented_number([right,left]))
        for word in ((59,50,76,62,'4',0,2,1),(43.4,52,55,64,'4',0,2,1),
                     (43.4,50,55,64,'4',0,1,3),(43.4,50,55,64,'a',0,2,1)):
            self.assertFalse(reader_flow.fragmented_number([word,left]))

    def test_mixed_unchanged_and_disputed_fields(self):
        role, data = self.request()
        self.assertIn('title',data['may_keep'])
        self.assertNotIn('topic/education',data['may_keep'])
        keys=set(data['may_keep'])
        self.judge['keep']=sorted(keys)
        self.judge['findings']=[r for r in self.judge['findings'] if agent_review.key(r) not in keys]
        if 'date' in keys:
            self.judge['date_observations']=[]
        self.judge['review_dates'][0]['kind']='effective'
        step,r=run(self.p,self.a,self.b,self.judge)
        self.assertIsNone(step)
        self.assertEqual(r['claims']['title']['verified_by'],['initial','independent'])
        self.assertIn('adjudicate',r['claims']['topic/education']['verified_by'])
        agent_review.authorize(self.p,r)
        r['readings']['adjudicate']['keep'].append('topic/education')
        with self.assertRaises(ValueError):
            agent_review.authorize(self.p,r)

    def test_counterevidence_goes_back_to_judge(self):
        self.confirm['review_dates'][0]['kind']='effective'
        stage,data=self.request(self.judge,self.confirm)
        self.assertEqual(stage,'adjudicate')
        self.assertTrue(data['reconsider'])
        self.assertEqual(data['record_check']['1']['check']['kind'],'effective')
        for kind in ('uncertain','deadline','effective'):
            reply=dict(submit(),review_dates=[dict(offer='1',kind=kind,reason='Source check')])
            step,r=run(self.p,self.a,self.b,self.judge,self.confirm,reply)
            self.assertIsNone(step)
            self.assertEqual([g['kind'] for g in r['information_dates']],['effective'] if kind=='effective' else [])

    def test_single_unverified_fact_can_trigger_review(self):
        self.b=deepcopy(self.a)
        self.b['information_dates']=[]
        role,data=self.request()
        self.assertEqual(role,'adjudicate')
        self.assertIn('1',data['date_offers'])

    def test_new_subject_needs_independent_evidence(self):
        self.judge['review_dates'][0]['kind']='effective'
        self.judge['findings'].append(row('topic','health','t1',reason='private proposal'))
        role,data=self.request(self.judge)
        self.assertEqual(role,'independent')
        self.assertNotIn('private proposal',str(data))
        self.assertEqual(data['required'],['topic/health'])
        for answer, accepted in [(submit(),False),(submit(row('topic','health','t1')),True),
                                 (submit(row('topic','health','t99')),False)]:
            step,r=run(self.p,self.a,self.b,self.judge,answer)
            self.assertIsNone(step)
            self.assertEqual('health' in r['label']['topics'], accepted)
            if accepted:
                agent_review.authorize(self.p,r)

    def test_no_bypass_of_use_or_preservation_limit(self):
        for answer in (self.a,self.b):
            next(r for r in answer['findings'] if r['field']=='use').update(value='description_only')
        self.judge['review_dates'][0]['kind']='effective'
        stage,data=self.request(self.judge)
        self.assertEqual(stage,'adjudicate')
        self.assertIn('use',data['correction']['keys'])
        self.assertNotIn('use',data.get('may_keep',[]))

    def test_optional_offer_cannot_hide_unseen_original(self):
        self.judge['review_dates'][0]['kind']='deadline'
        _,r=run(self.p,self.a,self.b,self.judge,self.confirm)
        r['readings']['adjudicate']['seen']=[]
        with self.assertRaises(ValueError):
            agent_review.authorize(self.p,r)
