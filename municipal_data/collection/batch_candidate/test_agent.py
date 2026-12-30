"""Controlled wire examples. No reference labels, provider access or claims of AI quality."""
import json
from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import ledger as L
import review_source
from . import agent as G, agent_source as S, agent_review as R, approval as A, contract as C
from . import classification_check as fixture, test_collection_run

IMAGE = 'p1.image'
LINE = 't1:1-1'


def packet(*texts, ocr=()):
    texts = texts or [fixture.TEXT]
    return dict(agent_policy=S.POLICY, revision=G.E.REVISION, classification_mode='verify',
                source_review=True, selective=True, proof_needed=True,
                bound=dict(sha='digest', id=1, city='Ashdod', url='https://fixture.test/file', links=[],
                           published=dict(municipality='Ashdod', file='https://fixture.test/file', sha256='digest'),
                           saved='extract', archive=None, other_archive=None, other_editions=[]),
                extraction='extract', format='.pdf', images={},
                coverage=dict(units=len(texts), pages=len(texts), flags={}, headings={}, ocr=list(ocr)),
                render=C.digest(['digest', L.digest(Path(review_source.__file__))]),
                excerpts={str(i): t for i, t in enumerate(texts, 1)})


def row(field, value, *refs, status='supported', essential=False, reason='Printed fixture heading', printed=''):
    return dict(field=field, value=value, status=status, refs=list(refs) or [IMAGE],
                reason=reason, essential=essential, printed=printed)


def submit(*rows, search=(), inspect=(), notes=(), dates=(), policy=S.POLICY):
    return dict(**(dict(date_observations=list(dates)) if policy in S.ARCHIVE_POLICIES else {}),inspect=list(inspect), notes=list(notes), findings=list(rows),
                searchable=[dict(ref=k,exact=True,standalone=True,reason='Intact fixture range') for k in search])


def reading(*extra, search=(), day='meeting:2025-06-12', role='council_minutes', **values):
    fields = dict(decision='retain', issuer='Ashdod Council',
                  relationship='municipal', role=role, title='Ashdod Council meeting', subtype='council_session',
                  purpose='Review hiring and safety', use='clear')
    fields.update(values)
    rows = [row(k, v) for k, v in fields.items()]
    rows.append(row('date', day, IMAGE, LINE) if day else row('date', '', status='absent'))
    dates = []
    if day:
        basis, stamp = day.split(':')
        dates.append(dict(function=basis,normalized=stamp,printed='2025-06-12' if stamp=='2026-06-12' else stamp,
                          refs=[IMAGE],reason='Printed heading',weekday='none',century=False))
    return submit(*rows, row('topic','employment', reason='Substantive hiring discussion'), *extra, search=search, dates=dates)


def judge(*other):
    return submit(row('topic','employment',reason='The source discusses hiring.'), *other)


def run(p, *turns):
    history = {}
    for answer in turns:
        (sid, role, _), result = G.replay(p, history)
        assert result is None
        if p['agent_policy'] not in S.ARCHIVE_POLICIES:
            answer = {k:v for k,v in answer.items() if k!='date_observations'}
        elif p['agent_policy'] not in S.DATE_POLICIES and 'date_observations' in answer:
            answer = dict(answer, date_observations=[{k:v for k,v in obs.items() if k!='normalized'}
                                                    for obs in answer['date_observations']])
        history[sid] = {role: answer}
    return G.replay(p, history)


class YearScreen(TestCase):
    def setUp(self):
        self.p = dict(packet(*['First line']*8), scope_years=[2024, 2026])

    @staticmethod
    def outside(title='Annual statements', role='financial_report', issuer='Council',
                year='2023', command=None):
        date=dict(function='reporting',normalized=year,printed=year,refs=[IMAGE],weekday='none',
                  century=False,reason='Printed period for the whole report')
        return submit(row('title',title), row('issuer',issuer), row('role',role),
                      row('date','reporting:'+year,printed=year),inspect=[command] if command else [],dates=[date])

    def test_strict_single_page_date_gate(self):
        p=dict(packet(),scope_years=[2024,2025],require_year=True)
        absent=submit(row('title','Annex'),row('issuer','Council'),row('role','council_minutes'),
                      row('date','',status='absent',reason='No date on the complete page'),
                      inspect=['scope.undated'])
        (sid,stage,body),_=run(p,absent)
        self.assertEqual(stage,'independent')
        self.assertIn('scope.undated',str(body))
        self.assertNotIn('No date on the complete page',str(body))
        _,result=run(p,absent,absent)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        self.assertFalse(result['scope']['date'])
        self.assertEqual(run(p,absent,reading())[0][1],'initial')
        for uncertain in [dict(absent,notes=['unreadable']),dict(absent,date_observations=[{'printed':'2025'}])]:
            self.assertEqual(run(p,absent,uncertain)[0][1],'initial')
        self.assertNotIn('scope.undated',str(run(dict(packet(),scope_years=[2024]))[0][2]))
        self.assertNotIn('scope.undated',str(run(dict(self.p,require_year=True))[0][2]))

    def test_blind_dateline_screen_and_disagreements(self):
        obs=dict(function='document_dateline',printed='31 מאי 2022',normalized='2022-05-31',
                 refs=['p2.image'],weekday='none',century=False,reason='Heading of whole instrument')
        first=submit(row('title','Amendment'),row('issuer','Council'),row('role','other'),
                     row('date','',status='absent'),dates=[obs])
        initial=G.decode(L.encode(first))
        _,out=run(self.p,initial,initial)
        self.assertEqual(out['scope']['date'],'context:2022-05-31')
        self.assertEqual(len(out['inspections']),2)
        self.assertFalse(out['merge_authorized'])
        for change in (dict(normalized='2022-05-30'),dict(weekday='Sunday'),dict(normalized='2022-02-31'),
                       dict(refs=[IMAGE]),dict(function='administrative'),dict(printed='31 מאי 22'),
                       dict(refs=['p8.image']),dict(function='unknown')):
            other=dict(first,date_observations=[dict(obs,**change)])
            self.assertEqual(run(self.p,initial,other)[0][:2],('agent.003','initial'), change)
        one=dict(packet(),scope_years=[2024],require_year=True)
        answer=dict(first,inspect=['scope.outside'],date_observations=[dict(obs,refs=[IMAGE])])
        self.assertEqual(run(one,answer,answer)[1]['state'],'skipped')
        self.assertEqual(run(dict(one,scope_years=[2022]),answer)[0][1],'initial')

    def test_page_two_governing_date_and_legacy_screen(self):
        a=self.outside()
        a['findings'][-1]['refs']=['p2.image']
        a['date_observations'][0]['refs']=['p2.image']
        self.assertEqual(run(self.p,a,a)[1]['scope']['date'],'reporting:2023')
        old=dict(self.p,agent_policy=S.V462)
        self.assertEqual(run(old,a)[0][1],'initial')
        self.assertNotIn('normalized',str(G.response_schema(S.V462)))

    def test_compact_blind_views_no_topics_or_transcription(self):
        first=self.outside(title='PRIVATE INITIAL')
        (sid,stage,initial),_=run(self.p)
        self.assertEqual((sid,stage),('agent.001','initial'))
        (sid,stage,other),_=run(self.p,first)
        self.assertEqual((sid,stage),('agent.002','independent'))
        for body,views in [(initial,2),(other,3)]:
            content=body['input'][0]['content']
            self.assertEqual(sum(v['type']=='input_image' for v in content),views)
            self.assertEqual(body['max_output_tokens'],2048)
            for private in ['PRIVATE INITIAL','subjects','First line','alternatives','selected_years','layout_hints','headings']:
                self.assertNotIn(private,content[0]['text'])
        # Choosing another window cannot influence either extracted date.
        different=dict(self.p,scope_years=[2027])
        self.assertEqual(initial,run(different)[0][2])
        self.assertEqual(other,run(different,first)[0][2])
        self.assertIn('p2.image',other['input'][0]['content'][0]['text'])
        self.assertIn('p8.image',other['input'][0]['content'][0]['text'])
        _,result=run(self.p,first,first)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        self.assertNotIn('claims',result)

    def test_check_identity_on_the_original_only_after_date_agreement(self):
        first=self.outside()
        other=self.outside(title='Financial statements',issuer='Municipal Council',role='audited_statements')
        (sid,stage,body),_=run(self.p,first,other)
        self.assertEqual((sid,stage),('agent.003','adjudicate'))
        self.assertIn('alternatives',body['input'][0]['content'][0]['text'])
        self.assertNotIn('Printed period for the whole report',L.encode(body))
        equivalent=self.outside(command='scope.equivalent')
        _,result=run(self.p,first,other,equivalent)
        self.assertEqual(result['scope']['date'],'reporting:2023')
        self.assertEqual(len(result['inspections']),3)
        for changed in (first,submit(),self.outside(title='Another report',command='scope.equivalent'),
                        dict(equivalent,notes=['Conflicting issuer']),dict(equivalent,date_observations=[])):
            self.assertEqual(run(self.p,first,other,changed)[0][:2],('agent.004','initial'))
        self.assertEqual(run(self.p,first,self.outside(year='2022'))[0][:2],('agent.003','initial'))
        self.assertEqual(run(self.p,first,self.outside(year='2024'))[0][:2],('agent.003','initial'))

    def test_invalid_or_unowned_dates_cannot_exclude(self):
        check=self.outside()
        for key in ('t1:1','p8.image','publisher','p1.region1'):
            bad=deepcopy(check)
            bad['findings'][0]['refs']=[key]
            self.assertEqual(run(self.p,bad)[0][1],'initial')
        for change in [dict(century=True),dict(printed='2022'),dict(function='publication'),
                       dict(refs=['p8.image']),dict(printed='23')]:
            bad=dict(check,date_observations=[dict(check['date_observations'][0],**change)])
            self.assertEqual(run(self.p,check,bad)[0][1],'initial')
        for bad in (dict(check,notes=['Secondary record unclear']), self.outside(role='agenda'),
                    self.outside(year='2026'),self.outside(year='23'),reading(),dict(invalid='broken')):
            self.assertEqual(run(self.p,bad)[0][:2],('agent.002','initial'))

    def test_normal_opening_allows_a_date_cited_by_text(self):
        reading=self.outside(command='scope.outside')
        reading['findings'][-1].update(refs=[LINE],printed='')
        reading['date_observations'][0]['refs']=[LINE]
        for policy, pages in ((S.V45,2),(S.POLICY,1)):
            p=dict(packet(*['Financial statements 2023']*pages),agent_policy=policy,scope_years=[2024])
            self.assertEqual(run(p,reading,reading)[1]['state'],'skipped')

    def test_corroboration_cannot_substitute_for_cover_evidence(self):
        check=self.outside()
        second=deepcopy(check)
        second['findings'][0]['refs']=[IMAGE,'p8.image']
        self.assertEqual(run(self.p,check,second)[1]['state'],'skipped')
        for refs in (['p8.image'],[IMAGE,'p3.image'],[IMAGE,LINE]):
            second['findings'][0]['refs']=refs
            self.assertEqual(run(self.p,check,second)[0][:2],('agent.003','initial'))
        bad=deepcopy(check)
        bad['findings'][-1]['refs']=[IMAGE,'p8.image']
        bad['date_observations'][0]['refs']=['p8.image']
        self.assertEqual(run(self.p,check,bad)[0][:2],('agent.003','initial'))

    def test_full_review_does_not_inherit_an_unconfirmed_cover(self):
        step,_=run(self.p,self.outside(title='PRIVATE INITIAL'),submit())
        sid,stage,body=step
        self.assertEqual((sid,stage),('agent.003','initial'))
        data=body['input'][0]['content'][0]['text']
        self.assertNotIn('PRIVATE INITIAL',data)
        self.assertNotIn('selected_years',data)
        self.assertIn('subjects',data)
        self.assertIn('p6.image',data)
        self.assertIn('p8.image',data)
        self.assertEqual(body['max_output_tokens'],8192)
        p=dict(packet(fixture.TEXT,'B'),scope_years=[2025])
        _,result=run(p,submit(),reading(),reading(),judge())
        self.assertEqual(result['state'],'pending_approval')
        self.assertEqual(result['claims']['date']['value'],'meeting:2025-06-12')

    def test_older_contract_and_unfiltered_reads_do_not_gain_a_screen(self):
        old=dict(self.p,agent_policy=S.V45)
        for p in [old,packet('A','B'),dict(packet(),scope_years=[2026])]:
            body=run(p)[0][2]
            self.assertNotIn('scope_check',body['input'][0]['content'][0]['text'])
            self.assertEqual(body['max_output_tokens'],8192)
        legacy=self.outside(command='scope.outside')
        other=self.outside(command='scope.outside',title='Other title')
        self.assertEqual(run(old,legacy,other)[0][1],'initial')
        self.assertEqual(run(old,legacy,legacy)[1]['state'],'skipped')
        self.assertEqual(run(self.p,legacy)[0][1],'initial')


class Protocol(TestCase):
    def test_inspection_boundary_preserves_history_and_both_readers(self):
        p=packet(*['meeting page']*17)
        groups={f'agent.{n:03}':{'initial':submit(inspect=[f'p{n+1}.image'])} for n in range(1,17)}
        before=deepcopy(groups)
        step,held=G.replay(p,groups)
        self.assertIsNone(step)
        self.assertEqual(G.continuation_role(p,held),'initial')
        step,_=G.replay(p,groups,extend=True)
        self.assertEqual(step,G.replay(p,groups,retry=True)[0])
        self.assertEqual(step[:2],('agent.017','initial'))
        self.assertEqual(groups,before)
        self.assertEqual([v['image_url'] for v in step[2]['input'][0]['content']
                          if v['type']=='input_image'],['offline:{"page":17}'])
        groups['agent.017']={'initial':reading()}
        self.assertEqual(G.replay(p,groups)[0][:2],('agent.018','independent'))
        groups.update({f'agent.{17+n:03}':{'independent':submit(inspect=[f'p{n+1}.image'])}
                       for n in range(1,17)})
        self.assertEqual(G.continuation_role(p,G.replay(p,groups)[1]),'independent')
        self.assertEqual(G.replay(p,groups,extend=True)[0][:2],('agent.034','independent'))
        groups['agent.034']={'independent':reading()}
        self.assertEqual(G.replay(p,groups),G.replay(p,groups,extend=True))

    def test_inspection_extension_does_not_allow_unlimited_turns(self):
        p=packet(*['meeting page']*50)
        groups={f'agent.{n:03}':{'initial':submit(inspect=[f'p{n+1}.image'])} for n in range(1,33)}
        self.assertEqual(G.replay(p,groups,extend=True)[0][:2],('agent.033','initial'))
        # Further novel crops are inspections but do not reduce uncovered pages.
        groups.update({f'agent.{n:03}':{'initial':submit(inspect=[f'p{n-30}.region1'])} for n in range(32,49)})
        step,held=G.replay(p,groups,extend=True)
        self.assertIsNone(step)
        self.assertEqual(held['readings']['initial']['stopped'],G.LIMIT_STOP)
        self.assertIsNone(G.replay(p,groups,retry=True)[0])

    def test_blind_inputs_and_independent_descriptions(self):
        first = reading(search=[LINE])
        first['notes'] = ['PRIVATE INITIAL']
        other = deepcopy(first)
        other['findings'][-1]['reason'] = 'Recruitment is the subject.'
        other['notes'] = []
        (sid, stage, body), _ = run(packet(), submit(inspect=['p1.region3']), first)
        self.assertEqual((sid, stage), ('agent.003','independent'))
        self.assertNotIn('PRIVATE INITIAL', L.encode(body))
        self.assertNotIn('p1.region3', L.encode(body['input']))
        self.assertIs(body['store'], False)
        self.assertEqual(body['model'], 'gpt-6.2-sol')
        with patch.object(C, 'resolve', side_effect=AssertionError('legacy resolution')):
            _, r = run(packet(), first, other, judge())
        self.assertEqual(r['state'], 'pending_approval')
        self.assertEqual(len(r['inspections']), 3)
        self.assertEqual(R.authorize(packet(), r)[0]['text'], fixture.TEXT)
        self.assertFalse(r['gates']['decision_extraction']['authorized'])

    def test_multiple_inspections_are_local_and_search_hits_are_not_delivered(self):
        p = packet('Title','Repeated\nRepeated\nMore','End')
        s = S.Source(p)
        result, views = s.open(['find:Repeated','t2:2-2','p3.image','p2.region5','p4.image','t0:1-2'])
        self.assertEqual(result['matches']['find:Repeated'], ['t2:1-1','t2:2-2'])
        self.assertEqual(len(result['errors']), 2)
        self.assertEqual(views['p2.region5'], dict(page=2,region=5))
        self.assertNotEqual(s.location('t2:1-1')['start'],s.location('t2:2-2')['start'])
        for keys in (['t2:1-1','p2.region5'], ['p2.image'], ['p3.image','t2:2-2']):
            with self.assertRaises(ValueError):
                s.evidence(keys, [*views,*result['text']])
        self.assertEqual(s.missing([*views,*result['text']]),['p1.image','t2:1-1','t2:3-3'])
        self.assertEqual(s.missing(['p1.image','t2:1-2','t2:3-3','p3.image']),[])

    def test_only_disputed_catalogue_values_to_judge(self):
        a,b = reading(),reading(purpose='Consider public safety and staffing')
        (sid,role,body),_ = run(packet(),a,b)
        self.assertEqual(role, 'adjudicate')
        self.assertEqual(G.json.loads(body['input'][0]['content'][0]['text'])['required'], ['purpose','topic/employment'])
        self.assertNotIn('Substantive hiring discussion', L.encode(body))
        options = G.json.loads(body['input'][0]['content'][0]['text'])['disputes']['purpose']
        choice = row('purpose',next(x['option'] for x in options if x['value'].startswith('Consider')),
                     reason='Equivalent purpose in source')
        _,r = run(packet(),a,b,submit(inspect=['p1.region1']),judge(choice))
        self.assertEqual(r['judgments']['purpose']['result'], 'corrected')
        self.assertEqual(r['label']['purpose'], 'Consider public safety and staffing')
        self.assertEqual(r['claims']['purpose']['verified_by'], ['independent','adjudicate'])

    def test_date_role_year_and_calendar(self):
        for day in ('', 'issued:2025-06-12', 'meeting:2025-02-29', 'meeting:2026-06-12'):
            a = reading(day=day)
            # Each reader can try one final original view after the same citation fails twice.
            turns = [a,a] if day in ('','issued:2025-06-12') else [a]*6
            _,r = run(dict(packet(),agent_policy=S.V464),*turns,judge())
            self.assertFalse(r['date_gate_passed'])
            self.assertFalse(r['label']['dates'])
            # Explicit uncertainty is eligible for context. Repeated malformed responses are not.
            self.assertEqual(r['classification'], 'context_only' if len(turns)==2 else 'held')
            self.assertEqual(r['label']['topics'], ['employment'])
        for text in ('25.4.21', '25.4.21 תשפ״א', '2021 7/21'):
            for refs in ({IMAGE:dict(page=1)}, {LINE:dict(text=text)}):
                with self.assertRaises(ValueError):
                    R.check_date('meeting:2021-04-25', refs, text)

    def test_agents_interpret_dates_without_a_python_month_dictionary(self):
        for literal in ('31 מאי 2022','31 de mayo de 2022','May 31, 2022'):
            p=packet(literal)
            a=reading(day='meeting:2022-05-31')
            obs=a['date_observations'][0]
            obs.update(printed=literal,refs=[LINE])
            with patch.object(R,'check_date',side_effect=AssertionError('Legacy date interpretation')):
                _,r=run(p,a,a,judge())
                self.assertEqual(r['label']['dates'],{'meeting':'2022-05-31'})
                self.assertEqual(A.eligible(p,r),[])
            obs.update(normalized='2022-05-30')
            self.assertIn('date',R.reading(S.Source(p),a,[IMAGE,LINE])['missing'])

    def test_distinct_issue_dates_only_corroborate_the_same_year(self):
        p=packet('Cover 7.4.25','Linked quotation 01 April 2025')
        a=reading(day='issued:2025-04-07',role='other')
        a['findings'][-2]['printed']='7.4.25'
        obs=a['date_observations'][0]
        obs.update(printed='7.4.25')
        other=dict(obs,normalized='2025-04-01',printed='01 April 2025',refs=['p2.image'],century=True,
                   weekday='Tuesday',reason='Linked quotation for the same purchase')
        seen=[IMAGE,LINE,'p2.image']
        def date_missing(anchor):
            answer=dict(a,date_observations=[obs,anchor])
            return 'date' in R.reading(S.Source(p),answer,seen)['missing']
        self.assertFalse(date_missing(other))
        for change in (dict(refs=[IMAGE]),dict(weekday='Sunday'),dict(century=False),
                       dict(normalized='2024-04-01',printed='01 April 2024')):
            self.assertTrue(date_missing(dict(other,**change)))

    def test_undated_signature_does_not_erase_the_meeting(self):
        a=reading()
        blank=dict(function='signature',printed='',normalized='',refs=[IMAGE],weekday='none',
                   century=False,reason='Signature date is blank.')
        a['date_observations'].append(blank)
        self.assertIn('invalid',G.decode(L.encode(a),S.V463))
        self.assertEqual(G.decode(L.encode(a)),a)
        _,r=run(packet(),a,a,judge())
        self.assertEqual(r['label']['dates'],{'meeting':'2025-06-12'})
        self.assertTrue(r['date_notes'][0]['observations'][1]['undated'])
        self.assertEqual(A.eligible(packet(),r),[])
        for change in (dict(function='meeting'),dict(century=True),dict(refs=[]),dict(normalized='2025-06-12')):
            bad=dict(a,date_observations=[dict(blank,**change)])
            self.assertIn('invalid',G.decode(L.encode(bad), S.V464))
            self.assertIn('_rejected',G.decode(L.encode(bad)))

    def test_document_year_without_a_governing_date(self):
        p=dict(packet('Header','31 מאי 2022'),scope_years=[2022],require_year=True)
        def full(first,second):
            return run(p,submit(),first,second,judge())[1]
        a=reading(day='',role='other')
        a['findings'][-2]['status']='ambiguous'
        obs=dict(function='document_dateline',printed='31 מאי 2022',normalized='2022-05-31',
                 refs=['p2.image'],weekday='Tuesday',century=False,reason='Header applies to the whole sheet')
        a['date_observations']=[obs,dict(obs,function='signature',printed='19.7.2022',
                                       normalized='2022-07-19',weekday='none')]
        r=full(a,a)
        self.assertEqual(r['context_year'],2022)
        self.assertFalse(r['label']['dates'])
        self.assertFalse(R.source_review_allowed(r))
        self.assertEqual(A.eligible(p,r),[])
        for change in (dict(function='unknown'),dict(normalized='2022-02-31'),dict(century=True),
                       dict(refs=[IMAGE]),dict(printed='31 מאי 22'),dict(normalized='2023-05-31')):
            b=dict(a,date_observations=[dict(obs,**change)])
            self.assertNotIn('context_year',full(a,b), change)
        # An isolated row never establishes a document year, even when the readers agree.
        b=dict(a,date_observations=[dict(obs,function='administrative')])
        self.assertNotIn('context_year',full(b,b))

    def test_dateline_qualifies_only_for_context(self):
        p=dict(packet('26/01/2023\nAccount row 26/01/2023'),agent_policy=S.V462,scope_years=[2023],require_year=True)
        a=reading(day='',role='budget_summary')
        header=dict(function='document_dateline',printed='26/01/2023',refs=[IMAGE,LINE],
                    weekday='Thursday',century=False,reason='Standalone date above the table')
        entry=dict(header,function='administrative',refs=[IMAGE,'t1:2'],reason='Account row')
        a['date_observations']=[header,entry]
        a=G.decode(json.dumps(a),S.V462)
        _,r=run(p,a,a,judge())
        self.assertEqual(r['context_year'],2023)
        self.assertEqual(r['classification'],'context_only')
        self.assertFalse(r['label']['dates'])
        self.assertFalse(r['date_gate_passed'])
        self.assertFalse(R.source_review_allowed(r))
        self.assertEqual(A.eligible(p,r),[])
        self.assertNotIn('document_dateline',json.dumps(G.response_schema(S.V461)))
        for change in (dict(function='unknown'),dict(function='deadline'),dict(function='administrative'),
                       dict(printed='26/01/23'),dict(refs=['p2.image']),dict(weekday='Friday'),
                       dict(printed='31/02/2023',refs=[IMAGE]),dict(printed='26/01/2017',refs=[IMAGE])):
            b=dict(a,date_observations=[dict(header,**change),entry])
            _,result=run(p,a,b,judge())
            self.assertNotIn('context_year',result,change)
        for observations in ([entry],[header,header],[dict(header,function='unknown'),entry]):
            b=dict(a,date_observations=observations)
            self.assertNotIn('context_year',run(p,b,b,judge())[1])
        self.assertNotIn('context_year',run(packet(),reading(),reading(),judge())[1])

    def test_named_date_requires_one_observed_literal_and_calendar(self):
        for literal in ('12 לחודש יוני שנת 2025','12 of June 2025','12 من يونيو عام 2025'):
            p = packet(literal)
            a = reading()
            a['date_observations']=[dict(function='meeting',normalized='2025-06-12',printed=literal,refs=[LINE],
                weekday='none',century=False,reason='One printed date in the heading')]
            b=deepcopy(a)
            b['findings'][-2].update(printed=literal,refs=[IMAGE])
            b['date_observations'][0]['refs']=[IMAGE]
            _,r=run(p,a,b,judge())
            self.assertEqual(r['date_context']['date'],'2025-06-12')
            self.assertEqual(A.eligible(p,r),[])
            for bad in (dict(printed='12 of June year 2026'),dict(function='signature'),
                        dict(refs=['p7.image'])):
                wrong=deepcopy(a)
                wrong['date_observations'][0].update(bad)
                self.assertIn('date',R.reading(S.Source(p),wrong,[IMAGE,LINE])['missing'])
            corroborating=deepcopy(a)
            corroborating['date_observations'][0]['century']=True
            old=S.Source(dict(p,agent_policy=S.V463))
            self.assertIn('date',R.reading(old,corroborating,[IMAGE,LINE])['missing'])
            self.assertNotIn('date',R.reading(S.Source(p),corroborating,[IMAGE,LINE])['missing'])
        for token in ('12 of May June 2025','12 of June 25','12 of June 9 2025','11 of June 2025',
                      '12 of July 2025','12 of June end of fiscal 2025'):
            self.assertFalse(R.named_date('2025-06-12',token))
        for bad in ('1'+literal,literal+'1'):
            self.assertIn('date', R.reading(S.Source(packet(bad)),a,[IMAGE,LINE])['missing'])
        _,old=run(dict(p,agent_policy=S.V4),a,a,b,b,judge())
        self.assertEqual(old['state'],'held')

    def test_material_missing_attachment_only_preserves_an_explicitly_safe_copy(self):
        p=packet()
        limited=reading(decision='retain_context')
        for a,b in [(limited,reading()),(reading(),limited),(limited,limited)]:
            _,r=run(p,a,b,judge())
            self.assertEqual(r['classification'],'context_only')
            self.assertTrue(r['date_gate_passed'])
            self.assertFalse(R.source_review_allowed(r))
            self.assertEqual(A.eligible(p,r),[])
            r['classification']='verified'
            r['gates']['classification']['state']='verified'
            with self.assertRaises(ValueError):
                A.eligible(p,r)
        clash=reading()
        clash['findings'][0].update(status='conflict')
        _,r=run(p,limited,clash,judge())
        self.assertEqual(r['state'],'held')
        self.assertEqual(R.combine(R.reading(S.Source(p),reading(),[IMAGE,LINE]),
            R.reading(S.Source(p),limited,[IMAGE,LINE]),[])['rows']['decision']['context_only'], True)

    def test_authorship_unknown_requires_two_explicit_abstentions_and_safe_retention(self):
        p=packet()
        a=reading(day='',role='other')
        a['findings'][1]=row('issuer','',status='absent')
        a['findings'][2]=row('relationship','',status='ambiguous')
        _,r=run(p,a,a,judge())
        self.assertEqual(r['classification'],'context_only')
        self.assertEqual(r['label']['relationship'],'hosted_only')
        self.assertIsNone(r['label']['issuer'])
        self.assertFalse(R.source_review_allowed(r))
        self.assertEqual(A.eligible(p,r),[])
        old=dict(p,agent_policy=S.V4)
        _,prior=run(old,a,a,judge())
        self.assertEqual(prior['state'],'held')
        reads=prior['readings']
        reviewed=R.finish(S.Source(old),reads,R.questions(reads,policy=S.V4),prior['inspections'],reassess=True)
        self.assertEqual(A.eligible(old,reviewed),[])
        self.assertEqual(prior['state'],'held')
        for index in (0,1,2):
            b=deepcopy(a)
            b['findings'][index].update(status='conflict')
            _,blocked=run(p,a,b,judge())
            self.assertEqual(blocked['state'],'held')
        r['readings']['initial']['rows']['relationship']['status']='conflict'
        with self.assertRaises(ValueError):
            A.eligible(p,r)

    def test_conflicting_date_no_revote(self):
        p = packet('2025-06-12 or 2025-06-13')
        a,b = reading(),reading(day='meeting:2025-06-13')
        _,r = run(p,a,b,judge(row('date','',status='conflict')))
        self.assertEqual(r['classification'], 'context_only')
        self.assertFalse(r['date_context'])
        self.assertEqual(len(r['inspections']), 3)
        self.assertEqual(r['judgments']['date']['result'],'unable_to_judge')
        ruling = judge(row('date','meeting:2025-06-13',IMAGE,LINE))
        ruling['date_observations'] = b['date_observations']
        _,r = run(p,a,b,ruling)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['date_context']['date'],'2025-06-13')

    def test_table_headers_units_negation_and_continuations(self):
        p = packet('Budget 2025\nThousands of shekels\nDo not\nrelease\nfunds before\nauthorization\nStaff\t31\n')
        a = reading(row('topic','finance.budget',IMAGE,'t1:2-2','t1:3-6','t1:7-7',
                        reason='Budget table. Staff allocation is conditional.'),
                    day='reporting:2025', role='budget', search=['t1:7-7'])
        b = deepcopy(a)
        b['searchable'][0].update(standalone=False,reason='Missing heading and condition')
        _,r = run(p,a,b,judge(a['findings'][-1]))
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['label']['dates'],{'reporting':'2025'})
        self.assertEqual(A.eligible(p,r),[])
        changed=deepcopy(r)
        changed['label']['dates']['reporting']='2024'
        with self.assertRaisesRegex(ValueError,'reporting period'):
            A.eligible(p,changed)
        self.assertEqual(r['claims']['topic/finance.budget']['evidence']['t1:3-6']['text'],
                         'Do not\nrelease\nfunds before\nauthorization\n')
        self.assertEqual(r['proof']['history']['t1:7-7']['status'],'withheld')

    def test_damaged_ocr_and_image_only_date(self):
        p = packet('Unreadable \ufffd',ocr=[1])
        a = reading(search=[LINE])
        a['findings'][-2] = row('date','meeting:2025-06-12', printed='12.06.2025')
        a['date_observations'][0]['printed']='12.06.2025'
        _,r = run(p,a,a,judge())
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['date_context']['quote'],'')
        self.assertEqual(R.authorize(p,r),[])
        self.assertEqual(r['gates']['searchable_text']['state'],'original_only')

    def test_procedural_optional_proposal_and_wrong_reference(self):
        a = reading(row('topic','new.unknown'),row('topic','transport','p3.image'),
                    row('topic','culture',reason='Festival in heading'))
        b = reading(row('topic','culture',status='incidental',reason='Only committee name'))
        _,r = run(packet(),a,submit(),b,judge(row('topic','culture',status='incidental')))
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['label']['topics'],['employment'])
        self.assertEqual(r['withheld_topics'],['culture','transport'])
        self.assertEqual(r['excluded_proposals'],['new.unknown'])
        self.assertTrue(r['readings']['initial']['rejected'])

    def test_use_limits_and_essential_omission(self):
        a = reading(row('topic','culture',essential=True))
        _,r = run(packet(),a,reading(),judge(row('topic','culture',status='ambiguous')))
        self.assertEqual(r['state'],'held')
        _,r = run(packet(),a,reading(),judge(row('topic','culture',status='immaterial')))
        self.assertEqual(r['state'],'pending_approval')
        a = reading(use='restricted')
        _,r = run(packet(),a,a)
        self.assertEqual(r['state'],'held')
        self.assertNotIn('adjudicate',r['readings'])
        _,r = run(packet(),a,reading(use='description_only'))
        self.assertEqual(r['state'],'held')
        a = reading(use='description_only')
        _,r = run(packet(),a,a,judge(row('use','description_only')))
        self.assertEqual(r['state'],'pending_approval')

    def test_one_structural_fix_freezes_valid_siblings(self):
        a = reading()
        a['findings'][-2]['refs'] = ['p7.image']
        _,r = run(packet(),a,reading(title='changed'),reading(),judge())
        self.assertEqual(r['label']['title'],'Ashdod Council meeting')
        self.assertEqual(r['state'],'pending_approval')
        self.assertTrue(r['inspections'][1]['structural_correction'])
        bad = G.decode('{"inspect":[],"inspect":["p2.image"]}')
        _,r = run(packet(),bad,bad)
        self.assertIn('Invalid structured output',r['readings']['initial']['stopped'])
        self.assertEqual(r['readings']['independent']['validation'],'validation_not_run')
        self.assertEqual(r['state'],'held')

    def test_malformed_judgment_cannot_invent_a_date(self):
        a,b = reading(),reading(day='')
        wrong = judge(row('date','meeting:2025-07-05',IMAGE,LINE))
        _,r = run(packet(),a,b,wrong,wrong)
        self.assertEqual(r['state'],'held')
        self.assertFalse(r['date_gate_passed'])
        self.assertEqual(len(r['inspections']),4)

    def test_turn_cap_and_uncovered_document(self):
        with patch.object(G,'TURNS',2):
            _, stopped = run(packet(),submit(inspect=['find:x']),submit(inspect=['find:y']))
            self.assertIn('Inspection limit',stopped['readings']['initial']['stopped'])
            self.assertEqual(stopped['state'],'held')
            p = packet(fixture.TEXT, *(['']*10))
            a = reading()
            _,r = run(p,a,a)
            self.assertEqual(r['state'],'held')
            self.assertEqual(r['validation'],'validation_incomplete')

    def test_tampered_passages_or_history_fail(self):
        p = packet()
        a = reading(search=[LINE])
        _,r = run(p,a,a,judge())
        r['proof']['passages'][0]['text']='Different'
        with self.assertRaises(ValueError):
            R.authorize(p,r)
        with self.assertRaises(ValueError):
            G.replay(p,{'agent.001':dict(independent=a)})
        with self.assertRaises(ValueError):
            G.replay(p,{'agent.003':dict(initial=a)})

    def test_bad_optional_wire_entry_can_only_repair_its_own_key(self):
        a = reading(row('topic','culture'), search=[LINE])
        del a['findings'][-1]['reason']
        del a['searchable'][0]['standalone']
        partial = G.decode(L.encode(a))
        (sid,role,body),_ = run(packet(),partial)
        self.assertEqual(G.json.loads(body['input'][0]['content'][0]['text'])['required'],['topic/culture'])
        _, r = run(packet(),partial,submit(),reading(search=[LINE]),judge())
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(len(r['inspections']),4)
        self.assertEqual(r['withheld_topics'],['culture'])
        self.assertEqual(R.authorize(packet(),r),[])
        self.assertEqual(len(r['readings']['initial']['invalid_output']),2)

    def test_unrecoverable_date_does_not_stop_other_adjudication(self):
        _, r = run(packet(),reading(row('topic','audit'),day=''),reading(day=''),
                   judge(row('topic','audit')))
        self.assertEqual(r['classification'],'context_only')
        self.assertEqual(r['label']['topics'],['audit','employment'])
        self.assertEqual(len(r['inspections']),3)
        self.assertTrue(r['gates']['archive']['eligible'])
        self.assertEqual(A.eligible(packet(),r),[])
        self.assertFalse(r['gates']['decision_extraction']['eligible'])

    def test_reader_can_investigate_a_repeated_reference_failure_or_abstain(self):
        p = packet()
        bad = reading()
        bad['findings'][-2]['refs'] = ['t1:77-78']
        step, _ = run(p, bad, bad)
        self.assertEqual(step[1], 'initial')
        data = G.json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(data['required'], ['date'])
        self.assertIn('nonpositive',data['correction']['instructions'])
        self.assertIn(IMAGE,data['delivered'])
        _, fixed = run(p,bad,bad,submit(inspect=['p1.region1']),reading(title='Unrequested edit'),
                       reading(),judge())
        self.assertEqual(fixed['classification'],'verified')
        self.assertEqual(fixed['label']['title'],'Ashdod Council meeting')
        self.assertEqual(A.eligible(p,fixed),[])
        _, partial = run(p,bad,bad,reading(day=''),reading(day=''),judge())
        self.assertEqual(partial['classification'],'context_only')
        self.assertFalse(R.source_review_allowed(partial))
        self.assertEqual(partial['label']['topics'],['employment'])
        _, exhausted = run(p,bad,bad,bad)
        self.assertEqual(exhausted['state'],'held')
        self.assertEqual(exhausted['readings']['initial']['stopped'],'Unresolved evidence after correction')
        self.assertEqual(exhausted['label']['topics'],[])
        self.assertIn('topic/employment',exhausted['readings']['initial']['rows'])
        self.assertEqual(run(dict(p,agent_policy=S.V42),bad,bad)[0][1],'independent')

    def test_incomplete_blind_review_cannot_be_replaced_with_nonblind_adjudication(self):
        for blind in (submit(), submit(*reading()['findings'][1:])):
            _,r = run(packet(),reading(),blind,blind)
            self.assertEqual(r['validation'],'validation_incomplete')
            self.assertEqual(r['state'],'held')
            self.assertNotIn('decision',r['readings'].get('adjudicate',{}).get('rows',{}))
            with self.assertRaises(ValueError):
                A.eligible(packet(),r)

    def test_invalid_dispute_output_keeps_verified_siblings(self):
        bad = G.decode('incomplete')
        _, r = run(packet(),reading(row('topic','audit')),reading(),judge(),bad,bad)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['label']['topics'],['employment'])
        self.assertEqual(r['withheld_topics'],['audit'])
        _, r = run(packet(),reading(),reading(title='Different title'),bad,bad)
        self.assertEqual(r['state'],'held')

    def test_year_shortcut_requires_two_blind_confirmations(self):
        p=dict(packet(),scope_years=[2026])
        evidence=dict(function='meeting',normalized='2025-06-12',printed='12.06.2025',refs=[IMAGE],
                      weekday='none',century=False,reason='Heading')
        check=submit(row('title','Council meeting'),row('issuer','Council'),row('role','council_minutes'),
                     row('date','meeting:2025-06-12',printed='12.06.2025'),
                     inspect=['scope.outside'],dates=[evidence])
        (sid,stage,body),_=run(p,check)
        self.assertEqual(stage,'independent')
        self.assertNotIn('meeting:2025-06-12',body['input'][0]['content'][0]['text'])
        _,result=run(p,check,check)
        self.assertEqual(result['state'],'skipped')
        self.assertFalse(result['merge_authorized'])
        for changed in [reading(),dict(check,date_observations=[]),
                        dict(check,date_observations=[dict(evidence,printed='12.06.25')])]:
            self.assertEqual(run(p,check,changed)[0][1],'initial')
        self.assertEqual(run(dict(p,scope_years=[2025]),check)[0][1],'initial')
        self.assertEqual(run(p,reading())[0][1],'independent')

    def test_inspection_loop_recovery_preserves_independence_and_is_bounded(self):
        step=submit(inspect=['find:safety'])
        (_,stage,body),_=run(packet(),step,step)
        self.assertEqual(stage,'initial')
        self.assertIn('repeated without new evidence',body['input'][0]['content'][0]['text'])
        _,result=run(packet(),step,step,reading(),reading(),judge())
        self.assertEqual(result['state'],'pending_approval')
        _,result=run(packet(),step,step,step)
        self.assertEqual(result['state'],'held')

    def test_repeated_identical_inspection_stops(self):
        step = submit(inspect=['find:safety'])
        _,r = run(dict(packet(),agent_policy=S.V44),step,dict(step,notes=['Updated notes only']),reading())
        self.assertIn('without progress',r['readings']['initial']['stopped'])
        self.assertEqual(r['state'],'held')
        self.assertIn('title',r['readings']['independent']['rows'])

    def test_hosting_is_mechanical_and_cannot_establish_authorship(self):
        p = packet()
        (sid,stage,body),_ = run(p)
        data = G.json.loads(body['input'][0]['content'][0]['text'])
        self.assertEqual(data['source']['publication'],p['bound']['published'])
        self.assertFalse(set(R.BOUND).intersection(data['required']))
        a = reading(relationship='external_context',issuer='External commission')
        _,r = run(p,a,a,judge())
        self.assertEqual(A.eligible(p,r),[])
        self.assertEqual(r['label']['issuer'],'External commission')
        for k in R.BOUND:
            self.assertEqual(r['claims'][k], R.provenance(p)[k])
            self.assertEqual(r['label'][k],p['bound']['city'])
        r['claims']['publisher']['value']='Different city'
        with self.assertRaisesRegex(ValueError,'hosting'):
            A.eligible(p,r)
        for ref in ('publisher','source.publication','source.publication.file','unknown','find:Ashdod'):
            with self.assertRaises(ValueError):
                R.validate(S.Source(p),row('issuer','External commission',ref),[IMAGE],judging=False)

    def test_provenance_and_printed_conflicts_block_approval(self):
        for change in (dict(municipality='Another city'),dict(file='different'),dict(sha256='other')):
            p = packet()
            p['bound']['published'].update(change)
            with self.assertRaises(ValueError):
                run(p)
        p = packet()
        p['bound']['links']=[dict(city='Other')]
        with self.assertRaises(ValueError):
            run(p)
        a = reading()
        a['findings'][0].update(status='conflict',reason='The printed municipality is different')
        _, r = run(packet(),a,reading(title='Other title'),judge(row('title','Other title')))
        self.assertEqual(r['label']['title'],'Other title')
        self.assertEqual(r['state'],'held')
        with self.assertRaises(ValueError):
            A.eligible(packet(),r)

    def test_only_delivered_locations_can_be_selected(self):
        p = packet()
        a = reading(search=['t1:1'])
        a['findings'][-2]['refs']=['t1:1']
        a['findings'][-1]['refs']=['p1',' p1.image ', 't1']
        _,r = run(p,a,reading(search=[LINE]),submit(a['findings'][-1]))
        self.assertEqual(len(r['inspections']),3)
        self.assertEqual(set(r['claims']['date']['sources']),{LINE,IMAGE})
        self.assertEqual(r['claims']['topic/employment']['sources'],[IMAGE,LINE])
        self.assertEqual(A.eligible(p,r)[0]['text'],fixture.TEXT)
        s = S.Source(packet('A','B\nC','D'))
        seen = [IMAGE,'p2.region1','t2:1-1']
        for refs in (['p2.image'], ['t2:1'], ['t2'], ['p2.region9'], ['t2:0'], ['t2:1-2'], ['p1.extra']):
            with self.assertRaises(ValueError):
                s.evidence(s.select(refs,seen),seen)

    def test_correction_reopens_the_relevant_page_and_keeps_tools(self):
        p = packet(fixture.TEXT,'Context','Closing')
        a = reading(search=[LINE])
        a['findings'][-1]['refs']=['t2:1']
        prefix = [submit(inspect=['t2','p3.image']),a]
        step,_ = run(p,*prefix)
        data = G.json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(data['required'],['topic/employment'])
        self.assertIn('p2.image',data['correction']['rejected'][0]['reason'])
        self.assertIn('p2.image',data['delivered'])
        self.assertEqual(step[2]['input'][0]['content'][1]['text'],'p2.image')
        inspect = submit(inspect=['find:Context','p2.region4','p1.image'])
        fix = submit(row('topic','employment','t2:1','p2.region4'),row('title','Changed'),
                     search=['t2:1'])
        _,r = run(p,*prefix,inspect,fix,submit(inspect=['p2','p3']),reading(search=[LINE]),submit(fix['findings'][0]))
        self.assertEqual(r['label']['title'],'Ashdod Council meeting')
        self.assertEqual(set(r['claims']['topic/employment']['sources']),{'t2:1-1','p2.image','p2.region4'})
        self.assertEqual([v['part'] for v in A.eligible(p,r)],[LINE])
        self.assertIn('p2.region4',r['inspections'][3]['views'])

    def test_partial_wire_and_mandatory_omission_do_not_suppress_siblings(self):
        a = reading()
        del a['findings'][-2]['reason']
        broken = G.decode(L.encode(a))
        self.assertIn('_rejected',broken)
        _,held = run(packet(),broken,submit())
        self.assertEqual(held['state'],'held')
        self.assertEqual(held['validation'],'validation_incomplete')
        self.assertIn('title',held['readings']['initial']['rows'])
        self.assertFalse(held['readings']['independent']['rows'])
        # Replay the old contract with the additional paid replies it used to require.
        _,r = run(dict(packet(),agent_policy=S.V464),broken,submit(),reading(title='Second heading',purpose='Second purpose'),
                  judge(row('title','Second heading'),row('purpose','Second purpose')))
        self.assertEqual(r['validation'],'validation_incomplete')
        self.assertEqual(r['state'],'held')
        self.assertEqual(r['label']['title'],'Second heading')
        self.assertEqual(r['label']['purpose'],'Second purpose')
        self.assertNotIn('date',r['claims'])
        self.assertNotIn('date',r['readings']['adjudicate']['rows'])
        self.assertEqual(r['gates']['classification_evidence']['unresolved'],['date'])

    def test_incomplete_judge_keeps_valid_rulings_and_essential_blocks(self):
        a,b = reading(row('topic','audit',essential=True)),reading(title='Other')
        _,r = run(packet(),a,b,judge(row('title','Other')),submit(row('title','Ashdod Council meeting')))
        self.assertEqual(r['state'],'held')
        self.assertEqual(r['label']['title'],'Other')
        self.assertIn('audit',r['withheld_topics'])

    def test_unrelated_four_digit_year_does_not_establish_century(self):
        for text in ('Session 2021\nMeeting 25.4.21','25.4.21 issue 2021'):
            with self.assertRaises(ValueError):
                R.check_date('meeting:2021-04-25',{LINE:dict(text=text)},'')

    def test_new_warnings_and_topics_during_coverage(self):
        p = packet(fixture.TEXT,'Use restriction and transport')
        correction = submit(row('use','restricted','p2'),row('topic','transport','p2'))
        other = reading(row('topic','transport','p2'),use='restricted')
        _,short = run(p,reading(),correction,submit(inspect=['p2']),other)
        self.assertEqual(short['state'],'held')
        self.assertEqual(short['claims']['use']['value'],'restricted')
        self.assertFalse(short['label']['topics'])
        self.assertIn('topic/transport',short['readings']['initial']['rows'])
        _,r = run(dict(p,agent_policy=S.V464),reading(),correction,submit(inspect=['p2']),other,judge(row('topic','transport','p2')))
        self.assertEqual(r['state'],'held')
        self.assertEqual(r['label']['topics'],['employment','transport'])
        self.assertEqual(r['claims']['use']['value'],'restricted')
        self.assertFalse(r['gates']['searchable_text']['publication_authorized'])
        with self.assertRaises(ValueError):
            A.eligible(p,r)
        conflict = submit(row('decision','',status='conflict',reason='Different municipality in signature'))
        _,r = run(p,reading(),conflict,submit(inspect=['p2']),reading(),judge())
        self.assertEqual(r['state'],'held')
        self.assertNotIn('decision',r['claims'])

    def test_withdrawn_or_malformed_alias_cannot_be_published(self):
        initial = reading(search=[LINE])
        alias = dict(initial['searchable'][0],ref='t1:1')
        del alias['exact']
        initial['searchable'].append(alias)
        _,r = run(packet(),G.decode(L.encode(initial)),reading(search=[LINE]),judge())
        self.assertEqual(A.eligible(packet(),r),[])
        a = reading(search=[LINE])
        a['findings'][-2]['refs']=['p7.image']
        correction = submit(row('date','meeting:2025-06-12','t1:1'),search=['t1:1'],dates=a['date_observations'])
        correction['searchable'][0]['standalone']=False
        _,r = run(packet(),a,correction,reading(search=[LINE]),judge())
        self.assertEqual(A.eligible(packet(),r),[])

    def test_edited_label_or_selected_reference_cannot_authorize(self):
        p = packet()
        _,r = run(p,reading(),reading(),judge())
        changed = deepcopy(r)
        changed['label']['issuer']='Different authority'
        with self.assertRaises(ValueError):
            A.eligible(p,changed)
        r['claims']['date']['sources']=['p4.image']
        with self.assertRaises(ValueError):
            A.eligible(p,r)

    def test_unrelated_keys_returned_by_judge_do_not_start_new_disputes(self):
        _,r = run(packet(),reading(),reading(title='Second title'),
                  judge(row('title','Second title'),row('issuer','Different issuer')))
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['label']['issuer'],'Ashdod Council')
        self.assertEqual(r['readings']['adjudicate']['rejected'][0]['key'],'issuer')
        self.assertEqual(len(r['inspections']),3)

    def test_outstanding_evidence_is_required_at_the_time_of_search_confirmation(self):
        p = packet(fixture.TEXT,'Second page')
        a = reading(search=['t2:1'])
        _,r = run(p,a,submit(),submit(inspect=['p2']),a,judge())
        self.assertEqual(A.eligible(p,r),[])
        self.assertIn('No delivered text',r['proof']['history']['t2:1-1']['reason'])
        _,r = run(p,a,submit(search=['t2:1']),submit(inspect=['p2']),a,judge())
        self.assertEqual([v['text'] for v in A.eligible(p,r)],['Second page'])
        self.assertEqual(r['inspections'][1]['views'],['p2.image'])

    def test_broken_interval_offers_context_but_cannot_be_used(self):
        p = packet(fixture.TEXT,'Context','Closing')
        a = reading()
        a['findings'][-1]['refs']=['t2:50-70']
        prefix = [submit(inspect=['t2','p3']),a]
        step,_ = run(p,*prefix)
        data = G.json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertIn('Unknown text range',data['correction']['rejected'][0]['reason'])
        self.assertIn('p2.image',data['delivered'])
        self.assertNotIn('t2:50-70',data['delivered'])
        _,r = run(p,*prefix,submit(row('topic','employment','t2:1')),submit(inspect=['p2','p3']),reading(),submit(row('topic','employment','t2:1')))
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['claims']['topic/employment']['sources'],['t2:1-1','p2.image'])

    def test_unwrapped_original_is_fully_addressable_without_changing_text(self):
        raw = fixture.TEXT + '\r\n' + ('a'*S.MAX_CHARS) + 'Continuation\n'
        p = packet(raw)
        p['format'] = '.txt'
        p['coverage']['pages'] = 0
        s = S.Source(p)
        keys = s.missing([])
        self.assertEqual(keys,['t1:1-1','t1:2-2','t1:3-3'])
        self.assertEqual(G.opening(s,None),keys[:1])
        pages = [s.open([k])[0]['text'][k][0] for k in keys]
        self.assertEqual(''.join(text for _,text in pages),raw)
        self.assertEqual(s.location('t1:1-3')['text'],raw)
        self.assertEqual(s.open(['find:Continuation'])[0]['matches']['find:Continuation'],keys[2:])
        self.assertEqual(s.missing(keys),[])
        with self.assertRaises(ValueError):
            s.evidence(['t1:1-3'],keys[:2])
        a = reading(search=['t1'])
        a['date_observations'][0]['refs']=['t1:1']
        for v in a['findings']:
            v['refs']=['t1:1']
        turns = [submit(inspect=[k]) for k in keys[1:]] + [a]
        _,r = run(p,*turns,*turns,submit(row('topic','employment','t1:1')))
        self.assertEqual(A.eligible(p,r)[0]['text'],raw)


class ManagedAgent(test_collection_run.ManagedReview):
    """Run the same controller regressions with the replacement explicitly selected."""
    supervised=True

    def setUp(self):
        super().setUp()
        self.spec['agentReview'] = True

    def test_failed_source_check_stays_visible_without_a_paid_classification_hold(self):
        from . import collection_run as F
        from contextlib import closing
        import runs
        self.m.command(self.db,self.body)
        with patch.object(S,'prepare',side_effect=ValueError('Locked original')), \
             patch.object(F.Provider,'create_response') as send:
            self.m.tick(self.ctrl)
            send.assert_not_called()
        work=self.ctrl.execute('SELECT * FROM field_work WHERE item=?',(self.i,)).fetchone()
        self.assertEqual(work['status'],'failed',self.status())
        self.assertIn('Source check failed before review. Locked original',work['message'])
        self.assertEqual((work['calls'],work['spent'],work['held']),(0,0,0))
        item=L.get(self.db,'items',self.i)
        self.assertEqual((item['stage'],item['step']),('failed','review_failed'))
        with closing(A.open_managed(self.i)) as worker:
            self.assertFalse(worker.execute('SELECT 1 FROM requests').fetchone())
            self.assertEqual(worker.execute('SELECT state FROM docs').fetchone()[0],'blocked')
        with closing(L.connect(L.ARCHIVE,'ro')) as arc:
            self.assertNotIn(self.i,{v['item'] for v in runs.merge_queue.held_rows(self.db,self.ctrl,arc)})
        with self.assertRaises(ValueError):
            F.exclude_active(self.ctrl,self.i)

    def test_short_write_hold_survives_missing_usage_and_preserves_older_reservations(self):
        from . import collection_run as F, pricing, workflow as W
        from contextlib import closing
        self.m.command(self.db,self.body)
        with patch.object(F.Provider,'create_response',side_effect=OSError('lost reply')) as send:
            self.m.tick(self.ctrl)
        self.assertEqual(send.call_count,1,self.status())
        with closing(A.open_managed(self.i)) as worker:
            req=worker.execute("SELECT * FROM requests WHERE job IS NOT NULL").fetchone()
            cap=pricing.cost(req['model'],req['counted'],req['output_limit'],write30=req['counted'],mode='standard')
            self.assertEqual(self.ctrl.execute('SELECT held FROM field_work WHERE item=?',(self.i,)).fetchone()[0],cap)
            self.assertEqual(W.spent(worker),cap)
            self.assertEqual(pricing.totals([req],'standard',worker=worker)['reserved'],cap)
            import sqlite3
            with closing(sqlite3.connect(':memory:')) as prior:
                prior.row_factory=sqlite3.Row
                worker.backup(prior)
                prior.execute("UPDATE jobs SET detail=json_remove(detail,'$.cache_write_ttl')")
                self.assertEqual(W.spent(prior),pricing.reserve(req['model'],req['counted'],req['output_limit'],'standard'))

    def test_supervised_admission(self):
        old=self.m
        fields=type(old)(field_runs=True)
        self.addCleanup(fields.shutdown)
        for manager,spec in ((fields,self.spec),(old,dict(self.spec,agentReview=False))):
            for action in ('preview','start'):
                with self.assertRaisesRegex(ValueError,'disabled'):
                    manager.command(self.db,dict(self.body,spec=spec,action=action))
        for mode in ('scheduled','persistent','continuous'):
            with self.assertRaisesRegex(ValueError,'finite run'):
                old.command(self.db,dict(self.body,spec=dict(self.spec,workflow=mode)))
        self.assertFalse(self.ctrl.execute('select 1 from runs').fetchone())

    def test_saved_subset_cannot_expand_or_reopen_a_completed_review(self):
        import runs
        first=self.m.command(self.db,self.body)['id']
        with self.ctrl:
            runs.set_state(self.ctrl,first,'paused','Saved')
            for i in (self.i,self.i+1):
                runs.log(self.ctrl,{'id':first,'pass':1},'classify',i,'fixture','ok',{})
        opts=dict(self.spec,history='run:'+str(first),lanes=['process','classify','store'])
        body=dict(self.body,action='preview',spec=opts,historyItems=[self.i])
        self.assertEqual(self.m.specs(self.db,body)[0]['_items'],[self.i])
        for selection in ([],[self.i,self.i],[True],[self.i+2],None):
            with self.assertRaises(ValueError):
                self.m.specs(self.db,dict(body,historyItems=selection))
        with self.assertRaises(ValueError):
            self.m.specs(self.db,dict(body,spec=self.spec))
        with self.ctrl:
            self.ctrl.execute("INSERT INTO field_work(item,run,revision,sha,status) VALUES(?,?,1,'sha','held')",
                              (self.i,first))
        with self.assertRaisesRegex(ValueError,'already reviewed'):
            self.m.specs(self.db,body)

    def test_general_archive_preserves_pilot_only_for_sealed_history(self):
        # Pilot subtype rejection is obsolete for new general collections.
        for role,subtype in [('council_minutes','Special council session minutes'),
                             ('committee_minutes','Committee minutes'),
                             ('agenda','Invitation'),('procurement_minutes','Tender award minutes')]:
            a=reading(role=role,subtype=subtype)
            _,r=run(packet(),a,a,judge())
            self.assertEqual(r['classification'],'verified')
            self.assertEqual(A.eligible(packet(),r),[])
            with self.assertRaises(A.ScopeHold):
                A._pilot_scope(r['label'])

    def test_short_date_needs_identical_event_and_independent_attestations(self):
        p=packet('Meeting 18.5.23')
        p['register_date']=dict(document=p['bound']['sha'],cells=['Meeting','18/05/2023'])
        a=reading(day='meeting:2023-05-18')
        a['findings'][-2]['printed']='18.5.23'
        obs=dict(function='meeting',normalized='2023-05-18',printed='18.5.23',refs=[LINE],weekday='none',century=True,
                 reason='The same meeting and date in the linked register.')
        linked=dict(function='register',normalized='2023-05-18',printed='18/05/2023',refs=['register_date'],
                    weekday='none',century=False,reason='Same event in the register row')
        a['date_observations']=[obs,linked]
        _,r=run(p,a,a,judge())
        self.assertEqual(r['label']['dates'],{'meeting':'2023-05-18'})
        self.assertEqual(r['claims']['date']['evidence']['register_date'],p['register_date'])
        self.assertFalse(r['gates']['decision_extraction']['eligible'])
        exact=dict(p,register_date=dict(p['register_date'],anchorSha256='bound'))
        self.assertEqual(run(exact,a,a,judge())[1]['label']['dates'],{'meeting':'2023-05-18'})
        # The official posting day can differ from the sitting. Normalizing the
        # two printed dates to the same value must not conceal that difference.
        mismatch=dict(exact,register_date=dict(exact['register_date'],cells=['Meeting','19/05/2023']))
        changed=dict(a,date_observations=[obs,dict(linked,printed='19/05/2023')])
        self.assertIn('date',R.reading(S.Source(mismatch),changed,[IMAGE,LINE])['missing'])
        wrong_short=dict(exact,excerpts={'1':'Meeting 17.5.23'})
        changed=deepcopy(a)
        changed['findings'][-2]['printed']=changed['date_observations'][0]['printed']='17.5.23'
        self.assertIn('date',R.reading(S.Source(wrong_short),changed,[IMAGE,LINE])['missing'])
        for alt in ['19/05/2023','18/05/2024','2023','18/05/23']:
            wrong=dict(p,register_date=dict(p['register_date'],cells=['Meeting',alt]))
            self.assertIn('date',R.reading(S.Source(wrong),a,[IMAGE,LINE])['missing'])
        for change in [dict(century=False),dict(function='deadline'),dict(refs=['p9.image']),
                       dict(printed='18.5.2023'),dict(reason='')]:
            bad=dict(a,date_observations=[dict(obs,**change),linked])
            self.assertIn('date',R.reading(S.Source(p),bad,[IMAGE,LINE])['missing'])
        for links in ([],[dict(linked,normalized='2023-05-19')],[linked,linked]):
            bad=dict(a,date_observations=[obs,*links])
            self.assertIn('date',R.reading(S.Source(p),bad,[IMAGE,LINE])['missing'])
        named=dict(p,register_date=dict(p['register_date'],cells=['Meeting','18 מאי 2023']))
        other=dict(a,date_observations=[obs,dict(linked,printed='18 מאי 2023')])
        self.assertEqual(run(named,other,other,judge())[1]['label']['dates'],{'meeting':'2023-05-18'})
        self.assertIn('date',R.reading(S.Source(dict(p,agent_policy=S.V46)),a,[IMAGE,LINE])['missing'])

    def test_register_row_is_local_to_one_link_and_date(self):
        import attribution
        def extract(rows):
            raw=('<html><table>'+rows+'</table></html>').encode()
            return attribution.register_row(raw,'https://city.gov.il/register','city.gov.il','https://city.gov.il/file.pdf')
        link='<td><a href="/file.pdf">Council record</a></td>'
        day='<td>18/05/2023</td>'
        valid='<tr>'+day+link+'</tr>'
        self.assertEqual(extract(valid)['printed'],'18/05/2023')
        named=('<html><table>'+valid.replace('18/05/2023','18 May 2023')+'</table></html>').encode()
        source=attribution.register_row(named,'https://city.gov.il/register','city.gov.il',
                                        'https://city.gov.il/file.pdf',whole_row=True)
        self.assertEqual(source['cells'],['18 May 2023','Council record'])
        self.assertNotIn('printed',source)
        for bad in [valid+valid, '<tr>'+link+'</tr><tr>'+day+'</tr>',
                    '<tr>'+day+day+link+'</tr>',valid.replace('<td>','<td hidden>'),
                    valid.replace('file.pdf','file.pdf?v=2'),valid.replace('2023','23')]:
            self.assertIsNone(extract(bad))

    def test_dates_from_the_original_and_conflicting_weekday(self):
        p=packet('Meeting 18.5.23\nOffice 21/05/2023')
        a=reading(day='meeting:2023-05-18')
        date=a['findings'][-2]
        date.update(printed='18.5.23')
        a['date_observations']=[
            dict(function='meeting',normalized='2023-05-18',printed='18.5.23',refs=[LINE],weekday='none',century=False,reason='Heading'),
            dict(function='administrative',normalized='2023-05-21',printed='21/05/2023',refs=['t1:2'],weekday='none',century=True,
                 reason='This office header corroborates the century of the minutes.')]
        _,r=run(p,a,a,judge())
        self.assertEqual(r['label']['dates'],{'meeting':'2023-05-18'})
        self.assertEqual(len(r['date_notes'][0]['observations']),2)
        self.assertEqual(A.eligible(p,r),[])
        for change in [dict(printed='2023'),dict(printed='31/02/2023'),dict(refs=['p9']),
                       dict(function='deadline'),dict(century=False)]:
            bad=deepcopy(a)
            bad['date_observations'][1].update(change)
            self.assertIn('date',R.reading(S.Source(p),bad,[IMAGE,'t1:1-2'])['missing'])
        a=reading(day='meeting:2024-06-06',role='agenda')
        a['date_observations']=[dict(function='meeting',normalized='2024-06-06',printed='06/06/2024',refs=[LINE],weekday='Sunday',
                                    century=False,reason='Invitation heading')]
        p=packet('Sunday 06/06/2024')
        _,r=run(p,a,a,judge())
        self.assertEqual(r['classification'],'context_only')
        self.assertEqual(r['label']['dates'],{})
        self.assertFalse(r['date_gate_passed'])
        self.assertEqual(A.eligible(p,r),[])

    def test_missing_imprint_and_optional_subject(self):
        a=reading(day='',role='other',subtype='Roster')
        a['findings'][1]=row('issuer','',status='absent')
        _,r=run(packet(),a,a,submit(row('topic','employment',status='incidental')))
        self.assertEqual(r['classification'],'context_only')
        self.assertIsNone(r['label']['issuer'])
        self.assertFalse(r['label']['topics'])
        self.assertEqual(A.eligible(packet(),r),[])
        a['findings'][1]['status']='conflict'
        self.assertEqual(run(packet(),a,a,judge())[1]['state'],'held')


class SubjectVerification(TestCase):
    def test_explicit_safe_omissions_do_not_block_fully_verified_source_review(self):
        p = packet()
        a = reading(row('topic','culture',essential=True))
        omit = submit(*(row('topic', k, status='immaterial', reason='Only a venue is stated.')
                        for k in ('employment','culture')))
        _, r = run(p,a,a,omit)
        self.assertEqual(r['classification'],'verified')
        self.assertEqual(r['label']['topics'],[])
        self.assertEqual(r['withheld_topics'],['culture','employment'])
        self.assertEqual(A.eligible(p,r),[])
        self.assertTrue(R.source_review_allowed(r))
        self.assertFalse(r['gates']['decision_extraction']['eligible'])
        self.assertEqual(run(dict(p,agent_policy=S.V42),a,a,omit)[1]['classification'],'context_only')
        other = reading(row('topic','new.local_history',essential=True))
        _, without_tag = run(p,other,reading(),submit(omit['findings'][0]))
        self.assertTrue(R.source_review_allowed(without_tag))
        self.assertEqual(without_tag['label']['topics'],[])
        self.assertEqual(without_tag['excluded_proposals'],['new.local_history'])
        self.assertEqual(A.eligible(p,without_tag),[])
        self.assertFalse(R.source_review_allowed(run(dict(p,agent_policy=S.V43),
                          other,reading(),submit(omit['findings'][0]))[1]))
        for broken in (dict(status='ambiguous'),dict(evidence={}),dict(reason='')):
            changed = deepcopy(r)
            changed['readings']['adjudicate']['rows']['topic/employment'].update(broken)
            with self.assertRaises(ValueError):
                A.eligible(p,changed)
        for limited in (reading(day=''),reading(decision='retain_context')):
            _, context = run(p,limited,limited,submit(omit['findings'][0]))
            self.assertEqual(context['classification'],'context_only')
            self.assertFalse(R.source_review_allowed(context))
        _, uncertain = run(p,reading(),reading(),submit(row('topic','employment',status='ambiguous')))
        self.assertEqual(uncertain['classification'],'context_only')
        self.assertFalse(R.source_review_allowed(uncertain))
        empty = reading()
        empty['findings'].pop()
        self.assertEqual(run(p,empty,empty)[1]['classification'],'context_only')

    def test_judge_can_copy_the_exact_assigned_subject_key(self):
        p, a = packet(), reading()
        answer = submit(row('topic','topic/employment'))
        _, result = run(p,a,a,answer)
        self.assertEqual(result['label']['topics'],['employment'])
        self.assertEqual(A.eligible(p,result),[])
        self.assertEqual(answer['findings'][0]['value'],'topic/employment')
        self.assertEqual(result,run(p,a,a,submit(row('topic','employment')))[1])
        self.assertEqual(run(dict(p,agent_policy=S.V45),a,a,answer)[0][1],'adjudicate')

    def test_subject_key_alias_cannot_change_authority_or_hide_a_conflict(self):
        p, a = packet(), reading()
        for answer in (submit(row('topic','topic/topic/employment')),
                       submit(row('topic','topic/health')),
                       submit(row('topic','topic/employment','p2.image')),
                       judge(row('topic','topic/employment',status='absent'))):
            step, result = run(p,a,a,answer)
            self.assertIsNone(result)
            self.assertEqual(step[1],'adjudicate')
        _, omitted = run(p,a,a,submit(row('topic','topic/employment',status='immaterial')))
        self.assertNotIn('topic/employment',omitted['claims'])
        self.assertIn('employment',omitted['withheld_topics'])

    def test_agreement_and_single_nomination_are_indistinguishable(self):
        p = packet(fixture.TEXT + ' Donation to the Neralis Foundation.')
        a = reading(row('topic','health',reason='PRIVATE inferred activity',essential=True))
        b = reading(row('topic','health',reason='PRIVATE unseen claim'))
        both = run(p,a,b)[0]
        single = run(p,a,reading())[0]
        self.assertEqual(both, single)
        _,stage,body = both
        self.assertEqual(stage,'adjudicate')
        data = G.json.loads(body['input'][0]['content'][0]['text'])
        self.assertEqual(data['subject_checks'],{'topic/health':[IMAGE],'topic/employment':[IMAGE]})
        self.assertEqual(data['subjects'],{k: C.VOCAB[k] for k in ('health','employment')})
        self.assertIn('Test the full definition',body['instructions'])
        self.assertIn('concrete object of the business',body['instructions'])
        self.assertNotIn('concrete object of the business',run(dict(p,agent_policy=S.V43),a,b)[0][2]['instructions'])
        prior=run(dict(p,agent_policy=S.V41),a,b)[0][2]
        self.assertEqual(G.json.loads(prior['input'][0]['content'][0]['text'])['subjects'],C.VOCAB)
        self.assertNotIn('Test the full definition',prior['instructions'])
        self.assertFalse(data['disputes'])
        self.assertNotIn('PRIVATE',L.encode(body))
        self.assertEqual(data['delivered'].count(IMAGE),1)
        self.assertEqual(sum(v['type']=='input_image' for v in body['input'][0]['content']),1)
        self.assertIsNone(data['draft'])
        self.assertEqual(run(dict(p,agent_policy=S.V2),a,b)[1]['label']['topics'],['employment','health'])

    def test_shared_mistakes_and_source_supported_interpretation(self):
        p = packet(fixture.TEXT+'\nGift to Neralis. Referral to the parks committee.\n'
                   'A proposal would extend evening buses only if funding is secured.')
        a = reading(row('topic','health'),row('topic','public_space'),row('topic','transport'))
        reason = 'The source names the recipient without identifying its work or beneficiaries.'
        limit = 'Additional bus service is proposed subject to funding. No implementation established.'
        answer = judge(row('topic','health',status='absent',reason=reason),
                       row('topic','public_space',status='incidental',reason='Only procedural referral'),
                       row('topic','transport','t1:3',reason=limit),row('topic','audit'))
        _,r = run(p,a,a,answer)
        self.assertEqual(A.eligible(p,r),[])
        self.assertEqual(r['label']['topics'],['employment','transport'])
        self.assertEqual(r['withheld_topics'],['health','public_space'])
        self.assertEqual(r['judgments']['topic/health']['reason'],reason)
        self.assertEqual(r['claims']['topic/transport']['reason'],limit)
        self.assertEqual(r['claims']['topic/transport']['verified_by'],[*C.READS,'adjudicate'])
        self.assertEqual(r['readings']['adjudicate']['rejected'][0]['key'],'topic/audit')
        self.assertNotIn('topic/audit',r['claims'])

    def test_missing_or_unseen_evidence_never_confirms_agreement(self):
        p = packet()
        a = reading(row('topic','audit'))
        for answer in (judge(),judge(row('topic','audit','p2.image')),judge(row('topic','audit','publisher'))):
            _,r = run(p,a,a,answer,answer)
            self.assertEqual(A.eligible(p,r),[])
            self.assertEqual(r['label']['topics'],['employment'])
            self.assertEqual(r['judgments']['topic/audit']['result'],'validation_incomplete')
            self.assertEqual(r['withheld_topics'],['audit'])
        crop = row('topic','audit','p1.region9')
        step,_ = run(p,a,a,judge(crop))
        correction = G.json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(correction['required'],['topic/audit'])
        self.assertIn('p1.region9',correction['delivered'])
        _,r = run(p,a,a,judge(crop),submit(crop))
        self.assertEqual(r['claims']['topic/audit']['sources'],['p1.region9'])
        for answer in (submit(),G.decode('invalid')):
            _,r = run(p,a,a,answer,answer)
            self.assertEqual(r['state'],'held')
            self.assertFalse(r['label']['topics'])
        _,r = run(p,reading(),reading(),judge())
        r['claims']['topic/employment']['verified_by']=list(C.READS)
        with self.assertRaisesRegex(ValueError,'subject verification'):
            A.eligible(p,r)

    def test_essential_agreement_and_refusal_protection(self):
        a = reading(row('topic','health',essential=True))
        for negative in (judge(),judge(row('topic','health',status='ambiguous'))):
            _,r = run(packet(),a,a,negative,*([negative] if len(negative['findings'])==1 else []))
            self.assertEqual(r['state'],'held')
        _,r = run(packet(),a,a,judge(row('topic','health',status='immaterial',
                                       reason='The sole reference is a distribution list.')))
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['withheld_topics'],['health'])
        negative = reading(row('topic','health',essential=True,status='ambiguous'))
        invented = judge(row('topic','health'))
        _,r = run(packet(),negative,negative,invented,invented)
        self.assertNotIn('topic/health',r['claims'])
        self.assertEqual(r['state'],'held')


class SourceDelivery(TestCase):
    def test_invalid_optional_link_preserves_an_independently_dated_document(self):
        bad = row('attachment','unseen')
        _,result = run(packet(),reading(bad),reading(),judge())
        self.assertEqual(result['classification'],'verified')
        self.assertNotIn('attachment', result['readings']['initial'])
        self.assertEqual(result['readings']['initial']['rejected'][0]['key'],'attachment')
        self.assertIn('Withheld meeting link · initial',result['gates']['optional_metadata']['issues'])
        _,held = run(packet(),reading(dict(bad,essential=True)),reading(),judge())
        self.assertFalse(held['gates']['archive']['eligible'])


    def test_missing_annex_is_not_an_unverified_parent_link(self):
        p=packet()
        response=reading(row("attachment","unavailable",essential=True,status="absent"),decision="retain_context")
        _,limited=run(p,response,response,judge())
        self.assertEqual(limited["classification"],"context_only")
        self.assertEqual(A.eligible(p,limited),[])
        self.assertFalse(R.source_review_allowed(limited))
        self.assertFalse(limited["gates"]["decision_extraction"]["eligible"])
        self.assertNotIn("attachment",limited["readings"]["initial"])
        for ref,expected in [(LINE,'context_only'),('t1:200-203','held'),('p2.image','held')]:
            extra=reading(row('attachment','',ref,essential=True,status='absent'),decision='retain_context')
            _,probe=run(p,extra,response,judge())
            self.assertEqual(probe['classification'],expected)
            self.assertFalse(probe['gates']['decision_extraction']['eligible'])
        invalid=reading(decision='retain_context')
        invalid['_rejected']=[dict(path='findings[9]',submitted={'field':'attachment','essential':True},
                                  reason='Malformed mandatory link')]
        _,probe=run(p,invalid,response,judge())
        self.assertFalse(probe['gates']['archive']['eligible'])
        self.assertNotIn("attachment",str(G.packet_schema(dict(p,meeting_index=[]))))
        self.assertIn("attachment",str(G.packet_schema(dict(p,meeting_index=[{"parent":"a"}]))))
        _,bad=run(p,reading(row("attachment","unavailable",essential=True,status="absent")),reading(),judge())
        self.assertEqual(bad["state"],"held")

    def test_partial_read_exactly_resumes_without_granting_unseen_text(self):
        p = packet('ab', 'abcdefghij\n' * 3000, 'cd')
        s = S.Source(p)
        out, _ = s.open(['t2','t3'])
        a = next(iter(out['text']))
        self.assertFalse(out['errors'])
        self.assertEqual(a,'t2:1-2181')
        self.assertEqual(out['remaining'],['t2:2182-3000'])
        self.assertIn('t3:1-1',out['text'])
        self.assertIn('t2:2182-3000',s.missing([a]))
        with self.assertRaises(ValueError):
            s.evidence(['t2:1-3000','p2.image'],[a,'p2.image'])
        step,_ = run(p,submit(inspect=['t2']),submit(inspect=['more']))
        data = json.loads(step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(list(data['results']['text']),['t2:2182-3000'])
        self.assertEqual(s.location(a)['text'] + s.location(out['remaining'][0])['text'],p['excerpts']['2'])
        old = S.Source(dict(p,agent_policy=S.V464))
        self.assertIn('Narrow', old.open(['t2'])[0]['errors'][0][1])

    def test_page_order_inspection_and_resume_across_136_pages(self):
        p = dict(packet(*['x' * 3100]*136), scope_years=[2025])
        p = json.loads(L.encode(p))
        s = S.Source(p)
        seen = set()
        groups = []
        while keys := s.next_coverage(seen):
            self.assertLessEqual(len(keys),S.MAX_VIEWS)
            out, views = s.open(keys)
            self.assertFalse(out['errors'])
            self.assertLessEqual(sum(len(t) for rows in out['text'].values() for _,t in rows),S.MAX_CHARS)
            groups.extend(views)
            seen.update(views)
            seen.update(out['text'])
        self.assertEqual(groups,[f'p{n}.image' for n in range(1,137)])
        self.assertFalse(s.missing(seen))
        steps = [submit(inspect=['coverage.next'])]*22
        next_step, _ = run(p,submit(),*steps)
        self.assertEqual(next_step[1],'initial')
        data=json.loads(next_step[2]['input'][0]['content'][0]['text'])
        self.assertEqual(data['missing_coverage'],[])
        self.assertIn('p136.image',data['delivered'])
        self.assertEqual(run(p,submit(),*steps,reading())[0][1],'independent')
        out, views=s.open(groups[:30])
        self.assertEqual(list(views),groups[:6])
        self.assertEqual(out['remaining'],groups[6:30])
        self.assertFalse(out['errors'])

    def test_explicit_restricted_notice_needs_its_own_evidence_for_each_reader(self):
        p = dict(packet(*['Source']*12),scope_years=[2026])
        a = submit(row('use','restricted','p3.image',reason='PRIVATE NOTICE'),inspect=['hold.restricted'])
        step,_=run(p,submit(),a)
        self.assertEqual(step[1],'independent')
        self.assertNotIn('PRIVATE NOTICE',L.encode(step))
        _,held=run(p,submit(),a,a)
        self.assertEqual(held['state'],'held')
        self.assertEqual(held['restriction_review'],'confirmed')
        self.assertFalse(held['gates']['archive']['eligible'])
        self.assertFalse(held['proof']['passages'])
        self.assertEqual(len(held['inspections']),3)
        with self.assertRaises(ValueError):
            A.eligible(p,held)
        _,conflict=run(p,submit(),a,submit(inspect=['coverage.next']),reading())
        self.assertEqual(conflict['restriction_review'],'unresolved')
        self.assertEqual(conflict['state'],'held')
        for invalid in (submit(row('use','restricted','p10.image'),inspect=['hold.restricted']),
                        submit(row('use','clear'),inspect=['hold.restricted']),
                        submit(row('use','restricted'),inspect=['coverage.next'])):
            self.assertEqual(run(p,submit(),invalid)[0][1],'initial')

    def test_repair_date_observation_keeps_all_valid_siblings(self):
        for broken in (dict(printed=''), dict(weekday='not a weekday'), dict(function='bad')):
            a=reading()
            a['date_observations'][0].update(broken)
            bad=G.decode(L.encode(a))
            step,_=run(packet(),bad)
            data=json.loads(step[2]['input'][0]['content'][0]['text'])
            self.assertEqual(data['required'],['date'])
            self.assertIn('title',data['correction']['locked'])
            self.assertIn('topic/employment',data['correction']['locked'])
            _,r=run(packet(),bad,reading(title='forbidden edit'),reading(),judge())
            self.assertEqual(r['classification'],'verified')
            self.assertEqual(r['label']['title'],'Ashdod Council meeting')
            self.assertEqual(A.eligible(packet(),r),[])


class ReusablePages(TestCase):
    def test_both_opening_pages_reused_and_the_reviewer_can_request_all_remaining_views(self):
        p=dict(packet(*['Meeting 12.06.2025']*10),scope_years=[2025],review_format=2)
        def content(p,*turns):
            body=run(p,*turns)[0][2]
            wire=G.for_transport(p,body,'standard')
            self.assertLessEqual(sum('prompt_cache_breakpoint' in x for x in wire['input'][0]['content']),4)
            return wire['input'][0]['content']
        cover=content(p)
        first=content(p,submit())
        self.assertEqual(cover[:-1],first[:5])
        self.assertIn('prompt_cache_breakpoint',cover[4])
        self.assertNotIn('prompt_cache_breakpoint',content(dict(p,review_format=1))[4])
        self.assertIn(G.SPECIFIC_COVERAGE,run(p,submit())[0][2]['instructions'])
        self.assertEqual(run(p,submit())[0][2]['instructions'],run(dict(p,review_format=1),submit())[0][2]['instructions'])
        s=S.Source(p)
        addresses=[f'p{i}.image' for i in (1,10,5,7,8,6,4,2,3,9)]
        tools=s.reopen(addresses)
        out,views=s.open(tools)
        self.assertEqual(list(views), [f'p{i}.image' for i in range(1,7)])
        self.assertEqual(out['remaining'],[f'p{i}.image' for i in range(7,11)])
        with self.assertRaises(ValueError):
            s.evidence(['p7.image'],set(views))
        out2,next_views=s.open(out['remaining'])
        self.assertFalse(out2.get('remaining'))
        self.assertEqual(set(views)|set(next_views),set(addresses))

    def test_grouped_pages_preserve_the_blind_topic_check(self):
        p=dict(packet(),review_format=2)
        a=reading()
        a['findings'][-1]['reason']='Private rationale'
        body=run(p,a)[0][2]
        self.assertIn(G.SPECIFIC_COVERAGE,body['instructions'])
        self.assertNotIn('Private rationale',L.encode(body))
        check=run(p,a,reading())[0][2]
        self.assertIn(G.SUBJECT_EVIDENCE,check['instructions'])
        self.assertNotIn('Private rationale', L.encode(check))
        self.assertNotIn('employment',check['instructions'])

    def test_current_policy_combines_cache_with_register_attachment_and_subject_checks(self):
        p = dict(packet('Meeting 12.06.2025'), register_date={'cells':['12.06.2025']},
                 meeting_candidates=[dict(parent=42,title='Meeting',number='6',date='2025-06-12')])
        self.assertEqual(G.response_schema(S.V464)['properties']['date_observations'],
                         G.response_schema(S.POLICY)['properties']['date_observations'])
        self.assertNotIn('attachment',str(G.response_schema(S.V464)))
        turns = []
        common = None
        for stage, answer in [('initial',reading()), ('independent',reading()), ('adjudicate',judge())]:
            (_, actual, body), _ = run(p, *turns)
            self.assertEqual(actual, stage)
            wire = G.for_transport(p, body, 'standard')
            shared = wire['input'][0]['content'][:-1]
            private = json.loads(wire['input'][0]['content'][-1]['text'])
            self.assertEqual(json.loads(shared[0]['text'])['policy'], S.POLICY)
            self.assertIn('prompt_cache_breakpoint', shared[-1])
            if common is not None:
                self.assertEqual(shared, common)
            common = shared
            self.assertNotIn('register_date', L.encode(shared))
            self.assertNotIn('meeting_candidates', L.encode(shared))
            if stage != 'adjudicate':
                self.assertIn(G.SPECIFIC_COVERAGE, body['instructions'])
                self.assertIn('Keep blank signature dates unknown', body['instructions'])
                self.assertNotIn(G.SHORT_YEAR, body['instructions'])
                self.assertIn('register_date', private)
                self.assertEqual(private['meeting_candidates'], p['meeting_candidates'])
            else:
                self.assertIn(G.SUBJECT_EVIDENCE, body['instructions'])
            turns.append(answer)
        prior = dict(p,agent_policy=S.V464)
        old = run(prior)[0][2]
        self.assertIs(G.for_transport(prior, old, 'standard'), old)
        self.assertNotIn(G.SPECIFIC_COVERAGE, old['instructions'])
        self.assertEqual(run(p, *turns)[1]['classification'], 'verified')

    def test_defining_evidence_is_requested_only_for_subject_verification(self):
        p = dict(packet('Meeting 12.06.2025'), agent_policy=S.V48)
        revised = dict(p, agent_policy=S.V49)
        turns = []
        for stage in ('initial', 'independent', 'adjudicate'):
            old = run(p, *turns)[0][2]
            (_,role,body),_ = run(revised, *turns)
            self.assertEqual(role, stage)
            extra = G.SUBJECT_EVIDENCE if stage == 'adjudicate' else G.SPECIFIC_COVERAGE
            self.assertIn(extra, body['instructions'])
            body = dict(body, instructions=body['instructions'].replace(extra, ''))
            self.assertEqual(old, body)
            request = G.for_transport(revised, body, 'standard')
            prefix = request['input'][0]['content'].pop(0)
            self.assertEqual(json.loads(prefix['text']), dict(original_sha256=p['bound']['sha'], policy=S.V49))
            self.assertEqual(G.for_transport(p, old, 'standard'), request)
            turns.append(reading())
        rejected = row('topic','employment',status='immaterial',
                       reason='The name provides no evidence of staffing. Omission is safe.')
        unverified = run(revised, reading(), reading(), submit(rejected))[1]
        self.assertNotIn('topic/employment', unverified['claims'])
        self.assertEqual(unverified['label']['topics'], [])
        self.assertEqual(unverified['classification'], 'verified')  # Safe omission preserves the source.
        self.assertFalse(unverified['gates']['decision_extraction']['eligible'])

    def test_shared_original_and_text_keep_private_requests_separate(self):
        for count in range(1, S.MAX_VIEWS+1):
            p = dict(packet(*['Meeting 12.06.2025']*count), agent_policy=S.V48, scope_years=[2025])
            turns = [submit()] if count > 1 else []
            a = reading()
            a['notes'] = ['Reader private notes']
            common = None
            for stage, answer in [('initial', a), ('independent', reading()), ('adjudicate', judge())]:
                (_, role, body), _ = run(p, *turns)
                self.assertEqual(role, stage)
                original = deepcopy(body)
                wire = G.for_transport(p, body, 'standard')
                self.assertEqual(original, body)
                self.assertIs(G.for_transport(p, body, 'codex'), body)
                parts = wire['input'][0]['content']
                self.assertEqual(len(parts), count*2+2)
                self.assertLessEqual(sum('prompt_cache_breakpoint' in v for v in parts), 4)
                self.assertIn('prompt_cache_breakpoint', parts[-2])
                self.assertNotIn('prompt_cache_breakpoint', parts[-1])
                shared = json.loads(parts[-2]['text'])
                private = json.loads(parts[-1]['text'])
                self.assertEqual(set(shared), {'source','results'})
                self.assertFalse(set(shared) & set(private))
                self.assertEqual(shared | private, json.loads(body['input'][0]['content'][0]['text']))
                self.assertNotIn('Reader private notes', L.encode(wire))
                if common is not None:
                    self.assertEqual(parts[:-1], common)
                common = parts[:-1]
                turns.append(answer)
            self.assertEqual(run(p, *turns)[1]['classification'], 'verified')

    def test_shared_next_group_and_targeted_inspection(self):
        p = dict(packet(*['Meeting 12.06.2025']*8), agent_policy=S.V48, scope_years=[2025])
        second = submit(inspect=['p7.image','p8.image'], notes=['Private plan'])
        body = run(p, submit(), second)[0][2]
        parts = G.for_transport(p, body, 'standard')['input'][0]['content']
        self.assertEqual([j for j,v in enumerate(parts) if 'prompt_cache_breakpoint' in v], [3,4])
        self.assertNotIn('Private plan', L.encode(parts[:-1]))
        self.assertIn('Private plan', parts[-1]['text'])
        self.assertIn(G.SOURCE_COVERAGE, body['instructions'])
        for texts in [('A','B'), ('A' * (S.MAX_CHARS+1),'B')]:
            s = S.Source(dict(packet(*texts), agent_policy=S.V48))
            for ref in ['p2.region2','t2:1-1']:
                commands = G.opening(s, {'topic/a':[{'refs':[ref]}]})
                if '.region' in ref or len(texts[0]) > S.MAX_CHARS:
                    self.assertIn(ref, commands)
                else:
                    self.assertEqual(commands, ['p1.image','p2.image'])

    def test_short_year_rejection_can_end_in_reasoned_context(self):
        p = dict(packet('Meeting 12.06.25\nNext event 01.03.2026'), agent_policy=S.V48)
        a = reading()
        a['findings'][-2].update(printed='12.06.25')
        a['date_observations'] = [
            dict(function=fn, printed=d, refs=[IMAGE], weekday='none', century=anchor, reason='Printed')
            for fn,d,anchor in [('meeting','12.06.25',False), ('referenced_event','01.03.2026',True)]]
        (_,role,body),_ = run(p, a)
        self.assertEqual(role, 'initial')
        self.assertIn(G.SHORT_YEAR, body['instructions'])
        self.assertEqual(json.loads(body['input'][0]['content'][0]['text'])['correction']['keys'], ['date'])
        unclear = row('date', '', status='ambiguous', reason='No qualifying same-year date')
        other = reading(day=None)
        other['findings'][-2] = unclear
        _, result = run(p, a, submit(unclear), other, judge())
        self.assertEqual(result['classification'], 'context_only')
        self.assertNotIn('date', result['claims'])
        self.assertFalse(result['gates']['decision_extraction']['eligible'])

    def test_choose_before_sealing_only_for_new_documents(self):
        self.assertEqual(S.POLICY, S.V5)
        self.assertIn(S.V45, S.UPGRADABLE)
        self.assertIn(S.V46, S.UPGRADABLE)
        self.assertIn(S.V461, S.UPGRADABLE)
        self.assertIn(S.V462, S.UPGRADABLE)
        self.assertIn(S.V463, S.UPGRADABLE)
        self.assertIn(S.V464, S.UPGRADABLE)
        self.assertNotIn(S.V5, S.UPGRADABLE)
        self.assertNotIn(S.V47, S.UPGRADABLE)
        self.assertNotIn(S.V48, S.UPGRADABLE)
        self.assertNotIn(S.V49, S.UPGRADABLE)
        for count, policy, expected in [(S.MAX_VIEWS,S.V47,S.V47),
                                        (S.MAX_VIEWS+1,S.V47,S.V46),
                                        (S.MAX_VIEWS+1,S.V48,S.V48),
                                        (S.MAX_VIEWS+1,S.V49,S.V49),
                                        (2,S.V46,S.V46), (S.MAX_VIEWS+1,S.V45,S.V45)]:
            original = dict(packet(*['Original']*count), agent_policy=policy)
            with self.subTest(count=count,policy=policy), patch.object(S.E,'origin',return_value=({},{})), \
                    patch.object(S,'build',side_effect=lambda *a,**kw:deepcopy(original)):
                self.assertEqual(S.prepare(1,policy=policy)['agent_policy'],expected)
                self.assertEqual(S.rebuild({},original),original)

    def test_only_images_shared_across_readers_and_screen(self):
        p = dict(packet(*['Meeting 12.06.2025']*8), agent_policy=S.V47, scope_years=[2025])
        a = reading()
        a['notes'] = ['Private initial observations']
        first = run(p)[0][2]
        full = run(p, submit())[0][2]
        other = run(p, submit(), submit(inspect=['p7.image', 'p8.image']), a)[0][2]
        before = deepcopy(full)
        screen, initial, blind = [G.for_transport(p, b, 'standard') for b in (first, full, other)]
        self.assertEqual(full, before)
        self.assertEqual(blind['text'], initial['text'])
        self.assertNotIn('Private initial observations', L.encode(blind))
        one, left, right = [b['input'][0]['content'] for b in (screen, initial, blind)]
        self.assertEqual(one[:-1], left[:2])
        self.assertEqual(left[:-1], right[:-1])
        self.assertNotEqual(left[-1], right[-1])
        self.assertEqual(left[-1], full['input'][0]['content'][0])
        self.assertTrue(all(part.get('detail')=='high' for part in left if part['type']=='input_image'))
        self.assertEqual([j for j,v in enumerate(left) if 'prompt_cache_breakpoint' in v], [1,3,5,11])
        self.assertFalse(any('prompt_cache_breakpoint' in c for c in left if c['type']=='input_text'))

    def test_one_off_inspection_and_legacy_bindings(self):
        p = dict(packet(*['Original']*8), agent_policy=S.V47)
        s = S.Source(p)
        def question(*keys):
            return G.body(s,'initial',{'role':'initial'}, {k:s.view(k) for k in keys},'Read',False)
        full = question(IMAGE)
        self.assertIs(G.for_transport(p,full,'codex'),full)
        self.assertIs(G.for_transport(dict(p, agent_policy=S.V46),full,'standard'),full)
        self.assertIs(G.for_transport(dict(p, format='.xlsx'),full,'standard'),full)
        for keys in [(), ('p1.region1',), ('p5.image',)]:
            b = question(*keys)
            self.assertIs(G.for_transport(p,b,'standard'),b)
        b = G.for_transport(p,question('p7.image','p8.image'),'standard')
        self.assertEqual([j for j,v in enumerate(b['input'][0]['content']) if 'prompt_cache_breakpoint' in v], [3])
        b = G.for_transport(p,question('p1.image','p4.image'),'standard')
        self.assertEqual([j for j,v in enumerate(b['input'][0]['content']) if 'prompt_cache_breakpoint' in v], [1])

    def test_blank_signature_is_audited_without_a_new_reading(self):
        p = dict(packet('Meeting 12.06.2025'), agent_policy=S.V47)
        a = reading()
        blank = dict(function='signature',printed='',refs=[IMAGE],reason='The signature is undated.',
                     century=False,weekday='none')
        a['date_observations'] = [blank]
        self.assertEqual(G.decode(L.encode(a),S.V47),a)
        self.assertIn('invalid',G.decode(L.encode(a),S.V46))
        _, result = run(p,a,a,judge())
        self.assertTrue(result['date_gate_passed'])
        self.assertEqual(result['claims']['date']['value'],'meeting:2025-06-12')
        self.assertEqual(result['readings']['initial']['rows']['date']['observations'][0]['error'],'No date printed')
        self.assertEqual(len(result['inspections']),3)
        self.assertFalse(any(r['structural_correction'] for r in result['inspections']))
        outside = YearScreen.outside()
        source = S.Source(dict(p,scope_years=[2026]))
        self.assertIsNotNone(G.outside(source,outside,views=[IMAGE]))
        outside['date_observations'] = [blank]
        self.assertIsNone(G.outside(source,outside,views=[IMAGE]))
        unsigned = reading()
        unsigned['date_observations'] = [blank]
        for finding in unsigned['findings']:
            if finding['field']=='date':
                finding.update(status='absent', value='', printed='', refs=[])
        _, incomplete = run(p,unsigned,unsigned,judge())
        self.assertFalse(incomplete['date_gate_passed'])
        self.assertFalse(R.source_review_allowed(incomplete))
        for change in [dict(function='meeting'),dict(century=True),dict(weekday='Monday'),dict(refs=[]),dict(printed=' ')]:
            changed = dict(a,date_observations=[dict(blank,**change)])
            self.assertIn('invalid',G.decode(L.encode(changed),S.V47))
