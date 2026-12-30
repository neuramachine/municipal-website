"""Source-independent adversarial controls and local worker tests. No live model."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import sqlite3
from unittest import TestCase
from unittest.mock import patch

import ledger as L
from . import contract as C,context_review as V,passage_proof as P,report,store as S,workflow as W
from . import test_candidate as fixtures,test_document as T,test_text_recovery as F
from .test_responses import Simulated


def row(finding='faithful',value=None,table=False):
    return dict(finding=finding,layout='complete_table' if table else 'prose',
                replacement=[value] if value is not None else [],observation='Independent original check')


def planned(text='Opening paragraph\nUncertain amount 20\nClosing paragraph',table=False):
    p=F.packet()
    p['excerpts']['2']=text
    p['coverage']['table_units']=[2] if table else []
    p['text_recovery']['original']=C.digest(p['excerpts'])
    return P.plan(p)


def answers(p):
    return {'proof.'+group:{key:row(table=p['passage_plan']['parts'][key]['table'])
                             for key in keys} for group,keys in p['passage_plan']['groups'].items()}


def result(p,proofs,reads=None,failures=()):
    return C.resolve(p,dict({k:dict(proof=v) for k,v in proofs.items()},s0001=reads or T.pair()),failures=failures)


class DateRoles(TestCase):
    def test_same_literal_different_function_blocks_both_contracts(self):
        for new in (False,True):
            for header,other in [('Meeting held','Publication date'),('ישיבה','פרסום'),('تاريخ الجلسة','تاريخ النشر')]:
                p=F.packet()
                a=T.pair()
                first,second='2025-06-12','2025-06-19'
                d1,d2=header+' '+first,other+' '+second
                changed=[header+' '+second,other+' '+first]
                p['spans']['p1.001']='Example Borough Council meeting. The library will host a reading programme.'
                p['spans']['p1.002']=d1+'\n'+d2
                p['atoms']['a']['refs'].append('p1.002')
                p['excerpts']['1']='\n'.join(p['spans'].values())
                p['text_recovery']['original']=C.digest(p['excerpts'])
                for read in a.values():
                    T.field(read,'date').update(source='p1.002',quote=first)
                    read['date_notes']=[dict(source='p1.002',quote=d2,role='publication',value=second)]
                if new:
                    p=P.plan(p)
                    base=answers(p)
                    self.assertTrue(result(p,base,a)['date_gate_passed'])
                    replacements={k:row('corrected',v) for k,v in zip(('t2','t3'),changed)}
                    base['proof.1'].update(replacements)
                    base['review.1']=deepcopy(replacements)
                    r=result(p,base,a)
                else:
                    proof=F.edit(d1,changed[0])
                    proof['edits'].append(dict(before=d2,after=changed[1]))
                    r=C.resolve(p,dict(s0001=a,document=dict(proof={'1':proof,'2':F.clean()}),
                                       verification=dict(proof={'1':proof})))
                self.assertTrue(r['proof']['accept'])
                self.assertFalse(r['date_gate_passed'] or r['decision_extraction_authorized'] or r['merge_authorized'])
                self.assertIsNone(r['date_context'])
                self.assertEqual(first,r['prior_date_context']['date'])
                self.assertEqual('unresolved',r['gates']['governing_date']['state'])
                self.assertEqual('held',r['gates']['decision_extraction']['state'])

    def test_label_on_an_adjacent_line_or_moved_passage_requires_recheck(self):
        q='2026-04-11'
        before='Proceedings\n'+q+'\nSigned'
        self.assertFalse(F.R.same_context(q,q,before,'Issued\n'+q+'\nSigned'))
        self.assertFalse(F.R.same_context(q,q,before,'Other\n'+before))
        self.assertFalse(F.R.same_context(q,q,before,before+'\n'+q))
        self.assertTrue(F.R.same_context(q,q,before+'\nOther',before+'\nElsewhere'))

    def test_visual_date_conflicting_with_new_reading_requires_source_review(self):
        p=planned()
        p['atoms']['a']['refs'].append('p1.image')
        claim=dict(source='p1.image',quote='2025-03-08')
        proof=dict(corrections={'1':dict(status='verified',original='Met 2025-03-08',proposed='Signed 2025-03-08')})
        self.assertEqual(['date'],F.R.affected_citations(p,proof,dict(date=claim)))


class Passages(TestCase):
    def test_unreadable_or_incomplete_surroundings_are_independent(self):
        for finding in ('unreadable','incomplete'):
            p=planned()
            a=answers(p)
            a['proof.2']['t3']=row(finding)
            self.assertIsNone(result(p,a))
            scoped=P.scope(p,'review.2',a)
            b=C.body(scoped,'proof',a,W.models())
            data=json.loads(b['input'][0]['content'][0]['text'])
            self.assertEqual(['t3'],list(data['assigned']))
            self.assertNotIn('Opening paragraph',L.encode(b))
            self.assertNotIn('pageone',L.encode(b))
            with self.assertRaises(ValueError):
                result(scoped,a)
            a['review.2']={'t3':row('incomplete')}
            r=result(p,a)
            self.assertFalse(r['date_gate_passed'] or r['proof']['accept'])
            self.assertEqual('partial',r['page_states']['2'])
            with patch.object(W,'recheck'):
                parts=V.passages(p,r)
            self.assertEqual(['Opening paragraph','Closing paragraph'],[v['text'].strip() for v in parts if v['page']==2])
            self.assertFalse(V.search([dict(id=1,sha='x',original='test',passages=parts,gates=r['gates'])],
                                      'paragraph Closing'))

    def test_incomplete_requires_confirmation_only_for_new_correction(self):
        p=planned()
        a=answers(p)
        a['proof.2']['t3']=row('unreadable')
        a['review.2']={'t3':row('corrected','Uncertain amount 25')}
        self.assertIsNone(result(p,a))
        self.assertEqual(['t3'],P.targets(p,'2','confirm',a))
        a['confirm.2']=deepcopy(a['review.2'])
        r=result(p,a)
        self.assertTrue(r['proof']['accept'])
        self.assertIn('amount 25',L.encode(P.passages(p,r['proof'])))
        a['confirm.2']['t3']=row('corrected','Uncertain amount 27')
        r=result(p,a)
        self.assertEqual('partial',r['page_states']['2'])
        self.assertNotIn('amount',L.encode(P.passages(p,r['proof'])))
        del a['confirm.2']
        a['review.2']['t3']=row()
        self.assertTrue(result(p,a)['proof']['accept'])

    def test_failed_followup_does_not_repeat_or_discard_successful_neighbors(self):
        p=planned()
        a=answers(p)
        a['proof.2']['t3']=row('incomplete')
        r=result(p,a,failures=[('review.2','proof','unavailable')])
        self.assertEqual('partial_excerpts',r['gates']['context_search']['state'])
        self.assertEqual('partial',r['page_states']['2'])
        self.assertNotIn('t3',r['proof']['accepted'])

    def test_many_repairs_never_mutate_raw_excerpts(self):
        p=planned('\n'.join(f'Station {n} total 000' for n in range(6)))
        seal=C.digest(p)
        a=answers(p)
        a['proof.2']={k:row('corrected',f'Station {i} total 100') for i,k in enumerate(a['proof.2'])}
        a['review.2']=deepcopy(a['proof.2'])
        r=result(p,a)
        self.assertTrue(r['proof']['accept'])
        self.assertEqual(seal,C.digest(p))
        self.assertEqual(6,len([v for v in P.passages(p,r['proof']) if v['page']==2]))
        r['proof']['accepted']['t2']='Tampered'
        with self.assertRaises(ValueError):
            P.passages(p,r['proof'])

    def test_incomplete_table_gets_second_read_and_only_matching_full_correction(self):
        p=planned('Name Amount\nNorth10\nSouth20',True)
        a=answers(p)
        a['proof.2']['t2']=row('incomplete',table=True)
        self.assertEqual(['t2'],P.targets(p,'2','review',a))
        corrected='Name\tAmount\nNorth\t10\nSouth\t20'
        a['review.2']={'t2':row('corrected',corrected,True)}
        a['confirm.2']={'t2':row('corrected',corrected,True)}
        r=result(p,a)
        self.assertEqual(corrected,P.passages(p,r['proof'])[-1]['text'])
        a['confirm.2']['t2']['layout']='prose'
        r=result(p,a)
        self.assertEqual('original_only',r['page_states']['2'])
        self.assertFalse(r['proof']['accept'])

    def test_exact_words_cannot_clear_a_layout_disagreement(self):
        p=planned('Heading for the announcement\nQuantity 41\nClosing sentence')
        for finding in ('faithful','format_only','corrected'):
            a=answers(p)
            a['proof.2']['t3']=dict(row('incomplete'),layout='uncertain')
            a['review.2']={'t3':row(finding,'Quantity 42' if finding=='corrected' else None)}
            self.assertFalse(P.targets(p,'2','confirm',a))
            r=result(p,a)
            self.assertEqual('partial',r['page_states']['2'])
            self.assertNotIn('t3',r['proof']['accepted'])
            self.assertIn('layout',r['proof']['history']['t3']['reason'])

    def test_unknown_layout_requires_two_complete_structural_checks(self):
        p=planned('Name Amount\nWest 14\nEast 17',True)
        a=answers(p)
        a['proof.2']['t2']=dict(row('incomplete'),layout='uncertain')
        a['review.2']={'t2':row(table=True)}
        self.assertIsNone(result(p,a))
        a['confirm.2']=deepcopy(a['review.2'])
        self.assertTrue(result(p,a)['proof']['accept'])

    def test_rectangular_table_carries_header_and_never_detaches_a_value(self):
        p=planned('District\tCost\nNorth\t25\nEast\t75\nWest\t40',True)
        a=answers(p)
        a['proof.2']['t4']=row('unreadable',table=True)
        a['review.2']={'t4':row('incomplete',table=True)}
        scope=P.scope(p,'review.2',a)
        data=P.request(scope)[0]
        self.assertEqual('District\tCost\n',data['headers']['t2'])
        r=result(p,a)
        parts=[v['text'].strip() for v in P.passages(p,r['proof']) if v['page']==2]
        self.assertEqual(['District\tCost\nNorth\t25','District\tCost\nWest\t40'],parts)
        for stage in ('proof.2','review.2'):
            a[stage]['t2']=row('unreadable',table=True)
        self.assertEqual('original_only',result(p,a)['page_states']['2'])

    def test_full_page_coverage_including_empty_long_and_multilingual_units(self):
        p=F.packet()
        text='عنوان محلي\nהחלטה אזורית\n'+('Details of the public meeting\n\n'*110)+'End of material'
        p['excerpts'].update({'3':text,'4':'','5':'Heading\nLast section'})
        p['proof_images'].update({f'p{n}.image':f'source{n}' for n in (3,4,5)})
        p['coverage']['units']=5
        p=P.plan(p)
        a=answers(p)
        plan=p['passage_plan']
        for key,part in plan['parts'].items():
            if part['page']==4:
                next(rows for rows in a.values() if key in rows)[key]=row('no_text')
        r=result(p,a)
        self.assertTrue(r['proof']['accept'])
        self.assertGreater(len(plan['groups']),5)
        parts=P.passages(p,r['proof'])
        self.assertEqual(text,''.join(v['text'] for v in parts if v['page']==3))
        self.assertEqual('verified_excerpts',r['page_states']['5'])
        self.assertEqual('original_only',r['page_states']['4'])
        p['excerpts'].pop('4')
        with self.assertRaises(ValueError):
            P.plan(p)

    def test_risk_checks_and_changed_source_cannot_be_ignored(self):
        p=planned()
        p['proof_focus']={'2':[dict(check='numbers')]}
        a=answers(p)
        with self.assertRaises(ValueError):
            result(p,a)
        for v in a['proof.2'].values():
            v['checks']=dict(f0='verified')
        a['proof.2']['t2']['checks']['f0']='uncertain'
        self.assertIsNone(result(p,a))
        p['bound']['sha']='wrong'
        with self.assertRaises(ValueError):
            result(p,a)

    def test_non_pdf_text_and_word_protects_xml(self):
        p=planned()
        p.update(format='.txt',original_text=fixtures.TEXT,proof_images={})
        p=P.plan(p)
        self.assertTrue(result(p,answers(p))['proof']['accept'])
        p.update(format='.docx',proof_images={'p1.image':'view'},
                 word_evidence={'1':dict(xml='Other original',printed=None)})
        p=P.plan(p)
        r=result(p,answers(p))
        self.assertFalse(r['proof']['accept'])
        self.assertFalse(any(v['source']=='1' for v in P.passages(p,r['proof'])))


class API(Simulated):
    def __init__(self):
        super().__init__()
        self.views=[]
        self.uncertain=False

    def create_response(self,job,rid,body,mode):
        if body['text']['format']['name']=='source_proof':
            data=json.loads(body['input'][0]['content'][0]['text'])
            self.views.append(data)
            answer={k:row() for k in data['assigned']}
            if 't3' in answer:
                if len(answer)>1:
                    answer['t3']=row('incomplete')
                else:
                    if self.uncertain:
                        raise TimeoutError('unknown')
                    answer['t3']=row('corrected','Uncertain amount 30')
        else:
            answer=T.reading()
        raw,request=super().create_response(job,rid,body,mode)
        raw['output'][0]['content'][0]['text']=L.encode(answer)
        return raw,request


class Worker(TestCase):
    setUp=fixtures.Pilot.setUp
    run_ticks=fixtures.Pilot.run_ticks
    states=fixtures.Pilot.states

    def prepare(self,sibling=False,mode='standard',budget=W.DOLLAR):
        self.enterContext(redirect_stdout(StringIO()))
        self.api=API()
        for p in [planned()]+([T.source(2)] if sibling else []):
            self.db.execute("INSERT INTO docs VALUES(?,?,?,'ready',NULL,NULL)",(p['bound']['id'],C.digest(p),L.encode(p)))
        W.plan(self.db,W.models(),mode)
        W.authorize(self.db,budget)

    def test_worker_reserves_focused_verification_and_restarts_without_duplicates(self):
        self.prepare()
        self.run_ticks(1)
        limits=json.loads(self.db.execute('SELECT limits FROM allocations').fetchone()[0])
        self.assertIn('review.2/proof',limits)
        self.assertIn('confirm.2/proof',limits)
        self.db.close()
        self.db=S.init(sqlite3.connect(self.path))
        self.run_ticks()
        self.assertEqual(['pending_approval'],self.states())
        self.assertEqual([['t1'],['t2','t3','t4'],['t3'],['t3']],[list(v['assigned']) for v in self.api.views])
        self.assertEqual(6,len([v for v in self.api.calls if v[1]=='responses/input_tokens']))
        self.assertEqual(W.spent(self.db),W.planned_spend(self.db))
        self.assertEqual({'verified':4},report.report(self.db)['documents'][0]['passages'])
        self.assertNotIn('amount 30',L.encode(self.api.views[-1]))
        self.assertEqual(6,len(self.api.remote))

    def test_uncertain_review_stays_reserved_and_another_document_finishes(self):
        self.prepare(sibling=True)
        self.api.uncertain=True
        self.run_ticks()
        self.assertEqual(['waiting','pending_approval'],self.states())
        self.assertEqual(3,len(self.api.views))
        p=S.packet(self.db,1)
        preview=W.preview_proof(self.db,p)
        self.assertFalse(preview['accept'])
        self.assertEqual(['review.2'],preview['pending'])
        self.assertEqual({'t1','t2','t4'},set(preview['accepted']))
        self.assertEqual('partial',F.R.page_states(p,preview)['2'])
        self.assertGreater(W.spent(self.db),sum(r[0] or 0 for r in self.db.execute('select cost from requests')))

    def test_budget_includes_all_groups_and_both_possible_escalations(self):
        plan=W.preflight(planned(),W.models(),transport='standard')
        self.prepare(budget=plan['ceiling']-1)
        self.run_ticks()
        self.assertFalse(self.api.calls)

    def test_queued_individual_group_never_replaces_a_completed_passage(self):
        self.prepare(mode='8h')
        for _ in range(6):
            self.run_ticks(1)
            for rid,response in self.api.remote.items():
                if response['status']=='queued':
                    self.api.complete(rid)
        self.assertEqual(['pending_approval'],self.states())
        self.assertEqual(6,len(self.api.remote))
        self.assertEqual(1,sum('t1' in body['assigned'] for body in self.api.views))

    def test_batch_handles_separate_passage_groups(self):
        class Batch(fixtures.Fake):
            def submit(self,name,file):
                job=super().submit(name,file)
                key=job['output_file_id']
                lines=[]
                for line in self.files[key].splitlines():
                    v=json.loads(line)
                    req=next(r for r in self.requests if r['custom_id']==v['custom_id'])
                    fmt=req['body']['text']['format']
                    answer=T.reading()
                    if fmt['name']=='source_proof':
                        answer={k:row() for k in fmt['schema']['properties']}
                        if 't3' in answer and len(answer)>1:
                            answer['t3']=row('incomplete')
                    v['response']['body']['output'][0]['content'][0]['text']=L.encode(answer)
                    lines.append(L.encode(v))
                self.files[key]='\n'.join(lines).encode()
                return job
        self.prepare(mode='batch')
        self.api=Batch()
        self.run_ticks(8)
        self.assertEqual(['pending_approval'],self.states())
        self.assertEqual(5,len(self.api.requests))
        self.assertEqual(1,self.db.execute("SELECT count(*) FROM requests WHERE section='review.2'").fetchone()[0])

    def test_unavailable_packet_reports_scope_error(self):
        with self.assertRaisesRegex(ValueError,'outside this pilot'):
            S.packet(self.db,1)
